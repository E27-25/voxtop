"""The avatar on the dashboard: a store for converted art, and an animated figure drawn into terminal cells."""
import functools, json, math, os, re, tempfile, urllib.parse
from collections import OrderedDict

from . import art, hd, models, render
from .art import ArtError

GLOWS = {"sleep": (74, 92, 150), "calm": (90, 230, 255), "work": (120, 255, 170), "hot": (255, 104, 70)}
TINTS = {"sleep": (24, 30, 64, .28), "hot": (255, 62, 30, .26)}
BOB = {"sleep": 5.5, "calm": 3.2, "work": .9, "hot": .7}  # seconds for one breath or bounce
SWAY, TURN, TURN_EVERY = 8., 3., 45.                      # seconds
TRICKS, TRICK = ("hop", "spin", "dance"), 2.6             # when petted; seconds
CACHED_CELLS = 60000                                      # all avatars together: some 190 frames of 26 x 12 cells


# ---------------------------------------------------------------- store
def folder():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "voxtop", "avatars")


def clean(text):
    """A short, safe file name: a-z, 0-9 and single dashes."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:24].strip("-")


def path_of(name):
    if not isinstance(name, str) or not name or clean(name) != name:  # so a name can never point outside the folder
        raise ArtError(f"no such avatar: {name}")
    return os.path.join(folder(), name + ".json")


def custom():
    try:
        found = [f[:-5] for f in os.listdir(folder()) if f.endswith(".json")]
    except OSError:
        return []
    return sorted(n for n in found if n and clean(n) == n and n not in models.BUILTIN)


def builtin(name):
    return name in models.BUILTIN


def names():
    return list(models.BUILTIN) + custom()


def name_from(src):
    """dragon from https://example.org/art/Dragon.png?size=2"""
    p = urllib.parse.urlsplit(src) if art.is_link(src) else None
    parts = [clean(re.sub(r"\.\w{1,5}$", "", q)) for q in urllib.parse.unquote(p.path if p else os.path.abspath(src)).split("/")]
    dull = {"", "image", "img", "download", "file", "raw", "original", "index", "model", "scene", "avatar"}
    good = [q for q in reversed(parts) if q not in dull]
    return good[0] if good else p and clean(p.hostname or "") or "art"


def keep(path, text, what):
    """Write a file so that readers see the old one or the new one, never half of it."""
    tmp = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".new-")
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError as e:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        raise ArtError(f"could not save the {what} ({e.strerror})")


def add(src, name=None):
    """Convert a link or file and keep it. A name you give replaces your avatar of that name. -> name"""
    if name is not None:
        given, name = name, clean(name)
        if not name:
            raise ArtError(f"use letters and digits for the name, not {given!r}")
        if name in models.BUILTIN:
            raise ArtError(f"{name} is a built-in avatar; choose another name")
    clip = art.load(src)
    if name is None:
        name = base = name_from(src)
        n, taken = 2, names()
        while name in taken:
            name, n = f"{base[:20].strip('-')}-{n}", n + 1
    keep(path_of(name), json.dumps(art.pack(clip), separators=(",", ":")), "avatar")
    return name


def remove(name):
    if name in models.BUILTIN:
        raise ArtError(f"{name} is built in and cannot be removed")
    try:
        os.unlink(path_of(name))
    except FileNotFoundError:
        raise ArtError(f"no such avatar: {name}")
    except OSError as e:
        raise ArtError(f"could not remove {name} ({e.strerror})")


def rename(old, new):
    """-> the new name, made safe for a file"""
    given, new = new, clean(new)
    if builtin(old):
        raise ArtError(f"{old} is built in and keeps its name")
    if not new:
        raise ArtError(f"use the letters a-z and digits for the name, not {given!r}")
    if new == old:
        return new
    if new in names():
        raise ArtError(f"there is already an avatar called {new}")
    try:
        os.rename(path_of(old), path_of(new))
    except FileNotFoundError:
        raise ArtError(f"no such avatar: {old}")
    except OSError as e:
        raise ArtError(f"could not rename {old} ({e.strerror})")
    return new


