# Isolamento completo do ambiente local

## Objetivo

Permitir que a aplicação local e a aplicação publicada em `hidevideo.pro`
operem de forma independente. Testes, reinícios, usuários, uploads, resultados,
fila, sessões e falhas do ambiente local não podem alterar nem depender do
ambiente de produção.

## Decisão arquitetural

O ambiente local será uma pilha autocontida de desenvolvimento, iniciada por
Docker Compose e acessível somente em `127.0.0.1:8000`. Ele terá:

- PostgreSQL local, sem porta pública;
- armazenamento de objetos local compatível com S3, sem usar Cloudflare R2;
- volumes locais separados para uploads, resultados e modelos;
- fila e histórico armazenados no PostgreSQL local;
- usuários, administrador, sessões e chaves de autenticação exclusivamente
  locais;
- processamento local, sem reivindicar jobs do worker de produção.

Produção continuará usando Supabase/PostgreSQL, Cloudflare R2, Cloudflare
Tunnel e o worker GPU remoto. O deploy de produção não será alterado por esta
entrega.

## Limites de confiança

O perfil local deve falhar antes de iniciar quando detectar qualquer referência
a recursos de produção. A validação bloqueará:

- host de banco remoto ou URL do Supabase;
- endpoint `r2.cloudflarestorage.com`;
- bucket de produção conhecido;
- `PUBLIC_BASE_URL` fora de localhost;
- cookies seguros/domínio de produção incompatíveis com HTTP local;
- modo de workers distribuídos ou upload direto ao R2.

O Compose local fornecerá valores locais explícitos e não reutilizará arquivos
de segredos de produção. Segredos locais serão gerados uma vez por um script,
armazenados em arquivo ignorado pelo Git e terão permissões restritas.

## Componentes

### Perfil Compose local

Um arquivo de orquestração dedicado iniciará `db`, `object-store` e `web`. As
portas do PostgreSQL e do armazenamento não serão publicadas na rede; somente a
interface web será vinculada ao loopback. Volumes nomeados persistirão dados
entre reinícios locais.

### Guardião de ambiente

Um módulo pequeno e testável validará o perfil `HIDEVIDEO_ENVIRONMENT=local`
antes da criação da aplicação e antes do worker começar. Mensagens de erro
indicarão apenas a variável incompatível, nunca seu valor ou credencial.

### Inicialização local

Um script idempotente criará o arquivo de ambiente local, subirá as
dependências, aplicará migrações e exibirá somente a URL local. O script não
importará `users.json`, não acessará Supabase/R2 e não sobrescreverá dados já
existentes.

### Armazenamento e modelos

Uploads e resultados usarão o armazenamento local compatível com S3. Os pesos
dos modelos usarão um volume local persistente. Depois de abastecido, o cache de
modelos permitirá processamento sem depender da disponibilidade da produção.
Nenhum artefato ou credencial de produção será copiado automaticamente.

## Fluxo de dados local

1. O navegador envia a mídia para `127.0.0.1:8000`.
2. A API grava objeto no armazenamento local e metadados no PostgreSQL local.
3. O motor local processa o job usando volumes e modelos locais.
4. O resultado volta ao armazenamento local e recebe um download local.
5. Limpeza e retenção atuam somente nos volumes locais.

## Falhas e recuperação

- Banco ou armazenamento local indisponível: a aplicação local fica não pronta,
  sem fallback para produção.
- Modelo local ausente: o job falha com diagnóstico local; não baixa
  silenciosamente de fontes externas nem acessa o R2 de produção.
- Reinício: volumes preservam banco, objetos e modelos locais.
- Arquivo de ambiente ausente: o bootstrap orienta a criação; a aplicação não
  tenta descobrir credenciais de produção.

## Testes e critérios de aceite

- o perfil local rejeita URL de Supabase, R2 e domínio público;
- o Compose publica apenas `127.0.0.1:8000`;
- banco e armazenamento local ficam saudáveis antes da API;
- local inicia sem acesso às credenciais ou serviços de produção;
- usuários, uploads e jobs criados localmente permanecem apenas no banco e nos
  volumes locais;
- reiniciar o local não reinicia nem modifica os serviços web de produção;
- toda a suíte existente permanece verde;
- a saúde pública de `hidevideo.pro` permanece verde após o trabalho.

## Fora de escopo

- migração ou sincronização automática de dados entre local e produção;
- cópia de usuários de produção para o local;
- alteração do deploy, banco, R2 ou worker GPU de produção;
- alta disponibilidade do ambiente local.
