# HideVideo

O repositório está no meio de uma reconstrução em strangler: um plano de
controle em Go e uma SPA substituem, rota a rota, o monólito FastAPI que ainda
serve o resto. As duas pilhas rodam contra o mesmo Postgres e o mesmo bucket, e
quem decide qual delas responde cada caminho é a borda — o Cloudflare em
produção, `deploy/local-edge/nginx.conf` na máquina de quem desenvolve. O estado
final pretendido e o registro de progresso estão em
`docs/plans/rebuild-spa-go-beam.md` (historical plan; Runpod supersedes its worker provider).

## O que há aqui

- `go/` — o plano de controle (Go 1.25; fora da biblioteca padrão, só pgx,
  gorilla/websocket e go-qrcode). O plano faz dele o único escritor do
  Postgres; hoje o FastAPI ainda escreve nas superfícies que mantém. Lê a
  revisão do Alembic e se recusa a servir tráfego numa revisão com que não
  concorda. A imagem de `go/Dockerfile` é distroless e roda `go test ./...`
  durante o build; o destino de deploy é o Fly.io. A configuração está no
  repositório — `fly.toml`, o runbook em `deploy/fly/` e o job `deploy` de
  `.github/workflows/deploy.yml` — mas nada foi implantado ainda.
- `backend/` — o monólito FastAPI (Python 3.12): as superfícies ainda não
  reconstruídas, as páginas HTML legadas e o Alembic (`alembic.ini`, revisões em
  `backend/persistence/migrations/versions/`, head `0011`).
- `webapp/` — a SPA (Next.js 16.3.2, React 19, TypeScript estrito) com
  `output: "export"`, publicada por um Worker do Cloudflare que serve o export
  estático e encaminha só `/api/*` e `/ws/*` para o Fly. Sete telas: login,
  módulos, upload, process, job, admin e a autorização do desktop.
  `webapp/e2e/` é a suíte Playwright que abre o export num navegador de verdade,
  servido com o CSP que vai para produção; ela ainda não roda na CI.
- `engine/` — a metade de computação em Python (pipeline, modelos, object store)
  e `engine/runpod_handler.py`, os handlers `@task_queue` do Runpod separados em três
  apps por perfil de recurso: `hidevideo-cpu`, `hidevideo-cuda` e
  `hidevideo-whisper`. Os workers não têm credencial de banco; reportam
  progresso, conclusão e falha por HTTP nas rotas `/internal/*` do Go.
- `frontend/` — a UI legada em JavaScript puro, servida pelo próprio FastAPI.
  Some depois do corte da SPA.
- `deploy/` — `fly/` (o runbook e o certificado raiz do Supabase),
  `cloudflare/` (o Worker, o `wrangler.toml` e a lista de rotas que ele admite),
  `runpod/` (o runbook dos workers, o manifesto das seis implantações e o script
  que as publica), `local-edge/`, o nginx que imita a borda, mais os scripts e
  units systemd dos contêineres atuais.
- `desktop/` e `packaging/` — o aplicativo nativo em Python, que pareia pelas
  rotas `/desktop/*` do FastAPI, e os scripts que geram o pacote offline de
  macOS a partir de `packaging/model_manifest.json`.
- `scripts/` — o ciclo de vida do ambiente local, a publicação de releases de
  modelo e as ferramentas de verificação.
- `tests/` — a suíte pytest da metade Python; os testes do Go ficam ao lado do
  código, dentro de `go/`.
- `docs/`, `artifacts/` e `cli.py` — planos e arquitetura, `deployment.md` (a
  ordem em que as três camadas sobem e os valores que precisam coincidir entre
  elas) com `deployment-guide.html` como o passo a passo ilustrado, notas de monitoramento, e o modo linha de comando que processa mídia
  sem web.

## Quem responde o quê hoje

`deploy/local-edge/nginx.conf` é a fonte de verdade da divisão; a lista de rotas
registradas em `go/internal/httpapi/*.go` é a fonte de verdade do que existe
para ser dividido. O FastAPI ainda tem código para quase tudo da metade de cima
da tabela — o que tira essas rotas dele é a borda, não a falta de
implementação.

