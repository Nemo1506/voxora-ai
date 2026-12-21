"""Per-tenant token-bucket rate limiter."""

from __future__ import annotations

import threading
import time

from voxora.domain.exceptions import RateLimitError


class TenantRateLimiter:
    def __init__(self, requests_per_minute: int = 120) -> None:
        self.capacity = max(10, float(requests_per_minute))
        self.refill_per_sec = self.capacity / 60.0
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}

    def check(self, tenant_id: str, cost: float = 1.0) -> None:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(tenant_id, (self.capacity, now))
            elapsed = max(0.0, now - last)
            tokens = min(self.capacity, tokens + elapsed * self.refill_per_sec)
            if tokens < cost:
                self._buckets[tenant_id] = (tokens, now)
                raise RateLimitError(f"Tenant '{tenant_id}' exceeded rate limit ({int(self.capacity)}/min).")
            self._buckets[tenant_id] = (tokens - cost, now)
