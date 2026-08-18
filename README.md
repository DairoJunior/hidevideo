# HideVideo

## Ambiente local isolado

O ambiente local não usa banco, armazenamento, usuários, fila ou sessões de
produção. Ele publica apenas `http://127.0.0.1:8000`; PostgreSQL e MinIO ficam
acessíveis somente pela rede interna do Docker.

Requisitos: Python 3.12+, Docker Desktop e espaço livre para os modelos e
mídias locais.

```bash
python3 scripts/hidevideo_local.py init
python3 scripts/seed_local_models.py \
  --source /caminho/para/cache-verificado \
  --destination .local-data/model_weights
python3 scripts/hidevideo_local.py start
python3 scripts/hidevideo_local.py verify
```

O login local padrão é `admin-local@hidevideo.pro`. A senha é gerada uma vez e
fica somente no arquivo `.env.local`, protegido e ignorado pelo Git.

Para desligar sem apagar banco, objetos, uploads ou modelos:

```bash
python3 scripts/hidevideo_local.py stop
```

Não copie `.env`, URLs do Supabase, chaves do R2 ou segredos de produção para
`.env.local`. A aplicação bloqueia a inicialização se detectar esses recursos.
