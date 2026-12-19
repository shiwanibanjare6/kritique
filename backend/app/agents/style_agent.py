from app.agents.base import LLMReviewAgent


class StyleAgent(LLMReviewAgent):
    """Looks at readability: naming, leftover debug/test code, dead or duplicated code."""

    name = "style"
