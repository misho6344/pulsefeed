"""მარტივი მეტრიკები მეხსიერებაში (Prometheus ტექსტური ფორმატი /metrics-ზე)."""
from __future__ import annotations

import threading
from collections import defaultdict, deque


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self.latencies: deque[float] = deque(maxlen=500)   # discovery → feed, წამები
        self.gauges: dict[str, float] = {}

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        key = (name, tuple(sorted(labels.items())))
        with self._lock:
            self.counters[key] += value

    def gauge(self, name: str, value: float) -> None:
        with self._lock:
            self.gauges[name] = value

    def observe_latency(self, seconds: float) -> None:
        with self._lock:
            self.latencies.append(max(seconds, 0.0))

    def latency_p95(self) -> float | None:
        with self._lock:
            vals = sorted(self.latencies)
        if not vals:
            return None
        return vals[min(len(vals) - 1, int(0.95 * len(vals)))]

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            for (name, labels), v in sorted(self.counters.items()):
                lab = ",".join(f'{k}="{val}"' for k, val in labels)
                lines.append(f"pulsefeed_{name}{{{lab}}} {v}" if lab else f"pulsefeed_{name} {v}")
            for name, v in sorted(self.gauges.items()):
                lines.append(f"pulsefeed_{name} {v}")
        p95 = self.latency_p95()
        if p95 is not None:
            lines.append(f"pulsefeed_discovery_to_feed_latency_p95_seconds {p95:.1f}")
        return "\n".join(lines) + "\n"
