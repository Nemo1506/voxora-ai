"""Stateful per-provider Circuit Breaker (CLOSED / OPEN / HALF_OPEN) with fault injection."""

from __future__ import annotations

import threading
import time
from enum import Enum
from typing import Any

from voxora.domain.exceptions import CircuitOpenError
from voxora.observability.metrics import metrics


class BreakerState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 2,
        recovery_timeout_s: float = 20.0,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout_s = recovery_timeout_s
        self._lock = threading.Lock()
        self._state: BreakerState = BreakerState.CLOSED
        self._failure_count: int = 0
        self._opened_at: float = 0.0
        self._total_failures: int = 0
        self._total_successes: int = 0
        self._total_failovers: int = 0
        self._last_error: str = ""
        self._injected_faults: int = 0

    @property
    def state(self) -> BreakerState:
        with self._lock:
            self._maybe_transition_half_open_unlocked()
            return self._state

    def _maybe_transition_half_open_unlocked(self) -> None:
        if self._state == BreakerState.OPEN:
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout_s:
                self._state = BreakerState.HALF_OPEN

    def before_call(self) -> None:
        with self._lock:
            self._maybe_transition_half_open_unlocked()
            if self._state == BreakerState.OPEN:
                self._total_failovers += 1
                metrics.inc("voxora_provider_failovers_total", labels={"stage": self.name})
                raise CircuitOpenError(f"Circuit breaker OPEN for stage '{self.name}'.")
            if self._injected_faults > 0:
                self._injected_faults -= 1
                self._record_failure_unlocked("Synthetic fault injected by operator")
                self._total_failovers += 1
                metrics.inc("voxora_provider_failovers_total", labels={"stage": self.name})
                raise RuntimeError(f"Synthetic fault injected for stage '{self.name}'")

    def record_success(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._total_successes += 1
            self._state = BreakerState.CLOSED

    def record_failure(self, err: str) -> None:
        with self._lock:
            self._record_failure_unlocked(err)

    def _record_failure_unlocked(self, err: str) -> None:
        self._failure_count += 1
        self._total_failures += 1
        self._last_error = err[:240]
        if self._state == BreakerState.HALF_OPEN or self._failure_count >= self.failure_threshold:
            self._state = BreakerState.OPEN
            self._opened_at = time.monotonic()

    def inject_fault(self, count: int = 2, trip_immediately: bool = True) -> None:
        with self._lock:
            self._injected_faults += max(0, count)
            if trip_immediately:
                self._failure_count = self.failure_threshold
                self._state = BreakerState.OPEN
                self._opened_at = time.monotonic()
                self._last_error = "Operator fault injection tripped breaker OPEN"

    def reset(self) -> None:
        with self._lock:
            self._state = BreakerState.CLOSED
            self._failure_count = 0
            self._opened_at = 0.0
            self._injected_faults = 0
            self._last_error = ""

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._maybe_transition_half_open_unlocked()
            cooldown_left = 0.0
            if self._state == BreakerState.OPEN:
                cooldown_left = max(0.0, self.recovery_timeout_s - (time.monotonic() - self._opened_at))
            return {
                "name": self.name,
                "state": self._state.value,
                "failure_count": self._failure_count,
                "failure_threshold": self.failure_threshold,
                "recovery_timeout_s": self.recovery_timeout_s,
                "cooldown_remaining_s": round(cooldown_left, 1),
                "total_successes": self._total_successes,
                "total_failures": self._total_failures,
                "total_failovers": self._total_failovers,
                "last_error": self._last_error,
            }
