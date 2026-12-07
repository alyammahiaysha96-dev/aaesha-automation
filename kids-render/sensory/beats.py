"""Music loading + beat analysis for kids-render (numpy/scipy only, no librosa: light enough for the 4 GB VPS).
load_playlist(paths, T): decode tracks with ffmpeg, chain them with 1.5 s crossfades until T seconds, fade out -> float32 stereo @44.1k
analyze(audio): {'tempo', 'beats' [s], 'downbeats' [s], 'accents' [s], 'energy' (10 Hz envelope 0..1)}
Method: spectral-flux onset envelope (hop 512) -> tempo by autocorrelation (70-170 BPM, toddler-friendly prior ~110)
-> dynamic-programming beat tracking (Ellis 2007) -> downbeat phase = the beat-in-4 with most onset energy -> accents = onset peaks
well above the local mean."""
import os, subprocess, numpy as np
SR = 44100; HOP = 512
FF = os.environ.get('FFMPEG', 'ffmpeg')
def decode(path):
    p = subprocess.run([FF, '-v', 'error', '-threads', '2', '-i', path, '-f', 's16le', '-ac', '2', '-ar', str(SR), '-'], capture_output=True, check=True)
    return (np.frombuffer(p.stdout, '<i2').reshape(-1, 2).astype(np.float32) / 32768.0)
def load_playlist(paths, T, xfade=1.5, fade_out=3.0, fade_in=0.05):
    n = int(T * SR); out = np.zeros((0, 2), np.float32); k = 0; xf = int(xfade * SR); order = list(paths)
    if not order: raise ValueError('no music')
    while len(out) < n:
        a = decode(order[k % len(order)]); k += 1
        if len(out) == 0: out = a; continue
        r = np.linspace(0, 1, xf, dtype=np.float32)[:, None]
        out = np.concatenate([out[:-xf], out[-xf:] * (1 - r) + a[:xf] * r, a[xf:]])
        if k > 50: break
    out = out[:n]; t = np.arange(len(out)) / SR
    env = np.minimum(1, np.minimum(t / max(0.01, fade_in), (T - t) / fade_out)).astype(np.float32)[:, None]
    out = out * env; pk = float(np.max(np.abs(out))) or 1.0
    return out / pk * 0.89
def onset_env(mono):
    w = np.hanning(2048).astype(np.float32); nfr = 1 + (len(mono) - 2048) // HOP
    idx = np.arange(2048)[None, :] + HOP * np.arange(nfr)[:, None]
    flux = np.zeros(nfr, np.float32); prev = None; rms = np.zeros(nfr, np.float32)
    for s in range(0, nfr, 2000):                                  # chunked to keep memory small
        fr = mono[idx[s:s + 2000]] * w
        mag = np.log1p(30 * np.abs(np.fft.rfft(fr, axis=1)))
        rms[s:s + 2000] = np.sqrt(np.mean(fr ** 2, axis=1))
        d = np.diff(np.vstack([prev[None] if prev is not None else mag[:1], mag]), axis=0)
        flux[s:s + 2000] = np.maximum(d, 0).sum(1); prev = mag[-1]
    flux -= np.convolve(flux, np.ones(16) / 16, 'same'); flux = np.maximum(flux, 0)
    return flux / (flux.max() or 1), rms
def analyze(audio):
    mono = audio.mean(1) if audio.ndim == 2 else audio
    oe, rms = onset_env(mono); fps = SR / HOP
    # tempo: autocorrelation with a log-gaussian prior around 110 BPM
    ac = np.correlate(oe, oe, 'full')[len(oe) - 1:]; lags = np.arange(len(ac))
    bpm = 60 * fps / np.maximum(lags, 1); ok = (bpm > 70) & (bpm < 170)
    score = ac * np.exp(-0.5 * (np.log2(bpm / 110.0) / 0.9) ** 2) * ok
    period = int(lags[np.argmax(score)]); tempo = 60 * fps / period
    # DP beat tracking
    n = len(oe); D = oe.copy().astype(np.float64); back = np.full(n, -1)
    lo, hi = int(period * 0.5), int(period * 2)
    pen = lambda d: -100.0 * (np.log(d / period) ** 2)
    for i in range(lo, n):
        ds = np.arange(lo, min(hi, i) + 1); prev = i - ds
        c = D[prev] + pen(ds); j = int(np.argmax(c)); D[i] = oe[i] + c[j]; back[i] = prev[j]
    i = int(np.argmax(D[-period:]) + n - period); bt = []
    while i >= 0: bt.append(i); i = back[i]
    bt = np.array(bt[::-1]); beats = bt / fps
    # downbeat phase: the beat-in-4 with the most onset strength
    st = np.array([oe[bt[p::4]].sum() for p in range(4)]); ph = int(np.argmax(st)); down = beats[ph::4]
    # accents: strong onset peaks (> mean + 2 std locally), at least 0.25 s apart
    pk = (oe[1:-1] > oe[:-2]) & (oe[1:-1] >= oe[2:]); cand = np.nonzero(pk)[0] + 1
    loc = np.convolve(oe, np.ones(int(fps * 4)) / int(fps * 4), 'same'); sd = np.sqrt(np.convolve((oe - loc) ** 2, np.ones(int(fps * 4)) / int(fps * 4), 'same'))
    cand = [c for c in cand if oe[c] > loc[c] + 2.2 * sd[c] and oe[c] > 0.25]; acc = []
    for c in cand:
        if not acc or (c - acc[-1]) / fps > 0.25: acc.append(c)
    # energy: 10 Hz smoothed rms, robust-normalised 0..1
    e = np.interp(np.arange(0, len(mono) / SR, 0.1), np.arange(len(rms)) / fps, rms)
    e = np.convolve(e, np.ones(15) / 15, 'same'); lo_, hi_ = np.percentile(e, 5), np.percentile(e, 95)
    e = np.clip((e - lo_) / max(1e-6, hi_ - lo_), 0, 1)
    return {'tempo': float(tempo), 'beats': beats.tolist(), 'downbeat_phase': ph, 'downbeats': down.tolist(), 'accents': (np.array(acc) / fps).tolist(), 'energy': e.tolist()}
if __name__ == '__main__':
    import sys, json, time
    t0 = time.time(); a = load_playlist(sys.argv[1:], 60); r = analyze(a)
    print(json.dumps({k: (v if not isinstance(v, list) else v[:12]) for k, v in r.items() if k != 'energy'}), 'n_beats', len(r['beats']), 'n_acc', len(r['accents']), round(time.time() - t0, 1), 's')