| Caminho | Pilha |
| --- | --- |
| `/api/auth/*`, incluindo `/api/auth/users*` | Go |
| `/api/multipart/*` | Go |
| `/api/process`, `/api/status/{id}`, `/api/results/{id}` | Go |
| `/api/progress/{id}/events` (SSE) e `/ws/progress/{id}` | Go |
| `/api/export/{id}`, `/api/stream/{id}`, `/api/video/original/{id}` | Go |
| `/api/runtime/*` e `/api/config-schema` | Go |
| `/api/admin/*` | Go |
| `/health/live` e `/health/ready` | Go |
| `/internal/*` — jobs, uploads, tarefas de mídia e prontidão de modelo (callbacks dos workers) | Go |
| `/api/uploads/*` e `/api/upload` (upload em partes pela API) | FastAPI |
| `/api/upload-image` e `/api/upload-reference-face` | FastAPI |
| `/api/compress/{id}` | FastAPI |
| `/api/export/{id}?resolution=WxH` | FastAPI |
| `/desktop/authorize`, `/api/desktop/*`, `/api/billing/hubla/webhook` | FastAPI |
| páginas e estáticos de `frontend/` | FastAPI |

A tabela descreve a origem legada (a porta 8080 do `local-edge`, que serve as
páginas de `frontend/`). Na origem da SPA, `/api/compress/{id}` é do Go, que
responde com uma tarefa de mídia em vez das dimensões; a rota síncrona do Python
fica na 8080 porque a página antiga lê o corpo da resposta e não sabe esperar por
uma tarefa.

O export é a única rota cujo upstream depende de um parâmetro de query.
Redimensionar é trabalho de ffmpeg e não termina dentro da navegação que o pede:
quem pede é o `POST /api/export/{id}/rescale`, que despacha uma tarefa de mídia,
e o `GET` com `?resolution=WxH` só entrega um redimensionamento que já existe —
um GET que sobe um contêiner é um GET que um prefetch ou uma pré-visualização de
link pode cobrar da conta. Sem `resolution` (ou com `resolution=original`) o Go
assina uma URL do bucket e redireciona, de modo que a mídia não passa pela API
nem pela borda. Na origem legada o `?resolution=` continua indo para o Python,
que redimensiona dentro do pedido, porque é isso que a página antiga espera.

## Requisitos

- Python 3.12 e Docker Desktop (ou Docker Engine com o plugin Compose) para a
  metade Python. Antes de qualquer outra coisa, `scripts/hidevideo_local.py`
  confirma que o Compose responde, para que um Engine antigo sem o plugin falhe
  ali, com uma mensagem clara, em vez de no meio de um `up`.
- Node e npm para construir a SPA. A CI usa Node 22; as versões do próprio
  aplicativo estão em `webapp/package.json` (Next 16.3.2, React 19.1.1,
  TypeScript 5.7.2).
- Para o plano de controle, ou o toolchain Go 1.25 de `go/go.mod`, ou apenas
  Docker: `docker build go/` compila e testa dentro da imagem
  (`golang:1.25-alpine`).
- Espaço livre para os pesos dos modelos e para as mídias locais.

## Rodando localmente

Para subir a arquitetura inteira de uma vez — Postgres, MinIO, Alembic, o
monólito, o plano de controle, o worker local e a borda — existe um comando:

```bash
make dev
```

Ele gera `.env.local` quando falta, acrescenta o `HIDEVIDEO_INTERNAL_API_TOKEN`
que antes era exportado à mão, constrói a SPA com `HIDEVIDEO_BUCKET_ORIGIN`
definido, sobe `compose.dev.yml` na ordem que funciona e espera até cada camada
responder de verdade — não apenas até os contêineres existirem, que é onde as
duas coisas costumam ser confundidas. No fim ele imprime as URLs e a senha do
administrador. `docs/local-development.md` explica cada serviço, o que não
funciona localmente e por quê.

