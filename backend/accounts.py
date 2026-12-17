import hashlib
import os
import secrets
import time
from contextvars import ContextVar

from fastapi import HTTPException, Request, Response

from backend.database import get_connection

current_user_id = ContextVar("current_user_id", default=None)
COOKIE = "bygone_session"
OPEN_PATHS = {"/api/register", "/api/login", "/api/me"}


def require_user_id():
    user_id = current_user_id.get()
    if not user_id:
        raise HTTPException(status_code=401, detail="请先登录")
    return user_id


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200000)
    return salt + "$" + digest.hex()


def verify_password(password, stored):
    salt, _, digest = stored.partition("$")
    check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200000).hex()
    return secrets.compare_digest(check, digest)


def public_user(row):
    roles = row.get("roles") or []
    permissions = row.get("permissions") or []
    return {
        "id": row["id"],
        "username": row["username"],
        "is_admin": bool(row.get("is_admin")) or ("admin" in roles),
        "disabled": bool(row.get("disabled")),
        "disabled_reason": row.get("disabled_reason") or "",
        "roles": roles,
        "permissions": permissions,
    }


def register_user(username, password, invite=None):
    username = username.strip()
    if len(username) < 2 or len(password) < 6:
        raise ValueError("用户名至少 2 个字，密码至少 6 位")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) AS n FROM users")
    first = cursor.fetchone()["n"] == 0
    cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
    if cursor.fetchone():
        conn.close()
        raise ValueError("这个用户名已经有人用了")
    try:
        cursor.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (%s, %s, FALSE) RETURNING id, username, is_admin",
            (username, hash_password(password)),
        )
        user = cursor.fetchone()
        assign_role(cursor, user["id"], "member")
        # Spent in the same transaction as the account, so a registration that
        # fails after this point cannot burn somebody's invite. The very first
        # account is exempt: without that the product cannot bootstrap.
        if not first:
            from backend.invites import consume as consume_invite

            consume_invite(cursor, invite, user["id"])
        user = attach_access(cursor, user)
        if first:
            for table in ("user_profile", "milestones", "persons", "assets", "life_events", "star_positions"):
                cursor.execute(f"UPDATE {table} SET user_id = %s WHERE user_id IS NULL", (user["id"],))
        token = _new_session(cursor, user["id"])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return public_user(user), token


def login_user(username, password):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, password_hash, is_admin, disabled FROM users WHERE username = %s", (username.strip(),))
    user = cursor.fetchone()
    if not user or not verify_password(password, user["password_hash"]):
        conn.close()
        raise ValueError("用户名或密码不对")
    if user.get("disabled"):
        conn.close()
        raise ValueError("这个账号已停用")
    user = attach_access(cursor, user)
    token = _new_session(cursor, user["id"])
    conn.commit()
    conn.close()
    return public_user(user), token


def logout_user(token):
    if not token:
        return
    from backend.sessions import forget
    forget(token)
    _SESSION_CACHE.pop(token, None)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM sessions WHERE token = %s", (token,))
    conn.commit()
    conn.close()


# Every request resolves its session cookie through here. A page loads dozens
# of images, so a short-lived memo saves a database round trip per asset.
_SESSION_CACHE = {}
_SESSION_TTL = 30


