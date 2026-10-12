# Empacotamento local

## Opção 1 — macOS totalmente offline

O pacote contém o frontend, backend, runtime Python, ffmpeg e todos os pesos
declarados em `model_manifest.json`. Ele não contém arquivos de
`backend/uploads` nem `backend/jobs`.

Dados criados pelo aplicativo ficam em:

```text
~/Library/Application Support/Hide Ads/
```

Build local em um Mac Apple Silicon:

```bash
venv/bin/python -m pip install -r packaging/requirements-build-macos.txt
./packaging/build_macos.sh
./packaging/create_dmg.sh
```

Artefatos esperados:

```text
dist/Hide Ads.app
dist/Hide Ads Offline.dmg
```

O `.app` local não precisa de notarização para desenvolvimento. Distribuição
para outros Macs sem alertas do Gatekeeper exige Developer ID, hardened runtime,
assinatura de todos os binários aninhados e notarização Apple.

## Windows

O pacote Windows deve ser construído em Windows x64. PyInstaller não gera um
executável Windows corretamente a partir do macOS. A receita correspondente
será adicionada depois que o pacote offline macOS estiver validado.

## Opção 2 — preparação na primeira execução

É uma receita separada e não altera o pacote offline. Ela contém o mesmo
runtime e baixa/verifica os mesmos 18 artefatos no primeiro uso, guardando-os em
`~/Library/Application Support/Hide Ads/models`.

```bash
./packaging/build_macos_first_run.sh
./packaging/create_dmg_first_run.sh
```

Artefatos esperados:

```text
dist/Hide Ads First Run.app
dist/Hide Ads First Run.dmg
```

### Distribuição assinada e notarizada

Requer uma conta Apple Developer, um certificado `Developer ID Application`
instalado no Chaves e um perfil do `notarytool` salvo no Chaves:

```bash
xcrun notarytool store-credentials hidevideo-notary \
  --apple-id "SEU_APPLE_ID" --team-id "SEU_TEAM_ID" --password "SENHA_ESPECIFICA_DO_APP"

export MACOS_SIGN_IDENTITY="Developer ID Application: SUA EMPRESA (TEAMID)"
export MACOS_NOTARY_PROFILE="hidevideo-notary"
./packaging/sign_and_notarize_macos.sh
```

O script falha antes de modificar o pacote se o certificado ou o perfil não
existirem, ativa hardened runtime, assina o `.app` e o `.dmg`, envia à Apple,
anexa o ticket e executa as validações finais do Gatekeeper.
