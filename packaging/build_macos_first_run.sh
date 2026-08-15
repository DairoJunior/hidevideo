#!/bin/zsh
set -euo pipefail

project_dir="${0:A:h:h}"
cd "$project_dir"

export PYINSTALLER_CONFIG_DIR="$project_dir/build/pyinstaller-cache"
export MPLCONFIGDIR="$project_dir/build/matplotlib-cache"
mkdir -p "$PYINSTALLER_CONFIG_DIR" "$MPLCONFIGDIR"

python_bin="$project_dir/.venv/bin/python"
[[ -x "$python_bin" ]] || python_bin="$project_dir/venv/bin/python"
[[ -x "$python_bin" ]] || { print -u2 "Ambiente virtual ausente (.venv ou venv)"; exit 1; }

"$python_bin" -m PyInstaller \
  --noconfirm \
  --clean \
  packaging/pyinstaller/macos_first_run.spec

echo "Aplicativo criado em: $project_dir/dist/Hide Ads First Run.app"
