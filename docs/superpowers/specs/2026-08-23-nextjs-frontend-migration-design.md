# Migração do Frontend para Next.js — Design

**Data:** 2026-08-23  
**Status:** Aguardando revisão final  
**Escopo:** novo frontend web e local, preservando integralmente o backend FastAPI e os pipelines de mídia

## Objetivo

Substituir progressivamente o frontend estático atual por uma aplicação Next.js com TypeScript, responsiva e orientada a estado. O novo fluxo deve reduzir o tempo necessário para configurar um processamento sem remover as configurações personalizadas existentes, preservar a separação entre ambiente local e web e esconder de usuários comuns nomes de modelos, técnicas internas e regras de negócio.

## Decisões aprovadas

- Usar Next.js com TypeScript, em vez de ampliar o JavaScript monolítico atual.
- Manter FastAPI como dono de autenticação, uploads, catálogo, jobs, processamento, resultados, downloads, administração e cobrança.
- Migrar progressivamente, mantendo o frontend legado disponível para restauração.
- Usar as referências Canney/RoadmapX apenas como linguagem visual: tipografia forte, superfícies escuras, cartões bem definidos, contraste e movimento. A organização das telas será própria do HideVideo.
- Priorizar os três ganhos já aprovados: separar Vídeo/Imagem, apresentar forças/presets simples e exibir um resumo persistente da execução.
- Preservar configurações personalizadas, expostas por revelação progressiva.
- Administradores veem nomenclatura técnica; usuários comuns veem somente nomes funcionais relacionados à proteção entregue.

## Limites de escopo

Esta migração não altera algoritmos, pesos, combinações de modelos, pipelines de processamento ou contratos de persistência. Endpoints FastAPI só podem receber adaptações compatíveis quando indispensáveis à nova interface. Assinaturas, cotas e Hubla podem ser exibidas pelo novo shell, mas sua lógica de servidor permanece fora desta primeira migração visual.

## Backup e reversão

Antes de criar ou alterar o novo frontend:

1. Copiar `frontend/` para `/Users/dairojunior/Projetos Dev Dairo/adversarial-video-tool-front-legacy-2026-08-23/frontend`.
2. Incluir na pasta externa um `BACKUP-MANIFEST.txt` com data, commit de origem e hashes SHA-256 de todos os arquivos copiados.
3. Não copiar `.env`, credenciais, mídia, banco, caches, dependências ou artefatos de modelos.
4. Manter `frontend/` intacto durante a primeira fase. O novo código vive em `frontend-next/`.
5. Documentar a reversão: remover a rota para o Next.js e voltar a servir `frontend/`; nenhuma reversão de banco ou de pipeline deve ser necessária.

O backup externo é uma camada adicional. O histórico Git continua sendo a fonte versionada oficial.

## Arquitetura

### Aplicação Next.js

Criar `frontend-next/` como aplicação Next.js App Router com TypeScript. A aplicação é dividida por responsabilidade:

- `app/`: rotas, layouts e limites de erro.
- `features/media-workflow/`: fluxo Mídia → Força → Ajustes → Destino → Processamento.
- `features/jobs/`: progresso, retomada, resultados e downloads.
- `features/admin/`: composição visual das telas administrativas, sem duplicar autorização do servidor.
- `features/session/`: bootstrap e renovação da sessão existente.
- `lib/api/`: cliente tipado para FastAPI, normalização de erros e cancelamento de requisições.
- `lib/permissions/`: apresentação derivada do papel retornado pelo backend; nunca é uma barreira de segurança isolada.
- `components/ui/`: primitives acessíveis do design system.
- `design/`: tokens de cor, tipografia, espaço, raio, elevação e movimento.

### Integração com FastAPI

No ambiente web, o proxy reverso mantém uma origem pública:

- páginas e assets do aplicativo → Next.js;
- `/api/*` e `/ws/*` → FastAPI;
- downloads continuam vindo do endpoint autorizado do backend.

No ambiente local, o inicializador sobe os dois serviços em portas internas previsíveis e abre a URL do Next.js. O usuário não precisa saber quais portas são usadas. Se o novo frontend não estiver saudável, o inicializador pode abrir o frontend legado sem interromper o backend.

O cliente não persiste segredos. Sessões permanecem no mecanismo seguro já adotado pelo backend. A interface não considera um papel, uma cota ou uma permissão como verdadeira sem confirmação do servidor.

## Fluxo principal

O fluxo é um workspace dinâmico, e não uma página longa que revela blocos estáticos.

### Etapa 1 — Mídia

O primeiro controle pergunta o que será protegido:

- **Vídeo**
- **Imagem**

Depois da escolha, a área de upload assume o formato adequado. Uploads múltiplos exibem uma fila compacta, com nome, tamanho, validação e ação individual. Arquivos concluídos ou restaurados da sessão anterior permanecem acessíveis.

