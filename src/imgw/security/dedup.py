from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable


class DeduplicationStore:
    """Thread-safe bounded TTL idempotency store preventing IM webhook retry storms."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 300.0,
        max_entries: int = 4096,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._clock = clock
        self._lock = threading.Lock()
        self._seen: OrderedDict[str, float] = OrderedDict()
        self.accepted = 0
        self.duplicates = 0

    def _evict_expired(self, now: float) -> None:
        expired_keys: list[str] = []
        for key, exp in self._seen.items():
            if now >= exp:
                expired_keys.append(key)
            else:
                break
        for key in expired_keys:
            self._seen.pop(key, None)

    def check_and_mark(self, key: str) -> bool:
        """Return True if key is NEW (and mark it); return False if duplicate within TTL."""
        now = self._clock()
        with self._lock:
            self._evict_expired(now)
            if key in self._seen:
                self.duplicates += 1
                return False
            self._seen[key] = now + self.ttl_seconds
            if len(self._seen) > self.max_entries:
                self._seen.popitem(last=False)
            self.accepted += 1
            return True

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "accepted": self.accepted,
                "duplicates": self.duplicates,
                "active_keys": len(self._seen),
            }
