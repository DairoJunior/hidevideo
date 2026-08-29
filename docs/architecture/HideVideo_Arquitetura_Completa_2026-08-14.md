# HideVideo.pro — Arquitetura Completa do Sistema

> **Nota histórica — este documento descreve a arquitetura anterior ao rebuild.**
> Ele continua valendo como registro do que o sistema era em 14 de agosto de 2026, e não
> deve ser lido como descrição do repositório atual. **O documento de arquitetura vigente é
> `docs/architecture/architecture-of-record.md` (v2.0), que substitui este.** O plano e o
> registro de progresso estão em `docs/plans/rebuild-spa-go-beam.md`, e os desenhos em
> `docs/architecture/phase0-queue-and-dispatch.html` (onde vive a fila, quem escreve estado
> de job e qual stack atende cada rota).
>
> O que mais mudou desde então:
>
> - **A API de controle não é mais o FastAPI.** O plano de controle está em `go/` e já
>   atende `/api/auth/*`, `/api/multipart/*`, `/api/process`, `/api/status/{id}`,
>   `/api/results/{id}`, o progresso por SSE e WebSocket, `/api/stream/{id}`,
>   `/api/export/{id}` (exceto a exportação redimensionada), `/api/runtime/*`,
>   `/api/config-schema`, `/api/admin/*` e `/health/*`. O `backend/` guarda o que ainda
>   não migrou: o upload em blocos, a exportação com `?resolution=WxH` (a borda a envia
>   para o FastAPI por um `map $arg_resolution`), a compressão, o rosto de referência, o
>   faturamento, o pareamento desktop e as páginas HTML legadas.
> - **A fila PostgreSQL com lease e os workers da GPU Brasil foram substituídos pela Beam.**
>   Os handlers `@task_queue` de `engine/beam_app.py` rodam em três apps (`hidevideo-cpu`,
>   `hidevideo-cuda`, `hidevideo-whisper`), com escala a zero e `RTX4090` nos dois pools de
>   GPU. Os workers não têm credencial de banco: reportam por callbacks HTTP em
>   `/internal/*`, e `go/internal/reconciler` ocupa o lugar do reaper de lease, varrendo
>   `dispatched_at` em vez de renovações.
> - **A revisão Alembic é `0009`, não `0003`.** Ela acrescentou o estado `queued` e as
>   colunas `jobs.external_task_id`, `jobs.dispatched_at` e `jobs.pool`. A validação de
>   mídia também saiu da requisição: o estado depois da conclusão do multipart é
>   `uploaded_unverified`, não `uploaded_pending_validation`, e o veredito vem de um job
>   `validate_upload` no pool CPU.
> - **O frontend servido pelo FastAPI está sendo trocado, não mantido.** A interface é uma
>   SPA Next.js em `webapp/`, exportada estaticamente para o Cloudflare Pages; `frontend/`
>   sai depois da virada.

**Versão:** 1.0  
**Data:** 14 de agosto de 2026  
**Público:** Tech Lead, Engenharia de Plataforma, Infraestrutura, Segurança e MLOps  
**Classificação:** Uso interno — sem segredos operacionais

## 1. Resumo executivo

O HideVideo.pro é uma aplicação web e local para processamento de vídeos e imagens com seis módulos: Hide Video 1–4 e Hide Image 1–2. O sistema combina FastAPI, PostgreSQL/Supabase, armazenamento privado Cloudflare R2, workers GPU na GPU Brasil, FFmpeg, OpenCV e modelos PyTorch. A autenticação continua pertencendo à aplicação; o Supabase é usado como PostgreSQL gerenciado, não como provedor de autenticação.

O estado atual já possui persistência relacional, catálogo de uploads e resultados, fila durável com leases, armazenamento compartilhado R2 e worker GPU isolado. Entretanto, o upload de arquivos grandes ainda atravessa a API em blocos de 8 MiB e só depois é publicado no R2. Esse caminho cria duplicação de tráfego e mantém o servidor web no caminho crítico.

A arquitetura-alvo prioriza primeiro o gargalo de upload: o navegador enviará cada vídeo diretamente ao R2 por multipart upload, com URLs pré-assinadas de curta duração, partes de 16 MiB, quatro partes paralelas por usuário, retomada e confirmação pelo servidor. Para 30 usuários simultâneos com vídeos de até 300 MB, a onda máxima é de aproximadamente 9 GB. A API passa a transportar apenas controle e metadados.

