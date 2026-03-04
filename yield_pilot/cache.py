"""Redis caching layer for YieldPilot.

Provides:
  - TTL-based caching for API responses and vault data
  - Falls back to in-memory LRU if Redis is unavailable
  - Namespace-based key management
  - Automatic serialization/deserialization
"""

from __future__ import annotations

import json
import time
from collections import OrderedDict
from typing import Any

import structlog

logger = structlog.get_logger()


class InMemoryCache:
    """Simple LRU cache as fallback when Redis is unavailable."""

    def __init__(self, max_size: int = 1000):
        self._store: OrderedDict[str, tuple[Any, float]] = OrderedDict()
        self._max_size = max_size

    async def get(self, key: str) -> Any | None:
        if key in self._store:
            value, expires = self._store[key]
            if expires == 0 or time.time() < expires:
                self._store.move_to_end(key)
                return value
            else:
                del self._store[key]
        return None

    async def set(self, key: str, value: Any, ttl: int = 0) -> None:
        expires = time.time() + ttl if ttl > 0 else 0
        self._store[key] = (value, expires)
        self._store.move_to_end(key)
        # Evict old entries
        while len(self._store) > self._max_size:
            self._store.popitem(last=False)

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)

    async def clear_namespace(self, namespace: str) -> int:
        prefix = f"{namespace}:"
        keys_to_delete = [k for k in self._store if k.startswith(prefix)]
        for k in keys_to_delete:
            del self._store[k]
        return len(keys_to_delete)

    async def clear_all(self) -> None:
        self._store.clear()

    async def close(self) -> None:
        pass


class RedisCache:
    """Redis-backed cache with automatic fallback to in-memory."""

    def __init__(self, redis_url: str = "redis://localhost:6379/0"):
        self._redis_url = redis_url
        self._redis = None
        self._fallback = InMemoryCache()
        self._using_fallback = False

    async def _get_redis(self):
        """Lazy-connect to Redis."""
        if self._redis is not None:
            return self._redis
        if self._using_fallback:
            return None

        try:
            import redis.asyncio as aioredis
            self._redis = aioredis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            # Test connection
            await self._redis.ping()
            logger.info("cache.redis_connected", url=self._redis_url[:20])
            return self._redis
        except Exception as e:
            logger.warning("cache.redis_unavailable", error=str(e), fallback="in_memory")
            self._using_fallback = True
            self._redis = None
            return None

    async def get(self, key: str) -> Any | None:
        """Get a cached value by key."""
        r = await self._get_redis()
        if r:
            try:
                raw = await r.get(key)
                if raw is not None:
                    return json.loads(raw)
                return None
            except Exception:
                pass

        return await self._fallback.get(key)

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        """Set a cached value with TTL (seconds). Default 5 minutes."""
        r = await self._get_redis()
        if r:
            try:
                serialized = json.dumps(value, default=str)
                if ttl > 0:
                    await r.setex(key, ttl, serialized)
                else:
                    await r.set(key, serialized)
                return
            except Exception:
                pass

        await self._fallback.set(key, value, ttl)

    async def delete(self, key: str) -> None:
        """Delete a cached key."""
        r = await self._get_redis()
        if r:
            try:
                await r.delete(key)
                return
            except Exception:
                pass

        await self._fallback.delete(key)

    async def clear_namespace(self, namespace: str) -> int:
        """Clear all keys in a namespace (prefix:*)."""
        r = await self._get_redis()
        if r:
            try:
                pattern = f"{namespace}:*"
                keys = []
                async for key in r.scan_iter(match=pattern, count=100):
                    keys.append(key)
                if keys:
                    await r.delete(*keys)
                return len(keys)
            except Exception:
                pass

        return await self._fallback.clear_namespace(namespace)

    async def clear_all(self) -> None:
        """Clear entire cache."""
        r = await self._get_redis()
        if r:
            try:
                await r.flushdb()
                return
            except Exception:
                pass

        await self._fallback.clear_all()

    async def close(self) -> None:
        """Close Redis connection."""
        if self._redis:
            await self._redis.close()
            self._redis = None

    @property
    def is_redis(self) -> bool:
        return not self._using_fallback and self._redis is not None


# ── Cache key builders ─────────────────────────────────

def vault_key(vault_id: str) -> str:
    return f"vault:{vault_id}"


def vaults_list_key(profile: str, chain: str | None = None) -> str:
    suffix = f":{chain}" if chain else ""
    return f"vaults:{profile}{suffix}"


def prediction_key(vault_id: str) -> str:
    return f"prediction:{vault_id}"


def regime_key() -> str:
    return "regime:current"


def health_key() -> str:
    return "health:latest"


def stacking_key(profile: str) -> str:
    return f"stacking:{profile}"


# ── Default TTLs (seconds) ─────────────────────────────

TTL_VAULTS = 300       # 5 minutes
TTL_PREDICTIONS = 1800  # 30 minutes
TTL_REGIME = 900        # 15 minutes
TTL_HEALTH = 60         # 1 minute
TTL_STACKING = 600      # 10 minutes
TTL_STATS = 120         # 2 minutes


# ── Global cache singleton ─────────────────────────────

_cache: RedisCache | None = None


def get_cache() -> RedisCache:
    """Get or create the global cache instance."""
    global _cache
    if _cache is None:
        from yield_pilot.config import settings
        _cache = RedisCache(redis_url=settings.redis_url)
    return _cache
