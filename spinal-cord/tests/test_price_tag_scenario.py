"""Exercise the price-tag scenario through MCP with simulated organ transports."""
import base64
from importlib import import_module
from io import BytesIO
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import wave

from PIL import Image, ImageDraw, ImageFont
from starlette.testclient import TestClient

from check_upgrade import open_mcp
from mac_media import MacMedia, shape
from mcp_bus import create_app
from server import Registry

render = import_module("apps.price-tag.render").render


def image_bytes(image, format):
    buffer = BytesIO()
    image.save(buffer, format=format)
    return buffer.getvalue()


class PriceTagScenarioTest(TestCase):
    def test_match_requires_a_unique_catalog_entry(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            with TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767") as client:
                _, rpc = open_mcp(client)

                def match(observed, *rows):
                    result, _ = rpc("tools/call", {"name": "match_price_list", "arguments": {
                        "observed_product": observed, "previous_product": "Tea", "price_list": rows,
                    }})
                    if result.get("isError"):
                        return {"status": "invalid_price"}
                    return result.get("structuredContent") or json.loads(result["content"][0]["text"])

                coffee = {"product": "Coffee", "price": "15.9"}
                self.assertEqual(match(" coffee ", coffee),
                                 {"status": "matched", "product": "Coffee", "price": "15.90"})
                self.assertEqual(match("Coffee", coffee, {**coffee, "price": "16"})["status"], "ambiguous")
                self.assertEqual(match("Tea", coffee)["status"], "unchanged")
                self.assertEqual(match("Milk", coffee)["status"], "not_found")
                self.assertEqual(match("Coffee", {**coffee, "price": "NaN"})["status"], "invalid_price")

    def test_mcp_order_and_refresh_confirmation(self):
        for refresh in ("complete", "timeout", "late-confirmed", "ambiguous-price"):
            with self.subTest(refresh=refresh), TemporaryDirectory() as directory:
                self.run_scenario(Path(directory), refresh)

    def run_scenario(self, root, refresh):
        settings = root / "roles.json"
        (root / "relays.json").write_text(json.dumps({"shop-relay": {"spinal_port": 8841}}))
        (root / "display-sources.json").write_text(json.dumps({
            "tag": {"host": "192.0.2.10", "port": 8132, "device_transport": "BLE"},
        }))
        registry = Registry(settings)
        registry.organs.register("camera", "xiao-cam", "", "127.0.0.1:7001")
        registry.organs.register("tag", "ee05", "货架价签", "")
        registry.organs.register("screen", "lcd147", "", "")
        registry.organs.health.update(camera=True, tag=True)
        remote_screen = {"device": {"identity": "organ:screen", "kind": "lcd147", "name": "Screen",
                                     "state": "ready", "identified": True, "transport": "USB",
                                     "path": "/dev/screen", "usb_identity": "usb:fixture-screen"},
                         "seen": time.monotonic()}
        registry.relay_owners["shop-relay"] = {"organ:screen": remote_screen}
        calls = []
        status_checks = []
        picture = Image.new("RGB", (160, 120), "white")
        ImageDraw.Draw(picture).text((12, 48), "Iced Americano", fill="black")
        jpeg = image_bytes(picture, "JPEG")
        font = root / "fixture.ttf"
        font.write_bytes(ImageFont.load_default(size=16).font_bytes)
        wav = BytesIO()
        with wave.open(wav, "wb") as sound:
            sound.setparams((1, 2, 16000, 160, "NONE", "not compressed"))
            sound.writeframes(bytes(320))
        audio = base64.b64encode(wav.getvalue()).decode()

        def capture(endpoint):
            self.assertEqual(endpoint, "127.0.0.1:7001")
            calls.append("capture")
            return jpeg, picture.size

        def synthesize(_, arguments):
            self.assertEqual(arguments["text"], "New product: Iced Americano, ¥15.90")
            calls.append("synthesize")
            return {"wav_base64": audio}

        def play(_, arguments):
            self.assertEqual(arguments["wav_base64"], audio)
            calls.append("play")
            return {"played_ms": 10}

        def tag_update(source, path, *, data, timeout):
            self.assertEqual(source["device_transport"], "BLE")
            if path == "status":
                status_checks.append(path)
                ticket = 16 if len(status_checks) == 1 else 17
                return BytesIO(json.dumps({"online": True, "refresh": "complete", "ticket": ticket}).encode())
            self.assertEqual(path, "display")
            with Image.open(BytesIO(data)) as image:
                self.assertEqual(image.size, (800, 480))
                self.assertEqual(image.tobytes(), render("Iced Americano", "15.90", font).tobytes())
            calls.append("tag")
            return BytesIO(json.dumps({"refresh": "timeout" if refresh == "late-confirmed" else refresh,
                                       "ticket": 17}).encode())

        def display(host, command, payload, *, timeout):
            self.assertEqual((host, timeout), ("shop-relay", 14))
            self.assertTrue(command[-1].endswith("/v1/commands/lcd147_display_owned"))
            request = json.loads(payload)
            self.assertEqual(request["organ_id"], "screen")
            with Image.open(BytesIO(base64.b64decode(request["image_base64"]))) as image:
                self.assertEqual(image.size, (320, 172))
                self.assertEqual(image.tobytes(), render("Iced Americano", "15.90", font, "lcd147").tobytes())
            calls.append("screen")
            return {"display": "acknowledged"}

        registry.adapters.local = {
            "tts": MacMedia("tts", "TTS fixture", "test", "speech.synthesize@1", lambda: "fixture",
                           synthesize, shape(text={"type": "string"}), shape(wav_base64={"type": "string"})),
            "speaker": MacMedia("speaker", "Speaker fixture", "test", "audio.play@1", lambda: "fixture",
                                play, shape(wav_base64={"type": "string"}), shape(played_ms={"type": "integer"})),
        }
        app = create_app(registry, 8767)
        with patch("mcp_bus.capture_tcp", side_effect=capture), patch("mcp_bus.request", side_effect=tag_update), \
                patch("mcp_bus.remote_json", side_effect=display), \
                patch.dict(os.environ, {"SPINAL_PRICE_TAG_FONT": str(font)}), \
                TestClient(app, base_url="http://127.0.0.1:8767") as client:
            _, rpc = open_mcp(client)

            def tool(name, **arguments):
                result, _ = rpc("tools/call", {"name": name, "arguments": arguments})
                self.assertFalse(result.get("isError"), result)
                return result

            def call(name, **arguments):
                result = tool(name, **arguments)
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            templates = {item["id"]: item for item in call("workflow_app_templates")["templates"]}
            template = templates["price-tag"]
            self.assertEqual(templates["price-tag-mac"]["workflow"]["slots"], {
                "camera": {"capability": "camera.capture@1"},
                "tts": {"capability": "speech.synthesize@1"},
                "speaker": {"capability": "audio.play@1"},
            })
            self.assertEqual(template["id"], "price-tag")
            workflow = template["workflow"]
            call("workflow_app_save", app_id=template["id"], workflow=workflow)
            bindings = {slot: slot for slot in workflow["slots"]}
            registry.organs.displays["tag"]["device_transport"] = "USB"
            remote_screen["seen"] -= 45
            unselected = call("workflow_app_prepare", app_id="price-tag", bindings={})
            by_slot = {row["slot"]: row for row in unselected["bindings"]}
            self.assertEqual(by_slot["tag"]["blocked_choices"], [
                {"organ_id": "tag", "state": "wrong_transport", "label": "货架价签", "actual_transport": "USB"},
            ])
            self.assertEqual(by_slot["screen"]["blocked_choices"][0]["state"], "unavailable")
            ready_report = call("workflow_app_prepare", app_id="price-tag", bindings=bindings)
            self.assertFalse(ready_report["ready"])
            summary = {row["slot"]: row for row in ready_report["bindings"]}
            self.assertEqual(summary["tag"]["state"], "wrong_transport")
            self.assertEqual(summary["tag"]["actual_transport"], "USB")
            self.assertEqual(summary["screen"]["state"], "unavailable")
            self.assertEqual(calls, [])
            registry.organs.displays["tag"]["device_transport"] = "BLE"
            remote_screen["seen"] = time.monotonic()
            record = call("workflow_run_start", app_id="price-tag", run_id="sample-run", bindings=bindings)

            def report(event, observation=""):
                nonlocal record
                record = call("workflow_run_report", run_id=record["id"], expected_revision=record["revision"],
                              event=event, observation=observation)

            def attempt():
                return {"run_id": record["id"], "attempt_id": record["attempt_id"]}

            report("begin")
            photo = tool("camera_snapshot", organ_id="camera", max_age_ms=0, **attempt())
            self.assertEqual(base64.b64decode(photo["content"][0]["data"]), jpeg)
            # Simulate the Agent's vision result after checking the actual MCP image.
            catalog = [{"product": "Latte", "price": "18.00"}, {"product": "Iced Americano", "price": "15.9"}]
            if refresh == "ambiguous-price":
                catalog.append({"product": "Iced Americano", "price": "16.00"})
            match = call("match_price_list", observed_product="Iced Americano",
                         previous_product="Latte", price_list=catalog)
            if refresh == "ambiguous-price":
                self.assertEqual(match["status"], "ambiguous")
                report("blocked", "Iced Americano matched two catalog entries")
                self.assertEqual(record["status"], "blocked")
                self.assertEqual(calls, ["capture"])
                self.assertEqual(status_checks, [])
                return
            self.assertEqual(match["status"], "matched")
            name, price = match["product"], match["price"]
            for screen, size in (("ee05", (800, 480)), ("lcd147", (320, 172))):
                preview = tool("preview_price_display", product=name, price=price, screen=screen)
                content, = preview["content"]
                self.assertEqual(content["mimeType"], "image/png")
                with Image.open(BytesIO(base64.b64decode(content["data"]))) as image:
                    self.assertEqual(image.size, size)
                    self.assertEqual(image.tobytes(), render(name, price, font, screen).tobytes())
            invalid, _ = rpc("tools/call", {"name": "preview_price_display", "arguments": {
                "product": "W" * 100, "price": price, "screen": "ee05",
            }})
            self.assertTrue(invalid.get("isError"))
            self.assertEqual(calls, ["capture"])
            played = call("speak_text", synthesis_organ_id="tts", speaker_organ_id="speaker",
                          text=f"New product: {name}, ¥{price}", **attempt())
            self.assertEqual(played["output"], {"played_ms": 10})
            journal = call("workflow_run_status", run_id=record["id"])
            self.assertEqual(journal["effects"][0]["receipt"], {"played_ms": 10})
            duplicate, _ = rpc("tools/call", {"name": "invoke_capability", "arguments": {
                "organ_id": "speaker", "capability": "audio.play@1",
                "arguments": {"wav_base64": audio}, **attempt(),
            }})
            self.assertTrue(duplicate.get("isError"), duplicate)
            old_attempt = attempt()
            report("verified", f"Playback acknowledged: {played['output']['played_ms']} ms")
            report("begin")
            stale, _ = rpc("tools/call", {"name": "invoke_capability", "arguments": {
                "organ_id": "speaker", "capability": "audio.play@1", "arguments": {"wav_base64": audio},
                **old_attempt,
            }})
            self.assertTrue(stale.get("isError"), stale)
            tag_attempt = record["attempt_id"]
            paper = base64.b64encode(image_bytes(render(name, price, font), "PNG")).decode()
            registry.organs.displays["tag"]["device_transport"] = "USB"
            wrong_link, _ = rpc("tools/call", {"name": "update_price_display", "arguments": {
                "organ_id": "tag", "product": name, "price": price, **attempt(),
            }})
            self.assertTrue(wrong_link.get("isError"), wrong_link)
            self.assertIn("wrong_transport", wrong_link["content"][0]["text"])
            self.assertNotIn("tag", calls)
            registry.organs.displays["tag"]["device_transport"] = "BLE"
            receipt = call("update_price_display", organ_id="tag", product=name, price=price, **attempt())
            journal = call("workflow_run_status", run_id=record["id"])
            self.assertEqual(journal["effects"][-1]["receipt"],
                             {"ticket": 17, "refresh": "complete" if refresh == "complete" else "timeout"})
            duplicate, _ = rpc("tools/call", {"name": "ee05_display", "arguments": {
                "organ_id": "tag", "image_base64": paper, **attempt(),
            }})
            self.assertTrue(duplicate.get("isError"), duplicate)
            if receipt["refresh"] == "complete":
                report("verified", f"Refresh ticket {receipt['ticket']} complete")
            else:
                report("blocked", "Bluetooth tag refresh timed out")
                self.assertEqual(record["attempt_id"], tag_attempt)
                if refresh == "late-confirmed":
                    stale = call("ee05_status", organ_id="tag", expected_ticket=receipt["ticket"])
                    self.assertFalse(stale["matches_ticket"])
                    confirmed = call("ee05_status", organ_id="tag", expected_ticket=receipt["ticket"])
                    self.assertTrue(confirmed["matches_ticket"])
                    self.assertEqual(confirmed["refresh"], "complete")
                    report("verified", f"Refresh ticket {confirmed['ticket']} complete")
            if refresh != "timeout":
                self.assertEqual(record["reports"][-1]["attempt_id"], tag_attempt)
                report("begin")
                self.assertNotEqual(record["attempt_id"], tag_attempt)
                remote_screen["device"]["usb_identity"] = "usb:replacement-screen"
                replaced, _ = rpc("tools/call", {"name": "update_price_display", "arguments": {
                    "organ_id": "screen", "product": name, "price": price, **attempt(),
                }})
                self.assertTrue(replaced.get("isError"), replaced)
                self.assertIn("USB 绑定已变化", replaced["content"][0]["text"])
                self.assertNotIn("screen", calls)
                remote_screen["device"]["usb_identity"] = "usb:fixture-screen"
                self.assertEqual(call("update_price_display", organ_id="screen", product=name, price=price,
                                      **attempt())["display"], "acknowledged")
                journal = call("workflow_run_status", run_id=record["id"])
                self.assertEqual(journal["effects"][-1]["receipt"], {"display": "acknowledged"})
                report("verified", "Display acknowledged")
            final_status = record["status"]
            evidence = client.post("/nervous-system/app-library/workflow-details",
                                   headers={"X-Spinal-App-Library": "1", "Origin": "http://127.0.0.1:8767"},
                                   json={"run_id": record["id"]}).json()
            self.assertEqual(evidence["status"], final_status)
            self.assertEqual(evidence["steps"][0]["receipts"][0]["receipt"], {"played_ms": 10})
            self.assertEqual(evidence["steps"][1]["receipts"][0]["receipt"]["ticket"], 17)
            self.assertNotIn("payload_digest", json.dumps(evidence))
            record = call("workflow_run_start", app_id="price-tag", run_id="stopped-run", bindings=bindings)
            report("begin")
            stopped_attempt = attempt()
            report("stop")
            rejected, _ = rpc("tools/call", {"name": "ee05_display", "arguments": {
                "organ_id": "tag", "image_base64": paper, **stopped_attempt,
            }})
            self.assertTrue(rejected.get("isError"), rejected)

        expected = ["capture", "synthesize", "play", "tag"]
        if refresh != "timeout":
            expected.append("screen")
        self.assertEqual(calls, expected)
        self.assertEqual(final_status, "blocked" if refresh == "timeout" else "completed")
