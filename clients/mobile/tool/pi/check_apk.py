"""Check the installed paths used by PiCli in an assembled arm64 APK."""
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile

from android import names


def check_apk(path):
    with ZipFile(path) as apk:
        for name in {*names.values(), 'libpi_node.so'}:
            with apk.open('lib/arm64-v8a/' + name) as lib:
                header = lib.read(20)
                if header[:6] != b'\x7fELF\x02\x01' or header[18:] != b'\xb7\x00':
                    raise ValueError(f'Invalid arm64 ELF: {name}')
        with ZipFile(BytesIO(apk.read('assets/pi.zip'))) as bundle:
            if not bundle.getinfo('dist/bundle/cli.js').file_size:
                raise ValueError('Empty Pi CLI')
        if not apk.read('assets/licenses/icu.txt').startswith(b'UNICODE LICENSE'):
            raise ValueError('Missing ICU license')
        for entry in apk.namelist():
            if entry.startswith('assets/licenses/') and apk.read(entry).strip() == b'404: Not Found':
                raise ValueError(f'HTTP error packaged as a license: {entry}')


if __name__ == '__main__':
    check_apk(Path(sys.argv[1]))
