# Hide Video 6 — Design aprovado

## Objetivo

Adicionar um módulo de vídeo independente, `hide_video_6`, inspirado nas quatro frentes configuráveis do Hide Image 2: identidade visual, texto, classificação de conteúdo e similaridade perceptual. O módulo não promete impedir reconhecimento ou classificação; ele oferece transformação experimental, controlada e validada.

## Fronteiras arquiteturais

- HV6 possui contrato, calibração, composição, pipeline, controles, resultados e testes próprios.
- HV6 não importa nem chama o pipeline, o ataque, o áudio ou a camada visual do HV5.
- Infraestrutura genérica já compartilhada pelo produto pode ser usada: leitura e reconstrução de vídeo, wrappers de modelos, limpeza de metadados, armazenamento e gerência de jobs.
- O processamento é limitado em memória e percorre o vídeo por streaming.
- O backend é a fonte de verdade para presets e limites. Os dois fronts serializam o mesmo contrato público.

## Estratégias

| Nome público | Valor técnico | Comportamento |
|---|---|---|
| Proteção direcionada | `face_track` | Detecta e acompanha rostos, concentrando a transformação nessas regiões. Se nenhum rosto for encontrado, aplica camada global leve. |
| Proteção integral | `full_frame` | Aplica as frentes habilitadas ao quadro completo. É a opção de maior custo. |
| Proteção híbrida | `hybrid` | Aplica proteção forte nas regiões faciais e camada global leve para texto, classificação e similaridade. É a recomendada. |

O fallback sem rosto é obrigatório e aparece no resultado como decisão técnica para administradores, sem expor detalhes internos para usuários comuns.

## Calibração pública

Há três níveis: `light`, `balanced` e `intense`, exibidos como Leve, Equilibrada e Intensa. O usuário seleciona o resultado desejado, e o servidor converte o nível em limites internos. O frontend nunca envia pesos arbitrários como fonte de verdade.

Configuração padrão para vídeo no HV6:

- estratégia `hybrid`;
- intensidade `balanced`;
- quatro frentes habilitadas;
- camada visual opcional desligada;
- proteção de áudio desligada;
- limpeza de metadados ligada em modo `strip`.

## Contrato público

Campos permitidos para `hide_video_6`:

- `video_id`, `hide_mode`, `execution_route`;
- `hv6_strategy`: `face_track | full_frame | hybrid`;
- `hv6_strength`: `light | balanced | intense`;
- `hv6_face_enabled`, `hv6_ocr_enabled`, `hv6_content_enabled`, `hv6_hash_enabled`;
- `hv6_visual_enabled`, `hv6_visual_type`, `hv6_visual_intensity`;
- `hv6_audio_enabled`, `hv6_audio_mode`, `hv6_audio_intensity`;
- `hv6_metadata_enabled`, `hv6_metadata_mode`.

Campos desconhecidos são rejeitados. Ao menos uma das quatro frentes deve permanecer habilitada. Tipos, enums e limites são validados antes de criar o job.

## Pipeline

1. Validar mídia e contrato.
2. Ler metadados técnicos e presença de áudio.
3. Criar a composição HV6 segundo estratégia e intensidade.
4. Processar quadros em streaming, atualizando detecção/rastreamento sem reter o vídeo completo.
5. Aplicar, se habilitadas, a camada visual própria e a camada de áudio própria.
6. Limpar ou substituir metadados conforme a opção.
7. Validar arquivo não vazio, vídeo decodificável, duração positiva, compatibilidade temporal e preservação da presença de áudio.
8. Somente então marcar o job como concluído.

Falhas removem apenas o output parcial do próprio job e preservam entrada e registros.

## Front anterior

- Adicionar cartão HV6 à lista de módulos.
- Adicionar painel próprio com as três estratégias explicadas em cartões selecionáveis.
- Exibir intensidade, camada visual, áudio e metadados para todos.
- Preservar blocos de configuração customizada em uma área avançada.
- Em visão de usuário, usar apenas nomes de resultado; em visão admin, mostrar nomes técnicos e as quatro frentes individualmente.
- Usar um arquivo `frontend/js/hv6.js` independente para normalização, validação e criação do request.

## Front novo

- Usar HV6 nos presets de vídeo reforçado, avançado e máximo; o essencial permanece HV2.
- Inserir escolha explícita da estratégia nos ajustes de vídeo.
- Exibir explicações equivalentes às do front anterior.
- Usuários comuns veem estratégia, intensidade e camadas opcionais.
- Administradores veem também os identificadores técnicos e toggles das quatro frentes.
- Preservar o fluxo dinâmico atual: mídia, força, ajustes, destino e processamento.

## Linguagem e visual

- “Proteção direcionada”, “Proteção integral” e “Proteção híbrida” são os nomes públicos canônicos.
- Não mencionar reconhecimento facial, OCR, NSFW, hash, modelos ou pesos para usuários comuns.
- Administradores podem ver `face_track`, `full_frame`, `hybrid`, Face, OCR, classificação e hash perceptual.
- As escolhas usam hierarquia visual clara, foco por teclado, `aria-pressed`, responsividade e `prefers-reduced-motion`.
- A assinatura visual é um pequeno mapa de cobertura em cada estratégia: região focal, quadro inteiro ou composição das duas. Ele explica a diferença sem revelar a implementação.

## Compatibilidade e autorização

- `hide_video_6` entra no catálogo de módulos e nas permissões administrativas.
- A rota de execução usa a política existente para local/nuvem, com perfil de recursos próprio.
- Jobs antigos e contratos de HV1–HV5 e Hide Image 1–2 não mudam.
- Nenhuma migração automática altera permissões de usuários comuns existentes.

## Testes e critérios de aceite

- Request HV6 aceita somente o contrato fechado e rejeita valores inválidos.
- Preset padrão resolve para híbrido/equilibrado com fallback.
- As três estratégias produzem decisões de composição distintas.
- Ausência de rosto ativa fallback global leve.
- Pipeline usa reconstrução streaming, preserva áudio e valida o output.
- Front anterior constrói o request HV6 correto e separa vocabulário admin/usuário.
- Front novo resolve presets, permite escolher estratégia e separa vocabulário admin/usuário.
- Testes backend, testes JS legados, Vitest, typecheck e build do Next passam.
