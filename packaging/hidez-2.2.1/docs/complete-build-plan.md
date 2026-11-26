# HIDE-Z 2.2.1 completo

Base escolhida: HIDE-Z 2.2.1 - Projeto e Instaladores. O aplicativo instalado permanece intacto.

Requisitos: preservar o editor 2.2.1, integrar Hide Image 1 e 2 ao motor Python completo, incluir os oito modelos e gerar pacotes acima de 1.000.000.000 bytes para darwin-arm64, darwin-x64 e win32-x64. Não publicar nem substituir a instalação atual.

- [x] Conferir a base: os instaladores existentes contêm modelos desativados, sem executável Python nem chamadas de processamento.
- [x] Implementar e testar o contrato entre editor e motor: entrada original JPEG/PNG/WebP, limites distintos de entrada e saída, caminhos confinados ao pacote, arquitetura correta, erros e cancelamento.
- [x] Conectar os controles existentes ao processamento autorizado de fotos, preservando as reservas de exportação e os recursos do plano.
- [x] Adaptar o empacotamento para exigir motor e modelos verificados por plataforma, incluindo FFmpeg também no Mac Intel.
- [x] Gerar o pacote completo Apple Silicon em ZIP e verificar o motor real, conteúdo e assinatura local.
- [x] Preparar a matriz de compilação nativa para GitHub Actions, com início condicionado a um segundo commit explícito.
- [x] Gerar os DMGs Apple Silicon e Intel em hosts Mac nativos, verificar assinatura e imagens e baixar as cópias com SHA-256 conferido.
- [x] Gerar o instalador NSIS Windows x64 em host Windows, após processar fotos com os dois motores e passar pela integração do editor.
- [x] Corrigir os caminhos Unicode do motor Windows e a inspeção de arquivos aninhados no ASAR. Executar novamente as verificações nativas antes de empacotar.
- [x] Documentar as execuções, os limites da validação e os arquivos finais. Preservar o aplicativo em uso e a branch principal.

Verificação: testes de integração de IPC e arquivos, teste do motor real com diretório temporário isolado, inventário e hashes dos modelos, assinatura local do pacote Mac e tamanho do instalador. A simples presença dos modelos ou o tamanho do arquivo não demonstram que os motores funcionam.
