"""Signed app operations for the existing XIAO Cam serial owner."""
import base64
import binascii
import time
import struct
from secrets import randbits

from .client import BodyError
from .xiao_cam import JpegStream


COMMAND = 0x31
OPERATIONS = {"status": 1, "start": 2, "stop": 3}
BEGIN, APPEND, COMMIT, ABORT = range(4, 8)
CAMERA_APPS = {"camera_preview": 16, "camera_preview_economy": 17}


def camera_app_command(port, operation, package_base64=None, manifest_base64=None, app=None, **options):
    replies = []
    parser = JpegStream(on_app_reply=replies.append)

    def exchange(opcode, payload=b""):
        replies.clear()
        port.write(b"\nOTA " + (bytes((COMMAND, opcode)) + payload).hex().encode() + b"\n")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for _ in parser.feed(port.read(16384)):
                pass
            for reply in replies:
                if matching_reply(reply, opcode, payload):
                    return decode_reply(reply)
            replies.clear()
        raise BodyError("XIAO Cam 板端未确认 App 操作")

    return control_camera_app(exchange, operation, package_base64, manifest_base64, app, **options)


def matching_reply(reply, opcode, payload):
    return (reply[1] == opcode and
            ((len(reply) in (19, 46, 47) and reply[2:6] == payload[:4]) if opcode & 0xc0 == 0x40
             else len(reply) in (9, 10)))


def decode_reply(reply):
    if reply[1] & 0xc0 == 0x40:
        if len(reply) in (46, 47):
            return {"hardware_id": reply[6:12].hex(), "publisher_epoch": int.from_bytes(reply[12:14], "little"),
                    "publisher_fingerprint": reply[14:46].hex() if any(reply[14:46]) else None,
                    **({"owned": bool(reply[46])} if len(reply) == 47 and reply[46] in (0, 1) else {})}
        result, boot, generation, active, flags, _, version = struct.unpack("<BIIBBBB", reply[6:])
        names = ("applied", "busy", "stale", "unsupported", "denied", "failed", "locked")
        return {"result": names[result] if result < len(names) else "failed", "boot_id": boot,
                "generation": generation, "active": active, "version": version,
                "installed_apps": [name for name, app in CAMERA_APPS.items() if flags & (1 << (app - 13))]}
    result = {"result": "applied" if reply[2] == 0 else "failed",
              "installed": reply[3], "active": reply[4], "release": int.from_bytes(reply[5:9], "little")}
    if len(reply) == 10:
        result["installed_apps"] = [name for name, app in CAMERA_APPS.items() if reply[9] & (1 << (app - 16))]
    return result


def control_camera_app(exchange, operation, package_base64=None, manifest_base64=None, app=None,
                       boot_id=None, generation=None, standard=False):
    app_id = CAMERA_APPS.get(app or "camera_preview")
    if app_id is None:
        raise ValueError("未知 XIAO Cam App")

    def send_standard(opcode, payload=b""):
        header = struct.pack("<IIIB", randbits(32), boot_id or 0, generation or 0, 0xfe if opcode == 11 else app_id)
        return exchange(opcode | 0x40, header + payload)

    guarded = boot_id is not None or generation is not None
    if guarded and any(type(v) is not int or not 0 <= v <= 0xffffffff for v in (boot_id, generation)):
        raise ValueError("需要有效的启动标识与应用代次")
    if operation == "trust_status":
        return send_standard(11)
    if operation == "trust_update":
        if not guarded or not package_base64 or len(package_base64) > 232:
            raise ValueError("需要器官状态和已签名的来源授权")
        return send_standard(12, base64.b64decode(package_base64, validate=True))
    if standard and operation in ("list", "status"):
        try:
            return send_standard(0 if operation == "list" else 1)
        except BodyError:
            pass  # Previously deployed firmware only has the legacy envelope.
    if standard and not guarded and operation in ("start", "stop", "switch", "install"):
        try:
            state = send_standard(1)
        except BodyError:
            state = {}
        if state.get("result") == "applied" and "boot_id" in state:
            boot_id, generation = state["boot_id"], state["generation"]
            guarded = True
    if guarded and operation in ("start", "stop", "switch"):
        return send_standard(3 if operation == "stop" else 2)

    def send(opcode, payload=b""):
        if guarded:
            return send_standard(opcode, payload)
        if app is None and operation not in ("list", "switch"):
            return exchange(opcode, payload)
        result = exchange(opcode | 0x80, bytes([app_id]) + payload)
        if ("installed_apps" not in result and result["result"] == "failed"
                and app_id == 16 and operation != "switch"):
            return exchange(opcode, payload)
        return result

    if operation == "list":
        return send(OPERATIONS["status"])
    if operation == "switch":
        return send(OPERATIONS["start"])
    if operation in OPERATIONS:
        return send(OPERATIONS[operation])
    if operation != "install":
        raise ValueError("未知 XIAO Cam App 操作")
    try:
        if not package_base64 or len(package_base64) > 10924 or not manifest_base64 or len(manifest_base64) > 160:
            raise ValueError
        package = base64.b64decode(package_base64, validate=True)
        manifest = base64.b64decode(manifest_base64, validate=True)
        if not 52 <= len(package) <= (4096 if guarded else 8192) or not 40 < len(manifest) <= 120:
            raise ValueError
    except (ValueError, TypeError, binascii.Error) as error:
        raise ValueError("需要有效的签名清单和 XIAO Cam ELF") from error

    result = send(BEGIN, manifest)
    if result["result"] != "applied":
        return result
    committed = False
    try:
        for offset in range(0, len(package), 1024):
            result = send(APPEND, package[offset:offset + 1024])
            if result["result"] != "applied":
                return result
        result = send(COMMIT)
        committed = result["result"] == "applied"
        return result
    finally:
        if not committed:
            try:
                send(ABORT)
            except (OSError, BodyError):
                pass
