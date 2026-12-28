"""One explicitly opened, profile-local exchange of selected preferences.

The LAN listener is separate from MCP. Its only write operation stages a
proposal in memory. Only a decision on the computer can touch the database.
"""
from base64 import b64encode
from collections import deque
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from ipaddress import IPv4Address, IPv4Network
import json
from math import ceil
import re
from secrets import compare_digest, token_urlsafe
import socket
from socketserver import TCPServer
import ssl
import subprocess
import sys
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore, Lock, RLock, Thread, Timer
from time import monotonic, time
from uuid import uuid4

from profile_memory import _change, _database, _normalized, _text, remember, search
from user_profile import pending_activation, profile_id

PAIR_SECONDS = 120
SESSION_SECONDS = 600
LAN = tuple(IPv4Network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_ID = re.compile("[0-9a-f]{32}")


def _private(address):
    return any(IPv4Address(address) in net for net in LAN)


def _addresses():
    """Enumerate assigned addresses without joining, probing or switching networks."""
    commands = [["/sbin/ifconfig", "-a"]] if sys.platform == "darwin" else [
        ["ip", "-4", "-o", "addr", "show", "up"], ["/sbin/ifconfig", "-a"]]
    for command in commands:
        try:
            report = subprocess.check_output(command, stderr=subprocess.DEVNULL, timeout=2, text=True)
        except (OSError, subprocess.SubprocessError):
            continue
        found = re.findall(r"\binet\s+(?:addr:)?([0-9.]+)(?=\s|/)", report)
        return list(dict.fromkeys(addr for addr in found if _private(addr)))
    return []


def _tls(address):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Spinal Memory")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(minutes=15))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(IPv4Address(address))]), False)
            .sign(key, hashes.SHA256()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # SSLContext requires a file. Unlink the private PEM before opening a socket.
    with NamedTemporaryFile() as pem:
        pem.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
        pem.write(cert.public_bytes(serialization.Encoding.PEM))
        pem.flush()
        context.load_cert_chain(pem.name)
    return context, cert.fingerprint(hashes.SHA256()).hex()


def _qr(data):
    import qrcode

    stream = BytesIO()
    qrcode.make(json.dumps(data, separators=(",", ":"))).save(stream, format="PNG")
    return "data:image/png;base64," + b64encode(stream.getvalue()).decode("ascii")


class _PhoneRequest(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # No access logs, including malformed request lines.

    def do_POST(self):
        try:
            if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
                raise ValueError
            size = int(self.headers["Content-Length"])
            # Drain up to one TLS record before replying. Closing with unread
            # data can reset the connection before the client gets the error.
            raw = self.rfile.read(max(0, min(size, 16384)))
            if (not 0 < size <= 8192 or len(raw) != size or "Origin" in self.headers
                    or self.headers.get_content_type() != "application/json"):
                raise ValueError
            body = json.loads(raw.decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
            status, reply = self.server.dispatch(self.server, self.client_address[0], self.path,
                                                 self.headers.get("Authorization"), body)
        except (ValueError, RecursionError, TypeError):
            status, reply = 400, {"error": "invalid"}
        payload = json.dumps(reply, ensure_ascii=False).encode()
        self.send_response_only(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def _interrupt(peer):
    try:
        peer.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class _Listener(ThreadingHTTPServer):
    server_bind = TCPServer.server_bind  # No reverse hostname lookup.

    def __init__(self, address, context, dispatch):
        self.context, self.dispatch = context, dispatch
        self.slots = BoundedSemaphore(6)
        self.peers, self.guard = set(), Lock()
        super().__init__((address, 0), _PhoneRequest)

    def verify_request(self, request, client_address):
        return (_private(client_address[0]) or client_address[0] == self.server_address[0])

    def process_request(self, request, client_address):
        if self.slots.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            with self.context.wrap_socket(request, server_side=True, do_handshake_on_connect=False) as peer:
                with self.guard:
                    if self.socket.fileno() == -1:
                        return
                    self.peers.add(peer)
                peer.settimeout(4)
                timer = Timer(8, _interrupt, (peer,))
                try:
                    timer.start()
                    peer.do_handshake()
                    self.finish_request(peer, client_address)
                finally:
                    timer.cancel()
                    with self.guard:
                        self.peers.discard(peer)
        except OSError:
            pass  # Incomplete handshake, disconnect or timeout.
        finally:
            self.slots.release()

    def server_close(self):
        with self.guard:
            super().server_close()
            for peer in self.peers:
                _interrupt(peer)


def _select(settings, ids):
    if not ids:
        return {}
    with _database(settings) as db:
        if db is None:
            return {}
        markers = ",".join("?" for _ in ids)
        rows = db.execute(f"""SELECT memory_id,title,note,revision,updated_at FROM memories
                           WHERE memory_id IN ({markers})""", tuple(ids))
        return {row["memory_id"]: dict(row) for row in rows}


def _has_title(settings, title):
    with _database(settings) as db:
        return db is not None and db.execute(
            "SELECT 1 FROM memories WHERE title_key=?", (_normalized(title),)).fetchone() is not None


class ProfileSync:
    def __init__(self, settings):
        self.settings = settings
        self.lock = RLock()
        self.server = None

    def options(self, limit=50, offset=0):
        page = search(self.settings, limit=limit, offset=offset)
        return {"addresses": _addresses(), "memories": page["records"], "next_offset": page["next_offset"]}

    def start(self, address, ids, allow_new=False, expected=None):
        with self.lock:
            if self._active():
                raise ValueError("请先结束已有的同步")
            if (type(allow_new) is not bool or not isinstance(ids, list) or len(ids) > 50
                    or not all(isinstance(key, str) and _ID.fullmatch(key) for key in ids)
                    or len(set(ids)) != len(ids) or not (ids or allow_new)):
                raise ValueError("请选择 1 至 50 条记忆，或允许接收手机的新记忆")
            if address not in _addresses():
                raise ValueError("请选择本机当前的局域网地址")
            if pending_activation(self.settings):
                raise ValueError("请先启动恢复后的机体")
            owner = profile_id(self.settings)
            shared = _select(self.settings, ids)
            revisions = {key: row["revision"] for key, row in shared.items()}
            if len(shared) != len(ids) or (expected is not None and (
                    expected != revisions or any(type(value) is not int for value in expected.values()))):
                raise ValueError("记忆已变动，请刷新后重新选择")
            try:
                context, pin = _tls(address)
                server = _Listener(address, context, self._dispatch)
            except (OSError, ImportError) as error:
                raise ValueError("暂时无法开启本机加密连接，请检查网络和服务依赖") from error
            code = token_urlsafe(32)
            try:
                qr = _qr({"kind": "spinal-memory", "v": 1, "host": address,
                          "port": server.server_address[1], "pin": pin, "code": code})
                Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
            except Exception:
                server.server_close()
                raise
            self.server, self.owner, self.code = server, owner, code
            self.token = self.peer = None
            self.allow_new, self.shared = allow_new, shared
            self.pending, self.results, self.receipts = {}, {}, {}
            self.requests = deque()
            self._expire_after(PAIR_SECONDS)
            return {**self.status(), "qr": qr}

    def _expire_after(self, seconds):
        self.deadline = monotonic() + seconds
        self.wall_deadline = time() + seconds
        self.timer = Timer(seconds, self._timeout, (self.server, self.deadline))
        self.timer.daemon = True
        self.timer.start()

    def _timeout(self, listener, deadline):
        with self.lock:
            if self.server is listener and deadline == self.deadline:
                self.stop()

    def _remaining(self):
        # Some monotonic clocks pause during sleep. Neither a suspended host
        # nor a wall-clock adjustment should extend a pairing credential.
        return max(0, ceil(min(self.deadline - monotonic(), self.wall_deadline - time())))

    def _active(self):
        if self.server is not None and self._remaining() == 0:
            self.stop()
        return self.server is not None

    def stop(self):
        with self.lock:
            if self.server is not None:
                self.timer.cancel()
                self.server.shutdown()
                self.server.server_close()
                self.server = self.timer = self.code = self.token = self.owner = self.peer = None
                self.pending.clear()
                self.shared.clear()
                self.results.clear()
                self.receipts.clear()
            return {"status": "idle", "expires_in": 0, "allow_new": False, "pending": []}

    def _current(self):
        if pending_activation(self.settings) or profile_id(self.settings) != self.owner:
            self.stop()
            raise ValueError("机体已变动，请重新配对")
        return _select(self.settings, self.shared)

    def status(self):
        with self.lock:
            if not self._active():
                return self.stop()
            current = self._current()
            pending = []
            for _, row in self.pending.values():
                key = row["memory_id"]
                local = current.get(key, {})
                conflict = (local != self.shared[key] if key else _has_title(self.settings, row["title"]))
                pending.append({**row, "conflict": conflict, "local_note": local.get("note"),
                                "local_revision": local.get("revision")})
            return {"status": "paired" if self.token else "waiting",
                    "expires_in": self._remaining(),
                    "allow_new": self.allow_new, "pending": pending}

    def resolve(self, id, accept):
        with self.lock:
            if (not self._active() or type(accept) is not bool or not isinstance(id, str)
                    or id not in self.pending):
                raise ValueError("提议已处理或过期")
            item, row = self.pending[id]
            key = row["memory_id"]
            if accept:
                current = self._current()
                if key:
                    if current.get(key) != self.shared[key]:
                        raise ValueError("电脑上的记忆已变动，请保留电脑版本并重新配对")
                    saved = _change(self.settings, key, row["revision"], True, row["note"])
                else:
                    saved = remember(self.settings, row["title"], row["note"], True)
                key = saved["memory_id"]
                fresh = _select(self.settings, [key]).get(key)
                if fresh and fresh["revision"] == saved["revision"] and fresh["note"] == row["note"]:
                    self.shared[key] = fresh
                self.results[item].update(status="accepted", **saved)
            else:
                self.results[item]["status"] = "rejected"
            del self.pending[id]
            return self.status()

    def _dispatch(self, listener, peer, path, auth, body):
        with self.lock:
            denied = 401, {"error": "unauthorized"}
            if not self._active() or listener is not self.server:
                return denied
            now = monotonic()
            while self.requests and self.requests[0] <= now - 10:
                self.requests.popleft()
            if len(self.requests) >= 40:
                return 429, {"error": "slow_down"}
            self.requests.append(now)
            if path == "/pair":
                code = body.get("code")
                if (not self.code or set(body) != {"code"} or not isinstance(code, str)
                        or not compare_digest(self.code, code)):
                    return denied
                reply = self._pull()
                self.peer, self.token, self.code = peer, token_urlsafe(32), None
                self.timer.cancel()
                self._expire_after(SESSION_SECONDS)
                return 200, {**reply, "token": self.token, "expires_in": SESSION_SECONDS}
            if (not self.token or self.peer != peer or not auth
                    or not compare_digest(auth, "Bearer " + self.token)):
                return denied
            if path == "/pull" and not body:
                return 200, self._pull()
            if path == "/submit":
                return self._submit(body)
            return 400, {"error": "invalid"}

    def _pull(self):
        current = self._current()
        # Do not implicitly share a change made by another process after selection.
        return {"profile_id": self.owner, "allow_new": self.allow_new,
                "expires_in": self._remaining(),
                "memories": [row for key, row in self.shared.items() if current.get(key) == row],
                "results": [dict(result) for result in self.results.values()]}

    def _submit(self, body):
        item = body.pop("client_id", uuid4().hex)
        if not isinstance(item, str) or not _ID.fullmatch(item):
            raise ValueError
        digest = sha256(json.dumps(body, sort_keys=True).encode()).digest()
        conflict = 409, {"error": "conflict"}
        if item in self.receipts:
            if self.receipts[item] != digest:
                return conflict
            return 200, dict(self.results[item])
        if len(self.results) >= 100 or len(self.pending) >= 20:
            return 429, {"error": "too_many"}
        note = _text(body.get("note"), 320)
        current = self._current()
        if set(body) == {"memory_id", "revision", "note"}:
            key, rev = body["memory_id"], body["revision"]
            if not isinstance(key, str) or type(rev) is not int:
                raise ValueError
            if key not in self.shared or current.get(key) != self.shared[key] or rev != self.shared[key]["revision"]:
                return conflict
            title = self.shared[key]["title"]
        elif set(body) == {"title", "note"} and self.allow_new:
            key, rev = None, 0
            title = _text(body["title"], 64)
            if _has_title(self.settings, title):
                return conflict
        else:
            raise ValueError
        if any(_normalized(p["title"]) == _normalized(title) for _, p in self.pending.values()):
            return conflict
        row = {"id": item, "memory_id": key, "revision": rev}
        self.receipts[item] = digest
        self.results[item] = {**row, "status": "pending"}
        # Never let the phone choose the approval handle used on the computer.
        review = uuid4().hex
        self.pending[review] = (item, {**row, "id": review, "title": title, "note": note})
        return 200, dict(self.results[item])
