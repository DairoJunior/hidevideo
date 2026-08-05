#!/bin/zsh
set -euo pipefail

project_dir="${0:A:h:h}"
cd "$project_dir"

export PYINSTALLER_CONFIG_DIR="$project_dir/build/pyinstaller-cache"
export MPLCONFIGDIR="$project_dir/build/matplotlib-cache"
mkdir -p "$PYINSTALLER_CONFIG_DIR" "$MPLCONFIGDIR"

venv/bin/python packaging/stage_offline_resources.py \
  --destination build/offline-resources \
  --download-missing

venv/bin/python -m PyInstaller \
  --noconfirm \
  --clean \
  packaging/pyinstaller/macos.spec

echo "Aplicativo criado em: $project_dir/dist/Hide Ads.app"
