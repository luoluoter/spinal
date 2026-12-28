"""Local, operator-provisioned library for signed board ELF releases."""
import base64
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
from tempfile import NamedTemporaryFile
from threading import Lock

# Keys name board ABI slots. A signed release ID and its publisher identify the app.
# LCD147 slot 2 has a separate loader and does not accept these HID manifests.
SUPPORTED = {
    "watcher": {"heartbeat": 1, "canvas": 2},
    "lcd147": {"pointer": 3, "camera_preview": 5, "spectrum": 1, "touch_trigger": 4, "time_stop": 7},
    "xiao-cam": {"camera_preview": 16, "camera_preview_economy": 17},
    "ee05": {"calendar": 34, "wallpaper": 35, "reader": 36, "today": 37},
    "sticky": {"wordcards": 48},
}
ELF_LIMITS = {"watcher": 20480, "ee05": 4096, "sticky": 65536, "xiao-cam": 4096}
DOMAIN = b"BODY-APP-HID-SLOT-V1"
SHARED_LCD = set(SUPPORTED["lcd147"])
DRAFT_FORMAT = "spinal-app-draft-v1"
SHARE_FORMAT = "spinal-app-v1"
SHARE_FIELDS = ("name", "description", "kind", "app", "release", "firmware")
INDEX_FORMAT = "spinal-app-index-v1"
MAX_APP_PACKAGE = 128 * 1024
MAX_INDEX_ITEMS = 64


def index_message(publisher, items):
    payload = {"format": INDEX_FORMAT, "publisher": publisher, "items": items}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def publisher_der(encoded):
    if not isinstance(encoded, str) or len(encoded) != 124:
        raise ValueError("发布公钥格式无效")
    der = base64.b64decode(encoded, validate=True)
    if len(der) != 91 or not der.startswith(bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d03010703420004")):
        raise ValueError("发布公钥须为 P-256 DER")
    return der


def publisher_fingerprint(encoded):
    return hashlib.sha256(publisher_der(encoded)).hexdigest()


def verify_p256(public_key, signature, message, error):
    with NamedTemporaryFile() as key, NamedTemporaryFile() as sig:
        key.write(public_key)
        key.flush()
        sig.write(signature)
        sig.flush()
        result = subprocess.run(["openssl", "dgst", "-sha256", "-verify", key.name,
                                 "-signature", sig.name],
                                input=message, capture_output=True, timeout=3)
    if result.returncode:
        raise ValueError(error)


def publisher_pem(encoded):
    publisher_der(encoded)
    return b"-----BEGIN PUBLIC KEY-----\n" + encoded.encode("ascii") + b"\n-----END PUBLIC KEY-----\n"


def checked_trust(result):
    """Normalize board evidence without inferring ownership on legacy firmware."""
    hardware, epoch = result.get("hardware_id"), result.get("publisher_epoch")
    key = result.get("publisher_fingerprint")
    if (not isinstance(hardware, str) or not re.fullmatch(r"[0-9a-f]{12}", hardware)
            or type(epoch) is not int or not 0 <= epoch <= 65535
            or "publisher_fingerprint" not in result
            or (key is not None and (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key)))
            or ("owned" in result and type(result["owned"]) is not bool)
            or (result.get("owned") and not key)):
        raise ValueError("板端发布者状态不完整，无法确认授权")
    return {k: result[k] for k in ("hardware_id", "publisher_epoch", "publisher_fingerprint", "owned")
            if k in result}


def same_review(expected, received):
    # Python treats True, 1 and 1.0 as equal. Wire confirmations must not.
    return json.dumps(expected, sort_keys=True, allow_nan=False) == json.dumps(
        received, sort_keys=True, allow_nan=False)


def trust_message(challenge, fields):
    return (b"SPINAL-APP-TRUST-V1" + bytes.fromhex(challenge["hardware_id"])
            + struct.pack("<II", challenge["boot_id"], challenge["generation"]) + fields)


def trust_fields(challenge):
    action = challenge["action"]
    codes = {"revoke": 0, "grant": 1, "bind": 2, "unbind": 3}
    if action not in codes:
        raise ValueError("未知发布者信任操作")
    fields = struct.pack("<BH", codes[action], challenge["publisher_epoch"])
    return fields + (publisher_der(challenge["publisher"]) if action in ("grant", "bind") else b"")


def once_message(request):
    bundle = request["bundle"]
    meta = bundle["metadata"]
    header = base64.b64decode(bundle["manifest"], validate=True)[:40]
    return (b"BODY-APP-ONCE-V1" + bytes.fromhex(request["hardware_id"]) +
            struct.pack("<IIHB", request["boot_id"], request["generation"], request["publisher_epoch"],
                        SUPPORTED[meta["kind"]][meta["app"]]) + header)


