"""Hoppy Heart Sensory — free episode renderer, v2 "Episode-1 look" (Pillow + numpy + ffmpeg, no paid generation).
Characters: the Episode-1 "Meet the Fruit Band!" 3D cast (Berry Bop, Zippy Zest, Nana Noodle, Melo, Draco, Pip) as
transparent cutouts packed in assets_pack_*.json (our own art, see ASSETS_LICENSE.md), animated in code: bubble entrances,
squash-and-stretch hops, spin, clap sparkles, sway, soft glow and ground shadows.
Worlds: Episode-1 style soft pastel skies, puffy clouds, rolling hills / cloud floors, balloons and stars, drawn in
code with slow parallax; looks change with 4 s crossfades (flash-free). Ep-1 intro card, end card and corner badge.
Music: original procedural instrumental (numpy), no third-party audio.
Usage: python render_episode.py '<json spec>' <outdir>
spec: {episode, world, minutes (6), shorts (2), shortSeconds (40), fps (24), seed, thumbText, star, only: 'all'|'long'|'shorts'|'sample'}
Outputs in outdir: episode_<k>.mp4 (1920x1080), short_<n>_<k>.mp4 (1080x1920), thumbnail_<k>.jpg (1280x720)."""
import sys, os, json, math, random, subprocess, wave, zlib
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__)); ASSETS = os.path.join(HERE, 'assets')
_PACK = {}
def asset(name):
    """our own Ep-1 art: ./assets/<name>.(png|webp|jpg) if present, else the text packs assets_pack_*.json (base64 webp)"""
    import glob, base64, io
    base = os.path.splitext(name)[0]
    for ext in ('.png', '.webp', '.jpg'):
        p = os.path.join(ASSETS, base + ext)
        if os.path.exists(p): return Image.open(p)
    if not _PACK:
        for f in sorted(glob.glob(os.path.join(HERE, 'assets_pack_*.json'))): _PACK.update(json.load(open(f)))
    return Image.open(io.BytesIO(base64.b64decode(_PACK[base + '.webp'])))
FF = os.environ.get('FFMPEG', 'ffmpeg')
FONT_DIRS = [os.environ.get('KR_FONTS', ''), os.path.join(HERE, '..', 'fonts'), '/usr/share/fonts/truetype/sand-box/google']
_fc = {}
def font(size):
    if size in _fc: return _fc[size]
    f = None
    for d in FONT_DIRS:
        for p in (os.path.join(d, 'Fredoka', 'Fredoka-VariableFont_wdth,wght.ttf'), os.path.join(d, 'Fredoka-VariableFont_wdth,wght.ttf'), os.path.join(d, 'Fredoka.ttf')):
            if d and os.path.exists(p):
                f = ImageFont.truetype(p, size)
                try: f.set_variation_by_axes([650, 100])
                except Exception: pass
                break
        if f: break
    _fc[size] = f or ImageFont.load_default(); return _fc[size]

BPM = 100.0; BEAT = 60.0 / BPM; SR = 44100
def hexc(h): h = h.lstrip('#'); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
def mix(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
def ease(t): t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)

# ---------------------------------------------------------------- cast (Episode-1 Fruit Band, lineup order = ep 1)
CAST = [  # key, name, role, relative height, bubble colour
    dict(k='melo', name='Melo', role='drum', rh=0.93, col='#ff6b7a'),
    dict(k='zippy', name='Zippy Zest', role='trumpet', rh=1.0, col='#ff9a2e'),
    dict(k='berry', name='Berry Bop', role='band leader', rh=1.0, col='#ff3b5c'),
    dict(k='nana', name='Nana Noodle', role='maracas', rh=1.06, col='#ffd23c'),
    dict(k='draco', name='Draco', role='xylophone', rh=1.06, col='#ff5fae'),
    dict(k='pip', name='Pip', role='tambourine', rh=0.9, col='#6a7bff'),
]
ALIAS = {'pina': 'draco', 'draco the dragon fruit': 'draco', 'berry bop': 'berry', 'zippy zest': 'zippy', 'nana noodle': 'nana'}
def cast_index(name):
    n = (name or '').strip().lower(); n = ALIAS.get(n, n)
    for i, c in enumerate(CAST):
        if c['k'] == n or c['name'].lower() == n: return i
    return 2

# ---------------------------------------------------------------- worlds: Episode-1 pastel looks (3 per world)
def L(sky, far, near, floor='hill', cloud='#ffffff', props='stars', flowers=True):
    return dict(sky=sky, far=far, near=near, floor=floor, cloud=cloud, props=props, flowers=flowers)
