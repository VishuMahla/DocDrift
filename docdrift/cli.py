"""Command-line interface for incremental document retrieval."""
import argparse
from dataclasses import asdict
import json
import sys
from .benchmark import evaluate
from .index import KnowledgeIndex
from .web import serve


def parser():
    p = argparse.ArgumentParser(prog="docdrift", description="Incremental local document search.")
    p.add_argument("--db", default="docdrift.sqlite", help="SQLite database path")
    sub = p.add_subparsers(dest="command", required=True)
    sync = sub.add_parser("sync", help="Add, update and delete documents from the index")
    sync.add_argument("directory")
    query = sub.add_parser("search", help="Rank matching chunks")
    query.add_argument("query")
    query.add_argument("--limit", type=int, default=5)
    sub.add_parser("stats", help="Show index statistics")
    bench = sub.add_parser("benchmark", help="Run synthetic retrieval quality benchmark")
    bench.add_argument("case_file")
    bench.add_argument("--limit", type=int, default=5)
    web = sub.add_parser("serve", help="Open the read-only local search UI")
    web.add_argument("--port", type=int, default=8000)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "serve":
            serve(args.db, args.port)
            return 0
        with KnowledgeIndex(args.db) as index:
            if args.command == "sync":
                result = asdict(index.sync(args.directory))
            elif args.command == "search":
                result = [asdict(hit) for hit in index.search(args.query, args.limit)]
            elif args.command == "stats":
                result = index.stats()
            else:
                result = evaluate(index, args.case_file, args.limit)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (ValueError, OSError, RuntimeError, UnicodeError) as error:
        print(f"DocDrift: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
