"""Drive enrollment, guest consent, and release through the actual MCP tools."""
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from starlette.testclient import TestClient
from app_library import AppLibrary, publisher_fingerprint
from app_publish import personal_key, publish
from check_upgrade import open_mcp
from mcp_bus import create_app
from server import Registry


class OwnerTest(TestCase):
    def test_owner_tool(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            settings = root / 'roles.json'
            registry = Registry(settings)
            registry.organs.register('tag', 'sticky', '', '')
            mac = '0123456789ab'
            profile = root / 'private'
            admin = personal_key(root / 'admin')
            settings.with_name('app-owners.json').write_text(json.dumps({
                mac: dict(profile=str(profile), admin_key=str(admin))}))
            elf = root / 'sample.elf'
            elf.write_bytes(bytes.fromhex('7f454c460101') + bytes(12) + b'^' + bytes(100))
            library = AppLibrary(root / 'app-library')
            bundles = {}
            for i, name in enumerate(('mine', 'theirs'), 1):
                key = personal_key(profile if i == 1 else root / 'guest')
                bundle = publish(SimpleNamespace(id=name, kind='sticky', app='wordcards', key=key, elf=elf,
                                                 name=name, description=name, firmware='a'*64, release=i))
                library.import_bundle(bundle)
                bundles[name] = bundle
            trust = dict(owned=False, hardware_id=mac, publisher_epoch=0, publisher_fingerprint=None)
            state = dict(boot_id=33, generation=1, active=0, installed_mask=0, result='applied')
            def board(device, op, expected=None, package=None, manifest=None):
                self.assertEqual(device, 'tag')
                if op == 'trust_status':
                    return dict(trust, action='malformed')
                if op == 'list':
                    return state.copy()
                if op == 'identity':
                    return dict(firmware_sha256='a'*64)
                self.assertEqual(expected, dict(boot_id=33, generation=state['generation']))
                if op == 'trust_update':
                    self.assertIn(package[0], (2, 3))
                    own = package[0] == 2
                    trust.update(owned=own, publisher_epoch=trust['publisher_epoch']+1,
                                 publisher_fingerprint=publisher_fingerprint(bundles['mine']['publisher']) if own else None)
                else:
                    self.assertEqual(op, 'install')
                    self.assertEqual(package, elf.read_bytes())
                    self.assertNotEqual(manifest, base64.b64decode(bundles['theirs']['manifest']))
                    state.update(installed_mask=1)
                state['generation'] += 1
                return state.copy()

            with patch.object(registry, 'sticky_request', board), TestClient(
                    create_app(registry, 8767), base_url='http://127.0.0.1:8767') as client:
                _, rpc = open_mcp(client)
                def call(name='app_owner_action', **args):
                    result, _ = rpc('tools/call', dict(name=name, arguments=dict(organ_id='tag', **args)))
                    return result.get('structuredContent') or json.loads(result['content'][0]['text'])
                def approve(action, item=None):
                    args = dict(action=action, item_id=item)
                    review = call(**args)
                    self.assertEqual(review['action'], action)
                    self.assertEqual(call(**args, reviewed_sha256='old')['status'], 'review_changed')
                    return call(**args, reviewed_sha256=review['reviewed_sha256'])
                self.assertTrue(approve('bind', 'mine')['owned'])
                plan = call('app_library_check', item_id='mine')
                installed = call('app_library_install', item_id='mine', confirmation=plan['confirmation'])
                self.assertEqual(installed['result'], 'applied')
                self.assertEqual(installed['execution']['stage'], 'applied')
                self.assertEqual(installed['execution']['operation'], 'app.install')
                self.assertTrue(approve('once', 'theirs')['owned'])
                self.assertFalse(approve('unbind')['owned'])
                self.assertEqual(trust['publisher_epoch'], 2)
