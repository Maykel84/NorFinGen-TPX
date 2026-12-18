"""In-memory rate limiting for the public MCP endpoint (ASGI middleware). One Fly machine serves the app, so process memory is enough.

Three independent limits, so that one noisy client cannot starve the others and the database is never overloaded:
per-IP per minute, per-IP per day and a global per-minute ceiling."""

import json
import time
from collections import defaultdict, deque

# Hosted connectors (Claude.ai, ChatGPT) call from the provider's servers, so many users share a few IPs: the per-IP limits are generous
# on purpose and the global ceiling is what really protects the database (mcp_reader has 5 connections, queries take milliseconds).
PER_IP_PER_MINUTE = 150
PER_IP_PER_DAY = 6000
GLOBAL_PER_MINUTE = 600
MAX_TRACKED_IPS = 5000


class SlidingWindow:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self.window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str, now: float) -> float | None:
        """Record a request; return None if allowed, else the number of seconds until the oldest request leaves the window."""
        events = self._events[key]
        while events and events[0] <= now - self.window:
            events.popleft()
        if len(events) >= self.limit:
            return max(1.0, events[0] + self.window - now)
        events.append(now)
        return None

    def prune(self, now: float) -> None:
        for key in [k for k, ev in self._events.items() if not ev or ev[-1] <= now - self.window]:
            del self._events[key]


class RateLimiter:
    def __init__(self) -> None:
        self.minute = SlidingWindow(PER_IP_PER_MINUTE, 60)
        self.day = SlidingWindow(PER_IP_PER_DAY, 86400)
        self.global_minute = SlidingWindow(GLOBAL_PER_MINUTE, 60)

    def check(self, ip: str, now: float | None = None) -> float | None:
        now = time.monotonic() if now is None else now
        if len(self.day._events) > MAX_TRACKED_IPS:
            self.day.prune(now)
            self.minute.prune(now)
        for window in (self.minute, self.day):
            wait = window.hit(ip, now)
            if wait is not None:
                return wait
        # The global ceiling is checked last so that requests rejected per IP do not consume global capacity.
        return self.global_minute.hit("*", now)


def client_ip(scope: dict) -> str:
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
    # Fly's proxy sets Fly-Client-IP and overwrites any client-supplied value.
    if headers.get("fly-client-ip"):
        return headers["fly-client-ip"]
    if headers.get("x-forwarded-for"):
        return headers["x-forwarded-for"].split(",")[0].strip()
    client = scope.get("client")
    return client[0] if client else "unknown"


class RateLimitMiddleware:
    """Limits POST requests (every MCP call is a POST). GET /health and the landing page are not counted."""

    def __init__(self, app, limiter: RateLimiter | None = None) -> None:
        self.app = app
        self.limiter = limiter or RateLimiter()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "POST":
            wait = self.limiter.check(client_ip(scope))
            if wait is not None:
                body = json.dumps({"error": "rate_limited", "message": "Too many requests; slow down.", "retry_after_seconds": int(wait) + 1}).encode()
                await send({"type": "http.response.start", "status": 429, "headers": [
                    (b"content-type", b"application/json"), (b"retry-after", str(int(wait) + 1).encode()), (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
