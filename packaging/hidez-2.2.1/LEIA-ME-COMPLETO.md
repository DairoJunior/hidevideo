# HIDE-Z 2.2.1 com motores completos

## Nova geração de 27/11/2026

Os três destinos foram recompilados na [execução 46093147536](https://github.com/DairoJunior/hidevideo/actions/runs/46093147536), concluída com sucesso. Instruções e downloads: [nova entrega](docs/refresh-2026-11-27.md). Esta geração foi entregue por links do GitHub; a cópia automática dos novos binários para o Mac foi bloqueada. Os arquivos locais e resultados abaixo pertencem à geração anterior.

Base escolhida: `HIDE-Z 2.2.1 - Projeto e Instaladores/Projeto`. A pasta original e o aplicativo instalado foram preservados.

## Instaladores gerados

Os três destinos foram compilados e verificados em máquinas nativas. Os arquivos finais ficam em `instaladores-completos/`, acompanhados de SHA-256. Cada instalador contém mais de 1.000.000.000 bytes.

| Computador | Instalador |
| --- | --- |
| Mac com chip Apple | `HIDE-Z-2.2.1-completo-macos-arm64.dmg` |
| Mac com processador Intel | `HIDE-Z-2.2.1-completo-macos-x64.dmg` |
| Windows x64 | `HIDE-Z-Preview-2.2.1-windows-x64.exe` |

O aplicativo usa o nome **HIDE-Z Preview**, separado da instalação atual. Os pacotes Mac têm assinatura local ad-hoc e não foram notarizados pela Apple. O instalador Windows não tem assinatura comercial. A instalação interativa e a interface real ainda precisam de validação nos computadores de destino.

## Conteúdo e mudanças

- Editor comercial da base 2.2.1, com autenticação, recursos do plano e reservas de exportação preservados.
- Hide Image 1 e Hide Image 2 habilitados no manifesto e ligados ao Python incluído no pacote, com oito modelos conferidos por SHA-256.
- FFmpeg e FFprobe nativos incluídos; não é necessário instalar Python ou baixar os modelos para processar fotos.
- JPEG, PNG ou WebP original enviado ao motor antes dos ajustes de cor, rotação e suavização do editor.
- Entrada dos motores limitada a 20 MiB, 40 MP e 8192 pixels por lado. A edição padrão mantém os limites anteriores de 48 MP e 16384 pixels.
- Cancelamento durante leitura, fila, autorização e execução, com limpeza de temporários.
- Caminhos com acentos e caracteres não ASCII tratados no Windows, inclusive na leitura dos modelos ONNX.

Os motores de imagem processam localmente. Autenticação e verificação dos recursos do plano continuam dependendo do serviço da base.

## Reconstruir

A receita completa é `ci/hidez-complete-installers.yml`. As fontes estão na branch privada `codex/hidez-2.2.1-complete-installers` de `DairoJunior/hidevideo`, sob `packaging/hidez-2.2.1`.

A alteração das fontes não inicia outra compilação. Somente uma alteração posterior em `ci/run.json` dispara a matriz de três destinos. Consulte `ci/README.md` antes de iniciar outra execução.

Cada destino prepara FFmpeg/FFprobe e os modelos, congela o Python nativo, processa fotos com os dois modos sem rede, executa os testes de integração e gera o instalador. Mac Intel usa PyTorch 2.2.2/NumPy 1.26.4; os outros destinos usam PyTorch 2.8.0/NumPy 2.0.2. O perfil Intel foi validado no Mac Intel nativo.

O ZIP Apple Silicon anterior em `artifacts-final/` continua disponível como entrega alternativa. Os DMGs em `instaladores-completos/` são as imagens finais geradas na nuvem.

Resultados, limitações e execuções de origem: `docs/validation.md`. Inventário dos arquivos finais: `docs/installers.json`.
