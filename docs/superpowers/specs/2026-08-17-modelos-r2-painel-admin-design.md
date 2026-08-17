# Modelos privados no R2 e controle administrativo

**Data:** 2026-08-17  
**Status:** aguardando revisão do usuário

## Objetivo

Garantir que a versão web processe vídeos e imagens sem baixar modelos de
terceiros durante uma execução. Todos os pesos obrigatórios devem existir em
um bucket R2 privado, ser sincronizados e verificados no disco local de cada
worker GPU e ser carregados antes que o worker aceite trabalhos.

A mesma entrega completa o controle de acesso administrativo para os seis
módulos existentes: Hide Video 1–4 e Hide Image 1–2. Informações técnicas de
modelos e atualizações permanecem exclusivas para administradores.

## Escopo

1. Exibir Hide Image 1 e Hide Image 2 na criação e edição de usuários.
2. Manter um manifesto canônico e versionado dos modelos necessários.
3. Armazenar cópias privadas e imutáveis desses artefatos no R2.
4. Registrar catálogo, versões, hashes, estado e histórico no PostgreSQL.
5. Sincronizar e validar os modelos quando cada worker inicia.
6. Aquecer e testar os modelos antes de declarar o worker pronto.
7. Exibir saúde e atualizações somente no painel administrativo.
8. Permitir atualização manual e rollback seguro.
9. Impedir downloads externos durante o processamento normal.

Não faz parte desta fase substituir o R2, alterar os algoritmos dos módulos,
executar pesos diretamente do armazenamento remoto ou expor nomes técnicos a
usuários comuns.

## Decisões arquiteturais

### Onde cada informação vive

- **Imagem Docker imutável:** Python, CUDA, PyTorch, FFmpeg e dependências.
- **R2 privado:** pesos e outros artefatos grandes, sob chaves versionadas.
- **PostgreSQL/Supabase:** metadados, versão aprovada, SHA-256, tamanho, estado,
  auditoria e inventário observado dos workers.
- **SSD do worker:** cópia operacional dos pesos usados pela GPU.
- **Repositório Git:** manifesto declarativo sem credenciais nem binários.

Pesos não serão guardados em colunas do PostgreSQL. O R2 oferece API
compatível com S3, incluindo `HeadObject`, `GetObject` e operações
condicionais, adequadas à sincronização. O SHA-256 canônico será calculado e
validado pela aplicação; não dependerá do ETag como prova de integridade,
especialmente para objetos multipart.

### Manifesto canônico

O manifesto atual de 14 modelos será evoluído para incluir, por item:

- identificador estável;
- versão do artefato;
- chave privada no R2;
- destino relativo no cache;
- tamanho exato;
- SHA-256;
- módulos que dependem dele;
- obrigatório ou opcional;
- versão mínima do runtime;
- estado aprovado.

URLs públicas de origem serão usadas apenas pela rotina administrativa de
importação/atualização, nunca pelo processamento. A promoção para produção
exigirá download controlado, verificação, envio ao R2 e registro de auditoria.

### Inicialização do worker

O worker seguirá uma máquina de estados explícita:

`starting -> syncing -> verifying -> warming -> ready`

Falhas produzem `degraded` ou `blocked`. Apenas `ready` poderá reivindicar
jobs. A inicialização:

1. carrega a versão aprovada do manifesto;
2. compara inventário e arquivos locais;
3. baixa do R2 somente itens ausentes ou divergentes;
4. escreve em arquivo temporário no mesmo volume;
5. valida tamanho e SHA-256;
6. move atomicamente para o destino final;
7. carrega os modelos e executa smoke tests sem conteúdo de usuário;
8. publica capacidades e versão do conjunto no PostgreSQL;
9. começa a reivindicar jobs.

Downloads incompletos nunca se tornam ativos. Credenciais R2 permanecem no
ambiente do servidor e terão acesso mínimo ao prefixo privado de modelos.

### Execução e concorrência

