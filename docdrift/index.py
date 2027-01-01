"""Transactional indexing and ranked retrieval; no inference or external services."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

HEAD = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
WORD = re.compile(r"[^\W_]+", re.UNICODE)
MAX_DOCUMENT_BYTES = 1_000_000
CHUNK_WORDS = 220
OVERLAP_WORDS = 32

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS metadata (
  key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
  path TEXT PRIMARY KEY, digest TEXT NOT NULL, indexed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL REFERENCES documents(path) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL,
  heading TEXT NOT NULL,
  body TEXT NOT NULL,
  UNIQUE (path, ordinal)
);
CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5(
  heading, body, content='chunks', content_rowid='id',
  tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_insert AFTER INSERT ON chunks BEGIN
  INSERT INTO search_index(rowid, heading, body)
  VALUES (new.id, new.heading, new.body);
END;
CREATE TRIGGER IF NOT EXISTS chunks_delete AFTER DELETE ON chunks BEGIN
  INSERT INTO search_index(search_index, rowid, heading, body)
  VALUES ('delete', old.id, old.heading, old.body);
END;
"""


@dataclass(frozen=True)
class Chunk:
    heading: str
    body: str


@dataclass(frozen=True)
class Hit:
    path: str
    ordinal: int
    heading: str
    excerpt: str
    score: float


@dataclass(frozen=True)
class SyncResult:
    added: int
    modified: int
    unchanged: int
    removed: int
    chunks: int


def split_markdown(text: str, default_heading: str) -> Iterator[Chunk]:
    """Preserve heading provenance and split long sections with bounded overlap."""
    headings: list[tuple[int, str]] = []
    buffer: list[str] = []
    fence: str | None = None

    def emit() -> Iterator[Chunk]:
        body = "\n".join(buffer).strip()
        if not body:
            return
        heading = " > ".join(value for _, value in headings) or default_heading
        words = body.split()
        if len(words) <= CHUNK_WORDS:
            yield Chunk(heading, body)
            return
        for start in range(0, len(words), CHUNK_WORDS - OVERLAP_WORDS):
            part = words[start : start + CHUNK_WORDS]
            yield Chunk(heading, " ".join(part))
            if start + CHUNK_WORDS >= len(words):
                break

    for line in text.splitlines():
        stripped = line.lstrip()
        marker = stripped[:3]
        if marker in ("\x60\x60\x60", "~~~"):
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            buffer.append(line)
            continue
        match = HEAD.match(line) if fence is None else None
        if match:
            yield from emit()
            buffer.clear()
            level, title = len(match[1]), match[2].strip()
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, title))
        else:
            buffer.append(line)
    yield from emit()


class KnowledgeIndex:
    def __init__(self, database: Path | str):
        self.db = sqlite3.connect(database, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        try:
            self.db.executescript(SCHEMA)
        except sqlite3.OperationalError as exc:
            self.db.close()
            if "no such module: fts5" in str(exc):
                raise RuntimeError("This Python SQLite build lacks FTS5 support.") from exc
            raise
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO metadata VALUES ('schema_version', '1')")
            version = self.db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()[0]
            if version != "1":
                raise RuntimeError(f"Unsupported index schema version: {version}")

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def sync(self, directory: Path | str) -> SyncResult:
        root = Path(directory).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Document root must be a directory.")
        # Read the entire candidate set before touching the index. A malformed file
        # aborts rather than leaving partial changes or deleting the previous index.
        incoming: dict[str, tuple[str, str]] = {}
        for path in sorted(root.rglob("*")):
            if path.suffix.lower() not in {".md", ".txt"} or not path.is_file():
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            rel = path.relative_to(root).as_posix()
            if path.stat().st_size > MAX_DOCUMENT_BYTES:
                raise ValueError(f"Document exceeds 1 MB: {rel}")
            raw = path.read_bytes()
            if len(raw) > MAX_DOCUMENT_BYTES:
                raise ValueError(f"Document exceeds 1 MB: {rel}")
            incoming[rel] = (hashlib.sha256(raw).hexdigest(), raw.decode("utf-8"))

        # BEGIN IMMEDIATE serializes writers and makes changed/deleted chunks
        # invisible to other readers until every index update has committed.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            previous_root = self.db.execute(
                "SELECT value FROM metadata WHERE key='root'"
            ).fetchone()
            if previous_root and previous_root[0] != str(root):
                raise ValueError("This index belongs to a different document root; use a new DB.")
            self.db.execute("INSERT OR IGNORE INTO metadata VALUES ('root', ?)", (str(root),))
            before = {r["path"]: r["digest"] for r in self.db.execute("SELECT path, digest FROM documents")}
            added = modified = unchanged = removed = 0
            for relative, (digest, content) in incoming.items():
                if before.get(relative) == digest:
                    unchanged += 1
                    continue
                if relative in before:
                    # Cascade removes obsolete chunks and their FTS entries.
                    self.db.execute("DELETE FROM documents WHERE path=?", (relative,))
                    modified += 1
                else:
                    added += 1
                self.db.execute(
                    "INSERT INTO documents VALUES (?, ?, datetime('now'))",
                    (relative, digest),
                )
                self.db.executemany(
                    "INSERT INTO chunks(path, ordinal, heading, body) VALUES (?, ?, ?, ?)",
                    [(relative, i, c.heading, c.body)
                     for i, c in enumerate(split_markdown(content, Path(relative).stem), 1)],
                )
            for relative in before.keys() - incoming.keys():
                self.db.execute("DELETE FROM documents WHERE path=?", (relative,))
                removed += 1
            count = self.db.execute("SELECT count(*) FROM chunks").fetchone()[0]
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return SyncResult(added, modified, unchanged, removed, count)

    def search(self, query: str, limit: int = 5) -> list[Hit]:
        if not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        # Tokenization deliberately treats FTS operators, quotes, and punctuation
        # as plain input. No raw FTS query syntax or interpolated SQL.
        terms = list(dict.fromkeys(WORD.findall(query.casefold())))[:24]
        if not terms:
            return []
        match = " OR ".join(f'"{term}"' for term in terms)
        rows = self.db.execute("""
            SELECT c.path, c.ordinal, c.heading,
                   snippet(search_index, 1, '[', ']', ' … ', 24) excerpt,
                   bm25(search_index, 3.0, 1.0) rank
            FROM search_index JOIN chunks c ON c.id = search_index.rowid
            WHERE search_index MATCH ?
            ORDER BY rank ASC, c.path ASC, c.ordinal ASC
            LIMIT ?
        """, (match, limit))
        return [Hit(row["path"], row["ordinal"], row["heading"], row["excerpt"], -row["rank"])
                for row in rows]

    def stats(self) -> dict[str, int]:
        return {
            "documents": self.db.execute("SELECT count(*) FROM documents").fetchone()[0],
            "chunks": self.db.execute("SELECT count(*) FROM chunks").fetchone()[0],
        }
