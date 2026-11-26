# HIDE-Z 2.2.1 com motores completos

Base: `HIDE-Z 2.2.1 - Projeto e Instaladores/Projeto`.

O arquivo de ajustes deve ser extraído sobre uma cópia dessa base. Os modelos, dependências npm e arquivos oficiais do Electron existentes na base continuam sendo utilizados. O pacote de ajustes contém os arquivos novos/modificados, as fontes do motor, os testes e os registros da verificação.

## O que mudou

- Hide Image 1 e Hide Image 2 habilitados no manifesto e ligados ao processamento Python.
- Os motores recebem o JPEG, PNG ou WebP original. Os ajustes de cor, rotação e suavização do editor são aplicados ao resultado.
- Entrada dos motores: até 20 MiB, 40 MP e 8192 pixels por lado. A edição padrão mantém os limites anteriores de 48 MP/16384 pixels.
- Cancelamento funciona também enquanto a solicitação aguarda a fila ou a autorização.
- O empacotamento exige executável nativo da arquitetura certa e compara os oito modelos com seus hashes de referência. Cada artefato precisa exceder 1.000.000.000 bytes.

## Mac Apple Silicon

`artifacts-final/HIDE-Z-2.2.1-completo-macos-arm64.zip` contém o aplicativo completo, assinado localmente. Extraia o ZIP para obter o `.app`. Ele mantém o nome e o canal **HIDE-Z Preview**, a autenticação e os recursos do plano da base 2.2.1. Não foi notarizado pela Apple.

O ambiente de execução não disponibiliza os frameworks de gerenciamento de disco usados para gerar DMG. Para criar a imagem no Terminal normal do Mac, abra `scripts/gerar-dmg.command`. O aplicativo completo já está preservado em `artifacts-final` neste projeto. Esse comando só prepara a imagem; não substitui a instalação em uso.

Para reconstruir com o Electron local e o motor já preparado:

```sh
python3 scripts/package-mac-complete.py arm64 --electron-zip "/caminho/real/electron-v45.4.1-darwin-arm64.zip" --output-dir artifacts-novo
```

## Windows x64

É necessário gerar o motor no Windows x64. Use Python 3.11 x64 em um ambiente separado:

```powershell
py -3.11 -m venv .venv-engine
.\.venv-engine\Scripts\python -m pip install -r requirements-engine.txt
.\.venv-engine\Scripts\python scripts\prepare-complete-engine.py win32-x64
cd standalone\release
npm ci --ignore-scripts
$env:HIDEZ_SERVICE_ORIGIN="https://api.hidevideo.pro"
npm run installer:win:x64
```

Depois, execute os testes nativos e de instalação nesse Windows. O executável Windows completo ainda não foi gerado neste ambiente.

## Mac Intel

É necessário um Python e um Node x64, e um par estático FFmpeg/FFprobe x64 adequado para distribuição. O perfil do motor usa PyTorch 2.2.2 e NumPy 1.26.4 porque PyTorch 2.8 não fornece wheels oficiais para Mac Intel. Esse perfil precisa de validação nativa; não foi executado aqui.

```sh
python3.11 -m venv .venv-engine
.venv-engine/bin/python -m pip install -r requirements-engine-mac-intel.txt
.venv-engine/bin/python scripts/prepare-complete-engine.py darwin-x64
cd standalone/release
npm ci --ignore-scripts
HIDEZ_SERVICE_ORIGIN=https://api.hidevideo.pro HIDEZ_FFMPEG_BUILD_CACHE="/caminho/real/ffmpeg-estatico-x64" npm run installer:mac:x64
```

O script do PyInstaller usa a arquitetura `x86_64`; os nomes dos destinos do instalador continuam usando `x64`.

## Verificar

```sh
node scripts/build-locales.cjs --check
node --test tests/hidez-complete-engine.test.cjs tests/hidez-complete-desktop.test.cjs tests/hidez-photo-cancel.test.cjs tests/hidez-product.test.cjs tests/hidez-release.test.cjs
```

O teste de integração nativo exige `standalone/release/native-engines/PLATAFORMA-ARQUITETURA/image-engine` com seu `manifest.json`, executável e modelos. Em Apple Silicon, o motor completo usado nesta montagem foi recuperado do aplicativo instalado, sem alterar essa instalação. Para reutilizar o pacote gerado, copie `Contents/Resources/image-engine` do novo `.app` para `standalone/release/native-engines/darwin-arm64/image-engine`.

Detalhes e limitações da verificação ficam em `docs/validation.md`.
