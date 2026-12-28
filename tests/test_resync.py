#!/usr/bin/env python3
"""test_resync.py — sdk 魔数滑动同步:固件 console 日志混流不崩 app。

背景(实弹):serial_link 放开 W 级日志后,"W (xxx) cloud: ..." 文本混进
协议帧流,旧解析直接 BodyError → imgview 崩 → 黑屏。修复 = _recv_frame
逐字节滑动到 'bo\x01' 对齐,日志污染降级为丢杂字节。
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sdk", "py"))
from body import Body, crc16  # noqa: E402


class FakeStream:
    def __init__(self, chunks):
        self.buf = b"".join(chunks)

    def settimeout(self, t):
        pass

    def recv(self, n):
        d, self.buf = self.buf[:n], self.buf[n:]
        return d

    read = recv


def mkframe(ftype, payload=b""):
    f = b"bo\x01" + bytes([ftype]) + struct.pack("<H", len(payload)) + payload
    return f + struct.pack("<H", crc16(f))


def main():
    B = Body()
    log = b"W (30139) cloud: cloud connect failed\r\n"
    B.sock = FakeStream([log, log, mkframe(5), mkframe(5)])
    for _ in range(2):
        t, p = B._recv_frame(1.0)
        assert (t, p) == (5, b""), (t, p)
    # 现实形态:整帧之间夹整条日志行(设备单线程串行输出,帧不会被日志撕裂)
    B.sock = FakeStream([mkframe(5)[:4], mkframe(5)[4:], log, mkframe(5)])
    for _ in range(2):
        t, p = B._recv_frame(1.0)
        assert (t, p) == (5, b""), (t, p)
    print("resync PASS")


if __name__ == "__main__":
    main()
