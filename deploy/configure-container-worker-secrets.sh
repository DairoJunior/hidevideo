#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ ${EUID} -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi

SECRETS_DIR=/opt/hidevideo/secrets
ENV_FILE=${SECRETS_DIR}/worker.env
CA_FILE=${SECRETS_DIR}/prod-ca-2021.crt
install -d -o root -g root -m 0700 "${SECRETS_DIR}"

if [[ ! -s ${CA_FILE} ]]; then
  echo "Certificado Supabase ausente em ${CA_FILE}." >&2
  exit 1
fi

read -r -s -p "DATABASE_URL do Supabase: " database_url
printf '\n'
database_url=${database_url#DATABASE_URL=}
if [[ ${database_url} == postgres://* ]]; then
  database_url="postgresql://${database_url#postgres://}"
fi
if [[ ${database_url} == postgresql://* ]]; then
  database_url="postgresql+psycopg://${database_url#postgresql://}"
fi
case "${database_url}" in
  postgresql://*|postgresql+psycopg://*) ;;
  *) echo "DATABASE_URL inválida." >&2; exit 1 ;;
esac
case "${database_url}" in
  *127.0.0.1*|*localhost*) echo "Use o Supabase remoto, não localhost." >&2; exit 1 ;;
esac

ssl_query='sslmode=verify-full&sslrootcert=/opt/hidevideo/secrets/prod-ca-2021.crt'
if [[ ${database_url} != *sslmode=* ]]; then
  if [[ ${database_url} == *\?* ]]; then
    database_url="${database_url}&${ssl_query}"
  else
    database_url="${database_url}?${ssl_query}"
  fi
fi

read -r -p "Endpoint S3 do R2 (https://...r2.cloudflarestorage.com): " r2_endpoint
case "${r2_endpoint}" in
  https://*.r2.cloudflarestorage.com) ;;
  *) echo "Endpoint R2 inválido." >&2; exit 1 ;;
esac
r2_endpoint=${r2_endpoint%/}

read -r -p "Bucket R2 [hidevideo-media]: " r2_bucket
r2_bucket=${r2_bucket:-hidevideo-media}
if [[ ! ${r2_bucket} =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]]; then
  echo "Nome do bucket inválido." >&2
  exit 1
fi

read -r -s -p "ID da chave de acesso R2: " r2_access_key
printf '\n'
read -r -s -p "Chave secreta R2: " r2_secret_key
printf '\n'
if [[ -z ${r2_access_key} || -z ${r2_secret_key} ]]; then
  echo "As credenciais R2 são obrigatórias." >&2
  exit 1
fi

tmp_file=$(mktemp "${SECRETS_DIR}/worker.env.XXXXXX")
trap 'rm -f "${tmp_file:-}"; unset database_url r2_access_key r2_secret_key' EXIT
{
  printf 'DATABASE_URL=%s\n' "${database_url}"
  printf 'R2_ENDPOINT_URL=%s\n' "${r2_endpoint}"
  printf 'R2_BUCKET=%s\n' "${r2_bucket}"
  printf 'R2_ACCESS_KEY_ID=%s\n' "${r2_access_key}"
  printf 'R2_SECRET_ACCESS_KEY=%s\n' "${r2_secret_key}"
  printf '%s\n' \
    'PGSSLROOTCERT=/opt/hidevideo/secrets/prod-ca-2021.crt' \
    'R2_REGION=auto' \
    'HIDEVIDEO_WORKER_ID=gpu-a6000-01' \
    'HIDEVIDEO_DEVICE_INDEX=0' \
    'HIDEVIDEO_DISTRIBUTED_WORKERS=1' \
    'HIDEVIDEO_UPLOAD_DIR=/var/lib/hidevideo/work/uploads' \
    'HIDEVIDEO_JOBS_DIR=/var/lib/hidevideo/work/jobs' \
    'HIDEVIDEO_MODEL_DIR=/data' \
    'TORCH_HOME=/data/torch' \
    'HF_HOME=/data/huggingface' \
    'XDG_CACHE_HOME=/data/cache' \
    'HOME=/tmp'
} > "${tmp_file}"
install -m 0600 -o root -g root "${tmp_file}" "${ENV_FILE}"
echo "Credenciais instaladas com segurança. O worker continua desligado até a validação."
