"""Idris & Sara Short renderer (used by server.py). One vetted bank item -> 1080x1920 Short (-14 LUFS) + cover.
Item: {key, hook, phrase, meaning, source, lines:[[char,text],...], speech:{a:b}, stillUrls:[https,...] (3)}. No AI text: n8n sends only
items from the fixed, source-checked bank. Voices: local Kokoro (free, offline). ffmpeg always -threads 2."""
import os, re, json, subprocess, tempfile, urllib.request, hashlib, shutil
FF = os.environ.get('FFMPEG') or 'ffmpeg'
FP = os.environ.get('FFPROBE') or (FF[:-10] + 'ffprobe.exe' if FF.lower().endswith('ffmpeg.exe') else 'ffprobe')
FONTS = os.environ.get('IR_FONTS') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts')
MODELS = os.environ.get('IR_MODELS') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models')
CACHE = os.environ.get('IR_CACHE') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache')
CHARS = {'idris': ('am_puck', 1.05, 4.0), 'sara': ('af_sky', 1.08, 0.0), 'aya': ('af_sarah', 1.00, 2.0), 'mama': ('af_heart', 0.95, 0.0), 'wowbo': ('am_fenrir', 1.05, 1.0)}
SPEAK = (('Bismillah', 'Bis-mil-lah'), ('bismillah', 'Bis-mil-lah'), ('Allah', 'Allaah'))
NAMES = {'idris': 'Idris', 'sara': 'Sara', 'aya': 'Aya', 'mama': 'Mama', 'wowbo': 'Wowbo'}
COL = {'idris': '&H003C3CE8', 'sara': '&H0000C8FF', 'aya': '&H0055DDFF', 'mama': '&H00D6C319', 'wowbo': '&H00FFB040'}
_K = None; _RB = None
def run(a): subprocess.run([str(x) for x in a], check=True, capture_output=True)
def dur(f): return float(subprocess.check_output([FP, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(f)], text=True).strip())
def has_rubberband():
    global _RB
    if _RB is None:
        try: _RB = ' rubberband ' in subprocess.run([FF, '-hide_banner', '-filters'], capture_output=True, text=True).stdout
        except Exception: _RB = False
    return _RB
def kokoro():
    global _K
    if _K is None:
        from kokoro_onnx import Kokoro
        _K = Kokoro(os.path.join(MODELS, 'kokoro-v1.0.fp16.onnx'), os.path.join(MODELS, 'voices-v1.0.bin'))
    return _K
def tts(text, ch, dest):
    import soundfile as sf
    v, sp, st = CHARS[ch]
    for a, b in SPEAK: text = text.replace(a, b)
    audio, sr = kokoro().create(text, voice=v, speed=sp, lang='en-us')
    wav = dest + '.raw.wav'; sf.write(wav, audio, sr)
    p = 2 ** (st / 12.0)
    if abs(p - 1) < 1e-6: af = 'anull'
    elif has_rubberband(): af = f'rubberband=pitch={p:.8f}:tempo=1'
    else: af = f'asetrate={int(sr * p)},aresample={sr},atempo={1 / p:.6f}'
    run([FF, '-y', '-v', 'error', '-i', wav, '-af', af, '-ar', 44100, '-ac', 1, '-c:a', 'pcm_s16le', dest]); os.remove(wav)
    return dur(dest)
def fetch(url):
    if not str(url).startswith('https://'): raise ValueError('still url must be https')
    os.makedirs(CACHE, exist_ok=True)
    f = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest()[:16] + os.path.splitext(url.split('?')[0])[1][:5])
    if not os.path.exists(f):
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'idris-render/1.0'}), timeout=120) as r: open(f + '.part', 'wb').write(r.read())
        os.replace(f + '.part', f)
    return f
def ts(t): return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
def esc(t): return str(t).replace('\\', '').replace('{', '(').replace('}', ')').replace('\n', '\\N')
def assp(p):  # ffmpeg filter path escaping (Windows drive colon)
    return p.replace('\\', '/').replace(':', '\\:')
