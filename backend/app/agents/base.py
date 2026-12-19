"""
Shared pieces for every review agent.

Each agent looks at ONE file's git diff from ONE angle (security, style,
architecture or static rules) and returns an AgentResult dict:

    {
        "agent": "security",
        "score": 0-100 or None if the agent failed,
        "reason": "one-paragraph explanation",
        "strengths": ["..."],
        "issues": [
            {"line": 12, "severity": "critical", "category": "hardcoded_secret",
             "comment": "API key committed in plain text."}
        ],
        "error": None or "error message",
    }

Keeping one result shape lets the merge step treat LLM agents and the
rule-based agent the same way.
"""

from pathlib import Path
from typing import Awaitable, Callable


SEVERITIES = ("info", "warning", "critical")

# Fixed issue taxonomy. Agents must tag every issue with one of these, which
# is what makes automatic evaluation possible (see backend/eval/).
CATEGORIES = (
    "hardcoded_secret",
    "injection",
    "insecure_config",
    "debug_statement",
    "todo_fixme",
    "missing_validation",
    "poor_error_handling",
    "bad_naming",
    "dead_code",
    "duplicate_code",
    "tight_coupling",
    "performance",
    "other",
)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# Signature of the LLM call: (system_prompt, user_prompt) -> parsed JSON dict.
# Injected so tests and the evaluation script can swap in a fake model.
LLMCall = Callable[[str, str], Awaitable[dict]]


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}_prompt.txt").read_text(encoding="utf-8").strip()


def clamp_score(value) -> int | None:
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return None


def normalize_issue(raw: dict) -> dict | None:
    """Coerce one model-produced issue into the fixed shape, or drop it."""
    if not isinstance(raw, dict):
        return None

    comment = str(raw.get("comment", "")).strip()
    if not comment:
        return None

    severity = str(raw.get("severity", "info")).lower()
    if severity not in SEVERITIES:
        severity = "info"

    category = str(raw.get("category", "other")).lower()
    if category not in CATEGORIES:
        category = "other"

    try:
        line = int(raw.get("line"))
        if line < 1:
            line = None
    except (TypeError, ValueError):
        line = None

    return {
        "line": line,
        "severity": severity,
        "category": category,
        "comment": comment,
    }


def empty_result(agent: str, error: str | None = None) -> dict:
    return {
        "agent": agent,
        "score": None,
        "reason": "",
        "strengths": [],
        "issues": [],
        "error": error,
    }


class LLMReviewAgent:
    """
    An agent = a focus prompt + the shared output contract + an LLM call.

    Subclasses only set `name` (which also selects prompts/<name>_prompt.txt).
    """

    name: str = "base"

    def __init__(self, llm: LLMCall | None = None) -> None:
        if llm is None:
            # Imported lazily so tests never need an API key.
            from app.clients.openai_client import chat_json

            llm = chat_json

        self.llm = llm
        self.focus = load_prompt(self.name)

    def system_prompt(self) -> str:
        return (
            f"You are the {self.name.upper()} reviewer in a team of AI code "
            "reviewers. Other agents cover the other areas, so stay strictly "
            "inside your own focus.\n\n"
            f"{self.focus}"
        )

    def user_prompt(self, filename: str, patch: str) -> str:
        categories = ", ".join(CATEGORIES)

        return f"""Review ONLY the git diff below. Lines starting with "+" were added,
lines starting with "-" were removed.

Filename: {filename}

Git diff:
{patch}

Return ONLY valid JSON in exactly this shape:
{{
  "score": 0-100 (100 = no problems in your area),
  "reason": "2-3 sentences that mention the actual changed code",
  "strengths": ["..."],
  "issues": [
    {{
      "line": <line number in the NEW file, or null>,
      "severity": "info | warning | critical",
      "category": "one of: {categories}",
      "comment": "specific, actionable fix"
    }}
  ]
}}

Rules:
- Do NOT invent issues. If your area has no problems, return an empty "issues" list and a high score.
- Only mention code that appears in the diff.
- "critical" = must fix before merge; "warning" = should fix; "info" = suggestion.
"""

    async def review(self, filename: str, patch: str) -> dict:
        try:
            raw = await self.llm(self.system_prompt(), self.user_prompt(filename, patch))
        except Exception as exc:  # network error, rate limit, invalid JSON...
            return empty_result(self.name, error=f"{type(exc).__name__}: {exc}")

        if not isinstance(raw, dict):
            return empty_result(self.name, error="Model did not return a JSON object")

        issues = [i for i in (normalize_issue(x) for x in raw.get("issues", []) or []) if i]

        return {
            "agent": self.name,
            "score": clamp_score(raw.get("score")),
            "reason": str(raw.get("reason", "")).strip(),
            "strengths": [str(s) for s in (raw.get("strengths") or [])][:5],
            "issues": issues,
            "error": None,
        }
