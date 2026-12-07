// Layla Hart line — LAST-RESORT ffmpeg motion fallback (no AI video). CPU only.
// Approved stills of the same face -> slow push-in / pan per beat (cuts on a 96 BPM grid), Arabic hook in 0–2 s,
// beat captions, small «ذكاء اصطناعي» mark, Gulf TTS voice (edge-tts ar-AE-FatimaNeural) + original procedural music.
'use strict';
const fs = require('fs'), path = require('path');
const { spawn } = require('child_process');
const ROOT = __dirname, FFMPEG = process.env.FFMPEG || 'ffmpeg', FFPROBE = process.env.FFPROBE || 'ffprobe', EDGE = process.env.EDGE_TTS || 'edge-tts';
const LIB = process.env.LR_LIBRARY || path.join(ROOT, 'library'), JOBS = process.env.LR_JOBS || path.join(ROOT, 'jobs'), OUTD = process.env.LR_OUT || path.join(ROOT, 'out');
const THREADS = String(process.env.LR_THREADS || 2), W = 1080, H = 1920, FPS = 30, BEAT = 60 / 96;
const run = (cmd, args, cwd) => new Promise((ok, bad) => { const p = spawn(cmd, args, { cwd, windowsHide: true }); let e = '', o = ''; p.stdout.on('data', (d) => { o += d; }); p.stderr.on('data', (d) => { e = (e + d).slice(-3000); }); p.on('error', bad); p.on('close', (c) => (c === 0 ? ok(o) : bad(new Error(path.basename(cmd) + ' ' + c + ': ' + e.slice(-1000))))); });
const dur = async (f) => +(await run(FFPROBE, ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f])).trim();
const library = () => JSON.parse(fs.readFileSync(path.join(LIB, 'library.json'), 'utf8')).stills.filter((s) => fs.existsSync(path.join(LIB, s.file)));
const clean = (s) => String(s || '').replace(/[\u{1F000}-\u{1FFFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, '').replace(/#\S+/g, '').replace(/🤖.*$/s, '').replace(/\s+/g, ' ').trim();
const assEsc = (s) => clean(s).replace(/[{}\\]/g, '');
const ts = (t) => { const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = (t % 60).toFixed(2).padStart(5, '0'); return `${h}:${String(m).padStart(2, '0')}:${s}`; };
function plan(spec) {
  const beats = (spec.beats || []).filter(Boolean); if (!beats.length) throw new Error('beats required');
  const total = Math.min(21, Math.max(15, +spec.durationSec || 18));
  const raw = beats.map((b) => { const m = String(b.t || '').match(/([\d.]+)\s*-\s*([\d.]+)/); return m ? Math.max(0.8, +m[2] - +m[1]) : total / beats.length; });
  const sum = raw.reduce((a, b) => a + b, 0); let acc = 0; const segs = [];
  raw.forEach((r, i) => { const start = acc; let end = i === raw.length - 1 ? total : Math.round(((acc + (r / sum) * total)) / BEAT) * BEAT; if (end - start < 2 * BEAT) end = start + 2 * BEAT; acc = end; segs.push({ i, start, end: Math.min(end, total), beat: beats[i] }); });
  segs[segs.length - 1].end = total; return { total, segs: segs.filter((s) => s.end - s.start > 0.5) };
}
function pickStills(n, wanted) {
  const lib = library(); if (!lib.length) throw new Error('library empty');
  if (Array.isArray(wanted) && wanted.length) return Array.from({ length: n }, (_, i) => lib.find((s) => s.file === wanted[i % wanted.length]) || lib[i % lib.length]);
  const out = [lib.find((s) => s.tags.includes('hook')) || lib[0]]; const rest = lib.filter((s) => s !== out[0] && !s.tags.includes('payoff')); const pay = lib.find((s) => s.tags.includes('payoff'));
  for (let i = 1; i < n; i++) out.push(i === n - 1 && pay ? pay : rest[(i - 1) % rest.length]); return out;
}
async function render(spec) {
  const id = String(spec.id || 'layla_' + Date.now().toString(36)).replace(/[^\w.-]/g, '_');
  const jd = path.join(JOBS, id); fs.mkdirSync(jd, { recursive: true }); fs.mkdirSync(OUTD, { recursive: true });
  const P = plan(spec); const stills = pickStills(P.segs.length, spec.stills);
  // 1) motion per beat: 2x lanczos upscale, then zoompan push-in / slow pan alternating; subtle warm grade
  const moves = ['in', 'panL', 'in', 'panR', 'out'];
  const parts = [];
  for (const [k, s] of P.segs.entries()) {
    const d = s.end - s.start, n = Math.round(d * FPS), mv = k === 0 ? 'in' : moves[k % moves.length], fy = stills[k].focusY || 0.32;
    const z = mv === 'out' ? `1.14-0.10*on/${n}` : mv === 'in' ? `1.0+0.12*on/${n}` : '1.10';
    const x = mv === 'panL' ? `(iw-iw/zoom)*(0.65-0.30*on/${n})` : mv === 'panR' ? `(iw-iw/zoom)*(0.35+0.30*on/${n})` : `(iw-iw/zoom)/2`;
    const y = `(ih-ih/zoom)*${fy}`;
    const f = `seg${k}.mp4`; parts.push(f);
    await run(FFMPEG, ['-y', '-v', 'error', '-loop', '1', '-framerate', String(FPS), '-t', d.toFixed(3), '-i', path.join(LIB, stills[k].file), '-vf',
      `scale=${W * 2}:${H * 2}:flags=lanczos:force_original_aspect_ratio=increase,crop=${W * 2}:${H * 2},zoompan=z='${z}':x='${x}':y='${y}':d=1:s=${W}x${H}:fps=${FPS},eq=contrast=1.04:saturation=1.05:gamma=0.98,unsharp=5:5:0.4,format=yuv420p`,
      '-frames:v', String(n), '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-threads', THREADS, f], jd);
  }
  fs.writeFileSync(path.join(jd, 'list.txt'), parts.map((p) => `file '${p}'`).join('\n'));
  await run(FFMPEG, ['-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', 'list.txt', '-c', 'copy', 'motion.mp4'], jd);
  // 2) voice (Gulf TTS). Text: spec.voiceover, else the caption without hashtags/label
  const vtext = clean(spec.voiceover || spec.caption || spec.hook);
  let voice = null;
  if (vtext) { try { await run(EDGE, ['--voice', spec.voice || 'ar-AE-FatimaNeural', '--rate=' + (spec.rate || '-5%'), '--text', vtext, '--write-media', 'voice.mp3'], jd); voice = 'voice.mp3'; } catch (e) { voice = null; } }
  // 3) original procedural music: warm 4-chord pad (A minor family) + soft pluck on each beat, lowpassed, light echo
  const T = P.total, bar = 4 * BEAT;
  const ch = [[220, 261.63, 329.63], [174.61, 220, 261.63], [196, 246.94, 293.66], [164.81, 207.65, 246.94]];
  const sel = (i) => `if(lt(mod(floor(t/${bar.toFixed(4)}),4),1),${ch[0][i]},if(lt(mod(floor(t/${bar.toFixed(4)}),4),2),${ch[1][i]},if(lt(mod(floor(t/${bar.toFixed(4)}),4),3),${ch[2][i]},${ch[3][i]})))`;
  const pad = `0.05*(sin(2*PI*${sel(0)}*t)+sin(2*PI*${sel(1)}*t)+sin(2*PI*${sel(2)}*t))*(0.85+0.15*sin(2*PI*t/7))`;
  const pluck = `0.10*sin(2*PI*2*${sel(0)}*t)*exp(-7*mod(t,${BEAT.toFixed(4)}))`;
  await run(FFMPEG, ['-y', '-v', 'error', '-f', 'lavfi', '-i', `aevalsrc='${pad}+${pluck}':s=48000:d=${T}`, '-af', `lowpass=f=2400,aecho=0.6:0.4:120|240:0.25|0.15,afade=t=in:d=0.4,afade=t=out:st=${(T - 1.2).toFixed(2)}:d=1.2`, '-ac', '2', 'music.wav'], jd);
  // 4) captions (libass): hook 0–2.2 s big; beat captions after; AI mark always
  const font = spec.font || 'Noto Kufi Arabic';
  const ass = [`[Script Info]`, `ScriptType: v4.00+`, `PlayResX: ${W}`, `PlayResY: ${H}`, `WrapStyle: 0`, ``, `[V4+ Styles]`,
    `Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding`,
    `Style: Hook,${font},100,&H00FFFFFF,&H00FFFFFF,&H00000000,&H8C000000,1,0,0,0,100,100,0,0,3,22,0,8,60,60,190,1`,
    `Style: Cap,${font},74,&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,1,0,0,0,100,100,0,0,1,5,2,2,90,90,520,1`,
    `Style: AI,${font},34,&H40FFFFFF,&H40FFFFFF,&H00000000,&H78000000,0,0,0,0,100,100,0,0,3,8,0,7,40,40,120,1`, ``, `[Events]`,
    `Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text`,
    `Dialogue: 2,${ts(0)},${ts(T)},AI,,0,0,0,,ذكاء اصطناعي`,
    `Dialogue: 1,${ts(0)},${ts(2.2)},Hook,,0,0,0,,{\\fad(0,200)}${assEsc(spec.hook)}`];
  for (const s of P.segs) { const txt = assEsc(s.beat.on_screen); if (!txt || (s.i === 0 && txt === assEsc(spec.hook))) continue; ass.push(`Dialogue: 0,${ts(Math.max(s.start, 2.25))},${ts(s.end - 0.05)},Cap,,0,0,0,,{\\fad(120,120)}${txt}`); }
  fs.writeFileSync(path.join(jd, 'subs.ass'), '\ufeff' + ass.join('\n') + '\n');
  const fontsdir = path.relative(jd, path.join(ROOT, 'fonts')).split(path.sep).join('/');
  // 5) mux: voice starts at 0.35 s, music ducked under voice, loudness normalised
  const out = path.join(OUTD, id + '.mp4');
  const aIn = voice ? ['-i', 'music.wav', '-i', voice] : ['-i', 'music.wav'];
  const af = voice ? `[2:a]adelay=350|350,asplit[v1][v2];[1:a]volume=0.55[m];[m][v1]sidechaincompress=threshold=0.05:ratio=6:attack=20:release=300[md];[md][v2]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11,atrim=0:${T}[a]` : `[1:a]loudnorm=I=-16:TP=-1.5[a]`;
  await run(FFMPEG, ['-y', '-v', 'error', '-i', 'motion.mp4', ...aIn, '-filter_complex', `[0:v]subtitles=subs.ass:fontsdir=${fontsdir}[vv];${af}`,
    '-map', '[vv]', '-map', '[a]', '-t', String(T), '-c:v', 'libx264', '-preset', 'medium', '-crf', '19', '-maxrate', '6M', '-bufsize', '12M', '-pix_fmt', 'yuv420p', '-r', String(FPS), '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-movflags', '+faststart', '-threads', THREADS, out], jd);
  const cover = path.join(OUTD, id + '_cover.jpg');
  await run(FFMPEG, ['-y', '-v', 'error', '-ss', '0.8', '-i', out, '-frames:v', '1', '-q:v', '3', cover], jd);
  const r = { ok: true, id, method: 'ffmpeg-motion-fallback', file: out, cover, duration: await dur(out), width: W, height: H, size: fs.statSync(out).size, coverSize: fs.statSync(cover).size, voice: voice ? (spec.voice || 'ar-AE-FatimaNeural') : 'none (tts failed)', music: 'original procedural pad 96 BPM', stills: stills.map((s) => s.file), beats: P.segs.map((s) => [+s.start.toFixed(2), +s.end.toFixed(2)]) };
  fs.writeFileSync(path.join(jd, 'result.json'), JSON.stringify(r, null, 1)); return r;
}
module.exports = { render, plan, library };
if (require.main === module) render(JSON.parse(fs.readFileSync(process.argv[2], 'utf8'))).then((r) => console.log(JSON.stringify(r, null, 1))).catch((e) => { console.error(e.message); process.exit(1); });
