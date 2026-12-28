"""Generate the three short Watcher error barks, mono 16 kHz signed PCM."""
from argparse import ArgumentParser
from math import exp, sin, tau
from pathlib import Path
from random import Random
from struct import pack

RATE = 16000


def bark(duration, pitch, noise):
    """A raspy voiced pulse with a quick pitch rise and a falling tail."""
    phase = 0.0
    count = round(RATE * duration)
    samples = []
    for i in range(count):
        t = i / RATE
        u = i / count
        rise = 1 - exp(-t * 100)
        hz = pitch * (0.72 + 0.55 * rise - 0.65 * u)
        phase += tau * hz / RATE * (1 + 0.085 * noise.uniform(-1, 1))
        mouth = (sin(phase) + 0.76 * sin(2 * phase) + 0.52 * sin(3 * phase)
                 + 0.24 * sin(5 * phase) + 0.11 * sin(7 * phase))
        breath = (0.24 + 0.8 * exp(-t * 58)) * noise.uniform(-1, 1)
        envelope = rise * (1 - u) ** 1.6 * (0.88 + 0.12 * sin(phase * 0.51))
        samples.append(envelope * (mouth + breath))
    return samples


def render():
    noise = Random(42)
    wave = [0.0] * RATE
    for start, duration, pitch, gain in ((0.02, 0.25, 395, 1), (0.30, 0.24, 437, 0.92),
                                         (0.62, 0.34, 353, 0.95)):
        for i, sample in enumerate(bark(duration, pitch, noise), round(start * RATE)):
            wave[i] = sample * gain
    scale = 9300 / max(map(abs, wave))
    return pack(f'<{len(wave)}h', *(round(v * scale) for v in wave))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = Path(__file__).parent / 'assets/watcher_bark.pcm'
    if args.check:
        if target.read_bytes() != render():
            parser.error("Regenerate watcher_bark.pcm with make_watcher_bark.py")
    else:
        target.write_bytes(render())
