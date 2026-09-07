---
name: HideVideo
description: Nocturne — o sistema visual do plano de controle do HideVideo, desenhado como uma sala de corte.
colors:
  accent: "#9184d9"
  accent-light: "#6b5fc7"
  accent-100: "#f5f4ff"
  accent-300: "#d2cefd"
  accent-800: "#423a6a"
  accent-900: "#2b2741"
  accent-ink: "#12101d"
  bg-dark: "#161826"
  surface-dark: "#232532"
  text-dark: "#e9e9ed"
  bg-light: "#f3f5fe"
  surface-light: "#ffffff"
  text-light: "#1d1f2a"
  neutral-100: "#f3f5fe"
  neutral-500: "#9397ab"
  neutral-700: "#595d6c"
  neutral-800: "#3f424d"
  neutral-900: "#292b31"
  danger: "#ff6b6b"
typography:
  display:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "clamp(30px, 4vw, 42px)"
    fontWeight: 500
    lineHeight: 1.12
    letterSpacing: "-0.015em"
  headline:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "32px"
    fontWeight: 500
    lineHeight: 1.12
    letterSpacing: "-0.015em"
  title:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "20px"
    fontWeight: 500
    lineHeight: 1.12
    letterSpacing: "-0.015em"
  body:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "normal"
  control:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 500
    lineHeight: 1.2
    letterSpacing: "normal"
  label:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "11px"
    fontWeight: 400
    lineHeight: 1.2
    letterSpacing: "0.1em"
rounded:
  sm: "4px"
  md: "8px"
  full: "50%"
spacing:
  "1": "2.8px"
  "2": "5.6px"
  "3": "8.4px"
  "4": "11.2px"
  "6": "16.8px"
  "8": "22.4px"
components:
  button-primary:
    backgroundColor: "transparent"
    textColor: "{colors.accent}"
    typography: "{typography.control}"
    rounded: "{rounded.md}"
    padding: "5.6px 10.08px"
  button-primary-hover:
    backgroundColor: "color-mix(in srgb, #9184d9 12%, transparent)"
    textColor: "{colors.accent}"
  button-secondary:
    backgroundColor: "transparent"
    textColor: "{colors.text-dark}"
    typography: "{typography.control}"
    rounded: "{rounded.md}"
    padding: "5.6px 10.08px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.accent}"
    typography: "{typography.control}"
    rounded: "{rounded.md}"
    padding: "5.6px 2.8px"
  button-icon:
    backgroundColor: "transparent"
    textColor: "{colors.text-dark}"
    rounded: "{rounded.md}"
    height: "36px"
    width: "36px"
  input:
    backgroundColor: "{colors.surface-dark}"
    textColor: "{colors.text-dark}"
    typography: "{typography.control}"
    rounded: "{rounded.md}"
    padding: "6px 10px"
    height: "36px"
  card:
    backgroundColor: "{colors.surface-dark}"
    textColor: "{colors.text-dark}"
    rounded: "{rounded.md}"
    padding: "8.4px"
  tag-accent:
    backgroundColor: "{colors.accent-800}"
    textColor: "{colors.accent-100}"
    rounded: "6px"
    padding: "3px 10px"
  avatar:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.accent-ink}"
    rounded: "{rounded.full}"
    height: "32px"
    width: "32px"
  tag-outline:
    backgroundColor: "transparent"
    textColor: "{colors.accent}"
    rounded: "6px"
    padding: "3px 10px"
  pick:
    backgroundColor: "{colors.bg-dark}"
    textColor: "{colors.text-dark}"
    rounded: "{rounded.md}"
    padding: "14px"
  pick-selected:
    backgroundColor: "{colors.bg-dark}"
    textColor: "{colors.accent}"
    rounded: "{rounded.md}"
    padding: "14px"
---

# Design System: HideVideo

## Overview

**Creative North Star: "A Sala de Corte"**

