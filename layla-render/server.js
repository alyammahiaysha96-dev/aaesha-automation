// layla-render: Layla Hart line render service for n8n (127.0.0.1:3944 only). Separate from quran-render (3941). pm2 pattern.
// POST /layla {probe:true} -> capability check   POST /layla {id, hook, beats[], caption, voiceover?, voice?, stills?, durationSec} -> 202 job
// GET /job/:id   GET /file/:id[?kind=cover]   POST /put {id,kind,url,headers}   POST /cleanup {id}   GET /health
'use strict';
const http = require('http'), fs = require('fs'), path = require('path'), https = require('https');
const { spawnSync } = require('child_process');
const L = require('./layla.js');
const PORT = +process.env.LR_PORT || 3944, HOST = '127.0.0.1', TOKEN = process.env.LR_TOKEN || '';
const OUTD = process.env.LR_OUT || path.join(__dirname, 'out');
const jobs = new Map(); const queue = []; let busy = false;
const send = (res, code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(obj)); };
const body = (req) => new Promise((ok) => { let d = ''; req.on('data', (c) => { d += c; if (d.length > 2e6) req.destroy(); }); req.on('end', () => { try { ok(d ? JSON.parse(d) : {}); } catch (e) { ok({}); } }); });
async function pump() { if (busy || !queue.length) return; busy = true; const j = queue.shift(); j.status = 'rendering'; j.started = Date.now();
  try { j.result = await L.render(Object.assign({}, j.spec, { id: j.id })); j.status = 'done'; } catch (e) { j.status = 'error'; j.error = String(e.message || e).slice(0, 2000); }
  j.finished = Date.now(); busy = false; setImmediate(pump); }
const fileFor = (id, kind) => { const f = path.join(OUTD, String(id).replace(/[^\w.-]/g, '_') + (kind === 'cover' ? '_cover.jpg' : '.mp4')); return fs.existsSync(f) ? f : null; };
const putFile = (f, url, headers, method) => new Promise((ok, bad) => { const u = new URL(url); const size = fs.statSync(f).size;
  const rq = https.request({ method: method || 'PUT', hostname: u.hostname, path: u.pathname + u.search, headers: Object.assign({ 'Content-Length': size }, headers || {}) }, (r) => { let d = ''; r.on('data', (c) => { d += c; }); r.on('end', () => ok({ status: r.statusCode, body: d.slice(0, 1000), size })); });
  rq.on('error', bad); fs.createReadStream(f).pipe(rq); });
http.createServer(async (req, res) => {
  try {
    if (TOKEN && req.headers['x-lr-token'] !== TOKEN) return send(res, 401, { ok: false, error: 'unauthorized' });
    const u = new URL(req.url, 'http://x'), p = u.pathname; let m;
    if (p === '/health') { const v = spawnSync(process.env.FFMPEG || 'ffmpeg', ['-hide_banner', '-filters'], { encoding: 'utf8', windowsHide: true }); const t = spawnSync(process.env.EDGE_TTS || 'edge-tts', ['--list-voices'], { encoding: 'utf8', windowsHide: true, timeout: 20000 });
      return send(res, 200, { ok: v.status === 0, service: 'layla-render', ffmpeg: v.status === 0, libass: /\bass\b/.test(v.stdout || ''), tts: t.status === 0 && /ar-AE-FatimaNeural/.test(t.stdout || ''), stills: L.library().length, queue: queue.length, busy }); }
    if (p === '/layla' && req.method === 'POST') { const spec = await body(req);
      if (spec.probe) return send(res, 200, { ok: true, probe: true, method: 'ffmpeg-motion-fallback', stills: L.library().length });
      try { L.plan(spec); } catch (e) { return send(res, 400, { ok: false, error: e.message }); }
      const id = String(spec.id || 'layla_' + Date.now().toString(36)).replace(/[^\w.-]/g, '_'); const j = { id, spec, status: 'queued', queued: Date.now() }; jobs.set(id, j); queue.push(j); pump();
      return send(res, 202, { ok: true, id, status: j.status, position: queue.length }); }
    if ((m = p.match(/^\/job\/([\w.-]+)$/))) { const j = jobs.get(m[1]); return j ? send(res, 200, Object.assign({ ok: j.status !== 'error' }, j)) : send(res, 404, { ok: false, error: 'no job' }); }
    if ((m = p.match(/^\/file\/([\w.-]+)$/))) { const f = fileFor(m[1], u.searchParams.get('kind')); if (!f) return send(res, 404, { ok: false, error: 'no file' }); res.writeHead(200, { 'Content-Type': f.endsWith('.jpg') ? 'image/jpeg' : 'video/mp4', 'Content-Length': fs.statSync(f).size }); return fs.createReadStream(f).pipe(res); }
    if (p === '/put' && req.method === 'POST') { const b = await body(req); const f = fileFor(b.id, b.kind); if (!f) return send(res, 404, { ok: false, error: 'no file' }); if (!/^https:\/\//.test(String(b.url || ''))) return send(res, 400, { ok: false, error: 'https url required' }); const r = await putFile(f, b.url, b.headers, b.method); return send(res, 200, Object.assign({ ok: r.status >= 200 && r.status < 300 }, r)); }
    if (p === '/cleanup' && req.method === 'POST') { const b = await body(req); let n = 0; for (const k of ['video', 'cover']) { const f = fileFor(String(b.id || ''), k); if (f) { fs.unlinkSync(f); n++; } } return send(res, 200, { ok: true, removed: n }); }
    return send(res, 404, { ok: false, error: 'not found' });
  } catch (e) { return send(res, 500, { ok: false, error: String(e.message || e) }); }
}).listen(PORT, HOST, () => console.log(`layla-render listening on http://${HOST}:${PORT}`));