As duas seções abaixo continuam valendo e descrevem pilhas menores: o monólito
isolado, que é o que prova o isolamento do ambiente, e a sequência manual que
`deploy/local-edge/README.md` documenta passo a passo.

### A metade Python

O ambiente local não usa banco, armazenamento, usuários, fila ou sessões de
produção. Ele publica apenas `http://127.0.0.1:8000`; PostgreSQL e MinIO ficam
acessíveis somente pela rede interna do Docker. Nada aqui exercita código Go ou
da SPA — é o monólito sozinho, servindo também as páginas de `frontend/`.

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

Sobre o cache de modelos: a pilha local roda com `MODEL_OFFLINE_REQUIRED=1`, ou
seja, um artefato ausente vira erro em vez de download em tempo de execução — e
é por isso que o passo de seed existe. `seed_local_models.py` copia de um
diretório já confiável e confere tamanho e SHA-256 de cada artefato contra
`packaging/model_manifest.json`; ele não busca nada, e nada em `scripts/` monta
esse cache do zero (`verify_model_release.py` baixa um release já publicado no
R2 privado, o que exige credenciais). Quem parte do nada pode montá-lo com o
script de empacotamento, que baixa cada artefato pela URL declarada no
manifesto, confere o SHA-256 e deixa uma cópia em `<dir>/models` — exatamente o
layout que `--source` espera:

```bash
python3 packaging/stage_offline_resources.py --download-missing --destination <dir>
```

Para desligar sem apagar banco, objetos, uploads ou modelos:

```bash
python3 scripts/hidevideo_local.py stop
```

### A metade reconstruída

Aqui a pilha Python continua rodando por baixo — ela ainda é dona de parte das
rotas e do Alembic —, e por cima entram a SPA, o plano de controle e a borda.
`deploy/local-edge/README.md` tem os comandos completos, inclusive o
encaminhador que publica o bucket em `127.0.0.1:9000` (sem ele, downloads e
prévias terminam num host que só a API resolve). O resumo:

1. Construa a SPA com `HIDEVIDEO_BUCKET_ORIGIN` apontando para esse bucket. O
   build gera junto a política de CSP que a borda serve, com os hashes daquele
   build específico.
2. Construa a imagem do plano de controle (`docker build go/`) e suba o
   contêiner com o nome `hv-go-api` na rede
   `hidevideo-local_default` — é esse nome que o upstream do nginx resolve —
   contra o mesmo Postgres e o mesmo MinIO do compose. As variáveis que ele
   precisa estão listadas em `deploy/local-edge/README.md`.
3. Suba a borda. A SPA passa a atender em `http://127.0.0.1:8081`, com `/api` e
   `/ws` na mesma origem — a forma em que ela realmente é publicada, e o motivo
   de o cookie de sessão funcionar. `http://127.0.0.1:8080` continua servindo o
   `frontend/` antigo contra a mesma API, para comparar os dois lado a lado
   enquanto a reescrita avança.

A lista de `location` do nginx precisa acompanhar as rotas registradas no Go:
um caminho que o Go serve e a borda não conhece continua sendo respondido pelo
Python, o que se parece exatamente com o corte funcionando.

## Isolamento do ambiente local

Não copie `.env`, URLs do Supabase, chaves do R2 ou segredos de produção para
`.env.local`. A aplicação bloqueia a inicialização se detectar esses recursos.

A regra é `engine/environment_policy.py`, aplicada quando
`HIDEVIDEO_ENVIRONMENT=local`: banco, bucket e URL pública precisam apontar para
hosts locais, e `HIDEVIDEO_DISTRIBUTED_WORKERS`, `HIDEVIDEO_DIRECT_R2_UPLOAD` e
`HIDEVIDEO_DESKTOP_PAIRING` precisam estar desligados. É também por isso que a
pilha local usa o upload em partes pela API: com o upload direto proibido,
`/health/ready` informa `direct_r2_upload: false` e a SPA escolhe o transporte
certo sozinha.