A fila permanece assíncrona e durável. Cada GPU executa um job pesado por vez,
mas GPUs distintas podem processar jobs diferentes. O conjunto de modelos
carregado é reutilizado entre jobs quando a política de VRAM permitir. O
orquestrador continuará liberando modelos incompatíveis antes de carregar
outro conjunto para evitar falta de memória.

Nenhum carregador (`YOLO`, `clip.load`, `whisper.load_model` ou
`torchvision weights=DEFAULT`) poderá acessar a internet no caminho de
processamento. Ausência de peso gera falha de prontidão, não fallback nem
download silencioso.

## Banco de dados

Uma migração imperativa adicionará tabelas privadas, acessadas somente pelo
backend:

### `model_artifacts`

- `id` UUID;
- `model_key` texto;
- `version` texto;
- `r2_key` texto único;
- `sha256` texto;
- `size_bytes` bigint;
- `runtime_constraint` texto;
- `required` booleano;
- `status` (`candidate`, `approved`, `retired`, `rejected`);
- timestamps e identidade do administrador que promoveu a versão.

Unicidade em `(model_key, version)` e índices parciais para versões aprovadas.

### `model_releases`

Representa um conjunto coerente de artefatos. Somente uma release pode estar
ativa por ambiente. A troca será transacional e manterá a release anterior
para rollback.

### `worker_model_inventory`

Registra por worker e artefato: versão, hash observado, estado, mensagem
técnica delimitada, verificação e último heartbeat. Índices atenderão as
consultas do painel por worker e por release.

### `model_update_events`

Histórico append-only de descoberta, importação, validação, promoção, falha e
rollback. Não armazenará tokens, URLs assinadas ou credenciais.

As tabelas ficam no schema privado já usado pela aplicação. Não serão
concedidas ao Data API público; toda autorização continuará no backend.

## Painel administrativo

### Permissões de módulos

O formulário “Criar usuário” e o editor de módulos terão dois grupos:

- **Vídeo:** Hide Video 1, 2, 3 e 4;
- **Imagem:** Hide Image 1 e 2.

IDs enviados à API permanecem os canônicos já aceitos pelo backend. Usuários
existentes conservam suas permissões. Administradores continuam recebendo os
seis módulos independentemente da lista armazenada.

### Saúde e atualizações de modelos

Nova seção “Modelos e workers” mostrará somente para administradores:

- release ativa e release disponível;
- estado de cada worker;
- quantidade de artefatos verificados;
- tamanho do cache e última validação;
- aviso de atualização disponível;
- botões “Validar atualização”, “Promover” e “Reverter”.

O painel não exibirá credenciais, URLs assinadas, caminhos internos completos
ou stack traces. Ações mutáveis exigirão sessão administrativa, 2FA ativo,
CSRF e confirmação explícita. Cada ação será auditada.

Usuários comuns continuarão vendo apenas etapas genéricas em português e não
receberão a existência de uma atualização por API ou HTML.

## Descoberta e promoção de atualizações

Atualizações não serão instaladas automaticamente. Uma rotina administrativa
consulta fontes oficiais permitidas e registra apenas um candidato. O fluxo é:

1. administrador vê a notificação;
2. sistema importa o candidato para um prefixo de quarentena no R2;
3. valida hash, tamanho, formato e licença;
4. uma GPU canário sincroniza e executa smoke tests;
5. administrador promove manualmente a release;
6. workers atualizam gradualmente;
7. falha de saúde reativa a release anterior.

“Mais novo” não significa automaticamente “melhor”. A notificação informará
que existe uma versão candidata; a aprovação depende de compatibilidade,
segurança e testes comparativos.

## APIs administrativas

Todas as rotas abaixo exigirão administrador e não serão cacheáveis:

- `GET /api/admin/model-releases`
- `GET /api/admin/model-workers`
- `POST /api/admin/model-releases/{id}/validate`
- `POST /api/admin/model-releases/{id}/promote`
- `POST /api/admin/model-releases/{id}/rollback`

