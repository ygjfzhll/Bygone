from backend.accounts import require_user_id
from backend.database import get_connection


def list_stars():
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT node_key, x, y FROM star_positions WHERE user_id = %s", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    prefix = str(user_id) + ":"
    result = {}
    for row in rows:
        key = row["node_key"]
        if key.startswith(prefix):
            key = key[len(prefix):]
        result[key] = {"x": row["x"], "y": row["y"]}
    return result


def save_star(node_key, x, y):
    user_id = require_user_id()
    stored = str(user_id) + ":" + node_key
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO star_positions (node_key, x, y, user_id)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (node_key) DO UPDATE SET x = EXCLUDED.x, y = EXCLUDED.y, user_id = EXCLUDED.user_id
        """,
        (stored, x, y, user_id),
    )
    conn.commit()
    conn.close()


def update_milestone(milestone_id, title, category, start_date, end_date, description):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE milestones
        SET title = %s, category = %s, start_date = %s, end_date = %s, description = %s
        WHERE id = %s AND user_id = %s
        """,
        (title, category, start_date, end_date, description, milestone_id, user_id),
    )
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    return updated


def delete_milestone(milestone_id):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE assets SET milestone_id = NULL WHERE milestone_id = %s AND user_id = %s",
        (milestone_id, user_id),
    )
    cursor.execute("DELETE FROM milestones WHERE id = %s AND user_id = %s", (milestone_id, user_id))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted


def update_person(person_id, name, relation_type, notes):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE persons SET name = %s, relation_type = %s, notes = %s WHERE id = %s AND user_id = %s",
        (name, relation_type, notes, person_id, user_id),
    )
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    return updated


def delete_person(person_id):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM asset_persons WHERE person_id = %s AND asset_path IN (SELECT path FROM assets WHERE user_id = %s)",
        (person_id, user_id),
    )
    cursor.execute(
        "DELETE FROM event_persons WHERE person_id = %s AND event_id IN (SELECT id FROM life_events WHERE user_id = %s)",
        (person_id, user_id),
    )
    cursor.execute("DELETE FROM persons WHERE id = %s AND user_id = %s", (person_id, user_id))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted


def update_event(event_id, fields, person_ids):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM life_events WHERE id = %s AND user_id = %s", (event_id, user_id))
    if cursor.fetchone() is None:
        conn.close()
        return False
    cursor.execute(
        """
        UPDATE life_events
        SET title = %s, category = %s, event_date = %s, end_date = %s,
            summary = %s, emotion = %s, insight = %s, place_name = %s
        WHERE id = %s AND user_id = %s
        """,
        (
            fields["title"], fields["category"], fields["event_date"], fields["end_date"],
            fields["summary"], fields["emotion"], fields["insight"], fields["place_name"], event_id, user_id,
        ),
    )
    cursor.execute("DELETE FROM event_persons WHERE event_id = %s", (event_id,))
    for person_id in person_ids:
        cursor.execute(
            """
            INSERT INTO event_persons (event_id, person_id)
            SELECT %s, id FROM persons WHERE id = %s AND user_id = %s
            ON CONFLICT DO NOTHING
            """,
            (event_id, person_id, user_id),
        )
    conn.commit()
    conn.close()
    return True


def delete_asset(path):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    # Only this user's links: the same path may belong to someone else too.
    cursor.execute(
        "DELETE FROM asset_persons WHERE asset_path = %s AND person_id IN (SELECT id FROM persons WHERE user_id = %s)",
        (path, user_id),
    )
    cursor.execute("DELETE FROM assets WHERE path = %s AND user_id = %s", (path, user_id))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted


def unlink_asset_person(path, person_id):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT path FROM assets WHERE path = %s AND user_id = %s", (path, user_id))
    if cursor.fetchone() is None:
        conn.close()
        return 0
    cursor.execute(
        "DELETE FROM asset_persons WHERE asset_path = %s AND person_id = %s AND person_id IN (SELECT id FROM persons WHERE user_id = %s)",
        (path, person_id, user_id),
    )
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    return deleted


def set_asset_milestone(path, milestone_id):
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    if milestone_id is not None:
        cursor.execute("SELECT id FROM milestones WHERE id = %s AND user_id = %s", (milestone_id, user_id))
        if cursor.fetchone() is None:
            conn.close()
            return False
    cursor.execute(
        "UPDATE assets SET milestone_id = %s WHERE path = %s AND user_id = %s",
        (milestone_id, path, user_id),
    )
    updated = cursor.rowcount
    conn.commit()
    conn.close()
    return updated > 0