def user_from_token(token):
    if not token:
        return None
    now = time.monotonic()
    cached = _SESSION_CACHE.get(token)
    if cached and now - cached[0] < _SESSION_TTL:
        return cached[1]
    from backend.sessions import recall, remember
    resolved = recall(token)
    if not resolved:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT u.id, u.username, u.is_admin
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = %s
              AND (s.expires_at IS NULL OR s.expires_at > NOW())
            """,
            (token,),
        )
        user = attach_access(cursor, cursor.fetchone())
        conn.close()
        resolved = public_user(user) if user else None
        if resolved:
            remember(token, resolved)
    if resolved:
        if len(_SESSION_CACHE) > 500:
            _SESSION_CACHE.clear()
        _SESSION_CACHE[token] = (now, resolved)
    return resolved


def set_session_cookie(response: Response, token):
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=60 * 60 * 72, path="/")


def clear_session_cookie(response: Response):
    response.delete_cookie(COOKIE, path="/")


def bind_request_user(request: Request):
    user = user_from_token(request.cookies.get(COOKIE))
    current_user_id.set(user["id"] if user else None)
    return user



def seed_access():
    conn = get_connection()
    cursor = conn.cursor()
    roles = (("admin", "管理员"), ("member", "普通用户"))
    permissions = (
        ("user.manage", "管理用户"),
        ("config.manage", "管理系统配置"),
        ("archive.use", "使用自己的生命档案"),
    )
    for code, name in roles:
        cursor.execute("INSERT INTO roles (code, name) VALUES (%s, %s) ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name", (code, name))
    for code, name in permissions:
        cursor.execute("INSERT INTO permissions (code, name) VALUES (%s, %s) ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name", (code, name))
    grants = {
        "admin": ["user.manage", "config.manage", "archive.use"],
        "member": ["archive.use"],
    }
    for role_code, codes in grants.items():
        for permission_code in codes:
            cursor.execute(
                """
                INSERT INTO role_permissions (role_id, permission_id)
                SELECT r.id, p.id FROM roles r, permissions p
                WHERE r.code = %s AND p.code = %s
                ON CONFLICT DO NOTHING
                """,
                (role_code, permission_code),
            )
    cursor.execute(
        """
        INSERT INTO user_roles (user_id, role_id)
        SELECT u.id, r.id FROM users u, roles r
        WHERE u.is_admin = TRUE AND r.code = 'admin'
        ON CONFLICT DO NOTHING
        """
    )
    cursor.execute(
        """
        INSERT INTO user_roles (user_id, role_id)
        SELECT u.id, r.id FROM users u, roles r
        WHERE u.is_admin = FALSE AND r.code = 'member'
          AND NOT EXISTS (SELECT 1 FROM user_roles ur WHERE ur.user_id = u.id)
        ON CONFLICT DO NOTHING
        """
    )
    conn.commit()
    conn.close()


def attach_access(cursor, user):
    if not user:
        return None
    cursor.execute(
        """
        SELECT r.code AS role_code, p.code AS permission_code
        FROM user_roles ur
        JOIN roles r ON r.id = ur.role_id
        LEFT JOIN role_permissions rp ON rp.role_id = r.id
        LEFT JOIN permissions p ON p.id = rp.permission_id
        WHERE ur.user_id = %s
        """,
        (user["id"],),
    )
    roles = []
    permissions = []
    for row in cursor.fetchall():
        if row["role_code"] and row["role_code"] not in roles:
            roles.append(row["role_code"])
        if row["permission_code"] and row["permission_code"] not in permissions:
            permissions.append(row["permission_code"])
    user = dict(user)
    user["roles"] = roles
    user["permissions"] = permissions
    user["is_admin"] = "admin" in roles
    return user


def assign_role(cursor, user_id, role_code):
    cursor.execute("DELETE FROM user_roles WHERE user_id = %s", (user_id,))
    cursor.execute(
        """
        INSERT INTO user_roles (user_id, role_id)
        SELECT %s, id FROM roles WHERE code = %s
        """,
        (user_id, role_code),
    )
    cursor.execute("UPDATE users SET is_admin = %s WHERE id = %s", (role_code == "admin", user_id))


def _new_session(cursor, user_id):
    token = secrets.token_urlsafe(32)
    cursor.execute("INSERT INTO sessions (token, user_id, last_seen, expires_at) VALUES (%s, %s, NOW(), NOW() + INTERVAL '72 hours')", (token, user_id))
    return token


def ensure_admin():
    from backend.config_store import get_config
    seed_access()
    username = str(get_config("admin_username", "admin") or "admin").strip()
    password = str(get_config("admin_password", "") or "")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT u.id FROM users u
        JOIN user_roles ur ON ur.user_id = u.id
        JOIN roles r ON r.id = ur.role_id
        WHERE r.code = 'admin'
        LIMIT 1
        """
    )
    if cursor.fetchone():
        conn.close()
        return
    if len(username) < 2 or len(password) < 6:
        conn.close()
        return
    cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
    existing = cursor.fetchone()
    if existing:
        user_id = existing["id"]
        assign_role(cursor, user_id, "admin")
        created = False
    else:
        cursor.execute("SELECT COUNT(*) AS n FROM users")
        first = cursor.fetchone()["n"] == 0
        cursor.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (%s, %s, TRUE) RETURNING id",
            (username, hash_password(password)),
        )
        user_id = cursor.fetchone()["id"]
        assign_role(cursor, user_id, "admin")
        created = first
    if created:
        for table in ("user_profile", "milestones", "persons", "assets", "life_events", "star_positions"):
            cursor.execute(f"UPDATE {table} SET user_id = %s WHERE user_id IS NULL", (user_id,))
    conn.commit()
    conn.close()


