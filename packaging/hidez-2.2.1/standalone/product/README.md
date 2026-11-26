# Editor HIDE-Z 2.2

O editor usa o Electron oficial para processar os arquivos no computador. Na distribuição direta, a conta no portal libera os controles previstos no plano. O token de sessão permanece em memória. Uma reserva no serviço controla a exportação e o limite de tamanho do arquivo. A mídia permanece local.

## Edição

- Adicione até 30 arquivos por lote. Ajuste luminosidade, contraste e volume do vídeo. Importe áudio ou use o White Script para gerar uma narração com as vozes instaladas.
- Com o recurso de suavização facial, mova o controle e use **Ver suavização neste quadro** para inspecionar o resultado. O detector frontal da biblioteca pico localiza rostos e o editor mescla uma camada suave com bordas graduais sobre cada rosto. A intensidade zero desliga o efeito. Perfis, oclusões, pouca luz e rostos pequenos podem impedir a detecção. Quando nenhum rosto é detectado no arquivo, o aplicativo informa o problema e cancela a reserva.
- Com o estúdio de imagens, adicione fotos JPEG, PNG ou WebP, gire a imagem e inspecione a prévia. A exportação gera um PNG. Luminosidade, contraste e suavização seguem os respectivos recursos do plano. Animações importadas como fotos usam apenas o primeiro quadro. O limite técnico é de 48 megapixels e 16.384 pixels por lado.
- Cada foto ou vídeo concluído usa uma exportação da mesma cota do plano. O saldo extra segue a preferência cadastrada na área do cliente. Interromper o processamento antes da conclusão libera a reserva. Os arquivos têm nomes numerados em Downloads. Na edição da Mac App Store, o usuário escolhe o destino.

O vídeo preserva as dimensões originais, prioriza MP4 e usa WebM quando necessário. O processamento ocorre em tempo real com até 30 quadros por segundo. As vozes fornecidas pela Apple têm restrições para uso comercial. Para campanhas, importe uma narração própria ou com direitos comerciais. [Licença do macOS, seção 2.F](https://www.apple.com/legal/sla/docs/macOSGoldenGate.pdf#page=3)

O aplicativo inclui o detector frontal pico.js e o modelo facefinder sob a licença MIT. O instalador contém o texto da licença e as revisões de origem. [Atribuição](pico/NOTICE.txt)

## Verificação

Na raiz do projeto, execute `npm ci` e `node --test tests/hidez-product.test.cjs tests/hidez-release.test.cjs`. Para o teste integrado, defina `HIDEZ_ELECTRON_BINARY` como o executável oficial do Electron e rode `node --test tests/hidez-desktop-flow.test.cjs`. O teste exige FFmpeg, ffprobe e uma voz portuguesa ou inglesa instalada. Usa uma base temporária, arquivos sintéticos e um retrato público da NASA. A variável opcional `HIDEZ_DESKTOP_QA_OUTPUT` grava exemplos das saídas e as medições de pixels em uma pasta de sua escolha.

Consulte os procedimentos dos [instaladores](../release/README.md) e do [serviço de contas](../commerce/README.md).
