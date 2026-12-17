import json

from backend.database import get_connection


def load_setting(name):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM app_settings WHERE name = %s", (name,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    value = row["value"]
    return value if isinstance(value, dict) else json.loads(value)


def save_setting(name, value):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO app_settings (name, value)
        VALUES (%s, %s::jsonb)
        ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value
        """,
        (name, json.dumps(value, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def seed_setting(name):
    current = load_setting(name)
    if current:
        return current
    from backend.config_store import get_config
    value = get_config(name, {}) or {}
    if not isinstance(value, dict):
        value = {}
    save_setting(name, value)
    return value
