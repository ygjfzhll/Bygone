import os
import sqlite3

from backend.config_store import get_config
import psycopg
from psycopg.rows import dict_row

def get_dsn():
    return os.environ.get("BYGONE_DSN") or get_config("database_dsn")


def get_connection():
    return psycopg.connect(get_dsn(), row_factory=dict_row)


def ensure_column(cursor, table, column, definition):
    # information_schema.columns needs an explicit schema, and hard-coding
    # 'public' made this a no-op under another search_path: the preview schema
    # (search_path=preview_demo,public) saw the public column and skipped its
    # own. to_regclass resolves through search_path, so the table we are about
    # to ALTER is the table we checked.
    cursor.execute(
        """
        SELECT 1
        FROM pg_attribute
        WHERE attrelid = to_regclass(%s) AND attname = %s AND NOT attisdropped
        """,
        (table, column),
    )
    if cursor.fetchone() is None:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _reset_identity(cursor, table):
    cursor.execute(
        f"""
        SELECT setval(
            pg_get_serial_sequence(%s, 'id'),
            GREATEST(COALESCE((SELECT MAX(id) FROM {table}), 1), 1),
            (SELECT COUNT(*) > 0 FROM {table})
        )
        """,
        (table,),
    )


def migrate_sqlite_if_empty(conn):
    sqlite_path = os.environ.get("BYGONE_SQLITE") or get_config("sqlite_path", "bygone.db")
    if not os.path.exists(sqlite_path):
        return
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM user_profile) +
            (SELECT COUNT(*) FROM milestones) +
            (SELECT COUNT(*) FROM persons) +
            (SELECT COUNT(*) FROM assets) +
            (SELECT COUNT(*) FROM life_events) AS n
        """
    )
    if cursor.fetchone()["n"]:
        return

    source = sqlite3.connect(sqlite_path)
    source.row_factory = sqlite3.Row
    src = source.cursor()

    # Assets belong to an owner now; legacy rows go to the first account.
    cursor.execute("SELECT MIN(id) AS id FROM users")
    owner_row = cursor.fetchone()
    owner_id = owner_row["id"] if owner_row else None
    if owner_id is None:
        source.close()
        return

    def rows(sql):
        try:
            src.execute(sql)
            return src.fetchall()
        except sqlite3.Error:
            return []

    for row in rows("SELECT * FROM milestones"):
        cursor.execute(
            """
            INSERT INTO milestones (id, title, category, start_date, end_date, description)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            (row["id"], row["title"], row["category"], row["start_date"], row["end_date"], row["description"]),
        )
    for row in rows("SELECT * FROM persons"):
        cursor.execute(
            """
            INSERT INTO persons (id, name, relation_type, notes)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            (row["id"], row["name"], row["relation_type"], row["notes"]),
        )
    for row in rows("SELECT * FROM user_profile"):
        death_date = row["death_date"] if "death_date" in row.keys() else None
        cursor.execute(
            """
            INSERT INTO user_profile (id, name, birth_date, birth_place, birth_lat, birth_lon, death_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            (row["id"], row["name"], row["birth_date"], row["birth_place"], row["birth_lat"], row["birth_lon"], death_date),
        )
    for row in rows("SELECT * FROM assets"):
        cursor.execute(
            """
            INSERT INTO assets (path, file_type, shooting_time, time_confidence, latitude, longitude, source, milestone_id, user_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, path) DO NOTHING
            """,
            (
                row["path"], row["file_type"], row["shooting_time"], row["time_confidence"],
                row["latitude"], row["longitude"], row["source"], row["milestone_id"], owner_id,
            ),
        )
    for row in rows("SELECT * FROM asset_persons"):
        cursor.execute(
            """
            INSERT INTO asset_persons (asset_path, person_id)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            """,
            (row["asset_path"], row["person_id"]),
        )
    for row in rows("SELECT * FROM life_events"):
        cursor.execute(
            """
            INSERT INTO life_events (id, title, category, event_date, end_date, summary, emotion, insight, place_name)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            (
                row["id"], row["title"], row["category"], row["event_date"], row["end_date"],
                row["summary"], row["emotion"], row["insight"], row["place_name"],
            ),
        )
    for row in rows("SELECT * FROM event_persons"):
        cursor.execute(
            """
            INSERT INTO event_persons (event_id, person_id)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            """,
            (row["event_id"], row["person_id"]),
        )
    for table in ("user_profile", "milestones", "persons", "life_events"):
        _reset_identity(cursor, table)
    source.close()


def create_table_if_missing(cursor, name, statement):
    cursor.execute(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = %s
        """,
        (name,),
    )
    if cursor.fetchone() is None:
        cursor.execute(statement)


def create_index_if_missing(cursor, name, statement):
    cursor.execute(
        "SELECT 1 FROM pg_indexes WHERE schemaname = 'public' AND indexname = %s",
        (name,),
    )
    if cursor.fetchone() is None:
        cursor.execute(statement)


def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    create_table_if_missing(cursor, "milestones", """
        CREATE TABLE milestones (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            title TEXT NOT NULL,
            category TEXT,
            start_date TEXT,
            end_date TEXT,
            description TEXT
        )
        """
    )
    create_table_if_missing(cursor, "persons", """
        CREATE TABLE persons (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            name TEXT NOT NULL,
            relation_type TEXT,
            notes TEXT
        )
        """
    )
    create_table_if_missing(cursor, "user_profile", """
        CREATE TABLE user_profile (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            name TEXT,
            birth_date TEXT,
            birth_place TEXT,
            birth_lat DOUBLE PRECISION,
            birth_lon DOUBLE PRECISION,
            death_date TEXT
        )
        """
    )
    ensure_column(cursor, "user_profile", "death_date", "TEXT")
    create_table_if_missing(cursor, "assets", """
        CREATE TABLE assets (
            path TEXT PRIMARY KEY,
            file_type TEXT NOT NULL,
            shooting_time TEXT,
            time_confidence TEXT CHECK (time_confidence IN ('exif', 'inferred', 'unknown')),
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            source TEXT,
            milestone_id INTEGER REFERENCES milestones(id)
        )
        """
    )
    create_table_if_missing(cursor, "asset_persons", """
        CREATE TABLE asset_persons (
            asset_path TEXT REFERENCES assets(path),
            person_id INTEGER REFERENCES persons(id),
            PRIMARY KEY (asset_path, person_id)
        )
        """
    )
    create_table_if_missing(cursor, "life_events", """
        CREATE TABLE life_events (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            event_date TEXT NOT NULL,
            end_date TEXT,
            summary TEXT,
            emotion TEXT,
            insight TEXT,
            place_name TEXT
        )
        """
    )
    create_table_if_missing(cursor, "event_persons", """
        CREATE TABLE event_persons (
            event_id INTEGER REFERENCES life_events(id),
            person_id INTEGER REFERENCES persons(id),
            PRIMARY KEY (event_id, person_id)
        )
        """
    )

    create_table_if_missing(cursor, "star_positions", """
        CREATE TABLE star_positions (
            node_key TEXT PRIMARY KEY,
            x DOUBLE PRECISION NOT NULL,
            y DOUBLE PRECISION NOT NULL
        )
        """
    )

    create_table_if_missing(cursor, "users", """
        CREATE TABLE users (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        )
        """
    )
    create_table_if_missing(cursor, "sessions", """
        CREATE TABLE sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id)
        )
        """
    )
    for table in ("user_profile", "milestones", "persons", "assets", "life_events", "star_positions"):
        ensure_column(cursor, table, "user_id", "INTEGER")
    ensure_column(cursor, "users", "is_admin", "BOOLEAN NOT NULL DEFAULT FALSE")
    ensure_column(cursor, "users", "disabled", "BOOLEAN NOT NULL DEFAULT FALSE")
    ensure_column(cursor, "users", "disabled_reason", "TEXT")
    ensure_column(cursor, "shares", "created_at", "TIMESTAMPTZ NOT NULL DEFAULT NOW()")
    ensure_column(cursor, "sessions", "last_seen", "TIMESTAMPTZ")
    ensure_column(cursor, "sessions", "expires_at", "TIMESTAMPTZ")
    ensure_column(cursor, "assets", "object_key", "TEXT")
    ensure_column(cursor, "assets", "node_key", "TEXT")
    # Content addressing: identical bytes are stored once, and a corrupted
    # transfer is caught at merge time instead of becoming a broken photo.
    ensure_column(cursor, "assets", "content_hash", "TEXT")
    ensure_column(cursor, "assets", "size_bytes", "BIGINT")
    ensure_column(cursor, "assets", "origin", "TEXT NOT NULL DEFAULT 'scan'")
    create_table_if_missing(cursor, "roles", """
        CREATE TABLE roles (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL
        )
        """
    )
    create_table_if_missing(cursor, "permissions", """
        CREATE TABLE permissions (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL
        )
        """
    )
    create_table_if_missing(cursor, "role_permissions", """
        CREATE TABLE role_permissions (
            role_id INTEGER NOT NULL REFERENCES roles(id),
            permission_id INTEGER NOT NULL REFERENCES permissions(id),
            PRIMARY KEY (role_id, permission_id)
        )
        """
    )
    create_table_if_missing(cursor, "user_roles", """
        CREATE TABLE user_roles (
            user_id INTEGER NOT NULL REFERENCES users(id),
            role_id INTEGER NOT NULL REFERENCES roles(id),
            PRIMARY KEY (user_id, role_id)
        )
        """
    )
    create_table_if_missing(cursor, "shares", """
        CREATE TABLE shares (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            owner_id INTEGER NOT NULL REFERENCES users(id),
            token TEXT NOT NULL UNIQUE,
            visibility TEXT NOT NULL CHECK (visibility IN ('person', 'public')),
            recipient_id INTEGER REFERENCES users(id),
            start_date TEXT,
            end_date TEXT
        )
        """
    )
    create_table_if_missing(cursor, "friendships", """
        CREATE TABLE friendships (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            requester_id INTEGER NOT NULL REFERENCES users(id),
            addressee_id INTEGER NOT NULL REFERENCES users(id),
            status TEXT NOT NULL CHECK (status IN ('pending', 'accepted')),
            UNIQUE (requester_id, addressee_id)
        )
        """
    )

    from backend.vectors import ensure_vector_store
    ensure_vector_store(cursor)

    # Invite gate (backend/invites.py): registration needs a code unless the
    # gate is off or nobody has registered yet.
    create_table_if_missing(cursor, "invites", """
        CREATE TABLE invites (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            code TEXT NOT NULL UNIQUE,
            created_by INTEGER REFERENCES users(id),
            uses_allowed INTEGER NOT NULL DEFAULT 1,
            uses_taken INTEGER NOT NULL DEFAULT 0,
            expires_at TIMESTAMPTZ,
            revoked BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    create_table_if_missing(cursor, "invite_uses", """
        CREATE TABLE invite_uses (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            invite_id INTEGER NOT NULL REFERENCES invites(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL,
            used_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    create_index_if_missing(cursor, "invite_uses_invite_idx", "CREATE INDEX invite_uses_invite_idx ON invite_uses(invite_id)")

    # Chunked uploads (backend/uploads.py): parts on disk, receipt in the DB.
    create_table_if_missing(cursor, "upload_sessions", """
        CREATE TABLE upload_sessions (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            size_bytes BIGINT NOT NULL,
            sha256 TEXT,
            node_key TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            message TEXT,
            asset_path TEXT,
            part_bytes INTEGER NOT NULL DEFAULT 4194304,
            received INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            finished_at TIMESTAMPTZ
        )
        """
    )
    create_index_if_missing(cursor, "upload_sessions_user_idx", "CREATE INDEX upload_sessions_user_idx ON upload_sessions(user_id, created_at)")
    create_index_if_missing(cursor, "assets_user_hash_idx", "CREATE INDEX assets_user_hash_idx ON assets(user_id, content_hash)")

    # AI budget ledger (backend/quota.py). Persistent on purpose: an in-memory
    # counter would hand the daily budget back on every restart.
    create_table_if_missing(cursor, "app_settings", """
        CREATE TABLE app_settings (
            name TEXT PRIMARY KEY,
            value JSONB NOT NULL
        )
        """
    )
    create_table_if_missing(cursor, "admin_actions", """
        CREATE TABLE admin_actions (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            actor_id INTEGER,
            action TEXT NOT NULL,
            target TEXT,
            detail TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """)
    create_table_if_missing(cursor, "ai_calls", """
        CREATE TABLE ai_calls (
            id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            model_name TEXT NOT NULL,
            role TEXT NOT NULL,
            ok BOOLEAN NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """)
    create_table_if_missing(cursor, "ai_usage", """
        CREATE TABLE ai_usage (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            calls INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day)
        )
        """
    )

    migrate_sqlite_if_empty(conn)
    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print("PostgreSQL schema is ready.")
