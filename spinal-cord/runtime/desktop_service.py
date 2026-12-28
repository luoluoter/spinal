"""Serve one local profile for the lifetime of the desktop client's input pipe."""
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import sys
from threading import Thread


def watch_parent():
    # A normal quit and a crashed client both close the child's pipe.
    while os.read(0, 1):
        pass
    os.kill(os.getpid(), signal.SIGTERM)


def serve():
    runtime = Path(__file__).resolve().parent
    sys.path[:0] = [str(runtime), str(runtime.parents[1] / "sdk" / "py")]
    from user_profile import (default_settings_path, initialize, pending_activation,
                              register_service, saved_port)

    settings = default_settings_path()
    meta = settings.parent / "hippocampus"
    record = meta / "mcp.json"
    if (pending_activation(settings) or record.is_symlink() or
            (record.exists() and not (meta / "identity.json").is_file())):
        raise ValueError("profile")
    initialize(settings)
    with (meta / "desktop.lock").open("a") as lock, socket.socket() as listener:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        port = saved_port(settings) if record.exists() else 0
        if port:
            entry = json.loads(record.read_bytes())
            if entry.get("endpoint") != f"http://127.0.0.1:{port}/mcp":
                raise ValueError("registration")
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen()
        port = listener.getsockname()[1]
        Thread(target=watch_parent, daemon=True).start()
        import server

        def ready():
            register_service(settings, port)
            print("SPINAL_READY", flush=True)

        # server owns the bound descriptor. A busy registered port never
        # falls through to a different port or starts a second device scanner.
        no_devices = sys.argv[1:] == ["--no-device-workers"]
        sys.argv = [server.__file__, "--settings", str(settings), "--port", str(port),
                    "--listen-fd", str(listener.detach())]
        if no_devices:
            sys.argv.append("--no-device-workers")
        server.main(on_ready=ready)


if __name__ == "__main__":
    try:
        serve()
    except (OSError, ValueError, ImportError):
        print("SPINAL_UNAVAILABLE", flush=True)
        sys.exit(1)
