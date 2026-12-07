"""TTS (edge-tts), original procedural music, SFX and mixing."""
import hashlib, os, subprocess, json, math
import os as _o2
_FF = _o2.environ.get("FFMPEG", "ffmpeg"); _FP = _o2.environ.get("FFPROBE", _FF.replace("ffmpeg", "ffprobe"))
import numpy as np

SR = 48000
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "cache", "tts")
os.makedirs(CACHE, exist_ok=True)
EDGE = os.path.expanduser("~/.local/bin/edge-tts")
if not os.path.exists(EDGE):
    EDGE = "edge-tts"


def tts(text, voice, rate, pitch):
    h = hashlib.md5(f"{voice}|{rate}|{pitch}|{text}".encode()).hexdigest()[:16]
    mp3 = os.path.join(CACHE, h + ".mp3"); wav = os.path.join(CACHE, h + ".wav")
    if not os.path.exists(wav):
        for attempt in range(4):
            r = subprocess.run([EDGE, "--voice", voice, f"--rate={rate}", f"--pitch={pitch}", "--text", text,
                                "--write-media", mp3], capture_output=True)
            if r.returncode == 0 and os.path.getsize(mp3) > 1000: break
        else:
            raise RuntimeError("edge-tts failed: " + r.stderr.decode()[-300:])
        # trim leading/trailing silence a bit, mono 48k
        subprocess.run([_FF, "-y", "-v", "error", "-i", mp3, "-af",
                        "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse",
                        "-ac", "1", "-ar", str(SR), wav], check=True)
    return wav


def load_wav(path):
    raw = subprocess.run([_FF, "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


import functools


@functools.lru_cache(maxsize=None)
def duration(path):
    return len(load_wav(path)) / SR


# ------------------------------------------------------------------ music
NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}


def hz(name, octave):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octave + 1) - 69) / 12)


def pluck(f, dur, amp=0.3, bright=0.5):
    """Soft ukulele/music-box style pluck (additive with decay)."""
    t = np.arange(int(dur * SR)) / SR
    env = np.exp(-t * 5.5) * (1 - np.exp(-t * 400))
    s = (np.sin(2 * np.pi * f * t) + bright * 0.35 * np.sin(4 * np.pi * f * t) * np.exp(-t * 4)
         + bright * 0.12 * np.sin(6 * np.pi * f * t) * np.exp(-t * 9))
    return (amp * env * s).astype(np.float32)


def bell(f, dur, amp=0.25):
    t = np.arange(int(dur * SR)) / SR
    env = np.exp(-t * 3.0) * (1 - np.exp(-t * 600))
    s = np.sin(2 * np.pi * f * t) + 0.4 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t * 6) + 0.2 * np.sin(2 * np.pi * f * 5.4 * t) * np.exp(-t * 10)
    return (amp * env * s).astype(np.float32)


def pad(freqs, dur, amp=0.05):
    t = np.arange(int(dur * SR)) / SR
    a = np.minimum(1, t / 0.6) * np.minimum(1, (dur - t) / 0.6)
    s = sum(np.sin(2 * np.pi * f * t + i) + 0.3 * np.sin(2 * np.pi * f * 2.001 * t) for i, f in enumerate(freqs))
    return (amp * a * s / len(freqs)).astype(np.float32)


def add(buf, sig, at):
    i = int(at * SR)
    if i >= len(buf): return
    n = min(len(sig), len(buf) - i)
    buf[i:i + n] += sig[:n]


