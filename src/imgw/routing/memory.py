from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class MemoryTurn:
    role: str
    text: str
    route_tier: str


class ThreadMemoryStore:
    """Thread-scoped bounded conversation memory bridging Fast-Path hits into follow-up agent turns."""

    def __init__(self, *, max_turns_per_thread: int = 10, max_threads: int = 2048) -> None:
        self.max_turns_per_thread = max_turns_per_thread
        self.max_threads = max_threads
        self._lock = threading.Lock()
        self._threads: dict[str, deque[MemoryTurn]] = {}

    def append(self, thread_id: str, role: str, text: str, *, route_tier: str = "") -> None:
        with self._lock:
            if thread_id not in self._threads and len(self._threads) >= self.max_threads:
                oldest_key = next(iter(self._threads))
                del self._threads[oldest_key]
            buf = self._threads.setdefault(
                thread_id,
                deque(maxlen=self.max_turns_per_thread),
            )
            buf.append(MemoryTurn(role=role, text=text[:400], route_tier=route_tier))

    def get_history(self, thread_id: str) -> list[MemoryTurn]:
        with self._lock:
            buf = self._threads.get(thread_id)
            return list(buf) if buf is not None else []
