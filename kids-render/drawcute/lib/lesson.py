"""Generic lesson builder + renderer.  Give it a character definition from chars.py."""
import math, os, subprocess, json, multiprocessing as mp
import os as _o2
_FF = _o2.environ.get("FFMPEG", "ffmpeg"); _FP = _o2.environ.get("FFPROBE", _FF.replace("ffmpeg", "ffprobe"))
import numpy as np
import skia
import engine, audio
from engine import col, text, pill, ease

NUM = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen"]
YOUR_TURN = ["Your turn! Take your time.", "Now you try it!", "Your turn! You can do it!",
             "Now draw it on your paper.", "Your turn! Go slowly.", "You try! Nice and easy.",
             "Your turn! I will wait for you.", "Now you draw it!", "Pencil ready? Your turn!",
             "Okay, now it's your turn!", "Give it a try on your paper!", "Your turn, little artist!"]
CHEER = ["Great job!", "Wonderful!", "You are doing so well!", "Super!", "Nice work!", "Beautiful!", "Yay! Well done!", "Amazing!",
         "Fantastic!", "Look at you go!", "So good!", "High five!", "Awesome drawing!"]


# =================================================================== timeline
class Timeline:
    def __init__(self):
        self.segs = []      # dict(kind, t0, t1, ...)
        self.actions = []   # (t0, t1, 'line'|'color', [ids])
        self.voice = []     # (t, wav, text)
        self.sfx = []       # (t, name)
        self.pauses = []    # (t0, t1) "your turn" windows
        self.steps = []     # (t0, t1, label, ids) for badge/highlight
        self.total = 0.0

    def to_json(self):
        return dict(self.__dict__)

    @staticmethod
    def from_json(d):
        t = Timeline(); t.__dict__.update(d); return t


def split_action(ch, ids, t0, t1, kind):
    """Split a time window over several parts in order (by stroke length for lines)."""
    out = []
    if kind == "line":
        lens = [max(1.0, ch.length([i])) for i in ids]
    else:
        lens = [1.0 for i in ids]
    tot = sum(lens); t = t0
    for i, L in zip(ids, lens):
        d = (t1 - t0) * L / tot
        out.append((t, t + d, kind, [i])); t += d
    return out


def build_long(cdef, cfg, target=(360, 450)):
    target = cfg.get("TARGET", target)
    """Full 6–8 min lesson timeline with a 5-second finished-drawing hook. cfg: voice settings."""
    ch = engine.Character(cdef)
    sp = cdef["species"].lower()
    V = lambda s: audio.tts(s, cfg["VOICE"], cfg["VOICE_RATE"], cfg["VOICE_PITCH"])
    lines = {
        "hook": cdef.get("intro_line", f"Wow, look at this cute little {sp}! Let's draw it together, right now!"),
        "title": f"Today we will draw a cute {sp}, step by step. Get your paper, a pencil, and your crayons. Ready? Let's go!",
        "color": "Wow, what a great drawing! Now, let's color it in!",
        "finale": f"Ta-da! Look at our cute {sp}! It is so happy! You did a great job!",
        "recap": "Here are all the steps again. " + " ".join(f"Step {NUM[i]}, {s.get('name', '')}." for i, s in enumerate(cdef["steps"]) if s.get("name")) + " You can draw it again and again!",
        "warmup": "Before we start, let's warm up our hands! Wiggle your fingers. Wiggle, wiggle! Now draw a circle in the air. Round and round!",
        "outro": "Show your drawing to a grown-up! See you next time. Bye-bye!",
    }
    nxt = cfg.get("NEXT")
    if nxt:
        lines["outro"] = f"Next time, we will draw a cute {nxt.lower()}! Come back and draw with me. Show your drawing to a grown-up! Bye-bye!"
    # per-topic original wording (so lessons are not templated duplicates)
    for k_, v_ in (cdef.get("lines") or {}).items():
        if k_ == "outro" and nxt and "{next}" in v_: v_ = v_.replace("{next}", nxt.lower())
        elif k_ == "outro_nonext":
            if not nxt: lines["outro"] = v_
            continue
        elif k_ == "outro" and not nxt and "{next}" in v_: continue
        lines[k_] = v_
    import zlib as _z
    _off = _z.crc32(cdef["key"].split("@")[0].encode()) % 8
    var = list(cdef.get("variants", {}).values())
    if var:
        names = ", ".join(f"a {v['label'].lower()} {sp}" for v in var[:-1]) + f", and a {var[-1]['label'].lower()} {sp}"
        lines["bonus"] = f"You can use any colors you like! Look! Here is {names}. Which one is your favorite?"
    wav = {k: V(s) for k, s in lines.items()}
    steps = cdef["steps"]; csteps = cdef["color_steps"]
    swav = [V(s["say"]) for s in steps]
    cwav = [V(s["say"]) for s in csteps]
    stip = [V(s["tip"]) if s.get("tip") else None for s in steps]
    ctip = [V(s["tip"]) if s.get("tip") else None for s in csteps]
    ywav = [V(s) for s in YOUR_TURN]
    gwav = [V(s) for s in CHEER]

    def plan(pause):
        T = Timeline(); t = 0.0
        d = audio.duration
        # hook (first 5 s: finished, bouncing + "Let's draw it together!")
        h = max(5.5, d(wav["hook"]) + 0.6)
        T.segs.append(dict(kind="hook", t0=0, t1=h)); T.voice.append((0.25, wav["hook"], lines["hook"], d(wav["hook"]))); t = h
        h = d(wav["title"]) + 1.4
        T.segs.append(dict(kind="title", t0=t, t1=t + h)); T.voice.append((t + 0.5, wav["title"], lines["title"], audio.duration(wav["title"]))); t += h
        h = d(wav["warmup"]) + 1.5
        T.segs.append(dict(kind="warmup", t0=t, t1=t + h)); T.voice.append((t + 0.4, wav["warmup"], lines["warmup"], d(wav["warmup"]))); t += h
        L0 = t
        for n, (s, w) in enumerate(zip(steps, swav)):
            vd = d(w)
            a0 = t + 1.4
            ad = min(7.0, max(3.2, ch.length(s["parts"]) / 200.0))
            vend = t + 0.6 + vd
            T.voice.append((t + 0.6, w, s["say"], vd)); T.sfx.append((t + 0.1, "pop"))
            if stip[n]:
                T.voice.append((vend + 0.4, stip[n], s["tip"], d(stip[n]))); vend += 0.4 + d(stip[n])
            a1 = max(a0 + ad, vend - 1.0)
            end = max(vend, a1) + 0.5
            T.actions += split_action(ch, s["parts"], a0, a1, "line")
            yi = (n + _off) % len(YOUR_TURN); gi = (n * 3 + _off) % len(CHEER)
            yw = ywav[yi]
            T.pauses.append((end, end + pause)); T.voice.append((end + 0.2, yw, YOUR_TURN[yi], audio.duration(yw)))
            gw = gwav[gi]
            T.voice.append((end + pause - d(gw) - 0.6, gw, CHEER[gi], d(gw)))
            T.steps.append((t, end + pause, f"Step {n+1}", s["parts"], len(steps)))
            t = end + pause
        vd = d(wav["color"]) + 1.0
        T.voice.append((t + 0.3, wav["color"], lines["color"], audio.duration(wav["color"]))); T.sfx.append((t + 0.1, "chime"))
        T.steps.append((t, t + vd, "Color time!", [], 0)); t += vd
        for n, (s, w) in enumerate(zip(csteps, cwav)):
            vd = d(w)
            a0 = t + 0.7; ad = 1.8 + 1.0 * len([p for p in s["parts"] if not p.startswith("shine")])
            a1 = a0 + min(7.0, ad)
            vend = t + 0.5 + vd
            T.voice.append((t + 0.5, w, s["say"], vd))
            if ctip[n]:
                T.voice.append((vend + 0.4, ctip[n], s["tip"], d(ctip[n]))); vend += 0.4 + d(ctip[n])
            a1 = max(a1, vend - 0.8)
            end = max(vend, a1) + 0.45 + pause * 0.25
            T.actions += split_action(ch, s["parts"], a0, a1, "color")
            T.steps.append((t, end, "Color time!", s["parts"], -1))
            t = end
        T.segs.append(dict(kind="lesson", t0=L0, t1=t))
        h = d(wav["finale"]) + 3.0
        T.segs.append(dict(kind="finale", t0=t, t1=t + h)); T.voice.append((t + 0.6, wav["finale"], lines["finale"], audio.duration(wav["finale"]))); T.sfx.append((t + 0.2, "chime")); t += h
        if "bonus" in wav:
            h = d(wav["bonus"]) + 3.5
            T.segs.append(dict(kind="bonus", t0=t, t1=t + h)); T.voice.append((t + 0.5, wav["bonus"], lines["bonus"], d(wav["bonus"]))); T.sfx.append((t + 0.2, "chime")); t += h
        h = d(wav["recap"]) + 7.0
        T.segs.append(dict(kind="recap", t0=t, t1=t + h)); T.voice.append((t + 0.5, wav["recap"], lines["recap"], audio.duration(wav["recap"]))); t += h
        h = d(wav["outro"]) + 3.5
        T.segs.append(dict(kind="outro", t0=t, t1=t + h)); T.voice.append((t + 0.5, wav["outro"], lines["outro"], audio.duration(wav["outro"]))); t += h
        T.total = t; T.next = nxt
        return T

    pause = 5.0
    T = plan(pause)
    for _ in range(14):
        if T.total < target[0] and pause < 12: pause += 0.75
        elif T.total > target[1] and pause > 3.5: pause -= 0.75
        else: break
        T = plan(pause)
    T.pause = pause
    return T


