"""One-step Body device upgrade using a deployment-managed release catalog."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import ota_transport as ota
from body.release_source import HTTPSReleaseSource
from release_catalog import MAX_CATALOG, MAX_SIGNATURE, read_limited, verify_catalog, verify_catalog_bytes


def configured_release_catalog(config, release_dir):
    catalog = config["release_catalog"]
    public_key = release_dir / catalog["public_key"]
    if "base_url" in catalog:
        remote = HTTPSReleaseSource(catalog["base_url"])
        releases = verify_catalog_bytes(remote.read(catalog["manifest"], MAX_CATALOG),
                                        remote.read(catalog["signature"], MAX_SIGNATURE), public_key)
        return releases, release_dir, remote
    manifest = release_dir / catalog["manifest"]
    return (verify_catalog(manifest, release_dir / catalog["signature"], public_key),
            manifest.parent, None)


def choose_release(catalog, status, board="lcd147"):
    matches = [release for release in catalog
               if release.get("board") == board and tuple(release.get("layout", ())) == status.layout]
    if not status.layout or len(matches) != 1:
        raise ValueError("当前设备没有匹配的已发布版本。设备保持原版本。")
    return matches[0]


def load_image(release, directory, status, *, signed=False, remote=None):
    if status.slot not in (0x10, 0x11):
        raise ValueError("设备需要先完成首次升级准备。")
    inactive_size = status.layout[3 if status.slot == 0x10 else 1]
    if remote:
        image = remote.read(release["image"], inactive_size)
    else:
        path = directory / release["image"]
        if signed and path.is_symlink():
            raise ValueError("发布镜像须为目录中的实际文件")
        image = read_limited(path, inactive_size)
    if not image or hashlib.sha256(image).hexdigest() != release["sha256"]:
        raise ValueError("升级包校验失败。设备保持原版本。")
    build = ota.build_id(image, release["board"])
    version = release["version"]
    if re.match(r"^\d+\.\d+\.\d+(?:$|[-+])", version):
        # ESP image header (24), segment header (8), descriptor version offset (16).
        embedded = image[48:80].split(b"\0", 1)[0].decode("ascii", errors="replace")
        if embedded != version:
            raise ValueError("发布版本与固件镜像内版本不一致。设备保持原版本。")
    return image, build


def main():
    parser = argparse.ArgumentParser(description="升级已登记的 Body 设备")
    parser.add_argument("device", nargs="?", help="设备名称。如只有一台可省略")
    parser.add_argument("--check", action="store_true", help="只检查是否有更新")
    parser.add_argument("--check-json", action="store_true", help="只检查更新，返回 JSON 状态")
    parser.add_argument("--expected-version", help="只允许使用刚确认的发布版本")
    parser.add_argument("--expected-sha256", help="只允许使用刚核对的镜像 SHA-256")
    parser.add_argument("--list-releases", action="store_true", help="仅验签并列出固件目录，返回 JSON")
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.config is None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "spinal-cord/runtime"))
        from user_profile import default_settings_path
        args.config = default_settings_path().with_name("firmware.json")

    def failed(status, message):
        print(json.dumps({"status": status}) if args.check_json else message)
        return 1

    try:
        config = json.loads(args.config.read_text())
    except FileNotFoundError:
        return failed("source_unavailable", "这台机体尚未配置固件发布入口。设备保持原版本。")
    except (OSError, ValueError):
        return failed("configuration_invalid", "无法读取固件升级配置。")
    if args.list_releases:
        try:
            releases, _, _ = configured_release_catalog(config, args.config.parent)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            print("无法读取已配置的签名固件发布目录", file=sys.stderr)
            return 1
        print(json.dumps({"releases": [{key: release[key] for key in ("board", "layout", "version")}
                                      for release in releases]}))
        return 0
    devices = config.get("devices") if isinstance(config, dict) else None
    if not isinstance(devices, dict):
        return failed("configuration_invalid", "固件升级配置没有有效的设备登记。")
    name = args.device or (next(iter(devices)) if len(devices) == 1 else "")
    if name not in devices:
        return failed("device_not_registered", "请选择要升级的设备。" +
                      (" 可选：" + "、".join(devices) if devices else " 当前没有已登记的设备。"))
    device = devices[name]
    if not isinstance(device, dict) or any(not isinstance(device.get(key), str) or not device[key]
                                           for key in ("board", "target", "hardware_id")):
        return failed("configuration_invalid", "目标设备的板型、连接或硬件身份配置无效。")
    if device["board"] not in ota.PROJECTS:
        return failed("board_unsupported", f"{name} 尚未开放一键升级。设备保持原版本。")
    remote = None
    release_dir = args.config.parent
    try:
        if "release_catalog" in config:
            releases, release_dir, remote = configured_release_catalog(config, release_dir)
        else:
            releases = config["releases"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        return failed("catalog_unverified", f"无法验证固件发布目录：{error}。未连接或写入设备。")
    try:
        with ota.open_board(device["target"], device["board"]) as board:
            status = ota.status(board)
    except (OSError, ota.BodyError):
        return failed("device_unavailable", f"暂时无法进入 {name} 的升级会话。请检查设备是否在线、是否正被应用使用或尚未完成首次升级准备。未写入固件。")
    if not status.hardware_id or status.hardware_id != device["hardware_id"].lower():
        return failed("device_identity_mismatch", f"连接上的设备与登记的 {name} 不一致。未写入固件。")
    if status.pending:
        return failed("trial_in_progress", f"{name} 正在试运行。请等这次升级完成。")
    try:
        release = choose_release(releases, status, device["board"])
    except (ValueError, KeyError) as error:
        return failed("release_not_matched", f"{name} 无法升级：{error}")
    try:
        if args.expected_version is not None and release["version"] != args.expected_version:
            raise ValueError("发布版本已变化，请重新检查并确认。未下载或写入固件。")
        if args.expected_sha256 is not None and release["sha256"] != args.expected_sha256:
            raise ValueError("固件镜像已变化，请重新检查并确认。未下载或写入固件。")
        image, build = load_image(release, release_dir, status, signed="release_catalog" in config, remote=remote)
    except (OSError, ValueError, KeyError) as error:
        return failed("image_unverified", f"{name} 无法升级：{error}")
    if args.check_json:
        print(json.dumps({"status": "up_to_date" if build == status.build else "update_available",
                          "device": name, "board": device["board"], "version": release["version"],
                          "sha256": release["sha256"]}, ensure_ascii=False))
        return 0
    if build == status.build:
        print(f"{name} 已是发布版本 {release['version']}。")
        return 0
    if args.check:
        print(f"{name} 有可用更新 {release['version']}。尚未写入设备。")
        print(f"镜像 SHA-256：{release['sha256']}")
        return 0
    print(f"正在升级 {name} 到 {release['version']}。设备会短暂重启。", flush=True)
    try:
        ota.perform_update(device["target"], args.config.parent / device["signing_key"],
                           image, status.build.hex(), layout=status.layout,
                           hardware_id=status.hardware_id, board_type=device["board"])
    except (OSError, ota.BodyError, subprocess.CalledProcessError) as error:
        print(f"{name} 未确认升级成功。", file=sys.stderr)
        print(error, file=sys.stderr)
        return 1
    print(f"{name} 已升级至 {release['version']}，启动与板级能力已通过检查。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
