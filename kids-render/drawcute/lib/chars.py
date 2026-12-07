"""Original cute character definitions (vector, 1000x1000 local box).

Each character = dict(name, species, parts=[...], steps=[...], color_steps=[...]).
Part keys:
  id, kind: 'shape' (closed outline + fill) | 'line' (open stroke only) |
            'tube' (thick outlined branch) | 'blush' (soft fill, no outline) |
            'shine' (white eye highlight, no outline)
  stroke: SVG-ish path (M L C Q Z, absolute) that the pen draws (visible part)
  fill:   closed path for coloring (defaults to stroke)
  color:  final crayon color, z: paint order, width: tube width
Steps group part ids; 'say' is the lesson narration (optional for sheet-only chars).
"""
import math

OUT = "#2b2540"     # outline ink
EYE = "#2b2540"
CHEEK = "#ff9db5"
WHITE = "#ffffff"


def E(cx, cy, rx, ry):
    """Ellipse starting at the top, clockwise."""
    k = 0.5523
    return (f"M {cx} {cy-ry} C {cx+k*rx} {cy-ry} {cx+rx} {cy-k*ry} {cx+rx} {cy} "
            f"C {cx+rx} {cy+k*ry} {cx+k*rx} {cy+ry} {cx} {cy+ry} "
            f"C {cx-k*rx} {cy+ry} {cx-rx} {cy+k*ry} {cx-rx} {cy} "
            f"C {cx-rx} {cy-k*ry} {cx-k*rx} {cy-ry} {cx} {cy-ry} Z")


def arc(cx, cy, rx, ry, a0, a1, n=48):
    """Elliptical arc polyline, angles in degrees (0 = right, 90 = down)."""
    pts = []
    for i in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * i / n)
        pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def mirror(d, axis=500):
    """Mirror a path horizontally around x=axis."""
    toks = d.replace(",", " ").split()
    out, i, cmd, coord = [], 0, None, 0
    for t in toks:
        if t.isalpha():
            out.append(t); coord = 0; continue
        v = float(t)
        if coord % 2 == 0:
            v = 2 * axis - v
        out.append(f"{v:.1f}"); coord += 1
    return " ".join(out)


def star_path(cx, cy, R, r, round_=0.28, rot=-90):
    pts = []
    for i in range(10):
        a = math.radians(rot + i * 36)
        rr = R if i % 2 == 0 else r
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    # rounded corners: start at midpoint of edge 0-1, Q through each vertex
    def lerp(p, q, t): return (p[0] + (q[0]-p[0])*t, p[1] + (q[1]-p[1])*t)
    d = []
    n = len(pts)
    start = lerp(pts[0], pts[1], round_)
    d.append(f"M {start[0]:.1f} {start[1]:.1f}")
    for i in range(1, n + 1):
        v = pts[i % n]; prev = pts[i - 1]; nxt = pts[(i + 1) % n]
        a = lerp(v, prev, round_); b = lerp(v, nxt, round_)
        d.append(f"L {a[0]:.1f} {a[1]:.1f} Q {v[0]:.1f} {v[1]:.1f} {b[0]:.1f} {b[1]:.1f}")
    d.append("Z")
    return " ".join(d)


def heart(cx, cy, s):
    return (f"M {cx} {cy - 0.25*s} C {cx} {cy - 0.65*s} {cx + 0.7*s} {cy - 0.65*s} {cx + 0.7*s} {cy - 0.15*s} "
            f"C {cx + 0.7*s} {cy + 0.25*s} {cx + 0.2*s} {cy + 0.5*s} {cx} {cy + 0.7*s} "
            f"C {cx - 0.2*s} {cy + 0.5*s} {cx - 0.7*s} {cy + 0.25*s} {cx - 0.7*s} {cy - 0.15*s} "
            f"C {cx - 0.7*s} {cy - 0.65*s} {cx} {cy - 0.65*s} {cx} {cy - 0.25*s} Z")


