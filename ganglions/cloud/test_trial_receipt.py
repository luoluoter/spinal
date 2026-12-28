"""Exercise the actual loopback handler with throwaway credentials and no device."""
import http.client
import json
import os
import socketserver
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

import watcher_signer


class TrialReceiptTest(TestCase):
    def test_trial_authentication_and_progress(self):
        def probe(server):
            def post(token, **extra):
                conn = http.client.HTTPConnection(*server.server_address, timeout=3)
                try:
                    body = dict(mac=mac, build='b' * 64, slot=17, stage='trial')
                    body.update(extra)
                    conn.request('POST', '/v1/ee05/ota/status', json.dumps(body),
                                 {'Authorization': 'Bearer ' + token})
                    return conn.getresponse().status
                finally:
                    conn.close()

            thread = Thread(target=serve, args=(server, 0.02))
            thread.start()
            try:
                self.assertEqual(post('bad'), 401)
                self.assertEqual(post(secret, received=1, total=1), 400)
                self.assertEqual(post(secret), 204)
            finally:
                server.shutdown()
                thread.join()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            mac, secret = '123456789abc', 's' * 32
            (root / 'device-ota-token').write_text(secret)
            image = root / 'test.bin'
            image.write_bytes(b'\xe9' + bytes(79) + b'body_sensecap_watcher' + bytes(256))
            env = dict(WATCHER_SIGNER_TOKEN='x' * 32, EE05_OTA_MAC=mac, EE05_OTA_DIR=directory)
            args = ['server', '--mac', mac, '--image', str(image), '--key', 'unused', '--port', '0']
            serve = socketserver.BaseServer.serve_forever
            with patch.dict(os.environ, env, clear=True), patch('sys.argv', args), \
                    patch.object(watcher_signer.ThreadingHTTPServer, 'serve_forever', probe):
                watcher_signer.main()
            row = json.loads((root / 'device-status.jsonl').read_text())
            self.assertEqual(row['stage'], 'trial')
