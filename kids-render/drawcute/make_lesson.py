"""Build a full drawing lesson + 5 Shorts + thumbnail + stills (+ text) for one topic.
Usage: .venv/bin/python make_lesson.py mermaid [--next Unicorn] [--preview] [--only all|long|shorts|thumb|stills|text]
Shorts (Plan 2026-11-15): colors, coloring, speed, vary (needs variants), recap.
Every Short opens on the finished colored drawing. No guess or step-first Shorts.
"""
import sys, os, argparse, json, subprocess, math
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib")); sys.path.insert(0, HERE)
import skia, chars, engine, lesson, audio, brand

SHORTS = ["colors", "coloring", "speed", "vary", "recap"]
ap = argparse.ArgumentParser()
ap.add_argument("char"); ap.add_argument("--title"); ap.add_argument("--preview", action="store_true")
ap.add_argument("--only", default="all", help="all|long|shorts|thumb|stills|text  (comma list ok)")
ap.add_argument("--shorts", default=",".join(SHORTS))
ap.add_argument("--next", default=None, help="tomorrow's subject for the outro teaser, e.g. Unicorn")
ap.add_argument("--workers", type=int, default=8)
ap.add_argument("--target", default="360,450", help="long lesson length window in seconds (brisker 6–8 min)")
ap.add_argument("--require-library", dest="require_library", action="store_true", default=None,
                help="fail if no eligible YouTube Audio Library track (production default)")
ap.add_argument("--no-require-library", dest="require_library", action="store_false",
                help="allow procedural music only when no eligible library track exists")
a = ap.parse_args()
if a.require_library is None:
    a.require_library = str(os.environ.get("KR_REQUIRE_LIBRARY", "1")).strip().lower() not in ("0", "false", "no", "off")
only = set(a.only.split(","))
want = lambda k: "all" in only or k in only
cdef = chars.get(a.char)
import make_text
title = a.title or make_text.long_title(a.char, cdef)
cfg = dict(VOICE=brand.VOICE, VOICE_RATE=brand.VOICE_RATE, VOICE_PITCH=brand.VOICE_PITCH,
           NEXT=a.next, TARGET=tuple(float(x) for x in a.target.split(",")))
out = os.path.join(os.environ.get("KR_OUT") or os.path.join(HERE, "lessons"), os.environ.get("KR_JOB") or a.char); os.makedirs(out, exist_ok=True)

T = lesson.build_long(cdef, cfg)
json.dump(T.to_json(), open(os.path.join(out, "timeline_long.json"), "w"), indent=1)
print(f"long lesson: {T.total:.1f}s  (pause {T.pause}s)")
R = lesson.Renderer(cdef, T, 1920, 1080, brand.BRAND, title)


def lesson_time(kind, frac):
    for s in T.segs:
        if s["kind"] == kind: return s["t0"] + (s["t1"] - s["t0"]) * frac


shorts = [v for v in a.shorts.split(",") if v and (v not in ("colors", "vary") or cdef.get("variants"))]

if a.preview:
    pv = os.path.join(out, "preview"); os.makedirs(pv, exist_ok=True)
    pts = [0.5, 3, lesson_time("title", .5)] + [T.steps[i][0] + 3.5 for i in range(len(T.steps))] + \
          [T.pauses[0][0] + 2, lesson_time("finale", .5), lesson_time("bonus", .8) or 0, lesson_time("recap", .9), lesson_time("outro", .7)]
    for i, t in enumerate(pts):
        R.frame(t).makeImageSnapshot().save(os.path.join(pv, f"p{i:02d}_{t:06.1f}.png"), skia.kPNG)
    for v in shorts:
        S = lesson.build_short(cdef, cfg, v); RS = lesson.Renderer(cdef, S, 1080, 1920, brand.BRAND, title)
        print(f"short {v}: {S.total:.1f}s")
        for f in (0.03, 0.25, 0.5, 0.75, 0.97):
            RS.frame(S.total * f).makeImageSnapshot().save(os.path.join(pv, f"s_{v}_{int(f*100):02d}.png"), skia.kPNG)
    sys.exit()

