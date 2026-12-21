"""OpenTelemetry-compatible tracing with in-memory waterfall ring buffer."""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import trace

tracer = trace.get_tracer("voxora")


class SpanRecorder:
    """Keeps recent spans for live inspection in the Distributed Telemetry UI."""

    def __init__(self, maxlen: int = 200) -> None:
        self._lock = threading.Lock()
        self._spans: deque[dict[str, Any]] = deque(maxlen=maxlen)

    def record(self, span_data: dict[str, Any]) -> None:
        with self._lock:
            self._spans.appendleft(span_data)

    def recent(self, limit: int = 60, trace_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._spans)
        if trace_id:
            items = [s for s in items if s.get("trace_id") == trace_id]
        return items[:limit]


span_recorder = SpanRecorder()


def new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


@contextmanager
def traced_span(
    name: str,
    *,
    trace_id: str | None = None,
    attributes: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    tid = trace_id or new_trace_id()
    sid = uuid.uuid4().hex[:8]
    start_ns = time.perf_counter()
    start_wall = time.time()
    meta: dict[str, Any] = {
        "trace_id": tid,
        "span_id": sid,
        "name": name,
        "status": "OK",
        "start_ts": round(start_wall, 3),
        "attributes": dict(attributes or {}),
    }
    try:
        with tracer.start_as_current_span(name):
            yield meta
    except Exception as exc:
        meta["status"] = "ERROR"
        meta["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        meta["duration_ms"] = round((time.perf_counter() - start_ns) * 1000, 2)
        span_recorder.record(meta)
