#!/bin/zsh
set -euo pipefail

project_dir="${0:A:h:h}"
app_path="$project_dir/dist/Hide Ads.app"
dmg_path="$project_dir/dist/Hide Ads Offline.dmg"

if [[ ! -d "$app_path" ]]; then
  echo "Aplicativo ausente: $app_path" >&2
  exit 1
fi

rm -f "$dmg_path"
hdiutil create \
  -volname "Hide Ads Offline" \
  -srcfolder "$app_path" \
  -ov \
  -format UDZO \
  "$dmg_path"

echo "DMG criado em: $dmg_path"