O HideVideo é desenhado como a sala escura onde se monta mídia: o fundo é
noite (`#161826`), a luz entra de uma única fonte no canto superior direito, e
tudo que organiza a tela é uma régua fina — a marcação de uma mesa de montagem,
não a borda de um cartão. Ninguém acende a sala inteira para cortar um plano, e
por isso a cor aparece só onde existe uma decisão a tomar: o passo atual, o
foco do teclado, o progresso, o link. O resto é tinta sobre escuro.

A atmosfera é **calma, paciente e confiável**. O trabalho que este produto faz
demora minutos, e a pessoa fica olhando enquanto ele acontece — então a
interface é feita para ser olhada por muito tempo sem cansar. Nada pisca, nada
celebra, nada apressa. O sistema inteiro não tem uma única transição declarada:
estados trocam instantaneamente porque um painel que se anima enquanto se
espera é um painel que finge que algo aconteceu. A barra de progresso do job
chega ao ponto de recusar a animação por princípio — animar largura é animar
layout, e ela lê melhor pulando entre os valores que o worker de fato reportou.

O sistema é escuro por base e claro por completo: três estados de tema (auto,
claro, escuro), com o claro carregando redefinições próprias de sombra porque o
aro escuro do escuro seria um anel de luto em volta de um cartão branco. O
tema é aplicado antes da primeira pintura por um script inline que a CSP cobre
por hash — o que significa que ele para de funcionar no instante em que muda,
que é a falha pretendida.

**Key Characteristics:**

- Fundo noturno com uma única fonte de luz: um bloom radial de 1100×640px
  ancorado em `85% -140px`, pintado do `accent-900`.
- Réguas que desbotam nas duas pontas (rampa de 48px) no lugar de bordas.
- Nenhum botão sólido: ação primária é tinta e contorno.
- Cor de acento reservada para estado, direção e foco — nunca para decoração.
- Numerais tabulares em tudo que muda ou se alinha em coluna.
- Zero movimento em repouso; zero transições declaradas.
- Escala de espaço em passos de 2,8px — densidade apertada e deliberada.

## Colors

A paleta é uma única voz violeta dessaturada sobre uma escala neutra fria,
gerada em OKLCH numa escala compartilhada de luminosidade, de modo que o mesmo
degrau de qualquer papel tem o mesmo valor visual.

### Primary

- **Lavanda Fria** (`#9184d9` no escuro, `#6b5fc7` no claro): a única cor com
  autoridade. Marca o passo atual da esteira, o anel de foco, o preenchimento
  do progresso, o link, o kicker de seção, a marca de 44px antes do eyebrow, o
  cursor do campo e o ponto concluído da timeline. Ela é dependente de tema —
  o valor claro é mais escuro e mais saturado porque o mesmo violeta sobre
  papel branco não alcança contraste.
- **Lavanda Pálida** (`#d2cefd`, `accent-300`): valores derivados que a
  interface calculou e não são estado — a ETA do preset, os números do painel
  "depois" na comparação. Diz "isto é resultado", não "isto é ação".
- **Lavanda Profunda** e **Névoa Lavanda** (`accent-800` / `accent-100`): o
  par de fundo e tinta da tag. Os dois degraus **trocam de lado no tema
  claro** — `#423a6a` sobre `#e7e5fe` em vez de `#f5f4ff` sobre `#423a6a` —,
  porque o par do escuro sobre papel branco é uma pílula preta: o contraste
  passa e a coerência não. É a mesma convenção que `accent-900` já seguia
  aqui: no claro, o degrau é escolhido pelo papel, não pela luminosidade.
- **Tinta do Acento** (`#12101d` no escuro, `#ffffff` no claro,
  `--color-accent-ink`): a única tinta que se lê sobre o próprio acento.
  Existe para o avatar, que é a única superfície pintada com o acento cheio.
- **Anoitecer** (`#2b2741`, `accent-900`): não é uma cor de componente, é a
  atmosfera — o bloom do canto superior direito e o fundo dos avisos.

### Neutral

