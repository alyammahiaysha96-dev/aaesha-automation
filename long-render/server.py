# long-render: low-bitrate long videos (still image or short loop + audio, 1-12 h, < 950 MB) for YouTube long uploads.
# Python stdlib only. Listens on 127.0.0.1:3946 (LR_PORT). Never touches other services.
#   POST /long {image_url|image_path | loop_url|loop_path, audio_url|audio_path, hours=8, fps=1, width=1920, height=1080,
#               crf=30, vmax_k=120, abr_k=96, max_mb=950, fade_s=3, title?}            -> {ok, id}
#   GET  /job/<id>   -> {ok, status: queued|running|done|error, progress, bytes, duration_s, file, error}
#   GET  /file/<id>  -> the mp4 (streamed)
#   POST /put {id, url, method=PUT, headers={}}  -> streams the mp4 to a presigned URL (BulkPublish / S3 / YouTube resumable)
#   POST /delete {id}  -> removes job files     GET /health -> {ok, ffmpeg, jobs}
import json, os, re, subprocess, threading, time, uuid, urllib.request, urllib.parse, http.server, socketserver, shutil
PORT = int(os.environ.get('LONG_PORT', os.environ.get('LR_LONG_PORT', '3946')))
FFMPEG = os.environ.get('FFMPEG', r'C:\n8n\ffmpeg\bin\ffmpeg.exe')
FFPROBE = os.environ.get('FFPROBE', r'C:\n8n\ffmpeg\bin\ffprobe.exe')
WORK = os.environ.get('LONG_WORK', r'C:\render\tmp\long')
OUT = os.environ.get('LONG_OUT', r'C:\n8n\long-out')
for d in (WORK, OUT): os.makedirs(d, exist_ok=True)
JOBS = {}; LOCK = threading.Lock(); QUEUE = []; QCOND = threading.Condition()

def fetch(src, dst):
    if re.match(r'^https?://', src or ''):
        req = urllib.request.Request(src, headers={'User-Agent': 'long-render/1.0'})
        with urllib.request.urlopen(req, timeout=600) as r, open(dst, 'wb') as f: shutil.copyfileobj(r, f)
        return dst
    if src and os.path.isfile(src): return src
    raise ValueError('missing input: %s' % src)

def probe_dur(p):
    o = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', p], capture_output=True, text=True)
    try: return float(o.stdout.strip())
    except Exception: return 0.0

def encode(j, d, out, abr_k):
    hours = max(0.05, min(12.0, float(j.get('hours', 8)))); T = int(hours * 3600)
    fps = max(1, min(2, int(j.get('fps', 1)))); W = int(j.get('width', 1920)); H = int(j.get('height', 1080))
    crf = int(j.get('crf', 30)); vmax = int(j.get('vmax_k', 120)); fade = float(j.get('fade_s', 3))
    vf = 'scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,format=yuv420p,fps=%d' % (W, H, W, H, fps)
    if d['loop']: vin = ['-stream_loop', '-1', '-i', d['visual']]
    else: vin = ['-loop', '1', '-framerate', str(fps), '-i', d['visual']]
    af = 'afade=t=in:d=%g,afade=t=out:st=%g:d=%g' % (fade, max(0, T - fade), fade) if fade > 0 else 'anull'
    cmd = [FFMPEG, '-y', '-hide_banner', '-nostats', '-progress', 'pipe:1'] + vin + ['-stream_loop', '-1', '-i', d['audio'],
           '-map', '0:v:0', '-map', '1:a:0', '-t', str(T), '-vf', vf, '-af', af,
           '-c:v', 'libx264', '-preset', 'veryfast', '-tune', 'stillimage', '-crf', str(crf), '-maxrate', '%dk' % vmax, '-bufsize', '%dk' % (vmax * 4),
           '-g', str(fps * 300), '-r', str(fps), '-threads', '2',
           '-c:a', 'aac', '-b:a', '%dk' % abr_k, '-ac', '2', '-ar', '44100', '-movflags', '+faststart', out]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    err = []
    threading.Thread(target=lambda: err.extend(p.stderr.readlines()[-30:]), daemon=True).start()
    for line in p.stdout:
        if line.startswith('out_time_us='):
            try: JOBS[j['id']]['progress'] = round(min(1.0, int(line.split('=')[1]) / 1e6 / T), 4)
            except Exception: pass
    p.wait()
    if p.returncode != 0: raise RuntimeError('ffmpeg %s: %s' % (p.returncode, ''.join(err)[-800:]))
    return T

