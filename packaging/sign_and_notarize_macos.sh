#!/bin/zsh
set -euo pipefail

project_dir="${0:A:h:h}"
app_path="${1:-$project_dir/dist/Hide Ads First Run.app}"
dmg_path="${2:-$project_dir/dist/Hide Ads First Run.dmg}"
entitlements="$project_dir/packaging/macos-hardened.entitlements"

: "${MACOS_SIGN_IDENTITY:?Defina MACOS_SIGN_IDENTITY com o certificado Developer ID Application}"
: "${MACOS_NOTARY_PROFILE:?Defina MACOS_NOTARY_PROFILE com o perfil salvo pelo notarytool}"

[[ -d "$app_path" ]] || { print -u2 "Aplicativo ausente: $app_path"; exit 1; }
security find-identity -v -p codesigning | grep -Fq "$MACOS_SIGN_IDENTITY" || {
  print -u2 "Certificado não instalado no chaveiro: $MACOS_SIGN_IDENTITY"
  exit 1
}
xcrun notarytool history --keychain-profile "$MACOS_NOTARY_PROFILE" >/dev/null

# PyInstaller possui binários e bibliotecas aninhados. A assinatura profunda
# garante que todos recebam timestamp e hardened runtime antes do bundle.
codesign --force --deep --strict --verbose=2 \
  --sign "$MACOS_SIGN_IDENTITY" \
  --options runtime \
  --timestamp \
  --entitlements "$entitlements" \
  "$app_path"

codesign --verify --deep --strict --verbose=2 "$app_path"
spctl --assess --type execute --verbose=2 "$app_path"

"$project_dir/packaging/create_dmg_first_run.sh"
codesign --force --verbose=2 --timestamp --sign "$MACOS_SIGN_IDENTITY" "$dmg_path"
xcrun notarytool submit "$dmg_path" \
  --keychain-profile "$MACOS_NOTARY_PROFILE" \
  --wait
xcrun stapler staple "$app_path"
xcrun stapler staple "$dmg_path"
xcrun stapler validate "$app_path"
xcrun stapler validate "$dmg_path"
spctl --assess --type open --context context:primary-signature --verbose=2 "$dmg_path"

print "Assinatura, notarização e validação concluídas: $dmg_path"
