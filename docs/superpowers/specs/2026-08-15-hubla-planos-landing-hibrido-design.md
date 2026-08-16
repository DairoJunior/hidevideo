# Hubla, planos, landing page e execução híbrida

## Objetivo

Adicionar ao HideVideo um sistema completo de assinatura recorrente pela Hubla,
controle transacional de cotas, bloqueio seguro de inadimplentes, landing page
pública e seleção híbrida entre processamento local e cloud. A implementação
não deve revelar modelos, algoritmos, regras antifraude ou topologia interna.

## Catálogo inicial

Os nomes e valores abaixo são configuráveis. Os valores permanecem fictícios
até a criação dos produtos reais na Hubla.

| Plano | Preço ilustrativo | Vídeos por ciclo | Imagens por ciclo |
| --- | ---: | ---: | ---: |
| Essencial | R$ 49/mês | 10 | 100 |
| Profissional | R$ 89/mês | 20 | 200 |
| Escala | R$ 199/mês | Ilimitados | Ilimitadas |

Todos os planos liberam os fluxos para Meta Ads, Google Ads, TikTok Ads,
Hide Image 1 e Hide Image 2. “Ilimitado” elimina a cota mensal, mas não os
limites técnicos de tamanho, duração, concorrência, segurança e uso justo.

Uma unidade é consumida quando o backend valida o arquivo e aceita a criação
do upload lógico. Partes multipart, retries e chamadas idempotentes não contam
novamente. Remover o arquivo não devolve a unidade, evitando reutilização
abusiva. Upload recusado antes da aceitação não consome cota.

## Fonte de verdade e dados

A Hubla é a fonte de verdade financeira. O PostgreSQL mantém uma projeção
local autorizativa para não depender de uma chamada externa em cada request.
As entidades mínimas são:

- `billing_plans`: slug, limites, recursos, moeda, preço exibido e IDs externos.
- `subscriptions`: usuário, plano, IDs Hubla, status, período pago e cancelamento.
- `billing_events`: ID externo único, tipo, hash do payload, recebido/processado.
- `usage_periods`: usuário, início/fim do ciclo e contadores agregados.
- `usage_ledger`: lançamento imutável e idempotente por upload aceito.
- `billing_overrides`: concessões administrativas com autor, motivo e expiração.

O ledger é a fonte de verdade de consumo. Contadores são atualizados na mesma
transação e podem ser reconstruídos. A reserva de cota usa bloqueio de linha ou
operação atômica, impedindo que uploads paralelos ultrapassem o plano.

## Integração Hubla

O checkout será hospedado pela Hubla. Cada produto/plano externo é mapeado para
um slug interno por configuração administrativa; o frontend nunca escolhe
limites a partir do preço ou nome apresentado.

O endpoint de webhook:

1. recebe o corpo bruto com limite estrito de tamanho;
2. valida a assinatura conforme a documentação oficial vigente da Hubla;
3. rejeita timestamp fora da janela quando o protocolo fornecer timestamp;
4. grava o ID do evento com restrição única antes de aplicar mudanças;
5. processa eventos fora de ordem comparando período e versão/data do evento;
6. responde novamente com sucesso para duplicatas já processadas;
7. nunca registra segredo, assinatura ou payload pessoal completo.

Eventos de assinatura e fatura atualizam a projeção local. Assinatura ativa e
período pago vigente liberam acesso. Assinatura cancelada mantém acesso até o
fim do período pago. Assinatura incompleta nunca libera. Assinatura inativa,
fatura vencida/reembolsada ou fim do período pago bloqueia novos uploads e
novos jobs; downloads de resultados já produzidos permanecem disponíveis até
a retenção expirar.

Indisponibilidade temporária da Hubla não apaga acesso pago já confirmado. O
sistema usa a projeção local até `current_period_end`; após esse instante falha
fechado para novas operações. Uma rotina de reconciliação consulta/recebe
eventos pendentes assim que a integração volta.

O vínculo inicial não confia apenas no email do checkout. O checkout recebe um
identificador opaco de correlação e o webhook associa IDs Hubla ao usuário
autenticado correspondente. Alterações administrativas ficam auditadas.

## Autorização em profundidade

