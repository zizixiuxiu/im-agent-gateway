from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable


class SlidingWindowRateLimiter:
    """Per-key O(1) amortized sliding-window rate limiter built on collections.deque."""

    def __init__(
        self,
        *,
        max_requests: int = 20,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests <= 0 or window_seconds <= 0:
            raise ValueError("max_requests and window_seconds must be positive")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._windows: dict[str, deque[float]] = {}
        self.allowed_count = 0
        self.rejected_count = 0

    def allow(self, key: str) -> tuple[bool, float]:
        """Check whether key may proceed; returns (allowed, retry_after_seconds)."""
        now = self._clock()
        with self._lock:
            q = self._windows.setdefault(key, deque())
            while q and (now - q[0]) >= self.window_seconds:
                q.popleft()
            if len(q) < self.max_requests:
                q.append(now)
                self.allowed_count += 1
                return True, 0.0
            retry_after = max(0.1, round(self.window_seconds - (now - q[0]), 2))
            self.rejected_count += 1
            return False, retry_after

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "allowed": self.allowed_count,
                "rejected": self.rejected_count,
                "tracked_keys": len(self._windows),
            }
