import threading
import time
from collections import deque


class MemoryRateLimiter:
    """Per-key sliding window, held in this instance's memory.

    Cheap flood protection with no database cost. It is per instance, so it is only a coarse backstop:
    sensitive actions (OTP, registration) use the Firestore-backed limiter in services/ratelimit.py.
    Memory is bounded: expired keys are purged and the table is capped.
    """

    MAX_KEYS = 50_000

    def __init__(self, limit: int, window_seconds: int = 60):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > self.MAX_KEYS:
                self._purge(now)
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

    def _purge(self, now: float) -> None:
        for k in [k for k, d in self._hits.items() if not d or now - d[-1] > self.window]:
            del self._hits[k]
        if len(self._hits) > self.MAX_KEYS:  # still too many live keys: drop everything rather than grow
            self._hits.clear()
