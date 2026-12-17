#!/usr/bin/env bash
# Lanza el job de churn aislado (entrenar | puntuar) y registra la salida.
# Código 75: ya hay otro job de churn en curso (lock en logs/.churn_job.lock).
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs

exec 9>"logs/.churn_job.lock"
flock -n 9 || { echo "otro job de churn en curso" >&2; exit 75; }

{
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') churn_job $* ==="
  docker compose --profile jobs run --rm -T churn-job "$@"
} 2>&1 | tee -a logs/churn_job.log
exit "${PIPESTATUS[0]}"
