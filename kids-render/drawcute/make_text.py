"""Write <topic>_text.md (+ per-video .txt files) with titles, descriptions, tags for the lesson + Shorts.
Structure follows playbook.md (top kids-drawing channel patterns, original wording)."""
import os
import brand

HERE = os.path.dirname(os.path.abspath(__file__))
SUB_URL = ""   # kids channels: no links of any kind (metadata is written by the n8n workflow)
SUPPLIES = open(os.path.join(HERE, "supplies_block.txt")).read().strip()
BASE_TAGS = ["how to draw for kids", "easy drawing for kids", "drawing for kids", "step by step drawing", "cute drawing",
             "kawaii drawing", "coloring for kids", "draw with me", "art for kids", "preschool drawing",
             "kindergarten art", "easy drawings", "directed drawing", "drawing tutorial for kids"]
CHRISTMAS_KEYS = {
    "snowman", "christmas-tree", "gingerbread-man", "santa", "candy-cane", "gift-box",
    "penguin", "elf", "christmas-cookie", "polar-bear", "ornament", "hot-cocoa",
    "reindeer", "reindeer-girl",
    "snow-globe", "christmas-stocking", "christmas-wreath", "gingerbread-house",
    "christmas-bell", "mitten", "sled", "snowflake", "christmas-star", "winter-owl",
    "toy-soldier", "santa-cat", "christmas-puppy", "christmas-mouse", "cupcake",
    "kawaii-bunny", "cute-panda",
}


def is_christmas(key, cdef):
    return cdef.get("season") == "christmas" or cdef.get("title_tag") == "christmas" or key in CHRISTMAS_KEYS


def long_title(key, cdef):
    sp = cdef.get("title_subject", cdef["species"])
    if is_christmas(key, cdef):
        return f"How to Draw a Cute {sp} | Easy Christmas Drawing for Kids"
    return f"How to Draw a Cute {sp} | Easy Drawing for Kids"


def ts(t):
    t = int(round(t)); return f"{t // 60}:{t % 60:02d}"


def chapters(cdef, T):
    ch = [(0.0, "Let's draw it together!")]
    names = {"title": "What you need", "warmup": "Warm up your hands", "finale": f"Ta-da! The finished {cdef['species'].lower()}",
             "bonus": "Bonus: try other colors", "recap": "All the steps", "outro": "Bye-bye! See you next time"}
    segs = {s["kind"]: s["t0"] for s in T.segs}
    for k in ("title", "warmup"):
        if k in segs: ch.append((segs[k], names[k]))
    nst = len(cdef["steps"])
    for i, st in enumerate(T.steps[:nst]):
        ch.append((st[0], f"Step {i+1} – {cdef['steps'][i].get('name', '').capitalize()}"))
    ch.append((T.steps[nst][0], "Let's color!"))
    for k in ("finale", "bonus", "recap", "outro"):
        if k in segs: ch.append((segs[k], names[k]))
    out = []
    for i, (t, n) in enumerate(ch):            # YouTube: each chapter >= 10 s
        if out and t - out[-1][0] < 10:
            if i > 1: out[-1] = (out[-1][0], out[-1][1] + " + " + n[0].lower() + n[1:])
            continue
        out.append((t, n))
    return "\n".join(f"{ts(t)} {n}" for t, n in out)


