"""kids-render: local render service for the kids [Line] workflows (127.0.0.1:3942, same pattern as quran-render 3941).
Lines: drawcute (port of the Draw Cute skia pipeline: 1 long lesson + 5 Shorts + thumbnail per topic). 'sensory' (v2 Episode-1 look, sprites in sensory/assets_pack_*.json) is listed only once
a renderer is installed in ./sensory (render_episode.py). One job at a time; each job runs ffmpeg with -threads 2.
GET /health · POST /job {id,line,topic,next} · GET /job/<id> · GET /stock?line= · GET /file/<id>?file= · POST /put {id,file,url,headers}
POST /cleanup {id,file}"""
import http.server, json, os, sys, threading, subprocess, queue, time, re, urllib.request, urllib.parse, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get('KR_PORT', '3942')); HOST = os.environ.get('KR_HOST', '127.0.0.1')
OUT = os.environ.get('KR_OUT') or os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)
PY = sys.executable
JOBS = {}; Q = queue.Queue()
def unpack_topics():   # topic drawings ship as one JSON pack (fewer repo files); written into drawcute/lib/topics on start
    pk = os.path.join(HERE, 'drawcute', 'topics_pack.json'); td = os.path.join(HERE, 'drawcute', 'lib', 'topics')
    if not os.path.exists(pk): return 0
    os.makedirs(td, exist_ok=True); n = 0
    if not os.path.exists(os.path.join(td, '__init__.py')): open(os.path.join(td, '__init__.py'), 'w').write('')
    for name, src in json.load(open(pk, encoding='utf-8')).items():
        p = os.path.join(td, os.path.basename(name))
        if not os.path.exists(p) or open(p, encoding='utf-8').read() != src: open(p, 'w', encoding='utf-8').write(src); n += 1
    return n
unpack_topics()
SHORTS = ['colors', 'coloring', 'speed', 'vary', 'recap']
def _has(mod):
    try: __import__(mod); return True
    except Exception: return False
def lines():
    L = []; ff = shutil.which(os.environ.get('FFMPEG', 'ffmpeg')) or os.path.exists(os.environ.get('FFMPEG', '') or '/nonexistent')
    if not ff: return L
    if os.path.exists(os.path.join(HERE, 'drawcute', 'make_lesson.py')) and _has('skia') and _has('numpy'): L.append('drawcute')
    if os.path.exists(os.path.join(HERE, 'sensory', 'render_episode.py')) and os.path.exists(os.path.join(HERE, 'sensory', 'assets_pack_1.json')) and _has('PIL') and _has('numpy'): L.append('sensory')
    return L
def safe(s): return re.sub(r'[^\w.-]', '_', str(s or ''))
def files_of(jid):
    d = os.path.join(OUT, safe(jid)); r = []
    if not os.path.isdir(d): return r
    meta = json.load(open(os.path.join(d, '_job.json'))) if os.path.exists(os.path.join(d, '_job.json')) else {}
    thumb = next((f for f in os.listdir(d) if f.startswith('thumbnail_') and f.endswith('.jpg')), None)
    for f in sorted(os.listdir(d)):
        if not f.endswith('.mp4') or '.bak' in f: continue
        kind = 'long' if f.startswith('lesson_') or f.startswith('episode_') else next((k for k in SHORTS + ['short'] if f.startswith('short_' + k)), 'short')
        r.append({'key': f"{jid}:{f}", 'id': jid, 'file': f, 'kind': kind, 'line': meta.get('line'), 'topic': meta.get('topic'), 'episode': meta.get('episode'),
                  'size': os.path.getsize(os.path.join(d, f)), 'thumb': thumb if kind == 'long' else None, 'thumbSize': os.path.getsize(os.path.join(d, thumb)) if thumb and kind == 'long' else None})
    r.sort(key=lambda x: (0 if x['kind'] == 'long' else 1))
    return r
def worker():
    while True:
        j = Q.get(); j['status'] = 'rendering'; j['started'] = time.time()
        d = os.path.join(OUT, safe(j['id'])); os.makedirs(d, exist_ok=True)
        json.dump({k: j.get(k) for k in ('id', 'line', 'topic', 'episode')}, open(os.path.join(d, '_job.json'), 'w'))
        env = dict(os.environ, KR_OUT=OUT, KR_JOB=safe(j['id']))
        if j['line'] == 'drawcute':
            cmd = [PY, os.path.join(HERE, 'drawcute', 'make_lesson.py'), j['topic'], '--workers', '2', '--only', 'long,shorts,thumb'] + (['--next', j['next']] if j.get('next') else [])
        else:
            cmd = [PY, os.path.join(HERE, 'sensory', 'render_episode.py'), json.dumps(j.get('spec') or {}), d]
            env['PYTHONIOENCODING'] = 'utf-8'
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=6 * 3600)
            j['log'] = (p.stdout or '')[-1500:] + (p.stderr or '')[-1500:]
            if p.returncode != 0: raise RuntimeError('exit %s' % p.returncode)
            j['result'] = {'files': files_of(j['id'])}; j['status'] = 'done'
        except Exception as e:
            j['status'] = 'error'; j['error'] = str(e)[:500]
        j['finished'] = time.time()