def share_message(item_id, metadata, elf, manifest):
    envelope = {"format": SHARE_FORMAT, "id": item_id, "metadata": metadata,
                "elf_sha256": hashlib.sha256(elf).hexdigest(),
                "manifest_sha256": hashlib.sha256(manifest).hexdigest()}
    return json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


class AppLibrary:
    def __init__(self, root: Path):
        self.root = root
        self.write_lock = Lock()

    def catalog(self):
        try:
            catalog = json.loads((self.root / "catalog.json").read_text())
        except FileNotFoundError:
            return {}
        if not isinstance(catalog, dict):
            raise ValueError("本地 App 目录格式无效")
        return {key: item for key, item in catalog.items()
                if item.get("kind") != "ee05" or item.get("app") in SUPPORTED["ee05"]}

    def list(self):
        return [{"id": key, "shareable": bool(value.get("share_signature")),
                 "trust_state": ("unsigned" if value["kind"] == "draft" else
                                 "third_party" if self._third_party(value) else "configured"),
                 "publisher_fingerprint": publisher_fingerprint(value["publisher"]) if value.get("publisher") else None,
                 **{field: value[field] for field in ("name", "description", "kind", "app", "release")}}
                for key, value in self.catalog().items()]

    def _file(self, name, limit):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
            raise ValueError("本地 App 文件名无效")
        path = self.root / name
        if path.is_symlink():
            raise ValueError("本地 App 文件须在产物目录内")
        with path.open("rb") as file:
            data = file.read(limit + 1)
        if len(data) > limit:
            raise ValueError("本地 App 超出目标槽容量")
        return data

    def _pinned_der(self, kind, suffix):
        try:
            pinned = self._file(f"{kind}-{suffix}.pem", 4096)
        except FileNotFoundError:
            return None
        result = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"],
                                input=pinned, capture_output=True, timeout=3)
        return result.stdout if result.returncode == 0 else None

    def _third_party(self, item):
        if not item.get("publisher"):
            return False
        publisher = publisher_der(item["publisher"])
        return not any(publisher == self._pinned_der(item["kind"], suffix)
                       for suffix in ("public", "release-public"))

    def _verify(self, kind, signature, message, error, publisher=None):
        try:
            public_key = publisher_pem(publisher) if publisher else self._file(f"{kind}-public.pem", 4096)
        except FileNotFoundError:
            raise ValueError(f"未配置 {kind} 的可信发布公钥") from None
        verify_p256(public_key, signature, message, error)

    def _validate_elf(self, item, elf, manifest):
        kind, app = item["kind"], item["app"]
        app_number = SUPPORTED.get(kind, {}).get(app)
        if app_number is None:
            raise ValueError("不支持此板型或应用槽位。旧版分享包请由原发布者按当前槽位重新签发。")
        limit = ELF_LIMITS.get(kind, 8192)
        if (not 52 <= len(elf) <= limit or elf[:6] != b"\x7fELF\x01\x01" or
                elf[18:20] != b"^\x00" or not 40 < len(manifest) <= 120):
            raise ValueError("需要有效的 ESP32-S3 ELF 和签名清单")
        release = item["release"]
        digest = hashlib.sha256(elf).digest()
        if manifest[:40] != struct.pack("<II", len(elf), release) + digest:
            raise ValueError("ELF 与发布清单的大小、摘要或序号不匹配")
        self._verify(kind, manifest[40:], DOMAIN + bytes([app_number]) + manifest[:40], "ELF 签名验证失败", item.get("publisher"))
        return digest

    def _payload(self, item):
        return (self._file(item["elf"], ELF_LIMITS.get(item["kind"], 8192)), self._file(item["manifest"], 120))

    def export_bundle(self, item_id):
        item = self.catalog().get(item_id)
        if not item:
            raise ValueError("本地 App 已移除")
        if not item.get("share_signature"):
            raise ValueError("此发布缺少可分享的签名声明")
        metadata = {key: item[key] for key in SHARE_FIELDS}
        elf, manifest = self._payload(item)
        signature = self._file(item["share_signature"], 120)
        self._validate_elf(item, elf, manifest)
        self._verify(metadata["kind"], signature, share_message(item_id, metadata, elf, manifest), "分享包验签失败", item.get("publisher"))
        return {"format": SHARE_FORMAT, "id": item_id, "metadata": metadata,
                **({"publisher": item["publisher"]} if item.get("publisher") else {}),
                **{key: base64.b64encode(value).decode("ascii")
                   for key, value in (("elf", elf), ("manifest", manifest), ("signature", signature))}}

    def import_bundle(self, bundle):
        if isinstance(bundle, dict) and bundle.get("format") == DRAFT_FORMAT:
            return self.import_draft(bundle)
        if (not isinstance(bundle, dict) or bundle.get("format") != SHARE_FORMAT or
                set(bundle) - {"publisher"} != {"format", "id", "metadata", "elf", "manifest", "signature"}):
            raise ValueError("需要 .spinalapp 分享包")
        item_id = bundle.get("id")
        if not isinstance(item_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", item_id):
            raise ValueError("App 发布项 ID 无效")
        item = bundle.get("metadata")
        if not isinstance(item, dict) or set(item) != set(SHARE_FIELDS):
            raise ValueError("分享声明格式无效")
        if (any(not isinstance(item[field], str) or not 0 < len(item[field]) <= 180
                for field in SHARE_FIELDS if field != "release")
                or type(item["release"]) is not int or not 0 < item["release"] <= 0xffffffff):
            raise ValueError("分享声明中的版本或文本无效")
        fields = ("elf", "manifest", "signature")
        if any(not isinstance(bundle.get(key), str) or len(bundle[key]) > limit
               for key, limit in zip(fields, (4 * ((ELF_LIMITS.get(item["kind"], 8192) + 2) // 3), 160, 160))):
            raise ValueError("分享包内容超限或无效")
        elf, manifest, signature = (base64.b64decode(bundle[key], validate=True) for key in fields)
        publisher = bundle.get("publisher")
        if "publisher" in bundle:
            publisher_der(publisher)
        signed_item = {**item, **({"publisher": publisher} if publisher else {})}
        self._validate_elf(signed_item, elf, manifest)
        self._verify(item["kind"], signature, share_message(item_id, item, elf, manifest), "分享包验签失败", publisher)

        with self.write_lock:
            self.root.mkdir(parents=True, exist_ok=True)
            catalog = self.catalog()
            previous = catalog.get(item_id)
            if previous and (previous["kind"], previous["app"]) != (item["kind"], item["app"]):
                raise ValueError("该发布项 ID 已被其他 App 使用")
            if previous and self._publisher_identity(previous, stored=True) != self._publisher_identity(signed_item):
                raise ValueError("该发布项 ID 已归属于其他发布者，请使用不同 ID")
            if previous and previous["release"] >= item["release"]:
                if previous["release"] == item["release"] and self.export_bundle(item_id) == bundle:
                    return {"id": item_id, "name": item["name"], "result": "present"}
                raise ValueError("本地已有同版或更高版本")
            stem = f"{item_id}-{item['release']}"
            filenames = {"elf": f"{stem}.elf", "manifest": f"{stem}.manifest",
                         "share_signature": f"{stem}.sig"}
            for key, data in zip(filenames, (elf, manifest, signature)):
                path = self.root / filenames[key]
                with NamedTemporaryFile(dir=self.root, delete=False) as temp:
                    temp.write(data)
                Path(temp.name).replace(path)
            catalog[item_id] = {**signed_item, **filenames}
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as temp:
                json.dump(catalog, temp, ensure_ascii=False, indent=2)
            Path(temp.name).replace(self.root / "catalog.json")
        return {"id": item_id, "name": item["name"], "result": "imported",
                "trust_state": "third_party" if self._third_party(signed_item) else "configured"}

    def _publisher_identity(self, item, *, stored=False):
        # Two keys configured on the same machine still represent different publishers.
        if item.get("publisher"):
            return publisher_der(item["publisher"])
        pinned = self._pinned_der(item["kind"], "public")
        if not pinned:
            raise ValueError("旧版 App 缺少可验证的发布公钥")
        if stored:
            # Legacy bundles omit their key. A changed pin must not transfer ownership.
            original = {**item, "publisher": base64.b64encode(pinned).decode("ascii")}
            self._validate_elf(original, *self._payload(item))
        return pinned

    def import_draft(self, bundle):
        name, encoded = bundle.get("name"), bundle.get("elf")
        if (set(bundle) != {"format", "name", "elf"} or not isinstance(name, str) or
                not 0 < len(name) <= 180 or not isinstance(encoded, str) or len(encoded) > 10924):
            raise ValueError("草稿格式或大小无效")
        elf = base64.b64decode(encoded, validate=True)
        if not 52 <= len(elf) <= 8192 or elf[:4] != b"\x7fELF":
            raise ValueError("需要有效的 ELF 文件")
        item_id = "draft-" + hashlib.sha256(elf).hexdigest()[:48]
        with self.write_lock:
            self.root.mkdir(parents=True, exist_ok=True)
            catalog = self.catalog()
            if item_id in catalog and catalog[item_id]["kind"] != "draft":
                raise ValueError("此草稿 ID 已被签名发布项使用")
            filename = f"{item_id}.elf"
            with NamedTemporaryFile(dir=self.root, delete=False) as temp:
                temp.write(elf)
            Path(temp.name).replace(self.root / filename)
            catalog[item_id] = {"name": name, "description": "未签名，只能在本地查看",
                                "kind": "draft", "app": "draft", "release": 0, "elf": filename}
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as temp:
                json.dump(catalog, temp, ensure_ascii=False, indent=2)
            Path(temp.name).replace(self.root / "catalog.json")
        return {"id": item_id, "name": name, "result": "imported", "trust_state": "unsigned"}

    def preflight(self, item_id, organ_id, get_kind, inspect, firmware, trust_status=None, *, once=False):
        item = self.catalog().get(item_id)
        if not item:
            raise ValueError("本地 App 已移除")
        kind = item["kind"]
        if kind == "draft":
            raise ValueError("草稿需要发布者签名后才能安装")
        if get_kind(organ_id) != kind:
            raise ValueError("此 App 与目标器官的板型不匹配")
        app, release = item["app"], item["release"]
        elf, manifest = self._payload(item)
        digest = self._validate_elf(item, elf, manifest)
        if item.get("share_signature"):
            metadata = {key: item[key] for key in SHARE_FIELDS}
            self._verify(kind, self._file(item["share_signature"], 120),
                         share_message(item_id, metadata, elf, manifest), "分享包验签失败", item.get("publisher"))

        state = inspect(organ_id)
        if any(type(state.get(key)) is not int or not 0 <= state[key] <= 0xffffffff
               for key in ("boot_id", "generation")):
            raise ValueError("板端未回报本次启动与应用状态，请重新检查")
        grant = None
        if self._third_party(item):
            trust = trust_status(organ_id) if trust_status else {}
            fingerprint = publisher_fingerprint(item["publisher"])
            if trust.get("publisher_fingerprint") != fingerprint and not (once and trust.get("owned") is True):
                raise ValueError("此器官尚未授权该发布者")
            evidence = checked_trust(trust)
            identity = [evidence, fingerprint, "once" if once else "publisher"]
            grant = hashlib.sha256(json.dumps(identity, sort_keys=True).encode("ascii")).hexdigest()
        present = {entry["id"]: entry.get("release") for entry in state["apps"]}
        if not state["inventory_complete"] or state["run_state"] == "unknown":
            raise ValueError("无法确认板端当前应用状态")
        if state["child_locked"]:
            raise ValueError("器官童锁已开启")
        if state["active_app"] == app:
            raise ValueError("此 App 正在运行，停止后可更新")
        if isinstance(present.get(app), int) and release <= present[app]:
            raise ValueError("板上已安装同版或更新的发布")
        expected = item["firmware"]
        version = firmware(kind, organ_id)
        if version != expected:
            raise ValueError(f"目标固件与发布包不匹配，需要 {expected}")
        shared = (sorted(SHARED_LCD.intersection(present) - {app})
                  if kind == "lcd147" and state.get("app_storage") != "independent" else [])
        details = {"app": app, "name": item["name"], "release": release, "firmware": version,
                   "organ_id": organ_id, "replaces": shared, "updating": app in present,
                   "active_app": state["active_app"],
                   "confirmation": {"organ_id": organ_id, "app": app, "item_id": item_id,
                                    "kind": kind, "replaces": shared,
                                    "boot_id": state["boot_id"], "generation": state["generation"],
                                    "sha256": digest.hex(), "release": release, "firmware": version,
                                    **({"publisher_grant_sha256": grant} if grant is not None else {})}}
        return details, elf, manifest

    def install(self, item_id, organ_id, confirmation, get_kind, inspect, firmware, deploy, trust_status=None):
        details, elf, manifest = self.preflight(item_id, organ_id, get_kind, inspect, firmware, trust_status)
        if not same_review(details["confirmation"], confirmation):
            raise ValueError("目标状态或发布包已变化，请重新检查")
        result = deploy(organ_id, "install", details["app"],
                        boot_id=confirmation["boot_id"], generation=confirmation["generation"],
                        package_base64=base64.b64encode(elf).decode("ascii"),
                        manifest_base64=base64.b64encode(manifest).decode("ascii"))
        if (not isinstance(result, dict) or result.get("organ_id", organ_id) != organ_id
                or result.get("app", details["app"]) != details["app"]
                or not same_review(confirmation["boot_id"], result.get("boot_id", confirmation["boot_id"]))):
            raise ValueError("安装回执与目标不一致，请读取板端清单")
        if result.get("result") != "applied":
            raise ValueError(f"板端拒绝安装（{result.get('result', '未回执')}），请检查发布序号和设备状态")
        return {"result": "applied", "app": details["app"], "organ_id": organ_id,
                **({"execution": result["execution"]} if "execution" in result else {})}