# ---------------------------------------------------------------- figures
@functools.lru_cache(4)
def figure(name, stamp):
    """(frames, seconds, bounds). The stamp makes a replaced file count as new."""
    if name in models.BUILTIN:
        clip = art.Clip([models.BUILTIN[name]().mesh()])
    else:
        with open(path_of(name)) as f:
            text = f.read(art.MAX_PACKED + 1)
        if len(text) > art.MAX_PACKED:
            raise ArtError("the stored avatar is too large")
        clip = art.unpack(json.loads(text))
    return clip, clip.seconds, render.bounds(clip)


def wave(t, period):
    return math.sin(2 * math.pi * t / period)


class Avatar:
    """An animated figure. If the wanted one is missing or broken this is "bit", and .name says so."""
    frames_drawn = OrderedDict()  # finished pictures of all avatars, least recently used first

    def __init__(self, name="bit"):
        self.name, stamp = name, None
        try:
            if name not in models.BUILTIN:
                s = os.stat(path_of(name))
                stamp = s.st_mtime_ns, s.st_size, s.st_ino, folder()
            self.clip, self.seconds, self.box = figure(name, stamp)
        except (ArtError, OSError, ValueError, TypeError, ArithmeticError, RecursionError):
            self.name, stamp = "bit", None
            self.clip, self.seconds, self.box = figure("bit", None)
        self.sheet = hd.bundled(self.name) if self.name in models.BUILTIN else self.clip.hd
        self.hd, self.shown = False, None  # draw the real picture? then: (x, y, columns, rows), mood and pose
        self.key = self.name, stamp
        self.turned, self.trick, self.petted = 0, None, 0  # by the arrow keys; (which, since when); how often
        self.has_eyes = any(mat in (models.EYE_TOP, models.EYE_LOW) for f in self.clip for _, _, mat, _ in f)

    def pet(self, t):
        """It is petted: a little show of a few seconds"""
        self.trick = TRICKS[self.petted % len(TRICKS)], t
        self.petted += 1

    def happy(self, t):
        """How far the little show is, 0 to 1, or None"""
        k = (t - self.trick[1]) / TRICK if self.trick else 1
        return k if 0 <= k < 1 else None

    def pose(self, t, mood):
        """Everything that changes the picture, in steps coarse enough to come round again."""
        k = self.happy(t)
        if k is not None:
            yaw, lift, shift = 0, round(3 * abs(math.sin(4 * math.pi * k))), 0
            if self.trick[0] == "spin":
                yaw = round(48 * k * k * (3 - 2 * k)) % 24 * math.pi / 12
            elif self.trick[0] == "dance":
                yaw, shift = round(5 * wave(k, 1 / 3)) * .12, round(3 * wave(k, 1 / 3))
            frame = int(t / self.seconds * len(self.clip)) % len(self.clip) if len(self.clip) > 1 and self.seconds > 0 else 0
            return round(yaw + self.turned * math.pi / 6, 3), lift, shift, self.has_eyes and int(k * 12) % 4 == 3, frame, -1
        asleep = mood == "sleep"
        yaw = round((3 if asleep else 6) * wave(t, 2 * SWAY if asleep else SWAY)) * .08
        spin = t % TURN_EVERY - (TURN_EVERY - TURN)
        if spin > 0 and not asleep:  # a full turn now and then, starting and ending softly
            f = spin / TURN
            yaw += round(24 * f * f * (3 - 2 * f)) % 24 * math.pi / 12
        hop = wave(t, BOB[mood])
        lift = round(1 + hop) if mood in ("sleep", "calm") else round(2 * abs(hop))
        shiver = (0, 1, 0, -1)[int(t * 8) % 4] * .5 if mood == "hot" else 0
        blink = self.has_eyes and (asleep or t % 4.7 < .2 or t % 14.1 < .6 and t % 14.1 > .38)
        frame = int(t / self.seconds * len(self.clip)) % len(self.clip) if len(self.clip) > 1 and self.seconds > 0 else 0
        snore = int(t / .75) % 6 if asleep else -1
        return round(yaw + self.turned * math.pi / 6, 3), lift, shiver, blink, frame, snore

    def draw(self, w, h, t, mood, paper):
        """h rows of w (glyph, ink, paper, bold). paper(x, y) is the colour behind cell x, y of this picture."""
        if w < 1 or h < 1:
            return []
        mood = mood if mood in GLOWS else "calm"
        if self.hd and self.sheet and w >= 8 and h >= 4:
            return self.leave_room(w, h, max(0., float(t)), mood, paper)
        self.shown = None
        card = tuple([tuple(paper(x, y)) for y in range(h) for x in range(w)])
        pose = self.pose(max(0., float(t)), mood)
        key, cache = (self.key, w, h, mood, pose, card), Avatar.frames_drawn
        rows = cache.pop(key, None)
        if rows is None:
            rows = self.paint(w, h, mood, pose, card)
            while cache and (len(cache) + 1) * w * h > CACHED_CELLS:
                cache.popitem(last=False)
        cache[key] = rows
        return [list(r) for r in rows]

    def leave_room(self, w, h, t, mood, paper):
        """HD: the cells stay empty, and .shown says which picture belongs over them"""
        rows = [[(" ", paper(x, y), paper(x, y), False) for x in range(w)] for y in range(h)]
        x0, y0, cols, tall = hd.fit(self.sheet, w, h - (h > 9))
        self.shown = (x0, y0 + (h > 9), cols, tall), mood, hd.pose(self.sheet, t, mood, self.happy(t), self.trick[0] if self.trick else "")
        for i in range(min(3, int(t / .75) % 6 + 1) if mood == "sleep" else 0):  # z z z above the head
            x, y = w // 2 + w // 4 + i * 2, y0 + 1 - i
            if 0 <= x < w and 0 <= y < h:
                rows[y][x] = ("zzZ"[i], (150, 168, 225), paper(x, y), True)
        return rows

    def paint(self, w, h, mood, pose, card):
        yaw, lift, shiver, blink, frame, snore = pose
        px = render.render(self.clip[frame], self.box, w, h, yaw, lift=lift, shift=shiver, blink=blink,
                           glow=GLOWS[mood], tint=TINTS.get(mood))
        shadow(px, render.ground(self.box, w, h), lift, card)
        same, rows = {}, []
        for y in range(h):
            row = []
            for x in range(w):
                ch, ink, back = render.cell(px[y][x], card[y * w + x])
                row.append((ch, same.setdefault(ink, ink), same.setdefault(back, back), False))
            rows.append(row)
        if snore >= 0:  # z z z rising beside the head
            for i in range(min(3, snore + 1)):
                x, y = w // 2 + w // 4 + i * 2, h // 2 - 2 - i - (snore > 3)
                if 0 <= x < w and 0 <= y < h and not any(px[y][x]):
                    back = card[y * w + x]
                    fade = (.75, .6, .45)[i]
                    rows[y][x] = ("zzZ"[i], tuple(int(b + (c - b) * fade) for b, c in zip(back, (170, 190, 255))), back, True)
        return rows


def shadow(px, ground, lift, card):
    """Darken the card in a soft ellipse on the floor; it shrinks as the figure rises."""
    cx, cy, rx, ry = ground
    h, w = len(px), len(px[0])
    rx, ry = rx * (1 - .06 * lift), ry * (1 - .06 * lift)
    for y in range(max(0, int(cy - ry) // 4), min(h, int(cy + ry) // 4 + 1)):
        for x in range(w):
            for i, c in enumerate(px[y][x]):
                if c is None:
                    d = ((2 * x + i % 2 + .5 - cx) / rx) ** 2 + ((4 * y + i // 2 + .5 - cy) / ry) ** 2
                    if d < 1:
                        px[y][x][i] = tuple(int(v * (.5 if d < .55 else .72)) for v in card[y * w + x])
