// Quran video renderer: CC0 aligned recitation library + ffmpeg/libass (CPU only, no GPU, no AI).
// Matches the channel's previous formats: Shorts (1080x1920, hook pill, paged Uthmani text in sync,
// gold key phrase, surah/ayah ref, gold progress bar) and Long (1920x1080 static mushaf-style pages).
'use strict';
const fs = require('fs'), path = require('path'), https = require('https'), crypto = require('crypto');
const { spawn } = require('child_process');
const ROOT = __dirname;
const CACHE = process.env.QR_CACHE || path.join(ROOT, 'cache');
const JOBS = process.env.QR_JOBS || path.join(ROOT, 'jobs');
const OUTD = process.env.QR_OUT || path.join(ROOT, 'out');
const FFMPEG = process.env.FFMPEG || 'ffmpeg';
const THREADS = String(process.env.QR_THREADS || 2);
const UA = 'aaesha-quran-render/1.0 (+https://github.com/alyammahiaysha96-dev/aaesha-automation)';
for (const d of [CACHE, JOBS, OUTD]) fs.mkdirSync(d, { recursive: true });

const AR = '٠١٢٣٤٥٦٧٨٩';
const an = (n) => String(n).split('').map((c) => AR[+c]).join('');
const WAQF = /[\u06D6-\u06DB]$/;
const norm = (t) => {
  t = t.replace(/[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]/g, '');
  for (const [x, y] of [['ٱ', 'ا'], ['أ', 'ا'], ['إ', 'ا'], ['آ', 'ا'], ['ى', 'ي'], ['ة', 'ه'], ['ؤ', 'و'], ['ئ', 'ي'], ['ء', '']]) t = t.split(x).join(y);
  return t.replace(/[^\u0621-\u064A]/g, '');
};
let LIB = null;
function lib() { if (!LIB) LIB = JSON.parse(fs.readFileSync(path.join(ROOT, 'library.json'), 'utf8')); return LIB; }
function loadSurah(n) { const s = lib().surahs[String(+n)]; if (!s) throw new Error('surah ' + n + ' not in aligned CC0 library'); return s; }
const listSurahs = () => Object.keys(lib().surahs).map(Number).sort((a, b) => a - b);
const backgrounds = () => lib().backgrounds;
const queueShorts = () => lib().queue_shorts || [];

function download(url, dest, sha1) {
  return new Promise((resolve, reject) => {
    if (fs.existsSync(dest) && (!sha1 || sha1File(dest) === sha1)) return resolve(dest);
    const tmp = dest + '.part';
    const get = (u, hops) => https.get(u, { headers: { 'User-Agent': UA } }, (r) => {
      if ([301, 302, 303, 307, 308].includes(r.statusCode) && hops < 6) { r.resume(); return get(new URL(r.headers.location, u).toString(), hops + 1); }
      if (r.statusCode !== 200) { r.resume(); return reject(new Error('download ' + r.statusCode + ' ' + u)); }
      const w = fs.createWriteStream(tmp); r.pipe(w);
      w.on('finish', () => w.close(() => {
        if (sha1 && sha1File(tmp) !== sha1) { fs.unlinkSync(tmp); return reject(new Error('sha1 mismatch ' + u)); }
        fs.renameSync(tmp, dest); resolve(dest);
      }));
      w.on('error', reject);
    }).on('error', reject);
    get(url, 0);
  });
}
function sha1File(f) { return crypto.createHash('sha1').update(fs.readFileSync(f)).digest('hex'); }
function run(args, cwd) {
  return new Promise((resolve, reject) => {
    const p = spawn(FFMPEG, args, { cwd, windowsHide: true });
    let err = ''; p.stderr.on('data', (d) => { err += d; if (err.length > 20000) err = err.slice(-10000); });
    p.on('error', reject);
    p.on('close', (c) => (c === 0 ? resolve(err) : reject(new Error('ffmpeg exit ' + c + ': ' + err.slice(-1500)))));
  });
}