- **Noite** (`#161826`): o chão. Fundo da página no escuro, e também o fundo
  dos poços — o `preset-box` e o `hv-pick` recuam para o chão em vez de subir.
- **Superfície** (`#232532`): o cartão. Um degrau acima do chão, sem sombra.
- **Grafite** (`#292b31`, `neutral-900`): a superfície elevada e o topo do
  gradiente dos quadros de mídia.
- **Papel Frio** (`#f3f5fe`) e **Branco** (`#ffffff`): chão e cartão do tema
  claro.
- **Tinta Clara** (`#e9e9ed`) e **Tinta Escura** (`#1d1f2a`): o texto de cada
  tema. Toda hierarquia secundária é essa tinta com transparência
  (`color-mix`) — 75% para o corpo de um aviso, 70% para rótulos de campo, 65%
  para leads, 60% para cabeçalhos de tabela, 55% para notas, 50% para metadados,
  40% para o estado desligado da esteira.
- **Cinza Médio** (`#9397ab`, `neutral-500`) e **Ardósia** (`#595d6c`,
  `neutral-700`): aros de sombra e amostras de avatar.
- **Carvão** (`#3f424d`, `neutral-800`): o aro hairline padrão e o fundo das
  tags neutras.

### Tertiary

- **Coral de Perigo** (`#ff6b6b` no escuro, `#b32d22` no claro): o único token
  fora da família violeta. O escuro não sobrevive ao papel — sobre o próprio
  fundo de erro claro ele dá 2.5:1 —, então o claro tem o seu.
  Existe para uma coisa só — a recusa que a pessoa precisa ler. Fica na borda
  (45% de opacidade), no fundo (10%) e na tinta de uma caixa de erro. Nunca é
  usado para alerta ameno: aviso comum é acento, não perigo.

### Named Rules

**A Regra da Única Voz.** Uma tela tem uma cor: a Lavanda Fria. Toda outra
distinção — hierarquia, estado, desabilitado, secundário — é feita com
transparência da própria tinta, não com uma cor nova. Teste: se uma tela nova
introduz um matiz que não é lavanda nem `#ff6b6b`, ela saiu do sistema.

**A Regra da Transparência, Não do Cinza.** Texto secundário nunca recebe um
hex próprio nem um `opacity` — é sempre um dos quatro degraus de tinta:
`--ink-strong`, `--ink-lead`, `--ink-muted`, `--ink-faint`. Cada tema define os
próprios percentuais por trás deles (76/68/60/54 no escuro, 82/76/70/66 no
claro), porque a mesma transparência que dá 5.2:1 sobre `#161826` dá 3.7:1
sobre papel branco. Um componente novo escolhe um degrau; nunca um número.

**A Regra da Única Fonte de Luz.** Existe um bloom no documento, no canto
superior direito do `body`. Nenhuma seção, cartão ou painel ganha um segundo.

## Typography

**Display Font:** Inter (com `system-ui`, `sans-serif`)
**Body Font:** Inter (com `system-ui`, `sans-serif`)
**Label/Mono Font:** nenhuma família separada. Onde o sistema precisa de
precisão numérica ele muda o *variante* (`font-variant-numeric: tabular-nums`),
não a família.

**Character:** uma única família em dois pesos — 400 para leitura, 500 para
tudo que é título, controle ou rótulo. A voz vem da escala, não do contraste
de famílias: títulos grandes com `letter-spacing: -0.015em` e entrelinha de
1.12 apertam a manchete até ela virar um bloco, enquanto o corpo de 15px/1.55
fica solto o bastante para se ler durante uma espera. Inter é auto-hospedada e
não linkada — `style-src 'self'` e `font-src 'self'` recusam o `@import` do
Google Fonts, então o build baixa as faces e as serve desta origem.

### Hierarchy

- **Display** (500, `clamp(30px, 4vw, 42px)`, 1.12): o título da página. Um
  por tela, no `page-header`. A variante estreita (`page-title-sm`,
  `clamp(26px, 3.5vw, 36px)`) existe para títulos que carregam um nome de
  arquivo e precisam quebrar em qualquer ponto.
