#!/usr/bin/env bash
# Start a throwaway Bygone server and do not return until it answers.
#
#   ./scripts/dev-server.sh                       # config: /tmp/bygone-test/config.http.json
#   BYGONE_CONFIG=/path/to/config.json PORT=8011 ./scripts/dev-server.sh
#
# Everything lands outside the repository: cwd is $WORKDIR (default
# /tmp/bygone-test/run) so storage/ is created there and test uploads never
# touch the real archive. Startup runs init_db() and ensure_admin() against a
# real database, so a bad schema or bad credentials shows up here rather than
# later as an inexplicable 404.
#
# Two things this script refuses to guess at, because both produce a server that
# looks healthy while answering from somewhere else:
#   1. the port must be silent before starting, so a leftover process from an
#      earlier session cannot be mistaken for the one just launched;
#   2. the launched PID must still be alive when the port starts answering.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="${TMPDIR:-/tmp}/bygone-test"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8010}"
WORKDIR="${WORKDIR:-$TMP/run}"
CONFIG="${BYGONE_CONFIG:-$TMP/config.http.json}"
LOG="${LOG:-$TMP/server.log}"
# The DSN is a default, not a baked-in credential: a checkout pointed at another
# database only has to export BYGONE_DSN. It still carries a password because this
# repo's dev database is a shared box, and writing it down is what makes
# ./scripts/selftest.sh runnable by someone who has never seen this machine.
DSN="${BYGONE_DSN:-postgresql://bygone:Bygone%23123%23@172.16.33.147:5432/bygone?options=-csearch_path%3Dpreview_demo%2Cpublic}"

if [ ! -f "$CONFIG" ]; then
  echo "no config at $CONFIG" >&2
  echo "copy one first:  mkdir -p $TMP && cp $REPO/config/config.test.json $CONFIG" >&2
  exit 1
fi

mkdir -p "$WORKDIR" "$(dirname "$LOG")"

PATTERN="uvicorn backend.main:app.*--port ${PORT}"
URL="http://${HOST}:${PORT}/api/limits"

for pid in $(pgrep -f "$PATTERN" || true); do
  kill "$pid" 2>/dev/null || true
done

# pkill -f is not used above: in some sandboxes it dies with "Permission
# denied". Neither is a kill enough on its own — wait until the port actually
# goes quiet, otherwise the readiness poll below can be answered by the process
# we just tried to replace, and every check that depends on this config file
# silently runs against the wrong server.
for _ in $(seq 1 20); do
  if ! curl -sf -o /dev/null "$URL" 2>/dev/null; then break; fi
  sleep 0.5
done
if curl -sf -o /dev/null "$URL" 2>/dev/null; then
  echo "port ${PORT} is still answering and nothing here owns it:" >&2
  pgrep -af "uvicorn backend.main:app" >&2 || true
  echo "refusing to start; that server is reading some other config" >&2
  exit 1
fi

cd "$WORKDIR" || exit 1
setsid env PYTHONPATH="$REPO" BYGONE_DSN="$DSN" BYGONE_CONFIG="$CONFIG" \
  "$REPO/bin/python" -m uvicorn backend.main:app --host "$HOST" --port "$PORT" > "$LOG" 2>&1 &
SERVER_PID=$!
disown || true

for _ in $(seq 1 40); do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    echo "server process $SERVER_PID exited during startup:" >&2
    tail -n 40 "$LOG" >&2
    exit 1
  fi
  if curl -sf -o /dev/null "$URL" 2>/dev/null; then
    echo "ready: $URL  pid=$SERVER_PID  config=$CONFIG  cwd=$WORKDIR  log=$LOG"
    exit 0
  fi
  sleep 0.5
done

echo "server did not answer within 20s; last 40 lines of $LOG:" >&2
tail -n 40 "$LOG" >&2
exit 1