Depois do upload, uma fila PostgreSQL distribui jobs entre pools especializados: GPU para HV1/HV3/HV4 e imagens adversariais; CPU para HV2 quando aplicável. Cada GPU executa um job por vez. A quantidade de workers pode crescer conforme profundidade e idade da fila, preservando custo proporcional ao uso. O limite-alvo é vídeo de até 2 minutos, até 300 MB e resolução máxima recomendada Full HD 1920×1080, sujeita à confirmação de produto.

## 2. Escopo e premissas

### 2.1 Premissas de capacidade

- Até 30 usuários enviando e processando simultaneamente.
- Até 20 arquivos por lote na interface, com dois uploads simultâneos e os demais em fila, mantendo limites individuais.
- Vídeo-alvo: duração máxima de 120 segundos e tamanho máximo de 300 MB.
- Resolução-alvo recomendada: até 1920×1080; entradas maiores devem ser rejeitadas ou normalizadas antes da fila.
- Retenção padrão de uploads e resultados: 24 horas.
- Arquivos completos nunca devem ser mantidos na memória do navegador, API ou worker.
- R2 Standard é a fonte compartilhada de verdade para mídia; disco local do worker é temporário.
- PostgreSQL é obrigatório e falha fechada: não há fallback automático para JSON ou memória.

### 2.2 Fora de escopo nesta versão

- Supabase Auth, Storage, Realtime e Edge Functions.
- Exposição pública do bucket R2.
- Armazenamento de blobs no PostgreSQL.
- Garantia de comportamento em plataformas externas; os módulos são mecanismos locais de processamento e avaliação.
- Escolha definitiva do número de GPUs sem benchmark representativo por módulo.

## 3. Estado atual versus arquitetura-alvo

| Área | Estado atual verificado no repositório | Arquitetura-alvo |
|---|---|---|
| Frontend | HTML/CSS/JavaScript servido pelo FastAPI | Mantido; cliente multipart R2 e telemetria detalhada |
| Upload grande | Blocos sequenciais de 8 MiB enviados à API e gravados em disco | Multipart direto ao R2, 16 MiB, 4 partes paralelas, retomável |
| Limite de vídeo | 500 MB e 300 s no código | 300 MB e 120 s, validação em múltiplas camadas |
| Banco | PostgreSQL/Supabase, schema privado `hidevideo`, Alembic 0003 | Mantido, com novas tabelas/campos de multipart e capacidade |
| Mídia | Disco temporário + publicação privada no R2 | R2 como fonte primária; temporário local apenas no worker |
| Fila | PostgreSQL, `SKIP LOCKED`, worker lease e tentativas | Pools GPU/CPU, prioridade, backpressure e autoscaling controlado |
| Processamento | Worker isolado, um job por worker | N workers, um job por GPU; CPU pool para HV2 |
| Entrega | API autenticada/R2 privado | URL assinada curta após autorização e auditoria |
| Observabilidade | Health checks, logs e endpoint admin de workers | Métricas de upload, fila, GPU, R2 e SLOs com alertas |

## 4. Visão lógica da arquitetura-alvo

```text
Usuário / Navegador
  |  HTTPS, sessão HttpOnly
  v
Cloudflare DNS + Proxy + TLS + WAF
  |-------------------------------> Cloudflare R2 privado
  |                                  ^ upload multipart direto
  v                                  | download/upload dos workers
FastAPI / API de controle            |
  |-- autenticação e autorização     |
  |-- URLs pré-assinadas             |
  |-- validação/finalização ---------|
  |-- progresso e resultados
  v
Supabase PostgreSQL (schema privado hidevideo)
  |-- usuários, sessões, permissões
  |-- uploads e multipart
  |-- jobs, eventos, leases e resultados
  v
Fila durável
  |------------------|------------------|
  v                  v                  v
GPU Worker 1      GPU Worker N       CPU Worker Pool
HV1/HV3/HV4       HV1/HV3/HV4       HV2 e tarefas leves
Imagens IA        Imagens IA         validações auxiliares
```

Não existem conexões públicas diretas ao PostgreSQL, R2 administrativo ou workers. A única entrada pública é HTTPS pelo domínio da aplicação. SSH permanece administrativo, por chave e restrito por rede sempre que o provedor permitir.

## 5. Componentes

### 5.1 Camada de borda — Cloudflare

Responsabilidades:

