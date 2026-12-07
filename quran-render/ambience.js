// Relaxing Ambience line (no AI, CPU only): scene still or loop clip + procedural ambient audio (ffmpeg noise
// synthesis: rain / fire / rain_fire / wind) -> long video (1-10 h, segment loop + stream copy), vertical Short, thumbnail.
'use strict';
const fs = require('fs'), path = require('path'), https = require('https');
const { spawn } = require('child_process');
const ROOT = __dirname, FFMPEG = process.env.FFMPEG || 'ffmpeg', THREADS = String(process.env.QR_THREADS || 2);
const CACHE = process.env.QR_CACHE || path.join(ROOT, 'cache'), JOBS = process.env.QR_JOBS || path.join(ROOT, 'jobs'), OUTD = process.env.QR_OUT || path.join(ROOT, 'out');
const run = (args, cwd) => new Promise((ok, bad) => { const p = spawn(FFMPEG, args, { cwd, windowsHide: true }); let e = ''; p.stderr.on('data', (d) => { e = (e + d).slice(-4000); }); p.on('error', bad); p.on('close', (c) => (c === 0 ? ok() : bad(new Error('ffmpeg ' + c + ': ' + e.slice(-1200))))); });
function fetchTo(url, dest) {
  return new Promise((ok, bad) => {
    if (fs.existsSync(dest)) return ok(dest);
    const get = (u, h) => https.get(u, { headers: { 'User-Agent': 'aaesha-ambience-render/1.0' } }, (r) => {
      if ([301, 302, 303, 307, 308].includes(r.statusCode) && h < 6) { r.resume(); return get(new URL(r.headers.location, u).toString(), h + 1); }
      if (r.statusCode !== 200) { r.resume(); return bad(new Error('download ' + r.statusCode)); }
      const w = fs.createWriteStream(dest + '.part'); r.pipe(w); w.on('finish', () => w.close(() => { fs.renameSync(dest + '.part', dest); ok(dest); }));
    }).on('error', bad);
    get(url, 0);
  });
}
// audio recipes: filter_complex graphs producing [a] (48 kHz stereo); steady level, no music, no thunder
const RECIPES = {
  rain: (d) => `anoisesrc=d=${d}:c=pink:r=48000:a=0.5:s=11,highpass=f=280,lowpass=f=6500,volume=0.55[h];` +
    `aevalsrc='if(lt(random(1),0.0045),(random(2)*2-1),0)|if(lt(random(3),0.0045),(random(4)*2-1),0)':s=48000:d=${d},bandpass=f=900:width_type=o:w=2.2,aecho=0.6:0.4:18|27:0.35|0.25,volume=2.4[p];` +
    `anoisesrc=d=${d}:c=brown:r=48000:a=0.4:s=12,lowpass=f=260,volume=0.5[r];[h][p][r]amix=inputs=3:normalize=0,volume='1+0.08*sin(2*PI*t/33)':eval=frame[a]`,
  fire: (d) => `anoisesrc=d=${d}:c=brown:r=48000:a=0.6:s=21,lowpass=f=700,highpass=f=60,volume=0.8,tremolo=f=0.4:d=0.25[b];` +
    `aevalsrc='if(lt(random(1),0.0007),(random(2)*2-1),0)|if(lt(random(3),0.0007),(random(4)*2-1),0)':s=48000:d=${d},highpass=f=1500,aecho=0.5:0.3:6:0.3,volume=3.0[c];` +
    `anoisesrc=d=${d}:c=pink:r=48000:a=0.15:s=22,bandpass=f=400:width_type=o:w=1.5,volume=0.4[w];[b][c][w]amix=inputs=3:normalize=0[a]`,
  wind: (d) => `anoisesrc=d=${d}:c=pink:r=48000:a=0.5:s=31,lowpass=f=900,highpass=f=80,volume='0.9*(0.7+0.3*sin(2*PI*t/17))':eval=frame[a]`,
};
RECIPES.rain_fire = (d) => RECIPES.rain(d).replace(/\[a\]$/, '[ra]') + ';' + RECIPES.fire(d).replace(/\[b\]/g, '[fb]').replace(/\[c\]/g, '[fc]').replace(/\[w\]/g, '[fw]').replace(/\[a\]$/, '[fa]') + ';[ra][fa]amix=inputs=2:weights=1 0.7:normalize=0[a]';
async function render(spec) {
  const id = String(spec.id || 'amb_' + Date.now().toString(36)).replace(/[^\w.-]/g, '_');
  const jd = path.join(JOBS, id); fs.mkdirSync(jd, { recursive: true });
  const hours = Math.max(0.02, Math.min(10, +spec.hours || 1)), D = Math.round(hours * 3600), SEG = 60;
  const recipe = RECIPES[spec.sound || 'rain']; if (!recipe) throw new Error('sound must be ' + Object.keys(RECIPES).join('|'));
  const ext = (u) => (path.extname(new URL(u).pathname) || '.jpg').toLowerCase();
  let src;
  if (spec.clipUrl) src = await fetchTo(spec.clipUrl, path.join(jd, 'clip' + ext(spec.clipUrl)));
  else if (spec.imageUrl) src = await fetchTo(spec.imageUrl, path.join(jd, 'scene' + ext(spec.imageUrl)));
  else if (spec.imagePath) src = spec.imagePath; else throw new Error('imageUrl or clipUrl required');
  // 1) 60 s seamless visual segment: still -> slow breathing zoom (sin, so the loop joins), optional warm flicker; clip -> looped
  const vf = spec.clipUrl
    ? `fps=24,scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,format=yuv420p`
    : `scale=2112:1188:force_original_aspect_ratio=increase,crop=2112:1188,zoompan=z='1.035+0.03*sin(2*PI*on/${SEG * 24})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=24` +
      (spec.flicker ? `,eq=brightness='0.012*sin(2*PI*t*1.7)+0.008*sin(2*PI*t*4.3)':eval=frame` : '') + ',format=yuv420p';
  const inV = spec.clipUrl ? ['-stream_loop', '-1', '-i', src] : ['-loop', '1', '-framerate', '24', '-i', src];
  await run(['-y', '-v', 'error', ...inV, '-t', String(SEG), '-vf', vf, '-an', '-c:v', 'libx264', '-preset', 'medium', '-crf', '24', '-g', '240', '-threads', THREADS, 'seg.mp4'], jd);
  // 2) audio for the full duration (steady level, -20 LUFS-ish for sleep)
  await run(['-y', '-v', 'error', '-filter_complex', recipe(D) + ';[a]volume=1.7,alimiter=limit=0.8[o]', '-map', '[o]', '-t', String(D), '-ac', '2', '-c:a', 'aac', '-b:a', '160k', '-threads', THREADS, 'audio.m4a'], jd);
  // 3) long video: concat the segment (stream copy) + audio
  const n = Math.ceil(D / SEG); fs.writeFileSync(path.join(jd, 'list.txt'), Array.from({ length: n }, () => "file 'seg.mp4'").join('\n'));
  const out = path.join(OUTD, id + '.mp4');
  await run(['-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', 'list.txt', '-i', 'audio.m4a', '-t', String(D), '-map', '0:v', '-map', '1:a', '-c', 'copy', '-movflags', '+faststart', out], jd);
  // 4) thumbnail with 2-3 word overlay (old style: Bebas-like caps on a dark band)
  const thumb = path.join(OUTD, id + '_thumb.jpg');
  const words = String(spec.thumbText || '').replace(/[':\\]/g, '');
  const sub = String(spec.thumbSub || (hours >= 1 ? Math.round(hours) + ' HOURS · NO MUSIC' : 'NO MUSIC')).replace(/[':\\]/g, '');
  const rel = (f) => path.relative(jd, path.join(ROOT, 'fonts', f)).split(path.sep).join('/'), fontB = rel('BebasNeue-Regular.ttf'), font = rel('Lora-wght.ttf');
  await run(['-y', '-v', 'error', '-ss', '3', '-i', 'seg.mp4', '-frames:v', '1', '-vf', `scale=1280:720,eq=brightness=0.03:contrast=1.08:saturation=1.15,drawbox=x=0:y=500:w=1280:h=220:color=black@0.35:t=fill` +
    (words ? `,drawtext=fontfile=${fontB}:text='${words}':fontsize=120:fontcolor=0xFFE2B0:x=60:y=540:shadowcolor=black@0.8:shadowx=4:shadowy=4` : '') + `,drawtext=fontfile=${fontB}:text='${sub}':fontsize=54:fontcolor=white@0.9:x=66:y=440:shadowcolor=black@0.8:shadowx=3:shadowy=3`, '-q:v', '3', thumb], jd);
  // 5) vertical Short (blurred fill + centred crop), hook line at top, subscribe card in the last 6 s
  const short = path.join(OUTD, id + '_short.mp4'), SD = +spec.shortSec || 25, sx = spec.cropX == null ? 450 : +spec.cropX;
  const hook = String(spec.shortHook || '').replace(/[':\\]/g, ''), end = String(spec.endCard || 'Full video - link above - subscribe for more').replace(/[':\\]/g, '');
  await run(['-y', '-v', 'error', '-stream_loop', '-1', '-i', 'seg.mp4', '-i', 'audio.m4a', '-filter_complex',
    `[0:v]trim=0:${SD},setpts=PTS-STARTPTS,split[s1][s2];[s1]scale=-2:1920,crop=1080:1920,boxblur=30:2,eq=brightness=-0.08[bg];[s2]crop=1020:1080:${sx}:0,scale=1080:-2[fg];[bg][fg]overlay=0:(H-h)/2+80,fps=30,format=yuv420p` +
    (hook ? `,drawtext=fontfile=${font}:text='${hook}':fontsize=58:fontcolor=white@0.95:x=(w-text_w)/2:y=300:shadowcolor=black@0.7:shadowx=2:shadowy=2` : '') +
    `,drawtext=fontfile=${font}:text='${end}':fontsize=36:fontcolor=0xFFD9A0:x=(w-text_w)/2:y=1560:enable='gte(t,${SD - 6})':shadowcolor=black@0.7:shadowx=2:shadowy=2[v];[1:a]atrim=0:${SD},asetpts=PTS-STARTPTS,afade=t=out:st=${SD - 0.7}:d=0.7[a]`,
    '-map', '[v]', '-map', '[a]', '-t', String(SD), '-c:v', 'libx264', '-preset', 'medium', '-crf', '21', '-maxrate', '3500k', '-bufsize', '7M', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', '-threads', THREADS, short], jd);
  const r = { ok: true, id, file: out, short, thumb, hours, sound: spec.sound || 'rain', size: fs.statSync(out).size, shortSize: fs.statSync(short).size, thumbSize: fs.statSync(thumb).size };
  fs.writeFileSync(path.join(jd, 'result.json'), JSON.stringify(r, null, 1)); return r;
}
module.exports = { render, RECIPES };
if (require.main === module) render(JSON.parse(process.argv[2] || '{}')).then((r) => console.log(JSON.stringify(r, null, 1))).catch((e) => { console.error(e.message); process.exit(1); });
