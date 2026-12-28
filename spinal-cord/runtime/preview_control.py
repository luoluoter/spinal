"""Control a configured camera preview through the LCD's existing owner."""
import json
import re
import shlex
import subprocess

from body.client import BodyError


def remote_json(target, command, payload=None, *, include_http_status=False, timeout=9):
    if not re.fullmatch(r"(?:[\w][\w.-]*@)?[a-zA-Z0-9][a-zA-Z0-9.-]{0,100}", target, re.ASCII):
        raise ValueError("无效的中继目标")
    result = subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                             "-oConnectTimeout=3", target, shlex.join(command)], input=payload,
                            text=not isinstance(payload, bytes), capture_output=True, check=True, timeout=timeout)
    if include_http_status:
        body, _, status = result.stdout.rpartition(b"\n")
        return int(status), json.loads(body) if status == b"200" else None
    return json.loads(result.stdout)


def detector_health(detector):
    return remote_json(detector["host"], ["curl", "-fsS", "--max-time", "2",
                       f"http://127.0.0.1:{int(detector['port'])}/health"])


def control_preview(registry, local_command, operation):
    if operation not in ("status", "start", "detect", "stop"):
        raise ValueError("未知图传操作")
    profile = registry.settings.with_name("camera-preview.json")
    if not profile.is_file():
        return {"configured": False}
    config = json.loads(profile.read_text())
    organ_id = config["display"]
    metadata = {"configured": True, "display": organ_id,
                "host_node": config.get("host_node"), "route": config.get("route", [])}
    snapshot = registry.snapshot()
    device = next((entry for entry in snapshot["devices"]
                   if entry["identity"] == f"organ:{organ_id}" and entry.get("kind") == "lcd147"), None)
    if not device or device["state"] != "ready":
        if operation == "status":
            return {**metadata, "error": "图传 LCD147 当前不可用"}
        raise ValueError("图传 LCD147 当前不可用")
    owner = next((item for item in snapshot["organ_routes"] if item["organ_id"] == organ_id), None)

    if owner:
        target, port = owner["ssh_target"], owner["spinal_port"]
        if not re.fullmatch(r"(?:[\w][\w.-]*@)?[a-zA-Z0-9][a-zA-Z0-9.-]{0,100}", target, re.ASCII):
            raise ValueError("无效的中继目标")
        if type(port) is not int or not 0 < port < 65536:
            raise ValueError("无效的会话端口")

    def call(action, **expected):
        payload = {"organ_id": organ_id, "operation": action, "app": "camera_preview", **expected}
        if owner:
            return remote_json(target, ["curl", "-sS", "--max-time", "6",
                            f"http://127.0.0.1:{port}/v1/commands/lcd147_board_app",
                            "-H", "X-Spinal-Command: 1", "-H", "Content-Type: application/json",
                            "--data-binary", "@-"], json.dumps(payload))
        if not local_command:
            raise ValueError("没有可用的 LCD147 会话所有者")
        return local_command(**payload)

    detector = config.get("detector")
    if detector and not detector.get("host"):
        detector = None

    def relay_mode(mode=""):
        if not detector:
            return {"mode": "raw", "detection": None}
        script = """from pathlib import Path
import json, sys, time
path, stats = map(Path, sys.argv[1:3])
if sys.argv[3]:
    temp = path.with_suffix('.next')
    temp.write_text(sys.argv[3])
    temp.replace(path)
    stats.unlink(missing_ok=True)
mode = path.read_text().strip()
try:
    sample = json.loads(stats.read_text()) if mode == 'detect' else None
except FileNotFoundError:
    sample = None
if sample and (sample.get('generation') != path.stat().st_ino or
               time.time() - sample.get('observed_at', 0) > 4):
    sample = None
print(json.dumps({'mode': mode, 'detection': sample}))
"""
        return remote_json(detector["host"], ["python3", "-c", script, detector["mode_file"], detector["stats_file"], mode])

    try:
        state = call("status")
        if not state or state.get("result") != "applied":
            raise ValueError("LCD147 未返回应用状态")
        mode = relay_mode()
    except (BodyError, ValueError, OSError, subprocess.SubprocessError):
        if operation != "status":
            raise
        return {**metadata, "error": "暂时无法读取图传状态"}

    def switch(action, previous):
        updated = call(action, boot_id=previous["boot_id"], generation=previous["generation"])
        if not updated or updated.get("result") != "applied":
            raise ValueError(f"LCD147 拒绝切换：{updated.get('result') if updated else '无回执'}")
        return updated

    if operation != "status":
        if not state.get("camera_preview_available"):
            raise ValueError("LCD147 未安装图传取景器")
        if state.get("active") not in (0, 5):
            raise ValueError("其他应用正在使用 LCD147，请先退出该应用")
        if state.get("child_locked"):
            raise ValueError("LCD147 已锁定")
        if operation == "stop":
            if state["active"] == 5:
                state = switch("release", state)
        else:
            wanted = "detect" if operation == "detect" else "raw"
            if wanted == "detect" and not detector:
                raise ValueError("未配置 GPU 对象检测")
            if wanted == "detect" and mode["mode"] != wanted:
                if detector_health(detector).get("organ_id") != "yolo-detector":
                    raise ValueError("YOLO 推理器官未就绪")
            if mode["mode"] != wanted:
                if state["active"] == 5:
                    state = switch("release", state)
                mode = relay_mode(wanted)
            if state["active"] != 5:
                state = switch("activate", state)
    stats = call("preview_stats") if state["active"] == 5 else None
    return {**metadata, "installed": bool(state.get("camera_preview_available")),
            "active": state["active"] == 5, "occupied": state["active"] not in (0, 5),
            "active_app": state.get("active_app"),
            "locked": bool(state.get("child_locked")), "boot_id": state["boot_id"],
            "generation": state["generation"], "stats": stats,
            "detector_configured": bool(detector),
            "processing_organ": "organ:yolo-detector" if mode["detection"] else None, **mode}
