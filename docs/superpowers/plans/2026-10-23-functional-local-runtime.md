# Plano de implementação: runtime funcional e interface simples

**Spec:** docs/superpowers/specs/2026-10-23-functional-local-runtime-design.md

## Restrições globais

- TDD em toda correção: teste novo deve falhar antes da alteração.
- Nenhum recurso indisponível pode ser apresentado como aplicado.
- Compatibilidade de payloads/arquivos existentes deve ser preservada quando não enfraquece a proteção.
- Textos comuns são simples e honestos; diagnósticos técnicos ficam com administradores.
- Não depender de API paga para o caminho auto-hospedado.

## Task 1: perfil robusto server-side e contrato da interface comum

**Files:** backend/api/routes_process.py, backend/auth/page_filter.py, frontend/index.html, testes de API/filtro de página.

1. Adicionar testes que provem que usuário comum recebe dct_qim_ecc, não consegue sobrescrever campos técnicos e não recebe controles técnicos no HTML.
2. Executar os testes e confirmar falha pelo comportamento atual (classic/HTML exposto).
3. Implementar defaults do servidor e delimitar controles com marcadores administrativos.
4. Simplificar textos de Ver mais sem termos técnicos nem garantias externas.
5. Executar testes focados e a suíte de autenticação/API.

## Task 2: variações sincronizadas e erro real do FFmpeg

**Files:** backend/video_variations/ffmpeg_engine.py, backend/video_variations/hv2_reprotect.py, testes de variação.

1. Substituir o teste que codifica áudio dessincronizado por teste que exige atempo=0.9 e recodificação quando o vídeo desacelera.
2. Adicionar teste que exige stderr relevante em falha de BrokenPipe/encoder.
3. Confirmar falhas.
4. Implementar sincronização e captura de stderr.
5. Rodar testes unitários e um teste FFmpeg real curto.

## Task 3: HV7 com controle contínuo em dB

**Files:** backend/audio/hide_audio_51.py, backend/api/routes_process.py, backend/pipeline/hv7_pipeline.py, frontend/index.html, frontend/js/app.js, frontend/js/hv7.js, tests/test_hide_audio_51.py, tests/test_hv7_request.py, tests/test_hv7_frontend.js.

1. Adicionar testes para limites -48..0, prioridade do campo numérico sobre o legado, compatibilidade de jobs antigos e construção do filtro LFE.
2. Confirmar falha com o enum atual.
3. Implementar normalização única de hv7_lfe_gain_db, conversão legada e slider com valor legível; garantir API→config→pipeline→base/variações nos valores -48, -18 e 0.
4. Adicionar texto simples e honesto sobre reprodução/downmix.
5. Rodar testes e gerar um vídeo 5.1 curto; inspecionar canais/duração.

## Task 4: perturbação de áudio com nível controlado e evidência

**Files:** pipeline de perturbação de áudio, relatório de resultado e testes.

1. Adicionar testes com sinal conhecido exigindo diferença, pico <= 0.98 e razão RMS 0.95..1.05; cobrir silêncio e ausência de áudio.
2. Confirmar que a implementação atual falha no limite.
3. Normalizar o WAV intermediário e registrar métricas antes/depois e por transformação.
4. Remover fallback silencioso: efeito nulo, exceção ou falha de decodificação encerra explicitamente a etapa solicitada.
5. Rodar testes focados e regressão de áudio.

## Task 5: progresso remoto persistido e estado parcial

**Files:** backend/runpod/handler.py, backend/runpod/bridge.py, backend/runpod/dispatcher.py, backend/api/routes_runpod_bridge.py, persistência de jobs, frontend de resultado, tests/test_runpod_handler.py, tests/test_runpod_bridge_routes.py, tests/test_process_runpod_dispatch.py, tests/test_hv2_variation_results.py.