const SPACE100 = 30;
// Measure ink width + right gap of every token with the SAME libass that renders the video (cached per surah).
function runOut(args) {
  return new Promise((resolve, reject) => {
    const p = spawn(FFMPEG, args, { windowsHide: true, cwd: CACHE }); const bufs = []; let err = '';
    p.stdout.on('data', (d) => bufs.push(d)); p.stderr.on('data', (d) => { err += d; });
    p.on('error', reject); p.on('close', (c) => (c === 0 ? resolve(Buffer.concat(bufs)) : reject(new Error('measure ffmpeg ' + c + ' ' + err.slice(-500)))));
  });
}
async function measure(tokens, key) {
  const f = path.join(CACHE, 'measure_' + key + '.json');
  const M = fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, 'utf8')) : {};
  const todo = [...new Set(tokens)].filter((t) => !M[t]);
  const RW = 1800, RH = 280, AX = 1700, B = 40;
  for (let i = 0; i < todo.length; i += B) {
    const part = todo.slice(i, i + B), H = part.length * RH;
    let a = header(RW, H);
    part.forEach((t, r) => { a += ev(0, 0, 5, 'Q', `{\\an6\\pos(${AX},${r * RH + RH / 2})\\fs${(100 * QR).toFixed(1)}\\bord0}` + esc(t)); });
    const af = path.join(CACHE, 'measure_tmp.ass'); fs.writeFileSync(af, '\ufeff' + a, 'utf8');
    const rel = (p) => path.relative(CACHE, p).split(path.sep).join('/');
    const raw = await runOut(['-v', 'error', '-f', 'lavfi', '-i', `color=c=black:s=${RW}x${H}`, '-frames:v', '1', '-vf', `ass=${rel(af)}:fontsdir=${rel(path.join(ROOT, 'fonts'))}`, '-f', 'rawvideo', '-pix_fmt', 'gray', 'pipe:1'].map(String)).catch(async (e) => { throw e; });
    part.forEach((t, r) => {
      let mn = RW, mx = -1;
      for (let y = r * RH; y < (r + 1) * RH; y++) { const o = y * RW; for (let x = 0; x < RW; x++) if (raw[o + x] > 40) { if (x < mn) mn = x; if (x > mx) mx = x; } }
      M[t] = mx < 0 ? { ink: 50, gap: 0 } : { ink: mx - mn + 1, gap: AX - mx };
    });
  }
  if (todo.length) fs.writeFileSync(f, JSON.stringify(M));
  return M;
}
const numStr = (n) => '\u200E﴾' + an(n) + '﴿';
function numTok(n, M) { const t = numStr(n); return { t, w: M && M[t] ? M[t].ink : 119 + 59 * String(n).length, g: M && M[t] ? M[t].gap : 0, num: true }; }
// libass font size = (winAscent+winDescent)/em * pixel em; convert from pixel-em sizes used in the old PIL renderer
const QR = 2.4336, KR_ = 2.157;
function wrap(tokens, fs, maxw) {
  const L = []; let cur = [], cw = 0;
  for (const k of tokens) {
    const w = k.w * fs / 100, add = cur.length ? SPACE100 * fs / 100 + w : w;
    if (cur.length && cw + add > maxw) { L.push(cur); cur = [k]; cw = w; } else { cur.push(k); cw += add; }
  }
  if (cur.length) L.push(cur);
  return L;
}
function chunkUnit(u, S, P) {
  const toks = u.w.map((t, i) => ({ t, w: S.M && S.M[t] ? S.M[t].ink : u.wd[i], g: S.M && S.M[t] ? S.M[t].gap : 0 }));
  if (wrap(toks, P.fsMid, P.maxw).length <= P.maxLines) return [{ toks, t0: u.s, t1: u.e }];
  let parts = null;
  for (let n = 2; n <= 8; n++) {
    const per = toks.length / n, cuts = [];
    for (let i = 1; i < n; i++) {
      const tgt = Math.round(i * per);
      const cand = []; for (let q = 1; q < toks.length; q++) if (WAQF.test(toks[q - 1].t) && Math.abs(q - tgt) <= toks.length / (2 * n)) cand.push(q);
      cuts.push(cand.length ? cand.sort((a, b) => Math.abs(a - tgt) - Math.abs(b - tgt))[0] : tgt);
    }
    const cs = [...new Set(cuts)].sort((a, b) => a - b), bounds = [0, ...cs, toks.length];
    parts = []; for (let i = 0; i < bounds.length - 1; i++) if (bounds[i + 1] > bounds[i]) parts.push(toks.slice(bounds[i], bounds[i + 1]));
    if (parts.every((p) => wrap(p, P.fsMid, P.maxw).length <= P.maxLines)) break;
  }
  const pz = S.pauses.filter((x) => x > u.s + 0.3 && x < u.e - 0.3);
  const tot = parts.reduce((a, p) => a + norm(p.map((k) => k.t).join('')).length, 0);
  const out = []; let acc = 0, t = u.s;
  parts.forEach((p, i) => {
    acc += norm(p.map((k) => k.t).join('')).length;
    let est = u.s + (u.e - u.s) * acc / tot;
    if (i < parts.length - 1 && pz.length) { const near = pz.reduce((a, b) => (Math.abs(b - est) < Math.abs(a - est) ? b : a)); if (Math.abs(near - est) < 2.5) est = near; }
    const e = i < parts.length - 1 ? est : u.e;
    out.push({ toks: p, t0: t, t1: e }); t = e;
  });
  return out;
}
function plan(spec, P, M) {
  const S = Object.assign({}, loadSurah(spec.surah), { M });
  const units = S.units.filter((u) => u.n >= spec.from && u.n <= spec.to && u.n > 0);
  if (spec.basmala && spec.from === 1 && spec.surah !== 9 && spec.surah !== 1) { const b = S.units.find((u) => u.n === 0); if (b) units.unshift(b); }
  if (!units.length) throw new Error('no ayat in range');
  const low = units.filter((u) => u.sim < 0.8);
  if (low.length && !spec.allowLowSim) throw new Error('alignment too weak for ayat ' + low.map((u) => u.n).join(',') + ' (sim<0.8)');
  const chunks = [];
  for (const u of units) { const cs = chunkUnit(u, S, P); cs.forEach((c, i) => { c.n = u.n; if (i === cs.length - 1 && u.n > 0) c.toks = [...c.toks, numTok(u.n, M)]; chunks.push(c); }); }
  const pages = []; let cur = null;
  for (const c of chunks) {
    if (cur && cur.ns[0] !== 0 && wrap([...cur.toks, ...c.toks], P.fsMid, P.maxw).length <= P.mergeLines && (c.t1 - cur.t0) < P.mergeSec) { cur.toks.push(...c.toks); cur.t1 = c.t1; cur.ns.push(c.n); }
    else { if (cur) pages.push(cur); cur = { toks: [...c.toks], t0: c.t0, t1: c.t1, ns: [c.n] }; }
  }
  pages.push(cur);
  const all = S.units, iA = all.indexOf(units[0]), iB = all.indexOf(units[units.length - 1]);
  let cs = units[0].s - 0.12; if (iA > 0) cs = Math.max(cs, all[iA - 1].e + 0.02); cs = Math.max(0, cs);
  let ce = units[units.length - 1].e + 0.45; if (iB < all.length - 1) ce = Math.min(ce, all[iB + 1].s - 0.05);
  const AUD = ce - cs, TOTAL = P.lead + AUD + P.tail;
  for (const p of pages) {
    p.s = Math.max(0, p.t0 - cs + P.lead);
    let fs = P.sizes.find((s) => wrap(p.toks, s, P.maxw).length <= (s >= P.fsBig ? P.bigLines : P.maxLines));
    if (!fs) fs = P.sizes[P.sizes.length - 1];
    p.fs = fs; p.lines = wrap(p.toks, fs, P.maxw);
  }
  pages[0].s = 0;
  const lastEnd = P.outro ? P.lead + AUD + 1.0 : TOTAL;
  pages.forEach((p, i) => { p.e = i + 1 < pages.length ? pages[i + 1].s : lastEnd; });
  if (spec.keyPhrase) {
    const G = []; pages.forEach((p) => p.lines.forEach((l) => l.forEach((k) => G.push(k))));
    const K = norm(spec.keyPhrase);
    outer: for (let i = 0; i < G.length; i++) {
      let acc = '';
      for (let j = i; j < Math.min(G.length, i + 16); j++) {
        acc += norm(G[j].t);
        if (acc === K) { for (let q = i; q <= j; q++) G[q].gold = true; break outer; }
        if (!K.startsWith(acc)) break;
      }
    }
  }
  const refTxt = 'سورة ' + S.name + ' • ' + (spec.from === spec.to ? 'آية ' + an(spec.from) : 'الآيات ' + an(spec.from) + '–' + an(spec.to));
  return { S, units, pages, cs, ce, AUD, TOTAL, refTxt };
}

