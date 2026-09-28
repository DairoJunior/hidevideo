# Imagem de produção do servidor SaaS.
#
# O MOTOR (modelos + engine adversarial) roda 100% aqui dentro. O cliente só
# recebe o frontend estático e as rotas de API — nunca os pesos nem o código do
# motor. Nada de --reload em produção.

FROM python:3.12-slim AS base

# ffmpeg é necessário para extração/mux de áudio e re-encode H.264.
# libgl1 + libglib2.0-0 são exigidos pelo OpenCV (headless).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        libgl1 \
        libglib2.0-0 \
        git \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    # Cache de pesos/torch fica em volume montado (ver docker-compose) para não
    # rebaixar ~1GB de modelos a cada novo container.
    ADVERSARIAL_VIDEO_MODEL_DIR=/data/model_weights \
    TORCH_HOME=/data/torch \
    HF_HOME=/data/huggingface \
    XDG_CACHE_HOME=/data/cache \
    MODEL_OFFLINE_REQUIRED=1 \
    MODEL_MANIFEST_PATH=/app/packaging/model_manifest.json

WORKDIR /app

# Instala dependências primeiro (camada cacheável).
COPY requirements.txt ./
RUN python -m pip install -r requirements.txt
RUN python -c "import cv2; assert cv2.__version__.startswith('4.13.'), cv2.__version__; assert hasattr(cv2, 'CascadeClassifier'); assert hasattr(cv2, 'dnn')"

# Copia apenas o necessário para servir (o .dockerignore corta o resto).
COPY alembic.ini ./alembic.ini
COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY packaging/model_manifest.json ./packaging/model_manifest.json

# Diretórios de dados persistentes (montados como volumes).
RUN mkdir -p /data/model_weights /data/torch /data/huggingface /data/cache \
             /app/backend/uploads /app/backend/jobs /app/backend/auth/data

EXPOSE 8000

# Sem --reload: processo único, estável, escutando em todas as interfaces do
# container (o proxy TLS na frente é quem expõe publicamente).
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