1. Adicionar testes para attempt_id, callback autenticado, valores finitos/limites, monotonicidade, throttle, callbacks tardios e persistência do request id remoto.
2. Adicionar teste de results.delivery_status=partial_success quando base existe e qualquer variação/pacote falha; manter JobStatus.COMPLETED.
3. Confirmar falhas.
4. Implementar bridge e apresentação clara de sucesso parcial.
5. Rodar testes de RunPod/jobs/frontend.

## Task 6: lote retomável e estimativa conservadora

**Files:** rotas de processamento/lote, frontend/js/app.js, testes API/frontend.

1. Adicionar teste que exige manifesto local idempotente, submissão limitada pela capacidade e retomada dos itens pendentes após recarga.
2. Adicionar cenários de estimativa para CPU, perfil robusto e variações.
3. Confirmar falhas.
4. Implementar submissão sequencial retomável sem exceder dois jobs ativos e recálculo por encoder/carga.
5. Rodar testes focados e simular lote com dez itens.

## Task 7: execução auto-hospedada sem API paga

**Files:** backend/core/execution_policy.py, backend/api/routes_process.py, backend/api/routes_runtime.py, backend/config.py, inicialização do executor embutido, compose/.env de referência, tests/test_execution_policy.py, tests/test_execution_routing_api.py, tests/test_local_lifecycle.py.

1. Adicionar testes para o contrato HIDEVIDEO_SELF_HOSTED_PROCESSING=1 + distributed=0 + direct-R2=0, prontidão real e nuvem opcional.
2. Confirmar que o auto atual escolhe nuvem e/ou bloqueia o executor embutido.
3. Implementar seleção do executor embutido e armazenamento local; configuração inválida deve falhar explicitamente.
4. Expor fallback apenas na visão administrativa.
5. Rodar testes de política/worker e smoke test local sem credenciais externas.

## Task 8: presets simples de imagem e filtragem por capacidades

1. Adicionar testes de página comum exigindo apenas Rápido/Forte e ausência de algoritmos/modelos indisponíveis.
2. Confirmar falha nos pontos ainda expostos.
3. Mapear Rápido/Forte para os presets existentes sem mudar a visão administrativa.
4. Derivar disponibilidade comum do catálogo real; modos indisponíveis ficam desabilitados com mensagem simples, nunca aparentam executar.
5. Rodar testes frontend, filtro de página e capacidades.

## Task 9: validação ponta a ponta e acabamento

1. Executar suites completas backend/frontend.
2. Gerar fixtures pequenas de vídeo/áudio e processar HV2, variação e HV7.
3. Validar streams, duração, canais, assinatura robusta e métricas de áudio.
4. Inspecionar visualmente a interface comum e administrativa no layout atual.
5. Atualizar documentação operacional e lista estruturada de recursos prontos/indisponíveis.
6. Executar revisão fresca de toda a branch e corrigir achados importantes com RED→GREEN.

## Interfaces compartilhadas / pre-flight

- Task 1 produz o contrato server-side que Tasks 3, 5, 6 e 7 consomem; campos comuns devem ser normalizados antes de enfileirar.
- Task 2 produz variações sincronizadas que Task 5 classifica como completas/parciais.
- Task 3 produz hv7_lfe_gain_db, consumido pelo pipeline e pelos testes E2E da Task 8.
- Task 4 produz métricas, consumidas pelo resultado e validação da Task 8.
- Task 5 produz progresso/estado, consumido pela estimativa e UI da Task 6.
- Task 7 produz a rota auto-hospedada, consumida pelo smoke test sem credenciais da Task 9.
- Task 8 produz os presets e a disponibilidade simples, consumidos pela inspeção de interface da Task 9.

## Review Focus

- Tentativas de enfraquecer o perfil comum por payload manual.
- Divergência de duração áudio/vídeo e encerramento antecipado de encoder.
- Clipping ou aumento excessivo de loudness.
- Progresso regressivo, forjado ou excessivamente frequente.
- Sucesso completo quando alguma entrega solicitada falhou.
- Dependência implícita de RunPod/R2/API externa.
- Linguagem que prometa não reconhecimento ou inaudibilidade universal.
