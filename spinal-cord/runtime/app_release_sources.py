"""Fetch signed ELF App packages from explicitly configured publishers."""
import base64
import hashlib
import json
import re

from app_library import INDEX_FORMAT, MAX_APP_PACKAGE, MAX_INDEX_ITEMS, SHARE_FIELDS, SHARE_FORMAT, SUPPORTED
from app_library import index_message, publisher_fingerprint, publisher_pem, verify_p256
from body.release_source import HTTPSReleaseSource

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def configured_sources(path):
    try:
        sources = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(sources, dict):
        raise ValueError("App 发布源配置无效")
    for source_id, source in sources.items():
        if (not IDENTIFIER.fullmatch(source_id) or not isinstance(source, dict)
                or set(source) != {"base_url", "publisher_sha256"}
                or not isinstance(source["publisher_sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", source["publisher_sha256"])):
            raise ValueError("App 发布源配置无效")
    return sources


def list_releases(sources_path, source_id, local_catalog=None):
    source = configured_sources(sources_path).get(source_id)
    if source is None:
        raise ValueError("App 发布源尚未配置")
    index = json.loads(HTTPSReleaseSource(source["base_url"]).read("index.json", MAX_APP_PACKAGE))
    if (not isinstance(index, dict) or set(index) != {"format", "publisher", "items", "signature"}
            or index["format"] != INDEX_FORMAT or not isinstance(index["items"], list)
            or len(index["items"]) > MAX_INDEX_ITEMS or not isinstance(index["signature"], str)
            or len(index["signature"]) > 160):
        raise ValueError("App 发布目录格式无效")
    publisher, items = index["publisher"], index["items"]
    if publisher_fingerprint(publisher) != source["publisher_sha256"]:
        raise ValueError("App 发布目录的发布者指纹不符")
    verify_p256(publisher_pem(publisher), base64.b64decode(index["signature"], validate=True),
                index_message(publisher, items), "App 发布目录验签失败")
    seen = set()
    for item in items:
        if (not isinstance(item, dict) or set(item) - {"package_sha256"} != {"id", *SHARE_FIELDS}
                or ("package_sha256" in item and (not isinstance(item["package_sha256"], str)
                    or not re.fullmatch(r"[a-f0-9]{64}", item["package_sha256"])))
                or not isinstance(item["id"], str) or not IDENTIFIER.fullmatch(item["id"])
                or item["id"] in seen or type(item["release"]) is not int
                or not 0 < item["release"] <= 0xffffffff
                or any(not isinstance(item[key], str) or not 0 < len(item[key]) <= 180
                       or not item[key].isprintable() for key in SHARE_FIELDS if key != "release")
                or item["app"] not in SUPPORTED.get(item["kind"], {})):
            raise ValueError("App 发布目录中存在无效项目")
        seen.add(item["id"])
    if local_catalog:
        for item in items:
            previous = local_catalog.get(item["id"])
            if (previous and previous.get("publisher") == publisher
                    and (previous["kind"], previous["app"]) == (item["kind"], item["app"])):
                item["local_release"] = previous["release"]
    return {"source_id": source_id, "items": items}


def fetch_app(sources_path, library, source_id, item_id, expected_release=None, expected_sha256=None):
    if not isinstance(item_id, str) or not IDENTIFIER.fullmatch(item_id):
        raise ValueError("App 发布项 ID 无效")
    source = configured_sources(sources_path).get(source_id)
    if source is None:
        raise ValueError("App 发布源尚未配置")
    if expected_sha256 is not None and (not isinstance(expected_sha256, str)
                                        or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)):
        raise ValueError("App 发布包摘要无效")
    content = HTTPSReleaseSource(source["base_url"]).read(item_id + ".spinalapp", MAX_APP_PACKAGE)
    if expected_sha256 is not None and hashlib.sha256(content).hexdigest() != expected_sha256:
        raise ValueError("远程 App 包内容已变化，请重新查看发布目录")
    bundle = json.loads(content)
    if (not isinstance(bundle, dict) or bundle.get("format") != SHARE_FORMAT
            or bundle.get("id") != item_id or "publisher" not in bundle):
        raise ValueError("远程 App 包的发布项与请求不符")
    if publisher_fingerprint(bundle["publisher"]) != source["publisher_sha256"]:
        raise ValueError("远程 App 包与配置的发布者指纹不符")
    if expected_release is not None:
        metadata = bundle.get("metadata")
        if not isinstance(metadata, dict) or metadata.get("release") != expected_release:
            raise ValueError("远程 App 包版本已变化，请重新查看发布目录")
    return library.import_bundle(bundle)
