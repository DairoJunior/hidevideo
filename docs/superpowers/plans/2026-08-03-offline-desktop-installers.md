# Offline Desktop Installers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Criar primeiro um aplicativo macOS totalmente offline e, depois, uma receita equivalente para Windows, mantendo HV1, HV2, HV3, HV4 e todos os modelos atualmente oferecidos.

**Architecture:** Um launcher desktop inicia a aplicação FastAPI somente em `127.0.0.1`, numa porta livre, e abre a interface existente em uma janela nativa. Código, frontend, ffmpeg e caches dos modelos ficam dentro do pacote; uploads, jobs e logs ficam no diretório de dados do usuário, fora do `.app`/`.exe`.

**Tech Stack:** Python 3.9, FastAPI/Uvicorn, pywebview, PyInstaller, PyTorch, torchvision, Ultralytics, CLIP, Whisper, ffmpeg.

## Global Constraints

- Não alterar o comportamento nem remover opções de HV1, HV2, HV3 ou HV4.
- Incluir os modelos tiny, base e small do Whisper e todos os modelos visuais oferecidos pela interface/configuração atual.
- Não incluir `backend/uploads` nem `backend/jobs` no instalador.
- Manter tudo local; não criar commit, push ou release.
- Construir macOS no macOS e Windows no Windows; PyInstaller não faz cross-compilation.

---

### Task 1: Runtime desktop e diretórios de dados

**Files:**
- Create: `desktop/__init__.py`
- Create: `desktop/paths.py`
- Create: `desktop/server.py`
- Create: `desktop/launcher.py`
- Modify: `backend/config.py`
- Modify: `backend/main.py`
- Test: `tests/test_desktop_runtime.py`

**Interfaces:**
- Produces: `configure_runtime() -> RuntimePaths`, `find_free_port() -> int`, `frontend_root() -> Path`.

- [ ] Escrever testes que exijam dados graváveis fora dos recursos, porta loopback livre e frontend resolvido por variável de ambiente.
- [ ] Rodar os testes e confirmar falha por ausência do pacote `desktop`.
- [ ] Implementar as funções mínimas e o launcher com imports pesados tardios.
- [ ] Rodar os testes e confirmar aprovação sem afetar a suíte existente.

### Task 2: Resolução offline de modelos e ffmpeg

**Files:**
- Create: `backend/core/model_paths.py`
- Modify: `backend/models/model_cache.py`
- Modify: `backend/models/ensemble_registry.py`
- Modify: `backend/audio/asr_attack.py`
- Modify: `backend/core/ffmpeg_path.py`
- Test: `tests/test_offline_resources.py`

**Interfaces:**
- Produces: `model_cache_root()`, `whisper_download_root()`, `clip_download_root()`, `resolve_yolo_weight(name)` e `bundled_ffmpeg()`.

- [ ] Escrever testes com um diretório temporário de recursos offline.
- [ ] Confirmar que falham antes da implementação.
- [ ] Direcionar cada carregador ao recurso empacotado com fallback idêntico ao desenvolvimento atual.
- [ ] Confirmar testes novos e regressão completa.

### Task 3: Inventário e staging reproduzível dos modelos

**Files:**
- Create: `packaging/model_manifest.json`
- Create: `packaging/stage_offline_resources.py`
- Test: `tests/test_model_manifest.py`

**Interfaces:**
- Produces: staging em `build/offline-resources` sem copiar uploads/jobs.

- [ ] Testar que o manifesto contém Whisper tiny/base/small, CLIP, YOLO e torchvision usados pela aplicação.
- [ ] Implementar validação SHA-256 e cópia somente dos arquivos declarados.
- [ ] Baixar apenas o modelo `small` ausente e quaisquer pesos declarados que estejam ausentes.
- [ ] Validar staging completo e ausência de dados pessoais.

### Task 4: Aplicativo macOS offline

**Files:**
- Create: `packaging/requirements-build-macos.txt`
- Create: `packaging/pyinstaller/macos.spec`
- Create: `packaging/build_macos.sh`
- Create: `packaging/create_dmg.sh`

**Interfaces:**
- Produces: `dist/Hide Ads.app` e `dist/Hide Ads Offline.dmg`.

- [ ] Instalar dependências de build isoladas no venv atual.
- [ ] Gerar o `.app` incluindo frontend, ffmpeg e staging de modelos.
- [ ] Validar estrutura com `plutil`, `codesign --verify --deep --strict` quando assinado, e inicialização/healthcheck local.
- [ ] Gerar DMG local; documentar que notarização exige certificado Apple Developer.

### Task 5: Receita Windows x64 e variante 2

**Files:**
- Create: `packaging/pyinstaller/windows.spec`
- Create: `packaging/build_windows.ps1`
- Create: `packaging/README.md`

**Interfaces:**
- Produces: receita para `.exe`/instalador Windows x64 e modo opcional de preparação inicial.

- [ ] Espelhar os mesmos recursos e modelos no spec do Windows.
- [ ] Documentar build e validação numa máquina/runner Windows x64.
- [ ] Adicionar variante 2 somente depois da medição do pacote offline, mantendo o pacote 1 intacto para comparação.

