// sysd - tiny local maintenance helper for n8n on the Hyonix VPS (Node.js, no dependencies).
// Listens on 127.0.0.1 only (SYSD_PORT, default 3948). Every request except GET /health needs the hub key
// in the "x-hub-key" header (same key n8n workflows send to the Hub). The key is read at startup from
// SYSD_KEY_FILE (default C:\n8n\sysd\hub.key) or env SYSD_HUB_KEY; it is never logged or returned.
// Never restarts n8n and never reboots the VPS.
//   GET  /health              -> {ok, version, port, ram{freeMB,totalMB,usedPct}, disk{freeGB,totalGB}, keyConfigured}
//   GET  /pm2                 -> pm2 process list (name, status, restarts, memoryMB, uptimeSec)
//   POST /cleanup {dryRun?, rules?} -> deletes OLD files only (age limits enforced, min 24 h) under whitelisted folders
//   POST /guard {needMB?}     -> {ok, allow, freeMB, needMB}: call before a render; allow=false when free RAM < needMB
//   POST /restart {name}      -> pm2 restart of a whitelisted NON-n8n service only
'use strict';
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { execFile } = require('child_process');

const VERSION = '1.0.0';
const PORT = Number(process.env.SYSD_PORT || 3948);
const KEY_FILE = process.env.SYSD_KEY_FILE || 'C:\\n8n\\sysd\\hub.key';
const IS_WIN = process.platform === 'win32';
const MB = 1048576, GB = 1073741824;

function loadKey() {
  try { const k = fs.readFileSync(KEY_FILE, 'utf8').trim(); if (k) return k; } catch (e) {}
  return String(process.env.SYSD_HUB_KEY || '').trim();
}
const KEY = loadKey();
function keyOk(req) {
  if (!KEY) return false;
  const got = Buffer.from(String(req.headers['x-hub-key'] || ''));
  const want = Buffer.from(KEY);
  return got.length === want.length && crypto.timingSafeEqual(got, want);
}

const DEFAULT_RULES = IS_WIN
  ? [ { dir: 'C:\\render\\tmp', olderH: 24 }, { dir: 'C:\\n8n\\long-out', olderH: 48, ext: ['.mp4', '.jpg', '.png'] }, { dir: 'C:\\n8n\\quran-out', olderH: 48, ext: ['.mp4', '.jpg', '.png'] } ]
  : [ { dir: path.join(os.tmpdir(), 'sysd-test'), olderH: 24 } ];
const ALLOWED_ROOTS = DEFAULT_RULES.map(r => path.resolve(r.dir).toLowerCase());
const PM2_OK = new Set(['chatgpt-bridge', 'claude-bridge', 'quran-render', 'kids-render', 'layla-render', 'long-render', 'idris-render', 'local-llm', 'slides']);
const PM2_NEVER = /n8n/i;

function run(cmd, args, timeout) {
  return new Promise((resolve) => {
    const opts = { timeout: timeout || 60000, windowsHide: true, maxBuffer: 4 * MB };
    const c = IS_WIN ? 'cmd.exe' : cmd;
    const a = IS_WIN ? ['/c', cmd].concat(args) : args;
    execFile(c, a, opts, (err, stdout, stderr) => resolve({ code: err ? (err.code || 1) : 0, out: String(stdout || ''), err: String(stderr || '') }));
  });
}
async function pm2List() {
  const r = await run('pm2', ['jlist'], 30000);
  try {
    const txt = r.out.slice(r.out.indexOf('['));
    return JSON.parse(txt).map(p => ({ name: p.name, status: p.pm2_env && p.pm2_env.status, restarts: p.pm2_env && p.pm2_env.restart_time, memoryMB: p.monit ? Math.round(p.monit.memory / MB) : null, uptimeSec: p.pm2_env && p.pm2_env.pm_uptime ? Math.round((Date.now() - p.pm2_env.pm_uptime) / 1000) : null }));
  } catch (e) { return { error: ('pm2 jlist failed: ' + (r.err || r.out)).slice(0, 200) }; }
}
function ram() { const free = os.freemem(), total = os.totalmem(); return { freeMB: Math.round(free / MB), totalMB: Math.round(total / MB), usedPct: Math.round((1 - free / total) * 100) }; }
function disk() { try { const s = fs.statfsSync(IS_WIN ? 'C:\\' : '/'); return { freeGB: +(s.bavail * s.bsize / GB).toFixed(1), totalGB: +(s.blocks * s.bsize / GB).toFixed(1) }; } catch (e) { return { error: String(e.message).slice(0, 100) }; } }