def _pick(cdef, opts, salt=""):
    """Choose a wording per topic (stable), so Shorts are not templated duplicates. Topic may override via cdef['short_lines']."""
    import zlib
    return opts[zlib.crc32((cdef["key"].split("@")[0] + salt).encode()) % len(opts)]


def _V(cfg):
    return lambda s: audio.tts(s, cfg["VOICE"], cfg["VOICE_RATE"], cfg["VOICE_PITCH"])


def _finished_open(T, cfg, line, banner, banner2="", min_dur=1.5):
    """Every Short starts on the finished colored drawing for at least min_dur seconds, with an on-screen hook."""
    V = _V(cfg); d = audio.duration
    w = V(line)
    h = max(min_dur, d(w) + 0.40)
    T.voice.append((0.15, w, line, d(w)))
    T.sfx.append((0.0, "chime"))
    T.segs.append(dict(kind="fhook", t0=0, t1=h, banner=banner, banner2=banner2))
    return h


def _fast_lines(T, ch, cdef, t, per=0.55):
    for n, s in enumerate(cdef["steps"]):
        ad = per + min(0.6, ch.length(s["parts"]) / 3000)
        T.actions += split_action(ch, s["parts"], t, t + ad, "line"); T.sfx.append((t, "pop")); t += ad + 0.1
    return t


def build_short(cdef, cfg, variant="speed"):
    if variant == "colors": return build_short_colors(cdef, cfg)
    if variant == "coloring": return build_short_coloring(cdef, cfg)
    if variant == "vary": return build_short_vary(cdef, cfg)
    if variant == "recap": return build_short_recap(cdef, cfg)
    # speed-draw: open on the finished drawing, then draw fast, end on a reveal
    ch = engine.Character(cdef)
    sp = cdef["species"].lower()
    V = _V(cfg)
    T = Timeline(); T.variant = "speed"
    t = _finished_open(T, cfg, _pick(cdef, [f"Look at this cute {sp}! Let's draw it, super fast!", f"Can you draw this {sp} in a flash? Let's go!", f"Super speedy {sp} drawing! Ready, set, draw!", f"Watch me draw this cute {sp} super fast!"], "speed"), "Let's draw", "it super fast!")
    b = _pick(cdef, ["Ta-da! So cute! Now you try!", "Done! Wasn't that fast? Your turn!", "Ta-da! Now grab a pencil and try it!"], "speedend"); wb = V(b)
    L0 = t
    for n, s in enumerate(cdef["steps"]):
        ad = 1.2 + min(1.2, ch.length(s["parts"]) / 1500)
        T.actions += split_action(ch, s["parts"], t + 0.15, t + 0.15 + ad, "line")
        T.sfx.append((t, "pop"))
        T.steps.append((t, t + ad + 0.45, f"Step {n+1}", s["parts"], len(cdef["steps"]))); t += ad + 0.45
    for s in cdef["color_steps"]:
        ad = 0.6 + 0.45 * len(s["parts"])
        T.actions += split_action(ch, s["parts"], t + 0.1, t + 0.1 + ad, "color")
        T.steps.append((t, t + ad + 0.3, "Color!", s["parts"], -1)); t += ad + 0.3
    T.segs.append(dict(kind="lesson", t0=L0, t1=t))
    h = max(4.5, audio.duration(wb) + 1.6)
    T.segs.append(dict(kind="finale", t0=t, t1=t + h)); T.voice.append((t + 0.3, wb, b, audio.duration(wb))); T.sfx.append((t, "chime")); t += h
    T.total = t
    return T


