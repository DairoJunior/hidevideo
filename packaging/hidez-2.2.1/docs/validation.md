# Verificação dos instaladores completos

Data: 26/11/2026. Base do editor: HIDE-Z 2.2.1. Os três instaladores foram gerados em máquinas nativas.

## Compilações de origem

| Destino | Execução | Job | Resultado |
| --- | --- | --- | --- |
| Mac Apple Silicon | [45763076232](https://github.com/DairoJunior/hidevideo/actions/runs/45763076232) | 139717413016 | Sucesso |
| Mac Intel | [45763076232](https://github.com/DairoJunior/hidevideo/actions/runs/45763076232) | 139717413267 | Sucesso |
| Windows x64 | [45766298055](https://github.com/DairoJunior/hidevideo/actions/runs/45766298055) | 139727910851 | Sucesso |

Os dois jobs Mac usam o commit `516559f503fc02b14deae39002f38d07f7ad1412`. A execução compartilhada aparece com falha por uma tentativa Windows anterior, sem invalidar os dois jobs Mac concluídos. O Windows final usa `c0de10f10f99a4759ef10adc9efdefee6ab273dd`, com correções de caminhos Unicode e leitura do ASAR no Windows. As correções específicas de Windows não exigiram outra compilação Mac.

## Confirmado em cada destino

- Python congelado nativo, executável da arquitetura correta e oito modelos com tamanhos e SHA-256 canônicos.
- Hide Image 1 e Hide Image 2 executados no perfil rápido, sem rede, sobre imagem sintética: saída PNG com a mesma resolução e pixels efetivamente alterados. Evidências numéricas em `docs/native-build-evidence.json`.
- Integração entre IPC real, autorização, reserva de uso, motor congelado e entrega de arquivo. Os testes também cobrem JPEG original, limites, erros, cancelamento e conteúdo do ASAR.
- FFmpeg/FFprobe incluídos e sua procedência registrada pela receita nativa; verificação de dependências do runtime Mac.
- O instalador excede 1.000.000.000 bytes, com SHA-256 próprio.

No Windows final, a suíte Node registrou 20 casos: 19 aprovados, zero falhas e um caso MP4 ignorado por exigir ferramentas de teste em seu caminho específico. O processamento real das fotos e sua integração passaram. O executável e os modelos também foram copiados para um diretório realmente Unicode e executados de lá, além dos testes unitários de leitura/gravação de imagens Unicode.

## Mac e conferência de transporte

Os aplicativos Mac passaram por `codesign --verify --deep --strict` durante a montagem. Os DMGs foram criados e verificados com `hdiutil` nos runners, e os dois DMGs baixados também passaram por `hdiutil verify` neste Mac. O ZIP externo de transporte e o DMG interno foram conferidos por SHA-256 e CRC.

O ZIP Apple Silicon anterior foi preservado. Sua extração usa `--norsrc` para evitar metadados do Finder/provedor de arquivos que podem invalidar a assinatura de uma pasta `.app` retida. A entrega final recomendada é o DMG.

## Limites da validação

- São pacotes de prévia. A assinatura Mac é ad-hoc, sem notarização Apple; não há certificado comercial Windows.
- A instalação interativa e a interface real do Electron não foram operadas. A integração usa o código IPC real com a janela Electron e o serviço de conta substituídos por limites de teste; o motor e a entrega de arquivos são reais.
- Foram testados os dois modos no perfil rápido. Não foi feita uma avaliação completa de qualidade ou desempenho de todos os perfis e formatos de vídeo.
- A suíte comercial ampliada local teve 27 aprovações e 21 falhas de ambiente, por bloqueio `EPERM` ao abrir servidor em `127.0.0.1`. Não representa aprovação completa dessa suíte. Uma repetição local posterior da integração foi interrompida por demora de ambiente; os resultados nativos acima são os usados para a entrega.

## Escopo e custos

As fontes foram mantidas numa branch privada e em uma pasta própria. Não houve release pública, implantação, alteração da instalação em uso nem mudança na branch principal. A franquia de computação disponível permitiu concluir as compilações sem cadastrar cartão. Não foi alterado o orçamento da conta.

Os jobs têm limite de 45 minutos. Os artefatos temporários do GitHub expiram após um dia; as cópias baixadas ficam em `instaladores-completos/`. Alterações de documentação ou fontes não executam outra matriz: o filtro exige alteração explícita em `ci/run.json`.

## Nova geração de 27/11/2026

A execução `46093147536`, commit `c2286ea64a1d4ff9752ec97b468af3f50dc25bf8`, concluiu com sucesso nos três destinos. O primeiro envio Intel falhou por timeout; sua repetição (job `140823002442`) também repetiu e aprovou o processamento e a integração antes de gerar/enviar o DMG. Cada destino registrou 19 testes Node aprovados, zero falhas e um caso MP4 ignorado. A interface e a instalação interativa continuam sem teste. Consulte [evidência e hashes dos arquivos de transporte](refresh-2026-11-27.json) e [downloads](refresh-2026-11-27.md). Não foi possível conferir uma cópia local dos novos binários porque os downloads no navegador não concluíram; as verificações de empacotamento citadas nesta nova geração ocorreram nos runners.
