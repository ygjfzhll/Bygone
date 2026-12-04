#!/usr/bin/env bash
# Rebuild the preview_demo schema from scratch.
#
#   ./scripts/rebuild-preview.sh
#
# preview_demo is the throwaway schema the tests and the demo run against. It is
# dropped and recreated every time, so anything you care about must live in the
# real schema instead. Requires BYGONE_DSN to point at a database where the
# bygone role may create schemas.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"

# Same caveat as dev-server.sh: a default for this repo's shared dev box, not a
# secret embedded in the product. Override with BYGONE_DSN.
DSN="${BYGONE_DSN:-postgresql://bygone:Bygone%23123%23@172.16.33.147:5432/bygone}"
SCHEMA="${SCHEMA:-preview_demo}"

"$REPO/bin/python" - "$DSN" "$SCHEMA" <<'PY'
import sys

import psycopg
from psycopg.rows import dict_row

dsn, schema = sys.argv[1], sys.argv[2]

# A plain connection, without search_path options: CREATE/DROP SCHEMA has to
# happen before anything looks for tables.
conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
cursor = conn.cursor()
cursor.execute("DROP SCHEMA IF EXISTS %s CASCADE" % schema)
cursor.execute("CREATE SCHEMA %s" % schema)
conn.close()

# Now build the schema inside it, exactly the way a fresh install does.
conn = psycopg.connect(
    dsn + ("&" if "?" in dsn else "?") + "options=-csearch_path%%3D%s%%2Cpublic" % schema,
    autocommit=True,
    row_factory=dict_row,
)
cursor = conn.cursor()
from backend.database import init_db  # noqa: E402  (path comes from the DSN above)

init_db()
cursor.execute(
    "SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = %s", (schema,)
)
print("rebuilt schema=%s tables=%d" % (schema, cursor.fetchone()["n"]))
conn.close()
PY
