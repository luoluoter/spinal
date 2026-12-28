#!/bin/sh
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
destination=${1:-"$HOME/Applications/LCD147 触摸鼠标.app"}
bundle_id=org.body.lcd-pointer
mkdir -p "$(dirname "$destination")"
if [ -e "$destination" ]; then
    existing_id=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$destination/Contents/Info.plist" 2>/dev/null || true)
    if [ "$existing_id" != "$bundle_id" ] || pgrep -f "^$destination/Contents/MacOS/BodyLCDPointer$" >/dev/null; then
        printf '%s\n' '目标不是本应用，或应用仍在运行。' >&2
        exit 1
    fi
fi
stage=$(mktemp -d "$(dirname "$destination")/.body-lcd-pointer.XXXXXX")
trap 'rm -rf "$stage"' EXIT
app="$stage/LCD147 触摸鼠标.app"
mkdir -p "$app/Contents/MacOS"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>$bundle_id</string>
<key>CFBundleExecutable</key><string>BodyLCDPointer</string>
<key>CFBundleName</key><string>LCD147 触摸鼠标</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
xcrun swiftc -parse-as-library -D POINTER_APP "$source_dir/Pointer.swift" "$source_dir/PointerApp.swift" -o "$app/Contents/MacOS/BodyLCDPointer"
/usr/bin/codesign --force --sign - "$app"
if [ -e "$destination" ]; then
    mv "$destination" "$stage/previous.app"
fi
if ! mv "$app" "$destination"; then
    if [ -e "$stage/previous.app" ]; then mv "$stage/previous.app" "$destination"; fi
    exit 1
fi
printf '%s\n' "$destination"
