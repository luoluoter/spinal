"""Board app protocol on the current EE05 connection, USB or gateway."""
import base64
from pathlib import Path
import struct
import time

from app_library import AppLibrary, SUPPORTED, checked_trust, publisher_der, publisher_fingerprint, same_review


def _same_state(reply, expected):
    return reply and all(reply.get(k) == v for k, v in expected.items())


def _owner(body, expected):
    # Firmware only answers OWNER_STATUS on USB. TRUST_STATUS also works
    # wirelessly, but a legacy publisher grant is not proof of ownership.
    reply = body.board_app("owner_status", timeout=2)
    if not reply or reply.get("result") == "unsupported":
        return None
    if not _same_state(reply, expected) or "owned" not in reply:
        raise ValueError("EE05 归属或应用状态已变化，请重新检查")
    return {**checked_trust(reply), **expected}


def _ink_authorize(body, args, status, expected, slot):
    """Keep the complete physical confirmation on one connection and generation."""
    mode = args.get("mode")
    if mode not in ("bind", "guest") or slot not in (34, 37):
        raise ValueError("只支持 EE05 画稿认主或单次安装")
    if not _same_state(status, expected) or status.get("result") != "applied" or status.get("active") != 0:
        raise ValueError("请核对 EE05 状态并停止运行中的应用")
    publisher = args["publisher_base64"]
    key = publisher_der(publisher)
    fingerprint = publisher_fingerprint(publisher)
    manifest = base64.b64decode(args["manifest_base64"], validate=True)
    elf = base64.b64decode(args["package_base64"], validate=True)
    if not 40 < len(manifest) <= 120:
        raise ValueError("画稿签名清单长度无效")
    release, = struct.unpack_from("<I", manifest, 4)
    # Use the actual publisher from this signed package. No catalog or
    # local trust pins are consulted by the gateway.
    item = {"kind": "ee05", "app": args["app"], "publisher": publisher, "release": release}
    AppLibrary(Path("."))._validate_elf(item, elf, manifest)
    versions = body.board_app("releases", timeout=2)
    if not _same_state(versions, expected) or "releases" not in versions:
        raise ValueError("EE05 槽位状态已变化，请重新检查")
    installed = versions["releases"]
    if ((slot in installed) != bool(status["installed_mask"] & (1 << (slot - 32))) or
            release <= installed.get(slot, 0)):
        raise ValueError("EE05 槽位版本已变化或已安装同版及更新版本")
    binding = mode == "bind"
    owner = _owner(body, expected)
    if owner is None:
        raise ValueError("请通过 USB 连接支持认主的 EE05")
    reviewed = {k: args[k] for k in ("hardware_id", "publisher_epoch", "publisher_fingerprint")}
    if not same_review(owner, {**expected, **reviewed, "owned": not binding}):
        raise ValueError("EE05 归属或目标已变化，请重新检查")
    if binding and (owner["publisher_fingerprint"] or owner["publisher_epoch"] == 65535):
        raise ValueError("无法覆盖原有发布者授权")
    if not binding and owner["publisher_fingerprint"] == fingerprint:
        raise ValueError("同主应用请直接安装")
    code = 1 if binding else slot
    data = (bytes([slot]) if binding else b"") + key + manifest

    def exchange(operation):
        return body.board_app(operation, expected=expected, app=code, data=data, timeout=3)

    receipt = exchange("owner_request")
    if not _same_state(receipt, expected) or receipt.get("result") != "applied":
        raise ValueError("未收到 EE05 授权请求回执，请核对设备")
    # The board grants one 60-second window. Only an explicit 'locked'
    # response permits another poll. Never re-send a lost approval.
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        time.sleep(.4)
        reply = exchange("owner_commit")
        if _same_state(reply, expected) and reply.get("result") == "locked":
            continue
        after = {**expected, "generation": (expected["generation"] + int(binding)) & 0xffffffff}
        if not _same_state(reply, after) or reply.get("result") != "applied":
            raise ValueError("EE05 授权已取消、超时或结果未知，请重新读取")
        if not binding:
            # The board has started the approved transfer. A second BEGIN
            # would invalidate this single-install session.
            result = body.write_started_board_app(elf, expected, slot)
            if not result or (result.get("result") == "applied" and not _same_state(
                    result, {**expected, "generation": (expected["generation"] + 1) & 0xffffffff})):
                raise ValueError("EE05 单次安装回执不完整，请重新读取")
            return result
        updated = _owner(body, after)
        if updated != {**owner, **after, "owned": True, "publisher_fingerprint": fingerprint,
                       "publisher_epoch": owner["publisher_epoch"] + 1}:
            raise ValueError("未能核实 EE05 认主结果，请重新读取")
        return {"result": "applied", **updated}
    raise ValueError("等待 EE05 按键确认超时，请重新读取")


def board_app(body, args):
    operation = args["operation"]
    if operation == "ink_firmware":
        if set(args) - {"operation", "action", "hardware_id", "current", "version"}:
            raise ValueError("EE05 固件只支持查询和按版本升级")
        return body.ee05_firmware(args.get("action"), hardware_id=args.get("hardware_id"),
                                  current=args.get("current"), version=args.get("version"))
    apps = SUPPORTED["ee05"]
    app = apps.get(args.get("app"))
    status = body.board_app("status", timeout=2)
    if not status or status["version"] != 7:
        return {"result": "unsupported"}
    if operation in ("status", "list"):
        status["installed_apps"] = [name for name, slot in apps.items()
                                    if status["installed_mask"] & (1 << (slot - 32))]
        if operation == "list":
            versions = body.board_app("releases", timeout=1)
            if (versions and "releases" in versions and
                    all(versions.get(key) == status[key] for key in ("boot_id", "generation"))):
                release_by_slot = versions["releases"]
                status["installed_releases"] = {
                    name: release_by_slot[apps[name]] for name in status["installed_apps"]
                    if apps[name] in release_by_slot
                }
        return status
    if operation == "trust_status":
        owner = _owner(body, {k: status[k] for k in ("boot_id", "generation")})
        if owner:
            return owner
        trust = body.board_app(operation, timeout=2) or {"result": "unsupported"}
        return {k: v for k, v in trust.items() if k != "owned"}
    if not app and operation != "trust_update":
        raise ValueError("未知 EE05 App")
    expected = {key: args[key] for key in ("boot_id", "generation")}
    if any(type(value) is not int or not 0 <= value <= 0xffffffff for value in expected.values()):
        raise ValueError("需要当前 boot_id 和 generation")
    if operation == "ink_authorize":
        return _ink_authorize(body, args, status, expected, app)
    if operation == "trust_update":
        data = base64.b64decode(args["package_base64"], validate=True)
        if not 3 < len(data) <= 174:
            raise ValueError("发布者授权文件长度无效")
        return body.board_app(operation, expected=expected, data=data, timeout=3) or {"result": "failed"}
    if operation == "install":
        package = base64.b64decode(args["package_base64"], validate=True)
        manifest = base64.b64decode(args["manifest_base64"], validate=True)
        if not 52 <= len(package) <= 4096 or not 40 < len(manifest) <= 120:
            raise ValueError("EE05 ELF 或签名清单大小无效")
        result = body.install_board_app(package, expected, app, manifest)
    else:
        action = {"start": "activate", "switch": "activate", "stop": "release"}[operation]
        result = body.board_app(action, expected=expected, app=app, timeout=3)
    return result or {"result": "failed", "error": "EE05 未回执"}
