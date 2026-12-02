-- Move assets to a per-user identity: PRIMARY KEY (user_id, path).
--
-- Why: `path` alone was the primary key, so two people scanning the same folder
-- on one machine fought over one row — the second import silently inserted
-- nothing. Run this once against an existing database, then `init.sql` keeps
-- fresh installs in the new shape.
--
-- Safe to re-run: every step checks the current state first.
--
--   psql "$BYGONE_DSN" -f postgresql/migrate_assets_user_pk.sql

BEGIN;

-- 1. asset_persons no longer has a foreign key to a unique path.
DO $$
DECLARE
    constraint_name TEXT;
BEGIN
    FOR constraint_name IN
        SELECT c.conname
        FROM pg_constraint c
        WHERE c.conrelid = 'asset_persons'::regclass
          AND c.contype = 'f'
          AND c.confrelid = 'assets'::regclass
    LOOP
        EXECUTE format('ALTER TABLE asset_persons DROP CONSTRAINT %I', constraint_name);
    END LOOP;
END $$;

-- 2. Every asset must have an owner. Legacy rows from the single-user era adopt
--    the first account; if there is no account at all they cannot be placed.
UPDATE assets
SET user_id = (SELECT MIN(id) FROM users)
WHERE user_id IS NULL;

DELETE FROM assets WHERE user_id IS NULL;

ALTER TABLE assets ALTER COLUMN user_id SET NOT NULL;

-- 3. Swap the primary key.
ALTER TABLE assets DROP CONSTRAINT IF EXISTS assets_pkey;

ALTER TABLE assets
    ADD CONSTRAINT assets_pkey PRIMARY KEY (user_id, path);

COMMIT;
