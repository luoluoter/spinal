"""Make the offline Android linker input from a clean BODY_EE05_PHONE_SDK build."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct


def pack(build):
    config = json.loads((build / 'config/sdkconfig.json').read_text())
    if any(config.get(k) for k in ('BODY_EE05_CLOUD_OTA', 'BODY_WIFI_SSID', 'BODY_WIFI_PASS',
                                  'SECURE_BOOT', 'FLASH_ENCRYPTION_ENABLED')):
        raise ValueError('Only an unprovisioned phone SDK build can be distributed')
    image = (build / 'body_xiao_s3_ee05.bin').read_bytes()
    if (image[48:80].rstrip(b'\0') != b'phone-sdk-only' or image[80:112].rstrip(b'\0') != b'body_xiao_s3_ee05'
            or image[12:14] != b'\x09\0' or sha256(image[:-32]).digest() != image[-32:]):
        raise ValueError('Unexpected EE05 build')
    # Store individual segments with the executable hole removed. This file cannot be flashed.
    out = bytearray(b'E5L1' + image[:24])
    cursor, holes = 24, 0
    for i in range(image[1]):
        address, size = struct.unpack_from('<II', image, cursor)
        data = bytearray(image[cursor+8:cursor+8+size])
        cursor += size + 8
        if i == 0:
            data[16:48] = bytes(32)
            data[144:176] = bytes(32)
        at = data.find(b'BODY-EE05-CODE01' + bytes(8176))
        if at >= 0:
            if not (0x42000000 <= address + at < 0x44000000 and at % 4 == 0):
                raise ValueError('Unaligned or non-executable program section')
            holes += 1
            del data[at:at+8192]
        out.extend(struct.pack('<IIi', address, size, at))
        out.extend(data)
    if holes != 1 or (cursor | 15) + 33 != len(image):
        raise ValueError('Missing phone program section')
    return out + sha256(out).digest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    args = parser.parse_args()
    dest = Path(__file__).resolve().parents[1] / 'assets/ee05.sdk'
    dest.write_bytes(pack(args.build))
    print(dest, sha256(dest.read_bytes()).hexdigest())
