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

read -r -s -p "Senha atual do banco Supabase: " database_password
printf '\n'
if [[ -z ${database_password} ]]; then
  echo "A senha não pode ficar vazia." >&2
  exit 1
fi

encoded_password=$(printf '%s' "${database_password}" | python3 -c \
  'import sys; from urllib.parse import quote; print(quote(sys.stdin.read(), safe=""))')
unset database_password

database_url="postgresql+psycopg://postgres.fgivfgmkvehocjgweckz:${encoded_password}@aws-0-us-west-2.pooler.supabase.com:5432/postgres?sslmode=verify-full&sslrootcert=/opt/hidevideo/secrets/prod-ca-2021.crt"
tmp_file=$(mktemp /opt/hidevideo/secrets/worker.env.XXXXXX)
trap 'rm -f "${tmp_file:-}"; unset encoded_password database_url' EXIT
{
  printf 'DATABASE_URL=%s\n' "${database_url}"
  grep -v '^DATABASE_URL=' "${env_file}"
} > "${tmp_file}"
install -m 0600 -o root -g root "${tmp_file}" "${env_file}"
echo "URL do Supabase reparada. O worker continua desligado até a validação."
