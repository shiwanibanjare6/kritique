"""
Evaluation pipeline for the multi-agent reviewer.

cases.json holds small diffs with issues planted on purpose ("expected"
categories), plus clean diffs that should get no warning/critical issues.

For every case we run the LangGraph review and compare the issue categories
it reports with the expected ones.

Metrics
- detection rate: share of seeded issues whose category was reported
- per-category recall: same, split by category
- false-positive rate: share of clean diffs that got at least one
  warning or critical issue
- median latency per file

Usage (from the backend/ folder):
    python -m eval.run_eval                 # full multi-agent review, needs GROQ_API_KEY
    python -m eval.run_eval --static-only   # only the rule-based agent, no API key needed
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.agents.static_agent import StaticAgent  # noqa: E402
from app.graph.graph import build_review_graph  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent


async def run_case(graph, case: dict) -> dict:
    start = time.perf_counter()
    state = await graph.ainvoke({"filename": case["filename"], "patch": case["patch"]})
    latency = time.perf_counter() - start

    review = state["review"]
    reported = {i["category"] for i in review["issues"]}
    serious = [i for i in review["issues"] if i["severity"] in ("warning", "critical")]
    failed_agents = [name for name, r in review["agents"].items() if r.get("error")]

    return {
        "id": case["id"],
        "expected": case["expected"],
        "reported": sorted(reported),
        "found": [c for c in case["expected"] if c in reported],
        "missed": [c for c in case["expected"] if c not in reported],
        "false_positive": (not case["expected"]) and bool(serious),
        "final_score": review["final_score"],
        "recommendation": review["merge_recommendation"],
        "failed_agents": failed_agents,
        "latency_s": round(latency, 3),
    }


def summarise(results: list[dict]) -> dict:
    seeded = [r for r in results if r["expected"]]
    clean = [r for r in results if not r["expected"]]

    total_expected = sum(len(r["expected"]) for r in seeded)
    total_found = sum(len(r["found"]) for r in seeded)

    per_category = defaultdict(lambda: [0, 0])  # category -> [found, expected]
    for r in seeded:
        for c in r["expected"]:
            per_category[c][1] += 1
            if c in r["found"]:
                per_category[c][0] += 1

    return {
        "cases": len(results),
        "seeded_cases": len(seeded),
        "clean_cases": len(clean),
        "detection_rate": round(total_found / total_expected, 3) if total_expected else None,
        "issues_found": f"{total_found}/{total_expected}",
        "false_positive_rate": round(sum(r["false_positive"] for r in clean) / len(clean), 3) if clean else None,
        "cases_with_agent_errors": sum(1 for r in results if r["failed_agents"]),
        "median_latency_s": round(statistics.median(r["latency_s"] for r in results), 3),
        "per_category_recall": {c: f"{f}/{e}" for c, (f, e) in sorted(per_category.items())},
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--static-only", action="store_true", help="run only the rule-based agent (no LLM)")
    args = parser.parse_args()

    cases = json.loads((EVAL_DIR / "cases.json").read_text(encoding="utf-8"))
    graph = build_review_graph(agents=[StaticAgent()]) if args.static_only else build_review_graph()

    results = []
    for case in cases:  # one at a time to stay inside the free-tier rate limit
        results.append(await run_case(graph, case))

    mode = "static-only" if args.static_only else "multi-agent"
    summary = summarise(results)

    report = {
        "mode": mode,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": summary,
        "results": results,
    }
    out_file = EVAL_DIR / f"results_{mode}.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\nMode: {mode}")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    print("\nMissed:")
    for r in results:
        if r["missed"]:
            print(f"  {r['id']}: expected {r['missed']}, reported {r['reported']}")
    print("\nFalse positives on clean diffs:")
    for r in results:
        if r["false_positive"]:
            print(f"  {r['id']}: reported {r['reported']}")
    print(f"\nFull results written to {out_file.relative_to(BACKEND_DIR)}")


if __name__ == "__main__":
    asyncio.run(main())
