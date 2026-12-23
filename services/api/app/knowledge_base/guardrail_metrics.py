"""Process-local, content-free counters for guardrail activations."""

from __future__ import annotations

from collections import Counter
from threading import Lock

CATEGORIES = ("structural", "content", "security")
_counts: dict[int, Counter[str]] = {}
_lock = Lock()


def record_activation(user_id: int | None, category: str) -> None:
    """Count one activation without retaining request or response content."""
    if user_id is None or category not in CATEGORIES:
        return
    with _lock:
        counts = _counts.setdefault(user_id, Counter())
        counts[category] += 1


def get_summary(user_id: int) -> dict[str, int]:
    """Return only the authenticated user's aggregate counts."""
    with _lock:
        counts = _counts.get(user_id, Counter())
        return {category: counts[category] for category in CATEGORIES}


def reset_for_tests() -> None:
    """Clear process-local counters; intended for isolated tests only."""
    with _lock:
        _counts.clear()
