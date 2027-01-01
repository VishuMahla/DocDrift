# DocDrift

**Incremental document search with traceable source chunks.** A local Python project that demonstrates the retrieval layer behind a knowledge-base assistant: detect changes, index passages, rank text matches, and measure retrieval quality. No API keys, cloud account, model training, or third-party personal data are required.

The initial implementation is an **AI-assisted starter**, created in January 2027 for hands-on portfolio development. It uses only fictional documentation. It is not a claim of prior production deployment, employer work, or independently authored code. Treat the benchmark as a smoke test on a tiny synthetic corpus, not evidence of production accuracy.

## Architecture

```text
Markdown / text directory
          │
          ▼
SHA-256 change detection ── unchanged files skipped
          │
          ▼
Heading-aware chunks with bounded overlap
          │           │
          ▼           ▼
 SQLite documents + chunks and FTS5 index
          │
          ├── Search CLI: ranked chunks + source paths
          ├── Local web UI / JSON search endpoint
          └── Retrieval benchmark: hit rate, recall, MRR, latency
```

A single transaction replaces old chunks for modified documents and removes deleted documents. SQLite triggers keep the FTS index synchronized. Search uses BM25 with a higher heading weight; all query terms are tokenized and passed through parameterized SQL. Source paths, headings and ordinal numbers make results easy to inspect.

## Quick start

Requirements: Python 3.10+ with SQLite's FTS5 extension (included in many standard Python installations). The project requires no third-party Python packages.

```bash
python -m docdrift sync sample_docs
python -m docdrift search "VPN certificate"
python -m docdrift stats
python -m docdrift benchmark benchmark_cases.json
python -m docdrift serve --port 8000
```

Visit http://127.0.0.1:8000 to search the sample index. The web interface binds to localhost only. The JSON endpoint is `/api/search?q=VPN`.

To use a different index, put the database option **before** the subcommand:

```bash
python -m docdrift --db my_index.sqlite sync sample_docs
```

If you prefer an installed CLI, use `python -m pip install -e .` (the source also runs uninstalled as above).

## Verify incremental indexing

1. Index the sample directory. Six documents and twelve chunks should appear.
2. Run sync again; unchanged files are skipped.
3. Copy the sample directory to a temporary location and use a new database. Edit a heading or paragraph, then sync again. The old text should stop appearing in results.
4. Delete a sample document and sync; verify that no stale chunks remain.

Do not point a database at a different source directory. The index records its original root so accidental cross-directory syncs cannot wipe existing data.

## Quality checks

Run:

```bash
python -m unittest discover -s tests -v
```

Nine automated tests cover incremental update/delete, ranking, safe query tokenization, invalid-file rollback, wrong-root protection, chunk overlap, fenced code, and the local HTTP search endpoint.

The eight-query synthetic benchmark reports:

- **Hit rate:** fraction of queries retrieving at least one expected document.
- **Recall:** fraction of expected documents retrieved among the returned chunks.
- **MRR:** average reciprocal rank of the first expected document, after deduplicating document paths.
- **Latency:** mean and nearest-rank p95 search duration on the current machine.

The initial smoke test retrieved the expected document first for all eight intentionally simple queries. The tiny corpus and hand-authored questions make that an illustrative result only; expand the corpus and use unseen queries before drawing quality conclusions.

## Limitations

- Lexical BM25 search, not embeddings, semantic search, or generative answers. Synonyms and paraphrases may not match.
- Whitespace-based long-section chunks; not model-specific tokenization.
- Markdown and UTF-8 plaintext only, capped at 1 MB per file. No PDF extraction or remote ingestion.
- Local demo, not a production, multi-tenant service. No login, cloud deployment, or sensitive document processing.
- Complete source walk for each sync; unchanged content avoids database writes, but large corpora need a streaming/change-event strategy.

## Hands-on extension roadmap

Choose one of these genuine next steps yourself:

1. **Mixed query test set.** Add twelve synthetic queries with paraphrases, ambiguous terms, and genuinely unanswerable requests, then compare top-3 and top-5 recall. Document what fails.
2. **Change audit log.** Add a versioned sync history table showing timestamp, filename, old hash, new hash and operation. Test rollback and multiple updates to a file.
3. **Incremental indexing performance.** Generate a large synthetic corpus, compare a full reindex with a one-file change, and record reproducible run conditions and measured results.
4. **Search filters.** Add category or source-folder filters without accepting untrusted SQL/FTS expressions. Test filtering and search together.

These features will make this a living learning project rather than a one-off generated repository.

## Layout

```text
docdrift/
    __main__.py       # python -m docdrift
    cli.py           # CLI
    index.py         # document sync, parsing, FTS5 and ranked retrieval
    benchmark.py     # retrieval-only evaluation
    web.py           # local read-only search UI
sample_docs/         # entirely fictional guide documents
tests/               # regression and HTTP integration tests
benchmark_cases.json # synthetic query judgments
```

Use only synthetic/public-safe sample documents. Do not commit database files, credentials, or employer/client materials. If you intend to distribute this project publicly, choose an appropriate license after reviewing ownership and applicable terms.
