"""Build the existing ESP-IDF projects and sign a phone-installable .spinalapp."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
PROJECTS = {
    "ee05": {
        "calendar": ("ee05-calendar", "ee05_calendar", "EE05_DAILY_LAYOUT=OFF", "月历"),
        "today": ("ee05-calendar", "ee05_calendar", "EE05_DAILY_LAYOUT=ON", "今日大字日历"),
    },
    "lcd147": {
        "spectrum": ("spectrum/board", "lcd_spectrum", None, "声谱"),
        "pointer": ("lcd-pointer/board", "lcd_pointer", "POINTER_GAME_ELF=OFF", "触摸鼠标"),
        "time_stop": ("time-stop/board", "lcd_time_stop", None, "时停"),
    },
}


def target(image, board):
    data = image.read_bytes()
    if (len(data) < 256 or data[:1] != b'\xe9' or data[12:14] != b'\x09\0'
            or data[80:112].rstrip(b'\0') != ('body_xiao_s3_' + board).encode()
            or hashlib.sha256(data[:-32]).digest() != data[-32:]):
        raise ValueError('固件损坏或板型不匹配')
    if board == 'lcd147':
        return data[176:208].hex()
    return data[48:80].rstrip(b'\0').decode('ascii')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('board', choices=PROJECTS)
    parser.add_argument('app')
    parser.add_argument('--image', required=True, type=Path)
    parser.add_argument('--build-dir', required=True, type=Path)
    parser.add_argument('--release', type=int, required=True)
    parser.add_argument('--out', required=True, type=Path)
    identity = parser.add_mutually_exclusive_group(required=True)
    identity.add_argument('--personal', type=Path)
    identity.add_argument('--key', type=Path)
    args = parser.parse_args()
    if args.app not in PROJECTS[args.board] or args.out.exists() or args.out.suffix != '.spinalapp':
        parser.error('请选择兼容应用和新的 .spinalapp 输出路径')
    version = target(args.image, args.board)
    path, project, option, name = PROJECTS[args.board][args.app]
    dest = args.build_dir.resolve() / path.split('/')[0]
    if args.app == 'today':
        dest = dest.with_name('ee05-today')
    cmd = ['idf.py', '-C', ROOT / 'apps' / path, '-B', dest,
           '-D', f'SDKCONFIG={dest}/sdkconfig', '-D', 'IDF_TARGET=esp32s3']
    if option:
        cmd += ['-D', option]
    subprocess.run([*cmd, 'elf'], check=True)
    subprocess.run([sys.executable, ROOT / 'spinal-cord/runtime/app_publish.py', 'publish',
                    '--kind', args.board, '--app', args.app, '--id', args.out.stem, '--name', name,
                    '--description', {'spectrum': '对着麦克风说话，观察频谱随声音变化',
                                      'pointer': '触摸板、空中鼠标和蓝牙触屏',
                                      'time_stop': '按键挑战，在目标时刻停表'}.get(args.app, name),
                    '--release', str(args.release), '--firmware', version,
                    '--elf', dest / (project + '.app.elf'),
                    *(['--key', args.key] if args.key else ['--personal', args.personal]),
                    '--out', args.out], check=True)


if __name__ == '__main__':
    main()
