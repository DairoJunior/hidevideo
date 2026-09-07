# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

O usuário primário e pagante é o **gestor de tráfego pago**: sobe criativos em
Meta Ads, TikTok Ads e Google Ads e precisa que cada peça entre na plataforma e
rode. Ele chega ao produto com um arquivo pronto e uma campanha esperando, não
com curiosidade técnica — o tempo entre o upload e o arquivo de volta é parte da
promessa, e é por isso que o destino da mídia (a plataforma) é uma escolha de
primeira classe no fluxo em vez de um detalhe avançado.

Há um segundo papel, interno: o **admin**. Não é uma persona de venda, é uma
posição de operação — enxerga o vocabulário técnico real, a lista completa de
módulos, os workers e o histórico global. Todo o produto tem duas leituras
porque esse papel existe (ver Brand Commitments).

## Product Purpose

O HideVideo processa mídia de campanha para que ela **sobreviva à plataforma de
destino**: atravesse o re-encode do upload sem perder o efeito e não seja casada
com arquivos que a plataforma já conhece. O usuário envia um vídeo ou imagem,
escolhe o módulo e o destino, e recebe o arquivo processado de volta.

Sucesso, para o usuário, é o criativo publicado e rodando. Sucesso, para o
produto, é que essa passagem seja previsível o bastante para virar rotina — o
histórico de jobs e o reprocesso com os mesmos parâmetros existem porque a
mesma peça volta.

## Positioning

A promessa que sustenta o produto: **o criativo sobrevive à plataforma**. O
mecanismo é o preset por destino — Meta, TikTok, Google e um perfil livre —, que
não é uma lista de opções e sim uma leitura de como cada plataforma trata o
arquivo que recebe. O preset da Meta, por exemplo, combina robustez a
compressão com resistência a casamento porque a Meta re-encoda com força e
compara contra arquivos conhecidos; a intensidade fica em unidades de 1/255, a
mesma unidade em que o motor, os testes e as execuções de aceitação raciocinam.

Um concorrente pode aplicar perturbação. O que não se copia de graça é a
calibragem por destino somada à operação inteira em volta: fila, workers em
GPU, rota de execução negociada antes de gastar contêiner, histórico e
reprocesso.

## Operating Context

- O fluxo tem cinco etapas nomeadas na própria interface: **Mídia → Modo →
  Configuração → Processamento → Resultado**. A etapa "Modo" é a escolha do
  módulo, alimentada por `/api/config-schema`; a plataforma de destino entra na
  "Configuração" e preenche campos que o usuário ainda pode alterar.
- O trabalho é assíncrono e o usuário assiste: progresso por SSE
  (`/api/progress/{id}/events`) e WebSocket (`/ws/progress/{id}`).
- Onde o job roda é uma decisão de política, não um parâmetro do módulo: um job
  que não pode rodar onde foi pedido é recusado **na tela**, com as razões da
  política, antes de qualquer contêiner ser pago.
- Existe um aplicativo de desktop (pareamento por `/desktop/*`, pacote offline
  de macOS gerado a partir de `packaging/model_manifest.json`) que processa na
  máquina do usuário. A interface anuncia "processamento local por padrão".
- Acesso é vendido por assinatura via **Hubla** (checkout brasileiro), com
  planos que carregam limites separados de vídeo e de imagem e uso registrado
  por período.
- A arquitetura está em reconstrução strangler: plano de controle em Go + SPA
  Next.js substituindo, rota a rota, o monólito FastAPI. A borda decide quem
  responde cada caminho. Isso é contexto de operação, não de produto — mas
  determina onde uma tela nova pode nascer.

## Capabilities and Constraints

- **Sete módulos**: cinco de vídeo (`hide_video_1` … `hide_video_5`) e dois de
  imagem (`hide_image_1`, `hide_image_2`). O conjunto que uma conta pode usar é
  por conta (`allowed_modules`); admin sempre tem todos.
- **Quatro destinos** no seletor de plataforma: Meta Ads, TikTok Ads, Google
  Ads e um perfil livre.
- Autenticação com segundo fator opcional (TOTP); a senha é reenviada junto do
  código em vez de ficar guardada entre as duas idas ao servidor.
- O formulário de processamento **não é escrito no cliente**: vem de
  `/api/config-schema`, que decide por papel o que renderizar e como chamar cada
  controle. Os valores são compartilhados entre papéis porque são o contrato de
  fio; só a redação muda.
