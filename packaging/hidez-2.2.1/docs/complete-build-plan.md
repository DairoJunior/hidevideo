# HIDE-Z 2.2.1 completo

Base escolhida: HIDE-Z 2.2.1 - Projeto e Instaladores. O aplicativo instalado permanece intacto.

Requisitos: preservar o editor 2.2.1, integrar Hide Image 1 e 2 ao motor Python completo, incluir os oito modelos e gerar pacotes acima de 1.000.000.000 bytes para darwin-arm64, darwin-x64 e win32-x64. Não publicar nem substituir a instalação atual.

- [x] Conferir a base: os instaladores existentes contêm modelos desativados, sem executável Python nem chamadas de processamento.
- [x] Implementar e testar o contrato entre editor e motor: entrada original JPEG/PNG/WebP, limites distintos de entrada e saída, caminhos confinados ao pacote, arquitetura correta, erros e cancelamento.
- [x] Conectar os controles existentes ao processamento autorizado de fotos, preservando as reservas de exportação e os recursos do plano.
- [x] Adaptar o empacotamento para exigir motor e modelos verificados por plataforma, incluindo FFmpeg também no Mac Intel.
- [x] Gerar o pacote completo Apple Silicon em ZIP e verificar o motor real, conteúdo e assinatura local.
- [x] Preparar a matriz de compilação nativa para GitHub Actions, com início condicionado a um segundo commit explícito.
- [ ] Montar e verificar cada artefato com os componentes nativos disponíveis. Registrar explicitamente qualquer alvo bloqueado por falta de dependências ou ambiente nativo.

Verificação: testes de integração de IPC e arquivos, teste do motor real com diretório temporário isolado, inventário e hashes dos modelos, assinatura local do pacote Mac e tamanho do instalador. A simples presença dos modelos ou o tamanho do arquivo não demonstram que os motores funcionam.
