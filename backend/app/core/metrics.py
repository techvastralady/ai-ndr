"""Minimal Prometheus metrics (text exposition format), no extra dependency.

HTTP requests are counted per method, route template (never raw paths: no customer data, bounded cardinality) and
status class; latency goes into a fixed-bucket histogram. Business gauges are computed at scrape time.
"""

import threading
from collections import defaultdict

BUCKETS = (0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self.latency_buckets: dict[tuple[str, str], list[int]] = {}
        self.latency_sum: dict[tuple[str, str], float] = defaultdict(float)
        self.latency_count: dict[tuple[str, str], int] = defaultdict(int)
        self.counters: dict[str, int] = defaultdict(int)
        self.gauges: dict[str, float] = {}

    def observe_request(self, method: str, route: str, status: int, seconds: float) -> None:
        key = (method, route)
        with self._lock:
            self.requests[(method, route, f"{status // 100}xx")] += 1
            b = self.latency_buckets.setdefault(key, [0] * len(BUCKETS))
            for i, edge in enumerate(BUCKETS):
                if seconds <= edge:
                    b[i] += 1
            self.latency_sum[key] += seconds
            self.latency_count[key] += 1

    def inc(self, name: str, by: int = 1) -> None:
        with self._lock:
            self.counters[name] += by

    def set(self, name: str, value: float) -> None:
        with self._lock:
            self.gauges[name] = value

    def render(self, extra_gauges: dict[str, float] | None = None) -> str:
        out: list[str] = []
        with self._lock:
            out += [
                "# HELP ndr_http_requests_total HTTP requests by route template and status class",
                "# TYPE ndr_http_requests_total counter",
            ]
            for (m, r, s), v in sorted(self.requests.items()):
                out.append(f'ndr_http_requests_total{{method="{m}",route="{_esc(r)}",status="{s}"}} {v}')
            out += ["# HELP ndr_http_request_seconds Request latency", "# TYPE ndr_http_request_seconds histogram"]
            for (m, r), b in sorted(self.latency_buckets.items()):
                labels = f'method="{m}",route="{_esc(r)}"'
                for edge, v in zip(BUCKETS, b, strict=True):
                    out.append(f'ndr_http_request_seconds_bucket{{{labels},le="{edge}"}} {v}')
                out.append(f'ndr_http_request_seconds_bucket{{{labels},le="+Inf"}} {self.latency_count[(m, r)]}')
                out.append(f"ndr_http_request_seconds_sum{{{labels}}} {self.latency_sum[(m, r)]:.6f}")
                out.append(f"ndr_http_request_seconds_count{{{labels}}} {self.latency_count[(m, r)]}")
            for name, v in sorted(self.counters.items()):
                out += [f"# TYPE {name} counter", f"{name} {v}"]
            gauges = {**self.gauges, **(extra_gauges or {})}
        for name, gv in sorted(gauges.items()):
            out += [f"# TYPE {name} gauge", f"{name} {gv}"]
        return "\n".join(out) + "\n"


def _esc(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


METRICS = Metrics()
