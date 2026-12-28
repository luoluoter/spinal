from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app_library import checked_trust, same_review
from body.client import APP_RESULTS, app_result
from capability_adapters import CapabilityAdapters, CapabilityError
from ganglion_agent import service_evidence
from ganglion_scan import annotate
from organ_contract import local_displays, profiles, resolve_displays


class ContractTests(TestCase):
    screen = dict(identity="organ:panel", identified=True, kind="lcd147",
                  transport="TCP", path="192.0.2.1:8174", state="ready")

    def test_relay_cannot_delegate_a_route_or_steal_another_kind(self):
        self.assertEqual(list(local_displays({"devices": [self.screen]})), [self.screen])
        for data in ({"devices": [self.screen, self.screen]},
                     {"devices": [self.screen], "organ_routes": [{"organ_id": "panel"}]},
                     {"devices": [dict(self.screen, identified=1)]}):
            self.assertEqual(list(local_displays(data)), [])
        relays = {"pi": {"spinal_port": 8767}}
        owners = {"pi": {"organ:panel": {"device": self.screen, "port": 8767, "seen": 1}}}
        for local in (dict(self.screen, kind="ee05", state="offline"), dict(self.screen)):
            self.assertEqual(resolve_displays([local], relays, owners, 2), {})
        self.assertFalse(resolve_displays([], relays, owners, 41))
        self.assertFalse(resolve_displays([], {"pi": {"spinal_port": 8768}}, owners, 2))
        self.assertTrue(resolve_displays([], relays, owners, 2))
        remote = dict(self.screen, transport="USB", usb_identity="usb:other", path="/dev/ttyACM0")
        owners["pi"]["organ:panel"]["device"] = remote
        bound = dict(self.screen, state="offline", usb_identity="usb:known")
        self.assertFalse(resolve_displays([bound], relays, owners, 2))

    def test_views_do_not_promote_observations_or_copy_secrets(self):
        device = dict(self.screen, observed_via="host:pi", token="hidden")
        cap = dict(id="display.show@1", available=True)
        adapter = dict(organ_id="panel", state="offline", capabilities=[cap])
        view, = profiles([device, {"identity": None}], [adapter], [], {})
        self.assertNotIn("hidden", str(view))
        self.assertEqual([c["state"] for c in view["connections"]], ["detected", "offline"])
        self.assertFalse(view["capabilities"][0]["available"])

    def test_ganglion_protocol_and_port_evidence_are_separate(self):
        row = dict(id="panel", port=8123, listening=True)
        self.assertEqual(service_evidence([dict(row, secret="x"), dict(row, port=True), 1]), [row])
        graph = {"hosts": [], "links": []}
        annotate(graph, "pi", {"address": "pi"}, {"spinal_protocol_version": "8.1.0"})
        self.assertEqual(graph["links"][0]["state"], "unverified")

    def test_execution_rejects_wrong_endpoint_or_response_identity(self):
        with TemporaryDirectory() as root:
            adapters = CapabilityAdapters(Path(root) / "sources.json")
            spec = dict(id="screen.read@1", available=True, input={}, output={})
            wrong = dict(organ_id="other", state="ready", capabilities=[spec])
            with patch.object(adapters, "list", return_value=[wrong]), self.assertRaises(CapabilityError):
                adapters.resolve("panel", spec["id"])
            reply = dict(request_id="req", organ_id="other", model="test", output={})
            with patch.object(adapters, "_invoke_remote", return_value=reply), self.assertRaises(CapabilityError):
                adapters.invoke("panel", spec, {}, "req")

    def test_grant_and_review_types(self):
        legacy = dict(hardware_id="012345abcdef", publisher_epoch=1, publisher_fingerprint=None)
        self.assertNotIn("owned", checked_trust(legacy))
        for bad in (dict(owned=1), dict(owned=True), dict(publisher_epoch=False)):
            with self.assertRaises(ValueError):
                checked_trust({**legacy, **bad})
        self.assertFalse(same_review({"generation": 1}, {"generation": True}))
        self.assertFalse(same_review({"generation": 1}, {"generation": 1.0}))

    def test_sdk_outcomes_match_firmware(self):
        header = Path(__file__).resolve().parents[2] / "core/app_runtime.h"
        body = header.read_text().split("enum body_app_result {")[1].split("}")[0]
        names = tuple(v.strip()[9:].lower() for v in body.split(",") if v.strip())
        self.assertEqual(names, APP_RESULTS)
        for code in (-1, False, 255):
            self.assertEqual(app_result(code), "failed")
