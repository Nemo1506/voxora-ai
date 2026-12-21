"""Thread-safe Prometheus exposition registry (zero external dependency)."""

from __future__ import annotations

import math
import threading
from collections import defaultdict


def _escape_label(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _fmt_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    body = ",".join(f'{k}="{_escape_label(v)}"' for k, v in labels)
    return "{" + body + "}"


class MetricsRegistry:
    """Tracks counters, gauges, and latency histograms with P50/P95/P99 snapshots."""

    DEFAULT_BUCKETS = (10, 25, 50, 100, 250, 500, 1000, 1500, 2500, 5000)

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._hist_samples: dict[str, list[float]] = defaultdict(list)
        self._hist_buckets: dict[tuple[str, tuple[tuple[str, str], ...]], dict[float, int]] = {}
        self._hist_sum: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._hist_count: dict[tuple[str, tuple[tuple[str, str], ...]], int] = defaultdict(int)
        self._help: dict[str, tuple[str, str]] = {}

    def _norm(self, labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
        if not labels:
            return ()
        return tuple(sorted((str(k), str(v)) for k, v in labels.items()))

    def register(self, name: str, metric_type: str, help_text: str) -> None:
        self._help[name] = (metric_type, help_text)

    def inc(self, name: str, value: float = 1.0, labels: dict[str, str] | None = None) -> None:
        key = (name, self._norm(labels))
        with self._lock:
            self._counters[key] += value

    def set_gauge(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        key = (name, self._norm(labels))
        with self._lock:
            self._gauges[key] = value

    def observe(self, name: str, value_ms: float, labels: dict[str, str] | None = None) -> None:
        norm = self._norm(labels)
        key = (name, norm)
        stage_key = f"{name}:{norm}"
        with self._lock:
            if key not in self._hist_buckets:
                self._hist_buckets[key] = {b: 0 for b in self.DEFAULT_BUCKETS}
            buckets = self._hist_buckets[key]
            for b in self.DEFAULT_BUCKETS:
                if value_ms <= b:
                    buckets[b] += 1
            self._hist_sum[key] += value_ms
            self._hist_count[key] += 1
            buf = self._hist_samples[stage_key]
            buf.append(value_ms)
            if len(buf) > 500:
                del buf[: len(buf) - 500]

    def percentiles(self, name: str, labels: dict[str, str] | None = None) -> dict[str, float]:
        stage_key = f"{name}:{self._norm(labels)}"
        with self._lock:
            samples = sorted(self._hist_samples.get(stage_key, []))
        if not samples:
            return {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "avg": 0.0}
        def pct(p: float) -> float:
            idx = max(0, min(len(samples) - 1, math.ceil((p / 100.0) * len(samples)) - 1))
            return round(samples[idx], 2)
        return {
            "count": len(samples),
            "p50": pct(50),
            "p95": pct(95),
            "p99": pct(99),
            "avg": round(sum(samples) / len(samples), 2),
        }

    def snapshot_latencies(self) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        with self._lock:
            keys = list(self._hist_samples.keys())
        for sk in sorted(keys):
            name, raw_labels = sk.split(":", 1)
            with self._lock:
                samples = sorted(self._hist_samples[sk])
            if not samples:
                continue
            def pct(p: float) -> float:
                idx = max(0, min(len(samples) - 1, math.ceil((p / 100.0) * len(samples)) - 1))
                return round(samples[idx], 2)
            label_tag = raw_labels if raw_labels != "()" else "all"
            out[f"{name}{'' if label_tag == 'all' else ' ' + label_tag}"] = {
                "count": len(samples),
                "p50": pct(50),
                "p95": pct(95),
                "p99": pct(99),
                "avg": round(sum(samples) / len(samples), 2),
            }
        return out

    def render_prometheus(self) -> str:
        lines: list[str] = []
        emitted_meta: set[str] = set()
        with self._lock:
            for (name, labels), val in sorted(self._counters.items()):
                if name not in emitted_meta:
                    mtype, htext = self._help.get(name, ("counter", name))
                    lines.append(f"# HELP {name} {htext}")
                    lines.append(f"# TYPE {name} {mtype}")
                    emitted_meta.add(name)
                lines.append(f"{name}{_fmt_labels(labels)} {val}")

            for (name, labels), val in sorted(self._gauges.items()):
                if name not in emitted_meta:
                    mtype, htext = self._help.get(name, ("gauge", name))
                    lines.append(f"# HELP {name} {htext}")
                    lines.append(f"# TYPE {name} {mtype}")
                    emitted_meta.add(name)
                lines.append(f"{name}{_fmt_labels(labels)} {val}")

            for (name, labels), buckets in sorted(self._hist_buckets.items()):
                if name not in emitted_meta:
                    _, htext = self._help.get(name, ("histogram", name))
                    lines.append(f"# HELP {name} {htext}")
                    lines.append(f"# TYPE {name} histogram")
                    emitted_meta.add(name)
                for bound in self.DEFAULT_BUCKETS:
                    lbl = _fmt_labels(tuple(sorted(labels + (("le", str(bound)),))))
                    lines.append(f"{name}_bucket{lbl} {buckets[bound]}")
                inf_lbl = _fmt_labels(tuple(sorted(labels + (("le", "+Inf"),))))
                lines.append(f"{name}_bucket{inf_lbl} {self._hist_count[(name, labels)]}")
                lines.append(f"{name}_sum{_fmt_labels(labels)} {self._hist_sum[(name, labels)]:.2f}")
                lines.append(f"{name}_count{_fmt_labels(labels)} {self._hist_count[(name, labels)]}")

        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()
metrics.register("voxora_voice_turns_total", "counter", "Total completed voice copilot turns")
metrics.register("voxora_barge_in_total", "counter", "Total barge-in interruption cancellations")
metrics.register("voxora_tool_calls_total", "counter", "Total helpdesk tool executions")
metrics.register("voxora_guardrail_alerts_total", "counter", "Total prompt-injection / policy alerts")
metrics.register("voxora_pii_redactions_total", "counter", "Total PII redactions applied")
metrics.register("voxora_provider_failovers_total", "counter", "Total circuit-breaker failovers")
metrics.register("voxora_events_published_total", "counter", "Total domain events published")
metrics.register("voxora_events_processed_total", "counter", "Total async worker events processed")
metrics.register("voxora_events_dlq_total", "counter", "Total events routed to dead-letter queue")
metrics.register("voxora_active_ws_sessions", "gauge", "Active voice WebSocket sessions")
metrics.register("voxora_worker_queue_depth", "gauge", "Pending events in worker queue")
metrics.register("voxora_stage_latency_ms", "histogram", "Latency in milliseconds per voice pipeline stage")
metrics.register("voxora_http_requests_total", "counter", "Total HTTP API requests")
