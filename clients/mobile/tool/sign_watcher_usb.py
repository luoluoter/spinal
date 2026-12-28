"""Sign one Android Watcher USB authorization using an offline release key."""

import argparse
import base64
import binascii
import hashlib
from pathlib import Path
import struct
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("write", "reboot", "confirm"))
    parser.add_argument("--mac", required=True, help="Expected Watcher MAC address")
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--image", type=Path, help="Exact approved firmware image for the write operation")
    args = parser.parse_args()
    try:
        request = base64.b64decode(input("Android 授权码: ").strip(), validate=True)
        mac = bytes.fromhex(args.mac.replace(":", ""))
    except (ValueError, binascii.Error) as error:
        parser.error(str(error))

    op = {"write": 2, "reboot": 5, "confirm": 6}[args.operation]
    expected_length = 75 if op == 2 else 39
    if len(mac) != 6 or len(request) != expected_length or request[:6] != mac or request[38] != op:
        parser.error("设备 MAC、授权阶段或授权码长度不匹配")
    if op == 2:
        if not args.image:
            parser.error("写入授权必须提供 --image")
        image = args.image.read_bytes()
        if (not 256 <= len(image) <= 0xc00000 or image[0] != 0xe9 or
                image[80:112].split(b"\0", 1)[0] != b"body_sensecap_watcher"):
            parser.error("请选择原厂双 12 MiB 分区布局使用的 Watcher 应用镜像")
        descriptor = struct.pack("<I", len(image)) + hashlib.sha256(image).digest()
        if request[39:] != descriptor:
            parser.error("手机选中的固件与批准发布的固件不一致")
    signature = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(args.key)],
        input=request[6:], stdout=subprocess.PIPE, check=True,
    ).stdout
    print(base64.b64encode(signature).decode())


if __name__ == "__main__":
    main()
