"""Bounded, thread-safe sliding-window counters. Per process; reset on restart."""

import threading
import time
import uuid


class SlidingWindowLimiter:
    """Active buckets are never evicted: when full, new keys are refused."""

    def __init__(self, max_keys: int = 10_000, clock=time.monotonic):
        self.max_keys, self.clock = max_keys, clock
        # key -> (window, [(timestamp, attempt id), ...])
        self._data: dict[str, tuple[float, list[tuple[float, str]]]] = {}
        self._lock = threading.Lock()
        self._next_sweep = 0.0

    def hit(self, key: str, limit: int, window: float) -> int:
        """Record an attempt. Return 0 if allowed, else seconds to wait."""
        return self.hit_all([(key, limit, window)])[0]

    def hit_all(self, rules: list[tuple[str, int, float]]) -> tuple[int, str]:
        """Check every (key, limit, window) and record all or none, atomically.

        Returns (seconds to wait, attempt id). The id is what refund() takes.
        """
        attempt = uuid.uuid4().hex
        with self._lock:
            now = self.clock()
            updated, retry = {}, 0
            for key, limit, window in rules:
                entries = [e for e in self._data.get(key, (window, []))[1] if now - e[0] < window]
                if len(entries) >= limit:
                    retry = max(retry, 1, int(window - (now - entries[0][0] if entries else 0)))
                updated[key] = (window, entries + [(now, attempt)])
            if retry:
                return retry, attempt
            if not self._has_room(updated, now):
                return int(max(window for _, _, window in rules)), attempt
            self._data.update(updated)
            return 0, attempt

    def refund(self, key: str, attempt: str) -> None:
        """Remove one specific attempt and nothing else."""
        with self._lock:
            if key in self._data:
                window, entries = self._data[key]
                entries[:] = [e for e in entries if e[1] != attempt]
                if not entries:
                    del self._data[key]

    def _has_room(self, keys, now: float) -> bool:
        def needed() -> int:
            return len(self._data) + sum(key not in self._data for key in keys)

        if needed() > self.max_keys and now >= self._next_sweep:
            self._next_sweep = now + 1  # at most one full scan per second
            for key, (window, entries) in list(self._data.items()):
                if not entries or now - entries[-1][0] >= window:
                    del self._data[key]
        return needed() <= self.max_keys
