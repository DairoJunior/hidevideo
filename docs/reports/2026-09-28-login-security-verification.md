# Verificação de login e proteção anti-bot — 2026-09-28

## Resultado

- Suíte completa: `478 passed, 5 warnings`.
- Testes direcionados de autenticação/admin: `9 passed`.
- Testes Turnstile: `6 passed`.
- Testes da tela de login: `4 passed`.

## Limites HTTP observados

| Endpoint | Resultado |
| --- | --- |
| `http://127.0.0.1:8000/login` | 200 |
| `http://127.0.0.1:8000/` sem sessão | 302 para `/login` |
| `http://127.0.0.1:8000/admin` sem sessão | 302 para `/login` |
| `https://app.hidevideo.win/login` | 200 |
| `https://app.hidevideo.win/health/ready` | 200 |

## Configuração

- Turnstile ficou configurável por `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` e `TURNSTILE_REQUIRED`.
- O modo local continua funcional com `TURNSTILE_REQUIRED=0`.
- Nenhuma chave, senha, cookie ou token foi registrada neste relatório.

## Observações

Os cinco avisos são avisos de compatibilidade do runtime (LibreSSL/urllib3 e APIs de ciclo de vida do FastAPI); não houve falha de teste.

## Revisão final

- CSP atualizado para permitir somente os endpoints necessários do Turnstile.
- O segundo passo TOTP renova o token Turnstile de uso único antes de enviar o código.
- Contas desativadas usam a mesma resposta genérica de credenciais inválidas.
- Mensagens longas de erro quebram em telas estreitas.
