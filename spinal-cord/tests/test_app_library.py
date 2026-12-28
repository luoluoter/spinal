import hashlib
import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from app_library import AppLibrary, DOMAIN, SHARE_FIELDS, share_message


class AppLibraryTest(TestCase):
    def test_publisher_probe_distinguishes_missing_gateway_support_from_no_grant(self):
        from io import BytesIO
        from unittest.mock import patch
        from starlette.testclient import TestClient
        from mcp_bus import create_app
        from server import Registry

        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            registry.organs.register("tag", "ee05", "", "")
            registry.organs.displays["tag"] = {"host": "fixture", "port": 8411}
            with TestClient(create_app(registry, 8767, enable_mcp=False), base_url="http://127.0.0.1:8767") as client:
                cases = [
                    ({"result": "failed", "error": "'boot_id'"}, "显示网关未返回"),
                    ({"hardware_id": "0123456789ab"}, "板端发布者状态不完整"),
                    ({"hardware_id": "0123456789ab", "publisher_epoch": 1, "publisher_fingerprint": None},
                     "当前没有授权第三方发布者"),
                ]
                for board_reply, message in cases:
                    with patch("gateway_client.request", return_value=BytesIO(json.dumps(board_reply).encode())) as upstream:
                        response = client.post("/v1/commands/app_library_trust_prepare",
                                               json={"organ_id": "tag", "action": "revoke"},
                                               headers={"X-Spinal-Command": "1"})
                    self.assertEqual(response.status_code, 400)
                    self.assertIn(message, response.json()["error"])
                    self.assertEqual(upstream.call_count, 1)
                    self.assertEqual(json.loads(upstream.call_args.kwargs["data"])["operation"], "trust_status")

    def test_signed_install_rechecks_target_and_generation(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            elf = bytearray(52)
            elf[:6], elf[18:20] = b"\x7fELF\x01\x01", b"^\x00"
            (root / "preview.elf").write_bytes(elf)
            key = root / "sign.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                            "-out", str(key)], check=True, capture_output=True)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out",
                            str(root / "lcd147-public.pem")], check=True, capture_output=True)
            header = struct.pack("<II", len(elf), 10) + hashlib.sha256(elf).digest()
            sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)],
                                 input=DOMAIN + b"\x05" + header, check=True, capture_output=True).stdout
            (root / "preview.manifest").write_bytes(header + sig)
            (root / "catalog.json").write_text(json.dumps({"preview": {
                "kind": "lcd147", "name": "Preview", "app": "camera_preview", "release": 10,
                "elf": "preview.elf", "manifest": "preview.manifest", "firmware": "expected",
            }}))
            library = AppLibrary(root)
            get_kind = Mock(return_value="lcd147")
            inspect = Mock(return_value={"apps": [{"id": "canvas"}, {"id": "pointer"}],
                                         "active_app": "pointer", "inventory_complete": True,
                                         "run_state": "running", "child_locked": False,
                                         "boot_id": 8, "generation": 9})
            firmware = Mock(return_value="expected")
            apply = Mock(return_value={"result": "applied"})
            plan, _, _ = library.preflight("preview", "lcd", get_kind, inspect, firmware)
            self.assertEqual(plan["replaces"], ["pointer"])
            inspect.return_value["app_storage"] = "independent"
            current, _, _ = library.preflight("preview", "lcd", get_kind, inspect, firmware)
            self.assertEqual(current["replaces"], [])
            with self.assertRaisesRegex(ValueError, "已变化"):
                library.install("preview", "lcd", plan["confirmation"],
                                get_kind, inspect, firmware, apply)
            inspect.return_value.pop("app_storage")
            with self.assertRaisesRegex(ValueError, "已变化"):
                library.install("preview", "lcd", {**plan["confirmation"], "generation": 7},
                                get_kind, inspect, firmware, apply)
            apply.assert_not_called()
            result = library.install("preview", "lcd", plan["confirmation"],
                                     get_kind, inspect, firmware, apply)
            self.assertEqual(result["result"], "applied")
            self.assertEqual(apply.call_args.args, ("lcd", "install", "camera_preview"))
            self.assertEqual(apply.call_args.kwargs["generation"], 9)
            catalog = library.catalog()
            item = catalog["preview"]
            item.update(description="Camera receiver", share_signature="preview.sig")
            metadata = {field: item[field] for field in SHARE_FIELDS}
            (root / "preview.sig").write_bytes(subprocess.run(
                ["openssl", "dgst", "-sha256", "-sign", str(key)],
                input=share_message("preview", metadata, elf, header + sig),
                capture_output=True, check=True).stdout)
            (root / "catalog.json").write_text(json.dumps(catalog))
            bundle = library.export_bundle("preview")
            with TemporaryDirectory() as recipient:
                imported = AppLibrary(Path(recipient))
                with self.assertRaisesRegex(ValueError, "可信发布公钥"):
                    imported.import_bundle(bundle)
                (imported.root / "lcd147-public.pem").write_bytes((root / "lcd147-public.pem").read_bytes())
                with self.assertRaisesRegex(ValueError, "分享包验签失败"):
                    imported.import_bundle({**bundle, "metadata": {**metadata, "firmware": "altered"}})
                self.assertEqual(imported.import_bundle(bundle)["result"], "imported")
                self.assertEqual(imported.import_bundle(bundle)["result"], "present")
                self.assertEqual(imported.export_bundle("preview"), bundle)
            (root / "preview.manifest").write_bytes(header + sig[:-1] + bytes([sig[-1] ^ 1]))
            with self.assertRaisesRegex(ValueError, "签名验证失败"):
                library.preflight("preview", "lcd", get_kind, inspect, firmware)

    def test_canvas_release_ids_stay_with_the_signer_even_when_both_keys_are_pinned(self):
        from argparse import Namespace
        from app_library import DRAFT_FORMAT
        from app_publish import publish

        with TemporaryDirectory() as directory:
            root = Path(directory)
            library = AppLibrary(root)
            elf = bytearray(52)
            elf[:6], elf[18:20] = b"\x7fELF\x01\x01", b"^\x00"
            source = root / "canvas.elf"
            source.write_bytes(elf)
            first, second = root / "one.pem", root / "two.pem"
            pin, other = root / "watcher-public.pem", root / "watcher-release-public.pem"
            for key, public in ((first, pin), (second, other)):
                subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                                "ec_paramgen_curve:P-256", "-out", str(key)], check=True, capture_output=True)
                subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(public)],
                               check=True, capture_output=True)

            def bundle(key, release, item_id="screen"):
                return publish(Namespace(elf=source, id=item_id, kind="watcher", app="canvas",
                                         release=release, name="Screen", description="RGB565", firmware="v", key=key))

            legacy = bundle(first, 1)
            legacy.pop("publisher")
            self.assertEqual(library.import_bundle(legacy)["trust_state"], "configured")
            updated = bundle(first, 2)
            for slot in ("heartbeat", "unknown"):
                with self.assertRaises(ValueError):
                    library.import_bundle({**updated, "metadata": {**updated["metadata"], "app": slot}})
            unrelated = bundle(second, 3)
            with self.assertRaisesRegex(ValueError, "其他发布者"):
                library.import_bundle(unrelated)
            original = pin.read_bytes()
            pin.write_bytes(other.read_bytes())
            with self.assertRaisesRegex(ValueError, "签名验证失败"):
                library.import_bundle(unrelated)
            pin.write_bytes(original)
            self.assertEqual(library.export_bundle("screen"), legacy)
            self.assertEqual(library.import_bundle(updated)["result"], "imported")
            with self.assertRaisesRegex(ValueError, "其他发布者"):
                library.import_bundle(unrelated)
            self.assertEqual(library.import_bundle(bundle(second, 3, "another-screen"))["trust_state"],
                             "configured")
            self.assertEqual(library.export_bundle("screen"), updated)
            draft_id = "draft-" + hashlib.sha256(elf).hexdigest()[:48]
            signed = bundle(first, 1, draft_id)
            library.import_bundle(signed)
            with self.assertRaisesRegex(ValueError, "草稿 ID"):
                library.import_bundle({"format": DRAFT_FORMAT, "name": "draft", "elf": signed["elf"]})
            self.assertEqual(library.export_bundle(draft_id), signed)

    def test_publisher_can_share_but_only_a_matching_board_grant_allows_install(self):
        from argparse import Namespace
        from app_library import DRAFT_FORMAT, publisher_fingerprint
        from app_publish import publish

        with TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / "publisher.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                            "-out", str(key)], check=True, capture_output=True)
            elf = bytearray(52)
            elf[:6], elf[18:20] = b"\x7fELF\x01\x01", b"^\x00"
            source = root / "preview.elf"
            source.write_bytes(elf)
            args = Namespace(elf=source, id="preview", kind="lcd147", app="camera_preview", release=10,
                             name="Preview", description="Camera receiver", firmware="expected", key=key)
            bundle = publish(args)
            library = AppLibrary(root / "store")
            item = library.import_bundle(bundle)
            self.assertEqual(item["trust_state"], "third_party")
            self.assertEqual(library.export_bundle("preview"), bundle)
            with self.assertRaisesRegex(ValueError, "分享包验签失败"):
                library.import_bundle({**bundle, "metadata": {**bundle["metadata"], "name": "altered"}})
            draft = library.import_bundle({"format": DRAFT_FORMAT, "name": "preview.elf", "elf": bundle["elf"]})
            self.assertEqual(draft["trust_state"], "unsigned")
            get_kind = Mock(return_value="lcd147")
            inspect = Mock(return_value={"apps": [], "active_app": None, "inventory_complete": True,
                                         "run_state": "idle", "child_locked": False, "boot_id": 8, "generation": 9})
            firmware = Mock(return_value="expected")
            trust = Mock(return_value={"publisher_fingerprint": None})
            deploy = Mock(return_value={"result": "applied"})
            with self.assertRaisesRegex(ValueError, "草稿"):
                library.preflight(draft["id"], "lcd", get_kind, inspect, firmware, trust)
            with self.assertRaisesRegex(ValueError, "尚未授权"):
                library.preflight("preview", "lcd", get_kind, inspect, firmware, trust)
            trust.return_value = {"publisher_fingerprint": publisher_fingerprint(bundle["publisher"]),
                                  "hardware_id": "02005e005301", "publisher_epoch": 1}
            plan, _, _ = library.preflight("preview", "lcd", get_kind, inspect, firmware, trust)
            for change in ({"publisher_epoch": 2}, {"hardware_id": "02005e005302"}, {"owned": True}):
                with patch.dict(trust.return_value, change):
                    with self.assertRaisesRegex(ValueError, "目标状态或发布包已变化"):
                        library.install("preview", "lcd", plan["confirmation"], get_kind, inspect, firmware, deploy, trust)
            with patch.dict(inspect.return_value, {"boot_id": None}):
                with self.assertRaisesRegex(ValueError, "未回报本次启动"):
                    library.preflight("preview", "lcd", get_kind, inspect, firmware, trust)
            library.install("preview", "lcd", plan["confirmation"], get_kind, inspect, firmware, deploy, trust)
            trust.assert_called_with("lcd")
            trust.return_value = {"publisher_fingerprint": None}
            with self.assertRaisesRegex(ValueError, "尚未授权"):
                library.install("preview", "lcd", plan["confirmation"], get_kind, inspect, firmware, deploy, trust)
            deploy.assert_called_once()

    def test_remote_fetch_checks_configured_publisher_before_import(self):
        from argparse import Namespace
        from app_library import publisher_fingerprint
        from app_publish import publish, publish_index
        from starlette.testclient import TestClient
        from mcp_bus import create_app
        from server import Registry
        from unittest.mock import patch

        with TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / "publisher.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                            "-out", str(key)], check=True, capture_output=True)
            elf = bytearray(52)
            elf[:6], elf[18:20] = b"\x7fELF\x01\x01", b"^\x00"
            source = root / "preview.elf"
            source.write_bytes(elf)
            bundle = publish(Namespace(elf=source, id="preview", kind="lcd147", app="camera_preview",
                                       release=10, name="Preview", description="Camera receiver",
                                       firmware="expected", key=key))
            fingerprint = publisher_fingerprint(bundle["publisher"])
            package = root / "preview.spinalapp"
            package.write_text(json.dumps(bundle))
            index = publish_index(Namespace(key=key, packages=[package]))
            config = root / "app-release-sources.json"
            configuration = {"demo": {"base_url": "https://example.test/apps/",
                                       "publisher_sha256": fingerprint}}
            config.write_text(json.dumps(configuration))
            registry = Registry(root / "roles.json")
            headers = {"X-Spinal-Command": "1"}
            commands = "/v1/commands/"
            with patch("app_release_sources.HTTPSReleaseSource") as remote, TestClient(
                create_app(registry, 8767, enable_mcp=False), base_url="http://127.0.0.1:8767"
            ) as client:
                read = remote.return_value.read
                devices_before = dict(registry.organs.records)
                reply = client.post(commands + "app_release_sources", headers=headers, json={})
                self.assertEqual(reply.json()["sources"], [{"id": "demo", "publisher_fingerprint": fingerprint}])
                target = commands + "app_library_fetch"
                browse = commands + "app_release_list"
                read.return_value = json.dumps(index).encode()
                listed = client.post(browse, headers=headers, json={"source_id": "demo"})
                self.assertEqual(listed.json()["items"], [{"id": "preview", **bundle["metadata"]}])
                self.assertEqual(read.call_args.args[0], "index.json")
                browser = "/nervous-system/app-library/"
                web_headers = {"X-Spinal-App-Library": "1", "Origin": "http://127.0.0.1:8767"}
                self.assertEqual(client.post(browser + "sources", headers=web_headers).json(), reply.json())
                self.assertEqual(client.post(browser + "releases", headers=web_headers,
                                             json={"source_id": "demo"}).json(), listed.json())
                self.assertEqual(client.post(browser + "releases", headers={**web_headers, "Origin": "https://example.test"},
                                             json={"source_id": "demo"}).status_code, 403)
                read.return_value = json.dumps({**index, "items": [{**index["items"][0], "name": "Changed"}]}).encode()
                self.assertEqual(client.post(browse, headers=headers, json={"source_id": "demo"}).status_code, 400)
                remote.reset_mock()
                args = {"source_id": "demo", "item_id": "preview"}
                self.assertEqual(client.post(target, headers=headers,
                                             json={**args, "source_id": "unknown"}).status_code, 400)
                remote.assert_not_called()
                read.return_value = json.dumps({**bundle, "id": "wrong"}).encode()
                self.assertEqual(client.post(target, headers=headers, json=args).status_code, 400)
                configuration["demo"]["publisher_sha256"] = "0" * 64
                config.write_text(json.dumps(configuration))
                read.return_value = json.dumps(bundle).encode()
                self.assertEqual(client.post(target, headers=headers, json=args).status_code, 400)
                self.assertFalse((root / "app-library").exists())
                configuration["demo"]["publisher_sha256"] = fingerprint
                config.write_text(json.dumps(configuration))
                read.return_value = json.dumps({**bundle, "metadata": {**bundle["metadata"], "name": "Modified"}}).encode()
                self.assertEqual(client.post(target, headers=headers, json=args).status_code, 400)
                self.assertFalse((root / "app-library").exists())
                read.return_value = json.dumps(bundle).encode()
                self.assertEqual(client.post(target, headers=headers, json={**args, "expected_release": 11}).status_code, 400)
                self.assertFalse((root / "app-library").exists())
                replacement = publish(Namespace(elf=source, id="preview", kind="lcd147", app="camera_preview",
                                                release=11, name="Preview", description="Camera receiver",
                                                firmware="expected", key=key))
                read.return_value = json.dumps(replacement).encode()
                stale = client.post(browser + "fetch", headers=web_headers,
                                    json={**args, "expected_release": listed.json()["items"][0]["release"]})
                self.assertEqual(stale.status_code, 409)
                self.assertIn("版本已变化", stale.json()["error"])
                self.assertFalse((root / "app-library").exists())

                pinned_index = publish_index(Namespace(key=key, packages=[package], pin_digests=True))
                read.return_value = json.dumps(pinned_index).encode()
                pinned = client.post(browse, headers=headers, json={"source_id": "demo"}).json()["items"][0]
                digest = pinned["package_sha256"]
                self.assertEqual(digest, hashlib.sha256(package.read_bytes()).hexdigest())
                source.write_bytes(bytes(elf) + b"alternate content")
                same_version = publish(Namespace(elf=source, id="preview", kind="lcd147", app="camera_preview",
                                                 release=10, name="Preview", description="Camera receiver",
                                                 firmware="expected", key=key))
                read.return_value = json.dumps(same_version).encode()
                selected = {**args, "expected_release": 10, "expected_sha256": digest}
                changed = client.post(browser + "fetch", headers=web_headers, json=selected)
                self.assertEqual(changed.status_code, 409)
                self.assertIn("内容已变化", changed.json()["error"])
                self.assertFalse((root / "app-library").exists())
                read.return_value = package.read_bytes()
                first = client.post(target, headers=headers, json=selected)
                self.assertEqual(first.json()["trust_state"], "third_party")
                self.assertEqual(client.post(browser + "fetch", headers=web_headers,
                                             json={**args, "expected_release": 10}).json()["result"], "present")
                read.return_value = json.dumps(pinned_index).encode()
                installed = client.post(browse, headers=headers, json={"source_id": "demo"}).json()["items"][0]
                self.assertEqual(installed["local_release"], 10)
                self.assertEqual(installed["package_sha256"], digest)
                read.return_value = package.read_bytes()
                self.assertEqual(client.post(target, headers=headers, json=args).json()["result"], "present")
                remote.assert_called_with("https://example.test/apps/")
                self.assertEqual(read.call_args.args[0], "preview.spinalapp")
                self.assertEqual(registry.organs.records, devices_before)

    def test_owner_signature_binds_board_boot_generation_action_and_epoch(self):
        from app_library import trust_fields, trust_message
        from app_publish import sign

        request = {"action": "revoke", "hardware_id": "0123456789ab",
                   "boot_id": 8, "generation": 9, "publisher_epoch": 10}
        fields = trust_fields(request)
        message = trust_message(request, fields)
        self.assertEqual(message, b"SPINAL-APP-TRUST-V1" + bytes.fromhex(
            "0123456789ab0800000009000000000a00"))
        with TemporaryDirectory() as directory:
            key, public, signature = (Path(directory) / name for name in ("key", "pub", "sig"))
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                            "-out", str(key)], check=True, capture_output=True)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(public)],
                           check=True, capture_output=True)
            signature.write_bytes(sign(key, message))
            verify = ["openssl", "dgst", "-sha256", "-verify", str(public), "-signature", str(signature)]
            self.assertEqual(subprocess.run(verify, input=message, capture_output=True).returncode, 0)
            for changes in ({"hardware_id": "1123456789ab"}, {"boot_id": 7},
                            {"generation": 8}, {"publisher_epoch": 9}):
                changed = {**request, **changes}
                result = subprocess.run(verify, input=trust_message(changed, trust_fields(changed)), capture_output=True)
                self.assertNotEqual(result.returncode, 0)
