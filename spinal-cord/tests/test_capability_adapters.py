from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from capability_adapters import CapabilityAdapters, CapabilityError
from server import Registry


class CapabilityAdaptersTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "adapter-sources.json"
        self.path.write_text(json.dumps({"third-party": {"host": "127.0.0.1", "port": 8135,
                                                         "cert": "test", "token": "test"}}))
        self.adapters = CapabilityAdapters(self.path)
        self.spec = {"id": "echo.text@1", "available": True, "timeout_ms": 2000,
                     "input": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}},
                     "output": {"type": "string"}}

    def test_accept_external_capability_without_a_runtime_device_type(self):
        manifest = {"protocol": "spinal.capabilities.v1", "name": "Vendor", "capabilities": [self.spec]}
        with patch("capability_adapters.request", return_value=BytesIO(json.dumps(manifest).encode())):
            self.adapters.descriptions["third-party"] = self.adapters.describe("third-party")
        registry = Registry(self.path.with_name("roles.json"))
        registry.adapters = self.adapters
        snapshot = registry.snapshot()
        self.assertEqual(snapshot["capability_organs"][0]["capabilities"][0]["id"], "echo.text@1")
        self.assertIn({"from": "host:127.0.0.1", "to": "organ:third-party", "protocol": "hosted",
                       "purpose": "placement", "state": "verified"}, snapshot["topology"]["links"])

    def test_validation_and_request_id_correlation(self):
        with patch("capability_adapters.request") as request:
            with self.assertRaisesRegex(CapabilityError, "invalid_input"):
                self.adapters.invoke("third-party", self.spec, {}, "test-1")
            request.assert_not_called()
            request.return_value = BytesIO(b'{"request_id":"wrong","model":"m","output":"hello"}')
            with self.assertRaisesRegex(CapabilityError, "upstream_error"):
                self.adapters.invoke("third-party", self.spec, {"text": "hello"}, "test-1")
            request.return_value = BytesIO(b'{"request_id":"test-1","model":"m","output":"hello"}')
            result = self.adapters.invoke("third-party", self.spec, {"text": "hello"}, "test-1")
            self.assertEqual(result["output"], "hello")
            self.assertEqual(result["organ_id"], "third-party")

    def test_cloud_adapter_over_https_coexists_with_local_capability(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import os
        import ssl
        import subprocess
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event, Thread
        from types import SimpleNamespace

        from mcp_bus import create_app
        from check_upgrade import open_mcp
        from starlette.testclient import TestClient

        root = self.path.parent
        cert, key = root / "tls.pem", root / "tls-key.pem"
        subject = root / "tls.conf"
        subject.write_text("[req]\ndistinguished_name=dn\nx509_extensions=ext\n"
                           "prompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost,IP:127.0.0.1\n")
        subprocess.run(["openssl", "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-config", str(subject), "-keyout", str(key), "-out", str(cert)],
                       check=True, capture_output=True)
        manifest = {"protocol": "spinal.capabilities.v1", "name": "Cloud echo", "capabilities": [self.spec]}
        requests = []
        state = {"redirect": False, "reject_invoke": False}

        class Handler(BaseHTTPRequestHandler):
            def send_json(self, data):
                value = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(value)))
                self.end_headers()
                self.wfile.write(value)

            def do_GET(self):
                requests.append((self.path, self.headers.get("Authorization")))
                if state.get("required_token") and self.headers.get("Authorization") != state["required_token"]:
                    self.send_error(401)
                    return
                if state["redirect"]:
                    self.send_response(302)
                    self.send_header("Location", "/unconfigured-target")
                    self.end_headers()
                    return
                self.send_json(manifest)

            def do_POST(self):
                requests.append((self.path, self.headers.get("Authorization")))
                record = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if state["reject_invoke"]:
                    self.send_error(401)
                    return
                self.send_json({"request_id": record["request_id"], "model": "fixture",
                                "output": record["arguments"]["text"]})

            def log_message(self, *_):
                pass

        http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(http.server_close)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        http.socket = tls.wrap_socket(http.socket, server_side=True)
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(http.shutdown)
        config = {"cloud-echo": {
            "base_url": f"https://localhost:{http.server_port}/team/echo",
            "cert": str(cert), "token_env": "SPINAL_TEST_CLOUD_ECHO_TOKEN",
        }}
        self.enterContext(patch.dict(os.environ, {}))
        os.environ.pop("SPINAL_TEST_CLOUD_ECHO_TOKEN", None)
        self.path.write_text("{}")
        registry = Registry(self.path.with_name("roles.json"))
        self.path.write_text(json.dumps(config))
        registry.adapters.local = {
            "local-echo": SimpleNamespace(
                backend="fixture-local",
                describe=lambda: {"organ_id": "local-echo", "origin": "host", "name": "Local echo",
                                  "transport": "process", "verification": "verified", "state": "ready",
                                  "capabilities": [self.spec]},
                run=lambda arguments: arguments["text"],
            ),
        }
        app = create_app(registry, 8767)
        headers = {"X-Spinal-Command": "1"}
        with TestClient(app, base_url="http://127.0.0.1:8767") as client:
            _, rpc = open_mcp(client)

            def reconnect(**arguments):
                result, _ = rpc("tools/call", {"name": "reconnect_cloud_organ",
                                               "arguments": {"organ_id": "cloud-echo", **arguments}})
                self.assertFalse(result.get("isError"), result)
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            def reconnect_entry():
                result, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
                self.assertFalse(result.get("isError"), result)
                data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                return next(row for row in data["connections"] if row["id"] == "cloud-echo")

            def reconnect_state():
                return reconnect_entry()["state"]

            plan = self.path.with_name("topology-reconnect.json")
            plan.write_text(json.dumps({
                "format": "spinal-topology-reconnect-v1",
                "sources": {"adapter-sources": {"cloud-echo": {"base_url": "https://example.test/old"}},
                            "camera-sources": {}, "display-sources": {}, "imu-sources": {}},
                "relays": {}, "gateway_bindings": {},
            }))
            self.assertEqual(reconnect()["status"], "saved_endpoint_requires_confirmation")
            self.assertEqual(reconnect(confirm_changed_endpoint=True)["status"], "verification_failed")
            self.assertEqual(reconnect_state(), "needs_configuration")
            self.assertEqual(requests, [])
            self.assertEqual(registry.adapters.sources, {})
            os.environ["SPINAL_TEST_CLOUD_ECHO_TOKEN"] = "fixture-cloud-token"
            self.assertEqual(reconnect(confirm_changed_endpoint=True)["status"], "registered")
            self.assertEqual(reconnect_state(), "reachable")

            def invoke(organ):
                return client.post("/v1/commands/invoke_capability", headers=headers, json={
                    "organ_id": organ, "capability": "echo.text@1", "arguments": {"text": "sample"},
                    "request_id": "cloud-test",
                })

            reply = invoke("cloud-echo").json()
            self.assertEqual(reply["output"], "sample")
            self.assertEqual(reply["execution"], dict(request_id="cloud-test", organ_id="cloud-echo",
                                                       operation="echo.text@1", stage="responded"))
            self.path.write_text(json.dumps({"cloud-echo": {**config["cloud-echo"],
                                                            "base_url": "https://example.test/renamed"}}))
            self.assertEqual(reconnect()["status"], "existing_route_requires_review")
            self.assertEqual(registry.snapshot()["topology"]["hosts"][0]["role"], "cloud")
            self.assertNotIn("fixture-cloud-token", json.dumps(registry.snapshot()))
            state["reject_invoke"] = True
            rejected = invoke("cloud-echo")
            self.assertEqual(rejected.status_code, 503)
            self.assertEqual(rejected.json()["code"], "authorization_required")
            self.assertEqual(reconnect_state(), "awaiting_verification")
            self.assertEqual(reconnect_entry()["reason"], "authorization_required")
            result, _ = rpc("tools/call", {"name": "list_capabilities", "arguments": {"organ_id": "cloud-echo"}})
            capabilities = result.get("structuredContent") or json.loads(result["content"][0]["text"])
            self.assertEqual(capabilities["status"], "authorization_required")
            count = len(requests)
            self.assertEqual(invoke("cloud-echo").json()["code"], "authorization_required")
            self.assertEqual(len(requests), count)
            self.assertEqual(registry.adapters.list("cloud-echo")[0]["state"], "offline")
            self.assertEqual(invoke("local-echo").json()["output"], "sample")
            state["reject_invoke"] = False
            registry.adapters.check_one(registry, "cloud-echo")
            self.assertEqual(reconnect_state(), "awaiting_verification")
            state["redirect"] = True
            registry.adapters.check_one(registry, "cloud-echo")
            self.assertEqual(invoke("cloud-echo").status_code, 503)
            self.assertEqual(reconnect_state(), "awaiting_verification")
            self.assertEqual(invoke("local-echo").json()["output"], "sample")
            self.assertEqual(len(requests), count)
            state["redirect"] = False
            os.environ["SPINAL_TEST_CLOUD_ECHO_TOKEN"] = "fixture-rotated-token"
            self.path.write_text(json.dumps(config))
            self.assertEqual(reconnect()["status"], "registered")
            self.assertEqual(invoke("cloud-echo").json()["output"], "sample")
            rotated = {key: value for key, value in config["cloud-echo"].items() if key != "token_env"}
            self.path.write_text(json.dumps({"cloud-echo": {**rotated, "token": "fixture-replacement"}}))
            state["required_token"] = "Bearer fixture-expected"
            self.assertEqual(reconnect()["status"], "authorization_required")
            self.assertIn("token_env", registry.adapters.sources["cloud-echo"])
            self.assertEqual(invoke("local-echo").json()["output"], "sample")
            state["required_token"] = "Bearer fixture-replacement"
            self.assertEqual(reconnect()["status"], "registered")
            self.assertEqual(invoke("cloud-echo").json()["output"], "sample")
            self.assertEqual(requests[-1][1], "Bearer fixture-replacement")
            self.assertNotIn("fixture-replacement", json.dumps(registry.snapshot()))
            del state["required_token"]
            before_disconnect = len(requests)
            started, release_response = Event(), Event()
            cached_description = registry.adapters.descriptions["cloud-echo"]

            def delayed_description(*_):
                started.set()
                if not release_response.wait(3):
                    raise TimeoutError("test did not release the response")
                return cached_description

            with patch.object(registry.adapters, "describe", side_effect=delayed_description), ThreadPoolExecutor() as pool:
                probe = pool.submit(registry.adapters.check_one, registry, "cloud-echo")
                try:
                    self.assertTrue(started.wait(3))
                    result, _ = rpc("tools/call", {"name": "disconnect_cloud_organ",
                                                   "arguments": {"organ_id": "cloud-echo"}})
                    self.assertFalse(result.get("isError"), result)
                finally:
                    release_response.set()
                probe.result(timeout=3)
            self.assertNotIn("cloud-echo", registry.adapters.descriptions)
            registry.adapters.check_one(registry, "cloud-echo")
            result, _ = rpc("tools/call", {"name": "list_capabilities", "arguments": {"organ_id": "cloud-echo"}})
            self.assertFalse(result.get("isError"), result)
            status = result.get("structuredContent") or json.loads(result["content"][0]["text"])
            self.assertEqual(status, {"organs": [], "status": "disabled"})
            self.assertEqual(reconnect_state(), "disabled")
            disabled = invoke("cloud-echo")
            self.assertEqual(disabled.status_code, 503)
            self.assertIn("已在本机停用", disabled.text)
            self.assertEqual(invoke("local-echo").json()["output"], "sample")
            self.assertEqual(len(requests), before_disconnect)
            self.assertNotIn("cloud-echo", Registry(self.path.with_name("roles.json")).adapters.sources)
            self.path.write_text(json.dumps(config))
            self.assertEqual(reconnect(confirm_changed_endpoint=True)["status"], "registered")
            self.assertEqual(invoke("cloud-echo").json()["output"], "sample")
        describe_path, invoke_path = "/team/echo/v1/describe", "/team/echo/v1/invoke"
        self.assertEqual([path for path, _ in requests], [
            describe_path, invoke_path, invoke_path,
            describe_path, invoke_path,
            describe_path, describe_path, invoke_path,
            describe_path, invoke_path,
        ])
        self.assertEqual([auth for _, auth in requests],
                         ["Bearer fixture-cloud-token"] * 3 + ["Bearer fixture-rotated-token"] * 2
                         + ["Bearer fixture-replacement"] * 3 + ["Bearer fixture-rotated-token"] * 2)

        from urllib.error import HTTPError
        from gateway_client import request

        requests.clear()
        state["redirect"] = True
        gateway = {"host": "127.0.0.1", "port": http.server_port, "cert": str(cert),
                   "token": "fixture-gateway-token"}
        with self.assertRaises(HTTPError) as failure:
            request(gateway, "status")
        self.assertEqual(failure.exception.code, 302)
        failure.exception.close()
        self.assertEqual(requests, [("/status", "Bearer fixture-gateway-token")])
