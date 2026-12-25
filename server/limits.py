"""Per-visitor rate limit, so a public link can't run up the speech bill.

The daily spending cap in the cost ledger still applies on top of this.
"""

import os
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, max_turns: int, window_s: float):
        self.max_turns = max_turns
        self.window_s = window_s
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "RateLimiter":
        return cls(
            max_turns=int(os.getenv("TURNS_PER_WINDOW", "20")),
            window_s=float(os.getenv("TURN_WINDOW_S", "600")),
        )

    def allow(self, visitor: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits[visitor]
            while hits and now - hits[0] > self.window_s:
                hits.popleft()
            if len(hits) >= self.max_turns:
                return False
            hits.append(now)
            return True


def visitor_id(request) -> str:
    """The client's address; behind a proxy, the first address it forwarded."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
