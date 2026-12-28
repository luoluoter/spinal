"""End-to-end MCP → HTTPS relay with ephemeral credentials, without hardware."""
import json
import os
from pathlib import Path
import socketserver
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from starlette.testclient import TestClient
from check_upgrade import open_mcp
from gateway_client import request
from mcp_bus import create_app
from server import Registry

TOOLS = Path(__file__).resolve().parents[2] / 'ganglions/cloud'
with patch.object(sys, 'path', [str(TOOLS), *sys.path]):
    import watcher_signer
    from relay_access import RelayAccess, fingerprint


class RelayTest(TestCase):
    def test_restart_rotation_and_scope(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / 'access.db'
            roles = {'watcher': 'a'*32, 'watcher-usb': 'b'*32, 'ee05': 'c'*32}
            access = RelayAccess(db, roles)
            with self.assertRaises(ValueError):
                access.revoke('watcher', fingerprint(roles['ee05']))
            access.revoke('watcher', fingerprint(roles['watcher']))
            access = RelayAccess(db, roles)
            self.assertFalse(access.allowed(roles['watcher']))
            self.assertTrue(access.allowed(roles['ee05']))
            self.assertTrue(access.allowed(roles['watcher-usb']))
            rotated = RelayAccess(db, dict(roles, watcher='d'*32))
            self.assertTrue(rotated.allowed('d'*32))
            self.assertFalse(rotated.allowed(roles['watcher']))
            self.assertNotIn(roles['watcher'], str(rotated.status()))
            db.unlink()
            self.assertFalse(rotated.allowed('d'*32))

    def test_operator_revocation(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            mac, secret, operator = '123456789abc', 's'*32, 'o'*32
            (root / 'device-ota-token').write_text(secret)
            image = root / 'test.bin'
            image.write_bytes(b'\xe9' + bytes(79) + b'body_sensecap_watcher' + bytes(256))
            cert, key = root / 'cert.pem', root / 'key.pem'
            config = root / 'tls.cnf'
            config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\n[dn]\n[ext]\n'
                              'subjectAltName=IP:127.0.0.1\nbasicConstraints=CA:TRUE\n')
            subprocess.run(['openssl', 'req', '-new', '-x509', '-nodes', '-newkey', 'rsa:2048',
                            '-days', '1', '-config', str(config), '-subj', '/CN=localhost',
                            '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)

            def probe(server):
                thread = Thread(target=socketserver.BaseServer.serve_forever, args=(server, 0.02))
                thread.start()
                try:
                    source = dict(base_url='https://127.0.0.1:' + str(server.server_port),
                                  cert=str(cert), token=operator)
                    (root / 'adapter-sources.json').write_text(json.dumps({'remote': source}))
                    def post(path, data):
                        with request(dict(source, token=secret), path, data=json.dumps(data).encode()) as r:
                            return r.read()
                    poll = dict(mac=mac, version='0.3.26', state=0, percent=0)
                    self.assertEqual(post('v1/watcher/ota/ganglion', poll), b'')
                    cmd = dict(capability='firmware.check@1', request_id='pending', arguments={})
                    with request(source, 'v1/invoke', data=json.dumps(cmd).encode()) as r:
                        self.assertEqual(json.load(r)['output']['stage'], 'queued')
                    with TestClient(create_app(Registry(root / 'roles.json'), 8767),
                                    base_url='http://127.0.0.1:8767') as client:
                        _, rpc = open_mcp(client)
                        def access(**kwargs):
                            result, _ = rpc('tools/call', dict(name='cloud_organ_access',
                                            arguments=dict(organ_id='remote', **kwargs)))
                            return result.get('structuredContent') or json.loads(result['content'][0]['text'])
                        grant = access()['grant']
                        self.assertEqual(access(revoke_expected=dict(grant, hardware_id='bad'))['status'],
                                         'grant_changed')
                        self.assertEqual(access(revoke_expected=grant)['status'], 'revoked')
                        self.assertEqual(access()['status'], 'authorization_required')
                    with self.assertRaises(HTTPError) as error:
                        request(source, 'v1/describe')
                    self.assertEqual(error.exception.code, 401)
                    error.exception.close()
                    self.assertEqual(post('v1/watcher/ota/ganglion', poll), b'')
                    self.assertEqual(post('v1/watcher/ota/status',
                                          dict(stage='booted', slot=16, mac=mac, build='b'*64)), b'')
                finally:
                    server.shutdown()
                    thread.join()

            env = dict(WATCHER_SIGNER_TOKEN='x'*32, WATCHER_OTA_DIR=directory,
                       WATCHER_GANGLION_TOKEN=operator, BODY_RELAY_ACCESS_DB=str(root / 'auth.db'))
            args = ['server', '--mac', mac, '--image', str(image), '--key', 'unused', '--port', '0',
                    '--tls-key', str(key), '--tls-cert', str(cert)]
            with patch.dict(os.environ, env), patch('sys.argv', args), \
                    patch.object(watcher_signer.ThreadingHTTPServer, 'serve_forever', probe):
                watcher_signer.main()
