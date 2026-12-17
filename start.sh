#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ -f bin/activate ]]; then
  # shellcheck disable=SC1091
  source bin/activate
fi

if [[ -f bygone.pid ]] && kill -0 "$(cat bygone.pid)" 2>/dev/null; then
  echo "Bygone 已在运行"
  exit 0
fi

nohup python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-exclude config > bygone.log 2>&1 &
echo $! > bygone.pid
echo "已启动：http://127.0.0.1:8000"
echo "日志：bygone.log"