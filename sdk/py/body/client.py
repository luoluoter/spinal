"""body sdk —— agent 侧参考实现,对 core/PROTOCOL.md 负责。纯标准库。

用法:
    from body import Body
    b = Body(); caps = b.connect("127.0.0.1", 7788)          # WiFi/TCP 神经
    b = Body(); caps = b.connect_serial("/dev/ttyACM0")       # 串口神经(最小组合)
    seqs = b.canvas(0, 0, 320, 172, pixels)     # 自动分帧,返回 seq 表
    b.drain_rets(seqs)                          # 逐帧回执对账,任一 rejected 即抛
    x, y, phase = b.wait_touch()                # 设备触摸事件
"""

import base64
import binascii
import re
import socket
import struct
import termios
import time
import urllib.request

try:
    import serial as _serial  # pyserial:串口神经首选(DTR 门控处理完备)
except ImportError:
    _serial = None

FRAME_MAX = 912
OVERHEAD = 8
PAYLOAD_MAX = 904
LCD147_SD_READ_MAX = 512
CANVAS_HDR = 12
PIXEL_BUDGET = PAYLOAD_MAX - CANVAS_HDR  # 892B = 446px
EE05_WALLPAPER_SLOTS = 5
EE05_WALLPAPER_BYTES = 48_000
EE05_WALLPAPER_OPERATIONS = ("list", "put", "show", "get", "clear")
EE05_WALLPAPER_LEGACY_REPLY = struct.Struct("<6B5I")
EE05_WALLPAPER_REPLY = struct.Struct("<6B6I")
EE05_WALLPAPER_READ_LIMIT = 864
EE05_READER_MAX_PAGES = 64
EE05_READER_OPERATIONS = ("status", "begin", "page", "commit", "show", "abort")

PROBE_ID = 0x3E
PROBE_LEN = 17
PROBE_VERSION_LEN = 32
PROBE_PROTOCOL_OFFSET = PROBE_LEN + PROBE_VERSION_LEN
PROBE_REPLY_LEN = PROBE_PROTOCOL_OFFSET + 3
PROBE_REPLY_SIZES = (PROBE_LEN, PROBE_PROTOCOL_OFFSET, PROBE_REPLY_LEN)
SPINAL_PROTOCOL_VERSION = "1.0.0"


# core/app_runtime.h — identical on independent and legacy-layout signed slots.
APP_RESULTS = ("applied", "busy", "stale", "unsupported", "denied", "failed",
               "locked", "already_installed", "older_release", "bad_signature")


def app_result(code):
    return APP_RESULTS[code] if type(code) is int and 0 <= code < len(APP_RESULTS) else "failed"


def probe_receipt(challenge, reply):
    if len(reply) not in PROBE_REPLY_SIZES or reply[:PROBE_LEN] != challenge:
        return {"acknowledged": False}
    version = reply[PROBE_LEN:PROBE_PROTOCOL_OFFSET].split(b"\0", 1)[0].decode("ascii", errors="replace")
    result = {"acknowledged": True, "firmware_version": version if version and version.isascii() and version.isprintable() else None}
    if len(reply) == PROBE_REPLY_LEN:
        result["spinal_protocol_version"] = ".".join(map(str, reply[PROBE_PROTOCOL_OFFSET:]))
    return result


FTYPE_EVENT, FTYPE_CMD, FTYPE_RET = 0x41, 0x42, 0x43


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE,与 C 实现互验(向量 "123456789" -> 0x29B1)。"""
    return binascii.crc_hqx(data, 0xFFFF)


def rle16(pix: bytes) -> bytes:
    """LE u16 流 -> (run u16 LE, value u16 LE) 对。与设备 core/fb 解码互验。"""
    out = bytearray()
    n = len(pix) // 2
    i = 0
    while i < n:
        v = pix[2 * i] | (pix[2 * i + 1] << 8)
        run = 1
        while i + run < n and run < 0xFFFF and (
                pix[2 * (i + run)] | (pix[2 * (i + run) + 1] << 8)) == v:
            run += 1
        out += run.to_bytes(2, "little") + v.to_bytes(2, "little")
        i += run
    return bytes(out)


class BodyError(Exception):
    pass


class CanvasBusy(BodyError):
    pass


def open_body_serial(port_path, baud, timeout, write_timeout):
    """Open a board serial port without modem control or hang-up transitions."""
    if _serial is None:
        raise BodyError("Board serial connection requires pyserial")
    # Configure HUPCL at a standard speed before pyserial applies a custom
    # speed. Darwin rejects tcsetattr() with the custom speed read from a tty.
    conn = _serial.Serial(port=None, baudrate=115200, timeout=timeout,
                          write_timeout=write_timeout, exclusive=True)
    conn.port = port_path
    conn.dtr = conn.rts = False
    conn.open()
    try:
        attrs = termios.tcgetattr(conn.fileno())
        attrs[2] &= ~termios.HUPCL
        termios.tcsetattr(conn.fileno(), termios.TCSANOW, attrs)
        conn.baudrate = baud
    except BaseException:
        conn.close()
        raise
    return conn


def provision_serial(port_path, ssid, password):
    """配网:经串口发送 WiFi 凭据到设备(设备存 NVS 后自动入网)。
    设备须处于串口模式(无 WiFi 凭据构建,或已在串口会话中)。"""
    import serial as _ps
    s = _ps.Serial(port_path, 115200, timeout=2)
    s.dtr = True
    time.sleep(0.5)
    s.write(b"WIFI:%s:%s\n" % (ssid.encode(), password.encode()))
    time.sleep(1)
    s.close()
    return True


def discover(timeout=5.0):
    """UDP 发现:监听 :7789 广播,返回 [(devid, ip, port)] 列表。
    设备入网后每 5s 广播一次 BODY:HELLO:<devid>:<ip>:<port>。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("", 7789))
    sock.settimeout(timeout)
    found = {}
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            data, addr = sock.recvfrom(256)
            text = data.decode("ascii", errors="replace").strip()
            m = re.match(r"BODY:HELLO:(\S+):(\d+\.\d+\.\d+\.\d+):(\d+)", text)
            if m:
                devid, ip, port = m.group(1), m.group(2), int(m.group(3))
                found[(devid, ip)] = port
        except (socket.timeout, OSError):
            break
    sock.close()
    return [(devid, ip, port) for (devid, ip), port in found.items()]


