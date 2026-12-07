"""kids-render: local render service for the kids [Line] workflows (127.0.0.1:3942, same pattern as quran-render 3941).
Lines: drawcute (port of the Draw Cute skia pipeline: 1 long lesson + 5 Shorts + thumbnail per topic). 'sensory' (v2 Episode-1 look, sprites in sensory/assets_pack_*.json) is listed only once
a renderer is installed in ./sensory (render_episode.py). One job at a time; each job runs ffmpeg with -threads 2.
GET /health · POST /job {id,line,topic,next} · GET /job/<id> · GET /stock?line= · GET /file/<id>?file= · POST /put {id,file,url,headers}
POST /cleanup {id,file}
Asset library (v3): POST /asset {kind:'char'|'world', key, url|b64, meta} -> saves the generated image under ASSETS/sensory/<kind>/,
  makes a transparent cutout for characters (rembg if installed, else light-background key + soft edge), writes provenance.json.
  GET /assets -> list with provenance. POST /music {file, url|b64, title, artist, license, attribution, source} -> MUSIC_LIB + manifest.json;
  GET /music -> manifest (YouTube Audio Library tracks only; use on YouTube)."""
import http.server, json, os, sys, threading, subprocess, queue, time, re, urllib.request, urllib.parse, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get('KR_PORT', '3942')); HOST = os.environ.get('KR_HOST', '127.0.0.1')
OUT = os.environ.get('KR_OUT') or os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)
PY = sys.executable
ASSETS = os.environ.get('KR_ASSETS') or os.path.join(os.path.dirname(OUT), 'assets'); MUSIC_LIB = os.environ.get('KR_MUSIC') or os.path.join(os.path.dirname(OUT), 'music', 'library')
def _music_n():
    p = os.path.join(MUSIC_LIB, 'manifest.json')
    if not os.path.exists(p): return 0
    try:
        m = json.load(open(p, encoding='utf-8'))
        if isinstance(m, dict): m = m.get('tracks') or []
        return len(m) if isinstance(m, list) else 0
    except Exception:
        return 0
def _fetch(b):
    import base64
    if b.get('b64'): return base64.b64decode(b['b64'])
    u = str(b.get('url') or '')
    if not u.startswith('https://'): raise ValueError('https url or b64 required')
    with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'kids-render/3.2'}), timeout=120) as r: return r.read()
