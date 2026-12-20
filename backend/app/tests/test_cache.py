import asyncio

from app.core import cache as cache_module
from app.core.cache import ReviewCache, review_cache_key
from app.services import ai_review_service


class FakeRedis:
    """Minimal in-memory stand-in for redis.asyncio (get / set with expiry)."""

    def __init__(self):
        self.store = {}
        self.ttls = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value
        self.ttls[key] = ex


def make_cache():
    cache = ReviewCache(url=None)
    cache.client = FakeRedis()
    return cache


def test_key_changes_when_diff_changes():
    a = review_cache_key("app.py", "+x = 1", model="m")
    b = review_cache_key("app.py", "+x = 2", model="m")
    c = review_cache_key("app.py", "+x = 1", model="other-model")

    assert a != b
    assert a != c
    assert a == review_cache_key("app.py", "+x = 1", model="m")


def test_cache_disabled_without_redis_url():
    cache = ReviewCache(url=None)

    assert cache.enabled is False
    assert asyncio.run(cache.get("a.py", "+x")) is None


def test_second_review_of_same_diff_is_a_cache_hit(monkeypatch):
    cache = make_cache()
    calls = []

    async def fake_review_file(filename, patch):
        calls.append(filename)
        return {"summary": "ok", "final_score": 90, "agents": {"security": {"error": None}}}

    monkeypatch.setattr(cache_module, "_review_cache", cache)
    monkeypatch.setattr(ai_review_service, "get_review_cache", lambda: cache)
    monkeypatch.setattr(ai_review_service, "review_file", fake_review_file)

    service = ai_review_service.AIReviewService()

    first = asyncio.run(service.review_code("app.py", "@@ -0,0 +1 @@\n+x = 1\n", source="x = 1\n"))
    second = asyncio.run(service.review_code("app.py", "@@ -0,0 +1 @@\n+x = 1\n", source="x = 1\n"))

    assert calls == ["app.py"]          # the LLM pipeline ran only once
    assert first["cached"] is False
    assert second["cached"] is True
    assert second["structure"]["parsed"] is True
    assert list(cache.client.ttls.values()) == [7 * 24 * 60 * 60]


def test_failed_review_is_not_cached(monkeypatch):
    cache = make_cache()

    async def failing_review_file(filename, patch):
        return {"summary": "x", "agents": {"security": {"error": "RateLimitError"}}}

    monkeypatch.setattr(ai_review_service, "get_review_cache", lambda: cache)
    monkeypatch.setattr(ai_review_service, "review_file", failing_review_file)

    asyncio.run(ai_review_service.AIReviewService().review_code("a.py", "+x"))

    assert cache.client.store == {}
