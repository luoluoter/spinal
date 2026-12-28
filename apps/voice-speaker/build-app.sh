#!/bin/sh
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
destination=${1:-"$HOME/Applications/Body 智能音箱.app"}
bundle_id=org.body.voice-speaker
mkdir -p "$(dirname "$destination")"
if [ -e "$destination" ]; then
    existing_id=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$destination/Contents/Info.plist" 2>/dev/null || true)
    if [ "$existing_id" != "$bundle_id" ] || pgrep -f "^$destination/Contents/MacOS/BodyVoiceSpeaker$" >/dev/null; then
        printf '%s\n' '目标不是本应用的构建，或应用还在运行。' >&2
        exit 1
    fi
fi
stage=$(mktemp -d "$(dirname "$destination")/.body-speaker.XXXXXX")
trap 'rm -rf "$stage"' EXIT
app="$stage/Body 智能音箱.app"
mkdir -p "$app/Contents/MacOS"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>$bundle_id</string>
<key>CFBundleExecutable</key><string>BodyVoiceSpeaker</string>
<key>CFBundleName</key><string>Body 智能音箱</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>26.0</string>
<key>LSUIElement</key><true/>
<key>NSMicrophoneUsageDescription</key><string>开启监听时，智能音箱使用麦克风在本机识别唤醒词和语音指令。</string>
</dict></plist>
PLIST
xcrun swiftc -parse-as-library -D MENU_APP "$source_dir/Speaker.swift" "$source_dir/MenuApp.swift" -o "$app/Contents/MacOS/BodyVoiceSpeaker"
/usr/bin/codesign --force --sign - "$app"
if [ -e "$destination" ]; then
    mv "$destination" "$stage/previous.app"
fi
if ! mv "$app" "$destination"; then
    if [ -e "$stage/previous.app" ]; then mv "$stage/previous.app" "$destination"; fi
    exit 1
fi
printf '%s\n' "$destination"
