"""Call the local Spinal Cord backend without an MCP session."""
import argparse
import json
from pathlib import Path
import sys
from runtime.user_profile import default_settings_path, pending_activation, profile_id, saved_port
from urllib.request import HTTPHandler, ProxyHandler, Request, build_opener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation")
    parser.add_argument("arguments", nargs="?", default="{}", help="JSON object or '-' to read stdin")
    parser.add_argument("--port", type=int)
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--output", type=Path, help="Write the response to this file")
    args = parser.parse_args()
    if not args.operation.isidentifier():
        parser.error("invalid operation")
    try:
        settings = args.settings or default_settings_path()
        if pending_activation(settings):
            raise ValueError("Restored profile has not registered a local service")
        if args.port is None:
            args.port = saved_port(settings)
        headers = {"Content-Type": "application/json", "X-Spinal-Command": "1"}
        if not (settings.parent / "hippocampus/identity.json").is_file():
            raise ValueError("Initialize the selected hippocampus first")
        expected = profile_id(settings)
        headers["X-Spinal-Profile"] = expected
        if args.operation != "hippocampus_status":
            probe = Request(f"http://127.0.0.1:{args.port}/v1/commands/hippocampus_status",
                            data=b"{}", headers=headers)
            with build_opener(ProxyHandler({}), HTTPHandler()).open(probe, timeout=5) as response:
                if json.load(response).get("profile_id") != expected:
                    raise ValueError("MCP profile mismatch")
        arguments = json.load(sys.stdin) if args.arguments == "-" else json.loads(args.arguments)
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be a JSON object")
        request = Request(
            f"http://127.0.0.1:{args.port}/v1/commands/{args.operation}",
            data=json.dumps(arguments).encode(),
            headers=headers,
        )
        with build_opener(ProxyHandler({}), HTTPHandler()).open(request, timeout=75) as response:
            result = response.read()
        if args.operation == "hippocampus_status" and json.loads(result).get("profile_id") != expected:
            raise ValueError("MCP profile mismatch")
    except (ValueError, OSError) as error:
        if hasattr(error, "read"):
            print(error.read().decode("utf-8", "replace"), file=sys.stderr)
        else:
            print(error, file=sys.stderr)
        return 1
    if args.output:
        with args.output.open("xb") as file:
            file.write(result)
    else:
        sys.stdout.buffer.write(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
