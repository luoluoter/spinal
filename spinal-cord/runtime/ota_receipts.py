"""Read authenticated OTA event history from this profile's local relay."""
import json
from pathlib import Path
import re
import time

BUILD = re.compile('[0-9a-f]{64}')
TRANSFER = {'downloading', 'delta_downloading', 'delta_fallback', 'verifying', 'staged', 'trial'}
STAGES = TRANSFER | {'booted', 'woke', 'standby', 'failed', 'rolled_back'}
TIMINGS = ('read_ms', 'write_ms', 'hash_ms', 'report_ms', 'elapsed_ms')


def _events(path, mac):
    # Bound the work even on long-running relays. A truncated first row is ignored.
    with path.open('rb') as stream:
        offset = max(0, stream.seek(0, 2) - 256 * 1024)
        stream.seek(offset)
        if offset:
            stream.readline(4096)
        lines = stream.read(256 * 1024).splitlines(keepends=True)
    for line in lines:
        if not line.endswith(b'\n') or len(line) > 2048:
            continue
        try:
            row = json.loads(line)
            if (row['mac'] == mac and row['stage'] in STAGES and
                    type(row['at']) is int and row['at'] > 0 and
                    row['slot'] in (16, 17) and BUILD.fullmatch(row['build'])):
                yield row
        except (ValueError, KeyError, TypeError, RecursionError):
            continue


def _version(root, build):
    # ESP-IDF esp_app_desc_t. Never read device credentials or return paths.
    for image in (root / 'images').glob('*.bin'):
        if not BUILD.fullmatch(image.stem) or image.is_symlink():
            continue
        try:
            with image.open('rb') as stream:
                header = stream.read(208)
            if header[:1] == b'\xe9' and header[176:208].hex() == build:
                version = header[48:80].split(b'\0', 1)[0].decode('ascii')
                if re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
                    return version
        except (OSError, UnicodeError):
            continue
    return None


def read_receipt(settings, device, expected_build='', since=0):
    if expected_build and not BUILD.fullmatch(expected_build):
        raise ValueError('目标构建须为 64 位小写十六进制 ESP 应用构建标识')
    if since < 0:
        raise ValueError('请使用 Unix 秒时间戳')
    try:
        source = json.loads(settings.with_name('ota-receipts.json').read_text())[device]
        root = Path(source['directory'])
        mac = source['mac']
        if not root.is_absolute() or not re.fullmatch('[0-9a-f]{12}', mac):
            raise ValueError()
        events = [e for e in _events(root / 'device-status.jsonl', mac) if e['at'] >= since]
    except (KeyError, TypeError, ValueError, OSError):
        return {'status': 'source_unavailable'}
    if not events:
        return {'status': 'awaiting_report'}

    latest = events[-1]
    stage = latest['stage']
    age = max(0, int(time.time()) - latest['at'])
    result = dict(device=device, reported_at=latest['at'], age_seconds=age,
                  stage=stage, slot=latest['slot'], build=latest['build'],
                  version=_version(root, latest['build']), status=stage)
    if expected_build:
        result['expected_build'] = expected_build
    if stage in ('booted', 'woke'):
        if expected_build:
            result['status'] = ('other_build' if latest['build'] != expected_build else
                                'confirmed' if since else 'matching_build')
    elif stage == 'trial' and expected_build and latest['build'] != expected_build:
        result['status'] = 'other_build'
    elif stage in TRANSFER:
        result['status'] = 'awaiting_report' if age > 90 else (
            'awaiting_restart' if stage == 'staged' else stage)

    # Only attach metrics from the immediately preceding transfer, never a
    # previous boot or fallback's patch to a full image download.
    progress = {}
    end = len(events) if stage in TRANSFER else len(events) - 1
    if stage in ('booted', 'woke'):
        while end and events[end - 1]['stage'] in ('booted', 'woke') and (
                events[end - 1]['build'], events[end - 1]['slot']) == (latest['build'], latest['slot']):
            end -= 1
    if stage in ('booted', 'woke') and end and events[end - 1]['stage'] == 'trial':
        if (events[end - 1]['build'], events[end - 1]['slot']) != (latest['build'], latest['slot']):
            return result
        end -= 1
    if stage in ('booted', 'woke', 'standby') and (not end or events[end - 1]['stage'] != 'staged'):
        return result
    initial = False
    for row in reversed(events[:end]):
        if row['stage'] not in TRANSFER or (initial and row['stage'] != 'delta_fallback'):
            break
        if row['stage'] == 'delta_fallback':
            progress['fallback'] = True
            break
        if row['stage'] in ('downloading', 'delta_downloading'):
            progress.setdefault('transfer', 'delta' if row['stage'] == 'delta_downloading' else 'full')
            if 'received' not in row and row['stage'] == 'downloading':
                # Initial full-download marker. Look back only for a fallback.
                initial = True
                continue
        received, total = row.get('received'), row.get('total')
        if ('received' not in progress and type(received) is int and type(total) is int
                and 0 <= received <= total and total > 0):
            progress.update(received=received, total=total, percent=100 * received // total)
        if row['stage'] == 'verifying' and all(type(row.get(k)) is int for k in TIMINGS):
            progress['timing'] = {k: row[k] for k in TIMINGS}
    if stage == 'delta_fallback':
        progress = {'fallback': True}
    if progress:
        result['progress'] = progress
    return result
