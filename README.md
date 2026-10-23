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

## Variações de vídeo no HV2

O Hide Video 2 pode entregar o vídeo-base e variações visuais no mesmo
processamento. A pessoa escolhe entre não gerar variações, selecionar
manualmente de 1 a 5 estilos ou pedir de 1 a 5 escolhas automáticas. A mesma
configuração vale para todos os vídeos do lote; por exemplo, 10 vídeos com 5
variações geram até 50 arquivos adicionais.

As edições acontecem depois da primeira proteção do vídeo-base. Cada variação
recebe novamente os parâmetros de proteção escolhidos no HV2 antes da
validação final. “Capa Estática” e “Blur de Entrada” fazem parte do mesmo
catálogo das demais opções, sem fluxo separado.

Os arquivos individuais seguem o padrão
`approved_<nome-original>-hv2-varNN.mp4`. O resultado também oferece um ZIP
por vídeo de origem com o arquivo-base e as variações concluídas. Os controles
e downloads herdam a mesma permissão do HV2; não existe um módulo separado.

## Runtime de modelos e HV7

HV2 e HV7 usam o mesmo catálogo de capacidades no backend. As proteções de OCR,
face e ensemble de face selecionadas exigem os respectivos pesos treinados
locais. Pesos ausentes ou incompletos bloqueiam a proteção solicitada;
validadores opcionais ausentes não impedem o processamento-base.

O HV7 executa proteção HV2, edições e variações visuais com nova proteção e, por
fim, Hide Audio AAC 5.1/LFE no vídeo-base e nas variações concluídas. Ele requer
um upload MP3 concluído pertencente ao usuário e o modo de ganho aceito pelo
backend.

Para atualizar um ambiente distribuído, aplique a migração Alembic `0013` e
reinicie os workers com a mesma versão da aplicação. As capacidades necessárias
devem estar juntas em um único worker elegível `cpu-video`/`gpu-video` da release
ativa, com inventário mais recente que 300 segundos; os workers persistentes de
vídeo o renovam a cada 60 segundos.

Na nuvem RunPod, HV2/HV7 usam `gpu-video` pela bridge HMAC da Contabo, com
credencial limitada a cada job. `RUNPOD_BRIDGE_URL` e
`RUNPOD_BRIDGE_SIGNING_SECRET` ficam somente na Contabo; o executor serverless
não recebe credenciais PostgreSQL/R2 nem a chave global de assinatura. OCR/face
avançados permanecem fail-closed até uma release licenciada e verificada ser
publicada e sua prontidão confirmada nesse executor. Consulte o
[runbook RunPod](docs/deployment/RUNPOD_SERVERLESS.md).

Consulte o [contrato operacional de modelos](docs/operations/model-capability-runtime.md)
e a [compatibilidade de runtime](docs/operations/runtime-compatibility.md) para
diretórios, estados e preparação. Uma entrada no catálogo não instala um
processador; alterar o frontend não habilita um modelo. O AntelopeV2 é integrado
como validador independente opcional e não bloqueante. Os demais candidatos a
validação ainda não representam uma implantação existente, e nenhum validador
garante resultados em plataformas externas.