def build_short_colors(cdef, cfg):
    """Open on the finished drawing, draw once fast, color it 3 ways, then 'Which one is your favorite?'"""
    V = _V(cfg); d = audio.duration; ch = engine.Character(cdef); sp = cdef["species"].lower()
    var = list(cdef["variants"].keys())[:3]
    T = Timeline(); T.variant = "colors"; T.vkeys = [cdef["key"].split("@")[0] + "@" + v for v in var]
    T.vlabels = [cdef["variants"][v]["label"] for v in var]
    t = _finished_open(T, cfg, _pick(cdef, [f"Which {sp} color is your favorite? Watch!", f"Three colors, one cute {sp}! Pick your favorite!", f"Which {sp} would you pick? Watch closely!", f"Let's color this {sp} three ways! Which one wins?"], "colors"), "Which color", "is your favorite?")
    L0 = t; t = _fast_lines(T, ch, cdef, t)
    T.segs.append(dict(kind="lesson", t0=L0, t1=t + 0.3)); t += 0.3
    for i, (k, lab) in enumerate(zip(T.vkeys, T.vlabels)):
        line = f"Number {NUM[i]}, {lab.lower()}!"; w = V(line)
        h = max(5.0, d(w) + 3.2)
        T.segs.append(dict(kind="vcolor", t0=t, t1=t + h, vi=i)); T.voice.append((t + 0.2, w, line, d(w))); T.sfx.append((t, "pop")); t += h
    b = f"{', '.join(l.lower() for l in T.vlabels[:-1])}, or {T.vlabels[-1].lower()}? Say your favorite out loud!"; wb = V(b)
    h = d(wb) + 3.5
    T.segs.append(dict(kind="vgrid", t0=t, t1=t + h)); T.voice.append((t + 0.4, wb, b, d(wb))); T.sfx.append((t, "chime")); t += h
    T.total = t; return T


def build_short_coloring(cdef, cfg):
    """Satisfying coloring: finished colored drawing first, then crayon the line art."""
    V = _V(cfg); d = audio.duration; ch = engine.Character(cdef); sp = cdef["species"].lower()
    T = Timeline(); T.variant = "coloring"
    t = _finished_open(T, cfg, _pick(cdef, [f"Look at this cute {sp}! Let's color it together!", f"Grab your crayons! Let's color a cute {sp}!", f"Coloring time! This {sp} needs some color!", f"So satisfying! Let's color this {sp} with me!"], "coloring"), "Color with me!")
    L0 = t
    T.actions.append((0.0, 0.0, "line", [p["id"] for p in cdef["parts"]]))
    for s in cdef["color_steps"]:
        say = s["say"].split(". ")[0].rstrip(".") + "."
        w = V(say); vd = d(w)
        ad = max(vd + 0.3, 1.4 + 0.5 * len(s["parts"]))
        T.voice.append((t + 0.15, w, say, vd))
        T.actions += split_action(ch, s["parts"], t + 0.2, t + 0.2 + ad, "color")
        T.steps.append((t, t + ad + 0.5, "Color!", s["parts"], -1)); t += ad + 0.5
    T.segs.append(dict(kind="lesson", t0=L0, t1=t))
    b = _pick(cdef, ["So beautiful! What colors will you use?", "All done! Which colors would you pick?", "Wow, so bright! Now color yours!"], "coloringend"); wb = V(b)
    h = max(4.5, d(wb) + 1.6)
    T.segs.append(dict(kind="finale", t0=t, t1=t + h)); T.voice.append((t + 0.3, wb, b, d(wb))); T.sfx.append((t, "chime")); t += h
    T.total = t; return T


def build_short_vary(cdef, cfg):
    """Second color/shape variation: finished styles appear one by one, then pick a favorite."""
    V = _V(cfg); d = audio.duration; sp = cdef["species"].lower()
    var = list(cdef.get("variants", {}).keys())[:3]
    T = Timeline(); T.variant = "vary"
    T.vkeys = [cdef["key"].split("@")[0] + "@" + v for v in var]
    T.vlabels = [cdef["variants"][v]["label"] for v in var]
    t = _finished_open(T, cfg, _pick(cdef, [f"Look at these cute {sp} drawings!", f"Three cute {sp} styles! Which is the best?", f"Same {sp}, three different looks!"], "vary"), "Which style", "is your favorite?")
    for i, lab in enumerate(T.vlabels):
        line = f"Here is a {lab.lower()} {sp}!"; w = V(line)
        h = max(6.5, d(w) + 4.0)
        T.segs.append(dict(kind="vshow", t0=t, t1=t + h, vi=i)); T.voice.append((t + 0.2, w, line, d(w))); T.sfx.append((t, "pop")); t += h
    b = f"{', '.join(l.lower() for l in T.vlabels[:-1])}, or {T.vlabels[-1].lower()}? Which style do you like best?"; wb = V(b)
    h = d(wb) + 3.5
    T.segs.append(dict(kind="vgrid", t0=t, t1=t + h)); T.voice.append((t + 0.4, wb, b, d(wb))); T.sfx.append((t, "chime")); t += h
    T.total = t; return T


