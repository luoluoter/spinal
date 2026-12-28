"""ear 管线基准 — 不碰设备,合成语音测整条脑侧链路。

量三样:VAD CPU 占用 / 每句 STT 延迟与实时率 / 整体可持续性。
用法: python3 bench.py(依赖 macOS say + faster-whisper)
2026-11-25 实测: VAD 0.04% 实时;STT 1.8~6.0x 实时(14.8s 语音总转写 5.0s);
内存峰值 ~750MB;中文输出偶为繁体(base 固有),治法=opencc 后处理或交脑层归一。
"""

from pathlib import Path
import subprocess
import sys
import time
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk" / "py"))

from segmenter import Segmenter  # noqa: E402


def synth(sentences, silence_s=0.8):
    """macOS say 逐句渲染 16k,句间停顿。返回 (整条流 bytes, [(句起点样本,终点样本)])。"""
    pieces = []
    marks = []
    pos = 0
    sil = bytes(640 * int(silence_s * 50))
    for i, s in enumerate(sentences):
        f = f"/tmp/ear_bench_{i}.wav"
        subprocess.run(["say", "-o", f, "--data-format=LEI16@16000", s], check=True)
        with wave.open(f, "rb") as w:
            p = w.readframes(w.getnframes())
        marks.append((pos, pos + len(p)))
        pieces.append(p)
        pos += len(p)
        pieces.append(sil)
        pos += len(sil)
    return b"".join(pieces), marks


def main():
    SENTS = [
        "你好,我是身体的耳朵。",
        "今天天气怎么样?",
        "帮我记一下这件事。",
        "把灯光调暗一点。",
        "repeat after me: hello world",
        "这是一段比较长的测试语句,用来验证转写延迟随音频时长增长的情况。",
        "好的,完成了。",
    ]
    stream, marks = synth(SENTS)
    total_s = len(stream) / 2 / 16000
    print(f"流: {total_s:.1f}s 音频, {len(stream) / 1024:.0f}KB, {len(SENTS)} 句")

    seg = Segmenter(speech_threshold=2000)
    chunks = [stream[i:i + 640] for i in range(0, len(stream), 640)]
    t0 = time.process_time()
    segs = []
    for c in chunks:
        segs += seg.feed(c)
    vad_cpu = time.process_time() - t0
    print(f"VAD: {len(chunks)} 块, CPU {vad_cpu * 1000:.1f}ms "
          f"({vad_cpu / total_s * 100:.2f}% 实时), 切出 {len(segs)} 段")

    from stt import EarSTT  # noqa: E402

    print("加载模型…")
    stt = EarSTT(model_size="base", language=None)
    lat = []
    t_all = time.time()
    for (s0, s1), sent in zip(marks, SENTS):
        pcm = stream[s0:s1]
        t = time.time()
        text = stt.transcribe_pcm(pcm)
        dt = time.time() - t
        lat.append(dt)
        dur = len(pcm) / 32000
        print(f"  {dur:4.1f}s 音频 → {dt:4.2f}s 转写 (x{dur / dt:.1f} 实时) {text[:36]}")
    import resource

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(f"STT 总耗时 {sum(lat):.1f}s / 音频 {sum(s1 - s0 for s0, s1 in marks) / 32000:.1f}s")
    print(f"内存峰值: {rss:.0f} MB(macOS ru_maxrss 单位可能有出入,量级参考)")


if __name__ == "__main__":
    main()