### Etapa 2 — Força da proteção

O usuário comum escolhe uma intenção:

- **Essencial** — prioriza velocidade e mudanças discretas.
- **Reforçada** — equilíbrio recomendado para uso recorrente.
- **Avançada** — amplia resistência e cobertura.
- **Máxima** — usa todas as proteções compatíveis com a mídia e o ambiente.

Esses nomes são estáveis na interface comum. O backend continua recebendo uma configuração explícita, versionada e validada. Um preset nunca significa “qualquer configuração atual”: cada versão mapeia para campos concretos e testáveis.

O administrador vê, abaixo do nome funcional, o perfil técnico correspondente e as capacidades envolvidas.

### Etapa 3 — Ajustes

Após selecionar a força, a interface mostra somente os ajustes mais relevantes para aquela mídia. O preset recomendado já deixa o fluxo pronto para executar.

Um controle **Personalizar proteção** abre os blocos avançados existentes, reorganizados em grupos funcionais:

- imagem e assinatura visual;
- resistência à recompressão;
- texto e elementos visuais;
- áudio;
- privacidade e metadados;
- desempenho.

Para administradores, cada grupo pode mostrar nomes técnicos, modelos, pesos e diagnósticos permitidos. Para usuários comuns, os mesmos controles recebem nomes funcionais e descrições de resultado. Campos que não são autorizados para o papel não são renderizados, mas o backend continua rejeitando qualquer envio indevido.

### Etapa 4 — Destino

As opções existentes permanecem:

- **Automático** — recomendado;
- **Este computador** — quando disponível;
- **Nuvem** — quando workers compatíveis estiverem prontos.

A escolha aparece depois da força e dos ajustes, pois a aplicação pode explicar as consequências reais da configuração escolhida. Indisponibilidade deve dizer por que a opção está bloqueada e qual ação resolve o problema.

### Etapa 5 — Processamento e resultado

Ao executar, o configurador se transforma em acompanhamento sem perder o contexto. A interface mostra:

- fila e posição de cada arquivo;
- etapa funcional atual;
- progresso real, sem inventar percentuais;
- estimativa em faixa e sua confiança;
- recursos escolhidos;
- falhas acionáveis;
- download individual assim que cada arquivo concluir;
- download do lote quando todos os resultados válidos estiverem prontos.

Atualizar a página ou renovar a sessão recupera jobs e downloads pelo backend. O término da sessão visual não apaga resultados nem impede sua recuperação dentro da retenção definida pelo servidor.

## Resumo persistente

Desktop usa uma coluna lateral fixa; telas estreitas usam uma barra inferior expansível. O resumo contém:

- quantidade e tipo de mídia;
- força escolhida;
- destino de execução;
- estimativa atual;
- consumo de cota previsto;
- principal chamada de ação.

A ação mantém o mesmo verbo em todos os estados: **Processar**, **Acompanhar processamento**, **Baixar resultados** ou **Corrigir problema**. O resumo nunca cobre campos, mensagens de erro ou controles de acessibilidade.

## Vocabulário por papel

O código usa identificadores internos estáveis; apenas a camada de apresentação muda.

| Usuário comum | Administrador |
|---|---|
| Proteção estatística | LSB cloak/embed |
| Diversidade de proteção | Embedding diversity |
| Resistência à compactação | EOT/JPEG diferenciável |
| Proteção combinada | Ensemble e modelos selecionados |
| Proteção sonora | Modos noise/jitter/psychoacoustic |
| Proteção de texto | OCR attack e parâmetros |
| Proteção de identidade visual | Face attack e parâmetros |
| Limpeza de informações do arquivo | Metadata modes |
| Força Essencial/Reforçada/Avançada/Máxima | Preset, versão e configuração resolvida |

Usuários comuns nunca recebem nomes de arquivos de modelos, caminhos locais, pesos internos, mensagens de bibliotecas ou regras de decisão. Mensagens técnicas completas continuam disponíveis no painel administrador e nos logs autorizados.

## Direção visual

### Paleta

- **Void** `#090B10`: fundo principal.
- **Graphite** `#151820`: superfícies.
- **Slate** `#202530`: superfícies elevadas.
- **Signal Aqua** `#36D1CC`: seleção, progresso e estados ativos.
- **Shield Violet** `#786EF5`: proteção avançada e foco.
- **Amber** `#FFB020`: atenção e estimativas incertas.
- **Coral** `#FF6B5E`: falhas e bloqueios.

### Tipografia

- **Manrope** para títulos, navegação e ações.
- **Inter** para texto e formulários.
- **IBM Plex Mono** somente para dados técnicos do administrador, IDs e métricas.

As fontes são servidas localmente ou empacotadas de forma imutável; o funcionamento não depende de terceiros em tempo de execução.

