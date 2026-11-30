import secrets

from fastapi import HTTPException

from backend.accounts import current_user_id, require_user_id
from backend.database import get_connection
from backend.friends import are_friends


def _blank(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def create_share(visibility, username, start_date, end_date):
    owner_id = require_user_id()
    if visibility not in ("person", "public"):
        raise ValueError("请选择分享给某个人，或公开分享")
    start_date = _blank(start_date)
    end_date = _blank(end_date)
    if start_date and end_date and end_date < start_date:
        raise ValueError("结束日期不能早于开始日期")
    recipient_id = None
    if visibility == "person":
        name = (username or "").strip()
        if not name:
            raise ValueError("请填写对方的用户名")
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE username = %s", (name,))
        person = cursor.fetchone()
        conn.close()
        if not person:
            raise ValueError("没有这个用户")
        if person["id"] == owner_id:
            raise ValueError("不能分享给自己")
        if not are_friends(owner_id, person["id"]):
            raise ValueError("只能分享给好友")
        recipient_id = person["id"]
    token = secrets.token_urlsafe(18)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO shares (owner_id, token, visibility, recipient_id, start_date, end_date)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id, token, visibility, start_date, end_date
        """,
        (owner_id, token, visibility, recipient_id, start_date, end_date),
    )
    row = dict(cursor.fetchone())
    conn.commit()
    conn.close()
    row["username"] = username.strip() if visibility == "person" else None
    return row


def list_shares():
    owner_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT s.id, s.token, s.visibility, s.start_date, s.end_date, u.username
        FROM shares s
        LEFT JOIN users u ON u.id = s.recipient_id
        WHERE s.owner_id = %s
        ORDER BY s.id DESC
        """,
        (owner_id,),
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def delete_share(share_id):
    owner_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM shares WHERE id = %s AND owner_id = %s", (share_id, owner_id))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted


def read_share(token):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT s.owner_id, s.visibility, s.recipient_id, s.start_date, s.end_date, u.username AS owner_name
        FROM shares s
        JOIN users u ON u.id = s.owner_id
        WHERE s.token = %s
        """,
        (token,),
    )
    share = cursor.fetchone()
    if not share:
        conn.close()
        raise LookupError("missing")
    if share["visibility"] == "person":
        viewer = current_user_id.get()
        if not viewer:
            conn.close()
            raise HTTPException(status_code=401, detail="请用被分享的账号登录后再看")
        if viewer != share["recipient_id"]:
            conn.close()
            raise PermissionError("这份轨迹只分享给了指定的人")
    owner_id = share["owner_id"]
    start_date = share["start_date"]
    end_date = share["end_date"]
    cursor.execute(
        "SELECT name, birth_date, birth_place, death_date FROM user_profile WHERE user_id = %s LIMIT 1",
        (owner_id,),
    )
    profile = cursor.fetchone()
    profile = dict(profile) if profile else None
    if profile and not _in_range(profile.get("birth_date"), start_date, end_date) and (start_date or end_date):
        profile["birth_date"] = None
        profile["birth_place"] = None
    if profile and profile.get("death_date") and not _in_range(profile.get("death_date"), start_date, end_date):
        profile["death_date"] = None
    cursor.execute(
        """
        SELECT id, title, category, start_date, end_date, description
        FROM milestones WHERE user_id = %s ORDER BY start_date
        """,
        (owner_id,),
    )
    milestones = [dict(row) for row in cursor.fetchall() if _overlaps(row["start_date"], row["end_date"], start_date, end_date)]
    cursor.execute(
        """
        SELECT id, title, category, event_date, end_date, summary, emotion, insight, place_name
        FROM life_events WHERE user_id = %s ORDER BY event_date
        """,
        (owner_id,),
    )
    events = []
    for row in cursor.fetchall():
        item = dict(row)
        if not _in_range(item["event_date"], start_date, end_date):
            continue
        cursor.execute(
            """
            SELECT p.id, p.name, p.relation_type
            FROM persons p
            JOIN event_persons ep ON ep.person_id = p.id
            WHERE ep.event_id = %s AND p.user_id = %s
            """,
            (item["id"], owner_id),
        )
        item["persons"] = [dict(person) for person in cursor.fetchall()]
        events.append(item)
    conn.close()
    return {
        "owner_name": share["owner_name"],
        "visibility": share["visibility"],
        "start_date": start_date,
        "end_date": end_date,
        "profile": profile,
        "milestones": milestones,
        "events": events,
        "assets": [],
    }


def _in_range(value, start_date, end_date):
    if not start_date and not end_date:
        return True
    if not value:
        return False
    day = str(value)[:10]
    if start_date and day < start_date:
        return False
    if end_date and day > end_date:
        return False
    return True


def _overlaps(item_start, item_end, start_date, end_date):
    if not start_date and not end_date:
        return True
    if not item_start:
        return False
    item_end = item_end or item_start
    range_start = start_date or "0000-01-01"
    range_end = end_date or "9999-12-31"
    return str(item_start)[:10] <= range_end and str(item_end)[:10] >= range_start
