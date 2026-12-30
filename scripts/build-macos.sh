#!/usr/bin/env bash
# Build a native macOS .app and a drag-to-Applications DMG on macOS.
set -euo pipefail

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
default_version="$(sed -nE 's/^__version__ = "([^"]+)"/\1/p' "$project_root/src/whatsapp_capitalize/__init__.py" | head -n 1)"
version="${1:-$default_version}"
if [[ -z "$version" ]]; then
  echo "Could not determine version from src/whatsapp_capitalize/__init__.py." >&2
  exit 1
fi
target_arch="${TARGET_ARCH:-$(uname -m)}"
venv_dir="$project_root/.venv-macos"
release_dir="$project_root/dist/macos"
app_path="$release_dir/WhatsAppCapitalize.app"
dmg_path="$release_dir/WhatsAppCapitalize-${version}-macos-${target_arch}.dmg"
stage_dir=""
iconset_dir=""
icon_path="$project_root/build/macos/WhatsAppCapitalize.icns"

case "$target_arch" in
  arm64|x86_64|universal2) ;;
  *)
    echo "TARGET_ARCH must be arm64, x86_64, or universal2 (got: $target_arch)." >&2
    exit 2
    ;;
esac

cleanup() {
  [[ -n "$stage_dir" && -d "$stage_dir" ]] && rm -rf "$stage_dir"
  [[ -n "$iconset_dir" && -d "$iconset_dir" ]] && rm -rf "$iconset_dir"
}
trap cleanup EXIT

create_icns() {
  local icon_source="$project_root/assets/icon.png"
  iconset_dir="$(mktemp -d "${TMPDIR:-/tmp}/WhatsAppCapitalize.iconset.XXXXXX")/WhatsAppCapitalize.iconset"
  mkdir -p "$iconset_dir" "$(dirname "$icon_path")"

  for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$icon_source" --out "$iconset_dir/icon_${size}x${size}.png" >/dev/null
    sips -z "$((size * 2))" "$((size * 2))" "$icon_source" \
      --out "$iconset_dir/icon_${size}x${size}@2x.png" >/dev/null
  done
  iconutil -c icns "$iconset_dir" -o "$icon_path"
}

python3 -m venv "$venv_dir"
source "$venv_dir/bin/activate"
python -m pip install --upgrade pip
python -m pip install -r "$project_root/requirements/macos.txt"
create_icns

pyinstaller_args=(
  --noconfirm
  --clean
  --onedir
  --windowed
  --name WhatsAppCapitalize
  --icon "$icon_path"
  --osx-bundle-identifier com.whatsappcapitalise.app
  --target-architecture "$target_arch"
  --paths "$project_root/src"
  --distpath "$release_dir"
  --workpath "$project_root/build/macos"
  --specpath "$project_root/build/spec"
  --hidden-import whatsapp_capitalize.macos_app
  "$project_root/src/whatsapp_capitalize/__main__.py"
)

python -m PyInstaller "${pyinstaller_args[@]}"

if [[ ! -d "$app_path" ]]; then
  echo "Expected app bundle was not created: $app_path" >&2
  exit 1
fi

# Configure menu-bar-only mode (no Dock icon) and bundle version metadata before signing.
plist_path="$app_path/Contents/Info.plist"
plist_set() {
  local key="$1" type="$2" value="$3"
  /usr/libexec/PlistBuddy -c "Set :$key $value" "$plist_path" 2>/dev/null \
    || /usr/libexec/PlistBuddy -c "Add :$key $type $value" "$plist_path"
}
plist_set "LSUIElement" "bool" "true"
plist_set "CFBundleDisplayName" "string" "WhatsApp Capitalise"
plist_set "CFBundleShortVersionString" "string" "$version"
plist_set "CFBundleVersion" "string" "$version"
plist_set "NSHumanReadableCopyright" "string" "WhatsApp Capitalise"

# Re-sign after editing Info.plist so the bundle signature stays valid.
if [[ -n "${CODESIGN_IDENTITY:-}" ]]; then
  codesign --force --deep --options runtime --timestamp --sign "$CODESIGN_IDENTITY" "$app_path"
  codesign --verify --deep --strict --verbose=2 "$app_path"
else
  codesign --force --deep --sign - "$app_path"
fi

mkdir -p "$release_dir"
stage_dir="$(mktemp -d "${TMPDIR:-/tmp}/WhatsAppCapitalize.XXXXXX")"
ditto "$app_path" "$stage_dir/WhatsAppCapitalize.app"
ln -s /Applications "$stage_dir/Applications"
hdiutil create -volname "WhatsApp Capitalise" -srcfolder "$stage_dir" \
  -ov -format UDZO "$dmg_path"

echo "macOS app bundle: $app_path"
echo "macOS installer DMG: $dmg_path"
