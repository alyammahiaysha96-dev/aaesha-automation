"""Skia vector renderer for stroke-by-stroke drawing lessons."""
import math, random
import numpy as np
import skia

import os as _os
FONT_DIR = _os.environ.get("KR_FONTS", "/usr/share/fonts/truetype/sand-box/google/").rstrip("/\\") + "/"
_tf_cache = {}


def typeface(weight=650, family="Fredoka/Fredoka-VariableFont_wdth,wght.ttf"):
    key = (family, weight)
    if key not in _tf_cache:
        tf = skia.Typeface.MakeFromFile(FONT_DIR + family)
        C = skia.FontArguments.VariationPosition.Coordinate
        coords = skia.FontArguments.VariationPosition.Coordinates([C(int.from_bytes(b"wght", "big"), float(weight))])
        fa = skia.FontArguments(); fa.setVariationDesignPosition(skia.FontArguments.VariationPosition(coords))
        _tf_cache[key] = tf.makeClone(fa)
    return _tf_cache[key]


def col(h, a=1.0):
    h = h.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return skia.Color(r, g, b, int(255 * max(0, min(1, a))))


def parse(d):
    p = skia.Path()
    t = d.replace(",", " ").split()
    i = 0; cmd = None
    def num():
        nonlocal i
        v = float(t[i]); i += 1; return v
    while i < len(t):
        if t[i].isalpha():
            cmd = t[i]; i += 1
            if cmd == "Z":
                p.close(); continue
        if cmd == "M": p.moveTo(num(), num()); cmd = "L"
        elif cmd == "L": p.lineTo(num(), num())
        elif cmd == "C": p.cubicTo(num(), num(), num(), num(), num(), num())
        elif cmd == "Q": p.quadTo(num(), num(), num(), num())
        else: raise ValueError(cmd)
    return p


def contours(path):
    pm = skia.PathMeasure(path, False)
    out = []
    while True:
        out.append((pm.getLength(), pm))
        # PathMeasure is stateful; snapshot segments per contour
        L = pm.getLength()
        seg = skia.Path(); pm.getSegment(0, L, seg, True)
        out[-1] = (L, seg)
        if not pm.nextContour():
            break
    return [(L, s) for L, s in out if L > 0]


def partial(path_contours, prog):
    """Return (partial path, tip point, tangent) for 0..1 progress along all contours."""
    total = sum(L for L, _ in path_contours)
    target = total * max(0.0, min(1.0, prog))
    out = skia.Path(); tip = None; tan = (1, 0)
    acc = 0
    for L, seg in path_contours:
        if target <= acc: break
        use = min(L, target - acc)
        pm = skia.PathMeasure(seg, False)
        if use >= L - 1e-3:
            out.addPath(seg)
        else:
            pm.getSegment(0, use, out, True)
        ok = pm.getPosTan(use)
        if ok:
            pos, tg = ok if isinstance(ok, tuple) and len(ok) == 2 else (None, None)
            if pos is not None:
                tip = (pos.x(), pos.y()); tan = (tg.x(), tg.y())
        acc += L
    return out, tip, tan, total


def scribble(bounds, spacing=24, angle=35):
    """Zig-zag crayon path covering a rect."""
    l, t, r, b = bounds.left() - 30, bounds.top() - 30, bounds.right() + 30, bounds.bottom() + 30
    cx, cy = (l + r) / 2, (t + b) / 2
    R = math.hypot(r - l, b - t) / 2
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)
    vx, vy = -uy, ux
    p = skia.Path()
    n = int(2 * R / spacing) + 1
    rnd = random.Random(int(l * 7 + t))
    for i in range(n):
        off = -R + i * spacing
        s = 1 if i % 2 == 0 else -1
        j = rnd.uniform(-4, 4)
        x0, y0 = cx + vx * off - ux * R * s, cy + vy * off - uy * R * s
        x1, y1 = cx + vx * (off + j) + ux * R * s, cy + vy * (off + j) + uy * R * s
        if i == 0: p.moveTo(x0, y0)
        else: p.lineTo(x0, y0)
        p.lineTo(x1, y1)
    return p


