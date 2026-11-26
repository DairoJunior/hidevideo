# Verificação dos instaladores completos

Data: 26/11/2026. Base do editor: HIDE-Z 2.2.1. Este documento distingue os resultados locais das compilações ainda pendentes.

## Confirmado no Mac Apple Silicon

- O motor congelado recuperado da instalação existente contém o Python e os oito modelos esperados. Os tamanhos e SHA-256 correspondem ao inventário.
- Hide Image 1 e Hide Image 2 processaram uma imagem sintética no perfil rápido, preservando a resolução e alterando os pixels. A verificação não se limitou ao status dos modelos.
- Os 20 testes focados passaram: validação de entrada, preservação do JPEG, entrega de arquivo, reserva de uso, cancelamento durante autorização/fila/leitura do arquivo e conteúdo do ASAR.
- O aplicativo montado em diretório temporário passou por `codesign --verify --deep --strict`. Uma cópia extraída do ZIP também passou. O ZIP final exclui metadados do Finder/iCloud que podem invalidar essa verificação quando anexados às pastas dos aplicativos auxiliares.
- O ZIP foi conferido por CRC e SHA-256 e contém mais de 1.000.000.000 bytes. O SHA-256 atual e o tamanho exato ficam no arquivo `.zip.json` que acompanha a entrega.
- A assinatura é local (ad-hoc). Não há notarização Apple nem certificado comercial Windows incluído nesta preparação.

## Limitações da verificação local

- A interface real do Electron não foi operada. O teste da integração executa o código IPC real com a janela Electron e o serviço de conta substituídos por limites de teste; usa o motor congelado real e a entrega real de arquivo.
- A suíte comercial ampliada teve 27 aprovações e 21 falhas de ambiente: os casos que precisam abrir servidor local foram bloqueados com `EPERM` em `127.0.0.1`. Não representam uma aprovação completa dessa suíte.
- A criação de DMG foi bloqueada pela indisponibilidade dos serviços de gerenciamento de disco no ambiente. O ZIP contém o aplicativo completo; não equivale a um DMG já gerado.
- O pacote `.app` retido na pasta de trabalho pode receber novamente metadados do provedor de arquivos. A entrega indicada é o ZIP sem esses metadados.

## Windows x64 e Mac Intel

Os binários e instaladores completos desses dois destinos ainda não foram gerados. As receitas exigem host, Python, Node, FFmpeg e executável congelado nativos. O perfil Intel usa PyTorch 2.2.2; o resultado precisa passar pelo processamento real dos dois motores antes de ser oferecido como pronto.

## Compilação nativa no GitHub

`ci/hidez-complete-installers.yml` prepara três máquinas padrão: Windows x64, Mac Intel e Mac Apple Silicon. O código será mantido em `packaging/hidez-2.2.1` numa branch separada do sistema existente. Os jobs não são executados pelo envio das fontes: um segundo commit em `ci/run.json` é necessário para disparar a compilação, após a conferência da franquia/custos da conta.

Cada job verifica os pesos por SHA-256, monta o Python nativo, processa uma foto com os dois motores sem rede, testa a integração e só depois gera o instalador. Os jobs têm limite de 45 minutos e os artefatos ficam disponíveis por um dia. Não há publicação de release, implantação nem acesso a segredos de produção.
