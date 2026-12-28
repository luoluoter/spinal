"""Reviewed deployment of locally signed EE05 artwork. Never receives a private key."""
import base64
import hashlib
import re

from app_library import checked_trust, publisher_fingerprint, same_review, SUPPORTED

SLOTS = ("today", "calendar")


def require(condition, message="设备或画稿已变化，请重新核对"):
    if not condition:
        raise ValueError(message)


def uint(value):
    return type(value) is int and 0 <= value <= 0xffffffff


class InkDeployment:
    """Pin one board, owner, firmware, and inventory through all state transitions."""

    def __init__(self, library, kind, firmware, report, command, authorize):
        self.library = library
        self.kind = kind
        self.firmware = firmware
        self.report = report
        self.command = command
        self.authorize = authorize

    def plan(self, organ_id):
        require(self.kind(organ_id) == "ee05")
        board = self.report(organ_id)
        require(isinstance(board, dict) and board.get("source") == "board_ack" and board.get("kind") == "ee05" and
                board.get("organ_id") == organ_id and board.get("inventory_complete") is True and
                uint(board.get("boot_id")) and uint(board.get("generation")), "无法确认板端清单")
        require(not board.get("child_locked"), "童锁已开启")
        require(isinstance(board.get("apps"), list) and "active_app" in board and "run_state" in board)
        slots = {}
        for entry in board["apps"]:
            require(isinstance(entry, dict) and isinstance(entry.get("id"), str))
            name = entry["id"]
            require(name in SUPPORTED["ee05"] and name not in slots and uint(entry.get("release"))
                    and entry["release"] > 0, "无法确认槽位版本")
            slots[name] = entry["release"]
        active = board["active_app"]
        require((active is None and board["run_state"] == "idle") or
                (isinstance(active, str) and active in slots and board["run_state"] == "running"))
        version = self.firmware("ee05", organ_id)
        require(isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9._+-]{1,96}", version),
                "无法确认固件版本")
        raw = self.command(organ_id, "trust_status", "calendar")
        require(isinstance(raw, dict))
        identity = checked_trust(raw)
        require("owned" in identity, f"需要支持认主回读的网关和固件（当前 {version}）")
        require(all(same_review(raw.get(k), board[k]) for k in ("boot_id", "generation")))
        require(identity["owned"] or not identity["publisher_fingerprint"], "设备已有旧版发布者授权")
        return {**identity, "organ_id": organ_id, "boot_id": board["boot_id"], "generation": board["generation"],
                "firmware": version, "slots": slots, "active_app": active}

    def install(self, organ_id, item_id, confirmation):
        # Re-verify both signatures and the exact release before even stopping an active app.
        bundle = self.library.export_bundle(item_id)
        meta = bundle["metadata"]
        slot, release = meta["app"], meta["release"]
        require(meta["kind"] == "ee05" and slot in SLOTS and uint(release) and "publisher" in bundle)
        fingerprint = publisher_fingerprint(bundle["publisher"])
        digest = hashlib.sha256(base64.b64decode(bundle["elf"], validate=True)).hexdigest()
        view = self.plan(organ_id)
        require(view["firmware"] == meta["firmware"] and release > view["slots"].get(slot, 0))
        mode = "bind" if not view["owned"] else (
            "owner" if view["publisher_fingerprint"] == fingerprint else "guest")
        expected = {"plan": view, "mode": mode, "item_id": item_id, "fingerprint": fingerprint,
                    "sha256": digest, "slot": slot, "release": release, "run": True}
        require(same_review(expected, confirmation))
        require(view["publisher_epoch"] < 65535 or mode != "bind", "认主代次已用尽")

        def transition(before, **changes):
            after = self.plan(organ_id)
            require(after["generation"] == (before["generation"] + 1) % (1 << 32) and same_review(
                {**before, **changes, "generation": after["generation"]}, after))
            return after

        def applied(result):
            require(isinstance(result, dict) and
                    ("generation" not in result or same_review(result["generation"], (view["generation"] + 1) % (1 << 32))) and
                    result.get("result") == "applied" and
                    result.get("organ_id", organ_id) == organ_id and
                    same_review(result.get("boot_id", view["boot_id"]), view["boot_id"]),
                    "未确认操作回执，请先刷新板端状态")

        if view["active_app"] is not None:
            applied(self.command(organ_id, "stop", view["active_app"],
                                 boot_id=view["boot_id"], generation=view["generation"]))
            view = transition(view, active_app=None)
        if mode != "owner":
            # The device requires a physical long press. A one-time grant also
            # performs the install, so it must never be followed by a second BEGIN.
            request = {k: view[k] for k in ("boot_id", "generation", "hardware_id",
                                             "publisher_epoch", "publisher_fingerprint")}
            applied(self.authorize(organ_id, {**request, "operation": "ink_authorize", "mode": mode,
                    "app": slot, "publisher_base64": bundle["publisher"],
                    "manifest_base64": bundle["manifest"], "package_base64": bundle["elf"]}))
            if mode == "bind":
                view = transition(view, owned=True, publisher_fingerprint=fingerprint,
                                  publisher_epoch=view["publisher_epoch"] + 1)
        if mode != "guest":
            def owner(target):
                # Same key alone is insufficient. Check hardware, epoch and generation.
                require(same_review(view, self.plan(target)))
                return checked_trust(view)

            def inspect(target):
                state = self.report(target)
                require(all(same_review(state.get(k), view[k]) for k in ("boot_id", "generation")))
                return state

            args = (self.kind, inspect, self.firmware)
            details, _, _ = self.library.preflight(item_id, organ_id, *args, owner)
            reviewed = details["confirmation"]
            require(reviewed["sha256"] == digest and reviewed["release"] == release and
                    reviewed["app"] == slot and same_review(self.library.export_bundle(item_id), bundle))

            def write(*args, **kwargs):
                raw = self.command(*args, **kwargs)
                applied(raw)  # The generic App library normalizes away generation.
                return raw

            applied(self.library.install(item_id, organ_id, reviewed, *args, write, owner))

        view = transition(view, slots={**view["slots"], slot: release})
        applied(self.command(organ_id, "start", slot, boot_id=view["boot_id"], generation=view["generation"]))
        final = transition(view, active_app=slot)
        return {"result": "applied", "organ_id": organ_id, "app": slot, "release": release,
                "mode": mode, "sha256": digest, "observed": final}
