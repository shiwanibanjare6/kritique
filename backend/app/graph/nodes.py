from app.agents.merge_agent import merge_reviews
from app.graph.state import ReviewState


AGENT_KEYS = ("static", "security", "style", "architecture")


def make_agent_node(agent):
    """Wrap an agent so LangGraph can call it: read the diff from state, write the result under the agent's name."""

    async def node(state: ReviewState) -> dict:
        result = await agent.review(state["filename"], state["patch"])
        return {agent.name: result}

    node.__name__ = f"{agent.name}_node"
    return node


async def merge_node(state: ReviewState) -> dict:
    results = {key: state.get(key, {}) for key in AGENT_KEYS}
    return {"review": merge_reviews(state["filename"], results)}
