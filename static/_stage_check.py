import os
from backend.config_store import get_config
os.environ["BYGONE_DSN"] = get_config("database_dsn")
from backend.accounts import current_user_id
from backend.archive import export_backup, place_assets_on_story, search_archive
from backend.database import get_connection, init_db
import tempfile
init_db()
conn = get_connection()
cursor = conn.cursor()
cursor.execute("DELETE FROM users WHERE username = 'stage-check'")
cursor.execute("INSERT INTO users (username, password_hash, is_admin) VALUES ('stage-check', 'x', false) RETURNING id")
user_id = cursor.fetchone()["id"]
cursor.execute("INSERT INTO life_events (title, category, event_date, user_id) VALUES ('学会走路', 'growth', '1987-10-13', %s) RETURNING id", (user_id,))
event_id = cursor.fetchone()["id"]
folder = tempfile.mkdtemp()
photo = os.path.join(folder, "walk.jpg")
open(photo, "wb").write(b"photo-bytes")
unknown = os.path.join(folder, "unknown.jpg")
open(unknown, "wb").write(b"unknown")
cursor.execute("INSERT INTO assets (path, file_type, shooting_time, time_confidence, source, user_id) VALUES (%s, 'image', '1987-10-13 10:00:00', 'exif', 'scan', %s)", (photo, user_id))
cursor.execute("INSERT INTO assets (path, file_type, shooting_time, time_confidence, source, user_id) VALUES (%s, 'image', NULL, 'unknown', 'scan', %s)", (unknown, user_id))
cursor.execute("INSERT INTO persons (name, relation_type, user_id) VALUES ('妈妈', '家人', %s) RETURNING id", (user_id,))
person_id = cursor.fetchone()["id"]
cursor.execute("INSERT INTO event_persons (event_id, person_id) VALUES (%s, %s)", (event_id, person_id))
conn.commit()
conn.close()
current_user_id.set(user_id)
place_assets_on_story(user_id)
conn = get_connection()
cursor = conn.cursor()
cursor.execute("SELECT node_key, time_confidence FROM assets WHERE user_id = %s", (user_id,))
placed = [dict(row) for row in cursor.fetchall()]
print("PLACED", placed)
assert any(row["node_key"] == "event-" + str(event_id) and row["time_confidence"] == "exif" for row in placed)
assert any(row["node_key"] is None and row["time_confidence"] == "unknown" for row in placed)
found = search_archive("妈妈")
print("SEARCH", found[0]["node_key"])
assert found[0]["node_key"] == "event-" + str(event_id)
payload = export_backup()
assert len(payload["assets"]) == 2
print("EXPORT", len(payload["assets"]))
cursor.execute("DELETE FROM event_persons WHERE event_id = %s", (event_id,))
cursor.execute("DELETE FROM assets WHERE user_id = %s", (user_id,))
cursor.execute("DELETE FROM persons WHERE user_id = %s", (user_id,))
cursor.execute("DELETE FROM life_events WHERE user_id = %s", (user_id,))
cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))
conn.commit()
conn.close()
print("CLEAN")