class Character:
    def __init__(self, cdef, outline="#2b2540", line_w=15):
        self.d = cdef
        self.outline = outline
        self.line_w = line_w
        self.parts = sorted(cdef["parts"], key=lambda p: p["z"])
        self.by_id = {p["id"]: p for p in self.parts}
        for p in self.parts:
            if "stroke" in p:
                p["_s"] = parse(p["stroke"])
                p["_c"] = contours(p["_s"])
                p["_f"] = parse(p.get("fill", p["stroke"]))
                if p["kind"] in ("shape", "blush"):
                    p["_scrib"] = contours(scribble(p["_f"].computeTightBounds()))
            if p["kind"] == "tube":
                p["_f"] = p["_s"]
                b = p["_s"].computeTightBounds(); b.outset(p["width"], p["width"])
                p["_scrib"] = contours(scribble(b, spacing=16))
        self.noise = skia.PerlinNoiseShader.MakeFractalNoise(0.09, 0.09, 3, 7.0)

    def length(self, ids):
        return sum(sum(L for L, _ in self.by_id[i].get("_c", [])) for i in ids)

    def draw(self, c, line=None, color=None, highlight=None, blink=0.0, cursor=None, hl_amt=1.0):
        """line/color: dict id->progress (missing = 1.0 if None dict given).
        highlight: set of ids drawn in accent ink. blink: 0..1 eyelid closure.
        Returns cursor info (tip, kind, color) for the actively drawn part."""
        line = line if line is not None else {}
        color = color if color is not None else {}
        lp = lambda i: line.get(i, 1.0) if line is not None else 1.0
        tip_info = None
        stroke = skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=self.line_w,
                            StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)
        for p in self.parts:
            i = p["id"]; k = p["kind"]
            L = lp(i); C = color.get(i, 0.0)
            hl = highlight and i in highlight
            ink = col(self.outline) if not hl else _mix("#ff6a3d", self.outline, hl_amt)
            stroke.setColor(ink)
            eye = p.get("eye")
            c.save()
            if eye and blink > 0:
                c.translate(eye[0], eye[1]); c.scale(1, max(0.08, 1 - blink)); c.translate(-eye[0], -eye[1])
            if k == "shine":
                if C > 0:
                    pop = _pop(C)
                    for (x, y, r) in p["dots"]:
                        c.drawCircle(x, y, r * pop, skia.Paint(AntiAlias=True, Color=col("#ffffff")))
                c.restore(); continue
            if k == "blush":
                if C > 0:
                    self._crayon(c, p, C, soft=True)
                    if C < 1 and C > 0:
                        tip_info = self._tip(p, C, "crayon")
                c.restore(); continue
            if k == "tube":
                if L > 0:
                    seg, tip, tan, _ = partial(p["_c"], L)
                    w = p["width"]
                    c.drawPath(seg, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=w + 2 * self.line_w * 0.9,
                                              StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join, Color=ink))
                    inner = _mix(p["color"], "#fffdf8", C) if C > 0 else col("#fffdf8")
                    c.drawPath(seg, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=w,
                                              StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join, Color=inner))
                    if 0 < C < 1:
                        tip_info = ((p["_s"].computeTightBounds().centerX(), p["_s"].computeTightBounds().top() + 40 + 100 * C), "crayon", p["color"])
                    if 0 < L < 1 and tip:
                        tip_info = (tip, "pencil", None)
                c.restore(); continue
            # shape / line
            if k == "shape" and L >= 1:
                c.drawPath(p["_f"], skia.Paint(AntiAlias=True, Color=col("#fffdf8")))
                if C > 0:
                    self._crayon(c, p, C)
                    if C < 1:
                        tip_info = self._tip(p, C, "crayon")
            if L > 0:
                seg, tip, tan, _ = partial(p["_c"], L)
                c.drawPath(seg, stroke)
                if L < 1 and tip:
                    tip_info = (tip, "pencil", None)
            c.restore()
        return tip_info

    def _tip(self, p, C, kind):
        seg, tip, tan, _ = partial(p["_scrib"], C)
        b = p["_f"].computeTightBounds()
        if tip:
            x = min(max(tip[0], b.left()), b.right()); y = min(max(tip[1], b.top()), b.bottom())
            return ((x, y), kind, p["color"])
        return None

    def _crayon(self, c, p, C, soft=False):
        c.save()
        c.clipPath(p["_f"], skia.ClipOp.kIntersect, True)
        a = 0.85 if soft else 1.0
        if C >= 1:
            c.drawPath(p["_f"], skia.Paint(AntiAlias=True, Color=col(p["color"], a)))
        else:
            seg, _, _, _ = partial(p["_scrib"], C)
            c.drawPath(seg, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=34,
                                       StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join, Color=col(p["color"], a)))
        # crayon grain
        if p["color"].lower() not in ("#2b2540", "#3a2f4a"):
            g = skia.Paint(Shader=self.noise, BlendMode=skia.BlendMode.kSoftLight, Alpha=110)
            c.drawPath(p["_f"], g)
        c.restore()


def _mix(a, b, t):
    """t=1 -> a, t=0 -> b"""
    def rgb(h): h = h.lstrip("#"); return [int(h[i:i+2], 16) for i in (0, 2, 4)]
    A, B = rgb(a), rgb(b)
    return skia.Color(*[int(B[i] + (A[i] - B[i]) * t) for i in range(3)])


def _pop(t):
    t = max(0, min(1, t))
    return 1 + 0.25 * math.sin(math.pi * t) if t < 1 else 1.0


def ease(t):
    t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)