As operações longas retornam um identificador de operação e progresso, sem
manter a requisição HTTP aberta.

## Segurança e falhas

- Bucket e prefixo de modelos privados.
- Credencial distinta da usada para mídia de usuários sempre que possível.
- Privilégio mínimo: workers leem modelos; processo de promoção escreve.
- SHA-256 e tamanho validados antes da ativação.
- Escrita temporária e renomeação atômica.
- Limites de tamanho, tempo e número de artefatos.
- Manifesto e release assinados logicamente pelo backend e auditados.
- Sem desserialização de formatos arbitrários enviados por usuários.
- Preferência por formatos `weights_only`/seguros; arquivos legados passam por
  validação isolada antes da promoção.
- Sem fallback silencioso para modelos genéricos.
- Worker sem conjunto completo não reivindica jobs.
- Rollback preserva arquivos da release anterior até a nova ficar saudável.

## Observabilidade

Métricas mínimas:

- duração de sincronização por worker;
- bytes transferidos e cache hits;
- falhas de hash, carga e smoke test;
- tempo de aquecimento;
- workers por estado e release;
- jobs aguardando worker compatível;
- falta de VRAM/RAM e reinicializações.

Logs técnicos ficam disponíveis somente ao administrador e à operação, com
redação de segredos. Alertas serão emitidos para worker bloqueado, release
divergente, integridade inválida e atualização candidata.

## Testes e critérios de aceite

### Testes automatizados

- TDD para os seis módulos no painel e nas APIs de usuário.
- Migração, constraints, índices e rollback.
- Manifesto inválido, hash incorreto, download interrompido e cache íntegro.
- Worker não reivindica job antes de `ready`.
- Worker reutiliza cache válido sem download.
- Ausência de modelo não aciona rede pública.
- Autorização das APIs administrativas e ocultação para usuários comuns.
- Promoção concorrente, idempotência e rollback.

### Testes de integração

- Subir worker com cache vazio e sincronizar somente do R2.
- Reiniciar worker e confirmar zero downloads.
- Corromper uma cópia local e confirmar reparo pelo R2.
- Bloquear R2 e confirmar worker `blocked`, sem perder jobs.
- Promover release em canário, processar vídeo e imagem de referência e
  comparar resultados mínimos esperados.
- Executar duas GPUs com a mesma release e jobs distintos.

### Aceite

- Os seis módulos aparecem e persistem corretamente no painel administrativo.
- Todos os artefatos obrigatórios possuem cópia validada no R2.
- Nenhum processamento acessa fontes públicas de modelos.
- GPU só recebe jobs depois de sincronização, verificação e aquecimento.
- Atualizações são notificadas somente a administradores e exigem promoção
  manual.
- Falha na nova release produz rollback sem interromper jobs já concluídos.

## Implantação gradual

1. Adicionar permissões de imagem e seus testes.
2. Criar catálogo/migração e importar o manifesto atual.
3. Enviar artefatos atuais ao prefixo privado do R2 e verificar hashes.
4. Implementar sincronizador e prontidão sem ainda bloquear o worker.
5. Ativar o bloqueio de prontidão em uma GPU canário.
6. Adicionar painel e APIs administrativas.
7. Desabilitar downloads externos no processamento.
8. Promover a release inicial e validar vídeo/imagem reais.
9. Expandir para as demais GPUs e habilitar rollback automatizado.

Cada etapa terá feature flag e retorno seguro à configuração anterior. A
aplicação continuará aceitando jobs somente quando existir ao menos um worker
saudável e compatível.

## Referências verificadas

- Cloudflare R2 S3 API compatibility:
  https://developers.cloudflare.com/r2/api/s3/api/
- Cloudflare R2 upload objects:
  https://developers.cloudflare.com/r2/objects/upload-objects/
- Supabase security and Data API guidance:
  https://supabase.com/docs/guides/api/securing-your-api