LILAC = L(('#d8c5f3', '#f1e8fb'), '#c9e7b4', ('#bfe3a0', '#9fd27e'), props='balloons')
MEADOW = L(('#a9d8f7', '#e6f5fc'), '#bfe4c2', ('#c8e8a6', '#a4d67f'), props='stars')
PINKCLOUD = L(('#bba8ea', '#f6d3e6'), '#f3d4ea', ('#fbd9e8', '#f2bfd6'), floor='cloud', cloud='#ffe6f1', props='stars', flowers=False)
WORLDS = {
    'orchard':        [LILAC, MEADOW, PINKCLOUD],
    'meadow farm':    [MEADOW, LILAC, L(('#ffd9c2', '#fff1e4'), '#d6e8b8', ('#c8e6a0', '#a8d683'), props='balloons')],
    'kitchen':        [L(('#ffe3cc', '#fff6ec'), '#f6dcc6', ('#f4cfb0', '#e8b994'), props='bubbles', flowers=False), LILAC, L(('#d9f0f7', '#fff8ef'), '#f7e2cf', ('#f3d2b4', '#e6bb97'), props='bubbles', flowers=False)],
    'snowy hillside': [L(('#bcdff6', '#eef7fd'), '#e4f1fb', ('#f8fcff', '#dcebf7'), floor='snow', props='snow', flowers=False), L(('#d4c8f2', '#f2eefc'), '#e8f0fb', ('#fbfdff', '#e0eaf7'), floor='snow', props='snow', flowers=False), PINKCLOUD],
    'cocoa bakery':   [L(('#f6dcc8', '#fdf0e6'), '#efd2bd', ('#e2b48f', '#cf9a73'), props='hearts', flowers=False), LILAC, L(('#ffd9e6', '#fff3ea'), '#f0d6c4', ('#e6bd9a', '#d4a27c'), props='hearts', flowers=False)],
    'Christmas hall': [L(('#cfe9dc', '#f6efe2'), '#e4f1e8', ('#fbf8f2', '#e9e2d6'), floor='snow', props='xmas', flowers=False), L(('#f6d6dc', '#fff3ec'), '#f3e6e6', ('#fbf8f2', '#ece3d8'), floor='snow', props='xmas', flowers=False), L(('#d5ccf2', '#f3eefb'), '#e8eaf6', ('#fcfbff', '#e6e2f3'), floor='snow', props='snow', flowers=False)],
    'glacier':        [L(('#b6e3f3', '#e9f8fd'), '#d7f0f8', ('#e8f7fc', '#c4e7f3'), floor='snow', props='snow', flowers=False), L(('#c9d2f5', '#eff3fd'), '#dbeaf8', ('#eef8fd', '#cfe6f4'), floor='snow', props='bubbles', flowers=False), PINKCLOUD],
    'candy shop':     [L(('#ffcfe6', '#fff0f7'), '#ffe0ee', ('#ffd0e4', '#f7b6d2'), floor='cloud', cloud='#fff0f8', props='bubbles', flowers=False), PINKCLOUD, LILAC],
    'firefly night':  [L(('#6f6fb8', '#b8a8de'), '#8790c8', ('#7f9fc8', '#6687b5'), props='fireflies', flowers=False), L(('#7b6db8', '#c2a8dc'), '#9a8fcf', ('#8aa2cf', '#6f86ba'), props='fireflies', flowers=False), L(('#6a80c0', '#b9b4e2'), '#8d9ed0', ('#8fb0d6', '#6d8fbd'), props='stars', flowers=False)],
    'donut shop':     [L(('#ffd6ea', '#fff3e8'), '#fbe0d8', ('#f8c9a8', '#ecb08a'), props='sprinkles', flowers=False), PINKCLOUD, LILAC],
}
# ---------------------------------------------------------------- music (original, procedural, gentle)
def music(seconds, seed, fade_in=2.0):
    rnd = random.Random(seed); n = int(seconds * SR); t = np.arange(n) / SR; out = np.zeros((n, 2), np.float32)
    def note(f, start, dur, amp, kind='mallet', pan=0.0):
        i0 = int(start * SR); m = min(int(dur * SR), n - i0)
        if m <= 0: return
        tt = np.arange(m) / SR
        if kind == 'mallet': w = (np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(4 * np.pi * f * tt)) * np.exp(-tt * 3.2)
        elif kind == 'pad': w = (np.sin(2 * np.pi * f * tt) + 0.5 * np.sin(2 * np.pi * f * 1.003 * tt)) * np.minimum(1, tt / 0.4) * np.minimum(1, (dur - tt) / 0.4)
        elif kind == 'bass': w = np.sin(2 * np.pi * f * tt) * np.exp(-tt * 1.6)
        elif kind == 'kick': w = np.sin(2 * np.pi * (55 + 70 * np.exp(-tt * 25)) * tt) * np.exp(-tt * 9)
        else: w = np.random.default_rng(i0).standard_normal(m) * np.exp(-tt * 40) * 0.5
        w = (w * amp).astype(np.float32)
        out[i0:i0 + m, 0] += w * (1 - pan) * 0.5 * 2 ** 0.5; out[i0:i0 + m, 1] += w * (1 + pan) * 0.5 * 2 ** 0.5
    mid = lambda m: 440.0 * 2 ** ((m - 69) / 12)
    key = rnd.choice([60, 62, 65, 67])
    prog = [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]]          # I V vi IV
    penta = [0, 2, 4, 7, 9, 12, 14, 16]
    motif = [rnd.choice(penta) for _ in range(8)]; motif2 = [rnd.choice(penta) for _ in range(8)]
    bar = BEAT * 4; nb = int(seconds / bar) + 1
    for b in range(nb):
        t0 = b * bar; ch = prog[b % 4]
        for c in ch: note(mid(key + c - 12), t0, bar, 0.035, 'pad', 0.0)
        note(mid(key + ch[0] - 24), t0, BEAT * 2, 0.16, 'bass'); note(mid(key + ch[0] - 24), t0 + BEAT * 2, BEAT * 2, 0.13, 'bass')
        for q in range(4):
            note(0, t0 + q * BEAT, 0.3, 0.22 if q % 2 == 0 else 0.15, 'kick')
            note(0, t0 + q * BEAT + BEAT / 2, 0.08, 0.05, 'shaker', 0.3)
        mm = motif if (b // 4) % 2 == 0 else motif2
        for e in range(8):
            if (b * 8 + e) % 7 == 6: continue
            p = mm[e] + (ch[0] if ch[0] < 9 else 0) % 5
            note(mid(key + p), t0 + e * BEAT / 2, BEAT, 0.09, 'mallet', -0.25 if e % 2 else 0.25)
    fade = np.minimum(1, np.minimum(t / max(0.01, fade_in), (seconds - t) / 3.0)).astype(np.float32)[:, None]
    out *= fade; pk = np.max(np.abs(out)) or 1.0; out = out / pk * 0.7
    return out


def write_wav(path, a):
    with wave.open(path, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((np.clip(a, -1, 1) * 32767).astype('<i2').tobytes())

# ---------------------------------------------------------------- small drawing helpers
def heart(d, cx, cy, s, fill):
    pts = []
    for i in range(48):
        t = i / 48 * 2 * math.pi
        x = 16 * math.sin(t) ** 3; y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((cx + x * s / 17, cy - y * s / 17))
    d.polygon(pts, fill=fill)
def star(d, cx, cy, r, fill, n=5, inner=0.48, rot=-math.pi / 2):
    pts = []
    for i in range(n * 2):
        rr = r if i % 2 == 0 else r * inner; a = rot + i * math.pi / n
        pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
    d.polygon(pts, fill=fill)
def vgrad(w, h, top, bot):
    a = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    g = np.array(hexc(top), np.float32) * (1 - a) + np.array(hexc(bot), np.float32) * a
    return np.repeat(g, w, axis=1)
PASTEL = ['#ff9ec7', '#ffd36e', '#9fd8ff', '#b9a6ff', '#a6f0c6', '#ffb38a']
BALLOON = ['#ff7eb0', '#ffc23d', '#6fc0ff', '#a487ff', '#7fdca6', '#ff9f6b']

def balloon_sprite(s, col):
    k = 3; S = int(s * k); im = Image.new('RGBA', (S, int(S * 1.7)), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    c = hexc(col)
    for i in range(10):
        q = i / 10; rr = S * 0.46 * (1 - q * 0.5); cx = S * 0.5 - S * 0.12 * q; cy = S * 0.56 - S * 0.14 * q
        d.ellipse([cx - rr, cy - rr * 1.12, cx + rr, cy + rr * 1.12], fill=mix(c, (255, 255, 255), q * 0.6) + (int(240 if i == 0 else 70),))
    d.ellipse([S * 0.28, S * 0.22, S * 0.4, S * 0.38], fill=(255, 255, 255, 170))
    d.line([(S * 0.5, S * 1.08), (S * 0.47, S * 1.35), (S * 0.53, S * 1.65)], fill=(255, 255, 255, 150), width=max(2, k * 2))
    return im.resize((s, int(s * 1.7)), Image.LANCZOS)

def puff(d, cx, cy, w, tint, alpha=255):
    """one puffy cartoon cloud: tinted underside, white top bumps"""
    base = hexc(tint); rnd = random.Random(int(cx * 7 + cy * 13))
    bumps = [(-0.32, 0.05, 0.3), (-0.1, -0.12, 0.36), (0.16, -0.06, 0.32), (0.36, 0.06, 0.24), (0.0, 0.1, 0.34)]
    for (bx, by, br) in bumps:
        r = br * w * rnd.uniform(0.9, 1.08)
        d.ellipse([cx + bx * w - r, cy + by * w - r + w * 0.05, cx + bx * w + r, cy + by * w + r + w * 0.05], fill=mix(base, (205, 190, 235), 0.35) + (alpha,))
    for (bx, by, br) in bumps:
        r = br * w * 0.96
        d.ellipse([cx + bx * w - r, cy + by * w - r, cx + bx * w + r, cy + by * w + r * 0.85], fill=base + (alpha,))
    d.ellipse([cx - w * 0.2, cy - w * 0.32, cx + w * 0.05, cy - w * 0.16], fill=(255, 255, 255, int(alpha * 0.7)))

class Look:
    """one Episode-1 style world look, pre-rendered as parallax layers"""
    def __init__(self, W, H, lk, seed, vertical):
        self.W, self.H, self.lk = W, H, lk; u = min(W, H) / 1080.0; self.u = u; rnd = random.Random(seed)
        self.m = m = int(80 * u)
        self.sky = Image.fromarray(vgrad(W, H, *lk['sky']).clip(0, 255).astype(np.uint8), 'RGB')
        gy = H * (0.72 if not vertical else 0.66)            # horizon
        self.gy = gy
        # clouds (tileable across W, slow drift)
        cl = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(cl)
        n = 5 if not vertical else 6
        for i in range(n):
            w = rnd.uniform(170, 300) * u; x = (i + rnd.uniform(0.1, 0.9)) * W / n; y = rnd.uniform(0.07, 0.42 if not vertical else 0.38) * gy
            for xx in (x - W, x, x + W): puff(d, xx, y, w, lk['cloud'], 235)
        self.clouds = cl.filter(ImageFilter.GaussianBlur(1.2 * u))
        Wb = W + 2 * m; xs = np.arange(Wb, dtype=np.float32); yy = np.arange(H, dtype=np.float32)[:, None]
        def hill(level, amps, col_top, col_bot, soft):
            ph = [rnd.uniform(0, 6.28) for _ in amps]
            y = level + sum(a * H * math.sin(1.0) * 0 + a * H * np.sin(xs / Wb * 2 * math.pi * f + p) for (a, f), p in zip(amps, ph))
            a = np.clip((yy - y[None, :]) / soft, 0, 1)
            g = vgrad(Wb, H, col_top, col_bot)
            rgba = np.dstack([g, a[..., None] * 255]).clip(0, 255).astype(np.uint8)
            return Image.fromarray(rgba, 'RGBA'), y
        fc = lk['far']; self.far, _ = hill(gy - 40 * u, [(0.03, 1.3), (0.015, 3.1)], fc, mix_hex(fc, lk['near'][1], 0.6), 2.0)
        if lk['floor'] == 'cloud':
            nl = Image.new('RGBA', (Wb, H), (0, 0, 0, 0)); d = ImageDraw.Draw(nl)
            g = Image.fromarray(vgrad(Wb, H, *lk['near']).clip(0, 255).astype(np.uint8), 'RGB')
            mask = Image.new('L', (Wb, H), 0); dm = ImageDraw.Draw(mask)
            dm.rectangle([0, gy + 60 * u, Wb, H], fill=255)
            x = -60 * u
            while x < Wb + 100 * u:
                r = rnd.uniform(70, 120) * u; dm.ellipse([x - r, gy + 40 * u - r * 0.7, x + r, gy + 40 * u + r * 1.3], fill=255); x += r * 1.3
            nl = g.convert('RGBA'); nl.putalpha(mask.filter(ImageFilter.GaussianBlur(1.5 * u)))
            d = ImageDraw.Draw(nl, 'RGBA')
            for i in range(26):                              # soft cloud tufts on the floor
                px = rnd.uniform(0, Wb); py = rnd.uniform(gy + 90 * u, H); r = rnd.uniform(40, 90) * u * (0.6 + (py - gy) / H)
                d.ellipse([px - r, py - r * 0.55, px + r, py + r * 0.55], fill=(255, 255, 255, 70))
            self.near = nl
        else:
            self.near, ny = hill(gy + 30 * u, [(0.02, 0.9), (0.012, 2.3)], lk['near'][0], lk['near'][1], 2.5)
            d = ImageDraw.Draw(self.near, 'RGBA')
            if lk['flowers']:
                for i in range(int(28 * (Wb / 2000))):
                    px = rnd.uniform(0, Wb); py = rnd.uniform(ny[int(min(Wb - 1, px))] + 25 * u, H - 10 * u)
                    r = (3 + 5 * (py - gy) / (H - gy)) * u
                    for k in range(5):
                        a = k * 1.2566; d.ellipse([px + math.cos(a) * r * 1.2 - r, py + math.sin(a) * r * 1.2 - r, px + math.cos(a) * r * 1.2 + r, py + math.sin(a) * r * 1.2 + r], fill=(255, 255, 255, 230))
                    d.ellipse([px - r * 0.8, py - r * 0.8, px + r * 0.8, py + r * 0.8], fill=(255, 214, 80, 255))
                for i in range(int(30 * (Wb / 2000))):           # grass tufts
                    px = rnd.uniform(0, Wb); py = rnd.uniform(ny[int(min(Wb - 1, px))] + 30 * u, H); r = 7 * u
                    c = mix(hexc(lk['near'][1]), (60, 140, 60), 0.35) + (180,)
                    for dx in (-1, 0, 1): d.line([(px + dx * r * 0.6, py), (px + dx * r * 1.1, py - r * 1.6)], fill=c, width=max(1, int(2 * u)))
            if lk['floor'] == 'snow':
                for i in range(40):
                    px = rnd.uniform(0, Wb); py = rnd.uniform(gy + 60 * u, H); r = rnd.uniform(2, 5) * u
                    d.ellipse([px - r, py - r, px + r, py + r], fill=(255, 255, 255, 200))
        # props
        self.props = [(rnd.random(), rnd.random(), rnd.uniform(0.6, 1.0), rnd.uniform(0, 6.28), rnd.choice(PASTEL)) for _ in range(34 if not vertical else 40)]
        self.balloons = [(rnd.random(), rnd.uniform(0.05, 0.5), rnd.uniform(0.7, 1.0), rnd.uniform(0, 6.28), balloon_sprite(int(rnd.uniform(50, 74) * u), BALLOON[i % 6])) for i in range(7)] if lk['props'] == 'balloons' else []
    def draw(self, t):
        W, H, u, m = self.W, self.H, self.u, self.m
        im = self.sky.copy()
        ox = int((t * 9 * u) % W)                                           # clouds drift slowly
        im.paste(self.clouds, (ox - W, 0), self.clouds); im.paste(self.clouds, (ox, 0), self.clouds)
        self.draw_props(im, t, back=True)
        cam = math.sin(t * 2 * math.pi / 26.0)                                # gentle parallax camera sway
        im.paste(self.far, (int(-m + cam * 14 * u), 0), self.far)
        im.paste(self.near, (int(-m + cam * 34 * u), 0), self.near)
        return im
    def draw_props(self, im, t, back=True):
        W, H, u = self.W, self.H, self.u; kind = self.lk['props']; d = ImageDraw.Draw(im, 'RGBA'); gy = self.gy
        for (x, y, s, ph, b) in self.balloons:
            yy = (y - t * 0.006 * s) % 0.62; xx = x + 0.012 * math.sin(t * 0.35 + ph)
            im.paste(b, (int(xx * W), int(yy * gy * 1.1)), b)
        for (x, y, s, ph, c) in self.props:
            a = int(120 + 70 * (0.5 + 0.5 * math.sin(ph + t * 0.5)))                 # slow twinkle
            col = hexc(c) + (a,); r = (7 + 9 * s) * u
            if kind in ('stars', 'balloons'):
                if s < 0.8: continue
                px = (x + 0.006 * math.sin(t * 0.2 + ph)) * W; py = y * gy * 0.85
                star(d, px, py, r * 1.2, col, 5, 0.5, ph * 0.2 - math.pi / 2)
            elif kind == 'snow':
                px = (x + 0.012 * math.sin(t * 0.3 + ph)) * W; py = ((y + t * 0.018 * s) % 1.0) * H
                d.ellipse([px - r * 0.6, py - r * 0.6, px + r * 0.6, py + r * 0.6], fill=(255, 255, 255, int(a * 1.1)))
            elif kind == 'bubbles':
                px = (x + 0.01 * math.sin(t * 0.4 + ph)) * W; py = ((y - t * 0.014 * s) % 1.0) * H; rr = r * 1.8
                d.ellipse([px - rr, py - rr, px + rr, py + rr], fill=(255, 255, 255, 40), outline=(255, 255, 255, 170), width=max(2, int(2 * u)))
                d.ellipse([px - rr * 0.55, py - rr * 0.6, px - rr * 0.15, py - rr * 0.25], fill=(255, 255, 255, 170))
            elif kind == 'hearts':
                if s < 0.75: continue
                px = (x + 0.006 * math.sin(t * 0.25 + ph)) * W; py = ((y - t * 0.01 * s) % 1.0) * gy
                heart(d, px, py, r * 1.1, col)
            elif kind == 'sprinkles':
                px = x * W; py = ((y + t * 0.012 * s) % 1.0) * H; ang = ph + t * 0.3
                d.line([(px - math.cos(ang) * r, py - math.sin(ang) * r), (px + math.cos(ang) * r, py + math.sin(ang) * r)], fill=col, width=max(3, int(5 * u)))
            elif kind == 'fireflies':
                px = (x + 0.02 * math.sin(t * 0.2 + ph)) * W; py = (y + 0.02 * math.cos(t * 0.23 + ph)) * gy
                for k, aa in ((3.2, 40), (1.8, 80), (0.8, 230)): d.ellipse([px - r * k * 0.5, py - r * k * 0.5, px + r * k * 0.5, py + r * k * 0.5], fill=(255, 245, 160, int(aa * a / 190)))
            elif kind == 'xmas':
                px = (x + 0.006 * math.sin(t * 0.2 + ph)) * W; py = y * gy * 0.85
                if s > 0.82: star(d, px, py, r * 1.3, (255, 214, 90, a), 5, 0.5)
                else: d.ellipse([px - r * 0.7, py - r * 0.7, px + r * 0.7, py + r * 0.7], fill=hexc(['#ff6b7a', '#7fd8a0', '#ffd36e'][int(s * 10) % 3]) + (a,))
def mix_hex(a, b, t): return '#%02x%02x%02x' % mix(hexc(a), hexc(b), t)

# ---------------------------------------------------------------- sprites (3D cutouts + soft glow)
class Sprite:
    def __init__(self, key, glow=(255, 255, 255)):
        self.src = asset(key).convert('RGBA'); self.glow = glow; self.cache = {}
    def get(self, h):
        h = max(8, int(round(h / 6.0)) * 6)
        if h in self.cache: return self.cache[h]
        w0, h0 = self.src.size; w = max(2, int(w0 * h / h0)); s = self.src.resize((w, h), Image.LANCZOS)
        pad = max(4, int(h * 0.05)); out = Image.new('RGBA', (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
        a = s.split()[3]; g = Image.new('L', out.size, 0); g.paste(a, (pad, pad))
        g = g.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(pad * 0.45)).point(lambda v: int(v * 0.42))
        out.paste(Image.new('RGBA', out.size, self.glow + (255,)), (0, 0), g)                 # soft halo
        out.alpha_composite(s, (pad, pad)); res = (out, pad); self.cache[h] = res
        if len(self.cache) > 40: self.cache.pop(next(iter(self.cache)))
        return res

class Clock:
    """music-driven beat clock (v3): beat position aligned so bar starts (downbeats) are multiples of 4, energy 0..1, accents"""
    def __init__(self, an):
        b = np.array(an['beats'], dtype=np.float64); ph = int(an.get('downbeat_phase', 0)); self.b = b
        self.idx0 = -ph                                              # beat index of b[0] so that b[ph] is index 0 (a bar start)
        self.e = np.array(an['energy'], dtype=np.float32); self.tempo = an['tempo']
        gap = 2.0 * 60.0 / max(60.0, self.tempo); acc = []                # thin accents: at most one clap-sparkle per 2 beats
        for x in sorted(an['accents'] or []):
            if not acc or x - acc[-1] >= gap: acc.append(x)
        self.acc = np.array(acc or [-99.0])
    def beat(self, t):
        b = self.b
        if t <= b[0]: return self.idx0 - (b[0] - t) / (b[1] - b[0])
        if t >= b[-1]: return self.idx0 + len(b) - 1 + (t - b[-1]) / (b[-1] - b[-2])
        k = int(np.searchsorted(b, t) - 1); return self.idx0 + k + (t - b[k]) / (b[k + 1] - b[k])
    def energy(self, t): i = int(t * 10); return float(self.e[min(max(i, 0), len(self.e) - 1)])
    def accent(self, t):
        """phase 0..1 over ~0.45 s after the most recent strong accent, or -1"""
        k = int(np.searchsorted(self.acc, t)) - 1
        if k < 0: return -1.0
        d = t - self.acc[k]; return d / 0.45 if d < 0.45 else -1.0
CLOCK = None
def pose(bt, move, energy=0.6):
    """8-beat (2-bar) signature dance, bar-aligned when music drives it: spin starts on the bar (beats 0-2), two hops landing ON
    beats 2 and 3, clap on beat 4, sway + small bounces 5-8. Hop height and sway scale with the music energy (0..1).
    returns hop, sx, sy, rot, mirror, clap"""
    hop = 0.0; sx = sy = 1.0; rot = 0.0; mir = False; clap = -1.0; g = 0.65 + 0.6 * energy
    if move == 'dance':
        if bt < 2:
            ph = ease(bt / 2.0); c = math.cos(ph * 2 * math.pi); sx = max(0.22, abs(c)); mir = c < 0
            hop = 0.04 * g * math.sin((bt / 2.0) * math.pi)
        elif bt < 4:
            ph = bt % 1.0; hop = math.sin(ph * math.pi) * 0.13 * g
            land = math.exp(-((ph if ph < 0.5 else ph - 1.0) / 0.075) ** 2)
            sy = 1 + 0.05 * math.sin(ph * math.pi) - 0.11 * land; sx = 1 - 0.03 * math.sin(ph * math.pi) + 0.09 * land
        elif bt < 5:
            ph = bt - 4; sy = 1 - 0.07 * abs(math.sin(ph * 2 * math.pi)); sx = 1 + 0.05 * abs(math.sin(ph * 2 * math.pi)); clap = ph
        else:
            ph = (bt - 5) / 3.0; rot = math.sin(ph * 2 * math.pi) * 8.0 * g; hop = 0.03 * g * abs(math.sin(ph * 3 * math.pi))
    elif move == 'bow':
        sy = 1 - 0.1 * math.sin(min(1.0, bt / 2.0) * math.pi); sx = 1 + 0.04 * math.sin(min(1.0, bt / 2.0) * math.pi)
    elif move == 'land':
        sy = 1 - 0.13 * bt; sx = 1 + 0.1 * bt
    return hop, sx, sy, rot, mir, clap

def put(im, spr, x, yf, h, t, beat_off=0.0, move='dance', alpha=1.0, land=0.0, fx=None):
    if alpha <= 0.01 or h < 10: return
    base, pad = spr.get(h); en = CLOCK.energy(t) if CLOCK else 0.6
    bt = ((CLOCK.beat(t) if CLOCK else t / BEAT) + beat_off) % 8.0
    hop, sx, sy, rot, mir, clap = pose(land if move == 'land' else bt, move, en)
    if CLOCK and move == 'dance' and clap < 0:                      # clap sparkles + a little squash on strong musical accents
        ac = CLOCK.accent(t)
        if ac >= 0: clap = ac; sy *= 1 - 0.05 * math.sin(ac * math.pi); sx *= 1 + 0.035 * math.sin(ac * math.pi)
    sh = h * (1 - min(1.0, hop * 3)) ; d = ImageDraw.Draw(im, 'RGBA')           # ground shadow
    sw = base.size[0] * 0.36 * (1 - hop * 2.2)
    d.ellipse([x - sw, yf - h * 0.035, x + sw, yf + h * 0.035], fill=(80, 60, 120, int(55 * alpha)))
    w = max(2, int(base.size[0] * sx)); hh = max(2, int(base.size[1] * sy))
    s = base.resize((w, hh), Image.BILINEAR) if (w, hh) != base.size else base
    if mir: s = s.transpose(Image.FLIP_LEFT_RIGHT)
    if abs(rot) > 0.2: s = s.rotate(rot, resample=Image.BILINEAR, center=(w / 2, hh - pad * sy))
    if alpha < 0.99:
        s = s.copy(); s.putalpha(s.split()[3].point(lambda v: int(v * alpha)))
    py = yf - hop * h - hh + pad * sy
    im.paste(s, (int(x - w / 2), int(py)), s)
    if clap >= 0 and fx is not None:                                               # clap: little hearts float up
        q = clap; a = int(200 * math.sin(q * math.pi) * alpha)
        for k, sg in enumerate((-1, 1)):
            heart(d, x + sg * h * (0.32 + 0.1 * q), yf - h * (0.75 + 0.35 * q), h * 0.045, hexc(fx) + (a,))
        star(d, x, yf - h * (1.02 + 0.2 * q), h * 0.04, (255, 236, 150, a), 5, 0.5)

def bubble(im, x, cy, r, p, col, u):
    """entrance bubble: soft translucent sphere; opens with fading rings (no bright flash)"""
    d = ImageDraw.Draw(im, 'RGBA'); c = hexc(col); lc = mix(c, (255, 255, 255), 0.5)
    if p < 0.7:
        d.ellipse([x - r, cy - r, x + r, cy + r], fill=lc + (38,), outline=(255, 255, 255, 190), width=max(2, int(4 * u)))
        d.ellipse([x - r * 0.62, cy - r * 0.7, x - r * 0.22, cy - r * 0.38], fill=(255, 255, 255, 150))
    else:
        q = (p - 0.7) / 0.3
        for k in range(2):
            rr = r * (1 + 0.35 * q + 0.18 * k); a = int(150 * (1 - q) * (1 - 0.4 * k))
            d.ellipse([x - rr, cy - rr, x + rr, cy + rr], outline=(255, 255, 255, a), width=max(2, int(3 * u)))
        for k in range(6):
            ang = k / 6 * 6.283 + 0.3; rr = r * (1 + 0.6 * q)
            d.ellipse([x + math.cos(ang) * rr - 6 * u, cy + math.sin(ang) * rr - 6 * u, x + math.cos(ang) * rr + 6 * u, cy + math.sin(ang) * rr + 6 * u], fill=lc + (int(170 * (1 - q)),))

def label(im, x, y, name, role, alpha, u):
    if alpha <= 0.02: return
    lay = Image.new('RGBA', (int(900 * u), int(190 * u)), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    f1 = font(int(86 * u)); f2 = font(int(44 * u)); cx = lay.size[0] / 2
    d.text((cx, 70 * u), name, font=f1, anchor='mm', fill=(255, 255, 255), stroke_width=int(9 * u), stroke_fill=(110, 60, 190))
    d.text((cx, 150 * u), role, font=f2, anchor='mm', fill=(255, 255, 255), stroke_width=int(7 * u), stroke_fill=(110, 60, 190))
    if alpha < 0.99: lay.putalpha(lay.split()[3].point(lambda v: int(v * alpha)))
    im.paste(lay, (int(x - lay.size[0] / 2), int(y - lay.size[1] / 2)), lay)

# ---------------------------------------------------------------- layouts: (x, feet_y, height, alpha, beat_offset)
def layouts(W, H, vertical):
    n = len(CAST); rh = [c['rh'] for c in CAST]
    if not vertical:
        def row(t): return [(W * (0.125 + 0.15 * i), H * 0.9, H * 0.42 * rh[i], 1.0, 0.0) for i in range(n)]
        def wave(t): return [(W * (0.125 + 0.15 * i), H * 0.9, H * 0.42 * rh[i], 1.0, i * 0.5) for i in range(n)]
        def spot(t, who):
            p = [(W * (0.125 + 0.15 * i), H * 0.9, H * 0.42 * rh[i], 0.0, 0.0) for i in range(n)]
            p[who] = (W * 0.5, H * 0.86, H * 0.66 * rh[who], 1.0, 0.0); return p
        def rows2(t):
            back = [0, 2, 4]; P = [None] * n
            for j, i in enumerate(back): P[i] = (W * (0.27 + 0.23 * j), H * 0.76, H * 0.31 * rh[i], 1.0, 1.0)
            for j, i in enumerate([1, 3, 5]): P[i] = (W * (0.2 + 0.3 * j), H * 0.95, H * 0.41 * rh[i], 1.0, 0.0)
            return P
        def pairs(t):
            return [(W * (0.19 + 0.31 * (i // 2)) + (-1 if i % 2 == 0 else 1) * W * 0.065, H * 0.9, H * 0.41 * rh[i], 1.0, (i // 2) * 1.0) for i in range(n)]
        def orbit(t):
            P = []
            for i in range(n):
                a = t * 0.16 + i * 2 * math.pi / n; dep = 0.5 + 0.5 * math.sin(a)
                P.append((W / 2 + math.cos(a) * W * 0.33, H * (0.8 + 0.1 * dep), H * (0.3 + 0.11 * dep) * rh[i], 1.0, 0.0))
            return P
        return dict(row=row, wave=wave, spot=spot, rows2=rows2, pairs=pairs, orbit=orbit)
    def vrow2(t):
        P = [None] * n
        for j, i in enumerate([0, 2, 4]): P[i] = (W * (0.2 + 0.3 * j), H * 0.72, H * 0.2 * rh[i], 1.0, 1.0)
        for j, i in enumerate([1, 3, 5]): P[i] = (W * (0.2 + 0.3 * j), H * 0.91, H * 0.235 * rh[i], 1.0, 0.0)
        return P
    def vspot(t, who):
        p = vrow2(t); p = [(a, b, c, 0.0, e) for (a, b, c, _, e) in p]; p[who] = (W * 0.5, H * 0.84, H * 0.42 * rh[who], 1.0, 0.0); return p
    def vtrio(t, who):
        p = vrow2(t); p = [(a, b, c, 0.0, e) for (a, b, c, _, e) in p]
        for j, i in enumerate([(who + 5) % n, who, (who + 1) % n]): p[i] = (W * (0.2 + 0.3 * j), H * (0.88 if j != 1 else 0.86), H * (0.24 if j != 1 else 0.3) * rh[i], 1.0, j * 0.5)
        return p
    return dict(row=vrow2, wave=vrow2, rows2=vrow2, pairs=vrow2, orbit=vrow2, spot=vspot, trio=vtrio)

class Plan:
    """sequence of (formation, who, start, dur); glides between formations over `glide` s"""
    def __init__(self, L, segs, glide):
        self.L, self.segs, self.glide = L, segs, glide
    def P(self, j, t):
        k, who, _, _ = self.segs[max(0, min(j, len(self.segs) - 1))]
        return self.L[k](t, who) if who is not None else self.L[k](t)
    def at(self, t):
        j = 0
        for i, s in enumerate(self.segs):
            if t >= s[2]: j = i
        k, who, st, du = self.segs[j]; a = self.P(j, t); f = t - st
        if j + 1 < len(self.segs) and f > du - self.glide:
            b = self.P(j + 1, t); q = ease((f - (du - self.glide)) / self.glide)
            a = [tuple(a[i][m] + (b[i][m] - a[i][m]) * q for m in range(5)) for i in range(len(a))]
            lab = (who if k == 'spot' else None, 1 - q)
        else: lab = (who if k == 'spot' else None, ease(min(1.0, f / self.glide)))
        return a, lab

# ---------------------------------------------------------------- scene
class Scene:
    def __init__(self, W, H, world, seed, vertical):
        self.W, self.H, self.vertical = W, H, vertical; u = min(W, H) / 1080.0; self.u = u
        looks = WORLDS.get(world) or WORLDS['orchard']
        self.looks = [Look(W, H, lk, seed + 17 * i, vertical) for i, lk in enumerate(looks)]
        glow = (255, 214, 245) if looks[0]['props'] != 'fireflies' else (255, 245, 170)
        self.spr = [Sprite(c['k'], glow) for c in CAST]
        b = asset('badge').convert('RGBA'); bs = int(96 * u); self.badge = b.resize((bs, bs), Image.LANCZOS)
        def card(n):
            im = asset(n).convert('RGB')
            if vertical:                                          # centre-crop the 16:9 card into 9:16 over a matching gradient
                bg = Image.fromarray(vgrad(W, H, '#d9ecfb', '#efe0fb').astype(np.uint8), 'RGB'); s = im.resize((int(W * 1.6), int(W * 1.6 * 9 / 16)), Image.LANCZOS)
                bg.paste(s.crop((int((s.size[0] - W) / 2), 0, int((s.size[0] + W) / 2), s.size[1])), (0, int(H / 2 - s.size[1] / 2))); return bg
            return im.resize((W, H), Image.LANCZOS)
        self.intro = card('intro_card.jpg'); self.end = card('end_card.jpg')
        self.look_len = 38.4
    def bg(self, t, offset=0.0):
        tt = t + offset; i = int(tt // self.look_len); f = tt % self.look_len; n = len(self.looks)
        a = self.looks[i % n].draw(t)
        if f > self.look_len - 4.0:                                 # 4 s soft crossfade between looks
            b = self.looks[(i + 1) % n].draw(t); return Image.blend(a, b, ease((f - (self.look_len - 4.0)) / 4.0))
        return a
    def badge_on(self, im):
        u = self.u; im.paste(self.badge, (int(29 * u), int(self.H - self.badge.size[1] - 27 * u)), self.badge)

def draw_cast(S, im, t, pos, enter0=None, T=None, outro0=None, fade_end=None):
    u = S.u; order = sorted(range(len(CAST)), key=lambda i: pos[i][1])
    for i in order:
        x, yf, h, al, bo = pos[i]
        if fade_end is not None: al *= fade_end
        move = 'dance'
        if outro0 is not None and t > outro0: move = 'bow'
        if enter0 is not None:
            e = enter0 + i * BEAT * 2.5; dur = BEAT * 2.5
            if t < e: continue
            p = (t - e) / dur
            if p < 1.0:
                r = h * 0.48; tgt = yf - h * 0.5; cy = (S.H + r) + (tgt - (S.H + r)) * ease(min(1.0, p / 0.7))
                if p < 0.7:
                    put(im, S.spr[i], x, cy + h * 0.31, h * 0.62, t, move='sway', alpha=al * 0.95)
                else:
                    q = (p - 0.7) / 0.3; hh = h * (0.62 + 0.38 * ease(q)); put(im, S.spr[i], x, yf, hh, t, move='land', land=math.sin(q * math.pi), alpha=al)
                bubble(im, x, cy, r, p, CAST[i]['col'], u); continue
        put(im, S.spr[i], x, yf, h, t, beat_off=bo, move=move, alpha=al, fx=CAST[i]['col'])

def episode_plan(L, T, seed, vertical, star_i):
    rnd = random.Random(seed); bar = BEAT * 4; segs = []
    if vertical:
        seg = BEAT * 8; t = 0.0; order = [star_i] + [i for i in [2, 1, 3, 0, 4, 5] if i != star_i]
        seq = [('row', None)] + [(('spot' if k % 2 == 0 else 'trio'), w) for k, w in enumerate(order)]
        k = 0
        while t < T - 0.01:
            kind = seq[k % len(seq)] if t < T - seg * 1.5 else ('row', None)
            segs.append((kind[0], kind[1], t, seg)); t += seg; k += 1
        return Plan(L, segs, 1.2)
    t0 = 4.5 + len(CAST) * BEAT * 2.5 + bar              # after the bubble entrances
    segs.append(('row', None, 0.0, t0)); t = t0
    order = [star_i] + [i for i in [2, 1, 3, 0, 4, 5] if i != star_i]
    groups = ['wave', 'pairs', 'orbit', 'rows2', 'row']; k = 0
    while True:                                           # Ep-1 rhythm: ~10 s solo, ~14 s group, alternating
        seg = bar * (4 if k % 2 == 0 else 6)
        if t + seg > T - 10.0: break
        if k % 2 == 0: segs.append(('spot', order[(k // 2) % 6], t, seg))
        else: segs.append((groups[(k // 2) % len(groups)], None, t, seg))
        t += seg; k += 1
    segs.append(('row', None, t, T - t + 1))
    return Plan(L, segs, 2.5)

def frame(S, plan, t, T, mode, hook=None):
    W, H, u = S.W, S.H, S.u
    if mode == 'long':
        if t < 3.0: return S.intro.copy()
        im = S.bg(t)
        if t < 4.5: im = Image.blend(S.intro, im, ease((t - 3.0) / 1.5))
        pos, (who, la) = plan.at(t)
        draw_cast(S, im, t, pos, enter0=4.5, outro0=T - 8.0)
        if who is not None: label(im, W * 0.5, H * 0.87, CAST[who]['name'], CAST[who]['role'], la, u)
        S.badge_on(im)
        if t > T - 3.5: im = Image.blend(im, S.end, ease((t - (T - 3.5)) / 1.5))
        return im
    im = S.bg(t, 6.0); pos, (who, la) = plan.at(t)
    draw_cast(S, im, t, pos)
    if who is not None: label(im, W * 0.5, H * 0.885, CAST[who]['name'], CAST[who]['role'], la, u * 1.05)
    if hook and t < 4.5:                                          # sound-off hook, readable from frame 1
        a = 1.0 if t < 3.5 else 1 - ease(t - 3.5)
        lay = Image.new('RGBA', (W, int(420 * u)), (0, 0, 0, 0)); d = ImageDraw.Draw(lay); ws = hook.split(); mid = (len(ws) + 1) // 2
        for j, (txt, col) in enumerate(((' '.join(ws[:mid]), (255, 214, 60)), (' '.join(ws[mid:]), (255, 110, 170)))):
            fs = int(128 * u)
            while fs > 50 and d.textlength(txt.upper(), font=font(fs)) > W * 0.88: fs -= 6
            d.text((W / 2, 110 * u + j * 150 * u), txt.upper(), font=font(fs), anchor='mm', fill=col, stroke_width=int(12 * u), stroke_fill=(100, 50, 170))
        if a < 0.99: lay.putalpha(lay.split()[3].point(lambda v: int(v * a)))
        im.paste(lay, (0, int(H * 0.08)), lay)
    S.badge_on(im)
    return im

def render(out, W, H, T, fps, world, seed, vertical, wav, star_i=2, hook=None):
    S = Scene(W, H, world, seed, vertical); plan = episode_plan(layouts(W, H, vertical), T, seed, vertical, star_i)
    cmd = [FF, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-', '-i', wav,
           '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p', '-threads', '2',
           '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(int(T * fps)):
        p.stdin.write(frame(S, plan, f / fps, T, 'short' if vertical else 'long', hook).tobytes())
    p.stdin.close(); p.wait()
    if p.returncode: raise RuntimeError('ffmpeg failed')

def thumbnail(path, world, title, star_i=2):
    W, H = 1280, 720; lk = (WORLDS.get(world) or WORLDS['orchard'])[1 if world == 'orchard' else 0]
    look = Look(W, H, lk, 7, False); im = look.draw(3.0); u = H / 1080.0
    big = Sprite(CAST[star_i]['k']).get(int(H * 0.86))[0]; im.paste(big, (W - big.size[0] - 30, H - big.size[1] + 10), big)
    d = ImageDraw.Draw(im, 'RGBA')
    for j, i in enumerate([c for c in (3, 5, 1, 2) if c != star_i][:2]):
        s = Sprite(CAST[i]['k']).get(int(H * 0.42))[0]; x = 230 + j * 210; yf = H - 40 - j * 8
        d.ellipse([x - 70, yf - 10, x + 70, yf + 10], fill=(80, 60, 120, 50)); im.paste(s, (int(x - s.size[0] / 2), int(yf - s.size[1] + 12)), s)
    ws = (title or 'Fruit Band').upper().split()
    lines = [' '.join(ws[:1]), ' '.join(ws[1:3])] if len(ws) > 1 else [ws[0]]
    for j, (txt, col) in enumerate(zip(lines, ((255, 206, 40), (255, 100, 170)))):
        if not txt: continue
        fs = 150
        while fs > 60 and d.textlength(txt, font=font(fs)) > W * 0.58: fs -= 6
        d.text((40, 30 + j * 155), txt, font=font(fs), fill=col, stroke_width=14, stroke_fill=(100, 50, 170))
    im.convert('RGB').save(path, quality=92)

def pick_tracks(spec, seed):
    """spec.music: list of paths | 'library' (default) | 'code'. Library = KR_MUSIC (or <out>/../music/library)/manifest.json,
    YouTube Audio Library tracks only; tracks needing attribution are allowed only when their attribution text is stored."""
    m = spec.get('music', 'library')
    if m == 'code': return []
    if isinstance(m, list): return [{'path': p, 'file': os.path.basename(p)} for p in m if os.path.exists(p)]
    lib = os.environ.get('KR_MUSIC') or os.path.join(os.path.dirname(os.environ.get('KR_OUT') or os.path.join(HERE, '..', 'out')), 'music', 'library')
    mf = os.path.join(lib, 'manifest.json')
    if not os.path.exists(mf): return []
    out = []
    for t in json.load(open(mf, encoding='utf-8')):
        p = os.path.join(lib, t.get('file') or '')
        if not os.path.exists(p) or str(t.get('source', '')).lower() != 'youtube audio library': continue
        if 'attribution' in str(t.get('license', '')).lower() and 'not' not in str(t.get('license', '')).lower() and not t.get('attribution'): continue
        if spec.get('mood') and t.get('mood') and spec['mood'] not in str(t['mood']): continue
        out.append(dict(t, path=p))
    return out

if __name__ == '__main__':
    spec = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    outd = sys.argv[2] if len(sys.argv) > 2 else '.'; os.makedirs(outd, exist_ok=True)
    k = str(spec.get('episode') or 'fruit-band-party'); world = spec.get('world') or 'orchard'; fps = int(spec.get('fps') or 24)
    seed = int(spec.get('seed') or zlib.crc32(k.encode()) % 100000)
    mins = float(spec.get('minutes') or 6); short_s = float(spec.get('shortSeconds') or 40); nsh = int(spec.get('shorts', 2))
    only = spec.get('only') or 'all'; star_i = cast_index(spec.get('star') or 'Berry Bop')
    tmp = os.path.join(outd, '_audio'); os.makedirs(tmp, exist_ok=True)
    titles = {'orchard': 'Fruit Band Dance Party', 'snowy hillside': 'Snowy Hill Dance Party', 'Christmas hall': 'Christmas Dance Party', 'firefly night': 'Whimsical Flight'}
    ttl = spec.get('thumbText') or titles.get(world, 'Fruit Band ' + world.title() + ' Dance')
    thumbnail(os.path.join(outd, f'thumbnail_{k}.jpg'), world, ttl, star_i)
    jobs = []
    if only in ('all', 'long'): jobs.append((f'episode_{k}.mp4', 1920, 1080, mins * 60, False, seed))
    if only in ('all', 'shorts', 'sample'):
        for i in range(nsh if only != 'sample' else 1): jobs.append((f'short_{i + 1}_{k}.mp4', 1080, 1920, short_s if only != 'sample' else float(spec.get('sampleSeconds') or 12), True, seed + 101 * (i + 1)))
    hook = spec.get('hook') or 'Dance with the Fruit Band'
    tracks = pick_tracks(spec, seed)                                 # YouTube Audio Library tracks from the VPS library (manifest)
    credits = []
    for name, W, H, T, vert, sd in jobs:
        wav = os.path.join(tmp, name + '.wav')
        if tracks:
            import beats as BT
            order = tracks[(sd % len(tracks)):] + tracks[:(sd % len(tracks))]
            audio = BT.load_playlist([t['path'] for t in order], T, fade_in=0.05 if vert else 2.0); an = BT.analyze(audio)
            CLOCK = Clock(an); BEAT = 60.0 / an['tempo']; write_wav(wav, audio)
            used = order[:max(1, int(math.ceil(T / 150.0)))]; credits.append({'video': name, 'tempo': round(an['tempo'], 1), 'beats': len(an['beats']), 'accents': len(an['accents']), 'tracks': [{k: t.get(k) for k in ('file', 'title', 'artist', 'license', 'attribution')} for t in used]})
        else:
            if spec.get('requireLibrary'): raise RuntimeError('no YouTube Audio Library tracks in the music library')
            CLOCK = None; BEAT = 60.0 / BPM; write_wav(wav, music(T, sd, fade_in=0.05 if vert else 2.0)); credits.append({'video': name, 'tracks': [], 'music': 'procedural (code)'})
        render(os.path.join(outd, name), W, H, T, fps, world, sd, vert, wav, (star_i + (1 if vert and sd != seed + 101 else 0) * 2) % 6 if vert else star_i, hook if vert else None)
        os.remove(wav); print('rendered', name, T, 's', flush=True)
    json.dump(credits, open(os.path.join(outd, '_music.json'), 'w'), ensure_ascii=False, indent=1)
    try: os.rmdir(tmp)
    except OSError: pass
