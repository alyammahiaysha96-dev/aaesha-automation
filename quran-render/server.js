// Local render service for n8n (127.0.0.1 only). Same deploy pattern as the ChatGPT bridge (pm2).
'use strict';
const http = require('http'), fs = require('fs'), path = require('path'), https = require('https');
const { spawnSync } = require('child_process');
const crypto = require('crypto');
const R = require('./render.js'); const A = require('./ambience.js');
const PORT = +process.env.QR_PORT || 3941, HOST = process.env.QR_HOST || '127.0.0.1', TOKEN = process.env.QR_TOKEN || '';
const OUTD = process.env.QR_OUT || path.join(__dirname, 'out');
const jobs = new Map(); const queue = []; let busy = false;
// signed public links (for Instagram/Pinterest, which fetch media by URL): n8n proxies GET /webhook/media?id&kind&t -> /public/:id
const SECRET_FILE = path.join(process.env.QR_JOBS || path.join(__dirname, 'jobs'), '.public_secret');
function secret() { if (process.env.QR_PUBLIC_SECRET) return process.env.QR_PUBLIC_SECRET; try { return fs.readFileSync(SECRET_FILE, 'utf8').trim(); } catch (e) { fs.mkdirSync(path.dirname(SECRET_FILE), { recursive: true }); const k = crypto.randomBytes(24).toString('hex'); fs.writeFileSync(SECRET_FILE, k); return k; } }
const sign = (id, kind, exp) => crypto.createHmac('sha256', secret()).update(`${id}|${kind || 'video'}|${exp}`).digest('hex').slice(0, 32);
function send(res, code, obj) { const b = JSON.stringify(obj); res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' }); res.end(b); }
function body(req) { return new Promise((ok) => { let d = ''; req.on('data', (c) => { d += c; if (d.length > 1e6) req.destroy(); }); req.on('end', () => { try { ok(d ? JSON.parse(d) : {}); } catch (e) { ok({}); } }); }); }
async function pump() {
  if (busy || !queue.length) return; busy = true;
  const j = queue.shift(); j.status = 'rendering'; j.started = Date.now();
  try { j.result = await (j.line === 'ambience' ? A : R).render(Object.assign({}, j.spec, { id: j.id })); j.status = 'done'; }
  catch (e) { j.status = 'error'; j.error = String(e.message || e).slice(0, 2000); }
  j.finished = Date.now(); busy = false; setImmediate(pump);
}
function fileFor(id, kind) { const f = path.join(OUTD, id.replace(/[^\w.-]/g, '_') + ({ cover: '_cover.jpg', thumb: '_thumb.jpg', short: '_short.mp4' }[kind] || '.mp4')); return fs.existsSync(f) ? f : null; }
function putFile(f, url, headers, method) {
  return new Promise((ok, bad) => {
    const u = new URL(url); const size = fs.statSync(f).size;
    const rq = https.request({ method: method || 'PUT', hostname: u.hostname, path: u.pathname + u.search, headers: Object.assign({ 'Content-Length': size }, headers || {}) }, (r) => {
      let d = ''; r.on('data', (c) => { d += c; }); r.on('end', () => ok({ status: r.statusCode, body: d.slice(0, 2000), size }));
    });
    rq.on('error', bad); fs.createReadStream(f).pipe(rq);
  });
}
const server = http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://x'); const p = u.pathname;
    let pm;
    if ((pm = p.match(/^\/public\/([\w.-]+)$/))) { // no x-qr-token: protected by an expiring HMAC instead
      const kind = u.searchParams.get('kind') || 'video', exp = +u.searchParams.get('exp') || 0, t = u.searchParams.get('t') || '';
      if (!exp || exp < Date.now() / 1000 || t.length !== 32 || !crypto.timingSafeEqual(Buffer.from(t), Buffer.from(sign(pm[1], kind, exp)))) return send(res, 403, { ok: false, error: 'bad or expired link' });
      const f = fileFor(pm[1], kind); if (!f) return send(res, 404, { ok: false, error: 'no file' });
      res.writeHead(200, { 'Content-Type': f.endsWith('.jpg') ? 'image/jpeg' : 'video/mp4', 'Content-Length': fs.statSync(f).size }); return fs.createReadStream(f).pipe(res);
    }
    if (TOKEN && req.headers['x-qr-token'] !== TOKEN) return send(res, 401, { ok: false, error: 'unauthorized' });
    if (p === '/health') {
      const v = spawnSync(process.env.FFMPEG || 'ffmpeg', ['-hide_banner', '-filters'], { encoding: 'utf8', windowsHide: true });
      const ok = v.status === 0;
      return send(res, 200, { ok, ffmpeg: ok, libass: ok && /\bass\b/.test(v.stdout), surahs: R.listSurahs().length, backgrounds: R.backgrounds().length, queue: queue.length, busy });
    }
    if (p === '/queue') return send(res, 200, { ok: true, items: R.queueShorts() });
    if (p === '/library') { return send(res, 200, { ok: true, surahs: R.listSurahs().map((n) => { const s = R.loadSurah(n); return { surah: n, name: s.name, en: s.en, ayahs: s.ayahs, units: s.units.length, minSim: s.report.min_sim, license: s.audio.license }; }) }); }
    if (p === '/ambience' && req.method === 'POST') { // Relaxing Ambience line: {imageUrl|clipUrl, sound, hours, thumbText, thumbSub, shortHook, endCard, cropX, flicker}
      const spec = await body(req);
      if (!spec.imageUrl && !spec.clipUrl) return send(res, 400, { ok: false, error: 'imageUrl or clipUrl required' });
      if (spec.sound && !A.RECIPES[spec.sound]) return send(res, 400, { ok: false, error: 'sound must be ' + Object.keys(A.RECIPES).join('|') });
      const id = String(spec.id || 'amb_' + (spec.sound || 'rain') + '_' + Date.now().toString(36)).replace(/[^\w.-]/g, '_');
      const j = { id, spec, line: 'ambience', status: 'queued', queued: Date.now() }; jobs.set(id, j); queue.push(j); pump();
      return send(res, 202, { ok: true, id, status: j.status, position: queue.length });
    }
    if (p === '/render' && req.method === 'POST') {
      const spec = await body(req);
      const id = String(spec.id || `${spec.format || 'short'}_${spec.surah}_${spec.from}_${spec.to || spec.from}_${Date.now().toString(36)}`).replace(/[^\w.-]/g, '_');
      try { R.plan(Object.assign({ to: spec.from }, spec, { surah: +spec.surah, from: +spec.from, to: +(spec.to || spec.from) }), R.PRESET[spec.format || 'short']); } catch (e) { return send(res, 400, { ok: false, error: e.message }); }
      const j = { id, spec, status: 'queued', queued: Date.now() }; jobs.set(id, j); queue.push(j); pump();
      return send(res, 202, { ok: true, id, status: j.status, position: queue.length });
    }
    let m;
    if ((m = p.match(/^\/job\/([\w.-]+)$/))) { const j = jobs.get(m[1]); return j ? send(res, 200, Object.assign({ ok: j.status !== 'error' }, j)) : send(res, 404, { ok: false, error: 'no job' }); }
    if ((m = p.match(/^\/file\/([\w.-]+)$/))) {
      const f = fileFor(m[1], u.searchParams.get('kind')); if (!f) return send(res, 404, { ok: false, error: 'no file' });
      res.writeHead(200, { 'Content-Type': f.endsWith('.jpg') ? 'image/jpeg' : 'video/mp4', 'Content-Length': fs.statSync(f).size }); return fs.createReadStream(f).pipe(res);
    }
    if (p === '/sign' && req.method === 'POST') { const b = await body(req); const id = String(b.id || '').replace(/[^\w.-]/g, '_'), kind = b.kind || 'video'; if (!fileFor(id, kind)) return send(res, 404, { ok: false, error: 'no file' }); const exp = Math.floor(Date.now() / 1000) + (+b.ttl || 6 * 3600); return send(res, 200, { ok: true, id, kind, exp, t: sign(id, kind, exp), query: `id=${id}&kind=${kind}&exp=${exp}&t=${sign(id, kind, exp)}` }); }
    if (p === '/put' && req.method === 'POST') { // stream a rendered file to a presigned upload URL (BulkPublish R2 / TikTok upload_url)
      const b = await body(req); const f = fileFor(String(b.id || ''), b.kind); if (!f) return send(res, 404, { ok: false, error: 'no file' });
      if (!/^https:\/\//.test(String(b.url || ''))) return send(res, 400, { ok: false, error: 'https url required' });
      const r = await putFile(f, b.url, b.headers, b.method); return send(res, 200, Object.assign({ ok: r.status >= 200 && r.status < 300 }, r));
    }
    if (p === '/cleanup' && req.method === 'POST') { const b = await body(req); let n = 0; for (const k of ['video', 'cover', 'thumb', 'short']) { const f = fileFor(String(b.id || ''), k); if (f) { fs.unlinkSync(f); n++; } } return send(res, 200, { ok: true, removed: n }); }
    return send(res, 404, { ok: false, error: 'not found' });
  } catch (e) { return send(res, 500, { ok: false, error: String(e.message || e) }); }
});
server.listen(PORT, HOST, () => console.log(`quran-render listening on http://${HOST}:${PORT}`));