- **Headline** (500, 32px, 1.12): `h2`. Raro na aplicação — a maior parte das
  telas vai do display direto ao title.
- **Title** (500, 25px / 20px, 1.12): `h3` e `h4`. O `h3` no valor editorial de
  25px é para texto corrido; **dentro de um cartão, um título sem classe cai
  para 15px**, porque no tamanho base ele esmaga o cabeçalho de etapa acima
  dele e a caixa passa a ler como uma seção nova.
- **Body** (400, 15px, 1.55): o padrão do `body`. Leads têm medida máxima de
  58ch; o blurb do rodapé, 52ch. Texto secundário dentro de componentes cai
  para 13px e metadados para 11-12px.
- **Control** (500, 14px, 1.2): botões e campos compartilham este tamanho
  exato porque ficam lado a lado na mesma linha e qualquer diferença aparece.
- **Label** (400, 11px, `0.1em`, caixa alta): o eyebrow da página, o kicker do
  cartão (10px), o cabeçalho de tabela e o rótulo de métrica (ambos 11px com
  `0.08em`/`0.06em`). É a menor voz do sistema e a mais espaçada.

### Named Rules

**A Regra dos Numerais Tabulares.** Todo número que muda no lugar ou se alinha
numa coluna recebe `font-variant-numeric: tabular-nums`: valores de estatística,
ETA, horário da timeline, o número da etapa, o valor corrente de um slider, as
métricas da comparação. Um número que dança enquanto atualiza é ruído numa tela
que a pessoa fica olhando.

**A Regra do Título que Cede.** Um título dentro de uma caixa nunca compete com
o cabeçalho da tela que o contém. Se um `h3` ou `h4` está dentro de `.card` ou
`.config-group`, ele é 15px.

## Layout

Uma coluna centrada de no máximo 1080px, com respiro lateral elástico e 64px
de fôlego no pé. A goteira é um token — `--gutter: clamp(16px, 4vw, 48px)` —
porque a esteira de etapas sangra até a borda com a margem negativa dessa
mesma medida, e o mesmo número escrito em dois lugares é a definição de um que
vai divergir. As duas pontas passam por `max(var(--gutter),
env(safe-area-inset-*))`, de modo que num telefone com entalhe em paisagem o
conteúdo começa depois do recorte; o pé soma `env(safe-area-inset-bottom)`
para não ficar sob o indicador de início. A página é desenhada numa largura
só; tudo abaixo disso é refluxo declarado, não um segundo desenho.

O ritmo vertical vem de uma escala incomum: passos de 2,8px
(2.8 / 5.6 / 8.4 / 11.2 / 16.8 / 22.4). É apertada de propósito — a densidade é
de painel de operação, não de página de marketing. Fora dela ficam apenas as
medidas de página: 40px acima e 28px abaixo do cabeçalho, 32px sob a esteira de
etapas, 12px entre cartões empilhados, 56px antes do rodapé.

Grades: `mode-grid` preenche automaticamente em colunas de no mínimo 230px;
`route-grid` é fixa em 3; `platform-grid` em 4; `config-split`, `panel-grid` e
`admin-grid` são duas colunas iguais; `stat-grid` é três.

**Responsivo.** Três larguras, todas tiradas de onde o desenho quebra:

- **860px** — as grades de duas e três colunas colapsam para uma, a grade de
  plataformas cai para duas, as linhas de job perdem a hora e a seta, e o
  rodapé empilha.
- **720px** — as tabelas deixam de ser tabelas (ver Componentes).
- **620px** — a esteira de etapas passa a **rolar horizontalmente**, com
  margem negativa que a sangra até a borda da tela; cinco rótulos espremidos
  num telefone é pior do que rolar. As grades de rota e plataforma viram uma
  coluna, a marca da barra encolhe para 16px e o nome da conta sai da barra —
  ele já está dentro da gaveta do avatar, que é onde alguém procura por ele.

