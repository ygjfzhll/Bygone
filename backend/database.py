import os
import sqlite3

DB_PATH = "bygone.db"

def get_db_path():
    return os.environ.get("BYGONE_DB", DB_PATH)

def get_connection():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    return conn

def ensure_column(cursor, table, column, definition):
    cursor.execute(f"PRAGMA table_info({table})")
    columns = {row[1] for row in cursor.fetchall()}
    if column not in columns:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    # Media metadata only. Original files stay where they are.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS assets (
            path TEXT PRIMARY KEY,
            file_type TEXT NOT NULL,
            shooting_time TEXT,
            time_confidence TEXT CHECK(time_confidence IN ('exif', 'inferred', 'unknown')),
            latitude REAL,
            longitude REAL,
            source TEXT,
            milestone_id INTEGER,
            FOREIGN KEY (milestone_id) REFERENCES milestones(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_profile (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            birth_date TEXT,
            birth_place TEXT,
            birth_lat REAL,
            birth_lon REAL,
            death_date TEXT
        )
    """)
    ensure_column(cursor, "user_profile", "death_date", "TEXT")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS milestones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT,
            start_date TEXT,
            end_date TEXT,
            description TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS persons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            relation_type TEXT,
            notes TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS asset_persons (
            asset_path TEXT,
            person_id INTEGER,
            PRIMARY KEY (asset_path, person_id),
            FOREIGN KEY (asset_path) REFERENCES assets(path),
            FOREIGN KEY (person_id) REFERENCES persons(id)
        )
    """)

    # User-written moments on the life trajectory. Nothing here is inferred.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS life_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            event_date TEXT NOT NULL,
            end_date TEXT,
            summary TEXT,
            emotion TEXT,
            insight TEXT,
            place_name TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS event_persons (
            event_id INTEGER,
            person_id INTEGER,
            PRIMARY KEY (event_id, person_id),
            FOREIGN KEY (event_id) REFERENCES life_events(id),
            FOREIGN KEY (person_id) REFERENCES persons(id)
        )
    """)

    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
    print("Database initialized successfully with expanded life trajectory schema.")