def build_short_recap(cdef, cfg):
    """Finished recap draw-along: open on the finished drawing, then speedy named steps, reveal."""
    V = _V(cfg); d = audio.duration; ch = engine.Character(cdef); sp = cdef["species"].lower()
    T = Timeline(); T.variant = "recap"
    t = _finished_open(T, cfg, _pick(cdef, [f"Let's draw this cute {sp} together! Draw along with me!", f"Easy {sp} drawing! Follow me, step by step!", f"Get your pencil! We're drawing a cute {sp}!", f"You can draw this {sp}! Draw along with me!"], "recap"), "Draw along", "with me!")
    L0 = t
    n = len(cdef["steps"])
    for i, s in enumerate(cdef["steps"]):
        line = f"Step {NUM[i]}! {s.get('name', '').capitalize()}."
        w = V(line); vd = d(w)
        ad = max(1.0, min(2.2, ch.length(s["parts"]) / 900))
        T.voice.append((t + 0.05, w, line, vd))
        T.actions += split_action(ch, s["parts"], t + 0.15, t + 0.15 + ad, "line")
        T.sfx.append((t, "pop"))
        dur = max(ad, vd) + 0.35
        T.steps.append((t, t + dur, f"Step {i+1}", s["parts"], n)); t += dur
    for s in cdef["color_steps"]:
        ad = 0.5 + 0.35 * len(s["parts"])
        T.actions += split_action(ch, s["parts"], t + 0.08, t + 0.08 + ad, "color")
        T.steps.append((t, t + ad + 0.2, "Color!", s["parts"], -1)); t += ad + 0.2
    T.segs.append(dict(kind="lesson", t0=L0, t1=t))
    b = _pick(cdef, [f"You did it! A cute {sp}! Now you try!", f"Ta-da! Your very own {sp}!", f"Yay! A cute {sp}! Show a grown-up!"], "recapend"); wb = V(b)
    h = max(4.5, d(wb) + 1.6)
    T.segs.append(dict(kind="finale", t0=t, t1=t + h)); T.voice.append((t + 0.3, wb, b, d(wb))); T.sfx.append((t, "chime")); t += h
    T.total = t; return T


