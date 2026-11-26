# Compilações completas na nuvem

O fluxo `hidez-complete-installers.yml` deve ser instalado em `.github/workflows/hidez-complete-installers.yml` do repositório privado. As fontes desta pasta de projeto ficam em `packaging/hidez-2.2.1` na branch `codex/hidez-2.2.1-complete-installers`.

A preparação das fontes não executa máquinas: o filtro de caminhos só aceita alterações em `packaging/hidez-2.2.1/ci/run.json`. Esse arquivo deve ser criado/alterado num commit posterior, depois da conferência da franquia de Actions. Exemplo de conteúdo: `{"request":"native-installers-2026-11-26"}`.

Em 26/11/2026, os dois jobs Mac da execução `45763076232` e o job Windows final da execução `45766298055` concluíram com sucesso. A franquia disponível foi suficiente, sem cadastro de cartão. As diferenças Windows foram corrigidas e revalidadas em tentativas restritas a esse destino; a receita final volta a incluir os três destinos. Atualizar a receita e a documentação sem alterar `ci/run.json` não inicia outras máquinas.

Os três jobs têm limite individual de 45 minutos e usam máquinas padrão. Sem franquia, a tabela consultada em 26/11/2026 cobra US$ 0,062/min no Mac e US$ 0,010/min no Windows: teto nominal de computação por tentativa de matriz de US$ 6,03, mais armazenamento e eventuais tributos. Não há repetição agendada nem alteração de orçamento da conta. Os artefatos expiram após um dia e devem ser baixados assim que a execução terminar.

O fluxo não publica releases nem modifica produção. Os modelos são baixados de fontes públicas e aceitos apenas quando os hashes coincidem com o inventário. Os oito arquivos e o runtime Python entram em cada instalador; o processamento posterior das fotos ocorre localmente.

Links de referência:
- https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- https://docs.github.com/en/billing/reference/actions-runner-pricing

Os instaladores gerados são prévias para validação, com a mesma autenticação e regras de plano do editor 2.2.1. Para distribuição pública com assinatura comercial/notarização, é necessário o canal de release e as identidades correspondentes.
