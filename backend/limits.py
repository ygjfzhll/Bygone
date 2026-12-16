"""Tunables: the `limits` section of config.json, with sane defaults.

This module holds numbers and nothing else. Counting lives in `ratelimit.py`
(sliding windows, login lock-out) and `quota.py` (AI calls per day, bytes on
disk); both read their caps from here so an operator can tighten a window
during an attack by editing config.json — no redeploy, because `load_config()`
reads the file on every call.

A cap of `0` means "meter off" everywhere in this codebase. That is the default
for storage and for the AI quota is not: the AI path spends real money, so it
ships with a budget.

Every accessor coerces bad config to its default rather than raising. A typo in
config.json should not take the site down; it should behave as if the key were
absent.
"""

DEFAULTS = {
    # --- gate ---------------------------------------------------------------
    # Registration needs an invite code (backend/invites.py). Off while the
    # product is single-user; the first account never needs one either way.
    "require_invite": False,

    # --- request rates (counts per bucket window; windows live in ratelimit.py)
    "login_rate": 10,
    # Deliberately looser than the others. One household behind one NAT address
    # opening four accounts is a normal afternoon, not an attack, and the invite
    # code is what actually bounds who may register — this counter only has to
    # make code-guessing too slow to be worth starting. 8 characters from a
    # 32-symbol alphabet is ~40 bits, so even thousands of guesses a day is noise.
    "register_rate": 20,
    "write_rate": 120,
    "ai_rate": 30,
    "upload_rate": 600,

    # X-Forwarded-For is spoofable, so it is only believed when something we
    # control (a reverse proxy) sets it.
    "trust_proxy_headers": False,

    # --- AI budget ----------------------------------------------------------
    # Paid model calls per account per calendar day (Asia/Shanghai). 0 = off.
    "ai_daily_quota": 20,

    # --- storage ------------------------------------------------------------
    # Bytes of media per account. 0 = off. 2 GB fits ~600 phone photos.
    "storage_quota_mb": 2048,
    # Ceiling for a single file, chunked or not. 0 = off.
    "max_upload_mb": 512,
    # Chunk size the client must slice into. Changing it invalidates in-flight
    # sessions, so it is read from the session row, not from here, once started.
    "upload_part_mb": 4,
}

_MB = 1024 * 1024


def limits_config():
    """The `limits` section merged over DEFAULTS.

    Read fresh on every call: that is what makes config.json edits live.
    """
    from backend.config_store import load_config

    try:
        raw = load_config().get("limits")
    except Exception:
        raw = None
    merged = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in DEFAULTS:
                merged[key] = value
    return merged


def integer_limit(name, default=None):
    """One tunable as a non-negative int. Bad values fall back to the default."""
    fallback = DEFAULTS.get(name, 0) if default is None else default
    try:
        return max(0, int(limits_config().get(name, fallback)))
    except (TypeError, ValueError):
        return max(0, int(fallback))


def boolean_limit(name, default=None):
    fallback = DEFAULTS.get(name, False) if default is None else default
    value = limits_config().get(name, fallback)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def rate_limit(name, default=None):
    """Request cap for a ratelimit.BUCKETS entry. The bucket name and the config
    key differ (`login` vs `login_rate`) so the config reads like a sentence."""
    return integer_limit(name + "_rate", default)


def max_upload_bytes():
    ceiling = integer_limit("max_upload_mb", 512)
    return ceiling * _MB if ceiling > 0 else 0


def storage_quota_bytes():
    quota = integer_limit("storage_quota_mb", 2048)
    return quota * _MB if quota > 0 else 0


def upload_part_bytes():
    size = integer_limit("upload_part_mb", 4)
    return max(1, size) * _MB


def require_invite():
    return boolean_limit("require_invite", False)


def public_limits():
    """What the client is allowed to know: the caps it must design around.

    Never the AI key, never the DSN, and not the per-account usage — that comes
    from /api/quota, which is authenticated.
    """
    config = limits_config()
    return {
        "require_invite": bool(config.get("require_invite")),
        "max_upload_mb": integer_limit("max_upload_mb"),
        "upload_part_mb": integer_limit("upload_part_mb"),
        "storage_quota_mb": integer_limit("storage_quota_mb"),
        "ai_daily_quota": integer_limit("ai_daily_quota"),
    }
