#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ -f bygone.pid ]]; then
  pid="$(cat bygone.pid)"
  kill "$pid" 2>/dev/null || true
  pkill -P "$pid" 2>/dev/null || true
  rm -f bygone.pid
fi

pkill -f "uvicorn backend.main:app" 2>/dev/null || true
echo "已停止"