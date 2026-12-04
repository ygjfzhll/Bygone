"""Invite codes: the gate in front of registration.

Why a code and not SMS: a phone-verification flow needs a filed SMS signature,
per-message billing, and a real-name account with a provider — all of which wait
on ICP filing, which is the one item with an external lead time. A code is zero
infrastructure, and it does the job that actually matters right now: nobody can
create an account (and therefore storage quota, and therefore a bill) without
someone already inside choosing to let them in.

Rules:

  * the first account ever created needs no code — otherwise the product cannot
    bootstrap, and `ensure_admin()` would break;
  * `limits.require_invite = false` in config.json turns the gate off entirely,
    which is what you want while the product is still single-user;
  * a code has a use count and an expiry, so a leaked code is a bounded leak;
  * consuming a code is one transaction with the account insert, so a failed
    registration cannot burn an invite.
"""

import secrets
from datetime import datetime, timedelta, timezone

from backend.database import get_connection

# No I, O, 0, 1: codes get read aloud and typed by hand.
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8


def make_code(length=CODE_LENGTH):
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def normalize(code):
    return "".join(ch for ch in (code or "").upper() if ch in ALPHABET)


def gate_enabled():
    from backend.limits import limits_config

    return bool(limits_config().get("require_invite", True))


def user_count():
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS total FROM users")
        row = cursor.fetchone()
        return int(row["total"]) if row else 0
    finally:
        conn.close()


def registration_open():
    """True when a code is not required: gate off, or nobody has registered yet."""
    if not gate_enabled():
        return True
    return user_count() == 0


def create_invites(creator_id, count=1, uses=1, days=30):
    """Mint codes. Returns the created rows (codes are only readable here)."""
    count = max(1, min(int(count or 1), 50))
    uses = max(1, min(int(uses or 1), 100))
    days = int(days or 30)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=days)) if days > 0 else None
    conn = get_connection()
    cursor = conn.cursor()
    created = []
    try:
        for _ in range(count):
            # A random 8-char code from a 32-symbol alphabet is 40 bits; a
            # collision is far likelier than a brute-force hit, so just retry.
            for _attempt in range(5):
                code = make_code()
                cursor.execute("SELECT 1 FROM invites WHERE code = %s", (code,))
                if not cursor.fetchone():
                    break
            cursor.execute(
                """
                INSERT INTO invites (code, created_by, uses_allowed, expires_at)
                VALUES (%s, %s, %s, %s)
                RETURNING id, code, uses_allowed, uses_taken, expires_at, created_at
                """,
                (code, creator_id, uses, expires_at),
            )
            created.append(_public(cursor.fetchone()))
        conn.commit()
    finally:
        conn.close()
    return created


def list_invites(include_used=True):
    conn = get_connection()
    cursor = conn.cursor()
    try:
        sql = """
            SELECT i.id, i.code, i.uses_allowed, i.uses_taken, i.expires_at, i.revoked,
                   i.created_at, u.username AS created_by,
                   (SELECT string_agg(u2.username, ', ' ORDER BY iu.used_at)
                      FROM invite_uses iu JOIN users u2 ON u2.id = iu.user_id
                     WHERE iu.invite_id = i.id) AS used_by
            FROM invites i
            LEFT JOIN users u ON u.id = i.created_by
        """
        if not include_used:
            sql += " WHERE i.uses_taken < i.uses_allowed AND i.revoked = FALSE"
        sql += " ORDER BY i.created_at DESC LIMIT 200"
        cursor.execute(sql)
        return [_public(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def _public(row):
    item = dict(row)
    for key in ("expires_at", "created_at"):
        if item.get(key) is not None and not isinstance(item[key], str):
            item[key] = item[key].isoformat()
    item["uses_left"] = max(0, int(item.get("uses_allowed") or 0) - int(item.get("uses_taken") or 0))
    item["active"] = bool(not item.get("revoked") and item["uses_left"] > 0 and not _expired(item.get("expires_at")))
    return item


def _expired(expires_at):
    if not expires_at:
        return False
    if isinstance(expires_at, str):
        try:
            expires_at = datetime.fromisoformat(expires_at)
        except ValueError:
            return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at < datetime.now(timezone.utc)


def revoke(invite_id):
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("UPDATE invites SET revoked = TRUE WHERE id = %s", (int(invite_id),))
        changed = cursor.rowcount
        conn.commit()
    finally:
        conn.close()
    if not changed:
        raise ValueError("这个邀请码不存在")
    return {"status": "success", "id": int(invite_id)}


def check_code(code):
    """Readable verdict without consuming anything — powers the "验证" button."""
    cleaned = normalize(code)
    if not cleaned:
        return {"ok": False, "reason": "邀请码不对"}
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT * FROM invites WHERE code = %s", (cleaned,))
        row = cursor.fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "reason": "邀请码不存在"}
    if row["revoked"]:
        return {"ok": False, "reason": "这个邀请码已经作废"}
    if _expired(row["expires_at"]):
        return {"ok": False, "reason": "这个邀请码已经过期"}
    if int(row["uses_taken"]) >= int(row["uses_allowed"]):
        return {"ok": False, "reason": "这个邀请码已经用完了"}
    return {"ok": True, "uses_left": int(row["uses_allowed"]) - int(row["uses_taken"])}


def consume(cursor, code, user_id):
    """Spend one use, inside the caller's transaction.

    The row lock is the point: two simultaneous registrations with the same
    single-use code must not both succeed, and `FOR UPDATE` is what makes that
    true rather than merely unlikely.
    """
    if not gate_enabled():
        return True
    cleaned = normalize(code)
    if not cleaned:
        raise ValueError("注册需要一个邀请码")
    cursor.execute("SELECT * FROM invites WHERE code = %s FOR UPDATE", (cleaned,))
    row = cursor.fetchone()
    if not row:
        raise ValueError("邀请码不存在")
    if row["revoked"]:
        raise ValueError("这个邀请码已经作废")
    if _expired(row["expires_at"]):
        raise ValueError("这个邀请码已经过期")
    if int(row["uses_taken"]) >= int(row["uses_allowed"]):
        raise ValueError("这个邀请码已经用完了")
    cursor.execute("UPDATE invites SET uses_taken = uses_taken + 1 WHERE id = %s", (row["id"],))
    cursor.execute("INSERT INTO invite_uses (invite_id, user_id) VALUES (%s, %s)", (row["id"], user_id))
    return True


def pending_count():
    """Unused, unexpired codes — what the admin panel shows as a badge."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            SELECT COUNT(*) AS total FROM invites
            WHERE revoked = FALSE AND uses_taken < uses_allowed
              AND (expires_at IS NULL OR expires_at > NOW())
            """
        )
        row = cursor.fetchone()
        return int(row["total"]) if row else 0
    finally:
        conn.close()
