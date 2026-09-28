#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi

install -d -o root -g root -m 0700 /opt/hidevideo/secrets
install -d -o 10001 -g 10001 -m 0700 /var/lib/hidevideo/work
install -d -o 10001 -g 10001 -m 0750 /var/lib/hidevideo/models

if [[ ! -e /opt/hidevideo/secrets/worker.env ]]; then
  install -m 0600 -o root -g root /dev/null /opt/hidevideo/secrets/worker.env
fi
install -m 0644 -o root -g root \
  deploy/systemd/hidevideo-gpu-worker-container.service \
  /etc/systemd/system/hidevideo-gpu-worker-container.service
install -m 0644 -o root -g root \
  deploy/systemd/hidevideo-cpu-worker-container@.service \
  /etc/systemd/system/hidevideo-cpu-worker-container@.service
install -m 0700 -o root -g root \
  deploy/configure-container-worker-secrets.sh \
  /usr/local/sbin/hidevideo-configure-worker

systemctl daemon-reload
echo "Workers instalados, mas desativados. Configure worker.env e valide antes de habilitar."
echo "Classes CPU disponíveis: hidevideo-cpu-worker-container@cpu-video e @cpu-audio."
