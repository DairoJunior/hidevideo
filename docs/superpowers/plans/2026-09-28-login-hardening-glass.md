# Login seguro e tela glass Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar uma tela de login glass responsiva com proteção anti-bot e preservar a separação server-side entre ferramenta e painel administrativo.

**Architecture:** O endpoint existente `/api/auth/login` receberá um token Turnstile opcional/configurável e continuará aplicando rate limit, senha constante e TOTP. A página `/login` será atualizada apenas no visual e no envio do token; `/`, `/admin` e APIs administrativas permanecerão protegidos pelas dependências existentes.

**Tech Stack:** FastAPI, Pydantic, HTML/CSS/JavaScript vanilla, pytest, Cloudflare Turnstile Siteverify.

**Spec:** `docs/superpowers/specs/2026-09-28-login-hardening-glass-design.md`

## Global Constraints

- O painel `/admin` exige sessão autenticada e `role=admin` no backend.
- Cookies de sessão permanecem `HttpOnly`, `Secure` e `SameSite=Strict` em produção.
- O segredo Turnstile nunca pode ser enviado ao navegador ou registrado em logs.
- Usuários comuns não recebem HTML administrativo nem detalhes técnicos de admin.
- O login local deve continuar funcionando quando Turnstile não estiver configurado.

## Review Focus

- Token Turnstile ausente, inválido ou serviço indisponível: falha genérica e sem criação de sessão.
- Login de usuário inexistente: mesmo status/mensagem do login com senha incorreta.
- Usuário comum acessando `/admin` ou APIs administrativas: redirecionamento/403 sem conteúdo admin.
- Tela estreita e erro longo: texto deve quebrar sem vazamento horizontal.
- Usuário com TOTP habilitado: primeira resposta pede código e nunca cria cookie antes da validação.

### Task 1: Contrato anti-bot no backend

**Files:**
- Create: `backend/auth/turnstile.py`
- Modify: `backend/api/routes_auth.py:40-155`
- Modify: `backend/config.py` (configuração pública/privada do Turnstile)
- Test: `tests/test_auth_turnstile.py`

**Interfaces:**
- Produces `verify_turnstile_token(token: str, remote_ip: str | None) -> bool`.
- `LoginRequest` recebe `turnstile_token: str | None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_login_rejects_invalid_turnstile_token_when_required(client, monkeypatch):
    monkeypatch.setenv("TURNSTILE_REQUIRED", "1")
    monkeypatch.setattr("backend.auth.turnstile.verify_turnstile_token", lambda *args: False)
    response = client.post("/api/auth/login", json={"username": "user@example.com", "password": "secret", "turnstile_token": "bad"})
    assert response.status_code == 403
    assert response.json()["detail"] == "Não foi possível validar a verificação."

def test_login_keeps_local_mode_without_turnstile(client, monkeypatch):
    monkeypatch.delenv("TURNSTILE_REQUIRED", raising=False)
    response = client.post("/api/auth/login", json={"username": "admin@example.com", "password": "valid"})
    assert response.status_code in {200, 401}
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_auth_turnstile.py -q`

Expected: FAIL because the module, request field, and enforcement do not yet exist.

- [ ] **Step 3: Implement the minimal verifier**

Use a short-timeout POST to `https://challenges.cloudflare.com/turnstile/v0/siteverify` only when `TURNSTILE_SECRET_KEY` and a token are present. Return `False` on timeout, non-2xx response, malformed JSON, or `success=false`; never log the secret or token. Enforce it only when `TURNSTILE_REQUIRED=1`.

- [ ] **Step 4: Run tests to verify pass**

Run: `pytest tests/test_auth_turnstile.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/auth/turnstile.py backend/api/routes_auth.py backend/config.py tests/test_auth_turnstile.py
git commit -m "feat: add configurable turnstile login verification"
```

### Task 2: Glass login interface and token submission

**Files:**
- Modify: `frontend/login.html`
- Test: `tests/test_login_frontend.py`

