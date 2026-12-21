"""SessionCache abstraction: Redis production adapter with TTL in-memory fallback."""

from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from typing import Any


class SessionCache(ABC):
    backend_name: str

    @abstractmethod
    def get(self, session_id: str) -> dict[str, Any] | None:
        ...

    @abstractmethod
    def set(self, session_id: str, value: dict[str, Any], ttl_s: int = 3600) -> None:
        ...

    @abstractmethod
    def delete(self, session_id: str) -> None:
        ...


class MemorySessionCache(SessionCache):
    backend_name = "memory-ttl-cache"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, dict[str, Any]]] = {}

    def get(self, session_id: str) -> dict[str, Any] | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(session_id)
            if not entry:
                return None
            exp, val = entry
            if now >= exp:
                del self._store[session_id]
                return None
            return dict(val)

    def set(self, session_id: str, value: dict[str, Any], ttl_s: int = 3600) -> None:
        with self._lock:
            self._store[session_id] = (time.monotonic() + ttl_s, dict(value))

    def delete(self, session_id: str) -> None:
        with self._lock:
            self._store.pop(session_id, None)


class RedisSessionCache(SessionCache):
    backend_name = "redis"

    def __init__(self, redis_url: str) -> None:
        import redis  # type: ignore[import-not-found]

        self._client = redis.Redis.from_url(redis_url, decode_responses=True)

    def get(self, session_id: str) -> dict[str, Any] | None:
        raw = self._client.get(f"voxora:session:{session_id}")
        return json.loads(raw) if raw else None

    def set(self, session_id: str, value: dict[str, Any], ttl_s: int = 3600) -> None:
        self._client.setex(f"voxora:session:{session_id}", ttl_s, json.dumps(value, ensure_ascii=False))

    def delete(self, session_id: str) -> None:
        self._client.delete(f"voxora:session:{session_id}")


def create_session_cache(redis_url: str = "") -> SessionCache:
    if redis_url.strip():
        try:
            cache = RedisSessionCache(redis_url.strip())
            cache.set("__ping__", {"ok": True}, ttl_s=5)
            return cache
        except Exception:
            pass
    return MemorySessionCache()