Uma quarta consulta não é de largura nenhuma: **`pointer: coarse`** leva todo
alvo a 44px — botão, campo, segmento, etapa, link da barra, linha de job — e
reduz a grade de amostras do avatar de seis colunas para quatro. Um laptop com
tela sensível tem 1440px e um dedo; a largura não sabe disso.

### Named Rules

**A Regra da Largura Única.** O desenho tem uma largura canônica. Um
componente novo não ganha um breakpoint próprio: ele entra em 860, 720 ou
620px, junto com os outros.

**A Regra do Contêiner que Rola.** Quando algo não cabe, quem rola é o
componente, nunca a página. A esteira de etapas e a faixa segmentada rolam
dentro de si mesmas; o documento não desliza de lado em nenhuma largura, e
`e2e/reflow.spec.ts` reprova o commit que fizer isso. Todo filho de flex ou
grid que possa conter algo largo leva `min-width: 0`, porque o padrão
`auto` significa "nunca menor que meu conteúdo" e é assim que um cartão
empurra a página inteira.

## Elevation & Depth

A profundidade é **tonal antes de ser projetada**. Existem três chãos — página
(`#161826`), superfície (`#232532`) e elevado (`#292b31`) — e um elemento sobe
mudando de tom. A sombra só confirma o que o tom já disse; nenhum componente
flutua sem ter mudado de fundo antes.

A sombra em si não é uma sombra convencional: é **um aro hairline mais
escuridão ambiente**. O primeiro valor de cada degrau é um `0 0 0 1px` que
desenha a borda, e só os degraus maiores acrescentam o borrão. Por isso o
sistema não tem `border` em cartão nenhum — o aro é a borda.

O tema claro redefine os três degraus por necessidade: o `#3f424d` do escuro,
aplicado a um cartão branco, é um anel escuro em volta dele. No claro o aro
vem da própria tinta, com 12/14/18% de opacidade.

Um caso adota o inverso: o `preset-box` e o `hv-pick` usam `--color-bg` como
fundo, isto é, **recuam para o chão** em vez de subir. Um poço é uma forma
válida de separar; um cartão dentro de um cartão não é.

### Shadow Vocabulary

- **sm** (`0 0 0 1px #3f424d`): o aro sozinho, sem borrão. O padrão de
  qualquer caixa que precise de contorno — o cartão de login usa este.
- **md** (`0 0 0 1px #595d6c, 0 6px 18px rgba(0,0,0,0.55)`): aro mais claro e
  escuridão média. Para o que se sobrepõe ao conteúdo.
- **lg** (`0 0 0 1px #9397ab, 0 16px 40px rgba(0,0,0,0.65)`): o degrau
  máximo, para o menu de conta e sobreposições ancoradas.

### Named Rules

**A Regra do Tom Antes da Sombra.** Nada ganha `box-shadow` sem ter mudado de
fundo primeiro. Se dois elementos têm o mesmo fundo, a sombra entre eles é
decoração.

**A Regra do Aro é a Borda.** Cartões não recebem `border`. O contorno vem do
primeiro valor da sombra. Uma borda declarada num cartão significa que ele
está sendo desenhado fora do sistema.

## Shapes

Dois raios e um círculo. **4px** (`sm`) para o que é quase uma linha — a área
clicável de uma linha de lista; **8px** (`md`) é o raio do sistema, usado em
botão, campo, cartão, poço, aviso, quadro de mídia e segmentado; **50%** para
o avatar e a amostra de cor.

As tags fogem em 6px (`calc(var(--radius-md) * 0.75)`), o que as deixa
visivelmente mais duras que o botão ao lado — é o que impede uma tag de ser
confundida com uma ação. E uma tag nunca estica: dentro de uma grade ela leva
`justify-self: start`, porque um rótulo esticado de ponta a ponta lê como uma
barra de estado.

