#!/bin/sh
# Build the standard LCD147 firmware and standalone ELF packages.
set -eu
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    printf 'Usage: %s OUTPUT_DIR [OTA_PUBLIC_KEY_DER]\n' "$0" >&2
    exit 2
fi
mkdir -p "$1"
output=$(cd "$1" && pwd)
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
firmware="$here/../../../port/xiao_s3_lcd147"
spectrum="$here/../../spectrum/board"
if [ "$#" -eq 2 ]; then
    key_dir=$(cd "$(dirname -- "$2")" && pwd)
    key="$key_dir/$(basename -- "$2")"
    test -f "$key"
    set -- "-D" "BODY_OTA_PUBLIC_KEY_FILE=$key"
else
    set --
fi

idf.py -C "$here" -B "$output/mouse-build" \
    -D "SDKCONFIG=$output/mouse-build/sdkconfig" -D POINTER_GAME_ELF=OFF elf
idf.py -C "$here" -B "$output/trigger-build" \
    -D "SDKCONFIG=$output/trigger-build/sdkconfig" -D POINTER_GAME_ELF=ON elf
idf.py -C "$spectrum" -B "$output/spectrum-build" \
    -D "SDKCONFIG=$output/spectrum-build/sdkconfig" elf
idf.py -C "$firmware" -B "$output/firmware-build" \
    -D "SDKCONFIG=$output/firmware-build/sdkconfig" \
    "$@" build

cp "$output/mouse-build/lcd_pointer.app.elf" "$output/lcd_pointer.app.elf"
cp "$output/trigger-build/lcd_pointer.app.elf" "$output/lcd_touch_trigger.app.elf"
cp "$output/firmware-build/body_xiao_s3_lcd147.bin" "$output/body_xiao_s3_lcd147.bin"
cp "$output/spectrum-build/lcd_spectrum.app.elf" "$output/lcd_spectrum.app.elf"
