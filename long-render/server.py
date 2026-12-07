# long-render: (1) low-bitrate 8-10 h still+audio on POST /long, (2) SceneLabs vertical 60s+ Ken Burns + burned English captions on POST /scenelabs.
# Python stdlib only. 127.0.0.1:3946. Never touches n8n / 3939 / 3940 / 3941 / 3942 / 3944.
# See GET /health (lines includes "scenelabs") and the module docstring in VPS_RENDER_STACK.md.
import json, os, re, sys, subprocess, threading, time, uuid, urllib.request, urllib.parse, http.server, socketserver, shutil, base64
PORT = int(os.environ.get('LONG_PORT', os.environ.get('LR_LONG_PORT', '3946')))
FFMPEG = os.environ.get('FFMPEG') or (r'C:\n8n\ffmpeg\bin\ffmpeg.exe' if os.path.isfile(r'C:\n8n\ffmpeg\bin\ffmpeg.exe') else 'ffmpeg')
FFPROBE = os.environ.get('FFPROBE') or (r'C:\n8n\ffmpeg\bin\ffprobe.exe' if os.path.isfile(r'C:\n8n\ffmpeg\bin\ffprobe.exe') else 'ffprobe')
WORK = os.environ.get('LONG_WORK', r'C:\render\tmp\long' if os.name == 'nt' else '/tmp/long-render')
OUT = os.environ.get('LONG_OUT', r'C:\n8n\long-out' if os.name == 'nt' else '/tmp/long-out')
VERSION = '1.1.1'
for d in (WORK, OUT): os.makedirs(d, exist_ok=True)
JOBS = {}; QUEUE = []; QCOND = threading.Condition()

def ffmpeg_ok():
    if os.path.isfile(FFMPEG): return True
    return shutil.which(FFMPEG) is not None

def fetch(src, dst):
    if not src: raise ValueError('missing input')
    if re.match(r'^https?://', str(src)):
        req = urllib.request.Request(src, headers={'User-Agent': 'long-render/' + VERSION})
        with urllib.request.urlopen(req, timeout=600) as r, open(dst, 'wb') as f: shutil.copyfileobj(r, f)
        return dst
    if os.path.isfile(src):
        if os.path.abspath(src) != os.path.abspath(dst): shutil.copy2(src, dst)
        return dst if os.path.isfile(dst) else src
    raise ValueError('missing input: %s' % src)

def probe_dur(p):
    o = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', p], capture_output=True, text=True)
    try: return float(o.stdout.strip())
    except Exception: return 0.0

def has_libass():
    try:
        o = subprocess.run([FFMPEG, '-hide_banner', '-filters'], capture_output=True, text=True, timeout=20)
        return 'subtitles' in (o.stdout + o.stderr)
    except Exception:
        return False

