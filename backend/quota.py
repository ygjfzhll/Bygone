"""Per-account quotas: AI calls per day and media bytes on disk.

Both numbers exist because the product is about to be reachable by strangers.
The AI draft endpoint forwards the sentence to a paid model, so an unbounded
loop is an unbounded invoice; media is stored per account, so an unbounded
upload is an unbounded disk. Neither is a security control, they are cost
controls, and both fail open in the friendly direction: over the AI limit the
request still returns a draft (from the local rule parser), and over the
storage limit the upload is refused with the number the user needs to see.
"""

from datetime import datetime, timedelta, timezone

from backend.database import get_connection
from backend.limits import integer_limit, storage_quota_bytes

# China has no daylight saving, so a fixed +08:00 gives the same "day" for every
# user regardless of where the server's clock is set.
ZONE = timezone(timedelta(hours=8))


def today():
    return datetime.now(ZONE).strftime("%Y-%m-%d")


def ai_reset_at():
    """ISO timestamp of the next midnight in ZONE, when today's count clears.

    Returned on its own because the UI says "明天恢复", and a user whose clock is
    not in +08:00 deserves to know which midnight that means.
    """
    now = datetime.now(ZONE)
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


def ai_daily_quota():
    """AI drafts allowed per account per day; 0 or less means unlimited."""
    return integer_limit("ai_daily_quota", 20)


def ai_used_today(user_id, day=None):
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT calls FROM ai_usage WHERE user_id = %s AND day = %s",
            (user_id, day or today()),
        )
        row = cursor.fetchone()
    finally:
        conn.close()
    return int(row["calls"]) if row else 0


def ai_remaining(user_id):
    """(remaining, used, quota). remaining is None when the meter is off."""
    quota = ai_daily_quota()
    if quota <= 0:
        return None, 0, 0
    used = ai_used_today(user_id)
    return max(0, quota - used), used, quota


def ai_allow(user_id):
    """Whether one more paid AI call is inside today's budget."""
    remaining, _, quota = ai_remaining(user_id)
    return quota <= 0 or remaining > 0


def ai_record(user_id, calls=1):
    """Count a completed AI call. Idempotent per (user, day) row."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO ai_usage (user_id, day, calls) VALUES (%s, %s, %s)
            ON CONFLICT (user_id, day) DO UPDATE SET calls = ai_usage.calls + EXCLUDED.calls
            """,
            (user_id, today(), int(calls)),
        )
        conn.commit()
    finally:
        conn.close()


def storage_used_bytes(user_id, cursor=None):
    """Bytes of media this account owns. Rows imported before size tracking
    existed contribute nothing, which only ever under-counts."""
    owns_connection = cursor is None
    conn = get_connection() if owns_connection else None
    try:
        local = conn.cursor() if owns_connection else cursor
        local.execute("SELECT COALESCE(SUM(size_bytes), 0) AS total FROM assets WHERE user_id = %s", (user_id,))
        row = local.fetchone()
        return int(row["total"] or 0)
    finally:
        if owns_connection and conn is not None:
            conn.close()


def storage_headroom(user_id, cursor=None):
    """(quota, used, free bytes). free is negative when already over."""
    quota = storage_quota_bytes()
    used = storage_used_bytes(user_id, cursor)
    return quota, used, quota - used


def check_storage(user_id, incoming_bytes, cursor=None):
    """Raise ValueError with a human-readable reason when this would not fit."""
    quota, used, free = storage_headroom(user_id, cursor)
    if quota <= 0:
        return  # meter off
    if incoming_bytes > free:
        raise ValueError(
            "存储空间不够了：配额 %s，已用 %s，这次需要 %s"
            % (_mb(quota), _mb(used), _mb(incoming_bytes))
        )


def _mb(value):
    return "%.1f MB" % (max(0, value) / (1024 * 1024))
