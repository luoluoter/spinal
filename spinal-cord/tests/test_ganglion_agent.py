"""Exercise the private handler with a socket pair and a loopback runtime stub."""
from http.client import HTTPResponse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from socket import SHUT_WR, socketpair
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from ganglion_agent import MAX_JSON, ProbeHandler


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        arguments = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers, arguments))
        status, value = self.server.responses[len(self.server.calls) - 1]
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class GanglionAgentTests(TestCase):
    def setUp(self):
        runtime = HTTPServer(("127.0.0.1", 0), Stub)
        self.addCleanup(runtime.server_close)
        self.runtime = runtime
        self.local = {"port": runtime.server_port, "profile_id": str(uuid4())}
        self.identity = {"ganglion_id": "my-relay", "spinal_protocol_version": "1.0.0"}
        self.agent = SimpleNamespace(config={**self.identity, "reflex_runtime": dict(self.local)})
        self.payload = {**self.identity, "challenge": uuid4().hex, "permit_id": uuid4().hex,
                        "operation": "execute"}
        self.summary = {"state": "in_progress", "step": 0, "total": 2, "verified": 0, "simulated": True}
        runtime.calls = []
        runtime.responses = [(200, {**self.local, "mcp_enabled": False}), (200, self.summary)]
        worker = Thread(target=runtime.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(runtime.shutdown)

    def request(self, body=None, *, path="/v1/reflex", method="POST", additional=""):
        if body is None:
            body = self.payload
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        header = (f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
                  f"Content-Length: {len(body)}\r\n{additional}\r\n")
        server, client = socketpair()
        with client, server:
            client.settimeout(2)
            client.sendall(header.encode() + body)
            client.shutdown(SHUT_WR)
            ProbeHandler(server, "local", self.agent)
            with HTTPResponse(client) as response:
                response.begin()
                data = response.read()
                self.assertNotIn(self.local["profile_id"].encode(), data)
                self.assertNotIn(self.payload["permit_id"].encode(), data)
                return response.status, json.loads(data)

    def test_forwards_only_the_permit_after_checking_the_local_profile(self):
        for operation in ("execute", "status", "stop"):
            self.runtime.calls.clear()
            code, reply = self.request({**self.payload, "operation": operation})
            self.assertEqual(code, 200)
            self.assertEqual(reply, {**self.identity, "challenge": self.payload["challenge"],
                                     "acknowledged": True, "result": self.summary})
            first, second = self.runtime.calls
            self.assertEqual((first[0], first[2]), ("/v1/commands/hippocampus_status", {}))
            self.assertEqual(second[0], "/v1/commands/ganglion_reflex_local")
            self.assertEqual(second[2], {"ganglion_id": self.identity["ganglion_id"], "operation": operation,
                                         "permit_id": self.payload["permit_id"]})
            for _, headers, _ in self.runtime.calls:
                self.assertEqual(headers["X-Spinal-Profile"], self.local["profile_id"])
                self.assertEqual(headers["X-Spinal-Command"], "1")
                self.assertEqual(headers["Content-Type"], "application/json")

    def test_probe_still_works_without_runtime_and_discloses_no_profile(self):
        self.agent.config.pop("reflex_runtime")
        self.assertEqual(self.request()[0], 403)
        with patch("ganglion_agent.subprocess.run") as scan:
            code, reply = self.request(path="/v1/probe/" + self.payload["challenge"], method="GET")
            scan.assert_not_called()
        self.assertEqual(code, 200)
        self.assertTrue(reply["acknowledged"])
        self.assertFalse(reply["reflex_enabled"])
        self.assertEqual(reply["challenge"], self.payload["challenge"])
        self.assertEqual(reply["services"], [])
        self.assertFalse(self.runtime.calls)

    def test_probe_checks_only_configured_services_and_allows_missing_ss(self):
        path = "/v1/probe/" + self.payload["challenge"]
        self.agent.config["services"] = {"display": 8174}
        with patch("ganglion_agent.subprocess.run") as scan:
            scan.return_value.stdout = "LISTEN 0 512 127.0.0.1:8174 0.0.0.0:*\n"
            self.assertEqual(self.request(path=path, method="GET")[1]["services"],
                             [{"id": "display", "port": 8174, "listening": True}])
            scan.side_effect = FileNotFoundError
            self.assertEqual(self.request(path=path, method="GET")[1]["services"],
                             [{"id": "display", "port": 8174, "listening": None}])

    def test_config_must_pin_one_profile_on_a_valid_port(self):
        for overrides in ({"profile_id": "malformed"}, {"port": True}, {"port": 65536},
                          {"host": "other.invalid"}, {"url": "/v1/commands/read_signal"}):
            self.agent.config["reflex_runtime"] = {**self.local, **overrides}
            self.assertEqual(self.request()[0], 403)
        self.assertFalse(self.runtime.calls)

    def test_rejects_invalid_fields_and_http_framing_before_forwarding(self):
        for overrides in ({"operation": "install"}, {"operation": "status", "url": "other.invalid"},
                          {"challenge": "invalid"}, {"permit_id": []}, {"run_id": "other"},
                          {"permit_id": "0" * 31}):
            self.assertEqual(self.request({**self.payload, **overrides})[0], 400)
        for overrides in ({"ganglion_id": "another"}, {"spinal_protocol_version": "0.9.0"}):
            self.assertEqual(self.request({**self.payload, **overrides})[0], 403)
        for extra in ("Transfer-Encoding: chunked\r\n", "Content-Length: 1\r\n", "Content-Type: text/plain\r\n"):
            self.assertEqual(self.request(additional=extra)[0], 400)
        duplicate = json.dumps(self.payload)[:-1] + ', "operation": "stop"}'
        for body in (b"", b"?", [], duplicate.encode(), b" " * (MAX_JSON + 1)):
            self.assertEqual(self.request(body)[0], 400)
        self.assertEqual(self.request(path="/v1/commands/other")[0], 404)
        self.assertFalse(self.runtime.calls)

    def test_profile_or_port_mismatch_prevents_dispatch(self):
        for overrides in ({"port": 0}, {"profile_id": str(uuid4())}):
            self.runtime.calls.clear()
            self.runtime.responses[0] = (200, {**self.local, **overrides})
            self.assertEqual(self.request(), (502, {"acknowledged": False}))
            self.assertEqual(len(self.runtime.calls), 1)

    def test_private_or_malformed_runtime_responses_never_escape(self):
        for overrides in ({"state": "other"}, {"verified": True}, {"verified": 3}, {"step": -1},
                          {"simulated": 1}, {"private": "private-path"}, {"state": "x" * MAX_JSON}):
            self.runtime.calls.clear()
            self.runtime.responses[1] = (200, {**self.summary, **overrides})
            self.assertEqual(self.request(), (502, {"acknowledged": False}))
        self.runtime.calls.clear()
        self.runtime.responses[1] = (400, {"error": "private-path"})
        self.assertEqual(self.request(), (502, {"acknowledged": False}))
