"""Build the offline MCP payload using the same Git allowlist as runtime releases.

Run on macOS before packaging. Only a locally signed test build may be re-sealed.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / 'spinal-cord/runtime'))
from runtime_release import archive_commit

VERSION = '3.12.13'


def run(*args, **kw):
    subprocess.run(args, check=True, **kw)


def ignore(directory, names):
    omit = {'__pycache__', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'venv',
            'config-3.12-darwin', 'site-packages', 'tests', '.lock', 'bin', 'test'}
    return [name for name in names if name in omit or
            name.startswith('_tkinter.') or name.endswith(('.pyc', '.pyo', '.a'))]


def prepare(output, revision):
    output.mkdir()
    with TemporaryDirectory() as temp:
        stage = Path(temp)
        archive_commit(ROOT, revision, stage / 'runtime.tar.gz')
        shutil.copytree(stage / 'validation', output / 'source')
        # Kept outside the MCP tool registry. Only the local app supplies typed
        # requests over a private pipe to its signed-in-profile helper.
        shutil.copy2(HERE / 'ink_signer.py', output / 'source/spinal-cord/runtime/ink_signer.py')
        for arch in ('aarch64', 'x86_64'):
            tag = f'cpython-{VERSION}-macos-{arch}-none'
            run('uv', 'python', 'install', '-i', stage / 'py', '--no-bin', tag)
            python = stage / 'py' / tag
            dest = output / arch
            (dest / 'bin').mkdir(parents=True)
            shutil.copy2(python / 'bin/python3.12', dest / 'bin/python3.12')
            stdlib = dest / 'lib/python3.12'
            shutil.copytree(python / 'lib/python3.12', stdlib, ignore=ignore)
            wheels = stage / arch
            run('uv', 'pip', 'install', '--only-binary', ':all:', '--python-version', '3.12',
                '--python-platform', arch + '-apple-darwin', '--target', wheels,
                '-r', HERE / 'service-requirements.txt', env={**os.environ, 'MACOSX_DEPLOYMENT_TARGET': '12.0'})
            shutil.copytree(wheels, stdlib / 'site-packages', ignore=ignore)
            if not list((stdlib / 'site-packages').glob('cryptography-*.dist-info')):
                raise ValueError('Missing cryptography wheel')
            # No system site directories or pip. Exercise both distributions.
            run(dest / 'bin/python3.12', '-IB', '-c',
                'import numpy, mcp, PIL, serial, cryptography, uvicorn, jsonschema')
    if any(p.is_symlink() for p in output.rglob('*')):
        raise ValueError('Runtime must not contain links to the build machine')


def embed(app, payload):
    dest = app / 'Contents/Resources/SpinalRuntime'
    info = subprocess.check_output(['codesign', '-dv', app], stderr=subprocess.STDOUT)
    if b'Signature=adhoc' not in info or dest.exists() or not all(
            (payload / 'source/spinal-cord/runtime' / name).is_file()
            for name in ('desktop_service.py', 'ee05_ink.py', 'ink_signer.py')):
        raise ValueError('Use a clean ad-hoc macOS build and a complete runtime')
    run('codesign', '--verify', '--strict', '--deep', '--all-architectures', app)
    shutil.copytree(payload, dest)
    run('codesign', '--force', '--sign', '-', '--timestamp=none', app)
    run('codesign', '--verify', '--strict', '--deep', '--all-architectures', app)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--revision', default='HEAD')
    parser.add_argument('--embed', type=Path, metavar='APP')
    args = parser.parse_args()
    if args.embed:
        embed(args.embed, args.directory)
    else:
        prepare(args.directory, args.revision)