### Forma e movimento

Cartões usam raios moderados, bordas discretas e elevação por contraste, não por excesso de sombras. O movimento principal é uma **linha de proteção viva**, inspirada na timeline de edição de vídeo: ela conecta as etapas e reage a upload, configuração, processamento e conclusão. Transições secundárias ficam entre 140 e 220 ms e respeitam `prefers-reduced-motion`.

O layout evita um dashboard genérico de métricas. Elementos visuais representam arquivos, camadas de proteção, fila, progresso e resultados reais do HideVideo.

## Estados e comportamento dinâmico

- Skeletons aparecem apenas quando o conteúdo ainda é desconhecido.
- Cada transição de etapa preserva escolhas anteriores.
- Alterar mídia ou força recalcula somente campos dependentes e informa o que mudou.
- Configurações personalizadas ganham indicador “Personalizado” e opção explícita de voltar ao preset.
- Erros são normalizados como `{ code, message, action, field? }` e nunca renderizados como `[object Object]`.
- Desconexão de WebSocket ativa polling com backoff e uma indicação não intrusiva.
- A interface diferencia aguardando, enviando, validando, na fila, processando, finalizando, concluído, bloqueado, falhou e interrompido.
- Nenhum processo depende de a aba permanecer aberta.

## Acessibilidade e responsividade

- Controles de escolha são botões, radios ou tabs semânticos; não `div` clicável.
- Foco visível, navegação completa por teclado e alvos mínimos de 44 px.
- Rótulos, descrições e erros têm relações ARIA corretas.
- Contraste mínimo WCAG AA.
- `aria-live` é usado com parcimônia para progresso e falhas.
- Desktop, tablet e celular mantêm todas as funções; configurações avançadas não desaparecem em telas menores.

## Segurança

- Autorização permanece no FastAPI; esconder controles no Next.js é apenas apresentação.
- O servidor resolve e valida presets, cotas, módulos permitidos e destinos de execução.
- O frontend envia uma versão de preset e os campos customizáveis permitidos, nunca nomes arbitrários de modelos.
- Respostas técnicas são filtradas pelo papel no servidor antes de chegar ao navegador.
- Downloads usam autorização e expiração já definidas pelo backend.
- Nenhum segredo ou `.env` entra no bundle do navegador ou no backup externo.

## Estratégia de migração

### Fase 1 — Fundação e fluxo aprovado

- backup externo verificável;
- shell Next.js, design tokens, sessão e cliente FastAPI;
- Etapa Mídia;
- Etapa Força;
- ajustes com presets e personalização progressiva;
- resumo persistente;
- processamento e download usando contratos existentes;
- fallback para o legado.

### Fase 2 — Paridade funcional

- todos os módulos de vídeo e imagem;
- roteamento local/nuvem;
- lote, retomada, resultados e downloads;
- vocabulário administrador/usuário;
- painel administrativo necessário para operar módulos e modelos.

### Fase 3 — Ativação

- testes de regressão e acessibilidade;
- teste local e web;
- ativação por configuração;
- observação de falhas e retorno automático ao legado quando o novo frontend não estiver saudável;
- remoção do legado somente em uma decisão futura, nunca nesta migração.

## Testes e critérios de aceitação

### Contrato

- Testes tipados cobrem cada endpoint consumido.
- Presets resolvem para configurações concretas esperadas no backend.
- Papéis admin e usuário recebem apresentações diferentes sem alterar autorização.

### Interface

- Testes de componentes cobrem Mídia, Força, Ajustes, Destino e Resumo.
- Testes verificam teclado, foco, mensagens, estados vazios e responsividade.
- Testes garantem que nomenclatura técnica não aparece para usuário comum.

### Integração

- Um vídeo e uma imagem percorrem upload, configuração, processamento, resultado e download.
- Um lote recupera estado após reload e após renovação de sessão.
- Falha de WebSocket mantém acompanhamento via polling.
- Backend indisponível apresenta ação de recuperação sem perder escolhas locais.

### Paridade

- Toda configuração atualmente suportada continua acessível ao papel autorizado.
- Processamentos criados pelo novo frontend produzem o mesmo payload validado que o fluxo legado equivalente.
- O frontend legado continua operacional durante toda a migração.

### Aprovação visual

- Comparação em desktop e celular por screenshots.
- Verificação manual dos estados principais e do movimento reduzido.
- Nenhuma tela pode parecer uma coleção estática de cartões: mudança de etapa, resumo e progresso devem responder ao estado real.

## Resultado esperado

O HideVideo passa a ter um workspace moderno e vivo, com uma jornada curta para quem quer rapidez e profundidade para quem precisa personalizar. A migração melhora a interface sem acoplar o processamento ao Next.js, sem expor regras internas e sem retirar a possibilidade de restaurar o frontend atual.
