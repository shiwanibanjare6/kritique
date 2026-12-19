"""
LangGraph multi-agent review graph (one file at a time).

            ┌──> static ───────┐
            ├──> security ─────┤
    START ──┤                  ├──> merge ──> END
            ├──> style ────────┤
            └──> architecture ─┘

The four agent nodes have no edges between them, so LangGraph runs them in
the same step, concurrently. The merge node has an edge from each of them,
so it only runs once all four have finished.
"""

from langgraph.graph import END, START, StateGraph

from app.agents.architecture_agent import ArchitectureAgent
from app.agents.base import LLMCall
from app.agents.security_agent import SecurityAgent
from app.agents.static_agent import StaticAgent
from app.agents.style_agent import StyleAgent
from app.graph.nodes import make_agent_node, merge_node
from app.graph.state import ReviewState


def build_review_graph(llm: LLMCall | None = None, agents: list | None = None):
    """
    Build and compile the graph.

    `llm` lets tests and the eval script plug in a fake or different model.
    `agents` lets you run a subset (e.g. only the static agent).
    """
    if agents is None:
        agents = [
            StaticAgent(),
            SecurityAgent(llm=llm),
            StyleAgent(llm=llm),
            ArchitectureAgent(llm=llm),
        ]

    graph = StateGraph(ReviewState)

    for agent in agents:
        graph.add_node(agent.name, make_agent_node(agent))
        graph.add_edge(START, agent.name)   # fan-out: all agents start together
        graph.add_edge(agent.name, "merge")  # fan-in: merge waits for all of them

    graph.add_node("merge", merge_node)
    graph.add_edge("merge", END)

    return graph.compile()


_default_graph = None


async def review_file(filename: str, patch: str) -> dict:
    """Run the full multi-agent review for one file and return the merged review."""
    global _default_graph

    if _default_graph is None:
        _default_graph = build_review_graph()

    final_state = await _default_graph.ainvoke({"filename": filename, "patch": patch})
    return final_state["review"]