- DNS autoritativo e TLS para `hidevideo.pro`.
- Proxy reverso, mitigação DDoS, WAF e rate limiting.
- Encaminhamento da interface e APIs de controle ao FastAPI.
- R2 privado para uploads e resultados.
- CORS do bucket restrito ao domínio oficial e aos métodos/cabeçalhos estritamente necessários.

O upload direto utiliza o endpoint S3 do R2, não um domínio público do bucket. URLs pré-assinadas são bearer tokens curtos, vinculados a uma operação, chave, parte e validade. Credenciais S3 nunca chegam ao navegador.

### 5.2 Aplicação web/API — FastAPI

Responsabilidades:

- Autenticação própria, cookies seguros, TOTP e permissões por módulo.
- Criação de sessões multipart e geração de URLs pré-assinadas.
- Controle de quota por usuário, lote e sistema.
- Confirmação do upload após consulta ao R2 e registro transacional.
- Validação de propriedade em uploads, jobs e resultados.
- Criação de jobs, consulta de progresso e entrega autorizada.
- Health checks e modo de manutenção quando o banco não está pronto.

A API não deve receber os bytes dos vídeos na arquitetura-alvo. Endpoints legados de upload pela API podem permanecer temporariamente apenas para arquivos pequenos e devem ser removidos após a migração.

### 5.3 PostgreSQL gerenciado — Supabase Database

O banco usa schema privado `hidevideo`. As tabelas atuais cobrem usuários, permissões, sessões, tentativas de login, uploads, jobs, eventos, resultados e histórico de importação. JSONB é usado somente para configurações e resultados versionados; identidade, propriedade, estado e relacionamentos permanecem normalizados.

O frontend não recebe chave Supabase. A aplicação e os workers conectam por TLS usando credenciais de runtime com privilégios mínimos. Migrações usam credencial separada. O pool de conexões deve ser pequeno por processo e compatível com Supavisor quando a infraestrutura for IPv4-only.

### 5.4 Cloudflare R2

Prefixos recomendados:

```text
uploads/<owner_uuid>/<upload_uuid>/source.<ext>
results/<owner_uuid>/<job_uuid>/attempt-<n>/output.<ext>
```

O bucket permanece privado e na classe Standard, adequada à retenção de 24 horas. Lifecycle aborta multiparts incompletos rapidamente e a aplicação mantém um janitor para objetos e registros expirados. Chaves são UUIDs controlados pelo servidor, nunca nomes/caminhos fornecidos pelo usuário.

### 5.5 Workers GPU — GPU Brasil

Cada worker é stateless em relação a mídia durável e executa somente um job por GPU:

1. reivindica um job com `SELECT … FOR UPDATE SKIP LOCKED`;
2. grava `worker_id` e lease;
3. baixa o upload do R2 para workspace temporário;
4. processa com CUDA/PyTorch/FFmpeg/OpenCV;
5. publica o resultado no R2;
6. confirma resultado e métricas no PostgreSQL;
7. remove temporários e limpa cache CUDA em `finally`.

Um heartbeat renova o lease. Se o worker morrer, o lease expira e o job pode retornar à fila, respeitando limite de tentativas. O worker secundário não publica HTTP.

### 5.6 Pool CPU

HV2 usa manipulação LSB predominantemente NumPy/CPU e não deve ocupar GPU cara. Validação de contêiner, FFprobe, hashing e tarefas de limpeza também podem usar workers CPU limitados. Separar filas evita que jobs leves fiquem atrás de jobs adversariais longos.

## 6. Módulos funcionais

| Módulo | Função principal | Perfil computacional | Pool recomendado |
|---|---|---|---|
| Hide Video 1 | Perturbação adversarial contra YOLO/CLIP e recursos opcionais | GPU intensiva | GPU |
| Hide Video 2 | Alteração LSB/fingerprint, podendo combinar segunda passagem | CPU/NumPy; GPU se combinado | CPU por padrão |
| Hide Video 3 | Proteção focada em áudio e OCR | CPU + GPU variável | GPU/CPU especializado |
| Hide Video 4 | Experimento ASR direcionado com Whisper | GPU e áudio intensivos | GPU com classe própria |
| Hide Image 1 | Perturbação adversarial equivalente ao HV1 em imagem | GPU, curta duração | GPU |
| Hide Image 2 | Ataques combinados de face, OCR, NSFW e hash | GPU variável | GPU |

Ruído visual opcional e manipulação de metadados são camadas transversais. No modo “falsificar”, cada arquivo deve receber valores aleatórios válidos e independentes, sem reutilizar o mesmo conjunto para todo o lote.