def find_font():
    env = os.environ.get('RENDER_FONTS') or os.environ.get('LONG_FONTS') or ''
    candidates = [
        os.path.join(env, 'NotoSans[wdth,wght].ttf') if env else '',
        r'C:\render\fonts\NotoSans[wdth,wght].ttf',
        r'C:\Windows\Fonts\arial.ttf', r'C:\Windows\Fonts\segoeui.ttf',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
        '/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf',
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            name = 'Noto Sans' if 'NotoSans' in p or 'Noto Sans' in p else ('DejaVu Sans' if 'DejaVu' in p else ('Liberation Sans' if 'Liberation' in p else 'Arial'))
            return p, os.path.dirname(p), name
    return '', '', 'Arial'


def ffmpeg_filter_path(p):
    """Escape a filesystem path for an ffmpeg libass filter option (subtitles / fontsdir).

    A raw Windows path such as C:/render/tmp/id/captions.ass is split on the drive colon:
    filename='C' and original_size='/render/tmp/id/captions.ass'. Convert backslashes to
    forward slashes, then escape every colon as backslash-colon. Linux paths have no colon and stay
    as slash-normalised quoted values.
    """
    if not p:
        return ''
    return str(p).replace('\\', '/').replace(':', '\\:')

def subtitles_filter(ass_path, fontsdir=None, original_size='1080x1920'):
    """Build a -vf subtitles=... string that is safe on Windows and Linux."""
    if original_size and not re.match(r'^\d+x\d+$', str(original_size)):
        raise ValueError('original_size must be WxH, got %r' % (original_size,))
    parts = ["filename='%s'" % ffmpeg_filter_path(ass_path)]
    if original_size:
        parts.append('original_size=%s' % original_size)
    if fontsdir:
        parts.append("fontsdir='%s'" % ffmpeg_filter_path(fontsdir))
    return 'subtitles=' + ':'.join(parts)

def test_subtitles_filter():
    vf = subtitles_filter(r'C:\render\tmp\id\captions.ass', fontsdir=r'C:\render\fonts', original_size='1080x1920')
    if 'C\\:/render/tmp/id/captions.ass' not in vf:
        raise AssertionError('drive colon not escaped in filename: %r' % vf)
    if "filename='C:/" in vf or 'C:\\render' in vf:
        raise AssertionError('raw Windows path leaked into filter: %r' % vf)
    m = re.search(r'original_size=([^:]+)', vf)
    if not m or not re.match(r'^\d+x\d+$', m.group(1)):
        raise AssertionError('original_size is not WxH: %r' % vf)
    if '/' in m.group(1) or 'captions.ass' in m.group(1) or 'render' in m.group(1):
        raise AssertionError('original_size looks like a path: %r' % vf)
    if "fontsdir='C\\:/render/fonts'" not in vf:
        raise AssertionError('fontsdir colon not escaped: %r' % vf)
    lx = subtitles_filter('/tmp/long-render/id/captions.ass', fontsdir='/usr/share/fonts/truetype/dejavu', original_size='1080x1920')
    if "filename='/tmp/long-render/id/captions.ass'" not in lx:
        raise AssertionError('linux path changed unexpectedly: %r' % lx)
    if 'original_size=1080x1920' not in lx:
        raise AssertionError('linux original_size missing: %r' % lx)
    return vf

def run_ff(args, progress_key=None, duration=None):
    cmd = [FFMPEG, '-y', '-hide_banner', '-nostats', '-progress', 'pipe:1'] + args
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    err = []
    threading.Thread(target=lambda: err.extend(p.stderr.readlines()[-40:]), daemon=True).start()
    for line in p.stdout:
        if progress_key and duration and line.startswith('out_time_us='):
            try:
                JOBS[progress_key]['progress'] = round(min(0.99, int(line.split('=')[1]) / 1e6 / max(duration, 0.001)), 4)
            except Exception:
                pass
    p.wait()
    if p.returncode != 0:
        raise RuntimeError('ffmpeg %s: %s' % (p.returncode, ''.join(err)[-1200:]))

# ---- 8-10 h still+audio (unchanged contract) ----
def encode_long(j, d, out, abr_k):
    hours = max(0.05, min(12.0, float(j.get('hours', 8)))); T = int(hours * 3600)
    fps = max(1, min(2, int(j.get('fps', 1)))); W = int(j.get('width', 1920)); H = int(j.get('height', 1080))
    crf = int(j.get('crf', 30)); vmax = int(j.get('vmax_k', 120)); fade = float(j.get('fade_s', 3))
    vf = 'scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,format=yuv420p,fps=%d' % (W, H, W, H, fps)
    if d['loop']: vin = ['-stream_loop', '-1', '-i', d['visual']]
    else: vin = ['-loop', '1', '-framerate', str(fps), '-i', d['visual']]
    af = 'afade=t=in:d=%g,afade=t=out:st=%g:d=%g' % (fade, max(0, T - fade), fade) if fade > 0 else 'anull'
    run_ff(vin + ['-stream_loop', '-1', '-i', d['audio'],
           '-map', '0:v:0', '-map', '1:a:0', '-t', str(T), '-vf', vf, '-af', af,
           '-c:v', 'libx264', '-preset', 'veryfast', '-tune', 'stillimage', '-crf', str(crf),
           '-maxrate', '%dk' % vmax, '-bufsize', '%dk' % (vmax * 4),
           '-g', str(fps * 300), '-r', str(fps), '-threads', '2',
           '-c:a', 'aac', '-b:a', '%dk' % abr_k, '-ac', '2', '-ar', '44100', '-movflags', '+faststart', out],
          progress_key=j['id'], duration=T)
    return T

def run_long(j, jd):
    loop = bool(j.get('loop_url') or j.get('loop_path'))
    vsrc = j.get('loop_url') or j.get('loop_path') or j.get('image_url') or j.get('image_path')
    ext = '.mp4' if loop else os.path.splitext(urllib.parse.urlparse(vsrc or '').path)[1] or '.jpg'
    d = {'loop': loop, 'visual': fetch(vsrc, os.path.join(jd, 'visual' + ext)),
         'audio': fetch(j.get('audio_url') or j.get('audio_path'), os.path.join(jd, 'audio' + (os.path.splitext(urllib.parse.urlparse(j.get('audio_url') or j.get('audio_path') or '').path)[1] or '.mp3')))}
    out = os.path.join(OUT, j['id'] + '.mp4'); maxb = int(float(j.get('max_mb', 950)) * 1024 * 1024)
    abr = int(j.get('abr_k', 96))
    for attempt in range(3):
        encode_long(j, d, out, abr)
        size = os.path.getsize(out)
        if size <= maxb: break
        abr = max(48, int(abr * 0.6)); j['crf'] = int(j.get('crf', 30)) + 4; j['vmax_k'] = max(40, int(int(j.get('vmax_k', 120)) * 0.6))
        j['note'] = 'retry %d: %d bytes > max, abr=%dk' % (attempt + 1, size, abr)
    size = os.path.getsize(out)
    if size > maxb: raise RuntimeError('still too big: %d bytes' % size)
    j.update(status='done', progress=1.0, bytes=size, file=out, duration_s=round(probe_dur(out), 1), abr_k=abr)

# ---- SceneLabs: vertical 60s+ Ken Burns + burned English captions ----
MOTIONS = [
    ("min(1+0.0012*on,{z})", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),          # zoom in, centre
    ("if(eq(on,0),{z},max(zoom-0.0012,1.0))", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),  # zoom out
    ("1.12", "(iw-iw/zoom)*on/{n}", "ih/2-(ih/zoom/2)"),                       # pan right
    ("1.12", "(iw-iw/zoom)*(1-on/{n})", "ih/2-(ih/zoom/2)"),                   # pan left
    ("1.12", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*on/{n}"),                       # pan down
    ("1.12", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*(1-on/{n})"),                   # pan up
]

def materialize_images(j, jd):
    raw = j.get('images') or j.get('image_urls') or j.get('image_paths') or []
    if not raw and (j.get('image_url') or j.get('image_path')):
        raw = [j.get('image_url') or j.get('image_path')]
    if not raw: raise ValueError('need images[] (url, path or b64) for scenelabs')
    paths = []
    for i, item in enumerate(raw):
        dest = os.path.join(jd, 'img_%02d.jpg' % i)
        if isinstance(item, dict):
            if item.get('b64'):
                open(dest, 'wb').write(base64.b64decode(item['b64'])); paths.append(dest); continue
            src = item.get('url') or item.get('path') or item.get('file') or item.get('src')
        else:
            src = item
        if isinstance(src, str) and src.startswith('data:') and 'base64,' in src:
            open(dest, 'wb').write(base64.b64decode(src.split('base64,', 1)[1])); paths.append(dest); continue
        paths.append(fetch(src, dest))
    return paths

def parse_t(s, default_end=2):
    s = str(s or '').strip().lower().replace('s', '')
    m = re.match(r'^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)\s*[-–to]+\s*(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$', s)
    if m:
        a = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        b = int(m.group(4) or 0) * 3600 + int(m.group(5)) * 60 + float(m.group(6))
        return a, b
    m = re.match(r'^(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)$', s)
    if m: return float(m.group(1)), float(m.group(2))
    return 0.0, float(default_end)

def ass_escape(t):
    t = re.sub(r'[\r\n]+', r'\\N', str(t or '').strip())
    return t.replace('{', '(').replace('}', ')')

def ts(sec):
    sec = max(0, float(sec)); h = int(sec // 3600); m = int((sec % 3600) // 60); s = sec % 60
    return '%d:%02d:%05.2f' % (h, m, s)

def build_captions(j, T):
    caps = []
    hook = (j.get('hook') or j.get('hook_text') or '').strip()
    if hook: caps.append((0.0, min(2.0, T), hook, 'Hook'))
    for c in (j.get('captions') or []):
        if isinstance(c, dict) and (c.get('text') or c.get('on_screen')):
            a, b = c.get('start'), c.get('end')
            if a is None or b is None:
                a, b = parse_t(c.get('t') or c.get('time') or '0-2')
            caps.append((float(a), min(float(b), T), c.get('text') or c.get('on_screen'), 'Default'))
    for b in (j.get('beats') or []):
        if not isinstance(b, dict): continue
        txt = (b.get('on_screen') or b.get('text') or '').strip()
        if not txt: continue
        a, e = parse_t(b.get('t') or b.get('time') or '0-3', 3)
        caps.append((a, min(e, T), txt, 'Hook' if a < 2.05 and e <= 2.5 else 'Default'))
    if not any(st >= 2.0 for st, _, _, _ in caps):
        cap = (j.get('caption') or j.get('script') or '').strip()
        if cap and cap != hook:
            # show the rest of the caption from 2s, wrapped across the remaining time in ~5s chunks
            words = cap.split(); chunk, used = [], 2.0
            for w in words:
                chunk.append(w)
                if len(' '.join(chunk)) >= 42:
                    nxt = min(T, used + 5)
                    caps.append((used, nxt, ' '.join(chunk), 'Default')); chunk, used = [], nxt
                    if used >= T: break
            if chunk and used < T: caps.append((used, T, ' '.join(chunk), 'Default'))
    return caps

def write_ass(path, caps, font_name):
    lines = [
        '[Script Info]', 'ScriptType: v4.00+', 'PlayResX: 1080', 'PlayResY: 1920', 'WrapStyle: 2', 'ScaledBorderAndShadow: yes',
        '[V4+ Styles]',
        'Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding',
        'Style: Hook,%s,72,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,0,8,50,50,180,1' % font_name,
        'Style: Default,%s,48,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,0,2,60,60,140,1' % font_name,
        '[Events]',
        'Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text',
    ]
    for a, b, t, st in caps:
        if b <= a or not t: continue
        lines.append('Dialogue: 0,%s,%s,%s,,0,0,0,,%s' % (ts(a), ts(b), st, ass_escape(t)))
    open(path, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')

def zoompan_expr(i, frames):
    z, x, y = MOTIONS[i % len(MOTIONS)]
    return z.replace('{z}', '1.15').replace('{n}', str(max(frames - 1, 1))), x.replace('{n}', str(max(frames - 1, 1))), y.replace('{n}', str(max(frames - 1, 1)))

def encode_scenelabs(j, jd, out):
    T = max(60, min(180, int(float(j.get('duration_sec') or j.get('duration') or 75))))
    fps = max(12, min(30, int(j.get('fps', 25))))
    W = int(j.get('width', 1080)); H = int(j.get('height', 1920))
    crf = int(j.get('crf', 23))
    imgs = materialize_images(j, jd)
    n = len(imgs)
    each = max(4.0, T / float(n))
    # stretch/shrink so the sum is exactly T
    segs = []
    acc = 0.0
    for i, img in enumerate(imgs):
        dur = T - acc if i == n - 1 else each
        acc += dur
        frames = max(int(round(dur * fps)), 2)
        z, x, y = zoompan_expr(i, frames)
        # 1.3x oversized canvas so zoom/pan has room
        sw, sh = int(W * 1.3) // 2 * 2, int(H * 1.3) // 2 * 2
        vf = "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,zoompan=z='%s':x='%s':y='%s':d=%d:s=%dx%d:fps=%d,format=yuv420p" % (
            sw, sh, sw, sh, z, x, y, frames, W, H, fps)
        seg = os.path.join(jd, 'seg_%02d.mp4' % i)
        run_ff(['-loop', '1', '-i', img, '-vf', vf, '-t', '%.3f' % dur, '-an',
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf), '-pix_fmt', 'yuv420p',
                '-r', str(fps), '-threads', '2', '-movflags', '+faststart', seg])
        segs.append(seg)
        JOBS[j['id']]['progress'] = round((i + 1) / (n + 2), 4)
    # concat
    lst = os.path.join(jd, 'list.txt')
    open(lst, 'w').write(''.join("file '%s'\n" % s.replace('\\', '/').replace("'", "'\\''") for s in segs))
    silent = os.path.join(jd, 'silent.m4a')
    audio_src = j.get('audio_url') or j.get('audio_path') or j.get('voiceover_url') or j.get('voiceover_path')
    if audio_src:
        ap = fetch(audio_src, os.path.join(jd, 'audio' + (os.path.splitext(urllib.parse.urlparse(audio_src).path)[1] or '.mp3')))
        run_ff(['-stream_loop', '-1', '-i', ap, '-t', str(T), '-c:a', 'aac', '-b:a', '128k', '-ac', '2', '-ar', '44100', silent])
    else:
        run_ff(['-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo', '-t', str(T), '-c:a', 'aac', '-b:a', '64k', silent])
    raw = os.path.join(jd, 'raw.mp4')
    run_ff(['-f', 'concat', '-safe', '0', '-i', lst, '-i', silent, '-t', str(T),
            '-c:v', 'copy', '-c:a', 'aac', '-b:a', '128k', '-shortest', '-movflags', '+faststart', raw])
    caps = build_captions(j, T)
    font_path, font_dir, font_name = find_font()
    if caps:
        ass = os.path.join(jd, 'captions.ass'); write_ass(ass, caps, font_name)
        # Escape Windows drive colons so libass does not treat C:/path as filename=C, original_size=/path
        vf = subtitles_filter(ass, fontsdir=font_dir or None, original_size='%dx%d' % (W, H))
        run_ff(['-i', raw, '-vf', vf, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf),
                '-pix_fmt', 'yuv420p', '-c:a', 'copy', '-threads', '2', '-movflags', '+faststart', out],
               progress_key=j['id'], duration=T)
    else:
        shutil.copy2(raw, out)
    # cover from 1s
    cover = os.path.join(OUT, j['id'] + '.jpg')
    try:
        run_ff(['-ss', '1', '-i', out, '-frames:v', '1', '-q:v', '3', cover])
        j['cover'] = cover
    except Exception:
        j['cover'] = None
    return T

def run_scenelabs(j, jd):
    out = os.path.join(OUT, j['id'] + '.mp4')
    T = encode_scenelabs(j, jd, out)
    dur = round(probe_dur(out), 1)
    if dur < 59.5: raise RuntimeError('rendered duration %.1fs is under 60 s' % dur)
    j.update(status='done', progress=1.0, bytes=os.path.getsize(out), file=out, duration_s=dur, cover=j.get('cover'))

def is_scenelabs(j):
    return (j.get('kind') == 'scenelabs') or (j.get('line') == 'scenelabs') or (j.get('images') and not (j.get('hours') or j.get('image_url') or j.get('loop_url')))

def run(job_id):
    j = JOBS[job_id]; j['status'] = 'running'; jd = os.path.join(WORK, job_id); os.makedirs(jd, exist_ok=True)
    try:
        if is_scenelabs(j): run_scenelabs(j, jd)
        else: run_long(j, jd)
    except Exception as e:
        j.update(status='error', error=str(e)[:1200])
    finally:
        shutil.rmtree(jd, ignore_errors=True)

def worker():
    while True:
        with QCOND:
            while not QUEUE: QCOND.wait()
            jid = QUEUE.pop(0)
        run(jid)

def enqueue(b):
    jid = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
    b = dict(b); b['id'] = jid; b.update(status='queued', progress=0.0, created=time.time()); JOBS[jid] = b
    with QCOND: QUEUE.append(jid); QCOND.notify()
    return jid

def public_job(j):
    if not j: return {'ok': False}
    skip = {'b64'}
    out = {}
    for k, v in j.items():
        if k in ('images', 'image_urls') and isinstance(v, list):
            out[k] = [({kk: vv for kk, vv in x.items() if kk != 'b64'} if isinstance(x, dict) else x) for x in v]
        else:
            out[k] = v
    return dict(ok=True, **out)

class H(http.server.BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def _body(self):
        n = int(self.headers.get('Content-Length') or 0); return json.loads(self.rfile.read(n) or b'{}')
    def log_message(self, *a): pass
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); p = u.path; q = urllib.parse.parse_qs(u.query)
        if p == '/health':
            busy = any(x.get('status') == 'running' for x in JOBS.values())
            return self._send(200, {'ok': ffmpeg_ok(), 'ffmpeg': ffmpeg_ok(), 'ffmpeg_path': FFMPEG, 'libass': has_libass(),
                                    'jobs': len(JOBS), 'queue': len(QUEUE), 'version': VERSION,
                                    'lines': ['long', 'scenelabs'], 'busy': busy})
        m = re.match(r'^/job/([\w-]+)$', p)
        if m:
            j = JOBS.get(m.group(1)); return self._send(200 if j else 404, public_job(j) if j else {'ok': False, 'error': 'not found'})
        m = re.match(r'^/file/([\w-]+)$', p)
        if m:
            j = JOBS.get(m.group(1))
            if not j or j.get('status') != 'done': return self._send(404, {'ok': False, 'error': 'not ready'})
            kind = (q.get('kind') or q.get('file') or ['video'])[0]
            f = j.get('cover') if kind == 'cover' else j.get('file')
            if not f or not os.path.isfile(f): return self._send(404, {'ok': False, 'error': 'file missing'})
            ctype = 'image/jpeg' if f.lower().endswith(('.jpg', '.jpeg', '.png')) else 'video/mp4'
            self.send_response(200); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(os.path.getsize(f))); self.end_headers()
            with open(f, 'rb') as fh: shutil.copyfileobj(fh, self.wfile, 1024 * 1024)
            return
        self._send(404, {'ok': False, 'error': 'not found'})
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        try: b = self._body()
        except Exception: return self._send(400, {'ok': False, 'error': 'bad json'})
        if p in ('/scenelabs', '/job') and (p == '/scenelabs' or b.get('line') == 'scenelabs' or b.get('kind') == 'scenelabs' or b.get('images')):
            if not (b.get('images') or b.get('image_urls') or b.get('image_paths') or b.get('image_url') or b.get('image_path')):
                return self._send(400, {'ok': False, 'error': 'need images[] (url, path or b64)'})
            b['kind'] = 'scenelabs'; b['line'] = 'scenelabs'
            return self._send(200, {'ok': True, 'id': enqueue(b)})
        if p in ('/long', '/job'):
            if not (b.get('audio_url') or b.get('audio_path')) or not (b.get('image_url') or b.get('image_path') or b.get('loop_url') or b.get('loop_path')):
                return self._send(400, {'ok': False, 'error': 'need audio_* and image_* or loop_*'})
            b['kind'] = 'long'
            return self._send(200, {'ok': True, 'id': enqueue(b)})
        if p == '/put':
            j = JOBS.get(b.get('id'))
            if not j or j.get('status') != 'done': return self._send(404, {'ok': False, 'error': 'not ready'})
            kind = b.get('kind') or 'video'
            f = j.get('cover') if kind == 'cover' else j.get('file'); size = os.path.getsize(f)
            req = urllib.request.Request(b['url'], data=open(f, 'rb'), method=b.get('method', 'PUT'), headers=dict({'Content-Length': str(size)}, **(b.get('headers') or {})))
            try:
                with urllib.request.urlopen(req, timeout=7200) as r: return self._send(200, {'ok': True, 'status': r.status, 'bytes': size, 'body': r.read(500).decode('utf-8', 'replace')})
            except urllib.error.HTTPError as e: return self._send(200, {'ok': False, 'status': e.code, 'body': e.read(500).decode('utf-8', 'replace')})
            except Exception as e: return self._send(200, {'ok': False, 'error': str(e)[:500]})
        if p in ('/delete', '/cleanup'):
            j = JOBS.pop(b.get('id'), None)
            if j:
                for k in ('file', 'cover'):
                    if j.get(k) and os.path.isfile(j[k]):
                        try: os.remove(j[k])
                        except Exception: pass
            return self._send(200, {'ok': True, 'removed': bool(j)})
        self._send(404, {'ok': False, 'error': 'not found'})

class S(socketserver.ThreadingMixIn, http.server.HTTPServer): daemon_threads = True

def selftest(images, out, duration=60, hook='When leftovers talk back', caption='A fridge starts an argument. Who is actually in charge of dinner?'):
    os.makedirs(os.path.dirname(os.path.abspath(out)) or '.', exist_ok=True)
    jid = 'selftest'
    JOBS[jid] = {'id': jid, 'status': 'running', 'progress': 0, 'images': images, 'hook': hook, 'caption': caption, 'duration_sec': duration, 'beats': [
        {'t': '0-2', 'on_screen': hook}, {'t': '2-8', 'on_screen': 'The leftovers have opinions.'},
        {'t': '8-20', 'on_screen': 'A quiet kitchen argument starts.'}, {'t': '50-60', 'on_screen': 'Who is in charge of dinner?'}]}
    jd = os.path.join(WORK, jid); shutil.rmtree(jd, ignore_errors=True); os.makedirs(jd, exist_ok=True)
    try:
        encode_scenelabs(JOBS[jid], jd, out)
        return {'ok': True, 'file': out, 'duration_s': round(probe_dur(out), 2), 'bytes': os.path.getsize(out), 'cover': JOBS[jid].get('cover')}
    finally:
        shutil.rmtree(jd, ignore_errors=True); JOBS.pop(jid, None)

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--test-filter':
        vf = test_subtitles_filter()
        print('FILTER_TEST_OK', vf)
    elif len(sys.argv) > 1 and sys.argv[1] == '--selftest':
        imgs = sys.argv[2:-1]; out = sys.argv[-1] if len(sys.argv) > 3 else '/tmp/long-out/scenelabs-selftest.mp4'
        if not imgs:
            raise SystemExit('usage: python server.py --selftest img1 img2 img3 out.mp4')
        print(json.dumps(selftest(imgs, out), indent=2))
    else:
        threading.Thread(target=worker, daemon=True).start()
        S(('127.0.0.1', PORT), H).serve_forever()