def music(total, bpm=96, seed=3):
    """Original gentle, happy loop: I–V–vi–IV in C with arpeggio, pad, bass, melody."""
    rng = np.random.default_rng(seed)
    beat = 60 / bpm; bar = 4 * beat
    L = np.zeros(int((total + 3) * SR), np.float32); R = np.zeros_like(L)
    prog = [("C", ["C", "E", "G"]), ("G", ["G", "B", "D"]), ("A", ["A", "C", "E"]), ("F", ["F", "A", "C"]),
            ("C", ["C", "E", "G"]), ("F", ["F", "A", "C"]), ("G", ["G", "B", "D"]), ("C", ["C", "E", "G"])]
    pent = [("C", 5), ("D", 5), ("E", 5), ("G", 5), ("A", 5), ("C", 6), ("D", 6)]
    # two melodic motifs (A, B) reused in AABA form
    motifs = []
    for _ in range(2):
        m = []
        for b in range(8):
            notes = [(int(rng.integers(0, 4)) * 2, int(rng.integers(0, len(pent)))) for _ in range(int(rng.integers(1, 3)))]
            m.append(notes)
        motifs.append(m)
    form = [0, 0, 1, 0]
    nbars = int(total / bar) + 2
    arp_patterns = [[0, 1, 2, 1, 0, 1, 2, 1], [0, 2, 1, 2, 0, 2, 1, 2]]
    for b in range(nbars):
        t0 = b * bar
        root, ch = prog[b % len(prog)]
        section = (b // 8) % 4
        pat = arp_patterns[(b // 16) % 2]
        for k in range(8):
            n = ch[pat[k]]
            oc = 4 if n in ("C", "D", "E") or k % 4 else 4
            s = pluck(hz(n, oc), beat * 2, amp=0.10 if k % 2 == 0 else 0.07, bright=0.6)
            pan = 0.35 + 0.3 * (k % 2)
            add(L, s * (1 - pan), t0 + k * beat / 2); add(R, s * pan, t0 + k * beat / 2)
        bs = pluck(hz(root, 2), bar * 0.9, amp=0.16, bright=0.1)
        add(L, bs, t0); add(R, bs, t0)
        add(L, pluck(hz(root, 2), beat * 1.5, amp=0.10, bright=0.1), t0 + 2 * beat); add(R, pluck(hz(root, 2), beat * 1.5, amp=0.10, bright=0.1), t0 + 2 * beat)
        p = pad([hz(n, 4) for n in ch], bar + 0.4, amp=0.045)
        add(L, p, t0); add(R, p, t0)
        if b >= 4:  # melody enters after intro bars
            mot = motifs[form[section]][b % 8]
            for (pos, idx) in mot:
                n, o = pent[idx]
                s = bell(hz(n, o), beat * 3, amp=0.07)
                add(L, s * 0.55, t0 + pos * beat / 2); add(R, s * 0.45, t0 + pos * beat / 2)
        # soft shaker on off-beats
        for k in range(4):
            nz = rng.standard_normal(int(0.05 * SR)).astype(np.float32)
            nz = np.diff(nz, prepend=0) * np.exp(-np.arange(len(nz)) / SR * 70) * 0.012
            add(L, nz, t0 + k * beat + beat / 2); add(R, nz, t0 + k * beat + beat / 2)
    st = np.stack([L, R], 1)[: int(total * SR)]
    fade = int(2.5 * SR)
    st[-fade:] *= np.linspace(1, 0, fade)[:, None]
    st[: int(0.3 * SR)] *= np.linspace(0, 1, int(0.3 * SR))[:, None]
    return st


def chime(amp=0.25):
    out = np.zeros(int(2.0 * SR), np.float32)
    for i, (n, o) in enumerate([("C", 6), ("E", 6), ("G", 6), ("C", 7)]):
        s = bell(hz(n, o), 1.6, amp)
        out[int(i * 0.08 * SR):int(i * 0.08 * SR) + len(s)] += s[: len(out) - int(i * 0.08 * SR)]
    return out


def pop(amp=0.25):
    t = np.arange(int(0.12 * SR)) / SR
    f = 900 * np.exp(-t * 20) + 300
    return (amp * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 35)).astype(np.float32)


def mixdown(total, voice_events, sfx_events, out_wav, music_gain=0.32, duck=0.45, seed=3):
    """voice_events: [(t, wav_path)], sfx_events: [(t, np.array)]."""
    n = int(total * SR)
    v = np.zeros(n, np.float32); act = np.zeros(n, np.float32)
    for t, p in voice_events:
        w = load_wav(p); i = int(t * SR); m = min(len(w), n - i)
        if m <= 0: continue
        v[i:i + m] += w[:m]; act[i:i + m] = 1
    # smooth duck envelope (attack 0.15s, release 0.5s)
    k = int(0.35 * SR)
    ker = np.ones(k, np.float32) / k
    env = np.convolve(act, ker, mode="same"); env = np.clip(env * 1.5, 0, 1)
    g = music_gain * (1 - duck * env)
    mus = music(total, seed=seed)
    if len(mus) < n: mus = np.pad(mus, ((0, n - len(mus)), (0, 0)))
    out = mus[:n] * g[:, None]
    # voice: normalise peak, gentle compression-ish soft clip
    if np.abs(v).max() > 0: v = v / np.abs(v).max() * 0.9
    out += np.stack([v, v], 1)
    for t, s in sfx_events:
        i = int(t * SR); m = min(len(s), n - i)
        if m > 0: out[i:i + m] += s[:m, None] * 0.6
    out = np.tanh(out * 1.1) / 1.1
    raw = out.astype(np.float32).tobytes()
    tmp = out_wav + ".raw.wav"
    subprocess.run([_FF, "-y", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", tmp], input=raw, check=True)
    # two-pass loudnorm to -14 LUFS / -1.5 dBTP (YouTube reference)
    r = subprocess.run([_FF, "-v", "info", "-i", tmp, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True)
    js = json.loads(r.stderr[r.stderr.rfind("{"):r.stderr.rfind("}") + 1])
    af = (f"loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={js['input_i']}:measured_TP={js['input_tp']}:"
          f"measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:offset={js['target_offset']}:linear=true")
    subprocess.run([_FF, "-y", "-v", "error", "-i", tmp, "-af", af, "-ar", str(SR), out_wav], check=True)
    os.remove(tmp)
    return out_wav


def loudness(path):
    r = subprocess.run([_FF, "-v", "info", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    tail = r.stderr[r.stderr.rfind("Summary:"):]
    return " ".join(tail.split())