def search_archive(query):
    user_id = require_user_id()
    like = "%" + query.replace("%", "").replace("_", "") + "%"
    conn = get_connection()
    cursor = conn.cursor()
    results = []
    cursor.execute(
        """
        SELECT id, title, category, start_date, end_date, description
        FROM milestones
        WHERE user_id = %s AND (title ILIKE %s OR category ILIKE %s OR COALESCE(description, '') ILIKE %s
           OR COALESCE(start_date, '') ILIKE %s OR COALESCE(end_date, '') ILIKE %s)
        ORDER BY start_date
        LIMIT 40
        """,
        (user_id, like, like, like, like, like),
    )
    for row in cursor.fetchall():
        results.append({"kind": "milestone", "id": row["id"], "title": row["title"], "when": row["start_date"], "detail": row["description"] or ""})
    cursor.execute(
        """
        SELECT id, title, category, event_date, summary, insight, place_name, emotion
        FROM life_events
        WHERE user_id = %s AND (title ILIKE %s OR category ILIKE %s OR COALESCE(summary, '') ILIKE %s
           OR COALESCE(insight, '') ILIKE %s OR COALESCE(place_name, '') ILIKE %s
           OR COALESCE(emotion, '') ILIKE %s OR event_date ILIKE %s)
        ORDER BY event_date
        LIMIT 40
        """,
        (user_id, like, like, like, like, like, like, like),
    )
    for row in cursor.fetchall():
        results.append({
            "kind": "event",
            "id": row["id"],
            "title": row["title"],
            "when": row["event_date"],
            "detail": " ".join(part for part in (row["place_name"], row["summary"], row["insight"]) if part),
        })
    cursor.execute(
        """
        SELECT id, name, relation_type, notes
        FROM persons
        WHERE user_id = %s AND (name ILIKE %s OR relation_type ILIKE %s OR COALESCE(notes, '') ILIKE %s)
        ORDER BY name
        LIMIT 40
        """,
        (user_id, like, like, like),
    )
    for row in cursor.fetchall():
        cursor.execute(
            """
            SELECT e.id FROM life_events e
            JOIN event_persons ep ON ep.event_id = e.id
            WHERE ep.person_id = %s AND e.user_id = %s
            ORDER BY e.event_date LIMIT 1
            """,
            (row["id"], user_id),
        )
        linked = cursor.fetchone()
        results.append({"kind": "person", "id": row["id"], "title": row["name"], "when": row["relation_type"], "detail": row["notes"] or "", "node_key": ("event-" + str(linked["id"])) if linked else None})
    cursor.execute(
        """
        SELECT path, shooting_time, time_confidence, file_type, node_key
        FROM assets
        WHERE user_id = %s AND (path ILIKE %s OR COALESCE(shooting_time, '') ILIKE %s)
        ORDER BY shooting_time DESC NULLS LAST
        LIMIT 40
        """,
        (user_id, like, like),
    )
    for row in cursor.fetchall():
        when = row["shooting_time"] or "未知时间"
        if row["time_confidence"] == "unknown":
            when = "未知时间"
        elif row["time_confidence"] == "inferred":
            when = "推测时间 " + (row["shooting_time"] or "")
        results.append({"kind": "asset", "id": row["path"], "title": row["file_type"], "when": when, "detail": row["path"], "node_key": row["node_key"]})
    conn.close()
    return results


def export_backup():
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    payload = {"version": 1}
    for table in ("user_profile", "milestones", "persons", "assets", "life_events", "star_positions"):
        cursor.execute(f"SELECT * FROM {table} WHERE user_id = %s", (user_id,))
        payload[table] = [dict(row) for row in cursor.fetchall()]
    cursor.execute(
        """
        SELECT asset_path, person_id FROM asset_persons
        WHERE asset_path IN (SELECT path FROM assets WHERE user_id = %s)
          AND person_id IN (SELECT id FROM persons WHERE user_id = %s)
        """,
        (user_id, user_id),
    )
    payload["asset_persons"] = [dict(row) for row in cursor.fetchall()]
    cursor.execute(
        """
        SELECT event_id, person_id FROM event_persons
        WHERE event_id IN (SELECT id FROM life_events WHERE user_id = %s)
        """,
        (user_id,),
    )
    payload["event_persons"] = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return payload


