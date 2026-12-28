"""Temporary signed bundles for the actual C slot and compiled Kotlin transport."""
import base64
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import app_publish as ap
from app_library import SUPPORTED, once_message, trust_fields, trust_message

d = Path(sys.argv[1])
elf = bytearray(1800)
elf[:6] = bytes.fromhex('7f454c460101')
elf[18] = 94
(d / 'calendar.elf').write_bytes(elf)
output = []


def array(name, value):
    output.append(f'static unsigned char {name}[]={{' + ','.join(map(str, value)) + '};')


def package(kind, app, key, release):
    return ap.publish(SimpleNamespace(id='owner-test', kind=kind, app=app, key=key,
                                      elf=d/'calendar.elf', name='我的月历', description='个人签名测试',
                                      firmware='0.5.36', release=release))


admin, owner, guest = [ap.personal_key(d / name) for name in ('admin', 'owner', 'guest')]
array('admin_key', subprocess.check_output(['openssl', 'pkey', '-in', str(admin), '-pubout', '-outform', 'DER']))
for n, key in enumerate((owner, guest), 1):
    b = package('ee05', 'calendar', key, 2026121200+n)
    (d/f'test{n}.spinalapp').write_text(json.dumps(b))
    for k in ('elf', 'publisher', 'manifest'):
        array(k + str(n), base64.b64decode(b[k]))
    if n == 1:
        public = b['publisher']

for action, epoch, generation, key in [('bind', 0, 7, admin), ('unbind', 1, 10, owner)]:
    req = dict(hardware_id='000000000000', boot_id=42, generation=generation,
               publisher_epoch=epoch, action=action, publisher=public)
    fields = trust_fields(req)
    array(action + '_data', fields + ap.sign(key, trust_message(req, fields)))

cases = []
for kind in ('watcher', 'xiao-cam', 'sticky', 'lcd147'):
    for app, slot in SUPPORTED[kind].items():
        own = package(kind, app, owner, 1)
        other = package(kind, app, guest, 2)
        req = dict(hardware_id='000000000000', boot_id=42, generation=9,
                   publisher_epoch=1, bundle=other)
        array(f'own{slot}_{kind.replace("-", "")}', base64.b64decode(own['manifest']))
        name = f'{slot}_{kind.replace("-", "")}'
        array('once' + name, base64.b64decode(other['manifest'])[:40] + ap.sign(owner, once_message(req)))
        cases.append(f'check_board({slot}, own{name}, sizeof own{name}, once{name}, sizeof once{name});')
(d / 'fixtures.h').write_text('\n'.join(output))
(d / 'boards.h').write_text('\n'.join(cases))
s=Path('port/esp32/components/body_elf_slot/body_elf_slot.c').read_text()
s=s[:s.index('#include "body_ota.h"')]+'''#include "host.h"
'''+s[s.index('#define SLOT_NAMESPACE'):]
i=s.index('static bool verify_public_key(')
j=s.index('static void put32',i)
s=s[:i]+'''static bool verify_public_key(const uint8_t *der, const uint8_t *message, size_t len, const uint8_t *sig,size_t size) {
    EVP_PKEY *k=d2i_PUBKEY(NULL,&der,91);
    EVP_MD_CTX *ctx=EVP_MD_CTX_new();
    bool ok=k && (!sig || (EVP_DigestVerifyInit(ctx,NULL,EVP_sha256(),NULL,k)==1 &&
        EVP_DigestVerify(ctx,sig,size,message,len)==1));
    EVP_MD_CTX_free(ctx);EVP_PKEY_free(k);return ok;
}
'''+s[j:]
(d/'host.c').write_text(s+'\n#include "run.h"\n')