**Interfaces:**
- Reads `window.__TURNSTILE_SITE_KEY` rendered by the backend or an empty value in local mode.
- Sends `turnstile_token` in the existing `/api/auth/login` JSON body.

- [ ] **Step 1: Write the failing tests**

```python
def test_login_contains_glass_layout_and_turnstile_hook():
    html = Path("frontend/login.html").read_text()
    assert "backdrop-filter" in html
    assert "turnstile_token" in html
    assert "autocomplete=\"username\"" in html

def test_login_does_not_contain_admin_navigation():
    html = Path("frontend/login.html").read_text()
    assert "/admin" not in html
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_login_frontend.py -q`

Expected: FAIL on the missing glass and Turnstile hooks.

- [ ] **Step 3: Implement the minimal UI change**

Keep the existing fields, TOTP step, error behavior, and redirect. Add a responsive glass card, focus-visible styles, reduced-motion fallback, and a Turnstile callback that stores only the short-lived token in memory. If no site key is present, omit the widget and send no token.

- [ ] **Step 4: Run tests to verify pass**

Run: `pytest tests/test_login_frontend.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/login.html tests/test_login_frontend.py
git commit -m "feat: refresh login with glass interface"
```

### Task 3: Production configuration and authorization regression tests

**Files:**
- Modify: `.env.local.example`
- Modify: `docker-compose.yml`
- Test: `tests/test_auth_boundaries.py`

**Interfaces:**
- Adds `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY`, and `TURNSTILE_REQUIRED` environment variables.

- [ ] **Step 1: Write the failing tests**

```python
def test_non_admin_cannot_receive_admin_page(client, user_cookie):
    response = client.get("/admin", cookies=user_cookie, follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/"

def test_admin_api_rejects_regular_user(client, user_cookie):
    response = client.get("/api/auth/users", cookies=user_cookie)
    assert response.status_code == 403
```

- [ ] **Step 2: Run tests to verify failure or baseline**

Run: `pytest tests/test_auth_boundaries.py -q`

Expected: PASS if the existing boundary is intact; record this as the regression baseline before changing configuration.

- [ ] **Step 3: Add documented production variables**

Add empty local defaults and production compose passthrough. Do not add real keys to the repository. Keep `TURNSTILE_REQUIRED=0` for local development and set it to `1` only after the production site key and secret are configured.

- [ ] **Step 4: Run the full relevant suite**

Run: `pytest tests/test_frontend_boundaries.py tests/test_auth_boundaries.py tests/test_security_hardening.py tests/test_postgres_auth_repositories.py -q`

Expected: PASS with no secrets in output.

- [ ] **Step 5: Commit**

```bash
git add .env.local.example docker-compose.yml tests/test_auth_boundaries.py
git commit -m "test: lock down login and admin boundaries"
```

### Task 4: Local/public verification and deployment checklist

**Files:**
- Create: `docs/reports/2026-09-28-login-security-verification.md`

- [ ] **Step 1: Run the full test command**

Run: `pytest -q`

Expected: all existing tests and the new authentication/UI tests pass; any unrelated pre-existing failure must be listed explicitly.

- [ ] **Step 2: Verify local HTTP boundaries**

Check that `/login` returns 200, unauthenticated `/` redirects to `/login`, unauthenticated `/admin` redirects to `/login`, and authenticated non-admin `/admin` redirects to `/`.

- [ ] **Step 3: Verify public HTTPS boundaries**

After configuring the production Turnstile keys on the GPU instance, check `https://app.hidevideo.win/login` returns 200 and repeat the redirect checks without printing cookies or secrets.

- [ ] **Step 4: Record evidence**

Write status codes, test command, commit IDs, and configuration state without including credentials or Turnstile tokens.

- [ ] **Step 5: Commit**

```bash
git add docs/reports/2026-09-28-login-security-verification.md
git commit -m "docs: record login security verification"
```