## 7. Fluxo de upload de alta performance

### 7.1 Iniciação

O cliente envia apenas nome, tamanho, tipo e hash opcional. A API valida sessão, extensão, limite declarado, quota e quantidade de uploads incompletos. Em seguida cria `upload_id`, chave R2 e multipart upload ID.

### 7.2 Transferência direta

- Parte recomendada: 16 MiB; aproximadamente 19 partes para 300 MB.
- Paralelismo inicial: quatro partes por arquivo.
- Limite global no navegador: um arquivo ativo por usuário no início; expandir somente após teste.
- Até 30 usuários resultam em até 120 PUTs concorrentes, sem transportar bytes pela API.
- Retry exponencial com jitter para 429/5xx e falhas transitórias.
- O progresso usa bytes confirmados por ETag, não apenas eventos locais do navegador.
- F5/restauração consulta o estado e retoma apenas partes ausentes.

### 7.3 Finalização e validação

A API conclui o multipart somente após verificar todas as partes. Depois realiza `HEAD` no objeto, confirma tamanho e marca o upload como “uploaded_pending_validation”. Um validador baixa somente o necessário para assinatura e metadados ou executa FFprobe em workspace controlado.

Regras obrigatórias:

- até 300 MB reais;
- até 120 segundos reais;
- contêiner e codec permitidos;
- resolução dentro do limite aprovado;
- magic bytes compatíveis com extensão;
- proteção contra decompression bombs e dimensões absurdas;
- objeto pertencente ao usuário e à sessão que o criou.

Somente após validação o estado vira `available` e o seletor de módulo é habilitado.

### 7.4 Segurança e abuso

- URLs pré-assinadas expiram em 5–10 minutos.
- Chaves são únicas; não há sobrescrita de objeto.
- A API limita uploads incompletos por usuário e bytes reservados.
- Rate limiting por identidade e IP protege endpoints de iniciação/assinatura.
- Multiparts abandonados são abortados e apagados automaticamente.
- Nenhuma URL assinada, cookie ou credencial aparece em logs.

## 8. Fluxo de processamento e fila

1. Usuário escolhe módulo e configuração.
2. API valida permissão, upload disponível e configuração.
3. Job é persistido como `pending`, com `schema_version`.
4. Scheduler define classe de recurso: GPU, CPU ou ASR.
5. Worker compatível reivindica atomicamente o job.
6. Worker renova lease e emite eventos por estágio/marcos, não por frame.
7. Resultado é enviado ao R2 e catalogado com tamanho e SHA-256.
8. Usuário recebe progresso e link autenticado/assinado de curta duração.
9. Após 24 horas, janitor remove upload e resultado, preservando histórico textual.

Limites iniciais recomendados para o teste de 30 usuários:

- 1 job ativo por usuário e 1 pendente adicional.
- 100 jobs pendentes globalmente.
- 1 job simultâneo por GPU.
- prioridade por idade da fila, com proteção contra starvation.
- HV2 em fila CPU separada.

## 9. Capacidade e estratégia de GPU

Dois workers oferecem somente dois jobs GPU simultâneos. Com 30 usuários, os demais aguardam. A quantidade correta depende de `tempo_gpu_p95` por módulo, não apenas de VRAM.

Modelo de dimensionamento:

```text
workers necessários ≈ taxa de chegada de jobs × duração média do job
```

Recomendação de implantação:

- Fase A: corrigir upload direto e coletar tempos por estágio.
- Fase B: operar dois workers idênticos para baseline e failover.
- Fase C: testar quatro workers durante uma onda de 30 usuários.
- Fase D: ajustar entre 2 e 8 workers conforme idade p95 da fila e orçamento.

Escala por uso exige integração com a API do provedor ou automação suportada. Se a GPU Brasil não oferecer provisionamento programático confiável, usar capacidade mínima de dois workers, ligar workers extras antes das janelas de pico e desligá-los após fila vazia mais um período de resfriamento. Nunca desligar worker com lease ativo.

Otimizações por worker:

- modelos pré-carregados e cache persistente;
- FP16/automatic mixed precision quando validado;
- batch adaptativo com limite de VRAM;
- decodificação/encodificação por hardware quando suportada e validada;
- workspace em SSD/NVMe local;
- uma GPU visível por processo (`CUDA_VISIBLE_DEVICES`);
- limites de RAM, disco temporário e timeout;
- limpeza CUDA e temporários após todo job.

## 10. Persistência e migrações