def cutout(src, dst):
    from PIL import Image, ImageFilter
    im = Image.open(src).convert('RGB')
    try:
        if os.environ.get('KR_REMBG') != '1': raise RuntimeError('rembg off')   # VPS RAM is tight: opt-in only, small u2netp model
        import rembg; a = rembg.remove(im, session=rembg.new_session('u2netp'), only_mask=True); how = 'rembg-u2netp'
    except Exception:
        import numpy as np
        from PIL import ImageDraw
        x = np.asarray(im).astype(np.float32); h, w = x.shape[:2]
        # background model: per-channel quadratic surface fitted to the border pixels (handles the studio gradient / lighter floor)
        bw = 8; ys, xs = np.mgrid[0:h, 0:w]; bm = np.zeros((h, w), bool); bm[:bw] = bm[-bw:] = True; bm[:, :bw] = bm[:, -bw:] = True
        X = lambda yy, xx: np.stack([np.ones_like(xx), xx, yy, xx * xx, yy * yy, xx * yy], -1) / 1.0
        yn, xn = ys / h, xs / w; A = X(yn[bm], xn[bm]); bg = np.stack([(X(yn, xn) @ np.linalg.lstsq(A, x[..., c][bm], rcond=None)[0]) for c in range(3)], -1)
        d = np.sqrt(((x - bg) ** 2).sum(2))
        mx, mn = x.max(2), x.min(2); sat = (mx - mn) / np.maximum(mx, 1); lum = x.mean(2); blum = bg.mean(2)
        shadow = (sat < 0.10) & (lum < blum - 4) & (d < 75)                   # neutral grey floor shadow, darker than the backdrop
        cand = Image.fromarray(np.where((d < 26) | shadow, 255, 0).astype('uint8')).copy()   # bg-like pixels (copy: writable for floodfill)
        for k in range(0, w, 12):
            for yy in (0, h - 1):
                if cand.getpixel((k, yy)) == 255: ImageDraw.floodfill(cand, (k, yy), 128)
        for k in range(0, h, 12):
            for xx in (0, w - 1):
                if cand.getpixel((xx, k)) == 255: ImageDraw.floodfill(cand, (xx, k), 128)
        bgc = np.asarray(cand) == 128                                         # only bg CONNECTED to the border is removed (eye sparkles, gloves stay)
        soft = np.clip((d - 14) / 16, 0, 1); a = np.where(bgc, 0, 255).astype(np.float32)
        a = np.where(bgc, soft * 255 * (d > 22), a)                            # soft edge band
        a = Image.fromarray(a.astype('uint8')).filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.GaussianBlur(0.8)); how = 'bg-key'
    rgba = im.copy(); rgba.putalpha(a); bb = rgba.getbbox()
    if bb: rgba = rgba.crop(bb)
    rgba.save(dst); return how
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
            spec = j.get('spec') or j
            only = str(spec.get('only') or 'long,shorts,thumb')
            allowed = {'long','shorts','thumb','stills','text','all'}
            parts = [x.strip() for x in only.split(',') if x.strip() in allowed]
            if not parts: parts = ['long','shorts','thumb']
            req = spec.get('requireLibrary')
            if req is None: req = True
            env['KR_REQUIRE_LIBRARY'] = '1' if req else '0'
            cmd = [PY, os.path.join(HERE, 'drawcute', 'make_lesson.py'), j['topic'], '--workers', '2', '--only', ','.join(parts),
                   '--require-library' if req else '--no-require-library'] + (['--next', j['next']] if j.get('next') else [])
        else:
            cmd = [PY, os.path.join(HERE, 'sensory', 'render_episode.py'), json.dumps(j.get('spec') or {}), d]
            env['PYTHONIOENCODING'] = 'utf-8'
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=6 * 3600)
            j['log'] = (p.stdout or '')[-1500:] + (p.stderr or '')[-1500:]
            if p.returncode != 0: raise RuntimeError('exit %s' % p.returncode)
            j['result'] = {'files': files_of(j['id'])}; j['status'] = 'done'
            mf = os.path.join(d, '_music.json')
            if os.path.exists(mf):
                try: j['result']['music'] = json.load(open(mf, encoding='utf-8'))
                except Exception: pass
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
            return self.send(200, {'ok': bool(L), 'ffmpeg': bool(ff), 'skia': _has('skia'), 'pil': _has('PIL'), 'python': sys.version.split()[0], 'lines': L, 'v': '3.2', 'assets': len(json.load(open(os.path.join(ASSETS, 'sensory', 'provenance.json'), encoding='utf-8'))) if os.path.exists(os.path.join(ASSETS, 'sensory', 'provenance.json')) else 0, 'music_tracks': _music_n(), 'queue': Q.qsize(), 'busy': any(j['status'] == 'rendering' for j in JOBS.values())})
        m = re.match(r'^/job/([\w.-]+)$', p)
        if m: j = JOBS.get(m[1]); return self.send(200 if j else 404, dict(j, ok=j['status'] != 'error') if j else {'ok': False, 'error': 'no job'})
        if p == '/stock':
            items = []
            for jid in sorted(os.listdir(OUT)):
                if JOBS.get(jid, {}).get('status') in ('queued', 'rendering'): continue
                for f in files_of(jid):
                    if not q.get('line') or f['line'] == q['line']: items.append(f)
            return self.send(200, {'ok': True, 'items': items})
        if p == '/assets':
            pf = os.path.join(ASSETS, 'sensory', 'provenance.json')
            return self.send(200, {'ok': True, 'items': json.load(open(pf, encoding='utf-8')) if os.path.exists(pf) else []})
        if p == '/music':
            mf = os.path.join(MUSIC_LIB, 'manifest.json')
            return self.send(200, {'ok': True, 'dir': MUSIC_LIB, 'tracks': json.load(open(mf, encoding='utf-8')) if os.path.exists(mf) else []})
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
        if p == '/asset':
            try:
                kind = 'char' if b.get('kind') == 'char' else 'world'; key = safe(b.get('key')); d = os.path.join(ASSETS, 'sensory', kind); os.makedirs(d, exist_ok=True)
                raw = _fetch(b); ver = time.strftime('%Y%m%d_%H%M%S'); src = os.path.join(d, '%s_%s_raw.img' % (key, ver)); open(src, 'wb').write(raw)
                from PIL import Image; im = Image.open(src); w, h = im.size; out = {'kind': kind, 'key': key, 'raw': os.path.basename(src), 'size': [w, h], 'saved': time.strftime('%Y-%m-%dT%H:%M:%S'), 'meta': b.get('meta') or {}}
                if kind == 'char': cp = os.path.join(d, '%s_%s.png' % (key, ver)); out['cutout'] = os.path.basename(cp); out['cutout_method'] = cutout(src, cp)
                else: wp = os.path.join(d, '%s_%s.jpg' % (key, ver)); im.convert('RGB').save(wp, quality=92); out['plate'] = os.path.basename(wp)
                pf = os.path.join(ASSETS, 'sensory', 'provenance.json'); L = json.load(open(pf, encoding='utf-8')) if os.path.exists(pf) else []
                L.append(out); json.dump(L, open(pf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                return self.send(200, dict(out, ok=True))
            except Exception as e: return self.send(200, {'ok': False, 'error': str(e)[:300]})
        if p == '/music':
            try:
                fn = safe(b.get('file')); 
                if not fn.lower().endswith('.mp3'): return self.send(400, {'ok': False, 'error': 'mp3 file name required'})
                src = str(b.get('source', '')).lower().strip()
                lic = str(b.get('license') or b.get('licence') or '')
                if src != 'youtube audio library': return self.send(400, {'ok': False, 'error': 'only YouTube Audio Library tracks'})
                needs_attr = ('creative commons' in lic.lower() or 'cc-by' in lic.lower() or 'attribution required' in lic.lower() or 'attribution needed' in lic.lower()) and 'no attribution' not in lic.lower() and 'does not require' not in lic.lower()
                no_attr = ('no attribution' in lic.lower() or 'doesn\'t require attribution' in lic.lower() or 'does not require attribution' in lic.lower() or 'standard youtube' in lic.lower() or 'standard licence' in lic.lower() or 'standard license' in lic.lower())
                if needs_attr or not no_attr: return self.send(400, {'ok': False, 'error': 'only YouTube Audio Library tracks whose licence does not require attribution (record the exact Studio licence text)'})
                if not b.get('page') and not b.get('studio_link'): return self.send(400, {'ok': False, 'error': 'page or studio_link (Studio/Audio Library URL) required for the manifest'})
                os.makedirs(MUSIC_LIB, exist_ok=True); open(os.path.join(MUSIC_LIB, fn), 'wb').write(_fetch(b))
                mf = os.path.join(MUSIC_LIB, 'manifest.json'); L = [t for t in (json.load(open(mf, encoding='utf-8')) if os.path.exists(mf) else []) if t.get('file') != fn]
                rec = {k: b.get(k) for k in ('file', 'title', 'artist', 'license', 'licence', 'attribution', 'source', 'mood', 'bpm', 'page', 'studio_link', 'download_date')}
                rec['file'] = fn; rec['source'] = 'YouTube Audio Library'; rec['added'] = time.strftime('%Y-%m-%d'); rec['download_date'] = rec.get('download_date') or rec['added']
                rec['attribution'] = rec.get('attribution') or 'none — licence does not require attribution'
                L.append({k: v for k, v in rec.items() if v})
                json.dump(L, open(mf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1); return self.send(200, {'ok': True, 'tracks': len(L), 'file': fn})
            except Exception as e: return self.send(200, {'ok': False, 'error': str(e)[:300]})
        if p == '/cleanup':
            d = os.path.join(OUT, safe(b.get('id'))); f = os.path.join(d, safe(b.get('file'))); n = 0
            if b.get('file') and os.path.isfile(f): os.remove(f); n = 1
            if os.path.isdir(d) and not [x for x in os.listdir(d) if x.endswith('.mp4')]: shutil.rmtree(d, ignore_errors=True)
            return self.send(200, {'ok': True, 'removed': n})
        return self.send(404, {'ok': False, 'error': 'not found'})
if __name__ == '__main__':
    print('kids-render on http://%s:%d lines=%s' % (HOST, PORT, lines()), flush=True)
    http.server.ThreadingHTTPServer((HOST, PORT), H).serve_forever()
