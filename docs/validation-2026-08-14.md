# Validação da fase híbrida — 2026-08-14

> **Nota histórica — este é o registro de medição da fase híbrida, de 14 de agosto de 2026.**
> Tudo aqui foi levantado contra o monólito FastAPI, o frontend legado em `frontend/` e uma
> RTX A4500 que não está mais no caminho: hoje o processamento roda na Beam
> (`engine/beam_app.py`, `RTX4090`), a API de controle é o serviço Go em `go/` e a interface é
> a SPA em `webapp/`. Nada disto foi reexecutado contra esses três — a seção "Cache seguro",
> por exemplo, descreve `frontend/service-worker.js`, e a SPA não registra service worker
> nenhum. Portanto isto não vale como aceite do sistema atual. Para o estado corrente, veja
> `docs/plans/rebuild-spa-go-beam.md`, e para a medição do sistema atual veja
> `docs/validation-2026-08-29.md`, que é o sucessor deste registro.

## Cache seguro

- Cache Storage contém somente CSS e JavaScript públicos com hash de conteúdo.
- HTML, autenticação, APIs, uploads, downloads, resultados e URLs assinadas do
  R2 permanecem fora do cache (`private, no-store` ou rede direta).
- O service worker não guarda respostas opacas e remove versões antigas.
- Logout limpa apenas os caches de apresentação do HideVideo.

## Carga local

Execução com 30 usuários temporários distintos, cinco rodadas por usuário:

- 480 requisições;
- 480 sucessos e zero erros;
- média: 77,1 ms;
- p95: 592,3 ms;
- máximo: 602,6 ms;
- duração total: 1,29 s.

Os usuários temporários foram removidos do PostgreSQL após o teste.

## Mídia real na RTX A4500

Aceitação com MP4 H.264/AAC e PNG decodificáveis; todas as saídas foram
validadas por `ffprobe` ou OpenCV:

| Módulo | Resultado | Tempo da amostra |
|---|---:|---:|
| Hide Video 1 | passou | 12,10 s |
| Hide Video 2 | passou | 0,48 s |
| Hide Video 3 | passou | 1,63 s |
| Hide Video 4 | passou | 4,80 s |
| Hide Image 1 | passou | 0,26 s |
| Hide Image 2 | passou | 7,48 s |

Essa aceitação confirma o fluxo técnico e os codecs; não representa benchmark
de vídeos de 300 MB nem garantia de comportamento de plataformas externas.

## Desktop macOS

- `.app` Apple Silicon gerado com PyInstaller e verificado por `codesign`.
- DMG de primeira execução gerado e checksum validado pelo `hdiutil`.
- Pipeline fail-closed de Developer ID, hardened runtime, notarização, staple e
  Gatekeeper disponível em `packaging/sign_and_notarize_macos.sh`.
- Notarização pública pendente: nenhum certificado `Developer ID Application`
  está instalado no Chaves desta máquina.

## Regressão

- Python: 200 testes e 30 subtestes aprovados.
- Service worker: 3 testes Node aprovados.
