import asyncio
import time

from app.graph.graph import build_review_graph


PATCH = "@@ -1,1 +1,2 @@\n import os\n+password = \"hunter2hunter2\"\n"


def fake_llm(score: int, delay: float = 0.0):
    async def call(system: str, user: str) -> dict:
        await asyncio.sleep(delay)
        agent = system.split("You are the ")[1].split(" ")[0].lower()
        return {
            "score": score,
            "reason": f"{agent} looked at the diff",
            "strengths": [f"{agent} strength"],
            "issues": [],
        }

    return call


def test_graph_runs_all_agents_and_merges():
    graph = build_review_graph(llm=fake_llm(90))
    state = asyncio.run(graph.ainvoke({"filename": "app.py", "patch": PATCH}))

    for key in ("static", "security", "style", "architecture", "review"):
        assert key in state

    review = state["review"]
    # static agent caught the password -> security capped, changes required
    assert review["security_score"] == 40
    assert review["merge_recommendation"] == "Changes Required"
    assert review["comments"][0]["line"] == 2


def test_llm_agents_run_in_parallel():
    # Three LLM agents that each take 0.3 s should finish in well under 0.9 s.
    graph = build_review_graph(llm=fake_llm(90, delay=0.3))
    start = time.perf_counter()
    asyncio.run(graph.ainvoke({"filename": "app.py", "patch": PATCH}))
    assert time.perf_counter() - start < 0.8