def write(key, cdef, T, shorts, next_subject=None):
    sp = cdef["species"]; spl = sp.lower(); em = cdef.get("emoji", "✏️"); name = cdef.get("name", "")
    pr = cdef.get("pronoun", "it"); n = len(cdef["steps"])
    hashtags = " ".join(cdef.get("hashtags", ["#howtodraw", f"#{spl.replace(' ', '')}", "#drawingforkids"]))
    title = long_title(key, cdef)
    labels = [v["label"] for v in cdef.get("variants", {}).values()][:3]
    bonus = f" — and try {len(labels)} fun color ideas at the end ({', '.join(labels)})! 🌈" if labels else "!"
    tomorrow = (f"📅 Next lesson: How to Draw a Cute {next_subject}! Come back and draw with us.\n" if next_subject
                else "📅 More cute lessons coming soon!\n")
    desc = f"""Learn #HowToDraw a cute {spl}, easy and step by step! {em} An easy {spl} drawing and coloring lesson for kids and beginners.

{cdef.get('desc_greeting', "Hi, little artists! 🎨✏️")} Today we're drawing {name}, {cdef.get('desc_sentence', 'a cute ' + spl)}. We draw {pr} together in {n} easy steps, then color {pr} in with crayons{bonus}

Perfect for kids ages 4–8, preschool, kindergarten, homeschool and classrooms. Pause after each step — it's your turn! ⏸️

⏱️ Chapters
{chapters(cdef, T)}

{SUPPLIES}
No need for anything fancy — any paper, pencil and crayons you have at home or in the classroom work great!

🌟 Draw Cute makes easy, cute, step-by-step drawing and coloring lessons for kids. Every character is an original Draw Cute design — every line, color and the music are made by us. New lessons every week!
👨‍👩‍👧 Show your drawing to a grown-up!
🔔 Subscribe so you never miss a new drawing: {SUB_URL}
{tomorrow}
Narration is a synthetic (text-to-speech) voice.

{hashtags}"""
    tags = [f"how to draw a {spl}", f"how to draw a cute {spl}", f"{spl} drawing", f"easy {spl} drawing", f"cute {spl}"] + \
           cdef.get("tags_extra", []) + BASE_TAGS
    seen, tl = set(), []
    for t in tags:
        if t not in seen and len(", ".join(tl + [t])) <= 480: seen.add(t); tl.append(t)
    full_lesson = f"Full step-by-step lesson on Draw Cute: “{title}”."
    # Shorts titles are keyword-first (subject first). No "Guess…" or step-first titles.
    import zlib
    pk = lambda opts, salt: opts[zlib.crc32((key + salt).encode()) % len(opts)]
    S = {
        "colors": (pk([f"{sp} Drawing — Which Color Is Your Favorite? 🌈 #shorts", f"{sp} Drawing in 3 Colors — Pick Your Favorite! 🌈 #shorts",
                      f"{sp} Drawing — Which One Would You Pick? 🎨 #shorts"], "c"),
                   f"{', '.join(labels) if labels else 'Fun colors'} — which cute {spl} do you like best? Say it out loud! {full_lesson}",
                   [f"{spl} drawing", f"{spl} coloring", "which color", f"cute {spl}", "coloring for kids"]),
        "coloring": (pk([f"{sp} Coloring — Color With Me! 🖍️ #shorts", f"{sp} Coloring for Kids — So Satisfying! 🖍️ #shorts",
                        f"{sp} Coloring Page — Let's Color It! 🖍️ #shorts"], "k"),
                     f"Color a cute {spl} with me! Crayon coloring for kids. {full_lesson}",
                     [f"{spl} coloring", f"{spl} coloring page", "coloring for kids", "color with me", f"cute {spl}"]),
        "speed": (pk([f"{sp} Drawing — Super Fast Draw With Me! {em} #shorts", f"{sp} Drawing in Seconds — Speed Draw! {em} #shorts",
                     f"{sp} Drawing Easy — Can You Draw It This Fast? {em} #shorts"], "s"),
                  f"Look at this cute {spl}, then draw it with me, super fast! {full_lesson}",
                  [f"{spl} drawing", f"easy {spl} drawing", "draw with me", "drawing for kids"]),
        "vary": (pk([f"{sp} Drawing — Which Style Is Your Favorite? {em} #shorts", f"{sp} Drawing — 3 Cute Styles! Which Is Best? {em} #shorts"], "v"),
                 f"{', '.join(labels) if labels else 'Cute styles'} — which cute {spl} style do you like best? {full_lesson}",
                 [f"{spl} drawing", f"cute {spl}", "which color", "drawing for kids"]),
        "recap": (pk([f"{sp} Drawing — Draw Along With Me! ✏️ #shorts", f"{sp} Drawing Easy Step by Step for Kids ✏️ #shorts",
                     f"How to Draw a Cute {sp} — Quick & Easy! ✏️ #shorts"], "r"),
                  f"Draw a cute {spl} with me! A quick recap you can follow. {full_lesson}",
                  [f"{spl} drawing", f"how to draw a {spl}", "draw with me", "easy drawing for kids"]),
    }
    shash = f"#shorts {cdef.get('hashtags', ['#howtodraw', '#' + spl])[1]} #howtodraw"
    out = os.path.join(HERE, "lessons", key)
    md = [f"# {title}", "", f"> Channel: {brand.CHANNEL}. Upload in YouTube Studio: Made for kids = Yes, Category = Education, Language = English, Altered/synthetic content = No (cartoon). No end screens/cards (made for kids).", "",
          "## Long lesson — lesson_" + key + ".mp4", f"Thumbnail: thumbnail_{key}.jpg (or .png)", "", "### Title", title, "",
          "Alternates:", f"- How to Draw a Cute {sp} {em} | {'Easy Christmas Drawing for Kids' if is_christmas(key, cdef) else 'Easy Drawing for Kids'}",
          f"- How to Draw a Cute {sp} Step by Step | {'Easy Christmas Drawing for Kids' if is_christmas(key, cdef) else 'Easy Drawing for Kids'}", "",
          "### Description", desc, "", "### Tags", ", ".join(tl), "", "## Shorts (no affiliate links)"]
    open(os.path.join(out, "description_long.txt"), "w").write(desc + "\n")
    open(os.path.join(out, "title_long.txt"), "w").write(title + "\n")
    for v in shorts:
        t, d, tg = S[v]
        dd = f"{d}\n{shash}"
        md += [f"### short_{v}_{key}.mp4", f"Title: {t}", "Description:", dd, f"Tags: {', '.join(tg + ['shorts'])}", ""]
        open(os.path.join(out, f"short_{v}_{key}.txt"), "w").write(f"TITLE: {t}\n\nDESCRIPTION:\n{dd}\n\nTAGS: {', '.join(tg + ['shorts'])}\n")
    open(os.path.join(out, f"{key}_text.md"), "w").write("\n".join(md) + "\n")
    return os.path.join(out, f"{key}_text.md")
