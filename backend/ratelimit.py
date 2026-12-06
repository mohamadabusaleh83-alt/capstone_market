"""
In-memory sliding-window rate limiting (single API instance).

Limits are read from environment variables so they can be tuned per
deployment; keys expire and are evicted to keep memory bounded.
"""
import os
import threading
import time
from collections import OrderedDict, deque
from typing import Optional

from fastapi import Request


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, default)))
    except ValueError:
        return default


class SlidingWindowLimiter:
    """Thread-safe sliding-window limiter with key expiration and bounded capacity."""

    def __init__(self, limit: int, window: int, max_keys: int = 10000):
        self.limit = limit
        self.window = window
        self.max_keys = max(1, max_keys)
        self._events: "OrderedDict[str, deque]" = OrderedDict()
        self._lock = threading.Lock()
        self._hits_since_sweep = 0

    def _prune_key(self, key: str, now: float) -> Optional[deque]:
        events = self._events.get(key)
        if events is None:
            return None
        while events and events[0] <= now - self.window:
            events.popleft()
        if not events:
            self._events.pop(key, None)
            return None
        return events

    def _sweep_expired(self, now: float) -> None:
        expired = []
        for k, events in self._events.items():
            while events and events[0] <= now - self.window:
                events.popleft()
            if not events:
                expired.append(k)
        for k in expired:
            self._events.pop(k, None)
        while len(self._events) > self.max_keys:
            self._events.popitem(last=False)

    def _record_unlocked(self, key: str, now: float, events: Optional[deque]) -> None:
        if events is None:
            events = deque()
            self._events[key] = events
        else:
            self._events.move_to_end(key)
        events.append(now)
        self._hits_since_sweep += 1
        if self._hits_since_sweep >= 256 or len(self._events) > self.max_keys:
            self._sweep_expired(now)
            self._hits_since_sweep = 0

    def retry_after(self, key: str) -> Optional[int]:
        """Seconds until the key may act again, or None when it is not limited."""
        now = time.monotonic()
        with self._lock:
            events = self._prune_key(key, now)
            if not events or len(events) < self.limit:
                return None
            return max(1, int(events[0] + self.window - now) + 1)

    def hit(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            events = self._prune_key(key, now)
            self._record_unlocked(key, now, events)

    def consume(self, key: str) -> Optional[int]:
        """Atomically check the limit and record a hit if allowed; return Retry-After seconds if blocked."""
        now = time.monotonic()
        with self._lock:
            events = self._prune_key(key, now)
            if events is not None and len(events) >= self.limit:
                return max(1, int(events[0] + self.window - now) + 1)
            self._record_unlocked(key, now, events)
            return None

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()
            self._hits_since_sweep = 0


# login: every attempt per client IP, and failed attempts per account
LOGIN_IP_LIMITER = SlidingWindowLimiter(_env_int("LOGIN_IP_RATE_LIMIT", 30), _env_int("LOGIN_IP_RATE_WINDOW", 300))
LOGIN_ACCOUNT_LIMITER = SlidingWindowLimiter(_env_int("LOGIN_ACCOUNT_FAILURE_LIMIT", 5), _env_int("LOGIN_ACCOUNT_FAILURE_WINDOW", 900))
# registration: per client IP
REGISTER_IP_LIMITER = SlidingWindowLimiter(_env_int("REGISTER_RATE_LIMIT", 10), _env_int("REGISTER_RATE_WINDOW", 3600))
# uploads & AI project analysis: per authenticated user
REPORT_UPLOAD_LIMITER = SlidingWindowLimiter(_env_int("REPORT_UPLOAD_RATE_LIMIT", 15), _env_int("REPORT_UPLOAD_RATE_WINDOW", 600))
CV_UPLOAD_LIMITER = SlidingWindowLimiter(_env_int("CV_UPLOAD_RATE_LIMIT", 10), _env_int("CV_UPLOAD_RATE_WINDOW", 600))
AI_ANALYZER_LIMITER = SlidingWindowLimiter(_env_int("AI_ANALYSIS_MAX_RPM", 10), _env_int("AI_ANALYSIS_WINDOW", 60))
PASSWORD_CHANGE_LIMITER = SlidingWindowLimiter(_env_int("PASSWORD_CHANGE_RATE_LIMIT", 10), _env_int("PASSWORD_CHANGE_RATE_WINDOW", 900))


def client_ip(request: Request) -> str:
    """Client address. Behind Render's proxy the real client is the right-most
    X-Forwarded-For entry (the one the proxy itself appended)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.client.host if request.client else "unknown"
