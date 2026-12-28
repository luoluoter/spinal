"""Create Body APK deltas using bsdiff4 and the Android platform's gzip decoder."""
import gzip
import struct

from bsdiff4 import core


def signed_offset(raw):
    number = int.from_bytes(raw, "little")
    magnitude = number & ((1 << 63) - 1)
    return -magnitude if number >> 63 else magnitude


def create_delta(base, apk, path):
    control, difference, extra = core.diff(base.read_bytes(), apk.read_bytes())
    diff_pos = extra_pos = 0
    with gzip.GzipFile(filename="", mode="wb", fileobj=path, mtime=0) as output:
        output.write(struct.pack(">4sQ", b"BDP1", apk.stat().st_size))
        for i in range(0, len(control), 24):
            diff, add, seek = (signed_offset(control[i + j:i + j + 8]) for j in (0, 8, 16))
            output.write(struct.pack(">iii", diff, add, seek))
            output.write(difference[diff_pos:diff_pos + diff])
            output.write(extra[extra_pos:extra_pos + add])
            diff_pos += diff
            extra_pos += add
