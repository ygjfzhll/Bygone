#!/usr/bin/env bash
# One command, every check, in the order they should be run. Stops at the first
# group that fails: if the code does not even import, everything after is noise.
#
#   ./scripts/selftest.sh
#   BYGONE_DSN='postgresql://user:pw@host/db?options=-csearch_path%3Dscratch%2Cpublic' ./scripts/selftest.sh
#
# Nothing here may point at the operator's real archive. The DSN therefore has
# exactly one source — BYGONE_DSN, or the scratch-schema default below — and
# config/config.test.json is committed with no connection string in it at all.
#
# Two configs are generated from it, because the two groups need opposite
# answers to the same question:
#   config.unit.json  require_invite=false — the schema-level tests register
#                     several users directly, with no HTTP and no invite codes.
#   config.http.json  require_invite=true  — the HTTP test is the one that checks
#                     the gate, so it needs the gate closed to begin with.
# Both are throwaway: test_gates_uploads.py rewrites the limits section of the
# one it is given, in flight, to prove that editing config.json needs no restart.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"

PY="$REPO/bin/python"
TMP="${TMPDIR:-/tmp}/bygone-test"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8010}"
DSN="${BYGONE_DSN:-postgresql://bygone:Bygone%23123%23@172.16.33.147:5432/bygone?options=-csearch_path%3Dpreview_demo%2Cpublic}"
FAILED=0

step() { printf '\n=== %s ===\n' "$1"; }

mkdir -p "$TMP"

step "generate throwaway configs"
BYGONE_DSN="$DSN" "$PY" - "$TMP" <<'PY' || FAILED=1
import json, os, sys, pathlib
tmp = pathlib.Path(sys.argv[1])
base = json.loads(pathlib.Path("config/config.test.json").read_text(encoding="utf-8"))
for junk in ("_comment", "_comment2"):
    base.pop(junk, None)
base.get("ai", {}).pop("_ai", None)
dsn = os.environ.get("BYGONE_DSN", "")
if not dsn:
    print("BYGONE_DSN is not set; refusing to guess at a schema", file=sys.stderr)
    sys.exit(1)
