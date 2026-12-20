import json

from app.agents.static_agent import added_lines
from app.clients.openai_client import get_llm_client
from app.core.cache import get_review_cache
from app.core.config import settings
from app.graph.graph import review_file
from app.utils.ast_parser import analyze_python_source, is_python_file


class AIReviewService:
    """
    Entry point used by the webhook service.

    - review_code: runs the LangGraph multi-agent review for one file
      (served from the Redis cache when the same diff was reviewed before),
      plus AST structure analysis for Python files.
    - review_pull_request: one extra LLM call that turns all file reviews
      into a single PR-level verdict.
    """

    async def review_code(
        self,
        filename: str,
        patch: str | None,
        source: str | None = None,
    ) -> dict:
        """
        `source` is the full new content of the file (used for AST analysis).
        """

        if not patch:
            # GitHub sends no patch for binary files, very large diffs and pure renames.
            return {
                "skipped": True,
                "summary": "No text diff available (binary, renamed or very large file); not reviewed.",
                "security_score": None,
                "style_score": None,
                "architecture_score": None,
                "final_score": None,
                "risk_level": "Low",
                "merge_recommendation": "Ready to Merge",
                "strengths": [],
                "weaknesses": [],
                "comments": [],
                "issues": [],
                "agents": {},
                "structure": None,
                "cached": False,
            }

        cache = get_review_cache()

        review = await cache.get(filename, patch)

        if review is not None:
            review["cached"] = True
        else:
            review = await review_file(filename, patch)
            review["cached"] = False

            # Never cache a review where an agent failed (e.g. a Groq timeout),
            # otherwise the failure would be served for the whole TTL.
            agent_failed = any(
                isinstance(result, dict) and result.get("error")
                for result in review.get("agents", {}).values()
            )

            if not agent_failed:
                await cache.set(filename, patch, review)

        # AST analysis is cheap and depends on the full file, so it is
        # always computed fresh and never cached.
        review["structure"] = None

        if source is not None and is_python_file(filename):
            changed = {line for line, _ in added_lines(patch)}
            review["structure"] = analyze_python_source(source, changed)

        return review

    async def review_pull_request(
        self,
        summaries: list[str],
    ) -> dict:

        prompt = f"""
You are now reviewing the ENTIRE Pull Request.

Below are the AI reviews generated for every changed file.

{chr(10).join(summaries)}

Your task is NOT to review individual files again.

Instead evaluate the WHOLE Pull Request.

Think like a Senior Engineering Manager deciding whether to approve the PR.

Provide:


1. A concise overall summary of the Pull Request.
2. Overall merge recommendation.
3. Overall project quality.
4. Overall risk.
5. Biggest strengths.
6. Biggest weaknesses.

Return ONLY JSON.

{{
    "summary": "Detailed overall assessment of the Pull Request.",
    
    "merge_recommendation":"Ready to Merge | Merge After Minor Changes | Changes Required",

    "risk_level":"Low | Medium | High",

    "strengths":[
        "...",
        "...",
        "..."
    ],

    "weaknesses":[
        "...",
        "...",
        "..."
    ]
}}

Rules:

- Consider the entire PR.
- Do not mention filenames.
- Do not repeat file summaries.
- Give practical strengths and weaknesses.
- Recommend "Ready to Merge" only if the PR is production ready.
"""

        response = await get_llm_client().chat.completions.create(
            model=settings.LLM_MODEL,
            temperature=settings.LLM_TEMPERATURE,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a Staff Software Engineer performing a final Pull Request approval."
                    ),
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
        )

        content = response.choices[0].message.content

        try:
            return json.loads(content)

        except Exception:

            return {
                "summary": "Unable to generate an overall Pull Request assessment.",
                "merge_recommendation": "Merge After Minor Changes",
                "risk_level": "Low",
                "strengths": [],
                "weaknesses": [],
            }