const ts = (t) => { t = Math.max(0, t); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60; return h + ':' + String(m).padStart(2, '0') + ':' + s.toFixed(2).padStart(5, '0'); };
const esc = (s) => String(s).replace(/[{}\\]/g, '');
const WHITE = '&HFFFFFF&', GOLD = '&H78CDF0&', GOLDREF = '&H78C8E8&', CREAM = '&HDCF0FA&';
function rrect(w, h, r) { const k = r * 0.45; return `m ${r} 0 l ${w - r} 0 b ${w - k} 0 ${w} ${k} ${w} ${r} l ${w} ${h - r} b ${w} ${h - k} ${w - k} ${h} ${w - r} ${h} l ${r} ${h} b ${k} ${h} 0 ${h - k} 0 ${h - r} l 0 ${r} b 0 ${k} ${k} 0 ${r} 0`; }
function header(W, H) {
  return `[Script Info]\nScriptType: v4.00+\nPlayResX: ${W}\nPlayResY: ${H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\nYCbCr Matrix: None\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n` +
    `Style: Q,Scheherazade New,92,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00000000,-1,0,0,0,100,100,0,0,1,1.6,0,5,0,0,0,178\n` +
    `Style: QS,Scheherazade New,92,&H1A000000,&H1A000000,&H1A000000,&H00000000,-1,0,0,0,100,100,0,0,1,4,0,5,0,0,0,178\n` +
    `Style: K,Noto Kufi Arabic,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,178\n` +
    `Style: KM,Noto Kufi Arabic Medium,44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,178\n` +
    `Style: KR,Noto Kufi Arabic,34,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,178\n` +
    `Style: D,Arial,10,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n`;
}
const ev = (layer, s, e, style, text) => `Dialogue: ${layer},${ts(s)},${ts(e)},${style},,0,0,0,,${text}\n`;
// Each word is its own event positioned right-to-left by measured widths (same as the old PIL renderer):
// no bidi dependence on the libass version, per-word gold colour without inline tags.
function words(layer, s, e, lines, fs, cx, cy, lh, o) {
  o = o || {}; let a = ''; const sp = SPACE100 * fs / 100, y0 = cy - (lines.length - 1) * lh / 2;
  lines.forEach((l, li) => {
    const ws = l.map((k) => k.w * fs / 100), lw = ws.reduce((p, q) => p + q, 0) + sp * (l.length - 1);
    let x = cx + lw / 2; const y = y0 + li * lh;
    l.forEach((k, i) => {
      const col = o.color || (k.gold ? GOLD : WHITE);
      const tag = `{\\an6\\pos(${(x + (k.g || 0) * fs / 100).toFixed(1)},${y.toFixed(1)})\\fs${(fs * QR).toFixed(1)}${o.fad || ''}`;
      if (o.shadow !== false) a += ev(layer, s, e, 'QS', tag + `\\bord${o.sb || 4}\\blur${o.blur || 6}}` + esc(k.t));
      a += ev(layer + 1, s, e, 'Q', tag + `\\c${col}\\3c${col}\\bord${o.b || 1.6}}` + esc(k.t));
      x -= ws[i] + sp;
    });
  });
  return a;
}
function staticShort(spec, pl, T) {
  const W = 1080; let a = '';
  if (spec.hook) {
    const hw = Math.min(980, spec.hook.length * 0.525 * 60), bw = hw + 88, x0 = (W - bw) / 2;
    a += ev(2, 0, T, 'D', `{\\an7\\pos(${x0.toFixed(0)},250)\\p1\\1c&H000000&\\1a&H69&\\3c${GOLDREF}\\3a&H37&\\bord3\\shad0}${rrect(Math.round(bw), 122, 34)}{\\p0}`);
    a += ev(3, 0, T, 'K', `{\\pos(${W / 2},309)\\fs${(60 * KR_).toFixed(1)}}${esc(spec.hook)}`);
  }
  a += ev(3, 0, T, 'KM', `{\\pos(${W / 2},1395)\\fs${(44 * KR_).toFixed(1)}\\c${GOLDREF}}${esc(pl.refTxt)}`);
  a += ev(3, 0, T, 'KR', `{\\pos(${W / 2},1500)\\fs${(34 * KR_).toFixed(1)}\\alpha&H55&}تلاوة القرآن الكريم`);
  return a;
}
function assShort(pl, spec) {
  const W = 1080, H = 1920, CY = 860; let a = header(W, H) + staticShort(spec, pl, pl.TOTAL);
  pl.pages.forEach((p, i) => {
    const s = Math.max(0, p.s - 0.1), e = p.e + (i < pl.pages.length - 1 ? 0.2 : 0);
    const fi = i > 0 ? 220 : 0, fo = i < pl.pages.length - 1 ? 220 : 0;
    a += words(4, s, e, p.lines, p.fs, W / 2, CY, Math.round(p.fs * 1.63), { fad: `\\fad(${fi},${fo})` });
  });
  return a;
}
function assCover(pl, spec) {
  const W = 1080, H = 1920; let a = header(W, H) + staticShort(spec, pl, 5);
  const allT = pl.pages.flatMap((p) => p.lines.flat()); let gt = allT.filter((k) => k.gold && !k.num);
  if (!gt.length) gt = allT.filter((k) => !k.num).slice(0, 6);
  const toks = gt.map((k) => ({ t: k.t, w: k.w }));
  const fs = wrap(toks, 118, 900).length <= 2 ? 118 : 100, L = wrap(toks, fs, 900);
  a += words(4, 0, 5, L, fs, W / 2, 860, Math.round(fs * 1.55), { color: WHITE, sb: 5, blur: 7, b: 2 });
  return a;
}
function assLong(pl, spec) {
  const W = 1920, H = 1080; let a = header(W, H);
  const hdr = spec.title || ('سورة ' + pl.S.name);
  a += ev(1, 0, pl.TOTAL, 'D', `{\\an7\\pos(90,70)\\p1\\1c&H140C08&\\1a&H69&\\3c${GOLDREF}\\3a&H37&\\bord3\\shad0}${rrect(W - 180, H - 160, 36)}{\\p0}`);
  a += ev(2, 0, pl.TOTAL, 'K', `{\\pos(${W / 2},150)\\fs${(40 * KR_).toFixed(1)}\\c${GOLDREF}}${esc(hdr)}`);
  a += ev(2, 0, pl.TOTAL, 'D', `{\\an7\\pos(300,199)\\p1\\1c${GOLDREF}\\bord0\\shad0}m 0 0 l ${W - 600} 0 l ${W - 600} 2 l 0 2{\\p0}`);
  a += ev(2, 0, pl.TOTAL, 'KR', `{\\pos(${W / 2},${H - 130})\\fs${(24 * KR_).toFixed(1)}\\c${GOLDREF}}${esc(spec.handle || '@HolyQuranRecitationAr')}`);
  const cy = 220 + (H - 220 - 200) / 2;
  pl.pages.forEach((p) => { a += words(4, p.s, p.e, p.lines, p.fs, W / 2, cy, Math.round(p.fs * 1.72), { color: CREAM, sb: 3, blur: 4, b: 1 }); });
  const oS = pl.pages[pl.pages.length - 1].e + 0.3;
  a += ev(6, oS, pl.TOTAL, 'Q', `{\\pos(${W / 2},${H / 2 - 60})\\fs${(96 * QR).toFixed(1)}\\c${GOLDREF}\\3c${GOLDREF}\\fad(600,0)}صدق الله العظيم`);
  a += ev(6, oS, pl.TOTAL, 'KR', `{\\pos(${W / 2},${H / 2 + 70})\\fs${(36 * KR_).toFixed(1)}\\c${CREAM}\\fad(600,0)}اشترك في القناة وشارك الفيديو ليكون صدقة جارية لك`);
  return a;
}
const PRESET = {
  short: { W: 1080, H: 1920, fps: 30, maxw: 880, maxLines: 4, mergeLines: 3, mergeSec: 9, fsBig: 116, fsMid: 92, bigLines: 2, sizes: [116, 92, 80], lead: 0, tail: 1.6 },
  long: { W: 1920, H: 1080, fps: 4, maxw: 1560, maxLines: 7, mergeLines: 6, mergeSec: 40, fsBig: 80, fsMid: 74, bigLines: 7, sizes: [80, 74, 68, 62, 56, 50, 44, 40], lead: 0.6, tail: 20, outro: true },
};

