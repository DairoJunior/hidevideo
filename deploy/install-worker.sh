#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi

id hidevideo-worker >/dev/null 2>&1 || useradd --system --home /var/lib/hidevideo --shell /usr/sbin/nologin hidevideo-worker
install -d -o hidevideo-worker -g hidevideo-worker -m 0700 /var/lib/hidevideo/work
install -o root -g root -m 0644 deploy/systemd/hidevideo-worker.service /etc/systemd/system/hidevideo-worker.service
chmod 0600 /opt/hidevideo/.env
systemctl daemon-reload
echo "Instalado. Configure HIDEVIDEO_WORKER_ID/HIDEVIDEO_DEVICE_INDEX e habilite após o teste canário."