def import_backup(payload):
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise ValueError("无法识别的备份")
    user_id = require_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM event_persons WHERE event_id IN (SELECT id FROM life_events WHERE user_id = %s)", (user_id,))
    cursor.execute("DELETE FROM asset_persons WHERE asset_path IN (SELECT path FROM assets WHERE user_id = %s)", (user_id,))
    cursor.execute("DELETE FROM life_events WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM assets WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM persons WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM milestones WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM user_profile WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM star_positions WHERE user_id = %s", (user_id,))
    for row in payload.get("milestones") or []:
        cursor.execute(
            """
            INSERT INTO milestones (id, title, category, start_date, end_date, description, user_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (row["id"], row["title"], row.get("category"), row.get("start_date"), row.get("end_date"), row.get("description"), user_id),
        )
    for row in payload.get("persons") or []:
        cursor.execute(
            "INSERT INTO persons (id, name, relation_type, notes, user_id) VALUES (%s, %s, %s, %s, %s)",
            (row["id"], row["name"], row.get("relation_type"), row.get("notes"), user_id),
        )
    for row in payload.get("user_profile") or []:
        cursor.execute(
            """
            INSERT INTO user_profile (name, birth_date, birth_place, birth_lat, birth_lon, death_date, user_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (row.get("name"), row.get("birth_date"), row.get("birth_place"), row.get("birth_lat"), row.get("birth_lon"), row.get("death_date"), user_id),
        )
    for row in payload.get("assets") or []:
        cursor.execute(
            """
            INSERT INTO assets (path, file_type, shooting_time, time_confidence, latitude, longitude, source, milestone_id, user_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, path) DO UPDATE SET
                file_type = EXCLUDED.file_type,
                shooting_time = EXCLUDED.shooting_time,
                time_confidence = EXCLUDED.time_confidence,
                latitude = EXCLUDED.latitude,
                longitude = EXCLUDED.longitude,
                source = EXCLUDED.source,
                milestone_id = EXCLUDED.milestone_id
            """,
            (row["path"], row["file_type"], row.get("shooting_time"), row.get("time_confidence"), row.get("latitude"), row.get("longitude"), row.get("source"), row.get("milestone_id"), user_id),
        )
    for row in payload.get("asset_persons") or []:
        cursor.execute(
            "INSERT INTO asset_persons (asset_path, person_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (row["asset_path"], row["person_id"]),
        )
    for row in payload.get("life_events") or []:
        cursor.execute(
            """
            INSERT INTO life_events (id, title, category, event_date, end_date, summary, emotion, insight, place_name, user_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (row["id"], row["title"], row["category"], row["event_date"], row.get("end_date"), row.get("summary"), row.get("emotion"), row.get("insight"), row.get("place_name"), user_id),
        )
    for row in payload.get("event_persons") or []:
        cursor.execute(
            "INSERT INTO event_persons (event_id, person_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (row["event_id"], row["person_id"]),
        )
    for row in payload.get("star_positions") or []:
        key = row["node_key"]
        if not str(key).startswith(str(user_id) + ":"):
            key = str(user_id) + ":" + str(key)
        cursor.execute(
            """
            INSERT INTO star_positions (node_key, x, y, user_id)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (node_key) DO UPDATE SET x = EXCLUDED.x, y = EXCLUDED.y, user_id = EXCLUDED.user_id
            """,
            (key, row["x"], row["y"], user_id),
        )
    conn.commit()
    conn.close()

def _day(value):
    if not value:
        return None
    text = str(value).strip()[:10].replace(":", "-").replace(".", "-")
    return text if len(text) == 10 else None


def place_assets_on_story(user_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, event_date, end_date FROM life_events WHERE user_id = %s", (user_id,))
    events = [dict(row) for row in cursor.fetchall()]
    cursor.execute("SELECT id, start_date, end_date FROM milestones WHERE user_id = %s", (user_id,))
    milestones = [dict(row) for row in cursor.fetchall()]
    cursor.execute(
        """
        SELECT path, shooting_time FROM assets
        WHERE user_id = %s AND node_key IS NULL AND time_confidence <> 'unknown'
        """,
        (user_id,),
    )
    for asset in cursor.fetchall():
        day = _day(asset["shooting_time"])
        if not day:
            continue
        chosen = None
        for event in events:
            start = _day(event["event_date"])
            end = _day(event["end_date"]) or start
            if start and start <= day <= end:
                chosen = "event-" + str(event["id"])
                break
        if not chosen:
            for milestone in milestones:
                start = _day(milestone["start_date"])
                end = _day(milestone["end_date"]) or "9999-12-31"
                if start and start <= day <= end:
                    chosen = "milestone-" + str(milestone["id"])
                    break
        if chosen:
            cursor.execute(
                "UPDATE assets SET node_key = %s WHERE path = %s AND user_id = %s",
                (chosen, asset["path"], user_id),
            )
    conn.commit()
    conn.close()
