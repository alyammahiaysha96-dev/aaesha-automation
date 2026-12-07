"""idris-render: local render service for [Line] Idris & Sara (127.0.0.1:3947, same pattern as quran-render 3941 / kids-render 3942).
n8n sends ONE item from the fixed, source-checked bank; this service only voices (local Kokoro) and renders it. No AI text, no links.
GET /health · POST /job {id, item} · GET /job/<id> · GET /file/<id>?file= · POST /put {id, file, url, headers} · POST /cleanup {id, file}
One job at a time; ffmpeg -threads 2."""
import http.server, json, os, sys, threading, queue, time, re, urllib.request, urllib.parse, shutil, traceback, subprocess, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import render as R
PORT = int(os.environ.get('IR_PORT', '3947')); HOST = os.environ.get('IR_HOST', '127.0.0.1')
OUT = os.environ.get('IR_OUT') or os.path.join(HERE, 'out'); TMP = os.environ.get('IR_TMP') or os.path.join(HERE, 'tmp')
os.makedirs(OUT, exist_ok=True); os.makedirs(TMP, exist_ok=True)
PY = sys.executable
LOCK = threading.Lock(); Q = queue.Queue(); BUSY = {'id': None}
def safe(s): return re.sub(r'[^\w.-]', '_', str(s or ''))[:80]
def jpath(jid): return os.path.join(OUT, safe(jid))
def load(jid):
    p = os.path.join(jpath(jid), '_job.json')
    with LOCK:
        if not os.path.exists(p): return None
        with open(p, encoding='utf-8') as fh: return json.load(fh)
def save(j):
    with LOCK:
        os.makedirs(jpath(j['id']), exist_ok=True); p = os.path.join(jpath(j['id']), '_job.json')
        with open(p + '.tmp', 'w', encoding='utf-8') as fh: json.dump(j, fh, ensure_ascii=False)
        os.replace(p + '.tmp', p)
def worker():
    while True:
        jid = Q.get(); j = load(jid); BUSY['id'] = jid
        j['status'] = 'running'; j['started'] = time.time(); j['log'] = []; save(j)
        try:
            jf = os.path.join(TMP, safe(jid) + '.job.json'); rf = os.path.join(TMP, safe(jid) + '.res.json')
            json.dump({'item': j['item']}, open(jf, 'w', encoding='utf-8'), ensure_ascii=False)
            p = subprocess.run([PY, os.path.join(HERE, 'render.py'), jf, os.path.join(TMP, safe(jid)), jpath(jid), rf], capture_output=True, text=True, timeout=1800)
            res = json.load(open(rf, encoding='utf-8')) if os.path.exists(rf) else {'ok': False, 'error': 'render exited ' + str(p.returncode) + ': ' + (p.stderr or '')[-500:]}
            j['log'] = res.get('log') or []
            if res.get('ok'): r = res['result']; j.update(status='done', result=r, files=[r['file'], r['cover']])
            else: j.update(status='error', error=res.get('error'))
            for f in (jf, rf):
                if os.path.exists(f): os.remove(f)
        except Exception as e:
            j.update(status='error', error=(str(e) + ' | ' + traceback.format_exc()[-600:])[:900])
        j['ended'] = time.time(); save(j); BUSY['id'] = None
