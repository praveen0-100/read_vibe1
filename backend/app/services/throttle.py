"""Sliding-window throttles for sign-in: per address and per account, and a lockout that lengthens with repeated abuse.

In-process memory: right for a single API instance. Per-account counters also live in the database (User.failed_logins and
locked_until), which is what survives a restart and covers several instances.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)
_MAX_KEYS = 50_000


def _trim(q: deque, window: float, now: float) -> None:
    while q and now - q[0] > window:
        q.popleft()


def blocked(key: str, limit: int, window: float) -> int:
    """Seconds until `key` may try again, or 0 when it is under the limit. Does not count an attempt."""
    now = time.monotonic()
    with _lock:
        q = _hits.get(key)
        if not q:
            return 0
        _trim(q, window, now)
        if len(q) >= limit:
            return int(window - (now - q[0])) + 1
    return 0


def hit(key: str, window: float) -> None:
    now = time.monotonic()
    with _lock:
        if len(_hits) > _MAX_KEYS:  # never let attacker-chosen keys grow memory without bound
            for k in [k for k, q in _hits.items() if not q or now - q[-1] > window][: _MAX_KEYS // 2]:
                _hits.pop(k, None)
        q = _hits[key]
        _trim(q, window, now)
        q.append(now)


def clear(key: str) -> None:
    with _lock:
        _hits.pop(key, None)


def reset_all() -> None:
    with _lock:
        _hits.clear()


def lockout_minutes(base: int, level: int) -> int:
    """15, 30, 60, 120 ... capped at 24 hours: repeated lockouts stay expensive for a guesser, but never permanent."""
    return min(24 * 60, base * (2 ** max(0, level)))
