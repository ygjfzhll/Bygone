from backend.accounts import require_user_id
from backend.database import get_connection


def _user_by_name(cursor, username):
    cursor.execute("SELECT id, username FROM users WHERE username = %s", (username.strip(),))
    return cursor.fetchone()


def request_friend(username):
    me = require_user_id()
    name = (username or "").strip()
    if not name:
        raise ValueError("请填写对方用户名")
    conn = get_connection()
    cursor = conn.cursor()
    other = _user_by_name(cursor, name)
    if not other:
        conn.close()
        raise ValueError("没有这个用户")
    if other["id"] == me:
        conn.close()
        raise ValueError("不能加自己为好友")
    cursor.execute(
        """
        SELECT id, status, requester_id FROM friendships
        WHERE (requester_id = %s AND addressee_id = %s)
           OR (requester_id = %s AND addressee_id = %s)
        """,
        (me, other["id"], other["id"], me),
    )
    existing = cursor.fetchone()
    if existing and existing["status"] == "accepted":
        conn.close()
        raise ValueError("你们已经是好友")
    if existing and existing["status"] == "pending":
        conn.close()
        raise ValueError("已经有一条待确认的好友申请")
    cursor.execute(
        """
        INSERT INTO friendships (requester_id, addressee_id, status)
        VALUES (%s, %s, 'pending')
        """,
        (me, other["id"]),
    )
    conn.commit()
    conn.close()
    return {"status": "pending", "username": other["username"]}


def accept_friend(friendship_id):
    me = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE friendships SET status = 'accepted'
        WHERE id = %s AND addressee_id = %s AND status = 'pending'
        """,
        (friendship_id, me),
    )
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    if not updated:
        raise ValueError("没有这条待确认的申请")
    return {"status": "accepted"}


def list_friendships():
    me = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT f.id, f.status, f.requester_id, f.addressee_id,
               ru.username AS requester_name, au.username AS addressee_name
        FROM friendships f
        JOIN users ru ON ru.id = f.requester_id
        JOIN users au ON au.id = f.addressee_id
        WHERE f.requester_id = %s OR f.addressee_id = %s
        ORDER BY f.id DESC
        """,
        (me, me),
    )
    rows = []
    for row in cursor.fetchall():
        incoming = row["addressee_id"] == me
        rows.append({
            "id": row["id"],
            "status": row["status"],
            "incoming": incoming,
            "username": row["requester_name"] if incoming else row["addressee_name"],
        })
    conn.close()
    return rows


def are_friends(user_id, other_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT 1 FROM friendships
        WHERE status = 'accepted'
          AND ((requester_id = %s AND addressee_id = %s)
            OR (requester_id = %s AND addressee_id = %s))
        """,
        (user_id, other_id, other_id, user_id),
    )
    found = cursor.fetchone() is not None
    conn.close()
    return found
