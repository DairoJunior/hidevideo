#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi

worker_env=/opt/hidevideo/secrets/worker.env
web_env=/opt/hidevideo/secrets/web.env
tunnel_env=/opt/hidevideo/secrets/tunnel.env

[[ -s ${worker_env} ]] || { echo "Configure worker.env primeiro." >&2; exit 1; }
install -d -o root -g root -m 0700 /opt/hidevideo/secrets
install -d -o 10001 -g 10001 -m 0700 \
  /var/lib/hidevideo/web/uploads \
  /var/lib/hidevideo/web/jobs \
  /var/lib/hidevideo/web/auth

if [[ ! -s ${web_env} ]]; then
  auth_secret=$(openssl rand -hex 48)
  tmp_web=$(mktemp /opt/hidevideo/secrets/web.env.XXXXXX)
  grep -E '^(DATABASE_URL|PGSSLROOTCERT|R2_ENDPOINT_URL|R2_BUCKET|R2_ACCESS_KEY_ID|R2_SECRET_ACCESS_KEY|R2_REGION)=' "${worker_env}" >"${tmp_web}"
  {
    printf 'AUTH_SECRET_KEY=%s\n' "${auth_secret}"
    printf '%s\n' \
      'AUTH_COOKIE_SECURE=1' \
      'ADVERSARIAL_VIDEO_ALLOWED_ORIGINS=https://app.hidevideo.win,https://hidevideo.pro,https://www.hidevideo.pro' \
      'ADVERSARIAL_VIDEO_ALLOWED_HOSTS=app.hidevideo.win,hidevideo.pro,www.hidevideo.pro,127.0.0.1,localhost' \
      'PUBLIC_BASE_URL=https://app.hidevideo.win' \
      'HIDEVIDEO_DIRECT_R2_UPLOAD=1' \
      'HIDEVIDEO_DESKTOP_PAIRING=1' \
      'HIDEVIDEO_DISTRIBUTED_WORKERS=1' \
      'HIDEVIDEO_MAX_ACTIVE_JOBS_PER_USER=2' \
      'HIDEVIDEO_MAX_PENDING_JOBS_GLOBAL=100'
  } >>"${tmp_web}"
  install -m 0600 -o root -g root "${tmp_web}" "${web_env}"
  rm -f "${tmp_web}"
fi

if [[ ! -e ${tunnel_env} ]]; then
  install -m 0600 -o root -g root /dev/null "${tunnel_env}"
fi

install -m 0644 -o root -g root \
  deploy/systemd/hidevideo-web-container.service \
  /etc/systemd/system/hidevideo-web-container.service
install -m 0644 -o root -g root \
  deploy/systemd/hidevideo-tunnel-container.service \
  /etc/systemd/system/hidevideo-tunnel-container.service
install -m 0700 -o root -g root \
  deploy/configure-container-tunnel-token.sh \
  /usr/local/sbin/hidevideo-configure-tunnel

systemctl daemon-reload
echo "Camada web instalada sem exposição pública. Valide http://127.0.0.1:8000 antes de ativar o túnel."
