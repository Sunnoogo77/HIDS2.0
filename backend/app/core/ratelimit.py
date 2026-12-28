"""Limiteur d'échecs en mémoire (un seul processus sert l'API)."""
import threading
import time
from collections import OrderedDict, deque


class FailureLimiter:
    def __init__(self, limit: int, window_seconds: int, max_keys: int = 10_000):
        self.limit = limit
        self.window = window_seconds
        self.max_keys = max_keys
        self._failures: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque[float]:
        entries = self._failures.get(key)
        if entries is None:
            return deque()
        cutoff = time.monotonic() - self.window
        while entries and entries[0] < cutoff:
            entries.popleft()
        if not entries:
            del self._failures[key]
        return entries

    def retry_after(self, key: str) -> int:
        """Secondes à attendre, 0 si la tentative est permise."""
        with self._lock:
            entries = self._recent(key)
            if len(entries) < self.limit:
                return 0
            return max(1, int(entries[0] + self.window - time.monotonic()) + 1)

    def fail(self, key: str) -> int:
        """Compte un échec et renvoie le nombre d'échecs dans la fenêtre."""
        with self._lock:
            entries = self._recent(key)
            entries.append(time.monotonic())
            self._failures[key] = entries
            self._failures.move_to_end(key)
            while len(self._failures) > self.max_keys:
                self._failures.popitem(last=False)
            return len(entries)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()