- A CSP proíbe estilo inline (`style-src 'self'`), então nada que varie em
  tempo de execução pode ser escrito como atributo `style` — uma barra de
  progresso tem que ser um elemento que o navegador dimensiona. O CSS é escrito
  à mão por essa razão e porque o bundle é auditado antes de cada deploy.
- A interface hoje é apenas pt-BR (`lang="pt-BR"`); não há i18n. **Não
  confirmado como compromisso**: o usuário não marcou "só pt-BR" como durável,
  então internacionalização futura está em aberto, não descartada.
- **Não confirmado como compromisso**: o status de longo prazo do app de
  desktop como superfície de primeira classe. Ele existe e funciona; se merece
  investimento de design equivalente ao da web é uma decisão em aberto.
- Superfícies legadas (`frontend/`, páginas HTML do FastAPI) estão em
  substituição e não devem receber trabalho de design novo.

## Brand Commitments

- **Nome**: HideVideo.
- **Os nomes técnicos reais nunca chegam ao usuário comum.** PGD, FGSM, YOLO,
  CLIP e os nomes dos módulos técnicos são vocabulário de admin. O usuário
  comum lê para que serve o controle: "O que proteger" em vez de "Modelo alvo",
  "Rápido"/"Preciso" em vez de "FGSM"/"PGD". Isso é regra de produto, não de
  implementação: a decisão acontece no servidor antes da serialização, e o
  bundle é varrido (`webapp/scripts/check-bundle.mjs`) para garantir que a
  redação de admin não viaje junto. Nenhuma tela, copy ou componente novo pode
  reintroduzir esses termos na superfície do usuário comum.
- **Arquivos na nuvem são apagados em 24 h**, e os parâmetros do job não. Isso
  é dito ao usuário na interface, e "rodar de novo" é a ação mais útil sobre um
  job cuja mídia já expirou. Toda tela de histórico, resultado ou vazio precisa
  continuar honrando essa combinação: a linha sobrevive ao arquivo.
- O sistema visual atual se chama **Nocturne** (escuro como base, rampas OKLCH
  numa escala compartilhada de luminosidade, `webapp/src/app/globals.css`). É
  identidade existente e madura — não foi documentado ainda em DESIGN.md.
- A voz da interface é direta e curta, em português do Brasil, sem jargão de
  marketing e sem exclamação.
- **A interface descreve o produto pelo que ele faz para quem paga por ele.**
  O rodapé dizia "ferramenta educacional para pesquisa em adversarial examples
  e esteganografia" — enquadramento que contradizia o posicionamento acima e
  levava dois nomes técnicos para a superfície do usuário comum. Substituído
  em 07/09/2026, por decisão explícita, por "Prepara criativos para publicação
  em Meta, TikTok e Google Ads". Nenhuma passada futura deve restaurar o
  enquadramento educacional sem uma decisão nova.

## Evidence on Hand

- `docs/Guia_Completo_Modulos.pdf` e `docs/Modelos_IA_Explicados.pdf` —
  material explicativo dos módulos e dos modelos.
- `docs/architecture/architecture-of-record.md`, `docs/deployment.md` e os
  runbooks HTML de Cloudflare, Runpod e Supabase — verdade de operação.
- `webapp/e2e/` — suíte Playwright que abre o export estático num navegador
  real com a CSP de produção.
- **Não existem** depoimentos, estudos de caso, logos de clientes, números de
  performance publicados ou benchmarks comparativos no repositório. Nenhum
  trabalho futuro pode inventá-los. Preço e nomes de planos vivem no Hubla e no
  banco (`billing_plans`), não em copy fixa.

## Product Principles

1. **O destino manda.** A plataforma para onde o criativo vai é a decisão que
   organiza todas as outras; presets existem para que a pessoa não precise
   entender o motor para acertar.
2. **Duas leituras, um contrato.** Admin e usuário comum veem redações
   diferentes dos mesmos valores. Toda superfície nova nasce com essa divisão
   resolvida no servidor.
3. **Recusar cedo, não tarde.** Um job impossível é recusado na tela com a
   razão da política, antes de custar computação.
4. **A configuração sobrevive ao arquivo.** Mídia expira em 24 h; o que a
   pessoa configurou fica, porque repetir é o uso normal.
5. **Espera visível.** O trabalho é assíncrono e demorado por natureza; o
   progresso é parte da interface, não um detalhe de carregamento.

## Accessibility & Inclusion

Nenhum padrão formal foi estabelecido como requisito do produto. O código atual
já sustenta `:focus-visible` em todos os controles, `prefers-reduced-motion` e
estados `aria-current`/`aria-pressed` — piso a preservar, não meta declarada.
