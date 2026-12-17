from backend.accounts import require_admin, require_user_id
from backend.database import get_connection


def record_action(action, target="", detail=""):
    actor_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO admin_actions (actor_id, action, target, detail) VALUES (%s, %s, %s, %s)",
        (actor_id, action, target, detail),
    )
    conn.commit()
    conn.close()


def list_actions():
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT a.action, a.target, a.detail, a.created_at, u.username
        FROM admin_actions a
        LEFT JOIN users u ON u.id = a.actor_id
        ORDER BY a.created_at DESC
        LIMIT 50
        """
    )
    rows = []
    for row in cursor.fetchall():
        item = dict(row)
        item["created_at"] = item["created_at"].isoformat()
        rows.append(item)
    conn.close()
    return rows


def online_sessions():
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT u.id AS user_id, u.username, MAX(s.last_seen) AS last_seen, COUNT(*) AS sessions
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.last_seen >= NOW() - INTERVAL '5 minutes'
          AND (s.expires_at IS NULL OR s.expires_at > NOW())
        GROUP BY u.id, u.username
        ORDER BY last_seen DESC
        """
    )
    rows = []
    for row in cursor.fetchall():
        item = dict(row)
        item["last_seen"] = item["last_seen"].isoformat()
        rows.append(item)
    conn.close()
    return rows


def force_logout(user_id):
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT username FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()
    cursor.execute("SELECT token FROM sessions WHERE user_id = %s", (user_id,))
    tokens = [row["token"] for row in cursor.fetchall()]
    cursor.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
    conn.commit()
    conn.close()
    from backend.sessions import forget
    from backend.accounts import _SESSION_CACHE
    for token in tokens:
        forget(token)
        _SESSION_CACHE.pop(token, None)
    if user:
        record_action("强制退出", user["username"], "结束 %d 个登录" % len(tokens))
    return len(tokens)


def storage_report():
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT u.id, u.username,
               COUNT(a.path) AS files,
               COALESCE(SUM(a.size_bytes), 0) AS bytes
        FROM users u
        LEFT JOIN assets a ON a.user_id = u.id
        GROUP BY u.id, u.username
        ORDER BY bytes DESC, u.id ASC
        """
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"users": rows, "total_bytes": sum(row["bytes"] for row in rows)}


def public_shares():
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT s.id, u.username, s.start_date, s.end_date, s.created_at
        FROM shares s
        JOIN users u ON u.id = s.owner_id
        WHERE s.visibility = 'public'
        ORDER BY s.created_at DESC
        """
    )
    rows = []
    for row in cursor.fetchall():
        item = dict(row)
        item["created_at"] = item["created_at"].isoformat()
        rows.append(item)
    conn.close()
    return rows


def cancel_public_share(share_id):
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT u.username FROM shares s
        JOIN users u ON u.id = s.owner_id
        WHERE s.id = %s AND s.visibility = 'public'
        """,
        (share_id,),
    )
    row = cursor.fetchone()
    cursor.execute("DELETE FROM shares WHERE id = %s AND visibility = 'public'", (share_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    if deleted and row:
        record_action("取消公开分享", row["username"], "分享编号 %s" % share_id)
    return deleted


def model_usage():
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT model_name, role,
               COUNT(*) AS calls,
               COUNT(*) FILTER (WHERE ok) AS ok_calls,
               COUNT(*) FILTER (WHERE NOT ok) AS failed_calls
        FROM ai_calls
        WHERE created_at >= CURRENT_DATE
        GROUP BY model_name, role
        ORDER BY calls DESC
        """
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def record_model_call(model_name, role, ok):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO ai_calls (model_name, role, ok) VALUES (%s, %s, %s)",
        (model_name, role, ok),
    )
    conn.commit()
    conn.close()


def system_status():
    require_admin()
    status = {}
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        conn.close()
        status["database"] = {"ok": True, "reason": ""}
    except Exception as exc:
        status["database"] = {"ok": False, "reason": str(exc)}
    try:
        from backend.sessions import _redis
        _redis().ping()
        status["redis"] = {"ok": True, "reason": ""}
    except Exception as exc:
        status["redis"] = {"ok": False, "reason": str(exc)}
    try:
        from backend.oss_store import storage_settings
        storage = storage_settings()
        missing = [name for name in ("oss_endpoint", "oss_bucket", "oss_access_key_id", "oss_access_key_secret") if not storage.get(name)]
        if storage.get("provider") == "local":
            status["storage"] = {"ok": True, "reason": ""}
        elif missing:
            status["storage"] = {"ok": False, "reason": "缺少 " + "、".join(missing)}
        else:
            status["storage"] = {"ok": True, "reason": ""}
    except Exception as exc:
        status["storage"] = {"ok": False, "reason": str(exc)}
    return status
