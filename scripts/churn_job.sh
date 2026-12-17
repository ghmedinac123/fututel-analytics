#!/usr/bin/env bash
# Lanza el job de churn aislado (entrenar | puntuar) y registra la salida.
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs

{
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') churn_job $* ==="
  docker compose --profile jobs run --rm churn-job "$@"
} 2>&1 | tee -a logs/churn_job.log
exit "${PIPESTATUS[0]}"
