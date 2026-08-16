#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ ${EUID} -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi

env_file=/opt/hidevideo/secrets/tunnel.env
read -r -s -p "Token do túnel Cloudflare: " tunnel_token
printf '\n'
tunnel_token=${tunnel_token#TUNNEL_TOKEN=}

if [[ ! ${tunnel_token} =~ ^eyJ[A-Za-z0-9._-]{80,}$ ]]; then
  echo "Token de túnel inválido. Use o token exibido em Networking > Tunnels > Add a replica." >&2
  exit 1
fi

tmp_file=$(mktemp /opt/hidevideo/secrets/tunnel.env.XXXXXX)
printf 'TUNNEL_TOKEN=%s\n' "${tunnel_token}" >"${tmp_file}"
install -m 0600 -o root -g root "${tmp_file}" "${env_file}"
rm -f "${tmp_file}"
unset tunnel_token
echo "Token salvo com permissão 0600."
