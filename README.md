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
