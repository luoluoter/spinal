import time
import unittest
from types import SimpleNamespace

from topology import gateway_organs, physical_topology


class PhysicalTopologyTest(unittest.TestCase):
    def test_ee05_usb_link_origin_is_the_serial_relay(self):
        source = {"host": "192.168.1.2", "port": 8132, "gateway": "Pi",
                  "serial_relay_host": "192.168.1.3", "serial_relay_name": "fixture-usb-host",
                  "device_endpoint": "/dev/serial/by-id/ee05"}
        organs = SimpleNamespace(records={}, read_gateway=lambda *_: None, displays={"ee05": source}, observed={})
        devices = [{"identified": True, "identity": "organ:ee05", "kind": "ee05",
                    "routeActive": True, "state": "ready", "transport": "USB"}]
        graph = physical_topology(organs, devices, {})
        self.assertEqual([(link["from"], link["protocol"], link["to"]) for link in graph["links"]],
                         [("spinal-cord", "HTTPS", "host:192.168.1.2"),
                          ("host:192.168.1.2", "SSH", "host:192.168.1.3"),
                          ("host:192.168.1.3", "USB", "organ:ee05")])
        graph["links"].append({"from": "host:192.168.1.3", "to": "organ:other-camera",
                               "protocol": "USB", "purpose": "device", "state": "verified"})
        records = {"room-gateway": {"kind": "gateway", "host_id": "host:192.168.1.2"}}
        gateway, = gateway_organs(records, graph)
        self.assertEqual(gateway["state"], "ready")
        self.assertEqual((gateway["kind"], gateway["label"]), ("gateway", "神经节"))
        self.assertEqual(graph["hosts"][0]["gateway_organ_id"], "room-gateway")
        self.assertEqual(graph["hosts"][0]["gateway_label"], "神经节")
        child, = gateway["downstream"]
        self.assertEqual(child["organ_id"], "ee05")
        self.assertEqual([hop["protocol"] for hop in child["route"]], ["SSH", "USB"])

    def test_ssh_discovery_and_https_capability_are_independent(self):
        source = {"host": "192.168.1.2", "gateway": "Test host", "port": 8131,
                  "usb_device": "/dev/serial/by-id/camera"}
        organs = SimpleNamespace(records={}, read_gateway=lambda *_: source, displays={}, observed={})
        devices = [{"identified": True, "identity": "organ:cam", "kind": "xiao-cam",
                    "routeActive": True, "state": "ready", "transport": "USB"}]
        observations = {"192.168.1.2": {"target": "test-host", "seen": time.monotonic() - 60}}
        graph = physical_topology(organs, devices, observations)
        self.assertEqual(len(graph["hosts"]), 1)
        self.assertEqual(graph["hosts"][0]["sshTarget"], "test-host")
        by_protocol = {link["protocol"]: link for link in graph["links"]}
        self.assertEqual(by_protocol["SSH"]["state"], "unavailable")
        self.assertEqual(by_protocol["HTTPS"]["state"], "verified")
        self.assertEqual(by_protocol["USB"]["from"], graph["hosts"][0]["id"])
        self.assertEqual(by_protocol["USB"]["endpoint"], source["usb_device"])

    def test_camera_legacy_and_generic_capability_share_one_physical_link(self):
        source = {"host": "192.168.1.2", "gateway": "Test host", "port": 8134,
                  "device_endpoint": "192.0.2.41:8090"}
        organs = SimpleNamespace(records={}, read_gateway=lambda *_: source, displays={}, observed={})
        devices = [{"identified": True, "identity": "organ:recamera", "kind": "recamera",
                    "routeActive": True, "state": "ready", "transport": "WebSocket · USB 网卡"}]
        graph = physical_topology(organs, devices, {}, [{"organ_id": "recamera", "state": "ready"}],
                                  {"recamera": source})
        direct = [link for link in graph["links"] if link["to"] == "organ:recamera"]
        self.assertEqual(len(direct), 1)
        self.assertEqual(direct[0]["protocol"], "WebSocket · USB 网卡")
        https = next(link for link in graph["links"] if link["protocol"] == "HTTPS")
        self.assertEqual(len(https["services"]), 1)

    def test_direct_recamera_separates_local_adapter_from_physical_device(self):
        source = {"direct_preview_url": "ws://192.0.2.4:8090"}
        organs = SimpleNamespace(records={}, read_gateway=lambda *_: source, displays={}, observed={}, health={})
        device = {"identity": "organ:recamera", "kind": "recamera", "name": "reCamera",
                  "state": "offline", "transport": "WebSocket · Ethernet"}
        adapter = {"organ_id": "recamera", "origin": "host", "verification": "unavailable"}
        graph = physical_topology(organs, [device], {}, [adapter])
        component, = graph["components"]
        self.assertEqual(component["parent"], "spinal-cord")
        internal, external = graph["links"]
        self.assertEqual((internal["to"], internal["state"]), (component["id"], "verified"))
        self.assertEqual((external["from"], external["to"], external["state"]),
                         (component["id"], "organ:recamera", "unavailable"))
        self.assertEqual(external["evidence"], "preview")

    def test_host_media_uses_local_transport_and_keeps_one_camera_edge(self):
        organs = SimpleNamespace(records={}, read_gateway=lambda *_: None, displays={}, observed={})
        devices = [{"identified": True, "identity": "organ:mac-camera", "kind": "mac-camera",
                    "state": "detected", "transport": "AVFoundation", "path": "AVFoundation"}]
        adapters = [
            {"organ_id": "mac-camera", "origin": "host", "transport": "AVFoundation",
             "verification": "verified"},
            {"organ_id": "mac-microphone", "origin": "host", "transport": "AVFoundation",
             "verification": "unavailable"},
        ]
        graph = physical_topology(organs, devices, {}, adapters)
        self.assertFalse(graph["hosts"])
        self.assertEqual([(item["to"], item["state"]) for item in graph["links"]],
                         [("organ:mac-camera", "verified"), ("organ:mac-microphone", "unavailable")])
