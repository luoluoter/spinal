import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app_library import AppLibrary, DRAFT_FORMAT
from check_upgrade import compare_contract, probe_runtime
from organs import OrganStore


class RuntimeUpgradePreflightTests(TestCase):
    def test_mcp_preflight_reads_signed_archive_instead_of_edited_staged_tree(self):
        import json
        import subprocess
        import tarfile
        from unittest.mock import patch

        from starlette.testclient import TestClient
        from check_upgrade import open_mcp
        from mcp_bus import create_app
        from runtime_release import INSTALLED_RELEASE, RECEIPT_ARCHIVE, REQUIRED, publish, read_file, stage
        from server import Registry

        with TemporaryDirectory() as directory:
            root = Path(directory)
            profile = root / "roles.json"
            library = root / "app-library"
            library.mkdir()
            inventory = {"local-app": {"kind": "lcd147", "name": "Local release",
                                       "description": "", "app": "pointer", "release": 1}}
            (library / "catalog.json").write_text(json.dumps(inventory))
            candidates = root / "runtime-candidates"
            candidates.mkdir()
            key = root / "publisher.pem"
            public = root / "runtime-release-public.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                            "ec_paramgen_curve:P-256", "-out", str(key)], check=True, capture_output=True)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(public)],
                           check=True, capture_output=True)
            marker = root / "marker"
            marker.write_text("signed source")
            archive = root / "candidate.tar.gz"
            with tarfile.open(archive, "w:gz") as package:
                for path in REQUIRED:
                    package.add(marker, arcname=path)
            version = "1.2.3"
            release = root / "release"
            publish(version, archive, release, key)
            digest = json.loads((release / "runtime.json").read_text())["sha256"]
            candidate = candidates / version
            stage(version, lambda name, limit: read_file(release / name, limit), public, candidate)
            (candidate / REQUIRED[0]).write_text("local edit")
            run = subprocess.run
            probed = []

            def check_source(command, **options):
                if "-E" not in command or Path(command[2]).name != "check_upgrade.py":
                    return run(command, **options)
                runtime = Path(command[command.index("--runtime-root") + 1])
                if runtime.name == "verified-runtime":
                    self.assertEqual((runtime / REQUIRED[0]).read_text(), "signed source")
                probed.append(runtime)
                settings = Path(command[command.index("--settings") + 1])
                self.assertEqual(AppLibrary(settings.with_name("app-library")).catalog(), inventory)
                self.assertNotEqual(settings.parent, profile.parent)
                report = {"protocol": "fixture", "tools": {}, "saved_devices": 0, "saved_apps": 1}
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps(report).encode())

            with TestClient(create_app(Registry(profile), 8767), base_url="http://127.0.0.1:8767") as client:
                _, rpc = open_mcp(client)

                def preflight():
                    result, _ = rpc("tools/call", {"name": "preflight_runtime_update",
                                                   "arguments": {"version": version, "expected_sha256": digest}})
                    return result

                with patch("mcp_bus.subprocess.run", side_effect=check_source):
                    result = preflight()
                    self.assertFalse(result.get("isError"), result)
                    payload = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                    self.assertEqual(payload["status"], "compatible")
                    counts = {"devices": 0, "apps": 1, "workflows": 0}
                    self.assertEqual(payload["inventory"], {"current": counts, "candidate": counts})
                    self.assertEqual(len(probed), 2)
                    self.assertEqual(probed[-1].name, "verified-runtime")
                    (candidate / INSTALLED_RELEASE / RECEIPT_ARCHIVE).write_bytes(b"changed")
                    self.assertTrue(preflight().get("isError"))
                    self.assertEqual(len(probed), 2)

    def test_preflight_does_not_import_missing_modules_from_active_checkout(self):
        import os
        import subprocess
        import sys

        from supervise_upgrade import preflight

        with TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "candidate" / "spinal-cord" / "runtime"
            runtime.mkdir(parents=True)
            (runtime / "server.py").touch()
            active_module_dir = Path(__file__).resolve().parents[1] / "runtime"
            slot = {"root": str(root / "candidate"), "python": sys.executable}
            with patch.dict(os.environ, {"PYTHONPATH": str(active_module_dir)}):
                with self.assertRaises(subprocess.CalledProcessError) as failed:
                    preflight(slot, root / "roles.json")
            self.assertIn(b"No module named 'app_library'", failed.exception.stderr)

    def test_board_kind_expansion_preserves_existing_registration_contract(self):
        def snapshot(kinds, *, output_type="object"):
            registration = {
                "inputSchema": {"type": "object", "required": ["kind"],
                                "properties": {"kind": {"type": "string", "enum": kinds}}},
                "outputSchema": {"type": output_type},
            }
            return {"protocol": "fixture", "tools": {"register_organ": registration},
                    "saved_devices": 0, "saved_apps": 0}

        baseline = snapshot(["lcd147", "ee05"])
        expanded = snapshot(["lcd147", "ee05", "sticky"])
        compatible = compare_contract(expanded, baseline)
        self.assertEqual(compatible["added_organ_kinds"], ["sticky"])
        self.assertEqual(compatible["changed_schemas"], [])
        for candidate in (snapshot(["lcd147", "sticky"]), snapshot(["lcd147", "ee05", "sticky"],
                                                                    output_type="string")):
            incompatible = compare_contract(candidate, baseline)
            self.assertEqual(incompatible["added_organ_kinds"], [])
            self.assertEqual(incompatible["changed_schemas"], ["register_organ"])

    def test_optional_input_extension_preserves_existing_tool_contract(self):
        from copy import deepcopy
        from check_upgrade import COMPATIBLE_CHANGES

        previous = {"inputSchema": {"type": "object", "properties": {"workflow": {"type": "object"}},
                                    "required": ["workflow"]},
                    "outputSchema": {"type": "object"}}
        baseline = {"protocol": "fixture", "tools": {"save": previous}, "saved_devices": 0, "saved_apps": 0}
        extended = deepcopy(previous)
        extended["inputSchema"]["properties"]["preferred_organs"] = {"type": "object"}

        def compare(schema):
            return compare_contract({**baseline, "tools": {"save": schema}}, baseline)

        differences = compare(extended)
        self.assertEqual(differences["extended_inputs"], ["save"])
        self.assertFalse(any(value for name, value in differences.items() if name not in COMPATIBLE_CHANGES))

        for change in ("required", "output", "existing"):
            with self.subTest(change=change):
                incompatible = deepcopy(extended)
                if change == "required":
                    incompatible["inputSchema"]["required"].append("preferred_organs")
                elif change == "output":
                    incompatible["outputSchema"] = {"type": "string"}
                else:
                    incompatible["inputSchema"]["properties"]["workflow"] = {"type": "string"}
                self.assertEqual(compare(incompatible)["changed_schemas"], ["save"])

    def test_staged_runtime_reads_saved_devices_and_apps_without_workers(self):
        with TemporaryDirectory() as directory:
            settings = Path(directory) / "roles.json"
            registration = settings.with_name("roles-organs.json")
            OrganStore(registration).register("desk-camera", "xiao-cam", "desk", "", "usb:fixture")
            AppLibrary(settings.with_name("app-library")).import_bundle({
                "format": DRAFT_FORMAT, "name": "Saved draft",
                "elf": base64.b64encode(b"\x7fELF" + bytes(48)).decode("ascii"),
            })
            from workflow_apps import WorkflowApps
            WorkflowApps(settings.with_name("workflow-apps.json")).save(
                "inspect", {"name": "Inspect", "purpose": "Check the restored workflow", "inputs": {},
                            "slots": {}, "steps": [{"action": "Inspect", "verify": "Result is visible"}]}, 0,
            )
            before = {file: file.read_bytes() for file in settings.parent.rglob("*") if file.is_file()}
            with patch("server.Registry.scan", side_effect=AssertionError("started USB scanner")), patch(
                "relay.watch", side_effect=AssertionError("started relay worker")
            ):
                report = probe_runtime(settings)
            self.assertEqual((report["saved_devices"], report["saved_apps"]), (1, 1))
            self.assertEqual(report["saved_device_ids"], ["organ:desk-camera"])
            self.assertEqual(len(report["saved_app_ids"]), 1)
            self.assertEqual(report["saved_workflow_revisions"], {"inspect": 1})
            self.assertIn("camera_snapshot", report["tools"])
            self.assertEqual({file: file.read_bytes() for file in before}, before)

        tools = dict(report["tools"])
        tools.pop("camera_snapshot")
        tools["list_organs"] = {"inputSchema": {}}
        tools["new_tool"] = {}
        result = compare_contract({**report, "tools": tools}, report)
        self.assertEqual(result["missing_tools"], ["camera_snapshot"])
        self.assertEqual(result["changed_schemas"], ["list_organs"])
        self.assertEqual(result["added_tools"], ["new_tool"])
        self.assertFalse(result["inventory_counts_changed"])
        self.assertFalse(result["inventory_ids_changed"])
        substituted = compare_contract({**report, "saved_device_ids": ["organ:another-camera"]}, report)
        self.assertFalse(substituted["inventory_counts_changed"])
        self.assertTrue(substituted["inventory_ids_changed"])
        modified_workflow = compare_contract({**report, "saved_workflow_revisions": {"inspect": 2}}, report)
        self.assertTrue(modified_workflow["inventory_ids_changed"])

    def test_supervisor_switches_and_falls_back_on_same_reserved_port(self):
        import json
        import selectors
        import socket
        import subprocess
        import sys

        from httpx import Client
        from check_upgrade import probe_mcp

        repository = Path(__file__).resolve().parents[2]
        script = repository / "spinal-cord" / "runtime" / "supervise_upgrade.py"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            profile = root / "profile" / "roles.json"
            profile.parent.mkdir()
            profile.write_text("{}")
            selection = root / "selection.json"
            OrganStore(profile.with_name("roles-organs.json")).register("sample-display", "lcd147", "", "")
            good = root / "candidate-python"
            bad = root / "crashing-python"
            for wrapper in (good, bad):
                body = ""
                if wrapper == bad:
                    body = 'case "$1" in */server.py) exit 17;; esac\n'
                wrapper.write_text(f'#!/bin/sh\n{body}exec "{sys.executable}" "$@"\n')
                wrapper.chmod(0o700)

            late = root / "late-crash-python"
            crash_script = root / "crash_fixture.py"
            crash_script.write_text(
                'import os, runpy, sys, threading, time\n'
                'from pathlib import Path\n'
                'def crash():\n'
                '    while not Path(__file__).with_name("crash-now").exists():\n'
                '        time.sleep(0.01)\n'
                '    Path(sys.argv[sys.argv.index("--settings") + 1]).write_text("invalid-after-migration")\n'
                '    os._exit(17)\n'
                'threading.Thread(target=crash, daemon=True).start()\n'
                'sys.argv.pop(0)\n'
                'sys.path.insert(0, str(Path(sys.argv[0]).parent))\n'
                'runpy.run_path(sys.argv[0], run_name="__main__")\n'
            )
            late.write_text(f'#!/bin/sh\ncase "$1" in */server.py) '
                            f'exec "{sys.executable}" "{crash_script}" "$@";; esac\n'
                            f'exec "{sys.executable}" "$@"\n')
            late.chmod(0o700)

            malformed = root / "malformed-mcp-python"
            malformed_server = root / "malformed_server.py"
            malformed_server.write_text(
                'import socket, sys\n'
                'from http.server import BaseHTTPRequestHandler, HTTPServer\n'
                'class Handler(BaseHTTPRequestHandler):\n'
                '    def do_POST(self):\n'
                '        self.send_response(200)\n'
                '        self.end_headers()\n'
                '        self.wfile.write(b\'{"jsonrpc":"2.0","result":null}\')\n'
                'server = HTTPServer(("127.0.0.1", 0), Handler, bind_and_activate=False)\n'
                'server.socket.close()\n'
                'server.socket = socket.socket(fileno=int(sys.argv[sys.argv.index("--listen-fd")+1]))\n'
                'server.serve_forever()\n'
            )
            malformed.write_text(
                f'#!/bin/sh\ncase "$1" in */server.py) '
                f'exec "{sys.executable}" "{malformed_server}" "$@";; esac\n'
                f'exec "{sys.executable}" "$@"\n'
            )
            malformed.chmod(0o700)

            trial_profile = root / "trial-profile"

            def run_candidate(candidate, port, crash_after_ready=False):
                args = [sys.executable, str(script), "--settings", str(profile), "--selection", str(selection),
                        "--current-root", str(repository), "--no-device-workers", "--port", str(port)]
                if candidate is not None:
                    args.extend(("--candidate-root", str(repository), "--candidate-python", str(candidate)))
                if candidate == good:
                    args.extend(("--trial-profile", str(trial_profile)))
                diagnostics = root / "supervisor.log"
                with (diagnostics.open("w") as log,
                      subprocess.Popen(args, stdout=subprocess.PIPE, stderr=log, text=True, cwd=repository) as launcher):
                    def announcement(timeout):
                        with selectors.DefaultSelector() as ready:
                            ready.register(launcher.stdout, selectors.EVENT_READ)
                            line = launcher.stdout.readline().strip() if ready.select(timeout) else ""
                        if not line:
                            self.fail("Missing supervisor status. " + diagnostics.read_text()[-2000:])
                        return line

                    try:
                        # Exercise the real startup policy. The outer watchdog covers both
                        # preflights (30 s each) and rollback, trial and recovery (10 s each).
                        state, port_field = announcement(2 * 30 + 3 * 10).split()
                        live_port = int(port_field.removeprefix("port="))
                        with Client(base_url=f"http://127.0.0.1:{live_port}", timeout=2, trust_env=False) as client:
                            _, tools, devices, _, _ = probe_mcp(client)
                        self.assertIn("list_organs", tools)
                        self.assertIn("organ:sample-display", {item["identity"] for item in devices})
                        with socket.socket() as other:
                            with self.assertRaises(OSError):
                                other.bind(("127.0.0.1", live_port))
                        if crash_after_ready:
                            self.assertEqual(state, "activated")
                            chosen = json.loads(selection.read_text())["active"]
                            self.assertEqual(chosen["python"], str(late))
                            candidate_settings = Path(chosen["settings"])
                            active_settings = Path(json.loads(selection.read_text())["previous"]["settings"])
                            self.assertEqual(candidate_settings.parent.parent, active_settings.parent.parent)
                            self.assertNotEqual(candidate_settings, active_settings)
                            (root / "crash-now").touch()
                            self.assertEqual(announcement(15), f"rolled_back port={live_port}")
                            self.assertEqual(candidate_settings.read_text(), "invalid-after-migration")
                            self.assertEqual(active_settings.read_text(), "{}")
                            with Client(base_url=f"http://127.0.0.1:{live_port}", timeout=2, trust_env=False) as client:
                                self.assertIn("list_organs", probe_mcp(client)[1])
                            state = "rolled_back"
                        return state, live_port
                    finally:
                        if launcher.poll() is None:
                            launcher.terminate()
                        code = launcher.wait(timeout=12)
                        if sys.exc_info()[0] is None:
                            self.assertEqual(code, 0, diagnostics.read_text()[-2000:])

            state, port = run_candidate(good, 0)
            self.assertEqual(state, "activated")
            active = json.loads(selection.read_text())
            self.assertEqual(active["active"]["python"], str(good))
            self.assertEqual(Path(active["active"]["settings"]).parent, trial_profile.resolve())
            self.assertEqual(run_candidate(bad, port), ("rolled_back", port))
            self.assertEqual(run_candidate(malformed, port), ("rolled_back", port))
            self.assertEqual(json.loads(selection.read_text()), active)
            self.assertEqual(run_candidate(late, port, crash_after_ready=True), ("rolled_back", port))
            self.assertEqual(profile.read_text(), "{}")
            self.assertEqual((trial_profile / profile.name).read_text(), "{}")
            self.assertEqual(json.loads(selection.read_text()), active)
            selection.write_text(json.dumps({"active": {**active["active"], "python": str(bad)},
                                             "previous": active["active"]}))
            self.assertEqual(run_candidate(None, port), ("rolled_back", port))
            self.assertEqual(json.loads(selection.read_text()), {"active": active["active"], "previous": None})

    def test_trial_copy_rejects_nested_paths_and_links(self):
        from supervise_upgrade import copy_profile

        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "profile"
            original.mkdir()
            setting = original / "roles.json"
            setting.write_text("{}")
            with self.assertRaisesRegex(ValueError, "separate"):
                copy_profile(setting, original / "next")
            self.assertFalse((original / "next").exists())
            (original / "link").symlink_to(setting)
            target = root / "trial"
            with self.assertRaisesRegex(ValueError, "symbolic links"):
                copy_profile(setting, target)
            self.assertFalse(target.exists())
