import json
import logging
from typing import Any
from redis.asyncio import Redis
from core.config import get_settings

logger = logging.getLogger(__name__)


class CacheClient:
    """
    Redis Write-Through 热缓存适配器（AD-8）：
    - 当 REDIS_URL 可达时优先命中 Redis 加速岗位规则与队列轮询；
    - 当 Redis 未启动或连接异常时静默降级回退 PostgreSQL，不抛 500。
    """

    def __init__(self) -> None:
        self._redis: Redis | None = None
        self._available: bool = False

    async def init(self) -> bool:
        url = get_settings().redis_url.strip()
        if not url:
            self._available = False
            return False
        try:
            self._redis = Redis.from_url(url, decode_responses=True, socket_connect_timeout=2.0)
            await self._redis.ping()
            self._available = True
            logger.info("Redis cache connected.")
            return True
        except Exception as exc:
            logger.warning("Redis 暂不可达，已自动降级为 PostgreSQL 直查模式: %s", exc)
            self._available = False
            if self._redis is not None:
                try:
                    await self._redis.aclose()
                except Exception:
                    pass
                self._redis = None
            return False

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
        self._available = False

    async def get_json(self, key: str) -> Any | None:
        if not self._available or self._redis is None:
            return None
        try:
            raw = await self._redis.get(key)
            return json.loads(raw) if raw else None
        except Exception:
            return None

    async def set_json(self, key: str, value: Any, ttl_seconds: int = 1800) -> None:
        if not self._available or self._redis is None:
            return
        try:
            await self._redis.set(key, json.dumps(value, ensure_ascii=False), ex=ttl_seconds)
        except Exception:
            return

    async def delete(self, key: str) -> None:
        if not self._available or self._redis is None:
            return
        try:
            await self._redis.delete(key)
        except Exception:
            return

    async def set_flag(self, key: str, ttl_seconds: int) -> None:
        if not self._available or self._redis is None:
            return
        try:
            await self._redis.set(key, "1", ex=max(1, ttl_seconds))
        except Exception:
            return

    async def exists(self, key: str) -> bool:
        if not self._available or self._redis is None:
            return False
        try:
            return bool(await self._redis.exists(key))
        except Exception:
            return False

    async def rpush_json(self, key: str, value: Any) -> bool:
        if not self._available or self._redis is None:
            return False
        try:
            await self._redis.rpush(key, json.dumps(value, ensure_ascii=False))
            return True
        except Exception:
            return False

    async def blpop_json(self, key: str, timeout: int = 1) -> Any | None:
        if not self._available or self._redis is None:
            return None
        try:
            res = await self._redis.blpop(key, timeout=timeout)
            if not res:
                return None
            _, raw = res
            return json.loads(raw)
        except Exception:
            return None

    async def llen(self, key: str) -> int:
        if not self._available or self._redis is None:
            return 0
        try:
            return int(await self._redis.llen(key))
        except Exception:
            return 0

    @property
    def is_available(self) -> bool:
        return self._available and self._redis is not None

    async def health(self) -> dict[str, object]:
        if self._redis is None:
            await self.init()
        if not self._available or self._redis is None:
            return {"connected": False, "mode": "postgres_fallback"}
        try:
            await self._redis.ping()
            return {"connected": True, "mode": "redis_write_through"}
        except Exception:
            self._available = False
            return {"connected": False, "mode": "postgres_fallback"}


cache_client = CacheClient()