async function render(spec) {
  spec = Object.assign({ format: 'short' }, spec);
  spec.surah = +spec.surah; spec.from = +spec.from; spec.to = +(spec.to || spec.from);
  const P = PRESET[spec.format]; if (!P) throw new Error('format must be short|long');
  const S0 = loadSurah(spec.surah);
  const need = S0.units.filter((u) => (u.n >= spec.from && u.n <= spec.to) || u.n === 0).flatMap((u) => u.w);
  for (let n = spec.from; n <= spec.to; n++) need.push(numStr(n));
  const M = await measure(need, 's' + spec.surah);
  const pl = plan(spec, P, M);
  const id = String(spec.id || `${spec.format}_${spec.surah}_${spec.from}_${spec.to}_${Date.now().toString(36)}`).replace(/[^\w.-]/g, '_');
  const jd = path.join(JOBS, id); fs.mkdirSync(jd, { recursive: true });
  const audio = await download(pl.S.audio.url, path.join(CACHE, 'audio_' + spec.surah + '.mp3'), pl.S.audio.sha1);
  const BG = backgrounds(); const bg = BG.find((b) => b.id === +spec.bg) || BG[(spec.surah * 7 + spec.from) % BG.length];
  const bgf = await download(bg.url, path.join(CACHE, 'bg_' + bg.id + path.extname(new URL(bg.url).pathname).toLowerCase()));
  const { W, H, fps } = P;
  const band = spec.format === 'short'
    ? '(1-(95*max(0\\,1-abs(Y/H-0.47)/0.33)+70*max(0\\,(Y/H-0.8)/0.2)+60*max(0\\,(0.12-Y/H)/0.12))/255)*0.62'
    : '0.45';
  await run(['-y', '-v', 'error', '-i', bgf, '-frames:v', '1', '-vf',
    `scale=${W}:${H}:force_original_aspect_ratio=increase:flags=lanczos,crop=${W}:${H},eq=saturation=0.9,format=rgb24,geq=r='r(X\\,Y)*${band}':g='g(X\\,Y)*${band}':b='b(X\\,Y)*${band}'`, 'bg.png'], jd);
  const fadeOut = Math.max(0, pl.AUD - 0.25).toFixed(3);
  await run(['-y', '-v', 'error', '-ss', pl.cs.toFixed(3), '-t', pl.AUD.toFixed(3), '-i', audio, '-af',
    `afade=t=in:d=0.03,afade=t=out:st=${fadeOut}:d=0.25,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,adelay=${Math.round(P.lead * 1000)}:all=1,apad=pad_dur=${P.tail}`,
    '-ac', '2', '-ar', '48000', '-c:a', 'aac', '-b:a', '192k', 'audio.m4a'], jd);
  fs.writeFileSync(path.join(jd, 'text.ass'), '\ufeff' + (spec.format === 'short' ? assShort(pl, spec) : assLong(pl, spec)), 'utf8');
  const fontsdir = path.relative(jd, path.join(ROOT, 'fonts')).split(path.sep).join('/');
  const NF = Math.round(pl.TOTAL * fps);
  const out = path.join(OUTD, id + '.mp4');
  const vf = spec.format === 'short'
    ? `[0:v]zoompan=z='1+0.07*on/${NF}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=${W}x${H}:fps=${fps},setsar=1,ass=text.ass:fontsdir=${fontsdir}[t];` +
      `color=c=0xE8C878@0.85:s=${W}x6:r=${fps}[bar];[t][bar]overlay=x='-W+W*t/${pl.TOTAL.toFixed(3)}':y=1560,format=yuv420p[v]`
    : `[0:v]fps=${fps},setsar=1,ass=text.ass:fontsdir=${fontsdir},format=yuv420p[v]`;
  await run(['-y', '-v', 'error', '-loop', '1', '-framerate', String(fps), '-t', pl.TOTAL.toFixed(3), '-i', 'bg.png', '-i', 'audio.m4a',
    '-filter_complex', vf, '-map', '[v]', '-map', '1:a', '-frames:v', String(NF), '-c:v', 'libx264', '-preset', spec.format === 'short' ? 'medium' : 'veryfast',
    ...(spec.format === 'long' ? ['-tune', 'stillimage'] : []), '-crf', spec.format === 'short' ? '22' : '19', '-maxrate', '3500k', '-bufsize', '7M', '-pix_fmt', 'yuv420p', '-r', String(fps), '-c:a', 'copy', '-movflags', '+faststart', '-threads', THREADS, out], jd);
  let cover = null;
  if (spec.format === 'short') {
    fs.writeFileSync(path.join(jd, 'cover.ass'), '\ufeff' + assCover(pl, spec), 'utf8');
    cover = path.join(OUTD, id + '_cover.jpg');
    await run(['-y', '-v', 'error', '-i', 'bg.png', '-frames:v', '1', '-vf', `ass=cover.ass:fontsdir=${fontsdir}`, '-q:v', '2', cover], jd);
  }
  const res = {
    ok: true, id, file: out, cover, format: spec.format, duration: +pl.TOTAL.toFixed(2), surah: spec.surah, surahName: pl.S.name, surahEn: pl.S.en, from: spec.from, to: spec.to, ref: pl.refTxt,
    text: pl.units.filter((u) => u.n > 0).map((u) => u.w.map((t) => t.replace(/([\u06D6-\u06DB])$/, ' $1')).join(' ') + ' ﴿' + an(u.n) + '﴾').join(' '),
    pages: pl.pages.map((p) => ({ s: +p.s.toFixed(2), e: +p.e.toFixed(2), fs: p.fs, text: p.lines.map((l) => l.map((k) => k.t).join(' ')).join(' / ') })),
    audio: { page: pl.S.audio.page, license: pl.S.audio.license, license_url: pl.S.audio.license_url, clip: [+pl.cs.toFixed(3), +pl.ce.toFixed(3)] },
    background: { page: bg.page, license: bg.license, title: bg.title }, minSim: Math.min(...pl.units.map((u) => u.sim)),
  };
  res.size = fs.statSync(out).size; if (cover) res.coverSize = fs.statSync(cover).size;
  if (spec.format === 'short') res.captions = captions(res, spec);
  fs.writeFileSync(path.join(jd, 'result.json'), JSON.stringify(res, null, 1));
  return res;
}
// Captions in the channel's previous format (crosspost_v3/captions): no links, no reciter name, CC0 credit.
const plain = (t) => t.replace(/[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]/g, '').replace(/ۡ/g, '');
function captions(r, spec) {
  const sp = plain(r.surahName), tag = '#سورة_' + sp.replace(/\s+/g, '_');
  const nums = r.from === r.to ? an(r.from) : an(r.from) + '–' + an(r.to);
  const refLong = 'سورة ' + sp + (r.from === r.to ? ' آية ' + an(r.from) : ' الآيات ' + nums);
  const kp = spec.keyPhrase || '';
  const refl = spec.reflection || '', cta = spec.cta || 'اكتب «سبحان الله» 🤍';
  const ytTitle = ((spec.hook || plain(kp)) + ' 🤍 | ' + sp + ' ' + nums + ' #shorts').slice(0, 100);
  const credit = 'الصوت: تسجيل مرخّص ملكية عامة CC0 من Wikimedia Commons. النص القرآني: Tanzil (الرسم العثماني).';
  const ytDesc = [refLong, r.text, refl, cta, 'اشترك في القناة عشان توصلك آيات الطمأنينة كل يوم 🤍', credit, '#قرآن #تلاوة_خاشعة ' + tag + ' #راحة_نفسية #quran #shorts'].filter(Boolean).join('\n\n');
  const tiktok = [(kp || spec.hook) + ' 🤍 | ' + refLong, refl, cta, '#قرآن #تلاوة_خاشعة ' + tag + ' #راحة_نفسية #quran'].filter(Boolean).join('\n\n');
  const instagram = [(kp || spec.hook) + ' 🤍\n' + refLong, r.text, refl, 'أرسلها لشخص تحبه، واحفظها ترجع لها وقت الضيق 🤍\n' + cta, 'تابع @holyquranrecitationar لآيات تريّح القلب كل يوم', '#قرآن #القرآن_الكريم #تلاوة_خاشعة ' + tag + ' #آيات_قرآنية #راحة_نفسية #quran #quranrecitation'].filter(Boolean).join('\n\n');
  return { youtube: { title: ytTitle, description: ytDesc }, tiktok, instagram };
}
module.exports = { queueShorts, captions, render, plan, loadSurah, listSurahs, backgrounds, PRESET };
if (require.main === module) {
  const a = JSON.parse(process.argv[2] || '{}');
  render(a).then((r) => console.log(JSON.stringify(r, null, 1))).catch((e) => { console.error(e.message); process.exit(1); });
}