O schema atual usa revisão Alembic `0003`. Toda alteração deve receber migração nova e imutável. O pipeline de CI precisa criar um PostgreSQL vazio e executar toda a cadeia até `head`; isso é especialmente importante porque a migração-base usa o metadata atual e deve ser estabilizada antes de novos ambientes.

Mudanças esperadas para upload direto:

- `multipart_upload_id` e chave R2 na reserva;
- tamanho de parte e estado de partes/ETags;
- estados `reserved`, `uploading`, `uploaded_pending_validation`, `available`, `failed`, `expired`;
- prazo da sessão e motivo seguro de falha;
- idempotency key para iniciar/finalizar;
- auditoria de criação, conclusão e aborto.

Partes podem ser armazenadas em tabela própria se for necessário retomar em múltiplos dispositivos; caso contrário, `ListParts` no R2 pode ser a fonte operacional e o banco registra apenas a sessão.

## 11. Segurança

### 11.1 Controles existentes

- senhas com hash unidirecional;
- sessão em cookie HttpOnly, SameSite Strict e Secure em produção;
- TOTP com segredo criptografado;
- revogação durável de sessões;
- bloqueio de tentativas de login em PostgreSQL;
- autorização por módulo e por proprietário;
- Trusted Host, CORS explícito, CSP, HSTS, `nosniff`, anti-framing e política de referrer;
- schema PostgreSQL privado e sem chaves Supabase no frontend;
- manutenção fail-closed quando banco/migração não está pronto.

### 11.2 Requisitos adicionais

- separar credenciais R2 por API, worker e operações administrativas;
- rotacionar qualquer segredo que tenha sido exibido em chat, terminal ou captura;
- armazenar segredos em serviço apropriado ou arquivos 0600 fora do Git;
- WAF/rate limiting em login, assinatura de uploads e criação de jobs;
- validar IP de proxy confiável antes de usar cabeçalhos de cliente;
- remover `unsafe-inline` do CSP gradualmente com nonces/hashes;
- limitar egress dos workers aos serviços necessários;
- não expor PostgreSQL 5432, R2 ou portas de worker;
- backups do banco criptografados e testes periódicos de restauração;
- logs sem mídia, tokens, URLs pré-assinadas, DSNs ou dados sensíveis.

## 12. Observabilidade e SLOs

Cada operação deve usar `request_id`, `upload_id`, `job_id`, `worker_id` e tentativa, sem dados sensíveis.

Métricas mínimas:

- upload: início, throughput, duração, retries, partes, falhas e abandono;
- fila: profundidade por classe, idade do job mais antigo, espera p50/p95/p99;
- worker: heartbeat, jobs ativos, duração por módulo, falhas e lease expirado;
- GPU: utilização, VRAM, temperatura, OOM e tempo ocioso;
- CPU/RAM/disco: uso, I/O e espaço temporário;
- R2: latência PUT/GET/HEAD, erros e bytes;
- banco: pool, latência, falhas e revisão de migração;
- produto: taxa de conclusão ponta a ponta e motivo de falha.

SLOs iniciais propostos para validação:

- API de controle: 99,9% mensal, excluindo manutenção programada.
- Iniciação de upload p95 abaixo de 500 ms.
- Sobrecarga da plataforma no upload inferior a 10% sobre o tempo teórico da conexão do usuário.
- 99% dos uploads retomáveis após falha transitória/F5.
- Zero jobs processados simultaneamente por dois workers.
- Zero blobs completos mantidos em RAM.

Alertas:

- fila mais antiga acima do limite acordado;
- worker sem heartbeat ou leases expirando repetidamente;
- OOM/CUDA, disco temporário acima de 80% ou R2 indisponível;
- banco indisponível/migração divergente;
- aumento de 401/429/5xx e falhas de multipart.

## 13. Disponibilidade, falhas e recuperação

- Banco indisponível: UI de “Estamos em manutenção de segurança”; APIs de dados retornam 503.
- R2 indisponível: upload pausa e retoma; jobs não iniciam sem objeto disponível.
- Worker indisponível: lease expira e job retorna à fila até o limite de tentativas.
- API reiniciada: sessões, uploads e jobs permanecem no banco/R2.
- Navegador atualizado: cliente consulta sessão multipart e retoma partes faltantes.
- Resultado incompleto: não publicar; remover objeto parcial e marcar tentativa falha.
- Falha permanente de mídia: erro seguro ao usuário e evento técnico correlacionado.

