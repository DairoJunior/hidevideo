# Hide Video

Ferramenta local de **perturbação adversarial** em vídeo e áudio, para pesquisa de
robustez de modelos. Ela aplica perturbações calculadas que fazem sistemas
automatizados de análise de conteúdo (detecção de objetos, modelos
visão-linguagem, OCR, reconhecimento facial, classificação NSFW e reconhecimento
de fala) lerem o conteúdo de forma incorreta, enquanto um humano continua vendo e
ouvindo essencialmente o mesmo vídeo.

Roda inteiramente na sua máquina: servidor FastAPI + frontend estático, um CLI
para uso em lote, e um app desktop empacotado. Não existe serviço externo no
caminho crítico — o único acesso à rede em produção é o download inicial dos
modelos (e o QR code de 2FA, veja [Superfície de saída](#superfície-de-saída-outbound)).

> **Enquadramento.** Este é um laboratório educacional e de pesquisa, como está
> descrito no próprio código (`backend/main.py:43`) e no design do HV4
> (`docs/superpowers/specs/2026-08-03-hide-video-4-local-asr-lab-design.md`). Os
> resultados que ele produz são **medições locais** contra modelos locais — não são
> afirmações sobre o comportamento de nenhuma plataforma de terceiros.

## Sobre os nomes

O projeto aparece com três nomes diferentes no código. São todos o mesmo produto:

| Nome | Onde aparece |
|---|---|
| **Hide Video** | nome canônico (usado nesta documentação), diretório do repo, título do navegador |
| Hide Ads | banner do CLI (`cli.py:4`), janela do desktop, nome do `.app`/DMG |
| Adversarial Video Perturbation Tool | título e descrição do FastAPI, `scripts/setup.sh` |

Nenhum trabalho de renomeação foi feito — se você encontrar "Hide Ads" no código,
é isto aqui.

---

## Os quatro modos (HV1–HV4)

Todos passam por um único ponto de entrada, `run_pipeline()` em
`backend/pipeline/orchestrator.py:20`, selecionado pelo campo `hide_mode` da
config.

| Modo | `hide_mode` | Ataca | Modelos | Custo | Áudio | Vídeo |
|---|---|---|---|---|---|---|
| **HV1** | `hide_video_1` | detecção de objetos + legenda/embedding | YOLOv8n, CLIP ViT-B/32 (+ opcionais) | alto (GPU recomendada) | opcional | perturbado |
| **HV2** | `hide_video_2` | impressão digital estatística do arquivo | nenhum | baixíssimo (CPU) | intacto | perturbado |
| **HV3** | `hide_video_3` | texto na tela (OCR) + trilha de áudio | DBNet diferenciável | médio | perturbado (forçado) | perturbado |
| **HV4** | `hide_video_4` | transcrição automática (ASR) | Whisper (`tiny`/`base`/`small`) | médio-alto | perturbado | **intacto** |

### HV1 — perturbação adversarial por gradiente

O modo padrão. FGSM ou PGD contra YOLOv8 + CLIP simultaneamente, de modo que as
detecções sejam suprimidas/trocadas e a legenda do CLIP migre para um texto-alvo.
Implementação em `backend/attacks/combined_attack.py:55` (`CombinedAttack`),
orquestrado por `backend/pipeline/perturbation_engine.py:19`.

Add-ons opcionais, todos flags booleanas na mesma config:

- `compression_robust` — sobrevive a re-encode (`attacks/compression_robust.py`)
- `hash_attack` — divergência de pHash/dHash (`attacks/hash_attack.py`)
- `embedding_diversity` — dispersa embeddings entre frames
- `nsfw_attack`, `ocr_attack`, `face_attack` — objetivos adicionais no gradiente
- `face_mode: disrupt | impersonate` — o segundo exige upload de face de referência
- `ensemble_enabled` — ataque contra vários modelos ao mesmo tempo
- `uap_mode` — aprende **uma** perturbação universal a partir de uma amostra de
  frames em vez de otimizar frame a frame (`orchestrator.py:495`). É o que o preset
  `vps_cpu` ativa, para máquinas sem GPU.

Presets de qualidade (`backend/config.py:49`): `preview`, `fast`, `standard`,
`high`, `vps_cpu`.

### HV2 — esteganografia LSB

Não usa modelo nenhum e não precisa de GPU. Mexe nos bits menos significativos de
cada frame para alterar a assinatura estatística/perceptual do arquivo.
`backend/attacks/lsb_attack.py:24`. Parâmetros: `lsb_mode` (`cloak` ou `embed`),
`lsb_intensity`, `lsb_affect_bits` (1–3). O orquestrador força
`keyframe_interval = 1` e pula a etapa de verificação.

É o modo mais rápido para testar se a instalação está funcionando ponta a ponta.

### HV3 — OCR + áudio

Para vídeos com legendas queimadas ou narração. **Não tem pipeline próprio**:
reescreve a config do HV1 em `orchestrator.py:122-138`, zerando `lambda_yolo` e
`lambda_clip`, ligando `ocr_attack` e desligando face/NSFW/hash/diversity. Também
força a perturbação de áudio mesmo que o usuário não tenha marcado
(`orchestrator.py:147-153`). O modo original é preservado em
`_original_hide_mode` para os resultados reportarem `hide_video_3`.

O detector de texto é um DBNet diferenciável (`backend/models/ocr_wrapper.py:29`),
escrito assim justamente para que o gradiente flua até o frame. O áudio tem 9
modos de perturbação em `backend/audio/audio_perturb.py:55` — `noise`, `jitter`,
`psycho`, `pitch`, `formant`, `notch`, `room`, `combined`, `all`.

### HV4 — laboratório de robustez de ASR

O modo mais recente e mais isolado. Perturba **apenas a forma de onda do áudio**
para que o Whisper transcreva um "Texto B" fornecido pelo usuário, enquanto um
humano continua ouvindo o "Texto A" original. Os frames de vídeo passam intactos.

É um ataque direcionado no estilo Carlini & Wagner (2018) adaptado ao Whisper
(`backend/audio/asr_attack.py`): o log-mel spectrogram é construído em PyTorch
para que o gradiente chegue à waveform, os tokens do Texto B são forçados no
decoder (teacher forcing), e o PGD atualiza `delta` dentro de um orçamento L∞. O
áudio é processado em janelas de 30 s (limite de contexto do Whisper).

Despacho acontece **antes** do pipeline de frames, em `orchestrator.py:57-59`.

Limites, idênticos nas três camadas (API, CLI e navegador):

| Parâmetro | Faixa |
|---|---|
| `hv4_model` | `tiny`, `base`, `small` |
| `hv4_epsilon` | 0.003 – 0.05 |
| `hv4_steps` | 20 – 500 |
| `hv4_language` | duas letras minúsculas (`pt`, `en`, …) |
| `hv4_target_text` | obrigatório, não-vazio |

Resultados reportados: `original_transcript`, `adversarial_transcript`,
`target_matched`, `snr_db`, `linf`, `windows`.

> `backend/audio/hv4_mix.py` é a versão v0 do HV4 (mixagem de TTS por baixo do
> áudio original). Foi superada — a mixagem linear não separava de forma
> confiável a percepção humana da percepção do ASR — e é mantida apenas como
> referência, acessível via `scripts/hv4_poc.py`.

---

## Estrutura do projeto

```
hidevideo/
├── cli.py                      # CLI completo — mesmo pipeline, sem navegador
├── backend/
│   ├── main.py                 # app FastAPI: CORS, headers, rotas de página, janitor
│   ├── config.py               # limites, presets de qualidade, defaults, paths
│   ├── requirements.txt        # ÚNICO arquivo de dependências da aplicação
│   ├── api/                    # routers HTTP + WebSocket
│   │   ├── routes_auth.py      #   /api/auth/*  (login, 2FA, gestão de usuários)
│   │   ├── routes_upload.py    #   /api/upload, /api/compress, face de referência
│   │   ├── routes_process.py   #   /api/process — ProcessRequest (~45 campos)
│   │   ├── routes_results.py   #   /api/status, /api/results
│   │   ├── routes_export.py    #   /api/export, /api/stream, vídeo original
│   │   └── websocket_progress.py  # /ws/progress/{job_id}
│   ├── attacks/                # combined, lsb, uap, hash, nsfw, ocr, face, ensemble
│   ├── audio/                  # asr_attack.py (HV4), audio_perturb.py (HV3), hv4_mix.py
│   ├── auth/                   # sessão, PBKDF2, TOTP, RBAC, rate limit, mascaramento
│   ├── core/                   # video_io, ffmpeg_path, job_manager, device, metadata
│   ├── models/                 # wrappers YOLO/CLIP/OCR/face/NSFW + cache
│   ├── pipeline/               # orchestrator, perturbation_engine, video_reconstructor
│   └── storage/                # file_store (uploads)
├── frontend/                   # HTML/CSS/JS puro — sem build, sem package.json
│   ├── index.html  login.html  admin.html
│   └── js/  app.js  hv4.js  upload.js  websocket.js  comparison.js
├── desktop/                    # launcher pywebview (janela nativa, loopback)
├── packaging/                  # PyInstaller, DMG, manifesto de modelos
├── scripts/                    # setup.sh, run.sh, PoC/validação do HV4
├── deploy/                     # unit systemd + config nginx (ver Deploy)
├── tests/                      # unittest da stdlib + um teste em Node
└── docs/                       # specs e planos (HV4, instaladores offline)
```

Diretórios de runtime criados na primeira execução e **fora do versionamento**:
`backend/uploads/`, `backend/jobs/`, `backend/auth/data/`, `backend/model_weights/`.

---

## Rodando localmente

Pré-requisitos: **Python 3.10+**, **ffmpeg** no PATH, ~6 GB de disco livre para os
modelos, e uma GPU se quiser usar HV1 em vídeos longos com conforto.

```bash
./scripts/setup.sh    # cria ./venv e instala backend/requirements.txt
./scripts/run.sh      # sobe uvicorn em 0.0.0.0:8000
```

Depois abra <http://localhost:8000>.

**No primeiro boot**, se `ADMIN_PASSWORD` não estiver definido, uma senha aleatória
é gerada para o usuário `admin` e **escrita em texto claro no log**
(`backend/auth/dependencies.py:73-79`). Copie-a da saída do terminal — ela não é
mostrada de novo. Contas novas criadas depois nascem **sem nenhum módulo liberado**;
o admin precisa conceder os módulos em `/admin`.

Na primeira vez que um modo roda, os pesos dos modelos são baixados (Whisper, CLIP,
YOLO, torchvision). Isso leva alguns minutos.

### Testes

```bash
python -m unittest discover tests -v      # suíte Python
node tests/test_hv4_frontend.js           # validação do HV4 no lado do navegador
```

---

## CLI

Mesmo pipeline, sem navegador e sem autenticação. As importações do backend são
tardias, então `--help` funciona mesmo sem torch instalado.

```bash
# HV1 — padrão
python cli.py -i video.mp4 -o saida.mp4

# HV2 — rápido, sem modelo
python cli.py -i video.mp4 -o saida.mp4 --hide-mode hide_video_2 --lsb-intensity 80

# HV3 — OCR + áudio
python cli.py -i video.mp4 -o saida.mp4 --hide-mode hide_video_3 --lambda-ocr 1.0

# HV4 — ataque ASR
python cli.py -i video.mp4 -o saida.mp4 \
    --hide-mode hide_video_4 \
    --hv4-target-text "texto aprovado" \
    --hv4-model small --hv4-epsilon 0.02 --hv4-steps 200

# Lote
python cli.py --input-dir videos/ --output-dir resultados/ --compression-robust
```

`build_config()` (`cli.py:269`) produz exatamente o mesmo dicionário de config que
a API produz via `ProcessRequest.model_dump()` — web e CLI compartilham a
implementação inteira.

---

## Superfície de entrada (inbound)

Todas as rotas do servidor. Autenticação é por cookie de sessão `adv_session`
(httpOnly, SameSite=strict, HMAC-SHA256), com `Authorization: Bearer <token>`
aceito como alternativa em rotas HTTP.

### Públicas (sem sessão)

| Método | Rota | Arquivo | Notas |
|---|---|---|---|
| POST | `/api/auth/login` | `routes_auth.py:99` | **Única rota com rate limit**: 5 falhas / 300 s → bloqueio de 900 s, por `usuário+IP` |
| POST | `/api/auth/logout` | `routes_auth.py:146` | Revoga o `jti` e apaga o cookie |
| GET | `/login` | `main.py:144` | Redireciona para `/` se já autenticado |
| GET | `/`, `/index.html` | `main.py:151` | Redireciona para `/login` se anônimo; HTML filtrado por papel |
| GET | `/admin`, `/admin.html` | `main.py:163` | Não-admin é redirecionado para `/` |
| GET | `/*` | `main.py:176` | Assets estáticos (`html=False`, sem fallback para index) |

### Autenticadas

| Método | Rota | Arquivo | Notas |
|---|---|---|---|
| GET | `/api/auth/me` | `routes_auth.py:159` | |
| POST | `/api/auth/2fa/setup` | `routes_auth.py:165` | Devolve o segredo e a URI `otpauth://` |
| POST | `/api/auth/2fa/verify` | `routes_auth.py:179` | Ativa o 2FA |
| POST | `/api/auth/2fa/disable` | `routes_auth.py:194` | Exige código válido no momento |
| POST | `/api/upload` | `routes_upload.py:28` | **Upload de vídeo** — ver validação abaixo |
| POST | `/api/compress/{video_id}` | `routes_upload.py:91` | Re-encode libx264 CRF 18, timeout 600 s |
| POST | `/api/upload-reference-face` | `routes_upload.py:182` | `.jpg/.jpeg/.png`, teto de 20 MB, salva embedding `.pt` |
| POST | `/api/process` | `routes_process.py:128` | ~45 campos, todos com `pattern`/`ge`/`le` no pydantic; valida o módulo contra o RBAC |
| GET | `/api/status/{job_id}` | `routes_results.py:26` | |
| GET | `/api/results/{job_id}` | `routes_results.py:45` | Rótulos mascarados para não-admin |
| GET | `/api/export/{job_id}` | `routes_export.py:103` | `?resolution=WxH` contra allowlist de 9 valores. **Destrutivo** — ver abaixo |
| GET | `/api/stream/{job_id}` | `routes_export.py:144` | |
| GET | `/api/video/original/{video_id}` | `routes_export.py:155` | |

### Somente admin

`GET /api/auth/users`, `POST /api/auth/users` (senha mín. 8),
`PATCH /api/auth/users/{user_id}/modules`, `DELETE /api/auth/users/{user_id}`
(auto-exclusão bloqueada) — todas em `routes_auth.py:209-261`.

### WebSocket

`WS /ws/progress/{job_id}` (`websocket_progress.py:15`). Autentica **somente por
cookie** — não aceita Bearer. Fecha com código 1008 em falha de auth ou se o job
não for do usuário. Faz polling a cada 0,5 s.

### Validação de upload

1. Allowlist de extensão: `.mp4`, `.avi`, `.mov`, `.mkv` (`config.py:21`)
2. Teto de 500 MB (`config.py:20`)
3. **Magic bytes** (`backend/core/magic_bytes.py`) — MP4/MOV exigem
   `ftyp|moov|mdat|free|skip|wide` no offset 4, AVI exige `RIFF`+`AVI `, MKV exige
   `1A 45 DF A3`. Isso barra um script renomeado para `.mp4` antes de tocar o disco
4. Cota total de armazenamento → tenta limpar jobs antigos → HTTP 507 se ainda não couber
5. `ffprobe` para extrair metadados; arquivo é apagado se falhar

> **Atenção:** o corpo do upload é lido **inteiro para a RAM** antes da checagem de
> tamanho (`routes_upload.py:45-52`). Um POST de 10 GB é totalmente bufferizado
> antes de ser rejeitado. O `client_max_body_size` do nginx é a proteção real —
> ele já vem configurado em `deploy/nginx.conf`.

### Controle de acesso

- **Papéis:** apenas dois — `admin` e `user` (`backend/auth/models.py:8-10`).
- **Módulos por usuário:** `allowed_modules` sobre `["hide_video_1".."hide_video_4"]`.
  Admin tem todos implicitamente; usuários novos não têm nenhum. A checagem é
  server-side em `routes_process.py:136`, além de esconder os cards na UI.
- **Anti-IDOR:** todo job e todo upload carrega `owner_id`. Acesso por não-dono
  retorna **404, não 403**, exatamente igual a um id inexistente — para que ids não
  possam ser sondados.
- **Mascaramento por papel:** não-admins nunca recebem nomes reais de modelo.
  `sanitize_for_user()` (`backend/auth/labels.py`) reescreve recursivamente
  YOLO→"Modelo A", CLIP→"Modelo B", Whisper→"Modelo F", PGD→"Método 1", etc. O HTML
  é filtrado por `page_filter.py` usando marcadores `<!--A-->…<!--/A-->`.

### Headers de segurança

Aplicados a toda resposta por um middleware (`main.py:89-108`): CSP
(`default-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`),
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: no-referrer`, `Permissions-Policy` desligando
geolocation/microphone/camera. **HSTS só é emitido quando `AUTH_COOKIE_SECURE=1`.**

CORS é restrito a `http://127.0.0.1:8000` e `http://localhost:8000`, salvo se
`ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` for definido — com `allow_credentials=True`,
wildcard não é opção.

---

## Superfície de saída (outbound)

### Download de modelos (rede)

Na primeira execução de cada modo, os pesos são baixados de:

| Origem | O quê |
|---|---|
| `openaipublic.azureedge.net` | Whisper, CLIP |
| `github.com/ultralytics/assets` | YOLOv8 |
| `download.pytorch.org` | backbones torchvision (resnet50/34/18, mobilenet v2/v3) |

São ~14 arquivos, listados com SHA-256 em `packaging/model_manifest.json`. Para
ambientes com egress restrito, pré-carregue com
`python packaging/stage_offline_resources.py --download-missing` e aponte
`ADVERSARIAL_VIDEO_MODEL_DIR` para o diretório resultante.

### QR code de 2FA — atenção

`frontend/admin.html:367` monta a imagem do QR chamando
`https://api.qrserver.com/v1/create-qr-code/?...&data=<otpauth://…>`. Ou seja: **o
segredo TOTP em texto claro é enviado como query string para um terceiro**, a
partir do navegador do usuário. Está explicitamente na allowlist do CSP
(`main.py:78`). É a única saída de dado sensível do produto — se isso for
inaceitável no seu contexto de ameaça, gere o QR localmente e remova
`https://api.qrserver.com` do CSP.

### Subprocessos

Todos são ffmpeg/ffprobe, todos em forma de lista, **nenhum com `shell=True`**:

| Local | Operação | Timeout |
|---|---|---|
| `routes_upload.py:130` | compressão | 600 s |
| `routes_export.py:93` | rescale | 300 s |
| `core/video_io.py:43,166,197,252,297` | probe / extração / mux | 300 s |
| `core/metadata_cleaner.py` | remoção e spoof de metadados | — |
| `audio/asr_attack.py:241` | extração de áudio 16 kHz mono | 120 s |
| `audio/hv4_mix.py:57` | mixagem (HV4 v0) | 120 s |

O binário é resolvido por `backend/core/ffmpeg_path.py`, nesta ordem:
`ADVERSARIAL_VIDEO_FFMPEG` → `<RESOURCE_DIR>/bin/ffmpeg` → `shutil.which` →
`imageio_ffmpeg` → literal `"ffmpeg"`.

### Escritas em disco

`UPLOAD_DIR` (vídeos + embeddings `.pt` de face), `JOBS_DIR/<job_id>/`
(`original_frames`, `perturbed_frames`, `output.mp4`), `AUTH_DATA_DIR`
(`users.json`, `secret.key`, `revoked_tokens.json`, todos 0600), e diretórios
temporários via `tempfile.mkdtemp()` durante a reconstrução do vídeo.

### O que **não** existe

Nenhum banco de dados, nenhum ORM, nenhuma migration, nenhum broker/fila, nenhum
envio de e-mail ou SMS, nenhuma telemetria.

---

## Variáveis de ambiente

> **Importante:** não existe `python-dotenv` nem chamada a `load_dotenv()` em lugar
> nenhum do código. **Um arquivo `.env` não é lido pelo processo.** Ele só tem
> efeito através do `env_file:` do Docker Compose ou do `EnvironmentFile=` do
> systemd — que é exatamente como os artefatos em `deploy/` estão configurados.
> Rodando pelo `scripts/run.sh`, exporte as variáveis no shell.

### Sessão e autenticação — `backend/auth/settings.py`

| Variável | Padrão | O que controla |
|---|---|---|
| `AUTH_COOKIE_SECURE` | `0` | Flag `Secure` no cookie **e** emissão do header HSTS. **Obrigatório `1` atrás de HTTPS** |
| `AUTH_SECRET_KEY` | gerado | Chave HMAC-SHA256 dos tokens. Se ausente, gera e persiste em `<AUTH_DATA_DIR>/secret.key`. **Defina explicitamente em produção** — rotacionar invalida todas as sessões |
| `AUTH_COOKIE_NAME` | `adv_session` | Nome do cookie |
| `AUTH_TOKEN_TTL` | `43200` (12 h) | `exp` do token e `max_age` do cookie |
| `AUTH_DATA_DIR` | `backend/auth/data` | Onde ficam `users.json`, `secret.key`, `revoked_tokens.json` |
| `AUTH_USERS_FILE` | `<AUTH_DATA_DIR>/users.json` | Caminho do store de usuários |
| `AUTH_DB_URL` | vazio | **Lido mas não usado.** O `PostgresUserRepository` é um stub que levanta `NotImplementedError`; a fiação em `dependencies.py:35-39` está comentada |

### Bootstrap do admin — `backend/auth/dependencies.py`

| Variável | Padrão | O que controla |
|---|---|---|
| `ADMIN_USERNAME` | `admin` | Só usado quando o store de usuários está vazio |
| `ADMIN_PASSWORD` | aleatório | Se vazio, gera uma senha e **loga em texto claro** |

### Armazenamento e limpeza — `backend/config.py`

| Variável | Padrão | O que controla |
|---|---|---|
| `ADVERSARIAL_VIDEO_UPLOAD_DIR` | `backend/uploads` | Vídeos enviados |
| `ADVERSARIAL_VIDEO_JOBS_DIR` | `backend/jobs` | Frames e saídas por job |
| `ADVERSARIAL_VIDEO_MODEL_DIR` | `backend/model_weights` | Cache de pesos; também sobrescreve `TORCH_HOME` |
| `ADVERSARIAL_VIDEO_MAX_STORAGE_MB` | `5000` | Orçamento total antes de rejeitar uploads com 507 |
| `ADVERSARIAL_VIDEO_JOB_RETENTION_SEC` | `3600` | Idade para o janitor apagar jobs finalizados |
| `ADVERSARIAL_VIDEO_CLEANUP_INTERVAL_SEC` | `600` | Período do janitor |

### Servidor e recursos

| Variável | Padrão | O que controla |
|---|---|---|
| `ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` | localhost:8000 | Allowlist de CORS, separada por vírgula |
| `ADVERSARIAL_VIDEO_FRONTEND_DIR` | `<RESOURCE_DIR>/frontend` | Raiz dos arquivos estáticos |
| `ADVERSARIAL_VIDEO_RESOURCE_DIR` | raiz do repo | Raiz dos recursos empacotados |
| `ADVERSARIAL_VIDEO_FFMPEG` | — | Caminho explícito do binário ffmpeg |
| `TORCH_HOME` | `~/.cache/torch` | Só é consultado quando `ADVERSARIAL_VIDEO_MODEL_DIR` não está definido |

### Desktop — `desktop/paths.py`

`ADVERSARIAL_VIDEO_DATA_DIR` (raiz de dados gravável; padrão por SO) e
`ADVERSARIAL_VIDEO_MODEL_MODE` (`first-run` faz os modelos irem para
`<data>/models`). `configure_runtime()` escreve as demais `ADVERSARIAL_VIDEO_*`
antes de importar o backend.

**Não configuráveis por env** (estão fixos no código): `HOST`/`PORT`
(`config.py:117`), `MAX_VIDEO_SIZE_MB = 500`, `SUPPORTED_FORMATS`, e os limiares do
rate limit (`auth/rate_limit.py:14-16`).

---

## Deploy

Três caminhos. Todos compartilham a mesma restrição estrutural:

> ### ⚠️ Este serviço roda com **um único processo**
>
> `JobManager` (`core/job_manager.py:70`), `FileStore` (`storage/file_store.py`),
> o rate limiter de login e o `FileUserRepository` são estado em memória por
> processo. Com `--workers 2`, um upload feito pelo worker A fica invisível ao
> worker B, o job desaparece entre requisições e o rate limit deixa de valer.
> **Nunca use `gunicorn -w N` nem `uvicorn --workers N`.** Para escalar, rode
> instâncias independentes com armazenamento separado atrás de um balanceador com
> sessão presa (sticky) — ou troque o estado por um backend compartilhado, que é
> um trabalho ainda não feito.

### A. Docker Compose (recomendado)

```bash
cp .env.example .env
# edite o .env: defina AUTH_SECRET_KEY, ADMIN_PASSWORD e AUTH_COOKIE_SECURE
docker compose up -d --build
docker compose logs -f app
```

A imagem instala ffmpeg e as wheels **CPU** do torch (o Dockerfile tem comentado o
que mudar para uma imagem CUDA). Quatro volumes nomeados preservam uploads, jobs,
dados de auth e — importante — o cache de modelos, para que os ~14 downloads não se
repitam a cada restart.

A porta é publicada em `127.0.0.1:8000` de propósito: o nginx da seção C é quem
deve encarar a internet.

Para rodar o CLI dentro da mesma imagem:

```bash
docker compose run --rm app python cli.py -i /data/in.mp4 -o /data/out.mp4 --hide-mode hide_video_2
```

### B. VPS bare-metal com systemd

```bash
sudo useradd -r -s /usr/sbin/nologin hidevideo
sudo git clone <repo> /opt/hidevideo && cd /opt/hidevideo
sudo -u hidevideo ./scripts/setup.sh
sudo cp deploy/hidevideo.service /etc/systemd/system/
sudo cp .env.example /etc/hidevideo.env && sudo chmod 600 /etc/hidevideo.env
sudo $EDITOR /etc/hidevideo.env          # AUTH_SECRET_KEY, AUTH_COOKIE_SECURE=1, ...
sudo systemctl daemon-reload && sudo systemctl enable --now hidevideo
sudo journalctl -u hidevideo -f          # capture a senha inicial do admin aqui
```

A unit sobe o uvicorn ligado a **127.0.0.1**, não a `0.0.0.0`, e aplica
`ProtectSystem=strict` + `ReadWritePaths` restrito aos diretórios de dados.

### C. nginx na frente (obrigatório para expor à internet)

`deploy/nginx.conf` já traz o que este app especificamente precisa:

- **`client_max_body_size 512m`** — dimensionado para o teto de 500 MB. Sem isso o
  uvicorn bufferiza corpos arbitrários na RAM.
- **Timeouts longos** (`proxy_read_timeout 1800s`) — jobs levam minutos, e o
  `/api/export` re-encoda de forma síncrona.
- **Upgrade de WebSocket em `/ws/`** com repasse de cookie, já que o
  `/ws/progress` só autentica por cookie.
- **`limit_req` comentado** para `/api/upload` e `/api/process` — a aplicação só
  aplica rate limit no login, então essas duas rotas caras ficam desprotegidas se
  você não ativar isso.

Termine com TLS (certbot) e **defina `AUTH_COOKIE_SECURE=1`** — sem isso o cookie
trafega sem a flag `Secure` e o HSTS não é emitido.

### D. Desktop (macOS)

App nativo `.app` empacotado com PyInstaller + pywebview, ligado a `127.0.0.1` numa
porta livre aleatória. Duas variantes: totalmente offline (com modelos embutidos) e
instalador pequeno (baixa e verifica SHA-256 dos modelos no primeiro uso). Ver
`packaging/README.md`. O build Windows ainda não foi escrito.

### Checklist de produção

- [ ] `AUTH_SECRET_KEY` fixo e forte no ambiente (não gerado)
- [ ] `AUTH_COOKIE_SECURE=1` e TLS terminando no nginx
- [ ] `ADMIN_PASSWORD` definido, ou a senha do log capturada e trocada
- [ ] `ADVERSARIAL_VIDEO_ALLOWED_ORIGINS` com o domínio real
- [ ] Um único worker (verifique se não passou `--workers`)
- [ ] `client_max_body_size` no proxy, e `limit_req` ativado em upload/process
- [ ] Volume persistente para `AUTH_DATA_DIR` (senão os usuários somem no restart)
- [ ] Volume persistente para os modelos (senão são ~6 GB rebaixados por restart)
- [ ] `ADVERSARIAL_VIDEO_MAX_STORAGE_MB` menor que o disco disponível
- [ ] 2FA habilitado nas contas admin, ciente do envio do segredo ao `api.qrserver.com`

---

## Persistência

| Dado | Onde | Sobrevive a restart? |
|---|---|---|
| Usuários | `<AUTH_DATA_DIR>/users.json` (RLock + `os.replace` atômico) | sim |
| Segredo de assinatura | `<AUTH_DATA_DIR>/secret.key` (0600) | sim |
| Tokens revogados | `<AUTH_DATA_DIR>/revoked_tokens.json` | sim |
| Arquivos enviados | `UPLOAD_DIR` | arquivo sim, **metadados não** |
| Jobs | `JOBS_DIR/<job_id>/` | artefatos sim, **estado não** |

`JobManager` e `FileStore` mantêm seus índices — inclusive `owner_id` — apenas em
dicionários na memória do processo. Depois de um restart, os arquivos em disco
existem mas ficam órfãos: não há como consultá-los nem saber de quem eram. O
janitor (`main.py:181`) só limpa jobs que chegaram a um estado terminal **nesta**
execução; arquivos órfãos de execuções anteriores precisam ser removidos à mão.

Cota: `routes_upload.py:62-75` compara `file_store.total_upload_bytes()` com
`MAX_TOTAL_STORAGE_MB`, tenta limpar jobs antigos e devolve 507 se ainda não couber.

---

## Limitações conhecidas

- **Processo único.** Detalhado no aviso acima. É a restrição mais estrutural do projeto.
- **A cota não conta `JOBS_DIR`.** `total_upload_bytes()` (`file_store.py:108-116`)
  soma só os uploads rastreados, apesar do comentário em `config.py:24` dizer
  "uploads + jobs". Frames extraídos e vídeos de saída crescem sem teto.
- **`MAX_VIDEO_DURATION_SEC = 300` é código morto** — declarado em `config.py:19` e
  nunca referenciado. Não existe limite de duração; só o de 500 MB.
- **Download é destrutivo.** `GET /api/export/{job_id}` apaga o job e o upload
  depois de enviar a resposta (`routes_export.py:138`). Não dá para baixar duas vezes.
- **Upload inteiro na RAM** antes da checagem de tamanho.
- **Sem CI.** Não há `.github/`; os testes só rodam localmente.
- **`PostgresUserRepository` é um stub** que levanta `NotImplementedError`. O
  schema SQL proposto está no docstring do arquivo, nunca aplicado.
- **Sem build Windows** para o desktop; o `.app` macOS não é assinado nem
  notarizado (Gatekeeper vai reclamar).
- **Rate limit só no login.** `/api/upload` e `/api/process` — as rotas caras — não
  têm nenhum, o que faz do `limit_req` do nginx a única defesa.

---

## Documentação relacionada

- `packaging/README.md` — build do app desktop macOS (pt-BR)
- `docs/superpowers/specs/2026-08-03-hide-video-4-local-asr-lab-design.md` — design
  do HV4, com escopo e não-objetivos declarados
- `docs/superpowers/plans/2026-08-03-offline-desktop-installers.md` — plano dos instaladores
- `docs/Modelos_IA_Explicados.pdf` — explicação dos modelos usados
- `CLAUDE.md` — instruções para agentes de código trabalhando neste repositório