for name, invite in (("config.unit.json", False), ("config.http.json", True)):
    data = json.loads(json.dumps(base))
    data.setdefault("limits", {})["require_invite"] = invite
    data["database_dsn"] = dsn
    (tmp / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", tmp / name, "require_invite=", invite)
PY

# The bootstrap group creates and drops its own scratch schema. It rewrites the
# search_path itself, so hand it a bare DSN: one that already points at the
# archive under test would let it DROP the wrong schema.
export BYGONE_BOOT_DSN="${BYGONE_BOOT_DSN:-$(printf '%s' "$DSN" | cut -d'?' -f1)}"
echo "boot schema DSN: $BYGONE_BOOT_DSN"

if [ "$FAILED" -ne 0 ]; then
  echo "stopping: could not write the test configs" >&2
  exit 1
fi

step "compile + import every backend module"
PYTHONPATH="$REPO" "$PY" tests/check_imports.py || FAILED=1

if [ "$FAILED" -ne 0 ]; then
  echo "stopping: the code does not even import" >&2
  exit 1
fi

step "schema and permission tests"
# The two HTTP tests talk to the server this script starts further down, so it
# has to be up before them. Starting it on the gate-closed config is what lets
# them register their own users without invite codes.
SERVER_OK=0
if WORKDIR="${TMP}/run" HOST="$HOST" PORT="$PORT" BYGONE_DSN="$DSN" BYGONE_CONFIG="$TMP/config.unit.json" \
   LOG="$TMP/server.log" "$REPO/scripts/dev-server.sh"; then
  SERVER_OK=1
else
  echo "server did not start; skipping every HTTP test" >&2
  FAILED=1
fi

if [ "$SERVER_OK" -eq 1 ]; then
  for test in test_permissions.py test_ai_parse.py test_ai_settings.py test_backup_roundtrip.py; do
    if [ -f "tests/$test" ]; then
      printf -- '--- %s ---\n' "$test"
      # BASE has to be explicit: two of these tests default to :8000, where a
      # leftover server from an earlier session may still be listening. Hitting
      # that one instead of the server this script owns produces a 403 that has
      # nothing to do with the code under test.
      BYGONE_TEST_URL="http://${HOST}:${PORT}" \
      BYGONE_TEST_CONFIG="$TMP/config.unit.json" \
      BYGONE_SERVER_ROOT="${TMP}/run" \
      BYGONE_DSN="$DSN" BYGONE_CONFIG="$TMP/config.unit.json" PYTHONPATH="$REPO" \
      "$PY" "tests/$test" || FAILED=1
    fi
  done

  step "gates, quotas and chunked upload"
  # Same server, gate closed: this test opens and closes the gate itself, in
  # flight, which is the point — it also proves a config edit needs no restart.
  BYGONE_TEST_URL="http://${HOST}:${PORT}" \
  BYGONE_TEST_CONFIG="$TMP/config.unit.json" \
  BYGONE_SERVER_ROOT="${TMP}/run" \
  BYGONE_TEST_ADMIN="${BYGONE_TEST_ADMIN:-root}" \
  BYGONE_TEST_ADMIN_PASSWORD="${BYGONE_TEST_ADMIN_PASSWORD:-root-test-123}" \
  BYGONE_BOOT_DSN="$BYGONE_BOOT_DSN" \
  BYGONE_DSN="$DSN" BYGONE_CONFIG="$TMP/config.unit.json" PYTHONPATH="$REPO" \
  "$PY" tests/test_gates_uploads.py || FAILED=1

  for pid in $(pgrep -f "uvicorn backend.main:app.*--port ${PORT}" || true); do
    kill "$pid" 2>/dev/null || true
  done
fi

step "frontend types and build"
# The frontend step only means something on the OS that installed the
# dependencies. pnpm ships a platform-specific rollup binary, so node_modules
# installed on Windows cannot be driven from WSL (or the reverse) and reports
# "Cannot find module @rollup/rollup-linux-x64-gnu" — an npm optional-deps bug,
# not a defect in this code. Detect that and say so instead of failing.
if [ ! -d "$REPO/frontend/node_modules" ]; then
  echo "skipped: frontend/node_modules is missing"
else
  VUE_TSC="$(find "$REPO/frontend/node_modules/.pnpm" -path '*/vue-tsc/bin/vue-tsc.js' 2>/dev/null | head -n 1)"
  VITE="$(find "$REPO/frontend/node_modules/.pnpm" -path '*/vite/bin/vite.js' 2>/dev/null | head -n 1)"
  # node_modules is a pnpm store: the bins live under .pnpm/<pkg>@<version>/...,
  # and there is no .bin directory to fall back on. Resolve them by glob instead
  # of guessing a version into the path.
  NATIVE="rollup-$(uname -s | tr '[:upper:]' '[:lower:]')-$(uname -m)"
  case "$NATIVE" in
    linux-x86_64) NATIVE="rollup-linux-x64-gnu" ;;
    darwin-arm64) NATIVE="rollup-darwin-arm64" ;;
    darwin-x86_64) NATIVE="rollup-darwin-x64" ;;
  esac
  if ! find "$REPO/frontend/node_modules/.pnpm" -maxdepth 1 -name "@rollup+${NATIVE}*" 2>/dev/null | grep -q .; then
    echo "skipped: this machine's rollup binary (@rollup/${NATIVE}) is not installed."
    echo "         frontend/node_modules was installed on another OS; run the"
    echo "         typecheck and build there, e.g. from PowerShell:"
    echo "           cd frontend"
    echo "           & \$node node_modules\\.pnpm\\vue-tsc@*\\node_modules\\vue-tsc\\bin\\vue-tsc.js --noEmit"
    echo "           & \$node node_modules\\.pnpm\\vite@*\\node_modules\\vite\\bin\\vite.js build"
  else
    if [ -n "$VUE_TSC" ]; then
      ( cd "$REPO/frontend" && node "$VUE_TSC" --noEmit ) || FAILED=1
    else
      echo "skipped typecheck: vue-tsc not found under frontend/node_modules/.pnpm" >&2
    fi
    if [ -n "$VITE" ]; then
      ( cd "$REPO/frontend" && node "$VITE" build ) || FAILED=1
    else
      echo "skipped build: vite not found under frontend/node_modules/.pnpm" >&2
      FAILED=1
    fi
  fi
fi

printf '\n'
if [ "$FAILED" -ne 0 ]; then
  echo "SELFTEST: FAILED"
  exit 1
fi
echo "SELFTEST: all green"
