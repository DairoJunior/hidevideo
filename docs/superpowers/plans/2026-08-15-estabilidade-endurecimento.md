# Estabilidade e Endurecimento Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tornar o HideVideo reproduzível, estável, observável e seguro em local, Docker, Windows e GPU, com promoção baseada em evidências.

**Architecture:** Uma fonte central gera locks específicos por plataforma; CI bloqueia dependências vulneráveis e builds não reproduzíveis. Upload direto R2, PostgreSQL e workers com lease permanecem a arquitetura operacional, recebendo testes de integração, métricas e critérios de rollback.

**Tech Stack:** Python 3.12, FastAPI, PostgreSQL/Supabase, Cloudflare R2/S3, PyTorch/CUDA, Docker Compose, pytest, pip-tools, pip-audit, Dependabot e GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-08-15-estabilidade-endurecimento-design.md`

## Global Constraints

- Preservar a exclusão local de `docs/HV4_Relatorio_Tecnico.pdf`.
- Não atualizar produção antes de testes com CPU, GPU e mídia real.
- Não armazenar credenciais, URLs assinadas completas ou vídeos no Git.
- Não carregar arquivos de mídia completos em RAM.
- Limites funcionais: até 20 vídeos, 300 MB e 2 minutos por vídeo.
- Retenção padrão de arquivos: um dia.
- Vulnerabilidade crítica ou alta aplicável bloqueia a entrega.

---

### Task 1: Baseline verificável

**Files:**
- Create: `scripts/verify_baseline.py`
- Create: `tests/test_dependency_contract.py`
- Create: `artifacts/.gitkeep`
- Modify: `.gitignore`

**Interfaces:**
- Produces: `python scripts/verify_baseline.py --json <path>` com versões, plataforma e resultados, sem segredos.

- [ ] **Step 1: Escrever testes que exijam Python suportado, manifests sem referências Git mutáveis e um único contrato de instalação.**
- [ ] **Step 2: Executar `python -m pytest tests/test_dependency_contract.py -v` e confirmar falhas para Python do Docker, CLIP mutável e manifests divergentes.**
- [ ] **Step 3: Implementar `verify_baseline.py` para coletar `python --version`, FFmpeg, Torch/CUDA, GPU, revisão Git e duração da suíte; redigir valores sensíveis por nome.**
- [ ] **Step 4: Executar o baseline local e salvar apenas o modelo vazio em Git; resultados reais ficam ignorados em `artifacts/baseline/`.**
- [ ] **Step 5: Executar `python -m pytest -q` e registrar quantidade e duração dos testes antes das alterações.**
- [ ] **Step 6: Commitar somente os arquivos desta tarefa com `test: establish stability baseline`.**

### Task 2: Fonte única e locks por ambiente

**Files:**
- Create: `requirements/base.in`
- Create: `requirements/server.in`
- Create: `requirements/worker-cuda.in`
- Create: `requirements/dev.in`
- Create: `requirements/desktop.in`
- Create: `requirements/locks/README.md`
- Modify: `requirements.txt`
- Modify: `backend/requirements.txt`
- Modify: `packaging/requirements-build-macos.txt`
- Modify: `scripts/setup.sh`
- Test: `tests/test_dependency_contract.py`

**Interfaces:**
- Produces: locks completos consumidos por Docker, setup local e empacotamento.

- [ ] **Step 1: Ampliar o teste para rejeitar versões abertas, pacotes duplicados e instalação direta de branches Git.**
- [ ] **Step 2: Executar o teste e confirmar que falha em `ftfy`, `regex`, `numpy>=`, `Pillow>=` e CLIP.**
- [ ] **Step 3: Extrair dependências comuns para `base.in` e manter somente diferenças legítimas nos overlays.**
- [ ] **Step 4: Fixar CLIP por SHA completo auditado; produzir wheel e registrar SHA-256 quando o licenciamento permitir distribuição interna.**
- [ ] **Step 5: Gerar locks com `pip-compile --generate-hashes`, usando Python 3.12 para cada plataforma suportada.**
- [ ] **Step 6: Alterar `setup.sh` para instalar o lock correspondente com `pip install --require-hashes -r ...`, sem atualizar pip implicitamente.**
- [ ] **Step 7: Executar testes de contrato e uma instalação limpa em venv temporário.**
- [ ] **Step 8: Commitar com `build: make Python dependencies reproducible`.**

### Task 3: Migração segura de Python e Torch/CUDA

**Files:**
- Create: `docs/operations/runtime-compatibility.md`
- Create: `tests/test_runtime_compatibility.py`
- Modify: `Dockerfile`
- Modify: `docker-compose.yml`
- Modify: `requirements/worker-cuda.in`

**Interfaces:**
- Produces: matriz aceita `{python, torch, torchvision, cuda, driver}` e imagem de worker identificada por digest.

- [ ] **Step 1: Escrever testes que rejeitem Python abaixo de 3.12 e pares Torch/Torchvision fora da matriz aprovada.**
- [ ] **Step 2: Confirmar que o teste falha com `python:3.9-slim` e Torch 2.8.0.**
- [ ] **Step 3: Selecionar a combinação oficial mais recente que elimine vulnerabilidades conhecidas aplicáveis e seja suportada pelo driver do staging GPU.**
- [ ] **Step 4: Atualizar juntos Python, Torch, Torchvision e imagem CUDA; fixar imagens Docker por digest.**
- [ ] **Step 5: Construir imagens CPU e GPU sem cache e executar importação de FastAPI, OpenCV, Torch, CLIP, Whisper e Ultralytics.**
- [ ] **Step 6: Rodar testes HV focados: `python -m pytest tests/test_hv4_orchestrator.py tests/test_hv4_asr_attack.py tests/test_model_bootstrap.py tests/test_model_manifest.py -v`.**
- [ ] **Step 7: Rodar `pip-audit` contra cada lock e registrar o relatório; não aceitar vulnerabilidade crítica/alta aplicável.**
- [ ] **Step 8: Commitar com `build: align Python and GPU runtime matrix`.**

### Task 4: CI de segurança da cadeia de fornecimento

**Files:**
- Create: `.github/workflows/ci.yml`
- Create: `.github/workflows/dependency-audit.yml`
- Create: `.github/dependabot.yml`
- Create: `scripts/audit_dependencies.sh`
- Test: `tests/test_security_hardening.py`

**Interfaces:**
- Produces: checks obrigatórios `tests`, `dependency-audit`, `secret-scan` e `docker-build`.

- [ ] **Step 1: Adicionar testes que verifiquem presença, periodicidade e política de falha dos workflows.**
- [ ] **Step 2: Confirmar falha antes da criação dos workflows.**
- [ ] **Step 3: Configurar CI para instalar somente por lock/hash, executar pytest, pip-audit e build Docker.**
- [ ] **Step 4: Configurar Dependabot semanal para pip, Docker e GitHub Actions, agrupando apenas atualizações compatíveis.**
- [ ] **Step 5: Gerar SBOM CycloneDX para as imagens e manter o artefato no workflow, não no repositório.**
- [ ] **Step 6: Executar os scripts localmente e validar que uma dependência vulnerável sintética faz o job falhar.**
- [ ] **Step 7: Commitar com `ci: enforce dependency and supply-chain security`.**

### Task 5: Upload R2 resiliente e sem passagem pela API

**Files:**
- Modify: `backend/storage/multipart_upload.py`
- Modify: `backend/storage/object_store.py`
- Modify: `frontend/static/js/app.js`
- Modify: `tests/test_multipart_upload_service.py`
- Modify: `tests/test_multipart_upload_frontend.js`
- Modify: `tests/test_multipart_cleanup.py`

**Interfaces:**
- Consumes: URLs assinadas temporárias geradas pelo backend.
- Produces: upload paralelo retomável, finalização idempotente e limpeza de uploads abandonados.

- [ ] **Step 1: Escrever testes para retry com backoff, retomada, limite de paralelismo, finalização repetida e remoção após F5.**
- [ ] **Step 2: Confirmar falhas específicas antes das mudanças.**
- [ ] **Step 3: Implementar partes de 16–32 MiB e paralelismo inicial 4, adaptável sem exceder 8 requisições por arquivo.**
- [ ] **Step 4: Garantir que o backend receba apenas metadados/ETags e valide tamanho, duração, MIME e propriedade após complete.**
- [ ] **Step 5: Garantir que remover aborte multipart, exclua objeto R2 e marque o registro como deletado de forma idempotente.**
- [ ] **Step 6: Executar todos os testes `multipart`, `resumable`, `upload_delete` e `r2_media_flow`.**
- [ ] **Step 7: Testar manualmente interrupção e retomada com arquivo de 300 MB em staging.**
- [ ] **Step 8: Commitar com `perf: harden direct multipart uploads`.**

### Task 6: Fila distribuída e proteção de recursos GPU

**Files:**
- Modify: `backend/workers/lease.py`
- Modify: `backend/workers/runner.py`
- Modify: `backend/workers/workspace.py`
- Modify: `backend/config.py`
- Modify: `tests/test_worker_leases.py`
- Modify: `tests/test_worker_runner.py`
- Modify: `tests/test_worker_health.py`

**Interfaces:**
- Produces: workers idempotentes que competem pela mesma fila PostgreSQL e anunciam capacidade/saúde.

- [ ] **Step 1: Escrever testes para dois workers, lease renovado, recuperação após morte, limite de concorrência e limpeza em sucesso/erro.**
- [ ] **Step 2: Confirmar que os casos novos falham sem as proteções.**
- [ ] **Step 3: Implementar heartbeat e renovação com jitter, fencing token e transições idempotentes.**
- [ ] **Step 4: Limitar jobs simultâneos por VRAM e aplicar timeout/cancelamento cooperativo.**
- [ ] **Step 5: Processar sempre por arquivos/streams; liberar tensores, subprocessos FFmpeg e diretórios temporários no `finally`.**
- [ ] **Step 6: Executar testes de workers e simular encerramento forçado de um worker durante um job.**
- [ ] **Step 7: Commitar com `feat: harden distributed GPU workers`.**

### Task 7: Observabilidade, privacidade e manutenção controlada

**Files:**
- Create: `backend/observability.py`
- Modify: `backend/main.py`
- Modify: `backend/workers/runner.py`
- Modify: `tests/test_security_hardening.py`
- Modify: `tests/test_database_maintenance.py`
- Create: `tests/test_observability.py`

**Interfaces:**
- Produces: logs estruturados e métricas com `request_id`, `upload_id` e `job_id`, sem valores secretos.

- [ ] **Step 1: Escrever testes de redação para Authorization, cookies, chaves R2, URL assinada, DSN e nomes internos de modelos.**
- [ ] **Step 2: Confirmar as falhas antes de implementar o filtro.**
- [ ] **Step 3: Implementar logger estruturado, filtro central de segredos e mensagens públicas genéricas.**
- [ ] **Step 4: Separar `/health/live` de `/health/ready`; readiness valida banco/migração e configuração dos serviços necessários.**
- [ ] **Step 5: Registrar latência de upload, fila, processamento, RAM/VRAM, retries e limpeza sem registrar conteúdo do usuário.**
- [ ] **Step 6: Executar testes e provocar indisponibilidade de banco, R2 e GPU para validar degradação e mensagem de manutenção.**
- [ ] **Step 7: Commitar com `feat: add secure operational observability`.**

### Task 8: Aceitação com mídia real e carga de 30 usuários

**Files:**
- Modify: `scripts/real_media_acceptance.py`
- Modify: `scripts/load_test_30_users.py`
- Create: `docs/operations/acceptance-runbook.md`
- Create: `tests/test_real_media_acceptance.py`
- Modify: `tests/test_load_test_harness.py`

**Interfaces:**
- Produces: relatório JSON/PDF por execução e diretório de resultados ignorado pelo Git.

- [ ] **Step 1: Escrever testes para matriz por HV, configuração, CPU/GPU e geração de relatório sem incluir mídia no Git.**
- [ ] **Step 2: Confirmar falhas antes de ampliar os scripts.**
- [ ] **Step 3: Processar o mesmo vídeo de referência em cada módulo e combinação aprovada, registrando tempo, memória, VRAM, tamanho e checksum.**
- [ ] **Step 4: Validar reprodução, duração, codecs, áudio, metadados e ausência de truncamento em cada resultado.**
- [ ] **Step 5: Executar carga de 30 usuários em três cenários: uploads simultâneos, jobs simultâneos e fluxo completo.**
- [ ] **Step 6: Definir o baseline aprovado a partir das medições; qualquer regressão superior a 15% exige revisão antes da promoção.**
- [ ] **Step 7: Commitar com `test: add production acceptance gates`.**

### Task 9: Auditoria final, canário e rollback

**Files:**
- Create: `docs/operations/deployment-runbook.md`
- Create: `docs/operations/rollback-runbook.md`
- Modify: `docker-compose.yml`
- Modify: `README.md`

**Interfaces:**
- Produces: procedimento repetível de implantação e restauração para a última imagem aprovada.

- [ ] **Step 1: Executar suíte completa, auditoria de dependências, secret scan, SBOM e build limpo.**
- [ ] **Step 2: Fazer backup lógico do banco e confirmar restauração em ambiente isolado.**
- [ ] **Step 3: Implantar a nova imagem como canário com um worker e tráfego administrativo de teste.**
- [ ] **Step 4: Executar smoke tests de login, upload, remoção, todos os HV, download e retenção.**
- [ ] **Step 5: Simular rollback para a imagem anterior e confirmar compatibilidade das migrações.**
- [ ] **Step 6: Promover gradualmente os demais workers somente se métricas e logs permanecerem dentro do baseline.**
- [ ] **Step 7: Atualizar a arquitetura e registrar versões/digests efetivamente promovidos.**
- [ ] **Step 8: Commitar com `docs: finalize hardened production runbooks`.**

## Ordem de execução e gates

1. Tasks 1–4 formam o gate de build seguro.
2. Tasks 5–7 formam o gate operacional.
3. Task 8 forma o gate de desempenho e qualidade.
4. Task 9 é o único caminho autorizado para produção.

Nenhum gate posterior compensa falha anterior. Se uma atualização segura de Torch não for compatível com os módulos, a versão vulnerável não deve ser promovida; o sistema permanece na imagem anterior enquanto a incompatibilidade é corrigida ou a superfície vulnerável é removida.