# =================================================================== renderer
class Renderer:
    def __init__(self, cdef, T, W, H, brand, title):
        self.cdef, self.T, self.W, self.H = cdef, T, W, H
        self.brand, self.title = brand, title
        self.ch = engine.Character(cdef)
        self.vert = H > W
        self.full = {p["id"]: 1.0 for p in cdef["parts"]}
        self.variant = getattr(T, "variant", "long") if not isinstance(T, dict) else "long"
        self._ref = None; self._thumbs = None; self._vc = {}
        # character placement
        if self.vert:
            self.cs, self.cx, self.cy = 1.0, 40, 430
        else:
            self.cs, self.cx, self.cy = 0.93, 960 - 465, -80

    # ---- state
    def progress(self, t):
        line = {p["id"]: 0.0 for p in self.cdef["parts"]}
        color = {p["id"]: 0.0 for p in self.cdef["parts"]}
        for (a0, a1, k, ids) in self.T.actions:
            if t < a0: continue
            pr = 1.0 if t >= a1 else (t - a0) / (a1 - a0)
            for i in ids:
                (line if k == "line" else color)[i] = pr
        return line, color

    def seg(self, t):
        for s in self.T.segs:
            if s["t0"] <= t < s["t1"]: return s
        return self.T.segs[-1]

    def caption(self, t):
        cur = None
        for (t0, w, s, d) in self.T.voice:
            if t0 - 0.15 <= t: cur = (t0, s, d)
        if cur is None: return None
        t0, s, d = cur
        return s if t <= t0 + d + 1.2 else None

    # ---- helpers
    def char_at(self, c, x, y, s, line=None, color=None, bounce=0.0, blink=0.0, highlight=None, hl=1.0, cursor=True):
        c.save(); c.translate(x, y); c.scale(s, s)
        if bounce:
            # squash & stretch anchored at the feet (y≈930 local)
            ph = bounce
            up = abs(math.sin(ph)) * 55
            sq = 1 + 0.06 * math.cos(2 * ph)
            c.translate(500, 930); c.translate(0, -up); c.scale(1 / sq ** 0.5, sq ** 0.5); c.translate(-500, -930)
        tip = self.ch.draw(c, line=line if line is not None else self.full, color=color if color is not None else self.full,
                           highlight=highlight, blink=blink, hl_amt=hl)
        c.restore()
        if cursor and tip:
            (px, py), kind, colr = tip
            X, Y = x + px * s, y + py * s
            if kind == "pencil": engine.draw_pencil(c, X, Y, 1.0 if not self.vert else 1.1)
            else: engine.draw_crayon(c, X, Y, colr, 1.0 if not self.vert else 1.1)

    def vkeys(self):
        k = getattr(self.T, "vkeys", None)
        if k: return k
        base = self.cdef["key"].split("@")[0]
        return [base + "@" + v for v in list(self.cdef.get("variants", {}).keys())[:3]]

    def vlabels(self):
        return getattr(self.T, "vlabels", None) or [v["label"] for v in list(self.cdef.get("variants", {}).values())[:3]]

    def vchar(self, key):
        if key not in self._vc:
            import chars
            self._vc[key] = (engine.Character(chars.get(key)), chars.get(key))
        return self._vc[key]

    def other_at(self, c, key, x, y, s, line=None, color=None, bounce=0.0, blink=0.0, cursor=True):
        ch, cd = self.vchar(key)
        full = {p["id"]: 1.0 for p in cd["parts"]}
        c.save(); c.translate(x, y); c.scale(s, s)
        if bounce:
            up = abs(math.sin(bounce)) * 55; sq = 1 + 0.06 * math.cos(2 * bounce)
            c.translate(500, 930); c.translate(0, -up); c.scale(1 / sq ** 0.5, sq ** 0.5); c.translate(-500, -930)
        tip = ch.draw(c, line=line if line is not None else full, color=color if color is not None else full, blink=blink)
        c.restore()
        if cursor and tip:
            (px, py), kind, colr = tip
            engine.draw_crayon(c, x + px * s, y + py * s, colr, 1.1)

    def seq_color(self, frac):
        """Color progress dict for sequential color_steps at overall fraction 0..1."""
        cs = self.cdef["color_steps"]; n = len(cs); out = {}
        for i, st in enumerate(cs):
            pr = max(0.0, min(1.0, frac * n - i))
            for pid in st["parts"]: out[pid] = pr
        return out

    def ref_image(self):
        if self._ref is None:
            s = skia.Surface(400, 400); cc = s.getCanvas(); cc.clear(col("#ffffff", 0))
            cc.scale(0.4, 0.4); self.ch.draw(cc, line=self.full, color=self.full)
            self._ref = s.makeImageSnapshot()
        return self._ref

    def blink(self, t):
        ph = t % 2.8
        return max(0.0, 1 - abs(ph - 0.12) / 0.12) if ph < 0.24 else 0.0

    def brand_mark(self, c, x, y, size=30, align="left"):
        text(c, "✎ " + self.brand if False else self.brand, x, y, size, color="#8a7fa8", weight=650, align=align)

    def caption_box(self, c, s, y_bottom, size=42, maxw=1500):
        lines = engine.wrap(s, size, maxw)
        lh = size * 1.25
        h = lh * len(lines) + 34
        w = max(engine.text_width(l, size, 600) for l in lines) + 70
        x = self.W / 2 - w / 2; y = y_bottom - h
        r = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x, y, w, h), 28, 28)
        c.drawRRect(r, skia.Paint(AntiAlias=True, Color=col("#ffffff", 0.94)))
        c.drawRRect(r, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=4, Color=col("#e6dcf5")))
        for i, l in enumerate(lines):
            text(c, l, self.W / 2, y + 17 + size * 0.95 + i * lh, size, weight=600)

    def confetti(self, c, t, n=26, seed=1):
        rng = np.random.default_rng(seed)
        cols = ["#ff6a8b", "#ffd84a", "#5ccb73", "#5aa8ff", "#c49bff", "#ffab3d"]
        for i in range(n):
            x0 = rng.uniform(0, self.W); sp = rng.uniform(90, 200); ph = rng.uniform(0, 10)
            y = (rng.uniform(0, self.H) + t * sp) % (self.H + 60) - 30
            x = x0 + 30 * math.sin(t * 2 + ph)
            engine.sparkle(c, x, y, rng.uniform(12, 24), cols[i % len(cols)], rot=t * 60 + ph * 30)

    # ---- frame
    def frame(self, t):
        W, H = self.W, self.H
        surf = skia.Surface(W, H); c = surf.getCanvas()
        engine.paper(c, W, H)
        sg = self.seg(t); k = sg["kind"]; lt = t - sg["t0"]
        cap = self.caption(t)
        if k == "hook":
            self.confetti(c, t, 18)
            s = 0.80 if not self.vert else 0.95
            x = W / 2 - 500 * s; y = (H / 2 - 520 * s) + (60 if not self.vert else 120)
            self.char_at(c, x, y, s, bounce=t * 4.2, blink=self.blink(t), cursor=False)
            pop = min(1, lt / 0.35)
            sz = (96 if not self.vert else 100) * (0.7 + 0.3 * ease(pop))
            if self.vert:
                text(c, "Let's draw", W / 2, 260, sz, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
                text(c, "it together!", W / 2, 380, sz, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
            else:
                text(c, f"Look! A cute {self.cdef['species'].lower()}!", W / 2, 95, sz * 0.92, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
                text(c, "Let's draw it together!", W / 2, 200, sz, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
            if self.vert:
                self.brand_mark(c, W / 2, H - 40, 34, "center")
        elif k == "title":
            if " | " in self.title:
                main, sub = self.title.split(" | ", 1)
                text(c, main, W / 2, 130, 80, weight=700, color="#2b2540")
                text(c, sub, W / 2, 215, 52, weight=700, color="#5aa8ff")
                text(c, "Easy • Step by step • For kids", W / 2, 280, 40, weight=500, color="#8a7fa8")
                char_y = 300
            else:
                fs = 92
                while engine.text_width(self.title, fs, 700) > W - 100 and fs > 52:
                    fs -= 4
                text(c, self.title, W / 2, 200, fs, weight=700, color="#2b2540")
                text(c, "Easy • Step by step • For kids", W / 2, 275, 44, weight=500, color="#8a7fa8")
                char_y = 280
            s = 0.5; self.char_at(c, W / 2 - 500 * s, char_y, s, bounce=t * 3.5, blink=self.blink(t), cursor=False)
            # supplies
            yy = 800
            text(c, "You need:", 520, yy + 14, 46, weight=650, align="right")
            engine.draw_pencil(c, 600, yy + 40, 0.9)
            text(c, "pencil", 690, yy + 60, 34, weight=500, color="#8a7fa8")
            for i, cc in enumerate(["#ff5e78", "#ffd84a", "#5ccb73", "#5aa8ff"]):
                engine.draw_crayon(c, 900 + i * 60, yy + 40, cc, 0.7)
            text(c, "crayons", 1140, yy + 60, 34, weight=500, color="#8a7fa8")
            r = skia.Rect.MakeXYWH(1300, yy - 60, 110, 140)
            c.drawRect(r, skia.Paint(AntiAlias=True, Color=col("#ffffff")))
            c.drawRect(r, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=5, Color=col("#2b2540")))
            text(c, "paper", 1460, yy + 60, 34, weight=500, color="#8a7fa8")
        elif k == "warmup":
            text(c, "Warm up!", W / 2, 150, 110, color="#5aa8ff", weight=700, outline="#ffffff", ow=14)
            # pencil loops in the air: circle, wave
            import math as _m
            ph = lt * 1.6
            pr = skia.Path(); n = 120
            for i in range(n + 1):
                a = ph * 2 * _m.pi * i / n
                x = W / 2 - 300 + 160 * _m.cos(a - _m.pi / 2); y = 520 + 160 * _m.sin(a - _m.pi / 2)
                pr.moveTo(x, y) if i == 0 else pr.lineTo(x, y)
            c.drawPath(pr, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=14, StrokeCap=skia.Paint.kRound_Cap,
                                      Color=col("#ff6a8b"), PathEffect=skia.DashPathEffect.Make([2, 26], 0)))
            a = ph * 2 * _m.pi
            engine.draw_pencil(c, W / 2 - 300 + 160 * _m.cos(a - _m.pi / 2), 520 + 160 * _m.sin(a - _m.pi / 2), 1.0)
            pw = skia.Path()
            for i in range(0, 401, 5):
                x = W / 2 + 120 + i; y = 520 + 70 * _m.sin(i / 400 * 4 * _m.pi + 0)
                pw.moveTo(x, y) if i == 0 else pw.lineTo(x, y)
            fr = (lt * 0.35) % 1.0
            seg, tip, _, _ = engine.partial(engine.contours(pw), fr)
            c.drawPath(seg, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=14, StrokeCap=skia.Paint.kRound_Cap, Color=col("#5ccb73")))
            if tip: engine.draw_pencil(c, tip[0], tip[1], 1.0)
        elif k == "lesson":
            line, color = self.progress(t)
            hl, hl_amt, badge = None, 1.0, None
            for (s0, s1, label, ids, nsteps) in self.T.steps:
                if s0 <= t < s1:
                    badge = (label, nsteps, s0)
                    if label.startswith("Step"):
                        hl = set(ids)
                        # new lines fade from accent to ink during the pause
                        for (p0, p1) in self.T.pauses:
                            if p0 <= t < p1: hl_amt = 1 - ease((t - p0) / 1.2)
            self.char_at(c, self.cx, self.cy, self.cs, line=line, color=color, highlight=hl, hl=hl_amt, blink=0)
            if badge:
                label, nsteps, s0 = badge
                pp = ease(min(1, (t - s0) / 0.3))
                if self.vert:
                    bw = 520; pill(c, W / 2 - bw / 2, 150, bw, 130, "#ffd84a" if label.startswith("Step") else "#ffc6d8", sw=6)
                    text(c, label, W / 2, 245, 84 * (0.8 + 0.2 * pp), weight=700)
                else:
                    pill(c, 50, 40, 400, 108, "#ffd84a" if label.startswith("Step") else "#ffc6d8", sw=6)
                    text(c, label, 250, 117, 66 * (0.85 + 0.15 * pp), weight=700)
                    if nsteps > 0:
                        n = int(label.split()[1])
                        for i in range(nsteps):
                            cc = "#ff6a8b" if i < n else "#e8e0f2"
                            c.drawCircle(80 + i * 42, 182, 13, skia.Paint(AntiAlias=True, Color=col(cc)))
            if not self.vert and self.variant != "guess":
                # goal card
                r = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(1580, 40, 300, 330), 26, 26)
                c.drawRRect(r, skia.Paint(AntiAlias=True, Color=col("#ffffff")))
                c.drawRRect(r, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=4, Color=col("#e6dcf5")))
                c.drawImageRect(self.ref_image(), skia.Rect.MakeXYWH(1595, 40, 270, 270))
                text(c, "Our goal", 1730, 345, 34, weight=650, color="#8a7fa8")
            if self.vert and getattr(self.T, "variant", "") == "speed":
                text(c, "Draw with me!", W / 2, 1660, 92, color="#5ccb73", weight=700, outline="#ffffff", ow=14)
                self.brand_mark(c, W / 2, 1760, 44, "center")
            if self.vert and getattr(self.T, "variant", "") == "recap":
                text(c, "Draw along with me!", W / 2, 1660, 84, color="#5ccb73", weight=700, outline="#ffffff", ow=14)
                self.brand_mark(c, W / 2, 1760, 44, "center")
            if self.vert and getattr(self.T, "variant", "") == "coloring":
                text(c, "Color with me!", W / 2, 1660, 92, color="#ff6a8b", weight=700, outline="#ffffff", ow=14)
                self.brand_mark(c, W / 2, 1760, 44, "center")
            if self.vert and getattr(self.T, "variant", "") == "colors":
                text(c, "Draw it first...", W / 2, 1660, 88, color="#5aa8ff", weight=700, outline="#ffffff", ow=14)
            if self.vert and getattr(self.T, "variant", "") == "guess":
                text(c, "Guess what", W / 2, 1640, 88, color="#ff6a8b", weight=700, outline="#ffffff", ow=14)
                text(c, "I'm drawing?", W / 2, 1745, 88, color="#ff6a8b", weight=700, outline="#ffffff", ow=14)
            for (p0, p1) in self.T.pauses:
                if p0 <= t < p1 and not self.vert:
                    fr = (t - p0) / (p1 - p0)
                    a = min(1, (t - p0) / 0.3) * min(1, (p1 - t) / 0.3)
                    c.saveLayerAlpha(None, int(255 * a))
                    pill(c, 1540, 470, 340, 110, "#5ccb73", sw=6)
                    text(c, "Your turn!", 1710, 545, 58, weight=700, color="#ffffff")
                    engine.draw_pencil(c, 1490, 520, 0.6)
                    # timer bar
                    pill(c, 1530, 610, 320, 26, "#eef7f0", sw=3)
                    if fr > 0.03: pill(c, 1530, 610, 320 * fr, 26, "#5ccb73", stroke=None)
                    c.restore()
        elif k == "finale":
            self.confetti(c, t, 30, seed=2)
            if self.vert:
                s = 1.0; x, y = self.cx, self.cy
            else:
                s = 0.86; x, y = W / 2 - 430, 60
            self.char_at(c, x, y, s, bounce=lt * 4.5 if lt > 0.4 else 0, blink=self.blink(lt + 1.5), cursor=False)
            pop = ease(min(1, lt / 0.4))
            if self.vert:
                if getattr(self.T, "variant", "") == "guess":
                    text(c, f"A cute {self.cdef['species'].lower()}!", W / 2, 300, 96 * (0.6 + 0.4 * pop), color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
                else:
                    text(c, "Ta-da!", W / 2, 300, 150 * (0.6 + 0.4 * pop), color="#ff6a8b", weight=700, outline="#ffffff", ow=18)
                text(c, "Full lesson on our channel", W / 2, 1650, 54, weight=650, color="#2b2540", outline="#ffffff", ow=10)
                self.brand_mark(c, W / 2, 1730, 44, "center")
            else:
                text(c, "Ta-da!", 260, 260, 150 * (0.6 + 0.4 * pop), color="#ff6a8b", weight=700, outline="#ffffff", ow=18)
                text(c, "Great job!", 1660, 260, 96 * (0.6 + 0.4 * pop), color="#5ccb73", weight=700, outline="#ffffff", ow=16)
        elif k == "recap":
            text(c, "All the steps", W / 2, 110, 76, weight=700)
            th = self.thumbs()
            n = len(th); cols_ = 4 if n <= 8 else 6
            gap = 30; rows = math.ceil(n / cols_)
            tw = min(330, 770 / rows - 80, (1820 - (cols_ - 1) * gap) / cols_)
            x0 = W / 2 - (cols_ * tw + (cols_ - 1) * gap) / 2
            for i, img in enumerate(th):
                appear = ease(min(1, (lt - 0.8 - i * 0.6) / 0.4))
                if appear <= 0: continue
                r_, k_ = divmod(i, cols_)
                x = x0 + k_ * (tw + gap); y = 190 + r_ * (tw + 80)
                c.saveLayerAlpha(None, int(255 * appear))
                rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x, y, tw, tw), 24, 24)
                c.drawRRect(rr, skia.Paint(AntiAlias=True, Color=col("#ffffff")))
                c.drawRRect(rr, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=4, Color=col("#e6dcf5")))
                c.drawImageRect(img, skia.Rect.MakeXYWH(x + 10, y + 10, tw - 20, tw - 20))
                pill(c, x + tw / 2 - 55, y - 22, 110, 48, "#ffd84a", sw=4)
                text(c, str(i + 1), x + tw / 2, y + 14, 36, weight=700)
                c.restore()
        elif k == "outro":
            self.confetti(c, t, 16, seed=4)
            s = 0.62; self.char_at(c, W / 2 - 500 * s, 230, s, bounce=lt * 3.2, blink=self.blink(lt), cursor=False)
            text(c, "Show your drawing to a grown-up!", W / 2, 140, 78, color="#ff6a8b", weight=700, outline="#ffffff", ow=14)
            if lt > 1.2:
                nx = getattr(self.T, "next", None)
                text(c, f"Next time: a cute {nx.lower()}!" if nx else "See you next time!", W / 2, 935, 70, color="#5ccb73", weight=700, outline="#ffffff", ow=12)
            self.brand_mark(c, W / 2, 1035, 40, "center")
        elif k == "bonus":
            self.confetti(c, t, 14, seed=5)
            text(c, "Try other colors!", W / 2, 130, 96, color="#ff6a8b", weight=700, outline="#ffffff", ow=14)
            labs = self.vlabels()
            for i, key in enumerate(self.vkeys()):
                ap = ease(min(1, (lt - 0.6 - i * 1.4) / 0.4))
                if ap <= 0: continue
                s_ = 0.55; x = 120 + i * 580; y = 180
                c.saveLayerAlpha(None, int(255 * ap))
                self.other_at(c, key, x, y, s_, bounce=(lt * 3.6 + i) if lt > 5 else 0, blink=self.blink(lt + i), cursor=False)
                bw = engine.text_width(labs[i], 52, 700) + 70
                pill(c, x + 275 - bw / 2, 760, bw, 80, "#ffffff", sw=5)
                text(c, labs[i], x + 275, 818, 52, weight=700)
                c.restore()
        elif k == "fhook":
            # Finished colored drawing + on-screen hook (first frame of every Short, >=1 s)
            self.confetti(c, t, 18, seed=8)
            s_ = 0.80 if not self.vert else 0.95
            x = W / 2 - 500 * s_; y = (H / 2 - 520 * s_) + (60 if not self.vert else 120)
            self.char_at(c, x, y, s_, bounce=t * 4.2, blink=self.blink(t), cursor=False)
            pop = ease(min(1, lt / 0.35))
            b1 = sg.get("banner") or "Let's draw"
            b2 = sg.get("banner2") or ""
            sz = (96 if not self.vert else 100) * (0.7 + 0.3 * pop)
            if self.vert:
                text(c, b1, W / 2, 240, sz, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
                if b2:
                    text(c, b2, W / 2, 360, sz, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
            else:
                text(c, (b1 + " " + b2).strip(), W / 2, 140, sz, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
            self.brand_mark(c, W / 2, H - 40, 34, "center")
        elif k == "vhook":
            self.confetti(c, t, 14, seed=6)
            text(c, "Which color", W / 2, 230, 104, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
            text(c, "is your favorite?", W / 2, 350, 92, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
            self.char_at(c, self.cx, self.cy, self.cs, bounce=t * 4.2, blink=self.blink(t), cursor=False)
            for i, key in enumerate(self.vkeys()):
                vv = self.cdef["variants"][key.split("@")[1]]; tc = vv[next(k_ for k_ in vv if k_ != "label")]
                r = 60 * (0.8 + 0.2 * math.sin(t * 6 + i))
                c.drawCircle(W / 2 + (i - 1) * 220, 1600, r, skia.Paint(AntiAlias=True, Color=col(tc)))
                c.drawCircle(W / 2 + (i - 1) * 220, 1600, r, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=6, Color=col("#2b2540")))
                text(c, "?", W / 2 + (i - 1) * 220, 1600 + 26, 72, weight=700, color="#ffffff")
        elif k == "vshow":
            i = sg["vi"]; key = self.vkeys()[i]; lab = self.vlabels()[i]
            self.other_at(c, key, self.cx, self.cy, self.cs, bounce=lt * 4.0, blink=self.blink(t), cursor=False)
            bw = 640; pill(c, W / 2 - bw / 2, 150, bw, 140, "#ffd84a", sw=6)
            text(c, f"{lab}!", W / 2, 250, 92, weight=700)
            for j in range(6):
                engine.sparkle(c, 140 + j * 160, 1500 + 60 * math.sin(t * 5 + j), 26, ["#ff6a8b", "#ffd84a", "#5aa8ff"][j % 3], rot=t * 80)
            self.brand_mark(c, W / 2, 1760, 44, "center")
        elif k == "vcolor":
            i = sg["vi"]; key = self.vkeys()[i]; lab = self.vlabels()[i]
            dur = sg["t1"] - sg["t0"]; fr = max(0.0, min(1.0, (lt - 0.3) / max(1.0, dur - 1.6)))
            self.other_at(c, key, self.cx, self.cy, self.cs, color=self.seq_color(fr), cursor=fr < 1)
            bw = 640; pill(c, W / 2 - bw / 2, 150, bw, 140, "#ffd84a", sw=6)
            text(c, f"{i+1}. {lab}!", W / 2, 250, 92, weight=700)
            if fr >= 1:
                for j in range(6): engine.sparkle(c, 140 + j * 160, 1500 + 60 * math.sin(t * 5 + j), 26, ["#ff6a8b", "#ffd84a", "#5aa8ff"][j % 3], rot=t * 80)
            self.brand_mark(c, W / 2, 1760, 44, "center")
        elif k == "vgrid":
            self.confetti(c, t, 16, seed=7)
            text(c, "Which one", W / 2, 200, 104, color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
            text(c, "do you like best?", W / 2, 310, 84, color="#ff6a8b", weight=700, outline="#ffffff", ow=14)
            pos = [(20, 360), (540, 360), (280, 900)]
            for i, key in enumerate(self.vkeys()):
                x, y = pos[i]; s_ = 0.52
                self.other_at(c, key, x, y, s_, bounce=lt * 3.5 + i * 1.1, blink=self.blink(lt + i), cursor=False)
                pill(c, x + 260 - 50, y + 470, 100, 90, "#ffd84a", sw=5); text(c, str(i + 1), x + 260, y + 535, 64, weight=700)
            text(c, "Say it out loud!", W / 2, 1600, 76, color="#5ccb73", weight=700, outline="#ffffff", ow=12)
            self.brand_mark(c, W / 2, 1720, 44, "center")
        elif k in ("shook", "chook"):
            self.confetti(c, t, 18, seed=8)
            self.char_at(c, self.cx, self.cy + 40, self.cs, bounce=t * 4.2, blink=self.blink(t), cursor=False)
            pop = ease(min(1, lt / 0.35))
            if k == "shook":
                text(c, f"{len(self.cdef['steps'])} easy steps!", W / 2, 260, 110 * (0.7 + 0.3 * pop), color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
                text(c, f"Cute {self.cdef['species']}", W / 2, 1640, 100, color="#5aa8ff", weight=700, outline="#ffffff", ow=14)
            else:
                text(c, "Color with me!", W / 2, 260, 112 * (0.7 + 0.3 * pop), color="#ff6a8b", weight=700, outline="#ffffff", ow=16)
                text(c, "Coloring page", W / 2, 1640, 92, color="#5aa8ff", weight=700, outline="#ffffff", ow=14)
            self.brand_mark(c, W / 2, 1750, 44, "center")
        elif k == "sgrid":
            th = self.thumbs(); n = len(th); cols_ = 3; rows = math.ceil(n / cols_)
            text(c, f"{n} easy steps", W / 2, 170, 100, color="#ff6a8b", weight=700, outline="#ffffff", ow=14)
            tw = min(320, (1920 - 240 - 200) / rows - 46); gap = 26
            x0 = W / 2 - (cols_ * tw + (cols_ - 1) * gap) / 2
            for i, img in enumerate(th):
                s0 = self.T.steps[i][0]
                ap = ease(min(1, (t - s0) / 0.3))
                if ap <= 0: continue
                r_, k_ = divmod(i, cols_)
                x = x0 + k_ * (tw + gap); y = 250 + r_ * (tw + 46)
                cur = self.T.steps[i][0] <= t < self.T.steps[i][1]
                c.save(); c.translate(x + tw / 2, y + tw / 2); sc = (0.6 + 0.4 * ap) * (1.06 if cur else 1.0); c.scale(sc, sc); c.translate(-(x + tw / 2), -(y + tw / 2))
                rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x, y, tw, tw), 22, 22)
                c.drawRRect(rr, skia.Paint(AntiAlias=True, Color=col("#ffffff")))
                c.drawRRect(rr, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=6 if cur else 4, Color=col("#ff6a8b" if cur else "#e6dcf5")))
                c.drawImageRect(img, skia.Rect.MakeXYWH(x + 8, y + 8, tw - 16, tw - 16))
                pill(c, x + tw / 2 - 40, y - 20, 80, 46, "#ffd84a", sw=4); text(c, str(i + 1), x + tw / 2, y + 15, 34, weight=700)
                c.restore()
            self.brand_mark(c, W / 2, 1860, 40, "center")
        # captions (long video only, not over hook title area)
        if cap and not self.vert and k in ("lesson", "title", "finale", "recap", "warmup", "hook"):
            self.caption_box(c, cap, H - 30, size=42)
        if not self.vert and k == "lesson":
            text(c, self.brand, W - 40, H - 40 if not cap else 60, 28, weight=650, color="#b3aac8", align="right") if False else None
        return surf

    def thumbs(self):
        if self._thumbs is None:
            self._thumbs = []
            done = []
            for s in self.cdef["steps"]:
                done += s["parts"]
                line = {p["id"]: (1.0 if p["id"] in done else 0.0) for p in self.cdef["parts"]}
                surf = skia.Surface(500, 500); cc = surf.getCanvas(); cc.clear(col("#ffffff"))
                cc.scale(0.5, 0.5)
                self.ch.draw(cc, line=line, color={}, highlight=set(s["parts"]))
                self._thumbs.append(surf.makeImageSnapshot())
        return self._thumbs


# =================================================================== video I/O
def _worker(args):
    cdef_key, tl_json, W, H, brand, title, f0, f1, fps, out = args
    import chars
    cdef = chars.get(cdef_key)
    T = Timeline.from_json(tl_json)
    R = Renderer(cdef, T, W, H, brand, title)
    p = subprocess.Popen([_FF, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps),
                          "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                          "-threads", "2", out], stdin=subprocess.PIPE)
    for f in range(f0, f1):
        s = R.frame(f / fps)
        p.stdin.write(engine.to_rgb_bytes(s))
    p.stdin.close(); p.wait()
    return out


def render_video(cdef, T, W, H, brand, title, out, fps=30, workers=6, workdir=None, require_library=True):
    workdir = workdir or os.path.join(os.environ.get("KR_TMP") or __import__("tempfile").gettempdir(), "lesson_chunks")
    os.makedirs(workdir, exist_ok=True)
    nf = int(math.ceil(T.total * fps))
    bounds = np.linspace(0, nf, workers + 1).astype(int)
    tag = os.path.splitext(os.path.basename(out))[0]
    tj = T.to_json()
    jobs = [(cdef["key"], tj, W, H, brand, title, int(bounds[i]), int(bounds[i + 1]), fps, f"{workdir}/{tag}_{i:02d}.mp4")
            for i in range(workers)]
    if "fork" in mp.get_all_start_methods() and workers > 1:
        with mp.get_context("fork").Pool(min(workers, 2)) as pool:   # box rule: at most 2 ffmpeg processes
            parts = pool.map(_worker, jobs)
    else:                                                             # Windows VPS: no fork -> one chunk at a time (1 ffmpeg, -threads 2)
        parts = [_worker(j) for j in jobs]
    lst = f"{workdir}/{tag}_list.txt"
    open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
    silent = f"{workdir}/{tag}_silent.mp4"
    subprocess.run([_FF, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-threads", "2", silent], check=True)
    # audio
    sfx = [(t, audio.pop() if n == "pop" else audio.chime()) for t, n in T.sfx]
    wav = f"{workdir}/{tag}_mix.wav"
    _wav, credit = audio.mixdown(T.total, [(v[0], v[1]) for v in T.voice], sfx, wav, music_gain=(0.6 if H > W else 0.32), duck=(0.55 if H > W else 0.45), seed=__import__('zlib').crc32(tag.encode()) % 100, require_library=require_library)
    rec = dict(credit, video=os.path.basename(out))
    mf = os.path.join(os.path.dirname(out), "_music.json")
    try:
        prev = json.load(open(mf, encoding="utf-8")) if os.path.exists(mf) else []
        if not isinstance(prev, list): prev = []
    except Exception:
        prev = []
    prev = [x for x in prev if x.get("video") != rec["video"]] + [rec]
    json.dump(prev, open(mf, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    subprocess.run([_FF, "-y", "-v", "error", "-threads", "2", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out], check=True)
    for p in parts + [silent, wav, lst]:
        try: os.remove(p)
        except OSError: pass
    return out
