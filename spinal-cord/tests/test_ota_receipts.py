import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase

from starlette.testclient import TestClient
from check_upgrade import open_mcp
from mcp_bus import create_app
from ota_receipts import read_receipt
from server import Registry


class ReceiptTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = self.root / 'roles.json'
        self.log = self.root / 'device-status.jsonl'
        self.mac = '123456789abc'
        self.start = int(time.time()) - 10
        self.settings.with_name('ota-receipts.json').write_text(json.dumps({
            'ee05': {'mac': self.mac, 'directory': str(self.root)}}))

    def add(self, stage, build='a' * 64, **extra):
        event = dict(mac=self.mac, build=build, slot=16, at=self.start, stage=stage)
        event.update(extra)
        with self.log.open('a') as file:
            file.write(json.dumps(event) + '\n')

    def read(self, since=0):
        return read_receipt(self.settings, 'ee05', 'b' * 64, since)

    def test_mcp_profile_and_target(self):
        self.add('staged')
        self.assertEqual(self.read()['status'], 'awaiting_restart')
        self.add('booted')
        self.assertEqual(self.read()['status'], 'other_build')
        self.add('booted', 'b' * 64, slot=17)
        self.assertEqual(self.read()['status'], 'matching_build')
        self.add('failed', mac='000000000000')
        with self.log.open('ab') as stream:
            stream.write(b'{"unfinished"')
        with TestClient(create_app(Registry(self.settings), 8767), base_url='http://127.0.0.1:8767') as client:
            _, rpc = open_mcp(client)
            result, _ = rpc('tools/call', {'name': 'get_cloud_ota_receipt', 'arguments': {
                'device': 'ee05', 'expected_build': 'b' * 64, 'since': self.start}})
            report = result.get('structuredContent') or json.loads(result['content'][0]['text'])
            self.assertEqual(report['status'], 'confirmed')
            self.assertNotIn('mac', report)
        self.assertEqual(self.read(self.start + 1)['status'], 'awaiting_report')
        self.assertEqual(read_receipt(self.root / 'other/roles.json', 'ee05')['status'], 'source_unavailable')
        self.assertEqual(read_receipt(self.settings, '../ee05')['status'], 'source_unavailable')

    def test_trial_requires_a_later_boot_receipt(self):
        self.add('downloading', received=100, total=100)
        self.add('staged')
        self.add('trial', 'b' * 64, slot=17)
        self.assertEqual(self.read(self.start)['status'], 'trial')
        self.add('booted', 'b' * 64, slot=17)
        receipt = self.read(self.start)
        self.assertEqual(receipt['status'], 'confirmed')
        self.assertEqual(receipt['progress']['received'], 100)
        self.add('trial')
        self.assertEqual(self.read(self.start)['status'], 'other_build')
        self.add('rolled_back')
        self.assertEqual(self.read(self.start)['status'], 'rolled_back')

    def test_stale_trial(self):
        self.add('trial', 'b' * 64, at=self.start - 100)
        self.assertEqual(self.read()['status'], 'awaiting_report')

    def test_delta_and_timeout(self):
        self.add('delta_downloading', received=25, total=50, at=self.start - 100)
        self.assertEqual(self.read()['status'], 'awaiting_report')
        self.assertEqual(self.read()['progress']['percent'], 50)
        self.add('delta_fallback')
        self.assertEqual(self.read()['progress'], {'fallback': True})
        self.add('downloading')
        self.assertNotIn('received', self.read()['progress'])
        self.assertTrue(self.read()['progress']['fallback'])
        self.add('downloading', received=10, total=100)
        self.assertTrue(self.read()['progress']['fallback'])
        self.assertEqual(self.read()['progress']['transfer'], 'full')
        self.add('verifying', received=100, total=100, read_ms=32, write_ms=13,
                 hash_ms=5, report_ms=1, elapsed_ms=51)
        self.assertEqual(self.read()['status'], 'verifying')
        self.add('staged')
        self.add('rolled_back')
        self.assertEqual(self.read()['status'], 'rolled_back')
        self.assertEqual(self.read()['progress']['timing']['read_ms'], 32)

    def test_boot_after_wifi_loss_does_not_inherit_progress(self):
        self.add('downloading', received=50, total=100)
        self.add('booted')
        self.assertNotIn('progress', self.read())

    def test_no_reuse_of_previous_progress(self):
        self.add('downloading', received=10, total=20)
        self.add('failed')
        self.add('downloading')
        self.assertNotIn('received', self.read()['progress'])
        with self.assertRaises(ValueError):
            read_receipt(self.settings, 'ee05', '0.5.34')