A linguagem de forma é retangular e quieta: sem cantos cortados, sem
recortes, sem silhuetas. O único desenho de forma que o sistema se permite é o
tracejado — a zona de upload (`1px dashed`, 25% de tinta) e o quadro de mídia
expirada, que recebe hachura diagonal a 135° mais um contorno tracejado por
dentro. Tracejado significa exatamente uma coisa neste sistema: **aqui falta
algo** — um arquivo que ainda não veio, ou um que já se foi.

O xadrez (`repeating-conic-gradient`, 16px) atrás da mídia da comparação é
funcional, não decorativo: a diferença que o produto entrega se mede em poucos
valores por canal, e contra um painel liso uma imagem clara leria como "mais
brilhante" em vez de "alterada".

## Components

Discretos e precisos. Controles de 36px, raio de 8px, tipografia de 13-14px,
sem ornamento — o componente não chama atenção para si, a informação dentro
dele chama.

### Buttons

- **Shape:** cantos suaves de 8px (`--radius-md`), altura implícita pelo
  padding de 5,6px × 10,08px. A variante de ícone é um quadrado de 36px.
- **Primary:** **contorno, nunca bloco.** Tinta e borda da Lavanda Fria sobre
  fundo transparente. O preenchimento só existe como resposta: lavagem de 12%
  no hover, 22% no active.
- **Secondary:** mesma forma, borda no divisor e tinta do texto normal;
  lavagem neutra de 7% / 14%.
- **Ghost:** só tinta de acento, padding lateral mínimo (2,8px), lavagem de
  10% / 18%. É o botão dentro de uma linha.
- **Hover / Focus:** sem transição — a lavagem aparece instantaneamente. O
  foco é o anel global: 2px sólidos do acento com 2px de deslocamento.
- **Disabled:** `opacity: 0.45` e cursor de recusa. O sistema não tem uma cor
  de desabilitado.

### Inputs / Fields

- **Style:** fundo de superfície, borda de 1px em `--color-field-border`, raio
  de 8px, altura mínima de 36px, 14px de tipo. O rótulo fica acima em 12px na
  tinta `--ink-lead`. A borda do controle é um token separado do divisor: a
  régua vive em 16% porque é disso que uma régua precisa, e o limite de um
  componente precisa de 3:1 — mais ainda num campo cujo fundo é o mesmo do
  cartão que o contém.
- **Focus:** a borda vira acento e o `outline-offset` cai para 0 — o anel
  encosta na borda em vez de orbitar o campo. O cursor de digitação é acento.
- **Grupos:** um conjunto de escolhas é um `fieldset` com borda e padding
  zerados, e sua `legend` recebe o mesmo tratamento de um rótulo, para que um
  controle agrupado e um único leiam igual.
- **Escolha de um valor:** é sempre o segmentado. Onde a lista é longa e o
  controle nativo basta — as concessões de módulo no painel de operador —
  usa-se `.check`, que mantém o rádio ou a caixa do sistema operacional. Não
  existe rádio desenhado à mão neste sistema.
- **Segmentado:** uma faixa com uma borda só, dividida por linhas internas
  sólidas; o segmento escolhido não muda de fundo, recebe um aro interno de
  acento.
- **Error:** caixa própria com borda de 35% do coral, fundo de 10% e tinta do
  coral, com `role="alert"` — porque só mudar a cor é silencioso para um leitor
  de tela.

### Cards / Containers

- **Corner Style:** 8px.
- **Background:** `--color-surface`. Poços (`preset-box`, `hv-pick`) usam
  `--color-bg`.
- **Shadow Strategy:** plano por padrão. A sombra entra por classe explícita
  (`elev-sm`, `elev-md`, `elev-lg`), nunca por ser cartão.
- **Border:** nenhuma. Ver *A Regra do Aro é a Borda*.
- **Internal Padding:** 8,4px no cartão base, 14px em poços e avisos, 28px no
  cartão de autenticação, 16px no menu de conta.
- **Empilhamento:** cartões irmãos dentro do `shell` recebem 12px de margem
  entre si — o hairline sozinho faria dois cartões lerem como uma caixa com um
  risco no meio.

