"""The dashboard page: which cards there are, what they say and where they go."""
import collections, math, os, pwd, re, textwrap, time

from . import draw
from .draw import *  # the drawing kit is this module's vocabulary
from .avatars import TRICK, Avatar, wave
from . import backgrounds

REFRESH = 2.0  # seconds between samples


def age(s):
    d, h, m = int(s // 86400), int(s % 86400 // 3600), int(s % 3600 // 60)
    return f"{d}d{h:02}h" if d else f"{h}h{m:02}m" if h else f"{m}m{int(s % 60):02}s"


# ---- jobs in plain words: pattern on the program name -> (friendly name, kind)
KNOWN = [(re.compile(p), n, k) for p, n, k in (
    (r"vllm", "vLLM model server", "AI"), (r"ollama", "Ollama model server", "AI"),
    (r"torchrun|accelerate|deepspeed", "Model training", "AI"), (r"jupyter|ipykernel", "Jupyter notebook", "AI"),
    (r"VS Code server", "VS Code", "Editor"), (r"tmux", "Terminal session", "Tool"), (r"voxtop", "This dashboard", "Tool"),
    (r"dockerd$", "Docker engine", "System"), (r"containerd", "Container runtime", "System"), (r"docker-gen", "Docker proxy config", "Web"),
    (r"scylla", "ScyllaDB", "Database"), (r"tigerbeetle", "TigerBeetle", "Database"), (r"mongod", "MongoDB", "Database"),
    (r"postgres", "PostgreSQL", "Database"), (r"redis", "Redis cache", "Database"), (r"mysqld|mariadb", "MySQL", "Database"),
    (r"redpanda", "Redpanda message queue", "Database"), (r"nginx", "Nginx web server", "Web"), (r"gunicorn|uvicorn", "Python web app", "Web"),
    (r"vite$", "Vite web server", "Web"), (r"nest$", "NestJS app", "Web"), (r"forego|npm|node$", "Node app", "App"),
    (r"tailscaled", "Tailscale VPN", "System"), (r"snapd", "Snap updates", "System"), (r"multipathd", "Disk multipath", "System"),
    (r"systemd|dbus|\(sd-pam\)", "System services", "System"), (r"sshd", "SSH login", "System"),
    (r"-?(bash|sh|zsh|fish)$|-c$", "Shell", "Tool"), (r"sleep$", "Waiting (sleep)", "Tool"))]


def friendly(name):
    """'celery -A worker beat --x 3' -> ('Celery scheduler', 'worker', 'Worker')"""
    prog, _, rest = name.partition(" ")
    words = rest.split()
    if name == "VS Code server":
        return "VS Code", "remote editor", "Editor"
    if prog == "-c":
        return "Shell command", "", "Tool"
    if prog == "celery":
        return "Celery " + ("scheduler" if "beat" in words else "worker"), "background tasks", "Worker"
    if prog == "tmux":
        m = re.search(r"-s (\S+)", rest)
        return "Terminal session", m[1] if m else "", "Tool"
    keep, i = [], 0
    while i < len(words):  # plain words and the few options that say what a job is about; no other flags
        w = words[i]
        flag, eq, val = w.partition("=")
        if w.startswith("-"):
            if not eq and i + 1 < len(words) and not words[i + 1].startswith("-"):
                i += 1
                val = words[i]
            if val and flag.strip("-") in ("model", "model_name_or_path", "config", "dataset", "task", "port"):
                keep.append(("port " if flag == "--port" else "") + os.path.basename(val.rstrip("/")))
        elif w[0].isalnum():
            keep.append(w)
        i += 1
    detail = " ".join(dict.fromkeys(keep))
    for pat, nice_name, kind in KNOWN:
        if pat.match(prog):
            return nice_name, "" if kind == "System" else detail, kind
    if re.search(r"\.(py|sh|js|pl|R)$", prog):
        return prog, detail, "App" if prog.endswith(".js") else "Script"
    return prog, detail, "App"


def pwd_name():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())


def idle(g):
    return g[1] < 5 and g[2] < .05 * (g[3] or 1)


def owner(j):
    if j["user"] == "docker":
        return "container"
    return "you" if j["uid"] == os.getuid() else "system" if j["uid"] < 1000 else j["user"]


LOVE = ("Again! Again!", "Hehe, that tickles!", "You are my favourite user.", "Best server in the world.", "Wheee!", "I am a little dizzy now.")
MOODS = {"sleep": ("napping", "#8f7bff"), "calm": ("watching", "#38b6f0"), "work": ("working", "#1fc98d"), "hot": ("overheating", "#ff6a4d")}


def mood(s):
    heat = max([s["temp"] or 0] + [g[4] for g in s["gpus"]])
    busy = max([s["cpu"]] + [g[1] for g in s["gpus"]])
    if heat >= 85:
        return "hot"
    return "work" if busy >= 40 else "sleep" if busy < 4 and not any(j["gpu"] for j in s["jobs"]) else "calm"