def face(cx, cy, dx, rx, ry, smile_y, smile_w=34, cheek=True, z=50, smile="u"):
    """Big innocent eyes (two highlights each), rosy cheeks, tiny smile."""
    parts = []
    for side, sx in (("L", -1), ("R", 1)):
        ex = cx + sx * dx
        parts.append(dict(id=f"eye{side}", kind="shape", stroke=E(ex, cy, rx, ry), color=EYE, z=z, eye=(ex, cy)))
        parts.append(dict(id=f"shine{side}", kind="shine", z=z + 1, eye=(ex, cy),
                          dots=[(ex + rx * 0.28, cy - ry * 0.34, rx * 0.40), (ex - rx * 0.32, cy + ry * 0.38, rx * 0.17)]))
        if cheek:
            parts.append(dict(id=f"cheek{side}", kind="blush", stroke=E(cx + sx * (dx + rx * 1.25), cy + ry * 1.05, rx * 0.62, rx * 0.40),
                              color=CHEEK, z=z - 1))
    w = smile_w
    if smile == "w":
        d = f"M {cx-w} {smile_y} Q {cx-w/2} {smile_y+w*0.8} {cx} {smile_y} Q {cx+w/2} {smile_y+w*0.8} {cx+w} {smile_y}"
    else:
        d = f"M {cx-w} {smile_y} Q {cx} {smile_y + w*1.1} {cx+w} {smile_y}"
    parts.append(dict(id="smile", kind="line", stroke=d, z=z + 2))
    return parts


def bean_body(cx, top_y, half_top, bottom_y, half_bot):
    """Small rounded body below a head: open visible stroke + closed fill."""
    s = (f"M {cx-half_top} {top_y} C {cx-half_bot-10} {top_y+(bottom_y-top_y)*0.55} {cx-half_bot} {bottom_y} {cx} {bottom_y} "
         f"C {cx+half_bot} {bottom_y} {cx+half_bot+10} {top_y+(bottom_y-top_y)*0.55} {cx+half_top} {top_y}")
    return s, s + f" L {cx+half_top} {top_y-120} L {cx-half_top} {top_y-120} Z"


