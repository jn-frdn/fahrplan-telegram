"""Per-person limits on how often the bot does something, so nobody can flood the timetable
servers through it. Kept in memory only."""

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

# (seconds, most actions in that time): a search takes a few taps, a whole trip 10-20.
LIMITS: tuple[tuple[float, int], ...] = ((60.0, 30), (3600.0, 300))


class RateLimit:
    def __init__(
        self,
        limits: tuple[tuple[float, int], ...] = LIMITS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limits = limits
        self._window = max(seconds for seconds, _ in limits)
        self._clock = clock
        self._seen: defaultdict[int, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._calls = 0

    def allow(self, user: int) -> bool:
        """Counts an action and says whether it's within the limits (refused ones don't
        count)."""
        with self._lock:
            now = self._clock()
            times = self._seen[user]
            while times and now - times[0] >= self._window:
                times.popleft()
            for seconds, most in self._limits:
                if sum(1 for t in times if now - t < seconds) >= most:
                    return False
            times.append(now)
            self._calls += 1
            if self._calls % 1000 == 0:  # forget people who've been quiet
                for key in [
                    k for k, v in self._seen.items() if not v or now - v[-1] >= self._window
                ]:
                    del self._seen[key]
            return True