threading.Thread(target=worker, daemon=True).start()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n = int(self.headers.get('Content-Length') or 0); 
        try: return json.loads(self.rfile.read(n) or b'{}')
        except Exception: return {}
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query)); p = u.path
        if p == '/health':
            ff = shutil.which(os.environ.get('FFMPEG', 'ffmpeg')) or (os.environ.get('FFMPEG') if os.path.exists(os.environ.get('FFMPEG', '')) else None)
            L = lines()
            return self.send(200, {'ok': bool(L), 'ffmpeg': bool(ff), 'skia': _has('skia'), 'pil': _has('PIL'), 'python': sys.version.split()[0], 'lines': L, 'queue': Q.qsize(), 'busy': any(j['status'] == 'rendering' for j in JOBS.values())})
        m = re.match(r'^/job/([\w.-]+)$', p)
        if m: j = JOBS.get(m[1]); return self.send(200 if j else 404, dict(j, ok=j['status'] != 'error') if j else {'ok': False, 'error': 'no job'})
        if p == '/stock':
            items = []
            for jid in sorted(os.listdir(OUT)):
                if JOBS.get(jid, {}).get('status') in ('queued', 'rendering'): continue
                for f in files_of(jid):
                    if not q.get('line') or f['line'] == q['line']: items.append(f)
            return self.send(200, {'ok': True, 'items': items})
        m = re.match(r'^/file/([\w.-]+)$', p)
        if m:
            f = os.path.join(OUT, safe(m[1]), safe(q.get('file')))
            if not os.path.isfile(f): return self.send(404, {'ok': False, 'error': 'no file'})
            self.send_response(200); self.send_header('Content-Type', 'image/jpeg' if f.endswith('.jpg') else 'video/mp4'); self.send_header('Content-Length', str(os.path.getsize(f))); self.end_headers()
            with open(f, 'rb') as fh: shutil.copyfileobj(fh, self.wfile)
            return
        return self.send(404, {'ok': False, 'error': 'not found'})
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path; b = self.body()
        if p == '/job':
            line = b.get('line')
            if line not in lines(): return self.send(400, {'ok': False, 'error': 'line not installed: %s' % line})
            if line == 'drawcute' and not os.path.exists(os.path.join(HERE, 'drawcute', 'lib', 'topics', safe(b.get('topic')).replace('-', '_') + '.py')): return self.send(400, {'ok': False, 'error': 'no drawing file for topic'})
            jid = safe(b.get('id') or '%s_%d' % (line, time.time()))
            j = {'id': jid, 'line': line, 'topic': b.get('topic'), 'episode': b.get('episode'), 'next': b.get('next'), 'spec': b, 'status': 'queued', 'queued': time.time()}
            JOBS[jid] = j; Q.put(j); return self.send(202, {'ok': True, 'id': jid, 'status': 'queued', 'position': Q.qsize()})
        if p == '/put':
            f = os.path.join(OUT, safe(b.get('id')), safe(b.get('file')))
            if not os.path.isfile(f): return self.send(404, {'ok': False, 'error': 'no file'})
            if not str(b.get('url', '')).startswith('https://'): return self.send(400, {'ok': False, 'error': 'https url required'})
            size = os.path.getsize(f)
            with open(f, 'rb') as fh:
                rq = urllib.request.Request(b['url'], data=fh, method=b.get('method') or 'PUT', headers=dict(b.get('headers') or {}, **{'Content-Length': str(size)}))
                try:
                    with urllib.request.urlopen(rq, timeout=1800) as r: return self.send(200, {'ok': 200 <= r.status < 300, 'status': r.status, 'size': size})
                except urllib.error.HTTPError as e: return self.send(200, {'ok': False, 'status': e.code, 'size': size})
        if p == '/cleanup':
            d = os.path.join(OUT, safe(b.get('id'))); f = os.path.join(d, safe(b.get('file'))); n = 0
            if b.get('file') and os.path.isfile(f): os.remove(f); n = 1
            if os.path.isdir(d) and not [x for x in os.listdir(d) if x.endswith('.mp4')]: shutil.rmtree(d, ignore_errors=True)
            return self.send(200, {'ok': True, 'removed': n})
        return self.send(404, {'ok': False, 'error': 'not found'})
if __name__ == '__main__':
    print('kids-render on http://%s:%d lines=%s' % (HOST, PORT, lines()), flush=True)
    http.server.ThreadingHTTPServer((HOST, PORT), H).serve_forever()