### Chips

- **Style:** 3px × 10px, raio de 6px, 11px de tipo com `0.02em`. Três
  variantes: acento (`accent-800` / `accent-100`), neutra (`neutral-800` /
  `neutral-100`) e contorno (borda e tinta de acento). Os dois pares de fundo
  e tinta invertem no tema claro.
- **State:** a tag não tem estado. Ela rotula; quem carrega estado é a linha.
- **`tag` nunca vai sozinha.** A classe base carrega forma e tipo e não pinta
  nada; sem uma variante o rótulo vira texto solto.

### Avatar

Um disco de 32px com a inicial da conta, ou a foto que a pessoa enviou. Seis
tons à escolha, e **cada tom é um par de fundo e tinta** — como a tag, e não
um fundo qualquer com a tinta da página por cima: a inicial sobre o acento
dava 2.7:1, e sobre o lilás, 1.2:1. Os pares saem das rampas, então viram
sozinhos com o tema. Toda amostra da gaveta leva um aro interno de 1px,
porque duas das seis ficam a 1.2:1 do cartão branco e uma cor que só se vê
quando é a escolhida é uma cor que ninguém escolhe.

### Navigation

- **Style:** uma barra sem fundo e sem borda. A marca fica à esquerda em 18px
  peso 500 e empurra o resto para a direita com `margin-right: auto`.
- **States:** link em 14px herda a cor do texto; hover **e página atual**
  (`aria-current="page"`) usam a mesma tinta de acento. O estado atual não tem
  sublinhado nem fundo.
- **Mobile:** a barra não colapsa em menu; ela apenas encolhe.

### Rules-as-rows (componente de assinatura)

A decisão mais característica do sistema: **listas são réguas, não caixas.**
Uma lista de vinte jobs continua lendo como um painel só porque cada linha
carrega sua régua como `background` — um gradiente de 1px ancorado no rodapé
da linha — em vez de uma `border-bottom`. É o que permite que a régua desbote
nas pontas, coisa que uma borda não faz.

O mesmo mecanismo aparece em quatro escalas: a linha de tabela (a régua vive na
`<tr>`, para atravessar a linha inteira e não a célula), a linha de lista
(`row-rule`), o item de lote (`batch-item`, que perde a régua no último) e a
linha de resumo (`preset-row`, `metric-row`), cuja régua é **meio-desbotada** —
sólida no rótulo, ausente no valor.

### A tabela empilhada

Abaixo de 720px uma tabela deixa de ser uma fileira e vira um bloco por
registro: o `<thead>` sai da tela (não do DOM), cada `<td>` recebe seu rótulo
do próprio `data-label`, desenhado como o cabeçalho que ele era — 11px, caixa
alta, `0.08em`, na tinta `--ink-muted` —, e a coluna de rótulos fica alinhada
entre as células de uma mesma linha por `subgrid`. A declaração de `7rem
minmax(0, 1fr)` logo acima é o que um navegador sem subgrid lê no lugar.

A alternativa óbvia — rolar na horizontal — foi recusada: numa tela de
operação, esconder metade das colunas atrás de um gesto que ninguém descobre é
pior do que a tabela não existir. E a forma empilhada é a que o sistema já
tinha: é a grade `auto 1fr` de `.facts`, com a régua da linha em volta de um
bloco em vez de uma fileira. Continua régua, não caixa.

### The step rail (componente de assinatura)

Cinco etapas ligadas por linhas que desbotam. O número da etapa é 11px
tabular com um sublinhado de 1px, e a etapa ativa troca tinta **e** sublinhado
para acento; a etapa não alcançada fica em 40% de opacidade e não é clicável.
Não há bolinha, não há preenchimento, não há barra de progresso: o estado é
dito pela cor de dois traços.

### Named Rules