def require_permission(code):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT 1
        FROM user_roles ur
        JOIN role_permissions rp ON rp.role_id = ur.role_id
        JOIN permissions p ON p.id = rp.permission_id
        WHERE ur.user_id = %s AND p.code = %s
        """,
        (user_id, code),
    )
    allowed = cursor.fetchone()
    conn.close()
    if not allowed:
        raise HTTPException(status_code=403, detail="没有这项权限")
    return user_id


def require_admin():
    return require_permission("user.manage")



def list_users():
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, is_admin, disabled, disabled_reason FROM users ORDER BY id ASC")
    rows = [public_user(attach_access(cursor, dict(row))) for row in cursor.fetchall()]
    conn.close()
    return rows


def create_user(username, password):
    require_admin()
    username = username.strip()
    if len(username) < 2 or len(password) < 6:
        raise ValueError("用户名至少 2 个字，密码至少 6 位")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
    if cursor.fetchone():
        conn.close()
        raise ValueError("这个用户名已经有人用了")
    cursor.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (%s, %s, FALSE) RETURNING id, username, is_admin",
        (username, hash_password(password)),
    )
    user = attach_access(cursor, dict(cursor.fetchone()))
    assign_role(cursor, user["id"], "member")
    user = attach_access(cursor, user)
    conn.commit()
    conn.close()
    return public_user(user)


def reset_user_password(user_id, password):
    require_admin()
    if len(password) < 6:
        raise ValueError("密码至少 6 位")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(password), user_id))
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    return updated


def purge_user(user_id):
    if user_id == admin_id:
        raise ValueError("不能删除当前登录的管理员")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT is_admin FROM users WHERE id = %s", (user_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return 0
    if row["is_admin"]:
        cursor.execute("SELECT COUNT(*) AS n FROM users WHERE is_admin = TRUE")
        if cursor.fetchone()["n"] <= 1:
            conn.close()
            raise ValueError("至少要留下一个管理员")
    cursor.execute("SELECT token FROM sessions WHERE user_id = %s", (user_id,))
    from backend.sessions import forget
    for row in cursor.fetchall():
        forget(row["token"])
        _SESSION_CACHE.pop(row["token"], None)
    cursor.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM user_roles WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM friendships WHERE requester_id = %s OR addressee_id = %s", (user_id, user_id))
    cursor.execute("DELETE FROM shares WHERE owner_id = %s OR recipient_id = %s", (user_id, user_id))
    cursor.execute("DELETE FROM ai_usage WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM upload_sessions WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM memory_vectors WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM invite_uses WHERE user_id = %s", (user_id,))
    cursor.execute("UPDATE invites SET created_by = NULL WHERE created_by = %s", (user_id,))
    cursor.execute("DELETE FROM event_persons WHERE event_id IN (SELECT id FROM life_events WHERE user_id = %s)", (user_id,))
    cursor.execute(
        "DELETE FROM asset_persons WHERE asset_path IN (SELECT path FROM assets WHERE user_id = %s) "
        "AND person_id IN (SELECT id FROM persons WHERE user_id = %s)",
        (user_id, user_id),
    )
    for table in ("life_events", "assets", "persons", "milestones", "user_profile", "star_positions"):
        cursor.execute(f"DELETE FROM {table} WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted

def set_user_disabled(user_id, disabled, reason=""):
    admin_id = require_admin()
    if user_id == admin_id and disabled:
        raise ValueError("不能停用当前登录的管理员")
    reason = str(reason or "").strip()
    if disabled and not reason:
        raise ValueError("请填写停用原因")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT username, is_admin FROM users WHERE id = %s", (user_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return 0
    if disabled and row["is_admin"]:
        cursor.execute("SELECT COUNT(*) AS n FROM users WHERE is_admin = TRUE AND disabled = FALSE AND id <> %s", (user_id,))
        if cursor.fetchone()["n"] < 1:
            conn.close()
            raise ValueError("至少要留下一个可用的管理员")
    cursor.execute("UPDATE users SET disabled = %s, disabled_reason = %s WHERE id = %s", (disabled, reason if disabled else "", user_id))
    if disabled:
        cursor.execute("SELECT token FROM sessions WHERE user_id = %s", (user_id,))
        tokens = [item["token"] for item in cursor.fetchall()]
        cursor.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
    else:
        tokens = []
    conn.commit()
    conn.close()
    from backend.sessions import forget
    for token in tokens:
        forget(token)
        _SESSION_CACHE.pop(token, None)
    from backend.admin_ops import record_action
    record_action("停用用户" if disabled else "恢复用户", row["username"], reason)
    return 1


def set_user_role(user_id, role_code):
    require_permission("user.manage")
    if role_code not in ("admin", "member"):
        raise ValueError("未知角色")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE id = %s", (user_id,))
    if not cursor.fetchone():
        conn.close()
        return 0
    if role_code != "admin":
        cursor.execute(
            """
            SELECT COUNT(*) AS n FROM user_roles ur
            JOIN roles r ON r.id = ur.role_id
            WHERE r.code = 'admin' AND ur.user_id <> %s
            """,
            (user_id,),
        )
        if cursor.fetchone()["n"] < 1:
            conn.close()
            raise ValueError("至少要留下一个管理员")
    assign_role(cursor, user_id, role_code)
    conn.commit()
    conn.close()
    return 1

def active_user_count():
    require_admin()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT COUNT(DISTINCT user_id) AS n
        FROM sessions
        WHERE last_seen >= NOW() - INTERVAL '5 minutes'
        """
    )
    count = cursor.fetchone()["n"]
    conn.close()
    return int(count or 0)


def export_my_data():
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT username FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()
    data = {"username": user["username"] if user else ""}
    for table in ("user_profile", "milestones", "persons", "life_events", "assets", "star_positions"):
        cursor.execute(f"SELECT * FROM {table} WHERE user_id = %s", (user_id,))
        data[table] = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return data




def delete_user(user_id):
    admin_id = require_admin()
    if user_id == admin_id:
        raise ValueError("不能删除当前登录的管理员")
    return purge_user(user_id)


def delete_my_account(password):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT password_hash, is_admin FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()
    conn.close()
    if not user or not verify_password(password, user["password_hash"]):
        raise ValueError("密码不对")
    if user["is_admin"]:
        raise ValueError("管理员账号不能在这里注销")
    purge_user(user_id)
