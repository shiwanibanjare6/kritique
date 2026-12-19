from app.agents.base import LLMReviewAgent


class SecurityAgent(LLMReviewAgent):
    """Looks for secrets, injection risks, unsafe configuration and missing input validation."""

    name = "security"
