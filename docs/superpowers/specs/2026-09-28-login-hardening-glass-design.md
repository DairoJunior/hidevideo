# Login seguro e tela glass — especificação

## Objetivo

Manter as telas pública, da ferramenta e administrativa separadas, melhorar a tela de login sem alterar o fluxo existente e reduzir acessos automatizados e tentativas de força bruta.

## Escopo aprovado

- Tela `/login` com visual glassmorphism responsivo, acessível e sem exibir conteúdo administrativo.
- Login usando e-mail/usuário e senha, preservando o endpoint atual.
- Cloudflare Turnstile no envio do login, validado no backend quando configurado.
- Rate limit existente mantido e reforçado com resposta genérica para falhas.
- TOTP continua disponível e obrigatório sempre que habilitado; será recomendado para administradores.
- `/` continua exigindo sessão autenticada.
- `/admin` continua exigindo sessão autenticada e `role=admin` no backend.
- APIs administrativas continuam protegidas por `require_admin`.
- Contas comuns permanecem criadas por convite administrativo; confirmação de e-mail será preparada como etapa opcional, sem cadastro público aberto.

## Decisões de segurança

- Cookies de sessão permanecem `HttpOnly`, `Secure` e `SameSite=Strict` em produção.
- O segredo Turnstile fica somente no ambiente do servidor; a chave pública pode ser entregue ao front.
- Falha ou ausência de configuração do Turnstile não derruba o login local, mas o modo de produção poderá exigir a configuração por política.
- Nenhum detalhe de existência de conta será retornado em erro de login.

## Validação

- Testes de contrato para login, Turnstile, rate limit e autorização administrativa.
- Teste visual/estrutural garantindo que o admin não aparece no HTML de usuário comum.
- Verificação manual local e no domínio público após o deploy.
