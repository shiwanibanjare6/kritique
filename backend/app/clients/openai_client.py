"""
Thin wrapper around the OpenAI-compatible Groq API.

Every agent calls `chat_json`, so the model, base URL and temperature
live in one place (app.core.config) instead of being repeated per agent.
"""

import json

from openai import AsyncOpenAI

from app.core.config import settings


_client: AsyncOpenAI | None = None


def get_llm_client() -> AsyncOpenAI:
    """Create the client once and reuse it (it holds an HTTP connection pool)."""
    global _client

    if _client is None:
        _client = AsyncOpenAI(
            api_key=settings.GROQ_API_KEY,
            base_url=settings.LLM_BASE_URL,
        )

    return _client


async def chat_json(system: str, user: str) -> dict:
    """
    Send one system + user message and return the reply parsed as JSON.

    `response_format={"type": "json_object"}` asks the model for valid JSON.
    If it still returns something unparseable, json.loads raises and the
    calling agent handles the failure.
    """
    response = await get_llm_client().chat.completions.create(
        model=settings.LLM_MODEL,
        temperature=settings.LLM_TEMPERATURE,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )

    return json.loads(response.choices[0].message.content)
