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
runtime e baixa/verifica os mesmos 14 modelos no primeiro uso, guardando-os em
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