if want("stills"):
    for name, t in [("still1_drawing", T.steps[min(5, len(cdef["steps"]) - 1)][0] + 6.5), ("still2_coloring", T.steps[len(cdef["steps"]) + 1][0] + 3.0),
                    ("still3_finished", lesson_time("finale", .35))]:
        R.frame(t).makeImageSnapshot().save(os.path.join(out, f"{name}.png"), skia.kPNG)

if want("thumb"):
    W, H = 1280, 720
    s = skia.Surface(W, H); c = s.getCanvas()
    c.clear(engine.col(cdef.get("thumb_bg", "#fff4d6")))
    for i in range(16):
        p = skia.Path(); a0 = math.radians(i * 22.5); a1 = math.radians(i * 22.5 + 11.25)
        p.moveTo(820, 400); p.lineTo(820 + 1400 * math.cos(a0), 400 + 1400 * math.sin(a0)); p.lineTo(820 + 1400 * math.cos(a1), 400 + 1400 * math.sin(a1)); p.close()
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=engine.col(cdef.get("thumb_ray", "#ffe6a8"))))
    ch = engine.Character(cdef); full = {p["id"]: 1.0 for p in cdef["parts"]}
    c.save(); c.translate(cdef.get("thumb_x", 455), cdef.get("thumb_y", -40)); c.scale(cdef.get("thumb_s", 0.74), cdef.get("thumb_s", 0.74))
    sh = skia.Paint(AntiAlias=True, Color=engine.col("#000000", 0.10)); c.drawOval(skia.Rect.MakeXYWH(330, 930, 380, 50), sh)
    ch.draw(c, line=full, color=full); c.restore()
    for (x, y, r, colr) in [(1200, 110, 34, "#ffd84a"), (560, 90, 26, "#ff6a8b"), (1220, 600, 24, "#5aa8ff"), (470, 640, 22, "#5ccb73")]:
        engine.sparkle(c, x, y, r, colr, rot=15)
    words = (cdef.get("thumb_words") or f"Cute {cdef['species']}!").split(" ")
    three = len(words) >= 3
    y = 230 if three else 290
    for wi, w in enumerate(words):
        fs = 150 if three else 170
        while engine.text_width(w, fs, 700) > 480: fs -= 4
        colr = ["#ff4f7b", "#7b4dff", "#1fa89a"][wi % 3]
        engine.text(c, w, 270, y, fs, color=colr, weight=700, outline="#ffffff", ow=36)
        engine.text(c, w, 270, y, fs, color=colr, weight=700, outline="#2b2540", ow=12)
        engine.text(c, w, 270, y, fs, color=colr, weight=700)
        y += fs + (14 if three else 26)
    if not three: engine.draw_pencil(c, 300, 650, 1.1)
    engine.pill(c, 40, 30, engine.text_width(brand.BRAND, 40, 700) + 60, 64, "#ffffff", sw=4)
    engine.text(c, brand.BRAND, 70, 76, 40, color="#2b2540", weight=700, align="left")
    img = s.makeImageSnapshot()
    img.save(os.path.join(out, f"thumbnail_{a.char}.png"), skia.kPNG)
    img.save(os.path.join(out, f"thumbnail_{a.char}.jpg"), skia.kJPEG, 92)

if want("long"):
    lesson.render_video(cdef, T, 1920, 1080, brand.BRAND, title, os.path.join(out, f"lesson_{a.char}.mp4"), workers=a.workers, require_library=a.require_library)

if want("shorts"):
    for v in shorts:
        S = lesson.build_short(cdef, cfg, v)
        print(f"short {v}: {S.total:.1f}s")
        lesson.render_video(cdef, S, 1080, 1920, brand.BRAND, title, os.path.join(out, f"short_{v}_{a.char}.mp4"), workers=a.workers, require_library=a.require_library)

if want("text"):
    import make_text
    make_text.write(a.char, cdef, T, shorts, next_subject=a.next)
print("done")
