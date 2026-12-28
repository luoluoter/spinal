"""Assemble the verified arm64 Node distribution and unmodified Pi CLI assets."""
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import tarfile
import zipfile

root = Path(__file__).resolve().parents[2]
cache = root / 'build/pi-cache'
output = root / 'build/pi-runtime'
libs = output / 'jniLibs/arm64-v8a'
assets = output / 'assets'
for folder in [cache, libs, assets / 'licenses']:
    folder.mkdir(parents=True, exist_ok=True)

# Android extracts only lib*.so files. Keep SONAME and DT_NEEDED consistent
# without changing segment offsets, entry points, or any executable code.
names = {'libz.so.1':'libpz.so', 'libcrypto.so.3':'libpcrypto.so',
         'libssl.so.3':'libpssl.so','libicuuc.so.79':'libpicuuc.so',
         'libicui18n.so.79':'libpicui18n.so','libicudata.so.79':'libpicudata.so',
         'libc++_shared.so':'libpicxx.so','libsqlite3.so':'libpsql.so',
         'libcares.so':'libpcare.so'}
system = {'libc.so','libm.so','libdl.so'}

def deb_payload(data):
    """Read the pinned Debian packages without depending on a platform ar or tar."""
    if not data.startswith(b'!<arch>\n'):
        raise ValueError('Invalid Debian archive signature')
    offset = 8
    while offset < len(data):
        header = data[offset:offset + 60]
        size_field = header[48:58].strip()
        if header[58:] != b'`\n' or not size_field.isdigit():
            raise ValueError('Invalid Debian archive member header')
        start = offset + 60
        size = int(size_field)
        end = start + size
        if end > len(data):
            raise ValueError('Truncated Debian archive member')
        if header[:16].rstrip().removesuffix(b'/') == b'data.tar.xz':
            return data[start:end]
        offset = end + size % 2  # ar aligns each member to an even byte offset.
    raise ValueError('Missing data.tar.xz in Debian archive')


def package_elf(data, name):
    data = bytearray(data)
    assert data[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',data,18)[0]==183
    offset = struct.unpack_from('<Q',data,40)[0]
    count = struct.unpack_from('<H',data,60)[0]
    sections = [struct.unpack_from('<IIQQQQIIQQ',data,offset+i*64) for i in range(count)]
    dynamic = next(s for s in sections if s[1]==6)
    strings = sections[dynamic[6]][4]
    for pos in range(dynamic[4], dynamic[4]+dynamic[5],16):
        tag,index=struct.unpack_from('<QQ',data,pos)
        if tag not in (1,14,15,29):
            continue
        start=strings+index
        end=data.index(0,start)
        old=data[start:end].decode()
        if old in system:
            continue
        new='$ORIGIN' if tag in (15,29) else names[old]
        assert len(new)<=end-start
        data[start:end]=new.encode().ljust(end-start,b'\0')
    (libs/name).write_bytes(data)

for filename,(url,digest) in json.loads(Path(__file__).with_name('android.lock.json').read_text()).items():
    path=cache/filename
    if not path.exists():
        subprocess.run(['curl','-fsSL','--retry','2','-o',str(path),url],check=True)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=digest:
        raise ValueError(f'Checksum failed: {filename}')
    if filename=='pi.tgz':
        with tarfile.open(path) as archive, zipfile.ZipFile(assets/'pi.zip','w',zipfile.ZIP_DEFLATED) as dest:
            for member in archive:
                relative=member.name.removeprefix('package/')
                if member.isfile() and (relative=='package.json' or relative.startswith('dist/bundle/')):
                    dest.writestr(zipfile.ZipInfo(relative),archive.extractfile(member).read(),zipfile.ZIP_DEFLATED)
        continue
    with tarfile.open(fileobj=io.BytesIO(deb_payload(data)), mode='r:xz') as archive:
        for item in archive:
            if not item.isfile():
                continue
            short=Path(item.name).name
            if '/share/doc/' in item.name and short in ('LICENSE','copyright'):
                (assets/'licenses'/(filename+'.txt')).write_bytes(archive.extractfile(item).read())
            elif item.name.endswith('/bin/node'):
                package_elf(archive.extractfile(item).read(),'libpi_node.so')
            elif '/usr/lib/' in item.name:
                for soname,packed in names.items():
                    if short==soname or short.startswith(soname+'.'):
                        package_elf(archive.extractfile(item).read(),packed)
for file in [*names.values(),'libpi_node.so']:
    assert (libs/file).is_file(),file
