#!/usr/bin/env bash
set -euo pipefail

app_root=/opt/hidevideo/app
venv_root=/opt/hidevideo/venv
api_env=/opt/hidevideo/.env
worker_env=/var/lib/hidevideo/worker.env

cd "$app_root"
set -a
. "$api_env"
set +a

install -d -m 0755 /var/lib/hidevideo/uploads /var/lib/hidevideo/jobs
install -d -o hidevideo-worker -g hidevideo-worker -m 0750 \
  /var/lib/hidevideo/work /var/lib/hidevideo/models \
  /var/lib/hidevideo/models/yolo /var/lib/hidevideo/models/clip \
  /var/lib/hidevideo/models/torch

"$venv_root/bin/alembic" upgrade head

cloudflared tunnel --config /etc/cloudflared/config.yml run \
  >>/var/log/cloudflared.log 2>&1 &
tunnel_pid=$!

runuser --login hidevideo-worker --shell /bin/bash --command \
  "set -a; . $worker_env; set +a; cd $app_root; exec $venv_root/bin/python -m backend.workers.cli --worker-id \${HIDEVIDEO_WORKER_ID:-gpu-a4500-01} --worker-class model-lab --device-index \${HIDEVIDEO_DEVICE_INDEX:-0}" \
  >>/var/log/hidevideo-worker.log 2>&1 &
worker_pid=$!

"$venv_root/bin/uvicorn" backend.main:app --host 127.0.0.1 --port 8000 \
  --workers 1 --no-access-log >>/var/log/hidevideo-api.log 2>&1 &
api_pid=$!

shutdown() {
  kill "$api_pid" "$worker_pid" "$tunnel_pid" 2>/dev/null || true
  wait "$api_pid" "$worker_pid" "$tunnel_pid" 2>/dev/null || true
}
trap shutdown EXIT INT TERM

wait -n "$api_pid" "$worker_pid" "$tunnel_pid"
exit 1
