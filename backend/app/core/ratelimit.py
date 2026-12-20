"""Slow down password guessing on the login endpoint.

Failed sign-ins are counted per (client address, email) and per client address. Once a count
reaches its limit, further attempts are refused with 429 until the oldest failure leaves the
window, without checking the password at all. A successful sign-in forgets that pair's failures.

The counts live in this process's memory: simple, and no new service is needed, but each server
process counts on its own and a restart forgets everything. That is enough for a single instance;
several instances would need a shared store. Behind a proxy, run uvicorn with --proxy-headers so
the client address is the visitor's, not the proxy's.
"""

import math
import time
from collections import deque
from collections.abc import Callable
from threading import Lock

WINDOW_SECONDS = 15 * 60
MAX_FAILURES_PER_ACCOUNT = 5  # per client address and email
MAX_FAILURES_PER_CLIENT = 30  # per client address, whatever the email
_PURGE_ABOVE = 10_000  # keys; bounds memory when someone sprays random emails


class LoginLimiter:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        window: float = WINDOW_SECONDS,
        per_account: int = MAX_FAILURES_PER_ACCOUNT,
        per_client: int = MAX_FAILURES_PER_CLIENT,
    ):
        self.clock = clock
        self.window = window
        self.per_account = per_account
        self.per_client = per_client
        self._failures: dict[tuple[str, str | None], deque[float]] = {}
        self._lock = Lock()

    @staticmethod
    def _keys(client: str, email: str) -> tuple[tuple[str, str | None], tuple[str, str | None]]:
        return (client, email.strip().lower()[:254]), (client, None)

    def _recent(self, key: tuple[str, str | None], now: float) -> deque[float]:
        failures = self._failures.get(key)
        if failures is None:
            return deque()
        while failures and failures[0] <= now - self.window:
            failures.popleft()
        if not failures:
            del self._failures[key]
        return failures

    def retry_after(self, client: str, email: str) -> int:
        """Seconds to wait before another attempt is looked at; 0 when it may go ahead."""
        now = self.clock()
        account, whole = self._keys(client, email)
        with self._lock:
            waits = [0.0]
            for key, limit in ((account, self.per_account), (whole, self.per_client)):
                failures = self._recent(key, now)
                if len(failures) >= limit:
                    # free again once enough old failures have expired to drop below the limit
                    waits.append(failures[len(failures) - limit] + self.window - now)
        return max(1, math.ceil(max(waits))) if max(waits) > 0 else 0

    def failed(self, client: str, email: str) -> None:
        now = self.clock()
        with self._lock:
            if len(self._failures) > _PURGE_ABOVE:
                for key in list(self._failures):
                    self._recent(key, now)
            for key in self._keys(client, email):
                self._failures.setdefault(key, deque()).append(now)

    def succeeded(self, client: str, email: str) -> None:
        with self._lock:
            self._failures.pop(self._keys(client, email)[0], None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


login_limiter = LoginLimiter()


class RequestLimiter:
    """At most `limit` requests per key in a sliding window (AI calls per user, by default per
    minute). In memory, like the login limiter, with the same single-instance caveat."""

    def __init__(
        self, limit: int, window: float = 60.0, clock: Callable[[], float] = time.monotonic
    ):
        self.limit = limit
        self.window = window
        self.clock = clock
        self._hits: dict[object, deque[float]] = {}
        self._lock = Lock()

    def take(self, key: object) -> int:
        """Counts a request and returns 0, or returns the seconds to wait (nothing is counted)."""
        now = self.clock()
        with self._lock:
            if len(self._hits) > _PURGE_ABOVE:
                cutoff = now - self.window
                self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > cutoff}
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return max(1, math.ceil(hits[0] + self.window - now))
            hits.append(now)
            return 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_throttles: list[RequestLimiter] = []


def new_throttle(limit: int, window: float = 60.0) -> RequestLimiter:
    """A limiter for one group of expensive endpoints; `reset_throttles` clears all (tests)."""
    limiter = RequestLimiter(limit, window)
    _throttles.append(limiter)
    return limiter


def reset_throttles() -> None:
    for limiter in _throttles:
        limiter.reset()