**A Regra do Contorno.** Nenhum botão do sistema é sólido. A ação primária se
distingue por tinta e borda, não por peso de bloco. *Exceção única:* uma ação
terminal ou irreversível por tela — uma exclusão confirmada, um encerramento
que não volta — pode ser sólida, exatamente para não parecer com as outras.
Duas ações sólidas na mesma tela anulam a exceção e a regra junto.

**A Regra da Linha, Não da Caixa.** Uma coleção de itens de mesma natureza é
uma sequência de linhas separadas por réguas. Cartões são para coisas que não
são iguais entre si.

## Do's and Don'ts

### Do:

- **Do** desenhar toda régua livre com o desbote de 48px nas duas pontas
  (`linear-gradient(to right, transparent, var(--color-divider) 48px,
  var(--color-divider) calc(100% - 48px), transparent)`). É a assinatura do
  sistema, e vale para linha de seção, topo de caixa, rodapé, linha de tabela e
  linha de lista.
- **Do** manter sólidos os contornos de caixa e os separadores *dentro* de um
  controle — o divisor entre botões do seletor de tema, a linha entre segmentos.
  Só o que é livre desbota.
- **Do** expressar hierarquia de texto escolhendo um dos quatro degraus de
  tinta (`--ink-strong`, `--ink-lead`, `--ink-muted`, `--ink-faint`), nunca um
  percentual novo e nunca `opacity` — que não sabe em que tema está.
- **Do** usar `font-variant-numeric: tabular-nums` em qualquer número que
  atualize no lugar ou se alinhe numa coluna.
- **Do** deixar toda superfície plana por padrão e pedir elevação por classe
  (`elev-sm|md|lg`) quando ela for real.
- **Do** escrever qualquer valor que varie em tempo de execução como um
  elemento ou um atributo de dado que o CSS lê — nunca como `style`.
- **Do** dar ao tema claro sua própria definição de sombra sempre que criar um
  degrau novo: o aro do escuro não sobrevive ao papel branco.
- **Do** pôr `min-width: 0` em qualquer filho de flex ou grid que possa conter
  uma faixa, uma tabela ou um nome de arquivo longo.
- **Do** dar rótulo (`data-label`) a toda célula de tabela nova: é ele que a
  linha vira abaixo de 720px.

### Don't:

- **Don't** introduzir um matiz novo. O sistema tem uma voz (Lavanda Fria) e um
  coral de perigo. Verde de sucesso, âmbar de alerta e azul de informação não
  existem aqui — estado é dito por tinta, opacidade e palavra.
- **Don't** preencher um botão. Ver *A Regra do Contorno* e sua exceção única.
- **Don't** escrever `style={{...}}` em nenhum componente. A CSP de produção é
  `style-src 'self'`: o atributo não é uma escolha de gosto, ele é bloqueado, e
  a tela quebra em produção sem quebrar em desenvolvimento.
- **Don't** colocar uma `border` num cartão. O aro do `box-shadow` é a borda.
- **Don't** animar largura, altura ou qualquer propriedade de layout — nem
  quando é barato. O sistema não tem transições; um componente novo não inicia
  um vocabulário de movimento sozinho.
- **Don't** empilhar cartão dentro de cartão. Para separar dentro de uma caixa,
  recue para o chão (`--color-bg`) e faça um poço.
- **Don't** deixar um título sem classe dentro de um cartão herdar a escala
  editorial. Dentro de caixa, `h2`, `h3` e `h4` são 15px.

- **Don't** usar `--color-divider` como borda de um controle. Divisor é régua;
  controle usa `--color-field-border`.
- **Don't** usar tracejado como ornamento. Neste sistema tracejado significa
  ausência: o arquivo que ainda não chegou ou o que já expirou.
- **Don't** acrescentar um segundo bloom, gradiente de fundo ou fonte de luz.
  A sala tem uma janela.

- **Don't** resolver um estouro deixando a página rolar de lado. O componente
  rola dentro de si, ou muda de forma.

- **Don't** dimensionar alvo de toque por largura de tela. Quem responde por
  isso é `pointer: coarse`.
