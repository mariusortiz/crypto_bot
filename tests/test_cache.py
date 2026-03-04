"""Tests for caching layer."""

import pytest
import asyncio
from yield_pilot.cache import InMemoryCache, RedisCache


@pytest.fixture
def cache():
    return InMemoryCache(max_size=10)


class TestInMemoryCache:
    @pytest.mark.asyncio
    async def test_set_get(self, cache):
        await cache.set("key1", {"data": "value"})
        result = await cache.get("key1")
        assert result == {"data": "value"}

    @pytest.mark.asyncio
    async def test_get_missing(self, cache):
        result = await cache.get("nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_delete(self, cache):
        await cache.set("key1", "val")
        await cache.delete("key1")
        assert await cache.get("key1") is None

    @pytest.mark.asyncio
    async def test_ttl_expiry(self, cache):
        """Items with TTL=1 should expire after 1 second."""
        await cache.set("temp", "value", ttl=1)
        assert await cache.get("temp") == "value"
        await asyncio.sleep(1.1)
        assert await cache.get("temp") is None

    @pytest.mark.asyncio
    async def test_max_size_eviction(self, cache):
        """Should evict oldest entries when max_size exceeded."""
        for i in range(15):
            await cache.set(f"key_{i}", i)
        # First 5 should be evicted (max_size=10)
        assert await cache.get("key_0") is None
        assert await cache.get("key_4") is None
        # Last 10 should still be present
        assert await cache.get("key_5") == 5
        assert await cache.get("key_14") == 14

    @pytest.mark.asyncio
    async def test_clear_namespace(self, cache):
        await cache.set("vault:1", "a")
        await cache.set("vault:2", "b")
        await cache.set("health:1", "c")
        removed = await cache.clear_namespace("vault")
        assert removed == 2
        assert await cache.get("vault:1") is None
        assert await cache.get("vault:2") is None
        assert await cache.get("health:1") == "c"

    @pytest.mark.asyncio
    async def test_clear_all(self, cache):
        await cache.set("k1", "v1")
        await cache.set("k2", "v2")
        await cache.clear_all()
        assert await cache.get("k1") is None
        assert await cache.get("k2") is None

    @pytest.mark.asyncio
    async def test_complex_values(self, cache):
        """Should handle complex nested objects."""
        data = {
            "vaults": [{"id": 1, "apy": 12.5}],
            "count": 1,
            "nested": {"deep": True},
        }
        await cache.set("complex", data)
        result = await cache.get("complex")
        assert result == data

    @pytest.mark.asyncio
    async def test_no_ttl_persists(self, cache):
        """Items without TTL should persist."""
        await cache.set("permanent", "value", ttl=0)
        result = await cache.get("permanent")
        assert result == "value"


class TestRedisCache:
    @pytest.mark.asyncio
    async def test_fallback_to_memory(self):
        """Should fall back to in-memory when Redis unavailable."""
        cache = RedisCache("redis://localhost:59999/0")  # Bad port
        await cache.set("test", "value")
        result = await cache.get("test")
        assert result == "value"
        assert not cache.is_redis
        await cache.close()
