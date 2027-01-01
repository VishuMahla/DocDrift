"""Evaluate document retrieval (not AI model outputs) against synthetic cases."""
from __future__ import annotations
import json
import statistics
import time
from pathlib import Path
from .index import KnowledgeIndex


def evaluate(index: KnowledgeIndex, case_file: Path | str, k: int = 5) -> dict:
    cases = json.loads(Path(case_file).read_text(encoding="utf-8"))
    if not cases:
        raise ValueError("Benchmark requires one or more query cases.")
    rows, latencies = [], []
    for case in cases:
        expected = set(case["expected_docs"])
        if not expected:
            raise ValueError("Every benchmark query needs an expected document.")
        started = time.perf_counter()
        results = index.search(case["query"], k)
        latencies.append((time.perf_counter() - started) * 1000)
        paths = list(dict.fromkeys(hit.path for hit in results))
        rank = next((i for i, path in enumerate(paths, 1) if path in expected), None)
        rows.append({
            "query": case["query"],
            "hit": rank is not None,
            "reciprocal_rank": 1 / rank if rank else 0,
            "recall": len(expected.intersection(paths)) / len(expected),
            "returned_docs": paths,
        })
    return {
        "queries": len(rows),
        "chunk_limit": k,
        "hit_rate": statistics.mean(r["hit"] for r in rows),
        "mean_reciprocal_rank": statistics.mean(r["reciprocal_rank"] for r in rows),
        "mean_recall": statistics.mean(r["recall"] for r in rows),
        "mean_latency_ms": round(statistics.mean(latencies), 3),
        "p95_latency_ms": round(sorted(latencies)[max(0, (95 * len(latencies) + 99)//100 - 1)], 3),
        "cases": rows,
    }