def render(it, wd, out_dir, log=print):
    k = re.sub(r'[^\w-]', '_', it['key']); os.makedirs(wd, exist_ok=True); os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f'is_{k}.mp4'); cover = os.path.join(out_dir, f'is_{k}_cover.jpg')
    lines = it['lines']; stills = [fetch(u) for u in it['stillUrls']]
    if not (3 <= len(lines) <= 6) or len(stills) != 3: raise ValueError('need 3-6 lines and 3 stills')
    for ch, _ in lines:
        if ch not in CHARS: raise ValueError('unknown character ' + ch)
    segs = []; t = 0.25
    for n, (ch, txt) in enumerate(lines):
        sp = txt
        for a, b in (it.get('speech') or {}).items(): sp = sp.replace(a, b)
        sp = sp.replace('peace be upon him', 'peace be upon him,')
        f = os.path.join(wd, f'l{n}.wav'); d = tts(sp, ch, f); segs.append((t, d, ch, txt, f)); t += d + 0.35
        log(f'tts {n} {ch} {d:.2f}s')
    total = round(t + 1.6, 2)
    inp = []; flt = []
    for n, (st, d, ch, txt, f) in enumerate(segs):
        inp += ['-i', f]; flt.append(f"[{n}:a]adelay={int(st * 1000)}|{int(st * 1000)},aformat=channel_layouts=mono[a{n}]")
    flt.append(''.join(f'[a{n}]' for n in range(len(segs))) + f"amix=inputs={len(segs)}:normalize=0,apad=whole_dur={total},aresample=48000[a]")
    mix0 = os.path.join(wd, 'mix0.wav'); mix = os.path.join(wd, 'mix.wav')
    run([FF, '-y', '-v', 'error', '-threads', 2, *inp, '-filter_complex', ';'.join(flt), '-map', '[a]', '-t', total, '-ac', 2, '-c:a', 'pcm_s16le', mix0])
    m = subprocess.run([FF, '-hide_banner', '-i', mix0, '-af', 'ebur128', '-f', 'null', '-'], capture_output=True, text=True).stderr
    I = float(re.findall(r'I:\s+(-?[\d.]+) LUFS', m)[-1]); g = -14.0 - I
    run([FF, '-y', '-v', 'error', '-i', mix0, '-af', f'volume={g:.2f}dB,alimiter=limit=0.89:level=false', '-c:a', 'pcm_s16le', mix])
    cuts = [0.0, segs[1][0], segs[-1][0]] if len(segs) >= 3 else [0.0, segs[1][0], segs[1][0] + segs[1][1] / 2]
    if len(segs) == 5: cuts = [0.0, segs[1][0], segs[3][0]]
    cuts.append(total); parts = []
    for n, s in enumerate(stills):
        d = cuts[n + 1] - cuts[n]; fr = int(d * 30) + 1; pf = os.path.join(wd, f'v{n}.mp4')
        vf = (f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=28:2,eq=brightness=-0.12:saturation=1.1[bg];"
              f"[0:v]scale=1400:-2,zoompan=z='1.0+0.0006*on':x='(iw-iw/zoom)/2+{'1' if n % 2 == 0 else '-1'}*on*0.25':y='(ih-ih/zoom)/2':d={fr}:s=1080x760:fps=30[fg];"
              f"[bg][fg]overlay=0:560,format=yuv420p[v]")
        run([FF, '-y', '-v', 'error', '-threads', 2, '-loop', 1, '-framerate', 30, '-i', s, '-filter_complex', vf, '-map', '[v]', '-t', f'{d:.3f}', '-r', 30, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', 18, pf])
        parts.append(pf)
    lst = os.path.join(wd, 'list.txt'); open(lst, 'w').write(''.join("file '%s'\n" % p.replace('\\', '/') for p in parts))
    hook_end = max(3.0, segs[0][0] + segs[0][1] + 0.2)
    A = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "", "[V4+ Styles]",
         "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
         "Style: Hook,Poppins ExtraBold,104,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,7,3,8,60,60,190,1",
         "Style: Phrase,Poppins ExtraBold,96,&H0055DDFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,3,8,60,60,170,1",
         "Style: Mean,Poppins SemiBold,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,4,2,8,70,70,0,1",
         "Style: Cap,Poppins Bold,54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,0,0,3,14,0,8,70,70,1380,1",
         "Style: Src,Poppins SemiBold,34,&H00E0E0E0,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,3,1,2,60,60,120,1",
         "Style: End,Poppins ExtraBold,70,&H0055DDFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,3,5,60,60,0,1",
         "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    A.append(f"Dialogue: 1,{ts(0)},{ts(hook_end)},Hook,,0,0,0,,{{\\fad(0,200)}}{esc(it['hook'])}")
    A.append(f"Dialogue: 1,{ts(hook_end)},{ts(total - 1.6)},Phrase,,0,0,0,,{{\\fad(200,0)}}{esc(it['phrase'])}")
    A.append(f"Dialogue: 1,{ts(hook_end)},{ts(total - 1.6)},Mean,,0,0,{450 if len(it['phrase']) > 18 else 320},,{{\\fad(200,0)}}{esc(it['meaning'])}")
    for st, d, ch, txt, f in segs:
        A.append(f"Dialogue: 2,{ts(st)},{ts(st + d + 0.3)},Cap,,0,0,0,,{{\\c{COL[ch]}}}{NAMES[ch]}:{{\\c&H00FFFFFF&}} {esc(txt)}")
    A.append(f"Dialogue: 1,{ts(0)},{ts(total)},Src,,0,0,0,,Source: {esc(it['source'])}")
    A.append(f"Dialogue: 3,{ts(total - 1.6)},{ts(total)},End,,0,0,0,,{{\\fad(150,0)}}Say it with Idris & Sara!")
    subs = os.path.join(wd, 'subs.ass'); open(subs, 'w', encoding='utf-8').write('\n'.join(A) + '\n')
    tmp_out = out + '.part.mp4'
    run([FF, '-y', '-v', 'error', '-threads', 2, '-f', 'concat', '-safe', 0, '-i', lst, '-i', mix, '-vf', f"ass='{assp(subs)}':fontsdir='{assp(FONTS)}'", '-map', '0:v', '-map', '1:a', '-t', total, '-r', 30,
         '-c:v', 'libx264', '-preset', 'medium', '-crf', 20, '-maxrate', '4M', '-bufsize', '8M', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', tmp_out])
    os.replace(tmp_out, out)
    run([FF, '-y', '-v', 'error', '-ss', 0.5, '-i', out, '-frames:v', 1, '-q:v', 3, cover])
    m = subprocess.run([FF, '-hide_banner', '-i', out, '-af', 'ebur128', '-f', 'null', '-'], capture_output=True, text=True).stderr
    lufs = float(re.findall(r'I:\s+(-?[\d.]+) LUFS', m)[-1])
    shutil.rmtree(wd, ignore_errors=True)
    return {'file': os.path.basename(out), 'cover': os.path.basename(cover), 'duration': round(dur(out), 2), 'lufs': lufs, 'size': os.path.getsize(out), 'coverSize': os.path.getsize(cover)}

if __name__ == '__main__':  # one job per process so the Kokoro model (~700 MB) is freed as soon as the Short is done
    import sys
    job = json.load(open(sys.argv[1], encoding='utf-8')); logs = []
    try: res = {'ok': True, 'result': render(job['item'], sys.argv[2], sys.argv[3], log=logs.append)}
    except Exception as e:
        import traceback; res = {'ok': False, 'error': (str(e) + ' | ' + traceback.format_exc()[-600:])[:900]}
    res['log'] = logs; open(sys.argv[4], 'w', encoding='utf-8').write(json.dumps(res, ensure_ascii=False))
