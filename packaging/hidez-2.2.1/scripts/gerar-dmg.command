#!/bin/zsh
set -eu
task_root="$(cd "$(dirname "$0")/.." && pwd -P)"
task_zip="$task_root/artifacts-final/HIDE-Z-2.2.1-completo-macos-arm64.zip"
task_output="$task_root/artifacts-final/HIDE-Z-2.2.1-completo-macos-arm64.dmg"
if [[ ! -f "$task_zip" ]]; then
  echo 'O ZIP completo do Mac precisa estar em artifacts-final.'
  exit 1
fi
if [[ -e "$task_output" ]]; then
  echo 'Já existe um DMG neste destino. Preserve o arquivo antes de criar outro.'
  exit 1
fi
task_stage="$(mktemp -d /tmp/hidez-dmg.XXXXXX)"
trap 'rm -rf -- "$task_stage"' EXIT
/usr/bin/ditto -x -k --norsrc "$task_zip" "$task_stage"
task_app="$task_stage/HIDE-Z-2.2.1-completo-macos-arm64.app"
/usr/bin/codesign --verify --deep --strict "$task_app"
/bin/mv "$task_app" "$task_stage/HIDE-Z Preview.app"
/bin/ln -s /Applications "$task_stage/Applications"
/usr/bin/hdiutil create -srcfolder "$task_stage" -volname 'HIDE-Z Preview' -fs HFS+ -format UDZO "$task_output"
/usr/bin/hdiutil verify "$task_output"
/usr/bin/shasum -a 256 "$task_output" > "$task_output.sha256"
echo "DMG criado: $task_output"
