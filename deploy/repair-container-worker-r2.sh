#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ ${EUID} -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi

env_file=/opt/hidevideo/secrets/worker.env
if [[ ! -f ${env_file} ]]; then
  echo "Configuração do worker ausente." >&2
  exit 1
fi

read -r -s -p "ID da chave de acesso R2 (32 caracteres): " r2_access_key
printf '\n'
read -r -s -p "Chave secreta R2 (64 caracteres): " r2_secret_key
printf '\n'
if [[ ! ${r2_access_key} =~ ^[[:xdigit:]]{32}$ ]]; then
  echo "ID da chave R2 inválido: esperado 32 caracteres hexadecimais." >&2
  exit 1
fi
if [[ ! ${r2_secret_key} =~ ^[[:xdigit:]]{64}$ ]]; then
  echo "Chave secreta R2 inválida: esperado 64 caracteres hexadecimais." >&2
  exit 1
fi

tmp_file=$(mktemp /opt/hidevideo/secrets/worker.env.XXXXXX)
trap 'rm -f "${tmp_file:-}"; unset r2_access_key r2_secret_key' EXIT
{
  grep -v '^R2_' "${env_file}"
  printf '%s\n' \
    'R2_ENDPOINT_URL=https://d3bc586cacbb653ce326eec4c213ba02.r2.cloudflarestorage.com' \
    'R2_BUCKET=hidevideo-media' \
    'R2_REGION=auto'
  printf 'R2_ACCESS_KEY_ID=%s\n' "${r2_access_key}"
  printf 'R2_SECRET_ACCESS_KEY=%s\n' "${r2_secret_key}"
} > "${tmp_file}"
install -m 0600 -o root -g root "${tmp_file}" "${env_file}"
echo "Credenciais R2 reparadas. O worker continua desligado até a validação."
