"""In-process rate limiting and login back-off.

Registration and login used to accept unlimited attempts, which is harmless for
one household and an open door on a public site: a script can enumerate
usernames, grind a password list, or burn the AI budget in an afternoon.

Everything here lives in a single Python process, which matches how Bygone runs
today (one uvicorn worker). The counters are deliberately behind small
functions so a multi-worker deployment can swap the store for Redis or push the
limit into the reverse proxy without touching a single route.
"""

import threading
import time

from fastapi import HTTPException, Request

from backend.limits import boolean_limit, rate_limit

# Window length in seconds per bucket. The request count comes from limits.py so
# an operator can tighten it in config.json without a redeploy.
BUCKETS = {
    "login": (10, 60),
    "register": (5, 300),
    "write": (120, 60),
    "ai": (30, 60),
    "upload": (600, 60),
}

# Password grinding is measured separately from raw request rate: a slow,
# patient attacker never trips a per-minute limit but still fails every guess.
LOGIN_MAX_FAILURES = 8
LOGIN_WINDOW_SECONDS = 600
LOGIN_LOCKOUT_SECONDS = 900

RETRY_MESSAGE = "操作太频繁了，请稍后再试"
LOCKED_MESSAGE = "失败次数太多，这个账号暂时锁定了，请 15 分钟后再试"


class _SlidingWindow:
    """Timestamp list per key, pruned on read. Fine for hundreds of keys."""

    def __init__(self):
        self._hits = {}
        self._lock = threading.Lock()

    def hit(self, key, limit, window):
        """Returns (allowed, retry_after_seconds, remaining)."""
        now = time.monotonic()
        with self._lock:
            stamps = [stamp for stamp in self._hits.get(key, ()) if now - stamp < window]
            if len(stamps) >= limit:
                self._hits[key] = stamps
                return False, max(1, int(window - (now - stamps[0]))), 0
            stamps.append(now)
            self._hits[key] = stamps
            return True, 0, limit - len(stamps)

    def reset(self, key):
        with self._lock:
            self._hits.pop(key, None)

    def prune(self, idle_for=3600):
        """Drop keys that have not been touched; keeps the dict from growing."""
        now = time.monotonic()
        with self._lock:
            stale = [key for key, stamps in self._hits.items() if not stamps or now - stamps[-1] > idle_for]
            for key in stale:
                self._hits.pop(key, None)
            return len(stale)

    def snapshot(self):
        with self._lock:
            return {key: len(stamps) for key, stamps in self._hits.items()}


windows = _SlidingWindow()

# key -> [failure count, window start, locked-until]; guarded by its own lock
# because a login burst is exactly when several threads arrive together.
_failures = {}
_failure_lock = threading.Lock()


def client_ip(request: Request):
    """Socket address, or the left-most X-Forwarded-For hop behind a proxy.

    The header is spoofable, so it is only believed when the deployment says it
    sits behind a trusted reverse proxy (limits.trust_proxy_headers).
    """
    if boolean_limit("trust_proxy_headers"):
        forwarded = request.headers.get("x-forwarded-for") or ""
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def _bucket(name):
    default_limit, window = BUCKETS.get(name, (120, 60))
    limit = rate_limit(name, default_limit)
    return max(1, limit), window


def guard(request: Request, bucket: str, key: str = None):
    """Raise 429 when this caller has exceeded the bucket's window.

    `key` overrides the IP identity, which is what makes a per-account limit
    possible (bucket="ai", key=user_id).
    """
    limit, window = _bucket(bucket)
    identity = key if key is not None else client_ip(request)
    allowed, retry, remaining = windows.hit("%s:%s" % (bucket, identity), limit, window)
    if not allowed:
        raise HTTPException(status_code=429, detail=RETRY_MESSAGE, headers={"Retry-After": str(retry)})
    return remaining


def _failure_key(request, username):
    return (client_ip(request), (username or "").strip().lower())


def login_lock_remaining(request, username):
    """Seconds left on a lock-out for this (ip, username), 0 when it is open."""
    now = time.monotonic()
    with _failure_lock:
        entry = _failures.get(_failure_key(request, username))
        if not entry:
            return 0
        if entry[2] and now < entry[2]:
            return int(entry[2] - now) + 1
        if entry[2]:
            _failures.pop(_failure_key(request, username), None)
        return 0


def login_failure(request, username):
    """Record a wrong password; returns the failures counted in this window."""
    key = _failure_key(request, username)
    now = time.monotonic()
    with _failure_lock:
        entry = _failures.get(key)
        if not entry or now - entry[1] > LOGIN_WINDOW_SECONDS:
            entry = [0, now, 0.0]
        entry[0] += 1
        if entry[0] >= LOGIN_MAX_FAILURES:
            # Reset the counter so the lock-out, not the tally, controls access.
            entry = [0, now, now + LOGIN_LOCKOUT_SECONDS]
        _failures[key] = entry
        return entry[0]


def login_success(request, username):
    with _failure_lock:
        _failures.pop(_failure_key(request, username), None)


def reset_all():
    """Test helper: forget every counter and lock-out."""
    with windows._lock:
        windows._hits.clear()
    with _failure_lock:
        _failures.clear()