def health():
    ok_k = os.path.exists(os.path.join(R.MODELS, 'kokoro-v1.0.fp16.onnx')) and os.path.exists(os.path.join(R.MODELS, 'voices-v1.0.bin'))
    mods = all(importlib.util.find_spec(m) is not None for m in ('kokoro_onnx', 'soundfile', 'onnxruntime'))  # no import: keeps this server small
    ff = bool(shutil.which(R.FF) or os.path.exists(R.FF))
    fonts = os.path.isdir(R.FONTS) and any(f.lower().startswith('poppins') for f in os.listdir(R.FONTS))
    return {'ok': ok_k and mods and ff and fonts, 'line': 'idris', 'kokoroModel': ok_k, 'kokoroModules': mods, 'ffmpeg': ff, 'rubberband': R.has_rubberband() if ff else False,
            'fonts': fonts, 'busy': BUSY['id'], 'queued': Q.qsize(), 'python': sys.version.split()[0], 'version': '1.0'}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n = int(self.headers.get('Content-Length') or 0); return json.loads(self.rfile.read(n) or b'{}') if n else {}
    def do_GET(self):
        try: return self._get()
        except Exception as e:
            try: return self.send(500, {'ok': False, 'error': str(e)[:300]})
            except Exception: pass
    def _get(self):
        u = urllib.parse.urlparse(self.path); p = u.path
        if p == '/health': return self.send(200, health())
        if p.startswith('/job/'):
            j = load(p[5:])
            if not j: return self.send(404, {'ok': False, 'error': 'no job'})
            return self.send(200, {'ok': True, **{k: j.get(k) for k in ('id', 'status', 'result', 'error', 'files', 'log', 'created', 'started', 'ended')}})
        if p.startswith('/file/'):
            f = os.path.join(jpath(p[6:]), safe(urllib.parse.parse_qs(u.query).get('file', [''])[0]))
            if not os.path.isfile(f): return self.send(404, {'ok': False})
            self.send_response(200); self.send_header('Content-Type', 'video/mp4' if f.endswith('.mp4') else 'image/jpeg'); self.send_header('Content-Length', str(os.path.getsize(f))); self.end_headers()
            with open(f, 'rb') as fh: shutil.copyfileobj(fh, self.wfile)
            return
        return self.send(404, {'ok': False, 'error': 'not found'})
    def do_POST(self):
        try: return self._post()
        except Exception as e:
            try: return self.send(500, {'ok': False, 'error': str(e)[:300]})
            except Exception: pass
    def _post(self):
        p = urllib.parse.urlparse(self.path).path
        try: b = self.body()
        except Exception: return self.send(400, {'ok': False, 'error': 'bad json'})
        if p == '/job':
            jid = safe(b.get('id')); it = b.get('item') or {}
            if not jid or not it.get('key') or not it.get('lines') or len(it.get('stillUrls') or []) != 3: return self.send(400, {'ok': False, 'error': 'id + item{key,lines,stillUrls[3]} required'})
            old = load(jid)
            if old and old.get('status') in ('queued', 'running', 'done'): return self.send(200, {'ok': True, 'id': jid, 'status': old['status'], 'existing': True})
            save({'id': jid, 'item': it, 'status': 'queued', 'created': time.time()}); Q.put(jid)
            return self.send(200, {'ok': True, 'id': jid, 'status': 'queued'})
        if p == '/put':
            j = load(b.get('id')); f = os.path.join(jpath(b.get('id')), safe(b.get('file')))
            if not j or not os.path.isfile(f): return self.send(404, {'ok': False, 'error': 'no file'})
            u = str(b.get('url') or '')
            if not u.startswith('https://'): return self.send(400, {'ok': False, 'error': 'https url required'})
            try:
                data = open(f, 'rb').read()
                rq = urllib.request.Request(u, data=data, method='PUT', headers=dict(b.get('headers') or {}))
                with urllib.request.urlopen(rq, timeout=600) as r: st = r.status
                return self.send(200, {'ok': 200 <= st < 300, 'status': st, 'size': len(data)})
            except Exception as e: return self.send(200, {'ok': False, 'error': str(e)[:300]})
        if p == '/cleanup':
            d = jpath(b.get('id')); n = 0
            for f in ([safe(b.get('file'))] if b.get('file') else []):
                fp = os.path.join(d, f)
                if os.path.isfile(fp): os.remove(fp); n += 1
            if os.path.isdir(d) and not [x for x in os.listdir(d) if x.endswith('.mp4')]: shutil.rmtree(d, ignore_errors=True)
            return self.send(200, {'ok': True, 'removed': n})
        return self.send(404, {'ok': False, 'error': 'not found'})
if __name__ == '__main__':
    threading.Thread(target=worker, daemon=True).start()
    for d in os.listdir(OUT):  # requeue jobs interrupted by a restart
        j = load(d)
        if j and j.get('status') in ('queued', 'running'): j['status'] = 'queued'; save(j); Q.put(j['id'])
    print('idris-render on http://%s:%d %s' % (HOST, PORT, json.dumps(health())), flush=True)
    http.server.ThreadingHTTPServer((HOST, PORT), H).serve_forever()
