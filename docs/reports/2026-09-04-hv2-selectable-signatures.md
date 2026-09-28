# HV2 — perfis de assinatura selecionáveis (local)

## Escopo

O administrador pode escolher `lsb_dct` ou `dct_qim_ecc` acima do modo LSB.
O padrão é `classic`; o botão “Usar LSB clássico” retorna ao fluxo existente.
O servidor remove os cards do HTML de usuários comuns e rejeita solicitações
experimentais desses usuários com HTTP 403. O identificador escolhido e os
parâmetros resolvidos pelo servidor são persistidos no job.

Os perfis implementam **assinaturas de teste**, não medem evasão de modelos
nem garantem retenção após processamento por serviços externos.

| Perfil | Parâmetros visuais fixos |
|---|---|
| LSB + DCT | Cloak 0,8, 1 bit, seed 22; coeficiente DCT (3,2) em blocos 8×8; QIM 40; seed 20260903; payload `HV2LSBD1`; 1 réplica, sem ECC |
| DCT/QIM + ECC | Sem LSB; DCT (3,2) em blocos 8×8; QIM 64; seed 20260904; payload `HV2QIME1` + CRC32; Hamming(7,4); 5 réplicas |

Ambos usam H.264 `medium`, CRF 18, yuv420p e faststart. Mantêm as dimensões
e a taxa de quadros da entrada. Áudio e metadados são opções independentes;
mudá-los diferencia o arquivo do experimento original. OCR/Face/ruído visual
adicional são desativados nos perfis fechados. Vídeos sem capacidade suficiente
de blocos falham explicitamente, sem trocar silenciosamente de método.

Cada saída é validada após os metadados. A assinatura é lida em até 48 frames,
com votação temporal, votação espacial e CRC no perfil ECC. Percentuais
históricos dos cards não são usados como resultados dos novos jobs.

## Verificação realizada

- TDD: teste de persistência falhou antes da implementação; teste de isolamento
  da seleção por módulo e de relatório de assinatura também falharam antes das correções.
- 8 testes Python dos perfis: contrato, autorização, filtragem HTML, ECC,
  recuperação de assinatura, ausência de falso positivo em frame cinza,
  capacidade mínima e codificação real com áudio.
- Regressão do pipeline clássico em streaming: passou.
- 47 testes JavaScript: passaram.
- Navegador autenticado: seleção exclusiva, payload correto, detalhes por clique
  e teclado sem mudar perfil, bloqueio/desbloqueio de controles, troca de módulo,
  retorno ao clássico e viewport de 390 px: passaram.
  A revisão encontrou controles espelhados de OCR/Face no HV1 que podiam
  permanecer marcados após a normalização do HV2. Um teste de navegador
  reproduziu a divergência e passou depois de sincronizar as duas cópias.
- Leitura dos controles originais: 0,78125 no LSB+DCT e 1,0 + CRC válido no ECC,
  iguais ao relatório do experimento de 03/09/2026.
- Fluxo real com vídeo sintético de 1 segundo (320×240, áudio AAC):
  - `cc4234c0-a5bb-4997-8065-fa8f81c58ef8`: LSB+DCT, completed, 11.807 bytes.
  - `1f36e2e0-6698-4932-9c01-70896102faba`: ECC, completed, 13.545 bytes.
  Ambos recuperaram a assinatura. Os downloads foram decodificados integralmente
  com FFmpeg, sem erros, e o áudio foi preservado.

## Limites

Um teste sintético e um vídeo histórico não representam todos os vídeos.
Os perfis não são níveis de eficácia universal. Recodificação, escala, corte,
quadros saturados e outras transformações podem degradar a assinatura.
Não foram alterados serviços online, nem feitos commit ou push.

## Correção da fronteira de HTML administrativo

Resultado: **fixed**. A montagem estática raiz podia servir o template bruto
por caminhos como `/css/%2e%2e/index.html`, contornando a rota autenticada.
O invariante é que templates HTML só sejam entregues pelas rotas explícitas,
com autenticação e filtragem por papel; arquivos públicos continuam públicos.

Foi adicionada `backend/auth/public_assets.py`, que bloqueia `.html` e `.htm`
no caminho resolvido pelo próprio StaticFiles (inclusive aliases de caminho).
`backend/main.py` usa essa classe e mantém `/login.html` como rota explícita.
O teste `tests/test_public_assets.py` usa a montagem real da aplicação.

Verificação ordenada:

1. Importação e teste pela aplicação real no contêiner: passaram; antes da
   correção quatro variantes entregavam HTML e faziam o teste falhar.
2. No servidor aplicado, `curl --path-as-is` para os aliases de index e admin
   retornou HTTP 404. Login e CSS retornaram HTTP 200. Readiness: `ready=true`.
3. Revisão independente verificou variantes codificadas, dot segments e
   preservação byte a byte de 24 assets não HTML. O teste dessa revisão usou
   outra versão de Starlette, por isso foi complementado com os testes no
   contêiner e HTTP real descritos acima.
4. `node --test tests/test_*frontend.js`: 47 testes passaram;
   `python3 scripts/verify_frontend_release.py`: passou;
   `git diff --check`: passou. Testes no contêiner: 8 dos perfis, 1 do
   streaming clássico e 1 da fronteira estática passaram.

Permanecem avisos preexistentes de depreciação do FastAPI (`on_event`);
essa migração não fez parte do escopo. Nenhum teste afirma eficácia universal
ou sucesso em vídeos arbitrários.
