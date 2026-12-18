// Ward (وين نروح في الإمارات) slide renderer: a faithful HTML/Chrome port of umm-sultan/template/ward_template.py.
// 1080x1920 full-bleed licensed photo, gradient scrim, series pill top-right (y=250), counter, title block bottom-anchored
// at y=1400, text inside x 70..920 (clear of the TikTok right rail), small credit at y=1462, nothing below 1500.
// Accent is picked from the photo and snapped to the curated palette. Never a solid-colour slide. No wordmark/name.
'use strict';
const fs = require('fs'), path = require('path');
const FONT_URL = 'https://raw.githubusercontent.com/google/fonts/main/ofl/cairo/Cairo%5Bslnt%2Cwght%5D.ttf';
const SERIES = { review: 'ريفيو', events: 'فعاليات الأسبوع', deals: 'خصومات', free: 'أماكن ببلاش', tips: 'نصيحة', guide: 'دليل' };
let fontB64 = null;
async function font(dir) {
  if (fontB64) return fontB64;
  const f = path.join(dir, 'Cairo-Variable.ttf');
  if (!fs.existsSync(f)) { const r = await fetch(FONT_URL); if (!r.ok) throw new Error('font download ' + r.status); fs.mkdirSync(dir, { recursive: true }); fs.writeFileSync(f, Buffer.from(await r.arrayBuffer())); }
  fontB64 = fs.readFileSync(f).toString('base64'); return fontB64;
}
const crypto = require('crypto');
const photoMem = new Map();
let lastWikiAt = 0;
const waitMs = (ms) => new Promise((r) => setTimeout(r, ms));
async function fetchImg(url, tries) {
  let lastErr = '';
  for (let i = 0; i < tries; i++) {
    if (/wikimedia\.org/i.test(url)) {
      const gap = Date.now() - lastWikiAt;
      if (gap < 1300) await waitMs(1300 - gap);
      lastWikiAt = Date.now();
    }
    try {
      const r = await fetch(url, { headers: { 'User-Agent': 'AaeshaGuideBot/1.0 (contact: alyammahiaysha96-dev on GitHub)', 'Accept': 'image/jpeg,image/png,image/webp,*/*' }, signal: AbortSignal.timeout(25000) });
      if (r.ok) {
        const ct = (r.headers.get('content-type') || 'image/jpeg').split(';')[0].trim();
        if (!/^image\/(jpeg|png|webp)$/.test(ct)) throw new Error('photo type ' + ct);
        return 'data:' + ct + ';base64,' + Buffer.from(await r.arrayBuffer()).toString('base64');
      }
      lastErr = 'photo ' + r.status + ' ' + url.slice(0, 120);
      if (![429, 500, 502, 503, 504].includes(r.status) || i === tries - 1) break;
      const ra = parseInt(r.headers.get('retry-after') || '', 10);
      const delay = (!isNaN(ra) && ra > 0) ? Math.min(ra * 1000, 15000) : [2500, 6000, 12000][Math.min(i, 2)];
      await waitMs(delay);
    } catch (e) {
      lastErr = 'photo ' + String(e.message || e).slice(0, 120);
      if (i === tries - 1) break;
      await waitMs([2000, 5000][Math.min(i, 1)]);
    }
  }
  throw new Error(lastErr || ('photo failed ' + url.slice(0, 120)));
}
function wikiFallbacks(url) {
  const out = [];
  // Full-size original on upload.wikimedia.org -> thumb.wikimedia.org & upload.wikimedia.org 1280px thumbs
  const mOrig = String(url).match(/^https?:\/\/(?:upload|thumb)\.wikimedia\.org\/wikipedia\/commons\/([0-9a-f]\/[0-9a-f]{2})\/([^/?#]+)$/i);
  if (mOrig) {
    const [, hp, fn] = mOrig;
    out.push('https://thumb.wikimedia.org/wikipedia/commons/thumb/' + hp + '/' + fn + '/1280px-' + fn);
    out.push('https://upload.wikimedia.org/wikipedia/commons/thumb/' + hp + '/' + fn + '/1280px-' + fn);
  }
  // Thumb URL -> swap host and/or try 1280px width
  const mThumb = String(url).match(/^https?:\/\/(upload|thumb)\.wikimedia\.org\/wikipedia\/commons\/thumb\/([0-9a-f]\/[0-9a-f]{2})\/([^/?#]+)\/(\d+)px-([^/?#]+)$/i);
  if (mThumb) {
    const [, host, hp, fn, , tail] = mThumb;
    const altHost = host.toLowerCase() === 'thumb' ? 'upload' : 'thumb';
    out.push('https://' + altHost + '.wikimedia.org/wikipedia/commons/thumb/' + hp + '/' + fn + '/1280px-' + tail);
    out.push('https://' + host + '.wikimedia.org/wikipedia/commons/thumb/' + hp + '/' + fn + '/960px-' + tail);
  }
  return out;
}
async function photo(url, dir) {
  if (typeof url === 'string' && /^data:image\//i.test(url)) return url;
  if (photoMem.has(url)) return photoMem.get(url);
  const cdir = dir ? path.join(dir, 'photo-cache') : null;
  const cfile = cdir ? path.join(cdir, crypto.createHash('sha1').update(String(url)).digest('hex') + '.uri') : null;
  if (cfile && fs.existsSync(cfile)) {
    const cached = fs.readFileSync(cfile, 'utf8');
    if (/^data:image\//i.test(cached)) { photoMem.set(url, cached); return cached; }
  }
  let dataUri = null, firstErr = null;
  const candidates = [url].concat(wikiFallbacks(url));
  for (let ci = 0; ci < candidates.length; ci++) {
    try {
      dataUri = await fetchImg(candidates[ci], ci === 0 ? 3 : 2);
      break;
    } catch (e) {
      if (!firstErr) firstErr = e;
      if (!/429|503|502|404|timeout/i.test(String(e.message || e))) throw e;
    }
  }
  if (!dataUri) throw firstErr;
  if (photoMem.size > 50) photoMem.delete(photoMem.keys().next().value);
  photoMem.set(url, dataUri);
  if (cfile) { try { fs.mkdirSync(cdir, { recursive: true }); fs.writeFileSync(cfile, dataUri); } catch {} }
  return dataUri;
}
const esc = (s) => String(s == null ? '' : s).replace(/&/g, '&').replace(/</g, '<').replace(/>/g, '>');
const lines = (s) => esc(s).split('\n').join('<br>');
function html(s, fb64, img, idx, total) {
  const fx = Math.round(((s.focus || [0.5, 0.5])[0]) * 100), fy = Math.round(((s.focus || [0.5, 0.5])[1]) * 100);
  const isCover = s.kind !== 'info';
  const rows = (s.rows || []).map(([l, v]) => `<div class="lab">${esc(l)}</div><div class="val">${lines(v)}</div>`).join('');
  return `<!doctype html><html dir="rtl"><head><meta charset="utf-8"><style>
@font-face{font-family:Cairo;src:url(data:font/ttf;base64,${fb64}) format('truetype');font-weight:200 1000}
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1080px;height:1920px;overflow:hidden;background:#111;font-family:Cairo,sans-serif}
#bg{position:absolute;inset:0;width:1080px;height:1920px;object-fit:cover;object-position:${fx}% ${fy}%;filter:contrast(1.06) saturate(1.08)}
#band{position:absolute;inset:0;width:1080px;height:1920px;object-fit:cover;object-position:${fx}% ${fy}%;filter:blur(20px) brightness(.66) saturate(1.05);
  -webkit-mask-image:linear-gradient(to bottom,transparent 0,transparent var(--b0),#000 var(--b1),#000 1530px,transparent 1670px);display:${isCover ? 'none' : 'block'}}
#scrim{position:absolute;inset:0;background:linear-gradient(to bottom,rgba(8,8,10,.42) 0,rgba(8,8,10,0) 520px),linear-gradient(to bottom,rgba(8,8,10,0) 0,rgba(8,8,10,0) var(--s0),rgba(8,8,10,var(--sa)) 1920px)}
.t{position:absolute;color:#fff;text-shadow:0 0 14px rgba(0,0,0,.66),0 2px 4px rgba(0,0,0,.5)}
#pill{position:absolute;top:250px;right:160px;height:66px;line-height:66px;padding:0 30px;border-radius:33px;font-weight:800;font-size:38px;background:var(--ac);color:var(--on)}
#cnt{position:absolute;top:262px;left:70px;font-weight:800;font-size:30px;color:rgba(255,255,255,.92);direction:ltr}
#blk{position:absolute;right:160px;width:850px;bottom:520px}
.cover #blk{text-align:center}
#kick{display:inline-block;margin-bottom:28px;padding:4px 28px 8px;border-radius:32px;border:3px solid var(--ac);background:rgba(10,10,12,.6);color:var(--ac);font-weight:800;font-size:44px;text-shadow:none}
#title{font-weight:900;line-height:1.22;color:#fff}
#title .hl{color:var(--ac)}
.bar{height:12px;border-radius:6px;background:var(--ac);margin:40px auto 24px;width:140px}
.info .bar{width:120px;margin:10px 0 30px auto}
#sub{font-weight:700;font-size:46px;line-height:62px;color:rgba(255,255,255,.93)}
.lab{font-weight:800;font-size:36px;line-height:48px;color:var(--ac)}
.val{font-weight:700;font-size:44px;line-height:58px;margin-bottom:18px}
#note{margin-top:16px;font-weight:600;font-size:34px;line-height:48px;color:rgba(255,255,255,.85)}
#cred{position:absolute;left:70px;top:1449px;font-weight:500;font-size:22px;color:rgba(255,255,255,.78);direction:ltr;max-width:840px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;text-shadow:0 1px 3px rgba(0,0,0,.8)}
</style></head><body class="${isCover ? 'cover' : 'info'}">
<img id="bg" src="${img}"><img id="band" src="${img}"><div id="scrim"></div>
<div id="pill">${esc(SERIES[s.series] || s.series || 'دليل')}</div>
${isCover ? '' : `<div id="cnt" class="t">${idx}/${total}</div>`}
<div id="blk" class="t">
 ${isCover && s.kicker ? `<div id="kick">${esc(s.kicker)}</div>` : ''}
 <div id="title">${isCover ? esc(s.title).split('\n').map((l, i, a) => `<div class="${i === a.length - 1 && a.length > 1 ? 'hl' : ''}">${l}</div>`).join('') : lines(s.heading || s.title)}</div>
 <div class="bar"></div>
 ${isCover && s.sub ? `<div id="sub">${lines(s.sub)}</div>` : ''}
 ${isCover ? '' : rows}
 ${!isCover && s.note ? `<div id="note">${lines(s.note)}</div>` : ''}
</div>
<div id="cred">${esc(s.credit || '')}</div>
<script>
(async()=>{
 const im=document.getElementById('bg'); await im.decode().catch(()=>{});
 const c=document.createElement('canvas');c.width=160;c.height=284;const x=c.getContext('2d');
 const sc=Math.max(160/im.naturalWidth,284/im.naturalHeight);x.drawImage(im,(160-im.naturalWidth*sc)*${fx / 100},(284-im.naturalHeight*sc)*${fy / 100},im.naturalWidth*sc,im.naturalHeight*sc);
 let d;try{d=x.getImageData(0,0,160,284).data}catch(e){d=null}
 const PAL={sand:[240,196,110],coral:[244,140,104],rose:[236,128,150],lavender:[176,156,232],sky:[120,186,236],teal:[88,200,184],olive:[178,206,108]};
 const hsv=(r,g,b)=>{r/=255;g/=255;b/=255;const M=Math.max(r,g,b),m=Math.min(r,g,b),df=M-m;let h=0;if(df){if(M===r)h=((g-b)/df)%6;else if(M===g)h=(b-r)/df+2;else h=(r-g)/df+4;h/=6;if(h<0)h+=1}return[h,M?df/M:0,M]};
 let ac=PAL.sand;
 if(d){const bins=new Array(12).fill(0).map(()=>({w:0,s:0}));let lumB=0,nB=0;
  for(let i=0;i<d.length;i+=4){const [h,s,v]=hsv(d[i],d[i+1],d[i+2]);const py=Math.floor(i/4/160);if(py>142&&py<230){lumB+=.2126*d[i]+.7152*d[i+1]+.0722*d[i+2];nB++}
   if(v<.25)continue;const b=bins[Math.floor(h*12)%12];b.w+=Math.pow(s,1.3)*(.6+v);b.s+=s}
  const best=bins.map((b,i)=>({i,w:b.w})).sort((a,b)=>b.w-a.w)[0];
  const avgS=best.w? bins[best.i].s/ (d.length/4) :0;
  if(best.w>0&&avgS>0.01){const h=(best.i+.5)/12;const dist=(a,b)=>{const q=Math.abs(a-b);return Math.min(q,1-q)};ac=Object.values(PAL).sort((a,b)=>dist(hsv(...a)[0],h)-dist(hsv(...b)[0],h))[0]}
  window.__lum=nB?lumB/nB:0}
 const lum=window.__lum||0;const cover=${isCover};
 let s0=cover?600:560,sa=cover?.9:.8; if(lum>90){s0=Math.max(380,s0-(lum-90)*3);sa=Math.min(.97,sa+(lum-90)/400)}
 const R=document.documentElement.style;R.setProperty('--ac','rgb('+ac.join(',')+')');R.setProperty('--on',(.2126*ac[0]+.7152*ac[1]+.0722*ac[2])>150?'#12100e':'#fff');
 R.setProperty('--s0',s0+'px');R.setProperty('--sa',sa);
 // fit title: cover 132->84px (<=3 lines), info heading 88->64px (<=2 lines)
 const t=document.getElementById('title');let fs=cover?132:88;const min=cover?84:64,maxL=cover?3:2;
 const want=cover&&${JSON.stringify(String(s.title || '')).includes('\\n') ? 'true' : 'false'}?${(String(s.title || '').match(/\n/g) || []).length + 1}:maxL;
 for(;fs>=min;fs-=4){t.style.fontSize=fs+'px';const lh=fs*1.22;let L=0;for(const ch of (t.children.length?t.children:[t]))L+=Math.round(ch.getBoundingClientRect().height/lh);if(L<=want)break}
 const blk=document.getElementById('blk').getBoundingClientRect();
 if(!cover){R.setProperty('--b0',Math.max(0,blk.top-180)+'px');R.setProperty('--b1',Math.max(0,blk.top-40)+'px')}
 if(blk.top<470) document.getElementById('blk').style.transform='scale('+Math.max(.78,(1400-470)/(1400-blk.top))+')',document.getElementById('blk').style.transformOrigin='right bottom';
 window.__ready=true;
})();
</script></body></html>`;
}
async function renderSlides(ctx, dir, spec) {
  const fb64 = await font(path.join(dir, 'fonts'));
  const out = path.join(dir, 'slides'); fs.mkdirSync(out, { recursive: true });
  const id = String(spec.id || 'ward_' + Date.now().toString(36)).replace(/[^\w.-]/g, '_');
  const p = await ctx.newPage(); const files = [];
  try {
    await p.setViewportSize({ width: 1080, height: 1920 });
    const S = spec.slides || []; if (!S.length || S.length > 35) throw new Error('slides 1..35 required');
    for (let i = 0; i < S.length; i++) {
      const img = await photo(S[i].photoUrl, dir);
      await p.setContent(html(S[i], fb64, img, i + 1, S.length), { waitUntil: 'load', timeout: 60000 });
      await p.waitForFunction(() => window.__ready === true, null, { timeout: 30000 });
      await p.waitForTimeout(150);
      const f = path.join(out, `${id}_s${i + 1}.jpg`);
      await p.screenshot({ path: f, type: 'jpeg', quality: 90 });
      files.push({ n: i + 1, file: path.basename(f), bytes: fs.statSync(f).size });
    }
  } finally { await p.close().catch(() => {}); }
  return { ok: true, id, folder: 'slides', files };
}
module.exports = { renderSlides, html, SERIES };
