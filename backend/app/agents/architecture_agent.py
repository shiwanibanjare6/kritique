from app.agents.base import LLMReviewAgent


class ArchitectureAgent(LLMReviewAgent):
    """Looks at structure: coupling, error handling, separation of concerns, performance."""

    name = "architecture"