# ---------------------------------------------------------------- characters
def reindeer():
    head = E(500, 560, 250, 220)
    body_s, body_f = bean_body(500, 753, 120, 925, 130)
    earL_s = "M 305 425 C 240 355 165 345 155 378 C 150 420 225 462 287 446"
    earL_f = earL_s + " L 340 470 Z"
    antL = "M 425 348 C 418 290 400 245 372 192 M 402 262 C 372 255 345 240 328 208"
    parts = [
        dict(id="head", kind="shape", stroke=head, color="#c98b5b", z=20),
        dict(id="earL", kind="shape", stroke=earL_s, fill=earL_f, color="#b9784a", z=10),
        dict(id="earR", kind="shape", stroke=mirror(earL_s), fill=mirror(earL_f), color="#b9784a", z=10),
        dict(id="antL", kind="tube", stroke=antL, width=34, color="#f2c879", z=5),
        dict(id="antR", kind="tube", stroke=mirror(antL), width=34, color="#f2c879", z=5),
        dict(id="body", kind="shape", stroke=body_s, fill=body_f, color="#c98b5b", z=8),
        dict(id="legs", kind="line", stroke="M 455 872 L 455 922 M 545 872 L 545 922", z=9),
        dict(id="muzzle", kind="shape", stroke=E(500, 668, 118, 74), color="#f6dcbf", z=30),
        dict(id="nose", kind="shape", stroke=heart(500, 648, 44), color="#ff6f91", z=60),
    ]
    parts += face(500, 515, 92, 58, 72, smile_y=690, smile_w=30)
    steps = [
        dict(parts=["head"], name="the head", say="Step one. Draw a big round circle. This is the head. Nice and round, like a bubble!", tip="Go slowly, all the way around. It does not need to be perfect!"),
        dict(parts=["eyeL", "eyeR"], name="the eyes", say="Step two. Draw two big ovals for the eyes. Make them tall and big. Big eyes are so cute!", tip="Put them in the middle of the head, a little apart."),
        dict(parts=["muzzle"], name="the snout", say="Step three. Under the eyes, draw a small oval. This is the snout.", tip="It is wide and short, like a little egg lying down."),
        dict(parts=["nose", "smile"], name="the nose and smile", say="Step four. Draw a little heart for the nose. Then a tiny smile under it.", tip="Hello, little reindeer! Can you smile too?"),
        dict(parts=["earL", "earR"], name="the ears", say="Step five. Draw two ears, one on each side. They look like little leaves.", tip="One ear on this side, and one ear on that side."),
        dict(parts=["antL", "antR"], name="the antlers", say="Step six. Now the antlers! Draw a branch going up, with a little branch on the side.", tip="Now do the same on the other side. Up, and a little branch!"),
        dict(parts=["body"], name="the body", say="Step seven. Under the head, draw a small round body. Like a little bean.", tip="Start at the head, go down, around, and back up."),
        dict(parts=["legs"], name="the legs", say="Step eight. Draw two short lines for the legs.", tip="One, two! Wonderful drawing!"),
    ]
    color_steps = [
        dict(parts=["head", "body", "earL", "earR"], say="Let's color the head and the body brown. Color slowly, inside the lines.", tip="Do not forget the ears!"),
        dict(parts=["muzzle"], say="Color the snout a light peach color.", tip="Soft and gentle."),
        dict(parts=["antL", "antR"], say="Color the antlers yellow, like golden honey.", tip="Up and down, up and down."),
        dict(parts=["nose"], say="Color the heart nose pink.", tip="A pink heart. So lovely!"),
        dict(parts=["eyeL", "eyeR", "shineL", "shineR"], say="Color the eyes dark. Leave two little white dots. Now the eyes sparkle!"),
        dict(parts=["cheekL", "cheekR"], say="And last, two rosy pink cheeks. So sweet!"),
    ]
    return dict(key="reindeer", name="Pip", species="Reindeer", parts=parts, steps=steps, color_steps=color_steps)


def kitten():
    head = E(500, 520, 262, 215)
    body_s, body_f = bean_body(500, 715, 110, 905, 125)
    earL = "M 302 384 L 280 248 Q 282 226 306 236 L 402 322"
    inL = "M 318 360 L 305 270 L 368 322"
    parts = [
        dict(id="head", kind="shape", stroke=head, color="#ffb37d", z=20),
        dict(id="earL", kind="shape", stroke=earL, fill=earL + " L 380 380 Z", color="#ffb37d", z=10),
        dict(id="earR", kind="shape", stroke=mirror(earL), fill=mirror(earL) + " L 620 380 Z", color="#ffb37d", z=10),
        dict(id="inL", kind="shape", stroke=inL + " Z", color="#ffc6d3", z=11),
        dict(id="inR", kind="shape", stroke=mirror(inL) + " Z", color="#ffc6d3", z=11),
        dict(id="body", kind="shape", stroke=body_s, fill=body_f, color="#ffb37d", z=8),
        dict(id="tail", kind="tube", stroke="M 622 850 C 720 865 745 770 690 748", width=36, color="#ffb37d", z=7),
        dict(id="whisk", kind="line", stroke="M 262 590 L 188 576 M 262 622 L 192 636 M 738 590 L 812 576 M 738 622 L 808 636", z=25),
        dict(id="nose", kind="shape", stroke="M 482 588 L 518 588 Q 500 612 500 612 Q 500 612 482 588 Z", color="#ff7fa0", z=60),
    ]
    parts += face(500, 505, 95, 56, 68, smile_y=618, smile_w=24, smile="w")
    steps = [dict(parts=["head"]), dict(parts=["earL", "earR", "inL", "inR"]), dict(parts=["eyeL", "eyeR"]),
             dict(parts=["nose", "smile", "whisk"]), dict(parts=["body", "tail"])]
    return dict(key="kitten", name="Tilly", species="Kitten", parts=parts, steps=steps,
                color_steps=[dict(parts=[p["id"] for p in parts])])


