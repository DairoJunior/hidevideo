# Dois workers GPU distribuídos — desenho

## Objetivo

Permitir que duas instâncias GPU Brasil com NVIDIA A4500 processem até dois jobs simultaneamente, mantendo uma fila única no PostgreSQL/Supabase, arquivos compartilhados no Cloudflare R2 e recuperação automática quando um worker parar.

## Arquitetura

A instância atual continua servindo a API, a interface web e um worker GPU. Uma segunda instância executa somente o worker. Ambas acessam a mesma fila privada no schema `hidevideo` do Supabase e o mesmo bucket privado R2. Cloudflare Tunnel continua sendo a única entrada pública da API; o worker secundário não publica portas.

Cada worker recebe um identificador único (`gpu-a4500-01` e `gpu-a4500-02`) e usa `SELECT ... FOR UPDATE SKIP LOCKED` para reivindicar um único job pendente. A reivindicação grava `worker_id` e um lease com vencimento. Enquanto processa, o worker renova o lease. Um job cujo lease vencer volta à fila com contador de tentativas limitado.

## Fluxo de dados

1. O navegador envia o arquivo em partes para a API.
2. A API grava o objeto no bucket R2 privado e registra no PostgreSQL a chave, tamanho, hash e prazo de retenção.
3. A API cria o job como `pending`.
4. Um dos dois workers reivindica o job atomicamente.
5. O worker baixa o objeto para um diretório temporário local, processa na sua A4500 e envia o resultado ao R2.
6. O worker atualiza resultado, métricas e estado no PostgreSQL e apaga os temporários locais.
7. A API fornece ao usuário o resultado por resposta autenticada ou URL assinada de curta duração.

## Armazenamento

O bucket `hidevideo-media` permanece privado. Objetos usam prefixos por proprietário e recurso, sem nomes fornecidos pelo usuário:

- `uploads/<owner_uuid>/<upload_uuid>/source.<ext>`
- `results/<owner_uuid>/<job_uuid>/output.<ext>`

Credenciais R2 são separadas por função. A API pode criar, ler e excluir uploads/resultados. Workers podem ler uploads e criar resultados, sem administração de buckets. Segredos ficam somente em arquivos de ambiente com modo `0600`; nunca no Git, banco ou frontend.

Uploads e resultados mantêm retenção configurável de 24 horas. A remoção é dirigida pelo catálogo PostgreSQL e confirmada no R2 antes de marcar o artefato como `deleted`. O diretório `/var/lib/hidevideo` permanece como cache/local temporário, não como fonte compartilhada de verdade.

## Concorrência e segurança da fila

- Um job pertence a exatamente um worker enquanto o lease estiver válido.
- O claim usa transação curta e `SKIP LOCKED`, sem manter conexão aberta durante processamento.
- Heartbeat e renovação do lease ocorrem periodicamente.
- Um worker só conclui um job se ainda possuir o lease.
- Jobs interrompidos têm tentativas limitadas e terminam em `failed` quando excederem o limite.
- A conexão usa o pooler Supabase e um pool pequeno por processo para evitar exaustão.
- A tabela e as funções da fila continuam no schema privado `hidevideo`, sem Data API pública.

## Implantação

A implantação é gradual:

1. Criar e configurar o bucket R2 e credenciais restritas.
2. Adaptar armazenamento e fila na instância atual, mantendo fallback temporário para os arquivos já existentes.
3. Migrar e verificar objetos atuais por tamanho e SHA-256.
4. Ativar o worker `gpu-a4500-01` e validar um job.
5. Criar a segunda A4500 a partir da mesma base, mas executar apenas `gpu-a4500-02`.
6. Executar dois jobs simultâneos e confirmar workers distintos, GPU/VRAM, resultados e limpeza.
7. Remover o fallback local somente após a validação.

Durante a transição, a aplicação atual permanece disponível. Nenhuma porta de PostgreSQL, SSH ou worker será publicada pelo domínio. SSH continuará restrito à porta atribuída pela GPU Brasil e autenticação por chave.

## Observabilidade

Cada evento registra `job_id`, `worker_id`, tentativa, estágio, duração e erro sem incluir credenciais ou conteúdo do usuário. O endpoint administrativo apresenta profundidade da fila, jobs ativos, heartbeat dos workers, GPU/VRAM e tempo médio. Alertas mínimos cobrem worker sem heartbeat, lease expirado repetidamente, falha de R2, disco temporário acima do limite e fila crescendo.

## Critérios de aceitação

- Dois jobs de vídeo podem processar simultaneamente em workers A4500 diferentes.
- Um mesmo job nunca executa simultaneamente em dois workers.
- A queda de um worker devolve seu job à fila e o outro pode recuperá-lo.
- API e workers não mantêm vídeos completos em RAM.
- Uploads e resultados ficam acessíveis aos dois workers pelo R2 privado.
- Credenciais não aparecem no frontend, Git ou logs.
- Retenção de 24 horas remove banco, R2 e temporários de forma verificável.
- A instância atual continua atendendo durante a entrada do segundo worker.