def thoughts(s):
    """What the avatar has to say, most useful first."""
    out, G, q = [], s["gpus"], s.get("queue")
    hot = max([("CPU", s["temp"] or 0)] + [("GPU", g[4]) for g in G], key=lambda x: x[1])
    if hot[1] >= 85:
        out.append(f"Phew, the {hot[0]} is at {hot[1]:.0f}°C!")
    if s["mem"][0] > .9 * s["mem"][1]:
        big_ = max(s["jobs"], key=lambda j: j["mem"], default=None)
        out.append("Memory is almost full." + (f" {friendly(big_['best'][1])[0]} uses the most." if big_ else ""))
    for m, p, free in s["disks"]:
        if p >= 85:
            out.append(f"Disk {m} is {p:.0f}% full, {hsize(free)} left. Time to tidy up?")
    if G:
        users = sorted((j for j in s["jobs"] if j["gpu"]), key=lambda j: -j["gpu"])
        spare = sum(map(idle, G))
        if users:
            j = users[0]
            out.append(f"{friendly(j['best'][1])[0]} is on the GPU, using {hsize(j['gpu'])}.")
        if spare:
            out.append("The GPU is free. Got something to train?" if len(G) == 1 else f"{spare} of {len(G)} GPUs are free.")
    if q:
        r, w = len(q["running"]), len(q["waiting"])
        out.append(f"{r} running and {w} waiting in the queue." if r or w else "The queue is empty.")
    top = max(s["jobs"], key=lambda j: j["cpu"], default=None)
    if top and top["cpu"] >= 5:
        out.append(f"{friendly(top['best'][1])[0]} is the busiest: {top['cpu']:.0f}% of the CPU.")
    if mood(s) == "sleep":
        out.append("Nice and quiet in here.")
    return out