Uma função central `authorize_operation(user_id, operation, idempotency_key)`
é chamada por APIs de upload, criação de job e workers. O frontend apenas exibe
o estado retornado pela API. O worker revalida a autorização antes de iniciar,
impedindo que um job enfileirado antes do bloqueio seja processado depois.

Administradores podem consultar estado e conceder override temporário, mas não
editar o ledger. Toda mudança registra ator, motivo, IP reduzido/hasheado e
horário. Rotas de webhook, cobrança e administração possuem rate limit próprio.

## Execução híbrida

Todos os planos oferecem três modos comerciais: Automático, Neste dispositivo
e Nuvem. A disponibilidade real considera pareamento desktop, capacidade,
bateria, memória, tamanho do lote, saúde da cloud e política de segurança.

- Local: o arquivo permanece no dispositivo e a unidade é reservada pela API
  antes do processamento; o cliente envia somente estado e comprovante final.
- Cloud: upload direto multipart ao R2 e job consumido por um worker com lease.
- Automático: prioriza local quando seguro e saudável; usa cloud como fallback.

Tokens de pareamento são aleatórios, de uso único, vinculados à sessão, curta
duração e armazenados apenas como hash. O cliente desktop é assinado e suas
atualizações usam manifesto assinado. A interface não mostra nomes de modelos,
frameworks, CUDA ou regras de decisão.

## Landing page

A página pública adota uma linguagem visual de alto contraste, tipografia forte,
muito espaço, demonstrações curtas e seções numeradas, inspirada na clareza da
Lambda sem copiar marca, layout, imagens ou texto.

Estrutura:

1. Hero com promessa de preparação rápida de vídeos e imagens para campanhas.
2. Benefícios: fluxo simples, processamento híbrido, privacidade e escala.
3. Como funciona em três passos: carregar, escolher, baixar.
4. Canais suportados: Meta, Google e TikTok.
5. Segurança e privacidade com afirmações verificáveis, sem prometer inviolabilidade.
6. Comparação transparente dos três planos.
7. Perguntas frequentes sobre cotas, retenção, local/cloud e cancelamento.
8. CTA para checkout Hubla e acesso de assinantes.

Copy inicial:

- Título: “Prepare seus criativos. Publique com confiança.”
- Subtítulo: “Processe vídeos e imagens em um fluxo rápido, privado e pronto
  para suas campanhas — no seu dispositivo ou na nuvem.”
- CTA principal: “Escolher meu plano”.
- CTA secundário: “Ver como funciona”.

Não serão usadas alegações de aprovação garantida, evasão garantida, segurança
absoluta ou resultados não demonstrados. Termos, privacidade, política de uso
justo, cancelamento e suporte ficam acessíveis antes do checkout.

## Observabilidade e operação

Métricas: conversão por plano, webhook válido/inválido, atraso de eventos,
assinaturas por status, bloqueios, reservas de cota, reconciliações, uso por
tipo de mídia e escolha local/cloud. Identificadores externos são tokenizados
nos logs. Alertas cobrem crescimento de webhooks inválidos, divergência Hubla,
contadores negativos e falha de bloqueio.

## Critérios de aceitação

- Evento duplicado ou fora de ordem não duplica assinatura nem consumo.
- Dez uploads paralelos no último slot permitem exatamente um aceite.
- Retry multipart e refresh não consomem nova unidade.
- Cancelado acessa até o período pago; inativo/vencido não cria novos trabalhos.
- Indisponibilidade Hubla preserva somente acesso pago ainda vigente.
- Workers recusam job cujo acesso foi bloqueado após enfileiramento.
- Landing apresenta planos e checkout sem expor detalhes internos.
- Local, cloud e automático respeitam a mesma assinatura e o mesmo ledger.
- Testes cobrem webhook adulterado, replay, refund, upgrade, downgrade e virada
  do ciclo mensal.

## Fora de escopo inicial

- Cobrança proporcional automática em upgrade/downgrade, até a Hubla confirmar
  o comportamento desejado para os produtos configurados.
- Planos anuais, cupons, afiliados e cobrança por excedente.
- Garantia de disponibilidade ou aprovação em plataformas de anúncios.