class Body:
    def __init__(self):
        self.sock = None
        self.caps = None  # (devid:str, fw:int, w:int, h:int, codecs:int)
        self._tcp_rx = bytearray()
        self._seq = 0
        self._rets = []     # 待取回执 (seq,status) —— RET/TOUCH 会交错,统一入队
        self._touches = []  # 待取触摸 (x,y,phase)
        self._imus = []     # 待取 IMU (ax,ay,az,gx,gy,gz)
        self._buttons = []  # 待取按钮 (button,state)
        self._sounds = []   # 待取声音 (rms,)
        self._audios = []   # 待取 PCM 块 (bytes, 16k/16bit/mono) — ear 模式(0x07)
        self._ee05_status = None
        self._ee05_link_reply = None
        self._ee05_firmware_reply = None
        self._app_reply = None
        self._app_request = 0
        self.battery = None # (mv, pct) 最近一次上报

    def open(self, target):
        """统一连接入口(推荐):"/dev/tty.usbmodem*"(可含 *,自动重解析)走串口;
        "host" 或 "host:port" 走 TCP。app 从此不需要两条分支。"""
        import glob as _glob
        if target.startswith("/dev/") or "*" in target:
            ps = sorted(_glob.glob(target)) if "*" in target else [target]
            if not ps:
                raise BodyError("没有匹配 %s 的串口设备" % target)
            return self.connect_serial(ps[0])
        if ":" in target:
            host, port = target.rsplit(":", 1)
            return self.connect(host, int(port))
        return self.connect(target)

    def connect(self, host, port=7788, timeout=5.0, *, relay_greeting=True):
        """WiFi/TCP/云中继 神经:建连并收 HELLO,返回 caps 元组。
        先发 WANT: 行 —— 云中继用它校验真 agent(设备帧解析器跳过非帧文本,无害)。"""
        self._tcp_rx.clear()
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if relay_greeting:
            try:
                self.sock.sendall(b"WANT:body-agent\n")
            except OSError:
                pass
        t, payload = self._recv_frame(timeout)
        if t != FTYPE_EVENT or len(payload) != 18 or payload[0] != 0x01:
            raise BodyError("expected HELLO, got type=0x%02X len=%d" % (t, len(payload)))
        devid = payload[1:9].decode("ascii", "replace")
        fw, w, h = struct.unpack("<IHH", payload[9:17])
        codecs = payload[17]
        self.caps = (devid, fw, w, h, codecs)
        return self.caps

    def canvas(self, x, y, w, h, pixels, codec=0, batch=False):
        """整矩形 → 按 892B 预算自动分帧发送,返回 seq 列表。
        codec 0 = raw RGB565-LE;codec 1 = RLE16(整块装不下则行数减半
        搜最大可行带,单行仍超则该行 raw 兜底 —— 同矩形可混排)。
        batch=True:BEGIN..END 批量帧内(2026-11-23 修正案)——设备压逐块
        RET,END 后只回一条汇总(seq=最后块);调用方在 end_frame() 后
        drain_rets([seqs[-1]]) 对账。"""
        if codec not in (0, 1):
            raise BodyError("codec %d not implemented" % codec)
        if len(pixels) != w * h * 2:
            raise BodyError("pixlen %d != w*h*2=%d" % (len(pixels), w * h * 2))
        # 无内建背压的传输(串口):分组停等 —— 发 GROUP 帧确认一组
        # (RX 环 8KB ÷ 892B ≈ 8 帧安全);TCP 走内核流控,整批一次性。
        # 回执照常入 _rets,drain_rets 语义不变;TOUCH 中途到达也不丢。
        paced = not isinstance(self.sock, socket.socket)
        group = 8 if paced else 10 ** 9
        seqs, pending = [], []

        def pump_group():
            """节流:消费本轮 pending 数的上行帧(RET/事件均入各自队列)。
            不清账 —— 回执仍留给调用方 drain_rets 对账。"""
            if batch:
                return  # 批内设备压逐块 RET(2026-11-23 修正案),END 后一条汇总
            for _ in range(len(pending)):
                self._pump(5.0)
            pending.clear()
        if codec == 0:
            rows = max(1, PIXEL_BUDGET // (w * 2))
            yy = 0
            while yy < h:
                bh = min(rows, h - yy)
                seqs.append(self._send_canvas(x, y + yy, w, bh, 0,
                                              pixels[yy * w * 2:(yy + bh) * w * 2]))
                pending.append(seqs[-1])
                if len(pending) >= group:
                    pump_group()
                yy += bh
            pump_group()
            return seqs
        yy, rem = 0, h
        while rem > 0:
            rows, pc = rem, 1
            while True:
                payload = rle16(pixels[yy * w * 2:(yy + rows) * w * 2])
                if len(payload) <= PIXEL_BUDGET:
                    break
                if rows == 1:
                    payload = pixels[yy * w * 2:(yy + 1) * w * 2]  # raw 兜底
                    pc = 0
                    break
                rows //= 2
            seqs.append(self._send_canvas(x, y + yy, w, rows, pc, payload))
            pending.append(seqs[-1])
            if len(pending) >= group:
                pump_group()
            yy += rows
            rem -= rows
        pump_group()
        return seqs

    def _send_canvas(self, x, y, w, h, codec, payload):
        if len(payload) > PIXEL_BUDGET:
            raise BodyError("payload %d > budget" % len(payload))
        self._seq += 1
        seq = self._seq & 0xFFFF
        buf = (bytes([0x01]) + struct.pack("<HHHHH", seq, x, y, w, h)
               + bytes([codec]) + payload)
        self._send_frame(FTYPE_CMD, buf)
        return seq

    def probe_ack(self, timeout=.75):
        return self.probe_info(timeout)["acknowledged"]

    def probe_info(self, timeout=.75):
        """Check for a fresh board reply and read its running firmware version."""
        from secrets import token_bytes

        payload = bytes([PROBE_ID]) + token_bytes(16)
        self._probe_ack = None
        self._send_frame(FTYPE_CMD, payload)
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                self._pump(remaining)
            except BodyError as error:
                if str(error) != "recv timeout":
                    raise
            if self._probe_ack is not None:
                receipt = probe_receipt(payload, self._probe_ack)
                if receipt["acknowledged"]:
                    return receipt
        return {"acknowledged": False}

    def _pump(self, timeout):
        """读一帧并归队(RET/TOUCH 交错时空等会错杀,统一先排队)。"""
        t, p = self._recv_frame(timeout)
        if t == FTYPE_RET and len(p) in PROBE_REPLY_SIZES and p[0] == PROBE_ID:
            self._probe_ack = p
        elif t == FTYPE_RET and len(p) == 4 and p[0] == 0x01:
            seq, status = struct.unpack("<HB", p[1:4])
            self._rets.append((seq, status))
        elif t == FTYPE_EVENT and len(p) == 6 and p[0] == 0x02:
            x, y, phase = struct.unpack("<HHB", p[1:6])
            self._touches.append((x, y, phase))
        elif t == FTYPE_EVENT and len(p) == 13 and p[0] == 0x03:  # IMU
            vals = struct.unpack("<hhhhhh", p[1:13])
            self._imus.append(vals)
        elif t == FTYPE_EVENT and len(p) in (3, 7) and p[0] == 0x04:  # BUTTON
            uptime = struct.unpack_from("<I", p, 3)[0] if len(p) == 7 else None
            self._buttons.append((p[1], p[2], uptime))
        elif t == FTYPE_EVENT and len(p) == 21 and p[0] == 0x08:
            self._ee05_status = struct.unpack("<IBBHBBI6s", p[1:])
        elif t == FTYPE_EVENT and len(p) >= EE05_WALLPAPER_LEGACY_REPLY.size and p[0] == 0x0A:
            self._ee05_wallpaper_reply = p
        elif t == FTYPE_EVENT and len(p) == 19 and p[0] == 0x0B:
            self._ee05_reader_reply = struct.unpack("<7B3I", p)
        elif t == FTYPE_EVENT and len(p) == 8 and p[0] == 0x09:
            self._ee05_link_reply = struct.unpack("<BBIB", p[1:])
        elif t == FTYPE_EVENT and p[:1] == b"\x3c" and len(p) in (79, 80, 88):
            self._ee05_firmware_reply = p
        elif t == FTYPE_EVENT and len(p) == 4 and p[0] == 0x05:  # BATTERY
            mv, pct = struct.unpack("<HB", p[1:4])
            self.battery = (mv, pct)
        elif t == FTYPE_EVENT and len(p) == 3 and p[0] == 0x06:  # SOUND
            self._sounds.append((struct.unpack("<H", p[1:3])[0],))
        elif t == FTYPE_EVENT and len(p) > 1 and p[0] == 0x07:
            self._audios.append(bytes(p[1:])) # AUDIO:PCM 块(16k/16bit/mono)
        elif t == FTYPE_EVENT and p[:2] == b"\x31\x10" and len(p) == 20 and p[6:8] == b"SD":
            self._app_reply = struct.unpack("<BBI2xiQ", p)
        elif (t == FTYPE_EVENT and p[:2] == b"\x31\x11" and p[6:8] == b"SD"
              and 17 <= len(p) <= 17 + LCD147_SD_READ_MAX):
            self._app_reply = (*struct.unpack_from("<BBI2xBII", p), bytes(p[17:]))
        elif t == FTYPE_EVENT and p[:2] == b"\x31\x14" and len(p) in (34, 44):
            self._app_reply = struct.unpack("<BBIII" + "BI" * ((len(p) - 14) // 5), p)
        elif t == FTYPE_EVENT and p[:2] == b"\x31\x15" and len(p) == 55:
            self._app_reply = struct.unpack("<BBIII6sH32sB", p)
        elif t == FTYPE_EVENT and p and p[0] == 0x31 and len(p) in (19, 20, 26, 42, 46, 47):
            self._app_reply = struct.unpack({19: "<BBIBIIBBBB", 20: "<BBIBIIBBBBB", 26: "<BB6I", 42: "<BBII32s", 46: "<BBI6sH32s", 47: "<BBI6sH32sB"}[len(p)], p)
        elif t == FTYPE_EVENT and p and p[0] == 0x01:
            pass  # 串口模式中途重发的 HELLO:忽略(重连即重握手)
        else:
            raise BodyError("unexpected frame type=0x%02X len=%d" % (t, len(p)))

    def wait_ret(self, timeout=5.0, *, on_input=None):
        """取一条 CANVAS_RET → (seq, status)。"""
        deadline = time.time() + timeout
        while not self._rets:
            remain = deadline - time.time()
            if remain <= 0:
                raise BodyError("ret timeout")
            self._pump(remain)
            if on_input is not None and (self._audios or self._touches or self._buttons):
                on_input()
        return self._rets.pop(0)

    def drain_rets(self, seqs, timeout=30.0, *, on_input=None):
        """对账:seqs 全部到齐且 status==0,否则抛。"""
        got = {}
        deadline = time.time() + timeout
        while len(got) < len(seqs):
            remain = deadline - time.time()
            if remain <= 0:
                raise BodyError("ret timeout: %d/%d" % (len(got), len(seqs)))
            seq, status = self.wait_ret(remain, on_input=on_input) if on_input else self.wait_ret(remain)
            got[seq] = status
        bad = [(s, got.get(s)) for s in seqs if got.get(s) != 0]
        if bad:
            sts = sorted({v for _, v in bad})
            if 2 in sts:
                raise CanvasBusy("canvas busy (status=2) seqs=%r"
                                % bad[:8])
            raise BodyError("rejected seqs (status=%s): %r..."
                            % (sts, bad[:8]))
        return got

    def sticky_command(self, operation, data=b"", timeout=8):
        """Issue a board-specific diagnostic command on the current Sticky session."""
        if not self.caps or self.caps[0] != "sticky97":
            raise BodyError("目标不是 reTerminal Sticky")
        payload = bytes([0x60, operation])
        self._send_frame(FTYPE_CMD, payload + data)
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            kind, reply = self._recv_frame(remaining)
            if kind == FTYPE_EVENT and len(reply) >= 3 and reply.startswith(payload):
                if reply[2]:
                    raise BodyError("Sticky 硬件指令失败")
                return reply[3:]
        raise BodyError("Sticky 未返回硬件状态")

    def sticky_status(self):
        import json
        return json.loads(self.sticky_command(0))

    def board_app(self, operation, *, expected=None, app=0, timeout=.5, data=b""):
        """Run on the current device connection owner. None means no response."""
        op = {"list": 0, "status": 1, "activate": 2, "release": 3,
              "begin": 4, "append": 5, "commit": 6, "abort": 7, "metrics": 8, "identity": 9, "preview_stats": 10,
              "trust_status": 11, "trust_update": 12, "storage": 13,
              "open_system": 14, "system_status": 15, "sd_status": 16, "sd_read": 17, "preview_link": 18,
              "releases": 20, "owner_status": 21, "owner_request": 22, "owner_commit": 23}[operation]
        if op in (22, 23) and (app not in (1, 34, 37) or not data):
            raise ValueError("Only EE05 ink claim or single-install requests are supported")
        self._app_request = (self._app_request + 1) & 0xffffffff
        request = self._app_request
        boot, generation = (expected["boot_id"], expected["generation"]) if expected else (0, 0)
        self._app_reply = None
        if op == 11:
            app = 0xfe  # Request optional ownership byte. Older boards ignore the selector.
        self._send_frame(FTYPE_CMD, struct.pack("<BBIIIB", 0x31, op, request, boot, generation, app) + data)
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            reply = self._app_reply
            if reply and reply[1:3] == (op, request):
                if op == 21:
                    if len(reply) != 9:
                        return {"result": "unsupported"}
                    _, _, _, boot_id, generation, hardware, epoch, fingerprint, owned = reply
                    if owned not in (0, 1) or (owned and not any(fingerprint)):
                        raise BodyError("Invalid EE05 ownership status")
                    return {"boot_id": boot_id, "generation": generation,
                            "hardware_id": hardware.hex(), "publisher_epoch": epoch,
                            "publisher_fingerprint": fingerprint.hex() if any(fingerprint) else None,
                            "owned": bool(owned)}
                if op in (22, 23) and (len(reply) != 11 or reply[9] != 7):
                    raise BodyError("Invalid EE05 approval reply")
                if op == 20 and len(reply) in (13, 17):
                    _, _, _, boot_id, generation, *slots = reply
                    return {"boot_id": boot_id, "generation": generation,
                            "releases": {slot: release for slot, release in zip(slots[::2], slots[1::2]) if release}}
                if op == 16:
                    if len(reply) != 5:
                        return {"result": "unsupported"}
                    _, _, _, mount_error, capacity = reply
                    return {"mounted": mount_error == 0, "mount_error": mount_error, "capacity_bytes": capacity}
                if op == 17:
                    if len(reply) != 7:
                        return {"result": "unsupported"}
                    _, _, _, result, offset, total, chunk = reply
                    results = ("applied", "unmounted", "invalid", "not_found", "io_error")
                    if result:
                        return {"result": results[result] if result < len(results) else "io_error"}
                    return {"result": "applied", "offset": offset, "total_bytes": total,
                            "eof": offset + len(chunk) == total, "data_base64": base64.b64encode(chunk).decode("ascii")}
                if op == 11 and len(reply) in (6, 7):
                    return {"hardware_id": reply[3].hex(), "publisher_epoch": reply[4],
                            "publisher_fingerprint": reply[5].hex() if any(reply[5]) else None,
                            **({"owned": bool(reply[6])} if len(reply) == 7 and reply[6] in (0, 1) else {})}
                if op == 9:
                    return {"boot_id": reply[3], "firmware_sha256": reply[4].hex()}
                if op in (14, 15) and len(reply) == 8:
                    _, _, _, result, visible, chinese, frames, generation = reply
                    results = ("applied", "busy", "stale", "unsupported", "denied", "failed", "locked")
                    return {"result": results[result] if result < len(results) else "failed",
                            "visible": bool(visible), "language": "zh" if chinese else "en",
                            "submitted_frames": frames, "generation": generation}
                if op == 13 and len(reply) == 8:
                    _, _, _, mounted, total, used, available, package_limit = reply
                    return {"mounted": bool(mounted), "usable_bytes": total, "used_bytes": used,
                            "available_bytes": available, "package_limit_bytes": package_limit}
                if op == 18 and len(reply) == 8:
                    _, _, _, link, connected, received, presented, target_fps = reply
                    rssi, mode = link & 0xff, link >> 8
                    return {"rssi_dbm": rssi - 128 if rssi else None, "connected": bool(connected),
                            "received": received, "presented": presented, "target_fps": target_fps,
                            "mode": {0: "preview", 1: "share", 2: "standby"}.get(mode, "unknown")}
                if op == 10 and len(reply) == 8:
                    _, _, _, connected, received, presented, decode_errors, skipped = reply
                    return {"connected": bool(connected), "received": received, "presented": presented,
                            "decode_errors": decode_errors, "skipped": skipped}
                if op == 8:
                    _, _, _, generation, unload, load, ready, flush = reply
                    return {"generation": generation, "unload_us": unload, "load_us": load,
                            "ready_us": ready, "first_flush_us": flush}
                _, _, _, result, boot, generation, active, authorized, app_count, version, *extended = reply
                if version == 7:
                    extra_slot = (extended[0] & 1) << 5 if extended else 0
                    return {"result": app_result(result),
                            "boot_id": boot, "generation": generation, "active": active,
                            "installed_mask": (authorized >> 3) | extra_slot, "version": version}
                return {"result": app_result(result), "boot_id": boot, "generation": generation,
                        "active": active, "authorized": bool(authorized & 1), "child_locked": version >= 2 and bool(authorized & 2),
                        "install_authorized": bool(authorized & (4 if version >= 2 else 1)), "app_count": app_count,
                        "pointer_available": version >= 3 and bool(authorized & 8),
                        "touch_trigger_available": version >= 3 and bool(authorized & 16),
                        "spectrum_available": bool(authorized & 32) if version >= 4 else app_count >= 1,
                        "canvas_available": bool(authorized & 64) if version >= 4 else app_count >= 2,
                        **({"camera_preview_available": bool(authorized & 128)} if version >= 6 else {}),
                        **({"time_stop_available": bool(extended[0] & 1)} if version == 8 and extended else {}),
                        "version": version}
            try:
                self._pump(remaining)
            except BodyError as error:
                if str(error) != "recv timeout":
                    raise
        return None

    def install_board_app(self, package, expected, app=2, manifest=None):
        status = self.board_app("status", timeout=2)
        if not status:
            return None
        if manifest is not None and status["version"] < 3:
            return {"result": "unsupported"}
        data = manifest if manifest is not None else (
            struct.pack("<I", len(package)) if status["version"] >= 3 else b""
        )
        result = self.board_app("begin", expected=expected, app=app, timeout=20, data=data)
        if not result or result["result"] != "applied":
            return result
        return self.write_started_board_app(package, expected, app)

    def write_started_board_app(self, package, expected, app):
        """Continue BEGIN, including the EE05 guest BEGIN done by OWNER_COMMIT."""
        success = False
        try:
            chunk_size = PAYLOAD_MAX - struct.calcsize("<BBIIIB")
            for offset in range(0, len(package), chunk_size):
                result = self.board_app("append", expected=expected, app=app, timeout=3,
                                        data=package[offset:offset + chunk_size])
                if not result or result["result"] != "applied":
                    return result
            result = self.board_app("commit", expected=expected, app=app, timeout=10)
            success = bool(result and result["result"] == "applied")
            return result
        finally:
            if not success:
                self.board_app("abort", expected=expected, app=app, timeout=2)

    def wait_touch(self, timeout=5.0):
        """取一条 TOUCH → (x, y, phase)。"""
        deadline = time.time() + timeout
        while not self._touches:
            remain = deadline - time.time()
            if remain <= 0:
                raise BodyError("touch timeout")
            self._pump(remain)
        return self._touches.pop(0)

    def connect_serial(self, port_path, baud=2000000, timeout=5.0, retries=3):
        """Connect to an active serial nerve without resetting the device."""
        last = None
        for attempt in range(retries):
            try:
                if _serial is not None:
                    return self._connect_serial_pyserial(port_path, baud, timeout)
                return self._connect_serial_once(port_path, baud, timeout)
            except (BodyError, OSError) as error:
                last = error
                if self.sock is not None:
                    self.sock.close()
                    self.sock = None
                if attempt + 1 < retries:
                    time.sleep(1.0)
        raise last

    def _wait_hello(self, timeout):
        """等 HELLO,容忍中途 IMU/触摸等事件帧(设备每 1s 重发 HELLO)。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                t, p = self._recv_frame(max(0.1, deadline - time.time()))
            except BodyError:
                continue
            if t == FTYPE_EVENT and p and p[0] == 0x01:
                devid = p[1:9].decode("ascii", "replace")
                fw, w, h = struct.unpack("<IHH", p[9:17])
                self.caps = (devid, fw, w, h, p[17])
                return self.caps
            # 其他事件帧:静默丢弃(触摸等在连接期无意义)
        raise BodyError("no HELLO")

    def _connect_serial_pyserial(self, port_path, baud, timeout):
        self.sock = open_body_serial(port_path, baud, timeout=0.1, write_timeout=1.0)
        return self._wait_hello(timeout)

    def _connect_serial_once(self, port_path, baud, timeout):
        fd = open(port_path, "r+b", buffering=0)
        attrs = termios.tcgetattr(fd)
        speed = getattr(termios, "B%d" % baud)
        attrs[0] = termios.IGNPAR  # iflag
        attrs[1] = 0               # oflag
        attrs[2] = termios.CS8 | termios.CLOCAL | termios.CREAD  # cflag
        attrs[3] = 0               # lflag:raw,无回显
        attrs[4] = speed
        attrs[5] = speed
        # VMIN=0, VTIME=10:非阻塞化读(0.1s 粒度),让上层 deadline 兜底
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 10
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        # USB-Serial-JTAG 只在主机 DTR 拉高时才发送(硬件门控,必须有)
        fcntl.ioctl(fd, termios.TIOCMBIS,
                    array.array('i', [termios.TIOCM_DTR | termios.TIOCM_RTS]))
        self.sock = fd             # 复用 _recv_exact/sendall 通道
        # 静默对齐:排空启动日志,直到线路 0.3s 无字
        quiet = 0.0
        drain_deadline = time.monotonic() + 5
        while quiet < 0.3 and time.monotonic() < drain_deadline:
            if self.sock.read(4096):
                quiet = 0.0
            else:
                quiet += 0.1
                time.sleep(0.1)
        return self._wait_hello(timeout)

    def begin_frame(self, width=320, height=172):
        """批量帧开始:之后的 canvas 只进设备帧缓冲,不刷玻璃。
        与 end_frame() 配对 —— END 触发单窗口连续流整帧上屏
        (本玻璃实弹定论:大块局部窗口产生接缝,唯一干净路径)。"""
        self._send_frame(FTYPE_CMD, bytes([0x04])
                         + struct.pack("<HH", width, height))

    def end_frame(self, ticket=None, *, fast=False):
        """Submit a batch; EE05 firmware >= 2 optionally tracks a refresh ticket."""
        payload = bytes([0x05])
        if ticket is not None:
            payload += struct.pack("<I", ticket)
        if fast:
            if not ticket:
                raise ValueError("EE05 fast refresh requires a refresh ticket")
            payload += b"\x01"
        self._send_frame(FTYPE_CMD, payload)

    def takeover(self, mode=1, admin_pass=None):
        """TAKEOVER:mode 0=协商排队(免密)/ 1=抢占(须管理员密码)。
        返回 RET status:0=授予 1=排队 2=拒绝(密码错)。"""
        pl = bytearray([0x06, mode, 0])
        if admin_pass:
            pw = admin_pass.encode()[:64]
            pl[2] = len(pw)
            pl += pw
        self._send_frame(FTYPE_CMD, bytes(pl))
        seq_st = self._wait_status(timeout=5.0)
        return seq_st

    def bye(self):
        """显式让出画布(连接可复用)。"""
        self._send_frame(FTYPE_CMD, bytes([0x07]))

    def _wait_status(self, timeout):
        """等特定命令的 RET;TAKEN 事件入队;无关帧丢弃。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._rets:
                _, st = self._rets.pop(0)
                return st
            try:
                self._pump(0.2)
            except (BodyError, OSError):
                continue
        raise BodyError("takeover status timeout")

    def set_backlight(self, pct):
        """设背光 0-100%(0=灭,100=最亮)。"""
        if pct < 0: pct = 0
        if pct > 100: pct = 100
        self._send_frame(FTYPE_CMD, bytes([0x03, pct]))

    def wait_imu(self, timeout=5.0):
        deadline = time.time() + timeout
        while not self._imus:
            if time.time() > deadline: raise BodyError("imu timeout")
            self._pump(deadline - time.time())
        return self._imus.pop(0)

    def wait_button(self, timeout=5.0):
        return self.wait_button_event(timeout)[:2]

    def wait_button_event(self, timeout=5.0):
        """Return (button, down, uptime_ms), with None for legacy devices."""
        deadline = time.time() + timeout
        while not self._buttons:
            if time.time() > deadline: raise BodyError("button timeout")
            self._pump(deadline - time.time())
        return self._buttons.pop(0)

    def drain_buttons(self):
        """Take button events already read while pumping the connection."""
        events, self._buttons = self._buttons, []
        return events

    def ee05_wallpaper(self, operation, slot=0, bitmap=None):
        """Read, store, show or clear a packed 800×480, MSB-first wallpaper."""
        from zlib import crc32

        if operation not in EE05_WALLPAPER_OPERATIONS or type(slot) is not int or (
            slot != 0 if operation == "list" else not 1 <= slot <= EE05_WALLPAPER_SLOTS
        ):
            raise ValueError("Invalid EE05 wallpaper operation or slot")
        if operation == "put" and (bitmap is None or len(bitmap) != EE05_WALLPAPER_BYTES):
            raise ValueError("Invalid EE05 wallpaper payload")

        def exchange(op, data=b"", target=slot):
            self._ee05_wallpaper_reply = None
            self._send_frame(FTYPE_CMD, bytes((0x0B, op, target)) + data)
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                self._pump(deadline - time.monotonic())
                reply = self._ee05_wallpaper_reply
                if reply and reply[1:3] == bytes((op, target)):
                    if len(reply) == EE05_WALLPAPER_LEGACY_REPLY.size:
                        return EE05_WALLPAPER_LEGACY_REPLY.unpack(reply), b""
                    if len(reply) >= EE05_WALLPAPER_REPLY.size:
                        return EE05_WALLPAPER_REPLY.unpack_from(reply), reply[EE05_WALLPAPER_REPLY.size:]
                    raise BodyError("Invalid EE05 wallpaper reply")
            raise BodyError("EE05 wallpaper command timed out")

        info, _ = exchange(6, target=0)
        capacity = len(info) - 7
        if capacity == 4:
            if slot > capacity or operation in ("get", "clear"):
                raise BodyError("Update EE05 firmware for this wallpaper operation")
            if operation == "list":
                info, _ = exchange(0, target=0)
        ok = bool(info[3])
        preview = None
        show_ticket = None
        if operation == "put":
            chunk_size = PAYLOAD_MAX - 3
            digest = crc32(bitmap)
            try:
                if not exchange(1, struct.pack("<I", digest))[0][3]:
                    raise BodyError("EE05 could not start wallpaper upload")
                for offset in range(0, len(bitmap), chunk_size):
                    if not exchange(2, bitmap[offset:offset + chunk_size])[0][3]:
                        raise BodyError("EE05 rejected a wallpaper chunk")
                reply, _ = exchange(3)
                if not reply[3] or reply[6 + slot] != digest:
                    raise BodyError("EE05 did not confirm wallpaper storage checksum")
                ok = True
            except BodyError:
                try:
                    exchange(5)
                except BodyError:
                    pass
                raise
        elif operation == "get":
            if not (info[4] & (1 << (slot - 1))):
                raise BodyError("EE05 wallpaper slot is empty")
            digest = info[6 + slot]
            preview = bytearray()
            for offset in range(0, EE05_WALLPAPER_BYTES, EE05_WALLPAPER_READ_LIMIT):
                size = min(EE05_WALLPAPER_READ_LIMIT, EE05_WALLPAPER_BYTES - offset)
                reply, chunk = exchange(8, struct.pack("<HH", offset, size))
                if not reply[3] or reply[6 + slot] != digest or len(chunk) != size:
                    raise BodyError("EE05 wallpaper changed or could not be read")
                preview.extend(chunk)
            if crc32(preview) != digest:
                raise BodyError("EE05 wallpaper preview checksum mismatch")
        elif operation != "list":
            reply, _ = exchange({"show": 4, "clear": 7}[operation])
            ok = bool(reply[3])
            if operation == "show" and ok:
                show_ticket = reply[6]
        if operation != "list":
            info, _ = exchange(6 if capacity > 4 else 0, target=0)
        _, _, _, _, mask, selected, ticket, *checksums = info
        result = {"result": "applied" if ok else "failed", "selected": selected or None,
                  "capacity": capacity, "ticket": ticket if show_ticket is None else show_ticket,
                  "slots": [{"slot": index + 1, "crc32": crc} for index, crc in enumerate(checksums)
                            if mask & (1 << index)]}
        if preview is not None:
            result["bitmap_base64"] = base64.b64encode(preview).decode("ascii")
        return result

    def ee05_reader(self, operation, page=0, token=0, book_crc32=0, bitmap=None):
        """Transfer a paginated book or select a previously saved page."""
        if operation not in EE05_READER_OPERATIONS or type(page) is not int or not 0 <= page <= EE05_READER_MAX_PAGES:
            raise ValueError("Invalid EE05 reader operation or page")
        if type(token) is not int or not 0 <= token <= 0xffffffff:
            raise ValueError("Invalid EE05 reader upload token")
        if type(book_crc32) is not int or not 0 <= book_crc32 <= 0xffffffff:
            raise ValueError("Invalid EE05 book checksum")
        if operation in ("begin", "page", "show") and not page:
            raise ValueError("EE05 reader page must be positive")
        if operation in ("page", "commit", "abort") and not token:
            raise ValueError("EE05 reader upload token required")

        op = EE05_READER_OPERATIONS.index(operation)

        def exchange(extra=b"", timeout=8):
            self._ee05_reader_reply = None
            self._send_frame(FTYPE_CMD, bytes((0x0C, op, page)) + extra)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                self._pump(deadline - time.monotonic())
                reply = self._ee05_reader_reply
                if reply and reply[1:3] == (op, page):
                    return reply
            raise BodyError("EE05 reader command timed out")

        if operation == "page":
            if bitmap is None or len(bitmap) != EE05_WALLPAPER_BYTES:
                raise ValueError("Invalid EE05 reader bitmap")
            chunk_size = PAYLOAD_MAX - 9
            for offset in range(0, len(bitmap), chunk_size):
                result = exchange(struct.pack("<IH", token, offset) + bitmap[offset:offset + chunk_size])
                if not result[3]:
                    break
        elif operation == "begin":
            result = exchange(struct.pack("<I", book_crc32))
        elif operation in ("commit", "abort"):
            result = exchange(struct.pack("<I", token), timeout=20)
        else:
            result = exchange()
        _, _, _, ok, pages, current, next_page, ticket, upload_token, crc = result
        return {"result": "applied" if ok else "failed", "pages": pages, "page": current or None,
                "next_page": next_page or None, "ticket": ticket, "token": upload_token or None, "book_crc32": crc}

    def ee05_status(self, timeout=2.0):
        if not self.caps or self.caps[0] != "xiaoee05" or self.caps[1] < 2:
            raise BodyError("EE05 device status requires firmware version 2")
        self._ee05_status = None
        self._send_frame(FTYPE_CMD, bytes([0x09]))
        deadline = time.monotonic() + timeout
        while self._ee05_status is None:
            self._pump(deadline - time.monotonic())
        ticket, refresh, nerve, mv, pct, buttons, uptime, mac = self._ee05_status
        return {
            "online": True,
            "device": self.caps[0], "firmware": self.caps[1],
            "hardware_id": mac.hex() if any(mac) else None,
            "width": self.caps[2], "height": self.caps[3], "pixel_format": "mono1",
            "nerve": ("serial", "wifi", "ap", "ble")[nerve],
            "battery_mv": mv or None, "battery_percent": pct if mv else None,
            "uptime_ms": uptime, "buttons_down": [i + 1 for i in range(3) if buttons & (1 << i)],
            "ticket": ticket,
            "refresh": ("idle", "queued", "refreshing", "complete", "busy_timeout",
                        "spi_error", "incomplete")[refresh],
        }

    def ee05_firmware(self, action, *, hardware_id=None, current=None, version=None):
        """Control the board's own signed cloud OTA over its USB maintenance link."""
        if not self.caps or self.caps[0] != "xiaoee05":
            raise BodyError("EE05 firmware command requires EE05")
        if action not in ("status", "check", "apply") or (action != "apply" and version is not None):
            raise ValueError("未知 EE05 固件操作或参数")

        def exchange(op):
            self._app_request = request = (self._app_request + 1) & 0xffffffff
            self._ee05_firmware_reply = None
            data = struct.pack("<BBI", 0x3c, op, request)
            if op == 2:
                data += version.encode("ascii").ljust(32, b"\0")
            self._send_frame(FTYPE_CMD, data)
            deadline = time.monotonic() + 2.5
            while (remaining := deadline - time.monotonic()) > 0:
                self._pump(remaining)
                reply = self._ee05_firmware_reply
                if not reply or reply[1] != op or struct.unpack_from("<I", reply, 5)[0] != request:
                    continue
                accepted, state, percent = reply[2:5]
                transfer = reply[79] if len(reply) >= 80 else 0
                received, total = struct.unpack_from("<II", reply, 80) if len(reply) == 88 else (0, 0)
                target = reply[15:47].split(b"\0", 1)[0]
                running = reply[47:79].split(b"\0", 1)[0]
                if (accepted > 1 or state > 12 or percent > 100 or transfer > 2 or received > total or
                        not any(reply[9:15]) or not running or (state == 3 and not target) or
                        not re.fullmatch(rb"[A-Za-z0-9._+-]+", running) or
                        not re.fullmatch(rb"[A-Za-z0-9._+-]*", target)):
                    raise BodyError("Invalid EE05 firmware receipt")
                return {"accepted": bool(accepted), "state": state, "percent": percent, "transfer": transfer,
                        "received": received, "total": total, "hardware_id": reply[9:15].hex(),
                        "version": target.decode("ascii"), "current": running.decode("ascii")}
            raise BodyError("EE05 firmware receipt timeout")

        before = exchange(0)
        if ((hardware_id is not None and hardware_id != before["hardware_id"]) or
                (current is not None and current != before["current"])):
            raise ValueError("EE05 设备或运行版本已变化")
        if action == "status":
            return before
        if not hardware_id or not current or not before["accepted"] or before["state"] in (1, 4, 5, 6, 11):
            raise ValueError("请先核对 EE05 设备与固件状态，等待已有更新结束")
        if action == "apply":
            # Only the exact signed version offered by this board. Never pass
            # client-provided URLs, images, flash offsets or signing material.
            if (before["state"] != 3 or version != before["version"] or
                    not all(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) for v in (version, current)) or
                    tuple(map(int, version.split("."))) <= tuple(map(int, current.split(".")))):
                raise ValueError("请重新检查 EE05 官方固件，核对目标版本")
        result = exchange(1 if action == "check" else 2)
        if (result["hardware_id"] != hardware_id or result["current"] != current or
                (action == "apply" and result["accepted"] and result["version"] != version)):
            raise BodyError("EE05 firmware receipt changed; read status before continuing")
        return result

    def ee05_link(self, action, target, token, timeout=4):
        if not self.caps or self.caps[0] != "xiaoee05" or self.caps[1] < 3:
            raise BodyError("EE05 link switching requires firmware version 3")
        if target == "serial" and self.caps[1] < 4:
            raise BodyError("EE05 USB serial switching requires firmware version 4")
        fields = ({"trial": 1, "confirm": 2, "committed": 3}[action],
                  {"serial": 0, "wifi": 1, "ble": 3}[target], token)
        self._ee05_link_reply = None
        self._send_frame(FTYPE_CMD, struct.pack("<BBBI", 0x0A, *fields))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._pump(deadline - time.monotonic())
            if self._ee05_link_reply and self._ee05_link_reply[:3] == fields:
                return bool(self._ee05_link_reply[3])
        raise BodyError("EE05 did not acknowledge link switching")

    def drain_audio(self):
        """取走积累的全部 PCM 块(ear 模式)。返回 [bytes]。
        自带短超时泵:_pump 是"阻塞读一帧"语义,不主动泵的话 AUDIO 帧永远
        进不了队列(每个事件驱动 app 都会踩的坑,现已封装在这里)。"""
        for _ in range(200):
            try:
                self._pump(0.01)
            except (TimeoutError, BodyError, OSError) as e:
                if "timed out" in str(e).lower() or "timeout" in str(e).lower():
                    break
                raise
        out, self._audios = self._audios, []
        return out

    def audio_ctrl(self, on: bool):
        """开/关设备 PCM 上行(CMD 0x08 AUDIO_CTRL)。开 = 16k/16bit/mono 持续流。"""
        self._send_frame(FTYPE_CMD, bytes([0x08, 1 if on else 0]))

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    # ---- 内部 ----

    def _send_frame(self, ftype, payload):
        if len(payload) > PAYLOAD_MAX:
            raise BodyError("payload %d > %d" % (len(payload), PAYLOAD_MAX))
        frame = b"bo" + bytes([0x01, ftype]) + struct.pack("<H", len(payload)) + payload
        frame += struct.pack("<H", crc16(frame))
        if isinstance(self.sock, socket.socket):
            self.sock.sendall(frame)
        else:
            self.sock.write(frame)  # FileIO 与 pyserial Serial 同为 write

    def _recv_exact(self, n, timeout):
        deadline = time.time() + timeout
        buf = b""
        while len(buf) < n:
            remain = deadline - time.time()
            if remain <= 0:
                raise BodyError("recv timeout")
            if isinstance(self.sock, socket.socket):
                self.sock.settimeout(max(0.05, remain))
                chunk = self.sock.recv(n - len(buf))
                if not chunk:
                    raise BodyError("connection closed")  # socket EOF 是真断
            elif isinstance(self.sock, _serial.Serial):  # pyserial:b""=空闲
                chunk = self.sock.read(n - len(buf))
            else:  # FileIO(termios 路径):b""=空闲,继续等
                chunk = self.sock.read(n - len(buf))
            buf += chunk
        return buf

    def _recv_tcp_frame(self, timeout):
        # An idle timeout must not discard a partial TCP frame.
        deadline = time.monotonic() + timeout
        buf = self._tcp_rx
        while True:
            start = buf.find(b"bo\x01")
            if start < 0:
                del buf[:max(0, len(buf) - 2)]
            elif start:
                del buf[:start]
            if start >= 0 and len(buf) >= 6:
                length = struct.unpack_from("<H", buf, 4)[0]
                if length > PAYLOAD_MAX:
                    raise BodyError(f"frame too big: {length}")
                end = 8 + length
                if len(buf) >= end:
                    frame = bytes(buf[:end])
                    del buf[:end]
                    if crc16(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
                        raise BodyError("crc mismatch")
                    return frame[3], frame[6:-2]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BodyError("recv timeout")
            self.sock.settimeout(remaining)
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout as error:
                raise BodyError("recv timeout") from error
            if not chunk:
                raise BodyError("connection closed")
            buf.extend(chunk)

    def _recv_frame(self, timeout):
        if isinstance(self.sock, socket.socket):
            return self._recv_tcp_frame(timeout)
        hdr = self._recv_exact(6, timeout)
        # 魔数同步:流里混入非帧字节(固件 console 与帧共路)时逐字节滑动,
        # 直到 'bo\x01' 对齐 —— 日志污染从"崩 app"降级为"丢几个杂字节"。
        while not (hdr[:2] == b"bo" and hdr[2] == 0x01):
            hdr = hdr[1:] + self._recv_exact(1, timeout)
        (ln,) = struct.unpack("<H", hdr[4:6])
        if ln > PAYLOAD_MAX:
            raise BodyError("frame too big: %d" % ln)
        payload = self._recv_exact(ln, timeout) if ln else b""
        (crc,) = struct.unpack("<H", self._recv_exact(2, timeout))
        if crc != crc16(hdr + payload):
            raise BodyError("crc mismatch")
        return hdr[3], payload