function walk(dir, out) {
  let ents = [];
  try { ents = fs.readdirSync(dir, { withFileTypes: true }); } catch (e) { return out; }
  for (const en of ents) {
    const p = path.join(dir, en.name);
    if (en.isSymbolicLink()) continue;
    if (en.isDirectory()) walk(p, out);
    else if (en.isFile()) out.push(p);
  }
  return out;
}
function cleanup(body) {
  const dryRun = body.dryRun === true;
  const rules = Array.isArray(body.rules) && body.rules.length ? body.rules : DEFAULT_RULES;
  const res = { ok: true, dryRun, deleted: 0, wouldDelete: 0, freedMB: 0, dirs: {} };
  const now = Date.now();
  for (const r of rules) {
    const dir = path.resolve(String(r.dir || ''));
    const info = { olderH: Math.max(24, Number(r.olderH) || 24), files: 0, deleted: 0, freedMB: 0 };
    res.dirs[dir] = info;
    if (!ALLOWED_ROOTS.includes(dir.toLowerCase())) { info.skipped = 'not a whitelisted folder'; continue; }
    if (!fs.existsSync(dir)) { info.skipped = 'folder not found'; continue; }
    const exts = Array.isArray(r.ext) ? r.ext.map(x => String(x).toLowerCase()) : null;
    for (const f of walk(dir, [])) {
      if (exts && !exts.includes(path.extname(f).toLowerCase())) continue;
      let st; try { st = fs.statSync(f); } catch (e) { continue; }
      if (now - st.mtimeMs < info.olderH * 3600000) continue;
      info.files++;
      if (dryRun) { res.wouldDelete++; info.freedMB += st.size / MB; continue; }
      try { fs.unlinkSync(f); info.deleted++; res.deleted++; info.freedMB += st.size / MB; } catch (e) { info.errors = (info.errors || 0) + 1; }
    }
    info.freedMB = +info.freedMB.toFixed(1);
    res.freedMB += info.freedMB;
  }
  res.freedMB = +res.freedMB.toFixed(1);
  return res;
}

function send(res, code, obj) { const b = Buffer.from(JSON.stringify(obj)); res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Content-Length': b.length }); res.end(b); }
function readBody(req) { return new Promise((resolve) => { let d = ''; req.on('data', c => { d += c; if (d.length > 65536) req.destroy(); }); req.on('end', () => { try { resolve(d ? JSON.parse(d) : {}); } catch (e) { resolve({}); } }); }); }

const server = http.createServer(async (req, res) => {
  const p = (req.url || '/').split('?')[0];
  try {
    if (req.method === 'GET' && p === '/health') return send(res, 200, { ok: true, service: 'sysd', version: VERSION, port: PORT, ram: ram(), disk: disk(), keyConfigured: !!KEY, at: new Date().toISOString() });
    if (!keyOk(req)) return send(res, KEY ? 401 : 503, { ok: false, error: KEY ? 'bad or missing x-hub-key' : 'hub key not configured' });
    if (req.method === 'GET' && p === '/pm2') return send(res, 200, { ok: true, pm2: await pm2List() });
    if (req.method === 'POST' && p === '/cleanup') return send(res, 200, cleanup(await readBody(req)));
    if (req.method === 'POST' && p === '/guard') {
      const b = await readBody(req); const needMB = Math.max(256, Number(b.needMB) || 1500); const m = ram();
      return send(res, 200, { ok: true, allow: m.freeMB >= needMB, freeMB: m.freeMB, needMB, totalMB: m.totalMB, reason: m.freeMB >= needMB ? 'enough free RAM' : 'low RAM: postpone render' });
    }
    if (req.method === 'POST' && p === '/restart') {
      const b = await readBody(req); const name = String(b.name || '');
      if (!name || PM2_NEVER.test(name) || !PM2_OK.has(name)) return send(res, 400, { ok: false, error: 'not allowed (n8n is never restarted; allowed: ' + [...PM2_OK].join(', ') + ')' });
      const r = await run('pm2', ['restart', name], 120000);
      return send(res, 200, { ok: r.code === 0, name, out: (r.out || r.err).slice(-300) });
    }
    return send(res, 404, { ok: false, error: 'not found' });
  } catch (e) { return send(res, 500, { ok: false, error: String(e.message || e).slice(0, 200) }); }
});
if (require.main === module) server.listen(PORT, '127.0.0.1', () => console.log('sysd ' + VERSION + ' on 127.0.0.1:' + PORT + ' keyConfigured=' + !!KEY));
module.exports = { server };