# ----------------------------------------------------------------- props
def draw_pencil(c, x, y, scale=1.0):
    """Pencil with its graphite tip at (x,y), leaning to the upper-right."""
    c.save(); c.translate(x, y); c.rotate(-40); c.scale(scale, scale)
    P = lambda h: skia.Paint(AntiAlias=True, Color=col(h))
    O = skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=4, Color=col("#2b2540"), StrokeJoin=skia.Paint.kRound_Join)
    tip = parse("M 0 0 L 40 -16 L 40 16 Z")
    wood = parse("M 12 -5 L 40 -16 L 40 16 L 12 5 Z")
    c.drawPath(parse("M 0 0 L 40 -16 L 40 16 Z"), P("#f3cf9c")); c.drawPath(parse("M 0 0 L 13 -5 L 13 5 Z"), P("#3a3350"))
    body = skia.Rect.MakeLTRB(40, -16, 210, 16)
    c.drawRect(body, P("#ffcf3f")); c.drawRect(skia.Rect.MakeLTRB(40, -5, 210, 5), P("#ffdb6b"))
    c.drawRect(skia.Rect.MakeLTRB(210, -16, 228, 16), P("#c9ced8"))
    c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(226, -16, 258, 16), 9, 9), P("#ff8fab"))
    c.drawPath(tip, O); c.drawRect(body, O); c.drawRect(skia.Rect.MakeLTRB(210, -16, 228, 16), O)
    c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(226, -16, 258, 16), 9, 9), O)
    c.restore()


def draw_crayon(c, x, y, color, scale=1.0):
    c.save(); c.translate(x, y); c.rotate(-40); c.scale(scale, scale)
    O = skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=4, Color=col("#2b2540"), StrokeJoin=skia.Paint.kRound_Join)
    P = skia.Paint(AntiAlias=True, Color=col(color))
    tip = parse("M 0 -6 Q 0 -12 8 -14 L 34 -20 L 34 20 L 8 14 Q 0 12 0 6 Z")
    body = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(32, -20, 200, 20), 6, 6)
    c.drawPath(tip, P); c.drawRRect(body, P)
    c.drawRect(skia.Rect.MakeLTRB(60, -20, 172, 20), skia.Paint(AntiAlias=True, Color=col("#ffffff", 0.55)))
    c.drawRect(skia.Rect.MakeLTRB(60, -20, 172, 20), O)
    c.drawPath(tip, O); c.drawRRect(body, O)
    c.restore()


_paper_cache = {}


def paper(c, w, h, tint="#fffdf8"):
    key = (w, h, tint)
    if key not in _paper_cache:
        s = skia.Surface(w, h); cc = s.getCanvas()
        cc.clear(col(tint))
        n = skia.PerlinNoiseShader.MakeFractalNoise(0.8, 0.8, 2, 3.0)
        cc.drawRect(skia.Rect.MakeWH(w, h), skia.Paint(Shader=n, Alpha=10, BlendMode=skia.BlendMode.kMultiply))
        _paper_cache[key] = s.makeImageSnapshot()
    c.drawImage(_paper_cache[key], 0, 0)


def text(c, s, x, y, size, color="#2b2540", weight=650, align="center", outline=None, ow=0.0):
    f = skia.Font(typeface(weight), size)
    blob = skia.TextBlob.MakeFromString(s, f)
    w = f.measureText(s)
    if align == "center": x -= w / 2
    elif align == "right": x -= w
    if outline:
        c.drawTextBlob(blob, x, y, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=ow,
                                              StrokeJoin=skia.Paint.kRound_Join, Color=col(outline)))
    c.drawTextBlob(blob, x, y, skia.Paint(AntiAlias=True, Color=col(color)))
    return w


def text_width(s, size, weight=650):
    return skia.Font(typeface(weight), size).measureText(s)


def wrap(s, size, maxw, weight=600):
    words = s.split(); lines = []; cur = ""
    for wd in words:
        t = (cur + " " + wd).strip()
        if text_width(t, size, weight) > maxw and cur:
            lines.append(cur); cur = wd
        else:
            cur = t
    if cur: lines.append(cur)
    return lines


def pill(c, x, y, w, h, fill, stroke="#2b2540", sw=5):
    r = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x, y, w, h), h / 2, h / 2)
    c.drawRRect(r, skia.Paint(AntiAlias=True, Color=col(fill)))
    if stroke:
        c.drawRRect(r, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=sw, Color=col(stroke)))


def sparkle(c, x, y, r, color="#ffd84a", rot=0):
    from chars import star_path
    p = parse(star_path(0, 0, r, r * 0.38, round_=0.15))
    c.save(); c.translate(x, y); c.rotate(rot)
    c.drawPath(p, skia.Paint(AntiAlias=True, Color=col(color)))
    c.drawPath(p, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=max(2, r * 0.12), Color=col("#2b2540"), StrokeJoin=skia.Paint.kRound_Join))
    c.restore()


def to_rgb_bytes(surface):
    arr = surface.toarray(colorType=skia.kRGBA_8888_ColorType)
    return arr[:, :, :3].tobytes()
