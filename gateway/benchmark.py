"""Statistics helpers for offline benchmark reports; raw durations remain in the report."""
from __future__ import annotations

import statistics


def summarize_durations(values_ms: list[float]) -> dict:
    values = sorted(float(value) for value in values_ms)
    if not values:
        return {"sample_count": 0, "min_ms": None, "median_ms": None, "mean_ms": None,
                "p50_ms": None, "p95_ms": None, "p99_ms": None, "stdev_ms": None}

    def nearest_rank(fraction: float):
        return values[max(0, min(len(values) - 1, int((len(values) * fraction + 0.999999)) - 1))]

    return {
        "sample_count": len(values), "min_ms": values[0], "median_ms": statistics.median(values),
        "mean_ms": statistics.mean(values), "p50_ms": nearest_rank(0.50),
        "p95_ms": nearest_rank(0.95) if len(values) >= 20 else None,
        "p99_ms": nearest_rank(0.99) if len(values) >= 100 else None,
        "stdev_ms": statistics.stdev(values) if len(values) > 1 else 0.0,
    }
