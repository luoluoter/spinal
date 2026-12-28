"""Registration of library tools for the Spinal MCP server."""
from app_library import checked_trust, publisher_fingerprint, same_review, trust_fields
from app_release_sources import configured_sources, fetch_app, list_releases
from organ_contract import execution_receipt
from preview_control import remote_json
import base64
import json
from types import SimpleNamespace


def register_library(app_library, board_app, board_app_report, expose, invoke_capability, lcd147_board_app, registry):
    def library_organ_kind(organ_id):
        with registry.lock:
            for adapter in registry.adapters.list(organ_id):
                if adapter.get("name") == "SenseCAP Watcher" and any(
                        cap["id"] == "board.app@1" for cap in adapter["capabilities"]):
                    return "watcher"
            return registry.organs.records.get(organ_id, {}).get("kind")

    def library_firmware(kind, organ_id):
        if kind == "watcher":
            return invoke_capability(organ_id, "board.app@1", {"operation": "identity"})["output"].get("firmware_sha256")
        if kind == "sticky":
            return registry.sticky_request(organ_id, "identity").get("firmware_sha256")
        if kind == "ee05":
            with registry.lock:
                source = registry.organs.displays.get(organ_id)
                identity = registry.organs.records[organ_id].get("usb_identity")
                usb = identity and registry.local_display_path(identity, kind)
            if usb:
                receipt = registry.ee05_usb_app(identity, None)
                if receipt.get("acknowledged"):
                    return receipt.get("firmware_version")
                raise ValueError("EE05 未返回固件回执")
            if not source:
                raise ValueError("EE05 没有可用网关")
            from gateway_client import request
            with request(source, "v1/probe", timeout=4) as response:
                receipt = json.load(response)
            if receipt.get("acknowledged"):
                return receipt.get("firmware_version")
            raise ValueError("EE05 未返回固件回执")
        if kind == "xiao-cam":
            from nerve_scan import gateway_ack

            with registry.lock:
                record = registry.organs.records.get(organ_id, {})
                path = registry.local_display_path(record.get("usb_identity"), kind)
                source = registry.organs.cameras.get(organ_id)
            receipt = registry.probe_usb_camera(path) if path else gateway_ack(source) if source else None
            if receipt and receipt.get("acknowledged"):
                return receipt.get("firmware_version")
            raise ValueError("XIAO Cam 未返回固件回执")
        owner = next((route for route in registry.snapshot()["organ_routes"] if route["organ_id"] == organ_id), None)
        if not owner:
            return lcd147_board_app(organ_id, "identity").get("firmware_sha256")
        payload = json.dumps({"organ_id": organ_id, "operation": "identity"})
        return remote_json(owner["ssh_target"], [
            "curl", "-fsS", "--max-time", "5", "-H", "X-Spinal-Command: 1",
            "-H", "Content-Type: application/json", "--data-binary", "@-",
            f"http://127.0.0.1:{owner['spinal_port']}/v1/commands/lcd147_board_app"
        ], payload, timeout=6).get("firmware_sha256")

    @expose(threaded=True)
    def app_library_list() -> dict:
        """List locally provisioned signed board apps."""
        return {"apps": app_library.list()}

    @expose(threaded=True)
    def app_library_export(item_id: str) -> dict:
        """Export a signed portable App package without keys or device settings."""
        return app_library.export_bundle(item_id)

    @expose(threaded=True)
    def app_library_import(bundle: dict) -> dict:
        """Verify and add a portable App using an already trusted release key."""
        return app_library.import_bundle(bundle)

    app_sources = registry.settings.with_name("app-release-sources.json")

    @expose(threaded=True)
    def app_release_sources() -> dict:
        """List deployment-configured App release sources and their pinned publishers."""
        return {"sources": [{"id": key, "publisher_fingerprint": source["publisher_sha256"]}
                            for key, source in configured_sources(app_sources).items()]}

    @expose(threaded=True)
    def app_release_list(source_id: str) -> dict:
        """Browse a signed App index from a configured source and pinned publisher."""
        return list_releases(app_sources, source_id, app_library.catalog())

    @expose(threaded=True)
    def app_library_fetch(source_id: str, item_id: str, expected_release: int | None = None,
                          expected_sha256: str | None = None) -> dict:
        """Fetch and verify an App without deploying it. Pass the selected version and package digest from the index."""
        return fetch_app(app_sources, app_library, source_id, item_id, expected_release, expected_sha256)

    @expose(threaded=True)
    def app_library_check(item_id: str, organ_id: str) -> dict:
        """Check a locally provisioned App against a live target before deployment."""
        details, _, _ = app_library.preflight(item_id, organ_id, library_organ_kind, board_app_report, library_firmware, library_trust_status)
        return details

    @expose(threaded=True)
    def app_library_install(item_id: str, organ_id: str, confirmation: dict) -> dict:
        """Install a previously checked App on the same target and board state."""
        return app_library.install(item_id, organ_id, confirmation, library_organ_kind,
                                   board_app_report, library_firmware, board_app, library_trust_status)

    trust_apps = {"lcd147": "spectrum", "ee05": "calendar", "xiao-cam": "camera_preview",
                  "sticky": "wordcards", "watcher": "heartbeat"}

    @expose(threaded=True)
    def app_library_owner_status(organ_id: str) -> dict:
        """Read publisher and ownership status. Missing owned means an older protocol."""
        return library_trust_status(organ_id)

    def library_trust_status(organ_id):
        kind = library_organ_kind(organ_id)
        if kind not in trust_apps:
            raise ValueError("此器官暂不支持发布者授权")
        app = trust_apps[kind]
        result = board_app(organ_id, "trust_status", app)
        if not isinstance(result, dict) or "hardware_id" not in result:
            if kind == "ee05":
                raise ValueError("EE05 显示网关未返回板端发布者状态，请核对网关版本和板端固件")
            raise ValueError("器官未回报发布者状态，请检查连接及底座版本")
        return checked_trust(result)

    @expose(threaded=True)
    def app_library_trust_prepare(organ_id: str, action: str, item_id: str | None = None) -> dict:
        """Prepare bind, unbind or once for an offline signature. grant/revoke are legacy publisher operations."""
        if action not in ("grant", "revoke", "bind", "unbind", "once"):
            raise ValueError("未知发布者信任操作")
        publisher = None
        if action in ("grant", "bind", "once"):
            item = app_library.catalog().get(item_id)
            if not item or not app_library._third_party(item) or item["kind"] != library_organ_kind(organ_id):
                raise ValueError("需要匹配器官板型的第三方签名 App")
            bundle = app_library.export_bundle(item_id)
            publisher = item["publisher"]
        trust = library_trust_status(organ_id)
        if action in ("bind", "unbind", "once"):
            if library_organ_kind(organ_id) == "ee05":
                raise ValueError("请在 EE05 的 USB 血契入口使用实体按键确认")
            if type(trust.get("owned")) is not bool:
                raise ValueError("当前固件或网关未回报认主能力，请先升级")
            if trust["owned"] != (action != "bind"):
                raise ValueError("请先抹除旧血契" if action == "bind" else "请先认主")
            if action == "once":
                if publisher_fingerprint(publisher) == trust["publisher_fingerprint"]:
                    raise ValueError("同主应用可直接安装")
                app_library.preflight(item_id, organ_id, library_organ_kind, board_app_report,
                                      library_firmware, library_trust_status, once=True)
        elif trust.get("owned"):
            raise ValueError("已认主，不能使用旧版发布者授权")
        if action == "grant" and publisher_fingerprint(publisher) == trust["publisher_fingerprint"]:
            raise ValueError("器官已授权该发布者，可以直接检查安装")
        if action == "revoke" and not trust["publisher_fingerprint"]:
            raise ValueError("器官当前没有授权第三方发布者")
        state = board_app_report(organ_id)
        if any(type(state.get(k)) is not int for k in ("boot_id", "generation")):
            raise ValueError("板端未返回启动和应用代次")
        if state["child_locked"]:
            raise ValueError("器官童锁已开启")
        return {"format": "spinal-app-trust-request-v1", "action": action, "organ_id": organ_id,
                **trust, "boot_id": state["boot_id"], "generation": state["generation"],
                "publisher": publisher, "item_id": item_id if publisher else None,
                **({"bundle": bundle} if action == "once" else {})}

    @expose(threaded=True)
    def app_library_trust_apply(permit: dict) -> dict:
        """Apply an owner-signed grant or revoke and read the device's resulting trust status."""
        if set(permit) != {"challenge", "signature"}:
            raise ValueError("需要设备所有者签过的授权文件")
        challenge = permit["challenge"]
        target = challenge["organ_id"]
        current = app_library_trust_prepare(target, challenge["action"], challenge["item_id"])
        if not same_review(current, challenge):
            raise ValueError("器官状态已变化，请重新生成授权请求")
        signature = permit["signature"]
        if not isinstance(signature, str) or len(signature) > 108:
            raise ValueError("所有者签名长度无效")
        signature = base64.b64decode(signature, validate=True)
        if challenge["action"] == "once":
            bundle = challenge["bundle"]
            header = base64.b64decode(bundle["manifest"], validate=True)[:40]
            result = board_app(target, "install", bundle["metadata"]["app"], boot_id=challenge["boot_id"],
                               generation=challenge["generation"], package_base64=bundle["elf"],
                               manifest_base64=base64.b64encode(header + signature).decode("ascii"))
            if result.get("result") != "applied":
                raise ValueError("板端拒绝本次安装许可")
            status = library_trust_status(target)
            after = board_app_report(target)
            if (any(status.get(k) != challenge[k] for k in
                    ("hardware_id", "publisher_epoch", "publisher_fingerprint", "owned"))
                    or after["boot_id"] != challenge["boot_id"] or after["generation"] == challenge["generation"]
                    or not any(entry["id"] == bundle["metadata"]["app"] for entry in after["apps"])):
                raise ValueError("无法确认安装结果，请重新读取板端清单")
            return execution_receipt({"result": "applied", "organ_id": target,
                                      "app": bundle["metadata"]["app"], **status},
                                     target, "app.once", "verified", result["execution"]["request_id"])
        data = trust_fields(challenge) + signature
        app = trust_apps[library_organ_kind(target)]
        result = board_app(target, "trust_update", app, boot_id=challenge["boot_id"],
                           generation=challenge["generation"],
                           package_base64=base64.b64encode(data).decode("ascii"))
        if result.get("result") != "applied":
            raise ValueError(f"器官拒绝授权变更（{result.get('result', '未回执')}）")
        trust = library_trust_status(target)
        expected = publisher_fingerprint(challenge["publisher"]) if challenge["publisher"] else None
        if ((challenge["action"] in ("bind", "unbind") and
             trust.get("owned") is not (challenge["action"] == "bind")) or
                trust["hardware_id"] != challenge["hardware_id"] or
                trust["publisher_epoch"] != challenge["publisher_epoch"] + 1 or
                trust["publisher_fingerprint"] != expected):
            raise ValueError("授权命令已回执，但无法确认器官最终状态")
        return execution_receipt({"result": "applied", "organ_id": target, **trust},
                                 target, "app." + challenge["action"], "verified", result["execution"]["request_id"])
    return SimpleNamespace(
        app_library_check=app_library_check,
        app_library_export=app_library_export,
        app_library_fetch=app_library_fetch,
        app_library_import=app_library_import,
        app_library_install=app_library_install,
        app_library_list=app_library_list,
        app_library_trust_apply=app_library_trust_apply,
        app_library_trust_prepare=app_library_trust_prepare,
        app_release_list=app_release_list,
        app_release_sources=app_release_sources,
        library_organ_kind=library_organ_kind,
        library_firmware=library_firmware,
    )
