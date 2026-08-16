# Estabilidade e Endurecimento do HideVideo

## Objetivo

Levar o HideVideo do estado atual de desenvolvimento funcional para uma versão reproduzível, observável e segura, com comportamento equivalente em macOS, Windows, Docker e workers GPU. Nenhuma atualização será promovida apenas por ser “a mais recente”: cada versão deverá ser compatível, não possuir vulnerabilidade pública conhecida aplicável e passar pelos testes do projeto.

## Estado atual relevante

- `requirements.txt` e `backend/requirements.txt` descrevem ambientes divergentes.
- O Docker usa Python 3.9, enquanto dependências atuais do servidor exigem Python 3.10 ou superior.
- O CLIP é obtido de uma referência Git mutável.
- `torch==2.8.0` possui vulnerabilidades conhecidas apontadas pelo `pip-audit`.
- O repositório já contém upload multipart para R2, persistência PostgreSQL, filas com lease, retenção, health checks, testes de mídia e um simulador de 30 usuários.
- A exclusão local de `docs/HV4_Relatorio_Tecnico.pdf` não pertence a este trabalho e deve ser preservada.

## Arquitetura proposta

### Dependências reproduzíveis

Uma fonte declarativa central define as dependências diretas. Locks separados representam servidor Linux CPU, worker Linux CUDA, desenvolvimento e desktop macOS/Windows, porque Torch e pacotes nativos não são portáveis entre todas as plataformas. Todo lock registra versões exatas e hashes. Dependências Git são fixadas por SHA completo; preferencialmente o CLIP será empacotado como wheel interna com SHA-256.

Python 3.12 será o runtime de referência. A matriz de compatibilidade deverá registrar Python, Torch, Torchvision, CUDA, driver NVIDIA e arquitetura de cada destino. A troca de Torch só será aceita quando uma combinação publicada oficialmente e sem vulnerabilidade conhecida aplicável passar pelos testes HV em CPU e GPU.

### Entrega segura

O CI terá quatro barreiras: resolução reproduzível, auditoria de dependências, testes automatizados e varredura de segredos/configuração. Dependabot abrirá PRs semanais; nenhuma atualização irá diretamente para produção. Imagens Docker usarão base por digest, usuário não-root, health check e geração de SBOM. Segredos continuarão fora do Git e serão injetados pelo ambiente.

### Estabilidade operacional

API e workers terão liveness e readiness distintos. Readiness dependerá de banco, migração correta e configuração mínima; indisponibilidade deverá resultar na página de manutenção já prevista. Workers renovarão leases, limitarão concorrência por GPU e liberarão arquivos temporários após cada job. O processamento deve trabalhar com caminhos/streams, nunca carregar vídeos inteiros em RAM.

Upload direto multipart continuará sendo o caminho principal: navegador para R2 com URLs temporárias, partes paralelas limitadas, retomada e finalização validada no backend. O backend não receberá o corpo integral do vídeo. Arquivos incompletos e resultados vencidos seguirão a retenção configurada de um dia.

### Observabilidade e capacidade

Cada upload e job receberá um identificador correlacionável. Métricas mínimas: duração de upload, falhas por parte, espera na fila, duração por módulo, memória RAM/VRAM, utilização GPU, retries, timeouts e limpeza. Logs não poderão conter credenciais, URLs assinadas completas, nomes internos de modelos ou dados pessoais desnecessários.

O teste de carga de 30 usuários será dividido em upload, criação de jobs e acompanhamento, para distinguir rede, banco e GPU. A capacidade de GPU será ampliada apenas quando as métricas demonstrarem saturação; duas instâncias funcionarão como workers equivalentes consumindo a mesma fila, não como servidores independentes sem coordenação.

## Estratégia de validação

1. Registrar o baseline atual antes de mudanças.
2. Tornar dependências e builds reproduzíveis sem alterar comportamento.
3. Migrar Python e a pilha Torch/CUDA em ambiente isolado.
4. Executar testes unitários e de integração.
5. Processar vídeos reais de referência em cada HV, comparando duração, tamanho, hash, memória e qualidade.
6. Executar carga de 30 usuários em staging.
7. Realizar auditoria de segurança e recuperação.
8. Promover por implantação canário, mantendo rollback para a imagem anterior.

## Critérios de pronto

- Todos os ambientes suportados são construídos somente a partir dos locks revisados.
- Auditoria não apresenta vulnerabilidade conhecida crítica ou alta aplicável; exceções exigem justificativa documentada, mitigação e prazo.
- Nenhuma dependência Git permanece mutável.
- Testes automatizados, mídia real e carga passam com relatórios preservados.
- Upload de 300 MB/2 minutos retoma após interrupção e não atravessa a API.
- Jobs não são duplicados, leases vencidos são recuperados e falhas não deixam arquivos temporários permanentes.
- Banco, R2 ou GPU indisponíveis produzem degradação controlada e mensagem segura.
- Rollback foi ensaiado e restaura a versão anterior sem perda de metadados.
- Segredos não aparecem em repositório, logs, frontend, artefatos ou SBOM.

## Fora de escopo

- Garantir ausência de vulnerabilidades ainda desconhecidas.
- Reescrever os algoritmos dos módulos HV.
- Trocar Supabase, R2 ou o provedor GPU sem evidência de que sejam o gargalo.
- Notarização Apple, exceto validar que o lock de build desktop seja compatível com o pipeline já existente.
