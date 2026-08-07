# Hide Video — imagem de produção (CPU).
#
# Duas etapas: a primeira compila as dependências num virtualenv (precisa de git,
# porque requirements.txt instala o CLIP direto do GitHub), a segunda carrega só o
# runtime + ffmpeg.
#
# GPU: para usar CUDA, troque a imagem base por
#   nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04
# e remova o --extra-index-url de CPU abaixo, para que as wheels padrão do torch
# (com CUDA) sejam instaladas. A imagem fica na casa dos 8 GB.

# ---------------------------------------------------------------------------
# Etapa 1 — build das dependências
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# git: necessário para "git+https://github.com/openai/CLIP.git" no requirements.
# build-essential: algumas dependências ainda compilam extensões nativas.
RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY backend/requirements.txt /tmp/requirements.txt

# Wheels de CPU do torch: evita puxar o stack CUDA inteiro (~5 GB a mais).
RUN pip install --upgrade pip \
    && pip install \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        -r /tmp/requirements.txt

# ---------------------------------------------------------------------------
# Etapa 2 — runtime
# ---------------------------------------------------------------------------
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

# ffmpeg é dependência de binário externo (backend/core/ffmpeg_path.py).
# libgl1/libglib2.0-0 são exigidos pelo opencv, mesmo na variante headless.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        libgl1 \
        libglib2.0-0 \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

# Usuário sem privilégios.
RUN useradd --create-home --uid 10001 hidevideo

WORKDIR /app
COPY --chown=hidevideo:hidevideo . /app

# Todo estado gravável vive sob /data, que deve ser montado como volume.
# Sem volume em AUTH_DATA_DIR os usuários somem a cada restart; sem volume em
# MODEL_DIR os ~14 modelos são rebaixados a cada restart.
ENV ADVERSARIAL_VIDEO_UPLOAD_DIR=/data/uploads \
    ADVERSARIAL_VIDEO_JOBS_DIR=/data/jobs \
    ADVERSARIAL_VIDEO_MODEL_DIR=/data/models \
    AUTH_DATA_DIR=/data/auth

RUN mkdir -p /data/uploads /data/jobs /data/models /data/auth \
    && chown -R hidevideo:hidevideo /data

USER hidevideo
EXPOSE 8000

# /login responde 200 sem autenticação — bom alvo de healthcheck.
# start-period generoso: o import do torch leva alguns segundos.
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/login >/dev/null || exit 1

# UM único worker, obrigatoriamente. JobManager, FileStore, o rate limiter de
# login e o repositório de usuários são estado em memória por processo — com mais
# de um worker os jobs e uploads desaparecem entre requisições.
CMD ["python", "-m", "uvicorn", "backend.main:app", \
     "--host", "0.0.0.0", "--port", "8000", "--log-level", "info"]