def run(job_id):
    j = JOBS[job_id]; j['status'] = 'running'; jd = os.path.join(WORK, job_id); os.makedirs(jd, exist_ok=True)
    try:
        loop = bool(j.get('loop_url') or j.get('loop_path'))
        vsrc = j.get('loop_url') or j.get('loop_path') or j.get('image_url') or j.get('image_path')
        ext = '.mp4' if loop else os.path.splitext(urllib.parse.urlparse(vsrc or '').path)[1] or '.jpg'
        d = {'loop': loop, 'visual': fetch(vsrc, os.path.join(jd, 'visual' + ext)),
             'audio': fetch(j.get('audio_url') or j.get('audio_path'), os.path.join(jd, 'audio' + (os.path.splitext(urllib.parse.urlparse(j.get('audio_url') or j.get('audio_path') or '').path)[1] or '.mp3')))}
        out = os.path.join(OUT, job_id + '.mp4'); maxb = int(float(j.get('max_mb', 950)) * 1024 * 1024)
        abr = int(j.get('abr_k', 96))
        for attempt in range(3):
            T = encode(j, d, out, abr)
            size = os.path.getsize(out)
            if size <= maxb: break
            abr = max(48, int(abr * 0.6)); j['crf'] = int(j.get('crf', 30)) + 4; j['vmax_k'] = max(40, int(int(j.get('vmax_k', 120)) * 0.6))
            j['note'] = 'retry %d: %d bytes > max, abr=%dk' % (attempt + 1, size, abr)
        size = os.path.getsize(out)
        if size > maxb: raise RuntimeError('still too big: %d bytes' % size)
        j.update(status='done', progress=1.0, bytes=size, file=out, duration_s=round(probe_dur(out), 1), abr_k=abr)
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

class H(http.server.BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def _body(self):
        n = int(self.headers.get('Content-Length') or 0); return json.loads(self.rfile.read(n) or b'{}')
    def log_message(self, *a): pass
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); p = u.path
        if p == '/health':
            ok = os.path.isfile(FFMPEG); return self._send(200, {'ok': ok, 'ffmpeg': FFMPEG, 'jobs': len(JOBS), 'queue': len(QUEUE), 'version': '1.0.0'})
        m = re.match(r'^/job/([\w-]+)$', p)
        if m:
            j = JOBS.get(m.group(1)); return self._send(200 if j else 404, dict(ok=bool(j), **(j or {})))
        m = re.match(r'^/file/([\w-]+)$', p)
        if m:
            j = JOBS.get(m.group(1))
            if not j or j.get('status') != 'done': return self._send(404, {'ok': False, 'error': 'not ready'})
            f = j['file']; self.send_response(200); self.send_header('Content-Type', 'video/mp4'); self.send_header('Content-Length', str(os.path.getsize(f))); self.end_headers()
            with open(f, 'rb') as fh: shutil.copyfileobj(fh, self.wfile, 1024 * 1024)
            return
        self._send(404, {'ok': False, 'error': 'not found'})
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        try: b = self._body()
        except Exception: return self._send(400, {'ok': False, 'error': 'bad json'})
        if p == '/long':
            if not (b.get('audio_url') or b.get('audio_path')) or not (b.get('image_url') or b.get('image_path') or b.get('loop_url') or b.get('loop_path')):
                return self._send(400, {'ok': False, 'error': 'need audio_* and image_* or loop_*'})
            jid = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
            b['id'] = jid; b.update(status='queued', progress=0.0, created=time.time()); JOBS[jid] = b
            with QCOND: QUEUE.append(jid); QCOND.notify()
            return self._send(200, {'ok': True, 'id': jid})
        if p == '/put':
            j = JOBS.get(b.get('id'))
            if not j or j.get('status') != 'done': return self._send(404, {'ok': False, 'error': 'not ready'})
            f = j['file']; size = os.path.getsize(f)
            req = urllib.request.Request(b['url'], data=open(f, 'rb'), method=b.get('method', 'PUT'), headers=dict({'Content-Length': str(size)}, **(b.get('headers') or {})))
            try:
                with urllib.request.urlopen(req, timeout=7200) as r: return self._send(200, {'ok': True, 'status': r.status, 'bytes': size, 'body': r.read(500).decode('utf-8', 'replace')})
            except urllib.error.HTTPError as e: return self._send(200, {'ok': False, 'status': e.code, 'body': e.read(500).decode('utf-8', 'replace')})
            except Exception as e: return self._send(200, {'ok': False, 'error': str(e)[:500]})
        if p == '/delete':
            j = JOBS.pop(b.get('id'), None)
            if j and j.get('file') and os.path.isfile(j['file']): os.remove(j['file'])
            return self._send(200, {'ok': True, 'removed': bool(j)})
        self._send(404, {'ok': False, 'error': 'not found'})

class S(socketserver.ThreadingMixIn, http.server.HTTPServer): daemon_threads = True
if __name__ == '__main__':
    threading.Thread(target=worker, daemon=True).start()
    S(('127.0.0.1', PORT), H).serve_forever()