RPO/RTO precisam ser acordados. Recomendação inicial: RPO de banco menor ou igual a 24 horas com backups diários e RTO de até 4 horas para ambiente piloto; metas mais rigorosas exigem plano pago e procedimento de restauração testado.

## 14. Ambientes e implantação

### Local

- FastAPI em `127.0.0.1:8000`.
- PostgreSQL local separado do Supabase.
- MPS em Apple Silicon, CUDA quando disponível ou CPU fallback.
- R2 e workers distribuídos desabilitados por padrão, salvo teste explícito.

### Web

- Cloudflare na borda e domínio público.
- FastAPI em origem privada/túnel.
- Supabase PostgreSQL por TLS/pooler.
- R2 privado.
- workers GPU separados, sem endpoint público.

### Pipeline de release recomendado

1. testes unitários e de contrato;
2. banco efêmero e migração do zero;
3. testes de segurança e dependências;
4. build de imagem imutável por commit;
5. migração explícita e verificação de revisão;
6. deploy canário da API;
7. worker canário com mídia descartável;
8. rollout gradual e rollback por release anterior.

## 15. Plano de evolução

### Fase 1 — Upload direto ao R2

- aplicar limites 120 s/300 MB e confirmar resolução;
- implementar multipart pré-assinado, CORS, retomada e limpeza;
- validar 30 uploads simultâneos e ausência de bytes na API;
- instrumentar throughput e falhas.

### Fase 2 — Filas por recurso e dois workers

- separar GPU/CPU/ASR;
- validar dois workers, exclusividade, failover e retenção;
- medir tempo por módulo e custo/job.

### Fase 3 — Escala para 30 usuários

- teste com quatro workers;
- definir política entre 2 e 8 GPUs;
- automatizar scale-out/scale-in quando o provedor suportar;
- estabelecer SLO de espera e orçamento mensal.

### Fase 4 — Hardening operacional

- dashboards e alertas;
- rotação de segredos;
- backup/restore e disaster recovery;
- revisão de WAF, CSP, dependências e pentest.

## 16. Critérios de aceitação

- 30 usuários conseguem iniciar uploads simultaneamente sem saturar CPU, RAM ou banda da API.
- Vídeos acima de 300 MB ou 120 s são rejeitados de forma consistente.
- Upload direto é retomável após F5 e falha de rede.
- R2 permanece privado e nenhuma credencial chega ao frontend.
- Um job é processado por exatamente um worker.
- Dois ou mais workers processam jobs distintos simultaneamente.
- Nenhum processo mantém vídeo completo em memória.
- Retenção remove mídia do R2 e temporários após 24 horas, preservando histórico necessário.
- Banco indisponível ativa manutenção fail-closed.
- Métricas permitem separar upload, espera, download, CPU, GPU, exportação e entrega.
- Teste de carga produz capacidade e custo por módulo antes de contratar escala permanente.

## 17. Decisões pendentes para o Tech Lead

1. Confirmar resolução máxima: 1920×1080 recomendada ou 1280×720.
2. Definir SLO máximo de espera na fila para 30 usuários.
3. Confirmar disponibilidade de API/autoscaling na GPU Brasil.
4. Escolher quantidade mínima de workers: dois recomendados para continuidade.
5. Definir orçamento máximo mensal e política de desligamento.
6. Definir ferramenta de observabilidade e retenção de logs.
7. Aprovar RPO/RTO e plano do Supabase.
8. Aprovar estratégia de compatibilidade e retirada dos endpoints legados.

## 18. Referências

- Repositório: código FastAPI, persistência, armazenamento e workers na revisão corrente.
- `docs/superpowers/specs/2026-08-13-postgresql-persistence-container-architecture-design.md`.
- `docs/superpowers/specs/2026-08-13-resumable-large-upload-design.md`.
- `docs/superpowers/specs/2026-08-13-two-gpu-distributed-workers-design.md`.
- Cloudflare R2 — Upload Objects: https://developers.cloudflare.com/r2/objects/upload-objects/
- Cloudflare R2 — Presigned URLs: https://developers.cloudflare.com/r2/api/s3/presigned-urls/
- Cloudflare R2 — Limits: https://developers.cloudflare.com/r2/platform/limits/
- Cloudflare R2 — Pricing: https://developers.cloudflare.com/r2/pricing/

---

**Nota de segurança:** este documento não contém senhas, tokens, chaves S3, DSNs completos ou endereços administrativos. Segredos devem ser compartilhados exclusivamente por um cofre apropriado.