class View:
    def __init__(self, avatar="bit", panel="auto", glide=True, background="room"):
        self.background = background
        self.shown, self.cache, self.moving, self.glide = {}, {}, False, glide
        self.avatar, self.panel = Avatar(avatar) if avatar != "off" else None, panel
        self.animated = False  # the avatar is on screen and needs frames
        self.keys, self.pet_at = True, None  # name the keys on the avatar's card; where that card is
        self.note, self.picture = "", None  # what the avatar has to say first; the real picture over its card, if any
        self.help, self.now = False, None  # show the keys; the panels on screen

    def cached(self, slot, key, make):
        """Cards are redrawn only when what they show has changed."""
        old = self.cache.get(slot)
        if not old or old[0] != key:
            old = self.cache[slot] = (key, make().lines())
        return old[1]

    def resources(self, s):
        """[(slot, title, hue key, %, detail, history key)], values gliding towards the newest sample"""
        mu, mt = s["mem"]
        frac = lambda u, t: f"{u / 2**30:.1f} of {t / 2**30:.0f} GB"
        out = [("cpu", "CPU", "CPU", s["cpu"], f"{len(s['cores'])} threads", "cpu"),
               ("ram", "RAM", "RAM", 100 * mu / mt, frac(mu, mt), "ram")]
        G = s["gpus"]
        if G:
            many, used, total = len(G) > 1, sum(g[2] for g in G), sum(g[3] for g in G)
            model = G[0][0].replace("GeForce ", "")
            out += [("gpu", "GPUs" if many else "GPU", "GPU", sum(g[1] for g in G) / len(G), f"{len(G)}× {model}" if many else model, "gpu"),
                    ("vram", "VRAM", "VRAM", 100 * used / total if total else 0, frac(used, total), "vram")]
        root = next((d for d in s["disks"] if d[0] == "/"), None)
        if root:
            out.append(("disk", "Disk", "DISK", root[1], hsize(root[2], " free"), None))
        self.moving = False
        for i, r in enumerate(out):
            v, old = r[3], self.shown.get(r[0], 0 if self.glide else r[3])
            new = v if abs(v - old) < .5 else old + (v - old) * .35
            self.moving |= new != v
            self.shown[r[0]] = new
            out[i] = (*r[:3], new, *r[4:], v)
        return out

    def gauge(self, r, w, D, ch, s):
        _, name, key, pct, detail, hist, real = r
        rows, cap = D // 2, 1
        if key == "GPU":  # a busy GPU is good news, never a warning
            real = 0
        c = card(w, rows + cap + ch + 3, CRIT if real >= 85 else HUE[key], CRIT if real >= 85 else None)
        state = ("▲ almost full" if key in ("RAM", "VRAM", "DISK") else "▲ very busy") if real >= 85 else ""
        ink = INK if key == "GPU" else CRIT if pct >= 85 else WARN if pct >= 75 else INK
        roomy = w >= 26
        if roomy:
            heading(c, name, CRIT if real >= 85 else HUE[key], detail, SOFT)
        else:
            heading(c, name, CRIT if real >= 85 else HUE[key], "▲" if real >= 85 else "", CRIT)
        x0 = (w - D) // 2
        donut(c, x0, 2, D, pct, key)
        n = f"{pct:.0f}"
        if D >= 14:
            big(c, w // 2, 2 + (rows - 3) // 2, n, ink, mix(ink, GRAD["HOT" if pct >= 85 and key != "GPU" else key][1], .45), D < 18)
        else:
            c.text(w // 2 - (len(n) + 1) // 2, 2 + rows // 2, n + "%", ink, True)
        y, iw = 2 + rows, w - 4
        mid = lambda t, col: c.text((w - len(t)) // 2, y, t, col)
        if key == "DISK" and ch and hist is None:
            t = s["total"]
            facts = [("Used", hsize(t[0])), ("Free", hsize(t[1])), ("Total", hsize(t[0] + t[1]))][:ch + 1]
            if roomy and state:
                facts = [(state, "")] + facts[:ch]
            for i, (a, b) in enumerate(facts):
                c.text(2, y + i, a, CRIT if a == state else MUTED, a == state)
                c.right(w - 2, y + i, b, SOFT)
            return c
        if not ch:
            mid(cut(detail if len(detail) <= w - 2 else re.sub(r"[.]\d of ", "/", detail), w - 2), MUTED)
            return c
        vals = buckets(s["hist"][hist], s["count"], iw)
        top = nice(max(vals, default=0))
        window = span(len(s["hist"][hist]) * REFRESH)
        if state and roomy:
            c.text(2, y, state, CRIT, True)
        elif roomy:
            c.text(2, y, f"last {window}", MUTED)
        else:
            mid(cut(detail, w - 2), MUTED)
        if roomy:
            c.right(w - 2, y, f"peak {max(s['hist'][hist], default=0):.0f}%", MUTED)
        area(c, 2, y + 1, iw, ch, vals, top, CRIT if real >= 85 else HUE[key])
        return c

    def flow(self, w, inner, name, legend, keys, hues, s):
        """Two directions side by side on one scale, each with its own number and chart."""
        c = card(w, inner + 3, hues[0])
        heading(c, name, hues[0], " / ".join(l[1] for l in legend))
        cw = (w - 5) // 2
        sets = [buckets(s["hist"][k], s["count"], cw) for k in keys]
        top = max([max(v, default=0) for v in sets] + [64 * 1024]) * 1.05
        for i, (l, k, hue) in enumerate(zip(legend, keys, hues)):
            x = 2 if i == 0 else w - 2 - cw
            c.text(c.text(x, 2, l[0] + " ", hue, True), 2, hsize(s["hist"][k][-1], "/s" if cw >= 11 else ""), INK, True)
            if inner > 1:
                area(c, x, 3, cw, inner - 1, sets[i], top, hue)
        return c

    def meters(self, w, inner, name, hue, rows, lw, detail=""):
        """Label, thin meter, value: [(label, fraction, hue, value, note)]"""
        c = card(w, inner + 3, hue)
        heading(c, name, hue, detail)
        rows = rows[:inner]
        vals = [r[4] or r[3] for r in rows]
        vw = max(map(len, vals), default=0)
        lw = min(lw, max((len(r[0]) for r in rows), default=0), w - 5 - vw)
        bw = w - 6 - lw - vw
        for i, ((lab, f, col, _, _), val) in enumerate(zip(rows, vals)):
            c.text(2, 2 + i, cut(lab, lw), SOFT)
            if bw > 2:
                c.bar(3 + lw, 2 + i, bw, f, col)
            c.right(w - 2, 2 + i, val, col if col in (WARN, CRIT) else INK, True)
        return c

    def threads(self, w, inner, s):
        """One tile per CPU thread, dark when idle and bright when busy."""
        c = card(w, inner + 3, HUE["CPU"])
        cores, rows = s["cores"], inner
        busy = sum(v >= 50 for v in cores)
        heading(c, "CPU threads", HUE["CPU"], f"{busy} busy", SOFT if busy else MUTED)
        for r in range(rows, 0, -1):  # an even grid if there is one
            if len(cores) % r == 0 and len(cores) // r <= w - 4:
                rows = r
                break
        cols = -(-len(cores) // rows)
        if cols > w - 4:
            cols, cores = w - 4, cores[:(w - 4) * rows]
        step = max(1, min(3, (w - 4) // cols))
        x0 = (w - cols * step + (step > 1)) // 2
        for i, v in enumerate(cores):
            c.text(x0 + i % cols * step, 2 + i // cols, "■" if step < 3 else "■■", CRIT if v >= 97 else ramp(HEAT, (v / 100) ** .6))
        return c

    def memory(self, w, h, s):
        """Pie of RAM by kind of job, with a legend."""
        c = card(w, h, HUE["RAM"])
        heading(c, "Memory used by", HUE["RAM"])
        use = collections.Counter()
        for j in s["jobs"]:
            use[friendly(j["best"][1])[2]] += j["mem"]
        total = sum(use.values()) or 1
        room = h - 4
        flat = room < 11  # too low for a pie: one stacked bar
        D = min(22, (w - 8) // 2 * 2) if room >= 22 else 18 if room >= 17 else 16 if room >= 14 else 12
        n = max(2, min(6, room - (2 if flat else D // 2 + 2)))
        top = [kv for kv in use.most_common(n - 1) if kv[1] >= .04 * total]  # no crumbs in the pie
        rest = total - sum(v for _, v in top)
        if rest > .005 * total:
            top.append(("Other", rest))
        tone = lambda k: KIND.get(k, FAINT)
        x0, y0 = (w - D) // 2, 3 + min(1, max(0, room - D // 2 - 2 - n) // 2)
        if flat:
            x, y0, D = 2, 1, 2
            for i, (k, v) in enumerate(top):
                end = w - 2 if i == len(top) - 1 else min(w - 2, x + max(1, round(v / total * (w - 4))))
                c.text(x, 2, "▄" * (end - x), tone(k))
                x = end
            return self.legend(c, w, 4, top, tone, total)
        halo(c, x0, y0, D, HUE["RAM"], 0, .10)
        shares(c, x0, y0, D, [(v / total, tone(k)) for k, v in top])
        mid = hsize(total)
        c.text((w - len(mid)) // 2, y0 + D // 4 - 1, mid, INK, True)
        c.text((w - 4) // 2, y0 + D // 4, "jobs", MUTED)
        return self.legend(c, w, y0 + D // 2 + 1, top, tone, total)

    def legend(self, c, w, y, top, tone, total):
        for i, (k, v) in enumerate(top):
            c.text(4, y + i, k, SOFT)
            c.text(2, y + i, "●", tone(k))
            c.right(w - 6, y + i, hsize(v), INK)
            c.right(w - 2, y + i, f"{100 * v / total:.0f}%", MUTED)
        return c

    def scene(self, w, h, floor, s, state, hue):
        """A little server room: racks whose lamps are the real CPU threads, and a floor in the light of the mood."""
        c = card(w, h, hue)
        night = state == "sleep"
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                _, f, b, bo = c.c[y][x]
                if y < floor:  # wall, lit from behind the figure
                    d = ((x + .5 - w / 2) / (w * .40)) ** 2 + ((y - floor * .62) / (floor * .60)) ** 2
                    b = mix(b, hue, (.16 if night else .30) * math.exp(-1.6 * d)) if draw.FULL_COLOUR else b
                else:  # floor, brightest at the back
                    b = mix(mix(CARD_LOW, hue, .22), CARD_LOW, min(1, (y - floor) / max(1, h - floor - 2))) if draw.FULL_COLOUR else b
                c.c[y][x] = (" ", b, b, False)
        rw, top, metal = max(4, w // 5), 4 if night else 3, mix(CARD_LOW, SOFT, .10 if night else .17)
        cores = s["cores"] or [0]
        spots = [(side, y, k) for y in range(top + 1, floor) for side in (0, 1) for k in range(1, rw - 2)]
        for side in (0, 1):
            x0 = 1 if side == 0 else w - 1 - rw
            for y in range(top + 1, floor):
                c.text(x0, y, "▁" * rw, mix(metal, PAGE_BG, .7), False, metal)
                for x in (x0, x0 + rw - 1):  # the frame
                    c.text(x, y, " ", metal, False, mix(metal, SOFT, .16))
                c.text(x0 + 1, y, "▪", mix(metal, GOOD, .35 if night else .8))  # the unit is on
            c.text(x0, floor, "▀" * rw, mix(metal, PAGE_BG, .5))
        for i, (side, y, k) in enumerate(spots):
            v = cores[i * len(cores) // len(spots)] if len(cores) > len(spots) else cores[i % len(cores)]
            lamp = CRIT if v >= 97 else ramp(HEAT, .12 + .88 * (v / 100) ** .6)
            c.text((2 if side == 0 else w - rw) + k, y, "▪", mix(metal, lamp, .55 if night else 1))
        if night:  # moon and stars in the window above the racks
            c.text(3, 2, "▟▘", rgb("#ffe9b0"))
            c.text(3, 3, "▜▄▞", rgb("#ffe9b0"))
            for x in (9, 14, w - 9, w - 4):
                c.text(x, 2, "·", SOFT)
        return c

    def companion(self, w, h, s, t):
        """The 3D avatar in its server room, with a speech bubble."""
        state, happy = mood(s), self.avatar.happy(t)
        word, tint = MOODS[state]
        hue = rgb(tint)
        say, since = thoughts(s) or ["All good."], t % 7
        if happy is not None:
            n, name = self.avatar.petted, self.avatar.name.capitalize()
            say, since = ["Mmh? Oh, hello!" if state == "sleep" else f"Hello! I am {name}." if n == 1 else LOVE[n % len(LOVE)]], happy * TRICK
        if self.note:
            say, since = [self.note], 9
        lines, room = [], w - 8
        for text in [say[int(t / 7) % len(say)]]:
            lines = textwrap.wrap(text, room)[:3]
            while room > 8 and len(textwrap.wrap(text, room - 1)) == len(lines):  # even line lengths
                room -= 1
            lines = textwrap.wrap(text, room)[:3]
        fh, fw = max(4, h - 8 if h > 15 else h - 7), w - 4
        floor = 2 + fh - max(1, fh // 6)
        self.picture, real = None, self.avatar.hd and self.avatar.sheet
        # the cells behind a real picture are written rarely, because each time the picture has to be sent again
        key = (w, h, state, s["count"] // 15 if real else s["count"], self.background)
        if self.cache.get("scene", (None,))[0] != key:
            self.cache["scene"] = (key, self.scene(w, h, floor, s, state, hue) if self.background == "room" else
                                   backgrounds.paint(self.background, w, h, floor, s["cores"], state, hue))
        base = self.cache["scene"][1]
        c = Canvas(w, h, CARD_LOW)
        c.c = [list(r) for r in base.c]
        name = cut(self.avatar.name.capitalize(), w - len(word) - 7)
        heading(c, name, hue, word, mix(hue, (255, 255, 255), .35))
        x = 6 + len(name)
        room, keys = w - len(word) - x, "a b i l h"
        if self.keys and room > 9:  # the keys that change it
            keys = keys if room > 11 else keys[:7]
            c.text(x, 1, keys, SOFT, True)
            if room > len(keys) + 10:
                c.text(x + len(keys) + 1, 1, "change", MUTED)
        for y, row in enumerate(self.avatar.draw(fw, fh, t, "calm" if happy is not None and state == "sleep" else state, lambda x, y: base.paper(2 + x, 2 + y))):
            for x, new in enumerate(row):
                if new[0] != " " or new[2] != base.paper(2 + x, 2 + y):  # the scene shows through empty cells
                    c.c[2 + y][2 + x] = new
        if self.avatar.shown:
            (x, y, _, rows), feel, pose = self.avatar.shown
            self.picture = (2 + x, 2 + y, rows), feel, pose
        for i in range(6 if happy is not None else 0):  # hearts rise beside it
            up = happy * 1.5 - i * .09
            if 0 < up < 1:
                x, y = w // 2 + (-1, 1)[i % 2] * (w // 4 + i % 3 * 2) + round(wave(up + i / 3, 1)), floor - 1 - int(up * (floor - 3))
                if 1 < y < h - 1:
                    c.text(x, y, "♥", mix((255, 120, 160), c.paper(x, y), max(0, up - .5)), True)
        bw = max(map(len, lines)) + 4
        x0, y0 = (w - bw) // 2, h - 2 - len(lines)
        tone, typed = mix(mix(CARD, hue, .24), SOFT, .10), int(since * 45)  # the words appear as if typed
        c.text(x0, y0 - 1, "▗" + "▄" * (bw - 2) + "▖", tone)
        c.text(w // 2 - 1, y0 - 1, "▟▙", tone)
        for i, line in enumerate(lines):
            c.text(x0, y0 + i, " " * bw, tone, False, tone)
            c.text(x0 + 2, y0 + i, line[:max(0, typed)], INK)
            typed -= len(line)
        if y0 + len(lines) < h:
            c.text(x0, y0 + len(lines), "▝" + "▀" * (bw - 2) + "▘", tone)
        return c.lines()

    def queue(self, w, h, s):
        """Batch jobs: running first, then who is next."""
        q, me = s["queue"], pwd_name()
        hue = rgb("#f5b53d")
        c = card(w, h, hue)
        heading(c, "Queue", hue, q["source"], MUTED)
        room, y = h - 4, 2
        rows = [("▶", GOOD, j) for j in q["running"]] + [("·", hue, j) for j in q["waiting"]]
        shown = rows if len(rows) <= room else rows[:room - 1]
        for sign, tone, j in shown:
            c.text(2, y, sign, tone, True)
            tail = age(j["age"]) if sign == "▶" and j["age"] is not None else j["user"] if j["user"] != me else ""
            tail = cut(tail or "", 9)
            c.right(w - 2, y, tail, MUTED)
            c.text(4, y, cut(j["name"], w - 7 - len(tail)), INK if sign == "▶" else SOFT, sign == "▶")
            y += 1
        if len(rows) > len(shown):
            c.text(4, y, f"and {len(rows) - len(shown)} more", MUTED)
        if not rows:
            c.text(2, 2, "Nothing waiting" if not q.get("silent") else "No answer yet", SOFT)
        done = [f"{q[k]} {k}" for k in ("done", "failed") if q.get(k) is not None]
        foot = f"{len(q['running'])} running · {len(q['waiting'])} waiting" if len(" · ".join(done)) < 1 or rows else " · ".join(done)
        if q.get("silent"):
            foot = "see: voxtop set queue"
        if rows or h > 5:
            c.text(2, h - 2, cut(foot, w - 4), MUTED)
        return c

    def cardlist(self, w, h, s):
        """One line per GPU, for machines with several."""
        c = card(w, h, HUE["GPU"])
        heading(c, "GPUs", HUE["GPU"], "use · memory", MUTED)
        bw = w - 21
        for i, g in enumerate(s["gpus"][:h - 3]):
            c.text(2, 2 + i, f"{i}", SOFT)
            c.bar(5, 2 + i, bw, g[1] / 100, CRIT if g[4] >= 85 else HUE["GPU"])
            c.right(w - 11, 2 + i, "free" if idle(g) else f"{g[1]:.0f}%", GOOD if idle(g) else INK, True)
            c.right(w - 2, 2 + i, hsize(g[2]), SOFT)
        return c

    def storage(self, s, root=False):
        rows = [("system (/)", p, free) for m, p, free in s["disks"] if m == "/" and root]
        rows += [((os.path.basename(m) or m), p, free) for m, p, free in s["disks"] if m != "/"]
        if s["swap"][1]:
            rows.append(("swap", 100 * s["swap"][0] / s["swap"][1], s["swap"][1] - s["swap"][0]))
        tone = lambda p: CRIT if p >= 85 else WARN if p >= 75 else HUE["DISK"]
        return [(n, p / 100, tone(p), f"{p:.0f}%", hsize(f)) for n, p, f in rows]

    def heat(self, s):
        tone = lambda t: CRIT if t >= 85 else WARN if t >= 75 else rgb("#f0935a")
        rows, G, fire = [], s["gpus"], rgb("#f0935a")
        if s["temp"]:
            rows.append(("CPU heat", s["temp"] / 100, tone(s["temp"]), f"{s['temp']:.0f}°C", ""))
        if G:
            top, watts, cap = max(g[4] for g in G), sum(g[5] for g in G), sum(g[6] for g in G)
            if top:
                rows.append(("GPU heat", top / 100, tone(top), f"{top:.0f}°C", ""))
            if watts:
                rows.append(("GPU power", watts / cap if cap else 0, fire, f"{watts:.0f} W" if watts < 9999 else f"{watts / 1000:.1f} kW", ""))
        return rows + [("CPU load", s["load"] / len(s["cores"] or [1]), fire, f"{s['load']:.1f}", "")]

    def header(self, s, W, t):
        c = Canvas(W, 1, PAGE_BG)
        hot = [f"{n} {v:.0f}%" for n, v in s["alerts"]]
        tone = CRIT if hot else GOOD
        c.text(2, 0, "●", mix(PAGE_BG, tone, .72 + .28 * math.sin(t * 2.2)))
        x = c.text(4, 0, s["host"], INK, True) + 1
        right = f"up {days(s['up'])}   {time.strftime('%a %-d %b')}   "
        if W < 100:
            right = ""
        now = time.strftime("%H:%M")
        room = W - 3 - len(right) - len(now) - x
        msg = "▲ Running high: " + ", ".join(hot) if hot else "✓ Everything normal"
        x = c.chip(x, 0, cut(msg, max(0, room - 2)), tone, True, .16) + 1
        users = sorted({owner(j) for j in s["jobs"] if j["gpu"]})
        G, free = s["gpus"], sum(map(idle, s["gpus"]))
        if len(G) > 1:
            gpu = f"{free} of {len(G)} GPUs free" if free else f"All {len(G)} GPUs busy"
        else:
            gpu = ("GPU in use by " + ", ".join(users) if users else "GPU is free" if free else "GPU is busy") if G else ""
        if gpu and x + len(gpu) + 2 < W - 2 - len(right) - len(now):
            c.chip(x, 0, gpu, HUE["GPU"] if free else SOFT, False, .16 if free else .10)
        c.right(W - 2 - len(now), 0, right, MUTED)
        c.right(W - 1, 0, now, INK, True)
        return c

    def jobs(self, s, w, h, sort, mine):
        me = os.getuid()
        key = {"c": "cpu", "m": "mem", "g": "gpu", "t": "age"}[sort]
        jobs = [j for j in s["jobs"] if not mine or j["uid"] == me and j["user"] != "docker"]
        # GPU jobs lead the default view; near-zero CPU is rounded so that idle rows do not shuffle
        jobs.sort(key=lambda j: (sort == "c" and j["gpu"] > 0, round(j[key], 1), j["mem"]), reverse=True)
        room = max(0, h - 4)
        c = card(w, h, GOOD)
        ng = sum(j["gpu"] > 0 for j in jobs)
        x = heading(c, "My jobs" if mine else "Jobs", GOOD)
        order = dict(c="CPU use", m="memory", g="GPU memory", t="running time")[sort]
        note = f"{min(room, len(jobs))} of {len(jobs)}, " + ("GPU jobs first, then " if ng and sort == "c" else "") + "by " + order
        every = (("c", "CPU"), ("m", "RAM"), ("g", "VRAM"), ("t", "time"), ("u", "all" if mine else "mine"), ("p", "panel"), ("?", "keys"), ("q", "quit"))
        for skip in ("", "?", "cmgtup"):  # as many as fit
            keys = [k for k in every if k[0] not in skip]
            kw = sum(len(a) + len(b) + 3 for a, b in keys) - 2
            if x + 26 + kw < w:
                break
        if x + len(note) + 6 + kw >= w and x + 26 + kw < w:
            note = ("GPU first, " if ng and sort == "c" else "") + f"{min(room, len(jobs))} of {len(jobs)}"
        if x + len(note) + 4 < w:
            c.text(x + 2, 1, note, MUTED)
        if x + len(note) + 6 + kw < w:
            kx = w - 2 - kw
            for a, b in keys:
                kx = c.text(c.text(kx, 1, a, SOFT, True) + 1, 1, b, MUTED if a != sort else INK) + 2
        wide = w >= 86
        bw = min(20, (w - 90) // 5) if w >= 112 else 0
        # column right edges, from the right
        e_age = w - 2
        e_vram = e_age - 10
        e_ram = e_vram - (10 if s["gpus"] else 0) - (bw + 1 if bw else 0)
        e_cpu = e_ram - 10 - (bw + 1 if bw else 0)
        x_who = e_cpu - 7 - (bw + 2 if bw else 0) - (12 if w >= 100 else 10)
        x_kind = x_who - (12 if w >= 100 else 11) if wide else x_who
        name_w = x_kind - 6
        head = lambda e, k, t: c.right(e, 2, ("▾" if sort == k else "") + t, INK if sort == k else MUTED, sort == k)
        c.text(4, 2, "Name", MUTED)
        if wide:
            c.text(x_kind, 2, "Type", MUTED)
        c.text(x_who, 2, "Owner", MUTED)
        head(e_cpu, "c", "CPU"); head(e_ram, "m", "RAM"); head(e_age, "t", "Running")
        if s["gpus"]:
            head(e_vram, "g", "VRAM")
        vt = sum(g[3] for g in s["gpus"]) or 1
        for i, j in enumerate(jobs[:room]):
            y, on, busy = 3 + i, j["gpu"] > 0, j["cpu"] >= .5
            if on or i % 2 == 0:
                p = c.paper(3, y)
                for q in range(1, w - 1):  # GPU rows glow from the left
                    b = mix(p, HUE["GPU"], .30 * (1 - q / w) ** 1.5 + .04) if on else mix(p, SOFT, .04)
                    if not draw.FULL_COLOUR:
                        b = (0, 95, 95) if on else (48, 48, 48)
                    c.c[y][q] = (" ", b, b, False)
            name, detail, kind = friendly(j["best"][1])
            tone = KIND.get(kind, SOFT)
            c.text(2, y, "●", HUE["GPU"] if on else tone if busy else mix(c.paper(2, y), tone, .55))
            x = c.text(4, y, cut(name, name_w), INK if on or busy else mix(SOFT, INK, .45), on or busy)
            left = 4 + name_w - x - 2
            if detail and left > 6:
                x = c.text(x + 2, y, cut(detail, left), MUTED)
                left = 4 + name_w - x - 2
            if j["n"] > 1 and left > 5 and wide:
                c.text(x + 2, y, f"×{j['n']}", mix(FAINT, MUTED, .6))
            if wide:
                c.chip(x_kind, y, "GPU job" if on and kind in ("Script", "App", "Tool") else kind, HUE["GPU"] if on else tone)
            own = cut(owner(j), 10)
            c.text(x_who, y, own, INK if own == "you" else MUTED if own in ("system", "container") else WARN)
            mp, vp = j["mem"] / s["mem"][1], j["gpu"] / vt
            if j["cpu"] >= .05:
                c.right(e_cpu, y, f"{j['cpu']:.1f}%", CRIT if j["cpu"] >= 85 else WARN if j["cpu"] >= 75 else INK if busy else MUTED, busy)
            else:
                c.right(e_cpu, y, "·", FAINT)
            c.right(e_ram, y, hsize(j["mem"]), INK if mp >= .02 else MUTED)
            if s["gpus"]:
                c.right(e_vram, y, hsize(j["gpu"]) if on else "·", INK if on else FAINT, on)
            if bw:  # meters only where there is something to compare
                for e, f, k in ((e_cpu, j["cpu"] / 100, "CPU"), (e_ram, mp, "RAM"), (e_vram, vp, "VRAM")):
                    if f >= .02 and (k != "VRAM" or s["gpus"]):
                        c.bar(e - 9 - bw, y, bw, max(f, .07), HUE[k])
            c.right(e_age, y, age(j["age"]), MUTED)
        if not jobs and room:
            c.text(4, 3, "No jobs to show", MUTED)
        return c

    def clicked(self, lines, x, y):
        """The key that a click at this place stands for"""
        if not self.pet_at and not 0 <= y < len(lines):
            return ""
        text = re.sub(r"\x1b\[[0-9;]*m", "", lines[y]) if y < len(lines) else ""
        for m in re.finditer(r"\b([cmgtupq]) (CPU|RAM|VRAM|time|mine|all|panel|quit)\b", text):
            if m.start() <= x < m.end():
                return m[1]
        if self.pet_at:
            x0, y0, w, h = self.pet_at
            if x0 <= x < x0 + w and y0 <= y < y0 + h:
                key = next((m[0] for m in re.finditer(r"(?<= )[abilh](?= )", text) if m.start() in (x, x - 1, x + 1) and m.start() >= x0), "") if y == y0 + 1 else ""
                return key or " "
        return ""

    PANELS = ("auto", "memory", "queue", "off")

    def next_panel(self):
        """The following choice that really shows something else"""
        at = self.PANELS.index(self.panel) if self.panel in self.PANELS else 0
        old, choices = self.now and self.now[1], [self.PANELS[(at + i) % 4] for i in (1, 2, 3)]
        for self.panel in choices:
            if not self.now or [n for n, _ in self.panels(*self.now[0])] != old:
                return self.panel
        self.panel = choices[0]
        return self.panel

    def page(self, W, H, title, rows):
        """A single card in the middle of the window"""
        w, h = min(W, 56), min(H, len(rows) + 5)
        c = card(w, h, GOOD)
        heading(c, title, GOOD)
        for i, (a, b) in enumerate(rows[:max(0, h - 4)]):
            c.text(4, 3 + i, a, INK, True)
            c.text(4 + (14 if a else 0), 3 + i, cut(b, w - (20 if a else 6)), SOFT)
        out, left, bg = [], (W - w) // 2, sgr(48, PAGE_BG)
        out = [bg + " " * W] * ((H - h) // 2) + [bg + " " * left + l + bg + " " * (W - w - left) for l in c.lines()]
        return [l + RST for l in out + [bg + " " * W] * (H - len(out))]

    def panels(self, s, h):
        """[(card, height)] for the column beside the job list"""
        many, q = len(s["gpus"]) > 1, s.get("queue")
        if self.panel == "off":
            return []
        want = ["queue"] if q and self.panel != "memory" else []
        if self.panel != "queue" or not q:
            want.append("memory")
        if self.panel == "auto" and q and not q["running"] and not q["waiting"]:
            want.reverse()  # an empty queue is not worth the best place
        if self.panel == "auto" and many:
            want.insert(0, "cardlist")
        lines = len(q["running"]) + len(q["waiting"]) if q else 0
        need = dict(cardlist=min(len(s["gpus"]) + 3, h), queue=max(6, min(lines + 4, h // 2 + 1)) if lines else 4, memory=8)
        out = []
        for w in want:
            if not out or need[w] <= h - sum(n for _, n in out):
                out.append((w, min(need[w], h)))
        spare, grow = h - sum(n for _, n in out), max(range(len(out)), key=lambda i: (out[i][0] == "memory", i))
        out[grow] = (out[grow][0], out[grow][1] + spare)
        return out

    def frame(self, s, W, H, sort="c", mine=False, t=None):
        """Exactly H lines of W-1 columns (the last column stays free: no auto-wrap)."""
        if H < 1:  # some serial consoles report 0 x 0
            return []
        W, t = max(1, W - 1), time.monotonic() if t is None else t
        self.animated, self.pet_at, self.picture = False, None, None
        if self.help:
            return self.page(W, H, "Keys", (
                ("c  m  g  t", "sort by CPU, RAM, VRAM, time"), ("u", "only my jobs, or all jobs"), ("a", "next avatar"), ("b", "next background"),
                ("i", "add your own picture: link or path"), ("l", "look at all, rename, delete"), ("space", "pet your companion"), ("h", "HD or pixel look"),
                ("< >  arrows", "turn it round"), ("p", "side panel: memory, queue, none"), ("q", "quit"),
                ("Ctrl-b  d", "leave it running (inside tmux)"), ("", ""), ("", "Press any key to go back.")))
        if W < 59 or H < 12:
            return self.page(W, H, "Window too small", (("", f"This one is {W + 1} x {H}."), ("", "60 x 12 is the least, 154 x 42 looks best.")))
        res = self.resources(s)
        L, gap = (2, 2) if W >= 100 else (1, 1)
        inner = W - L - (L - 1)
        # how much each section gets, by height: donut pixels, chart rows, rows inside the middle cards
        D, ch, mid = next(v for k, v in ((58, (22, 5, 5)), (46, (18, 3, 4)), (38, (18, 2, 3)), (30, (14, 1, 3)), (22, (10, 0, 0)), (0, (0, 0, 0))) if H >= k)
        if inner < 84:  # five small cards need some width; one line of figures says the same
            mid, D, ch = 0, min(D, 14), min(ch, 1)
        n = max(1, min(len(res), (inner + gap) // (14 + gap)))
        alerts = tuple((r[1], r[6]) for r in res if r[6] >= 85 and r[2] != "GPU")
        res = res[:n]

        def split(k):
            """k columns of nearly equal width that fill the grid exactly"""
            room = inner - gap * (k - 1)
            return [room * (i + 1) // k - room * i // k for i in range(k)]
        cols = split(n)
        D = min(D, (cols[0] - 4) // 2 * 2) if D else 0

        alerts += tuple((a, f * 100) for a, f, *_ in self.storage(s) if f >= .85)
        hist = dict(s["hist"])
        for k in ("gpu", "vram"):  # average over all GPUs
            each = [s["hist"][f"{k}{i}"] for i in range(len(s["gpus"])) if f"{k}{i}" in s["hist"]]
            hist[k] = [sum(v) / len(v) for v in zip(*each)]
        s = dict(s, alerts=alerts, hist=hist)
        page = sgr(48, PAGE_BG)
        out = [page + " " * W] * (H >= 48)
        out += self.header(s, W, t).lines()

        def row(cards):
            for parts in zip(*cards):
                out.append(page + " " * L + (page + " " * gap).join(parts) + page + " " * (L - 1))
        stamp = s["count"]
        if D >= 8:
            row([self.cached(r[0], (stamp, w, D, ch, round(r[3], 1)), lambda: self.gauge(r, w, D, ch, s))
                 for r, w in zip(res, cols)])
        if mid:
            g = split(5)
            ws = g
            io = [(ws[0], "Network", (("↓", "in"), ("↑", "out")), ("down", "up"), (HUE["CPU"], HUE["RAM"])),
                  (ws[1], "Disk I/O", (("R", "read"), ("W", "write")), ("rd", "wr"), (HUE["DISK"], HUE["VRAM"]))]
            cards = [self.cached(n_, (stamp, w, mid), lambda: self.flow(w, mid, n_, l, k, hu, s)) for w, n_, l, k, hu in io]
            cards.append(self.cached("thr", (stamp, ws[2], mid), lambda: self.threads(ws[2], mid, s)))
            cards.append(self.cached("sto", (stamp, ws[3], mid), lambda: self.meters(
                ws[3], mid, "Storage", HUE["DISK"], self.storage(s, len(self.storage(s)) < mid), 18, "used · free")))
            cards.append(self.cached("heat", (stamp, ws[4], mid), lambda: self.meters(
                ws[4], mid, "Heat & power", rgb("#f0935a"), self.heat(s), 11)))
            row(cards)
        elif D >= 8:
            c = Canvas(W, 1, PAGE_BG)
            h, x = s["hist"], 2
            q = s.get("queue")
            queue = [("queue", f"{len(q['running'])} running, {len(q['waiting'])} waiting")] if q else []
            for lab, val in (*queue, ("net ↓", hsize(h["down"][-1], "/s")), ("↑", hsize(h["up"][-1], "/s")), ("disk R", hsize(h["rd"][-1], "/s")),
                             ("W", hsize(h["wr"][-1], "/s")), *[(a, b) for a, _, _, b, _ in self.heat(s)[:2] + self.storage(s)[-1:]]):
                if x + len(lab) + len(val) + 1 < W:
                    x = c.text(c.text(x, 0, lab + " ", MUTED), 0, val, SOFT) + 2
            out += c.lines()
        rest = H - len(out)
        if rest >= 5:
            g = split(5)
            pet = g[4] if self.avatar and mid and inner >= 112 and rest >= 12 else 0
            panels = self.panels(s, rest) if mid and inner >= 140 and rest >= 15 else []
            if mid and inner >= 140 and rest >= 15:
                self.now = (s, rest), [n for n, _ in panels]
            info = g[3] if panels else 0
            jw = inner - (pet + gap if pet else 0) - (info + gap if info else 0)
            cards = [self.cached("jobs", (stamp, jw, rest, sort, mine), lambda: self.jobs(s, jw, rest, sort, mine))]
            if info:
                stack = []
                for name, ph in panels:
                    stack += self.cached(name, (stamp, info, ph), lambda: getattr(self, name)(info, ph, s))
                cards.append(stack)
            self.animated = bool(pet)
            if pet:
                self.pet_at = W - (L - 1) - pet, len(out), pet, rest
                cards.append(self.companion(pet, rest, s, t))
            row(cards)
        out += [page + " " * W] * (H - len(out))
        return [l + RST for l in out[:H]]
