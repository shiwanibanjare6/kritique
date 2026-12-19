"""
Redis cache for AI file reviews.

LLM calls are the slowest and most expensive step. When a developer pushes
a new commit, most files in the PR are usually unchanged, so their review
would be exactly the same. We cache each file's review in Redis.

Cache key = SHA-256 of (model name + filename + diff).
- Same diff  -> same key -> cache hit, no LLM call.
- Diff changes -> new key automatically, so a stale review is never reused
  (no manual cache invalidation needed).
- Model changes -> new key, so switching models gives fresh reviews.

Entries expire after a TTL (7 days) so Redis does not grow forever.

If REDIS_URL is empty or Redis is down, every method quietly does nothing:
the review still works, it is just not cached.
"""

import hashlib
import json
import logging

from app.core.config import settings

try:
    from redis import asyncio as aioredis
except ImportError:  # redis package not installed
    aioredis = None


logger = logging.getLogger(__name__)

CACHE_PREFIX = "kritique:file_review:v1:"
DEFAULT_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days


def review_cache_key(filename: str, patch: str, model: str | None = None) -> str:
    model = model or settings.LLM_MODEL
    digest = hashlib.sha256(f"{model}\n{filename}\n{patch}".encode("utf-8")).hexdigest()
    return CACHE_PREFIX + digest


class ReviewCache:

    def __init__(self, url: str | None, ttl_seconds: int = DEFAULT_TTL_SECONDS):
        self.ttl_seconds = ttl_seconds
        self.client = None

        if url and aioredis is not None:
            self.client = aioredis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )

    @property
    def enabled(self) -> bool:
        return self.client is not None

    async def get(self, filename: str, patch: str) -> dict | None:
        if not self.enabled:
            return None

        try:
            raw = await self.client.get(review_cache_key(filename, patch))
        except Exception as exc:
            logger.warning("Redis GET failed, skipping cache: %s", exc)
            return None

        if raw is None:
            return None

        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None

    async def set(self, filename: str, patch: str, review: dict) -> None:
        if not self.enabled:
            return

        try:
            await self.client.set(
                review_cache_key(filename, patch),
                json.dumps(review),
                ex=self.ttl_seconds,
            )
        except Exception as exc:
            logger.warning("Redis SET failed, review not cached: %s", exc)


_review_cache: ReviewCache | None = None


def get_review_cache() -> ReviewCache:
    """Create the cache client once and reuse it (it holds a connection pool)."""
    global _review_cache

    if _review_cache is None:
        _review_cache = ReviewCache(settings.REDIS_URL)

    return _review_cache