def bunny():
    head = E(500, 580, 240, 210)
    body_s, body_f = bean_body(500, 772, 110, 925, 120)
    earL = "M 402 389 C 360 250 362 118 405 110 C 450 102 466 250 456 374"
    inL = "M 416 350 C 392 250 398 165 410 160 C 428 156 440 250 440 345 Z"
    parts = [
        dict(id="head", kind="shape", stroke=head, color="#d8c8ff", z=20),
        dict(id="earL", kind="shape", stroke=earL, fill=earL + " Z", color="#d8c8ff", z=10),
        dict(id="earR", kind="shape", stroke=mirror(earL), fill=mirror(earL) + " Z", color="#d8c8ff", z=10),
        dict(id="inL", kind="shape", stroke=inL, color="#ffc6d8", z=11),
        dict(id="inR", kind="shape", stroke=mirror(inL), color="#ffc6d8", z=11),
        dict(id="body", kind="shape", stroke=body_s, fill=body_f, color="#d8c8ff", z=8),
        dict(id="nose", kind="shape", stroke=E(500, 658, 22, 15), color="#ff86a6", z=60),
    ]
    parts += face(500, 565, 90, 55, 68, smile_y=682, smile_w=24, smile="w")
    return dict(key="bunny", name="Bo", species="Bunny", parts=parts,
                steps=[dict(parts=["head"]), dict(parts=["earL", "earR", "inL", "inR"]), dict(parts=["eyeL", "eyeR", "nose", "smile"]), dict(parts=["body"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


def penguin():
    flipL = "M 232 520 C 160 580 165 690 238 622"
    parts = [
        dict(id="body", kind="shape", stroke=E(500, 540, 270, 330), color="#4a6fc4", z=20),
        dict(id="belly", kind="shape", stroke=E(500, 575, 200, 255), color="#ffffff", z=21),
        dict(id="flipL", kind="shape", stroke=flipL, fill=flipL + " Z", color="#3a5aa8", z=10),
        dict(id="flipR", kind="shape", stroke=mirror(flipL), fill=mirror(flipL) + " Z", color="#3a5aa8", z=10),
        dict(id="footL", kind="shape", stroke=E(425, 878, 70, 30), color="#ffab3d", z=30),
        dict(id="footR", kind="shape", stroke=E(575, 878, 70, 30), color="#ffab3d", z=30),
        dict(id="beak", kind="shape", stroke="M 468 555 Q 500 535 532 555 Q 500 600 468 555 Z", color="#ffab3d", z=60),
    ]
    parts += face(500, 470, 88, 55, 68, smile_y=615, smile_w=22)
    return dict(key="penguin", name="Pogo", species="Penguin", parts=parts,
                steps=[dict(parts=["body", "belly"]), dict(parts=["eyeL", "eyeR", "beak", "smile"]), dict(parts=["flipL", "flipR", "footL", "footR"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


def snowman():
    armL = "M 278 720 L 192 652 M 218 672 L 202 624"
    parts = [
        dict(id="bodyB", kind="shape", stroke=E(500, 765, 230, 175), color="#f4f9ff", z=10),
        dict(id="head", kind="shape", stroke=E(500, 450, 205, 182), color="#f4f9ff", z=20),
        dict(id="hat", kind="shape", stroke="M 318 372 C 320 205 680 205 682 372 Q 500 330 318 372 Z", color="#ff5e78", z=40),
        dict(id="pom", kind="shape", stroke=E(500, 222, 42, 42), color="#ffffff", z=41),
        dict(id="nose", kind="shape", stroke="M 490 492 Q 560 500 572 510 Q 560 520 490 528 Q 478 510 490 492 Z", color="#ff9a3c", z=60),
        dict(id="armL", kind="line", stroke=armL, z=5),
        dict(id="armR", kind="line", stroke=mirror(armL), z=5),
        dict(id="btn1", kind="shape", stroke=E(500, 700, 20, 20), color="#4a6fc4", z=30),
        dict(id="btn2", kind="shape", stroke=E(500, 780, 20, 20), color="#4a6fc4", z=30),
    ]
    parts += face(500, 440, 85, 50, 62, smile_y=562, smile_w=26)
    return dict(key="snowman", name="Flurry", species="Snowman", parts=parts,
                steps=[dict(parts=["head", "bodyB"]), dict(parts=["hat", "pom"]), dict(parts=["eyeL", "eyeR", "nose", "smile"]),
                       dict(parts=["armL", "armR", "btn1", "btn2"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


def tree():
    t = ("M 500 168 Q 522 168 532 192 L 770 700 Q 790 752 728 752 L 272 752 Q 210 752 230 700 "
         "L 468 192 Q 478 168 500 168 Z")
    trunk = "M 452 752 L 452 842 Q 452 856 466 856 L 534 856 Q 548 856 548 842 L 548 752"
    parts = [
        dict(id="tree", kind="shape", stroke=t, color="#5ccb73", z=20),
        dict(id="trunk", kind="shape", stroke=trunk, fill=trunk + " Z", color="#b77b4e", z=10),
        dict(id="topstar", kind="shape", stroke=star_path(500, 150, 70, 34), color="#ffd84a", z=40),
        dict(id="orn1", kind="shape", stroke=E(338, 690, 26, 26), color="#ff5e78", z=30),
        dict(id="orn2", kind="shape", stroke=E(662, 690, 26, 26), color="#5aa8ff", z=30),
        dict(id="orn3", kind="shape", stroke=E(500, 318, 22, 22), color="#ffb13d", z=30),
    ]
    parts += face(500, 500, 70, 46, 57, smile_y=600, smile_w=24)
    return dict(key="tree", name="Twinkle", species="Christmas Tree", parts=parts,
                steps=[dict(parts=["tree", "trunk"]), dict(parts=["topstar"]), dict(parts=["eyeL", "eyeR", "smile"]), dict(parts=["orn1", "orn2", "orn3"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


def strawberry():
    berry = ("M 500 300 C 640 262 782 330 772 472 C 762 640 600 800 500 832 "
             "C 400 800 238 640 228 472 C 218 330 360 262 500 300 Z")
    leaves = ("M 352 305 Q 392 248 430 292 Q 460 218 500 282 Q 540 218 570 292 "
              "Q 608 248 648 305 Q 580 345 500 325 Q 420 345 352 305 Z")
    parts = [
        dict(id="berry", kind="shape", stroke=berry, color="#ff5c74", z=20),
        dict(id="leaves", kind="shape", stroke=leaves, color="#5ccb73", z=40),
        dict(id="stem", kind="tube", stroke="M 500 282 C 500 240 510 222 532 205", width=26, color="#5ccb73", z=39),
    ]
    for i, (x, y) in enumerate([(330, 420), (670, 420), (420, 735), (580, 735), (500, 790), (300, 520), (700, 520)]):
        parts.append(dict(id=f"seed{i}", kind="shape", stroke=E(x, y, 9, 13), color="#ffe27a", z=30))
    parts += face(500, 500, 90, 54, 66, smile_y=615, smile_w=26)
    # keep seeds away from cheeks
    parts = [p for p in parts if p["id"] not in ("seed5", "seed6")]
    return dict(key="strawberry", name="Bea", species="Strawberry", parts=parts,
                steps=[dict(parts=["berry", "leaves", "stem"]), dict(parts=["eyeL", "eyeR", "smile"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


def puppy():
    earL = "M 305 368 C 222 360 168 470 188 590 C 202 668 272 660 288 596 C 298 520 312 452 345 402 Z"
    body_s, body_f = bean_body(500, 742, 110, 920, 125)
    parts = [
        dict(id="head", kind="shape", stroke=E(500, 545, 250, 215), color="#ffe0ad", z=20),
        dict(id="earL", kind="shape", stroke=earL, color="#b8835a", z=40),
        dict(id="earR", kind="shape", stroke=mirror(earL), color="#b8835a", z=40),
        dict(id="body", kind="shape", stroke=body_s, fill=body_f, color="#ffe0ad", z=8),
        dict(id="tail", kind="tube", stroke="M 618 870 C 690 862 712 820 705 790", width=30, color="#ffe0ad", z=7),
        dict(id="nose", kind="shape", stroke=E(500, 622, 34, 24), color="#3a2f4a", z=60),
        dict(id="tongue", kind="shape", stroke="M 486 672 Q 486 705 500 705 Q 514 705 514 672 Z", color="#ff8fab", z=61),
    ]
    parts += face(500, 520, 92, 55, 68, smile_y=660, smile_w=30, smile="w")
    return dict(key="puppy", name="Pebble", species="Puppy", parts=parts,
                steps=[dict(parts=["head"]), dict(parts=["earL", "earR"]), dict(parts=["eyeL", "eyeR", "nose", "smile", "tongue"]), dict(parts=["body", "tail"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


def bear():
    body_s, body_f = bean_body(500, 760, 115, 925, 128)
    parts = [
        dict(id="earL", kind="shape", stroke=E(318, 372, 78, 78), color="#b8865b", z=10),
        dict(id="earR", kind="shape", stroke=E(682, 372, 78, 78), color="#b8865b", z=10),
        dict(id="inL", kind="shape", stroke=E(318, 372, 40, 40), color="#ffc3b0", z=11),
        dict(id="inR", kind="shape", stroke=E(682, 372, 40, 40), color="#ffc3b0", z=11),
        dict(id="head", kind="shape", stroke=E(500, 555, 250, 222), color="#b8865b", z=20),
        dict(id="muzzle", kind="shape", stroke=E(500, 662, 110, 74), color="#f3d6b4", z=30),
        dict(id="nose", kind="shape", stroke=E(500, 635, 32, 22), color="#3a2f4a", z=60),
        dict(id="body", kind="shape", stroke=body_s, fill=body_f, color="#b8865b", z=8),
    ]
    parts += face(500, 520, 92, 56, 68, smile_y=678, smile_w=24)
    return dict(key="bear", name="Cocoa", species="Little Bear", parts=parts,
                steps=[dict(parts=["head"]), dict(parts=["earL", "earR", "inL", "inR"]), dict(parts=["eyeL", "eyeR", "muzzle", "nose", "smile"]), dict(parts=["body"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


def star():
    parts = [dict(id="star", kind="shape", stroke=star_path(500, 545, 360, 175, round_=0.22), color="#ffd84a", z=20),
             dict(id="spark1", kind="line", stroke="M 150 210 L 150 270 M 120 240 L 180 240", z=5),
             dict(id="spark2", kind="line", stroke="M 850 760 L 850 820 M 820 790 L 880 790", z=5)]
    parts += face(500, 545, 68, 44, 55, smile_y=640, smile_w=24)
    return dict(key="star", name="Lulu", species="Star", parts=parts,
                steps=[dict(parts=["star"]), dict(parts=["eyeL", "eyeR", "smile"]), dict(parts=["spark1", "spark2"])],
                color_steps=[dict(parts=[p["id"] for p in parts])])


ALL = [reindeer, kitten, bunny, penguin, snowman, tree, strawberry, puppy, bear, star]


def _base(key):
    import importlib, os
    mod = key.replace("-", "_")
    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "topics", mod + ".py")):
        return importlib.import_module("topics." + mod).make()
    for f in ALL:
        c = f()
        if c["key"] == key:
            return c
    raise KeyError(key)


def get(key):
    """'mermaid' -> base character; 'mermaid@pink' -> same drawing with variant colors."""
    base, _, var = key.partition("@")
    c = _base(base)
    if var:
        v = c["variants"][var]
        for p in c["parts"]:
            if p["id"] in v: p["color"] = v[p["id"]]
        c["key"] = key; c["variant_label"] = v.get("label", var)
    return c


def exists(key):
    try: _base(key); return True
    except KeyError: return False
