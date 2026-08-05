#!/bin/zsh
set -euo pipefail

project_dir="${0:A:h:h}"
app_path="$project_dir/dist/Hide Ads First Run.app"
dmg_path="$project_dir/dist/Hide Ads First Run.dmg"

if [[ ! -d "$app_path" ]]; then
  echo "Aplicativo ausente: $app_path" >&2
  exit 1
fi

rm -f "$dmg_path"
hdiutil create \
  -volname "Hide Ads First Run" \
  -srcfolder "$app_path" \
  -ov \
  -format UDZO \
  "$dmg_path"

echo "DMG criado em: $dmg_path"
