#!/bin/bash
# Run after Android compilation. Requires a JDK and OpenSSL development files.
set -eu
cd "$(dirname "$0")/../.."
src=tests/ee05_owner
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
PYTHONPATH=spinal-cord/runtime python3 "$src/fixture.py" "$out"
prefix=${OPENSSL_PREFIX:-/opt/homebrew/opt/openssl@3}
cc -Icore -Iport/esp32/components/body_elf_slot -I"$src" -I"$out" -I"$prefix/include" \
  "$out/host.c" -L"$prefix/lib" -lcrypto -o "$out/host"
"$out/host"
cache=${GRADLE_USER_HOME:-$HOME/.gradle}/caches/modules-2/files-2.1
std=$(find "$cache/org.jetbrains.kotlin/kotlin-stdlib" -name 'kotlin-stdlib-2*.jar' | sort | tail -1)
json=${BODY_JSON_JAR:-}
if [ -z "$json" ] && [ -d "$cache/org.json/json" ]; then
    json=$(find "$cache/org.json/json" -name 'json-*.jar' | sort | tail -1)
fi
classes=${BODY_KOTLIN_CLASSES:-clients/mobile/build/app/tmp/kotlin-classes/release}
if [ -z "${BODY_KOTLIN_CLASSES:-}" ] && [ ! -d "$classes" ]; then
    classes=clients/mobile/build/app/tmp/kotlin-classes/debug
fi
test -f "$classes/org/body/body_mobile/InkVersion.class" || { echo "Compile Android first or set BODY_KOTLIN_CLASSES" >&2; exit 1; }
test -f "$json" || { echo "Set BODY_JSON_JAR to the org.json JAR" >&2; exit 1; }
cp="$out:$classes:$std:$json"
javac -encoding UTF-8 -cp "$cp" -d "$out" "$src"/*.java
python3 - "$out/descriptor.json" <<'PYTHON'
import json, pathlib, re, sys
src = pathlib.Path("port/xiao_s3_lcd147/main/link.c").read_text()
pathlib.Path(sys.argv[1]).write_text(json.loads(re.search(r"\.descriptor_json = (.*),$", src, re.M)[1]))
PYTHON
java -cp "$cp" OwnerTest "$out/test1.spinalapp" "$out/descriptor.json"
