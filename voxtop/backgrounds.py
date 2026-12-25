"""The place behind the avatar. In every one the small lights are the real CPU threads.

A place is a function(p) that paints p, a grid of square pixels (2 x 4 per cell): p.w, p.h, p.floor (the row where the
ground starts), p.night, p.light(i) (colour of CPU thread i, as many as you like) and p.dot(x, y, colour, size)."""
import base64, functools, json, math, os

from . import art, render
from .avatars import clean, keep, name_from
from .art import ArtError
from .draw import CARD_LOW, CRIT, HEAT, card, mix, ramp, rgb


@functools.lru_cache(20000)
def noise(*k):
    """The same 'random' number 0..1 for the same whole numbers, every time"""
    n = 0
    for v in k:
        n = (n * 7919 + v * 104729 + 12345) & 0xffffffff
        n = ((n ^ n >> 13) * 1274126177) & 0xffffffff
    return (n ^ n >> 16) / 0xffffffff


@functools.lru_cache(20000)
def smooth(x, y, seed=0):
    """Soft clouds of noise"""
    i, j = math.floor(x), math.floor(y)
    u, v = (f * f * (3 - 2 * f) for f in (x - i, y - j))
    a, b, c, d = (noise(i + p, j + q, seed) for q in (0, 1) for p in (0, 1))
    return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v


class Picture:
    def __init__(self, w, h, floor, cores, night):
        self.w, self.h, self.floor, self.cores, self.night = w, h, floor, cores or [0], night
        self.px = [[CARD_LOW] * w for _ in range(h)]

    def light(self, i, dark=(24, 30, 48)):
        v = self.cores[i % len(self.cores)]
        return CRIT if v >= 97 else mix(dark, ramp(HEAT, .30 + .70 * (v / 100) ** .6), .6 if self.night else 1)

    def each(self, f, top=0, end=None):
        """f(x, y, the colour now) -> new colour, or None to leave it"""
        for y in range(max(0, top), min(self.h, self.h if end is None else end)):
            row = self.px[y]
            for x in range(self.w):
                c = f(x, y, row[x])
                if c:
                    row[x] = c

    def sky(self, *stops):
        self.each(lambda x, y, c: ramp(stops, y / max(1, self.floor - 1)), 0, self.floor)

    def ground(self, *stops):
        self.each(lambda x, y, c: ramp(stops, (y - self.floor) / max(1, self.h - self.floor - 1)), self.floor)

    def dot(self, x, y, c, w=1, h=1):
        for j in range(y, y + h):
            for i in range(x, x + w):
                if 0 <= i < self.w and 0 <= j < self.h:
                    self.px[j][i] = c

    def disc(self, x0, y0, r, colour, glow=0.):
        """A round thing; colour(dx, dy) in -1..1, with a halo around it"""
        def f(x, y, c):
            dx, dy = (x + .5 - x0) / r, (y + .5 - y0) / r
            d = dx * dx + dy * dy
            return colour(dx, dy) if d < 1 else mix(c, colour(0, 0), glow * math.exp(1.5 - 1.5 * d)) if glow and d < 5 else None
        self.each(f, int(y0 - 2.3 * r), int(y0 + 2.3 * r) + 1)

    def scatter(self, n, top, bottom, seed):
        """n places spread evenly, leaving the middle to the avatar"""
        for i in range(n):
            x = (i * .618034 + noise(i, seed) * .12) % 1
            x = x * .36 if x < .5 else 1 - (1 - x) * .36  # left third or right third
            yield i, int(x * (self.w - 6)) + 3, int(top + (bottom - top) * noise(i, seed, 7))


def city(p):
    p.sky(rgb("#0e1230"), rgb("#2a1f52"), rgb("#6b3563"), rgb("#c4695a"))
    f, w = p.floor, p.w
    x = -2
    while x < w:  # far away, in the haze
        b = 5 + int(5 * noise(x, 1))
        p.dot(x, f - int(f * (.24 + .22 * noise(x, 2))), rgb("#4a2f5c"), b, f)
        x += b
    x, k = -1, 0
    while x < w:
        mid = abs(x + 5 - w / 2) / (w / 2)  # taller at the sides, so that the avatar stands in the light
        b = 9 + 2 * int(2 * noise(x, 3))
        top = f - int(f * (.14 + .62 * mid ** 1.3 * (.75 + .25 * noise(x, 4))))
        p.dot(x, top, rgb("#1a1730"), b, f - top)
        p.dot(x, top, rgb("#3a2c50"), b, 1)
        for y in range(top + 3, f - 2, 4):
            for i in range(x + 2, x + b - 2, 3):
                if noise(i, y, 5) < .62:
                    p.dot(i, y, p.light(k, rgb("#2b2742")), 2, 2)
                    k += 1
        x += b + 1
    p.ground(rgb("#3b2a48"), rgb("#17142a"), rgb("#10101d"))
    p.each(lambda x, y, c: mix(c, p.px[max(0, 2 * p.floor - y)][x], .28 * (1 - (y - p.floor) / (p.h - p.floor))), p.floor)  # wet roof


def space(p):
    def sky(x, y, c):
        n = smooth(x / 13, y / 11, 1) * .6 + smooth(x / 6, y / 5, 2) * .4
        return mix(mix(rgb("#070a1c"), rgb("#4b2a86"), max(0, n - .42) * 1.5), rgb("#1f7fa8"), max(0, smooth(x / 17, y / 14, 3) - .6) * 1.3)
    p.each(sky, 0, p.floor)
    for i in range(p.w * p.floor // 60):
        p.dot(int(noise(i, 11) * p.w), int(noise(i, 12) * p.floor), mix((60, 70, 110), (190, 200, 230), noise(i, 13) ** 2))
    r = p.w * .17

    def planet(dx, dy):
        band = .5 + .5 * math.sin(9 * dy + 2 * dx + 2 * smooth(3 * dx + 9, 3 * dy + 9, 4))
        lit = max(.12, min(1, .62 - .55 * dx - .45 * dy))
        return tuple(int(v * lit) for v in mix(rgb("#ffb36b"), rgb("#d9577a"), band))
    x0, y0 = p.w * .83, p.floor * .30
    p.disc(x0, y0, r, planet, .10)
    p.each(lambda x, y, c: mix(c, rgb("#f3d9b0"), .75) if 1.35 < math.hypot((x - x0) / r, ((y - y0) - (x - x0) * .25) / (r * .30)) < 1.75
           and (y > y0 + (x - x0) * .25 or math.hypot(x - x0, y - y0) > r) else None, 0, p.floor)
    for i, x, y in p.scatter(max(32, len(p.cores)), 8, p.floor - 5, 21):
        c = p.light(i)
        p.dot(x, y, c, 2, 2)
    p.ground(rgb("#8a86a8"), rgb("#4d4a68"), rgb("#23223a"))
    for i in range(9):  # craters
        x, y, a = int(noise(i, 31) * p.w), p.floor + 2 + int(noise(i, 32) * (p.h - p.floor - 3)), 2 + int(4 * noise(i, 33))
        p.dot(x, y, mix(p.px[min(p.h - 1, y)][min(p.w - 1, x)], (20, 18, 40), .45), 2 * a, 1)
        p.dot(x + 1, y + 1, mix(p.px[min(p.h - 1, y)][min(p.w - 1, x)], (230, 225, 250), .18), 2 * a - 2, 1)


def pine(p, x, base, tall, c):
    for k in range(tall):
        f = k / tall
        half = int((.10 + .34 * (f * 3 % 1) * .55 + .30 * f) * tall * .62)
        p.dot(x - half, base - tall + k, mix(c, rgb("#9fe0b0"), .16 * (1 - f)), half + 1, 1)
        p.dot(x + 1, base - tall + k, c, half, 1)


def forest(p):
    p.sky(rgb("#0d2230"), rgb("#1b4a4c"), rgb("#4d8a66"), rgb("#c9d98a"))
    p.disc(p.w * .5, p.floor * .42, p.w * .15, lambda dx, dy: rgb("#f6f2c4"), .30)
    for row, (c, size, step) in enumerate((("#2f6b58", .42, 7), ("#1c4a42", .60, 10), ("#0f2f2e", .86, 15))):
        for i in range(-1, p.w // step + 2):
            x = int(i * step + step * .6 * noise(i, row, 41))
            side = abs(x - p.w / 2) / (p.w / 2)
            pine(p, x, p.floor + row, int(p.floor * size * (.45 + .55 * min(1, side * 1.15)) * (.8 + .2 * noise(i, row, 42))), rgb(c))
    p.ground(rgb("#2f6a42"), rgb("#1b4030"), rgb("#10261f"))
    for i in range(p.w):  # grass
        p.dot(i, p.floor - int(3 * noise(i, 43)), mix(rgb("#2f6a42"), rgb("#7fbf6a"), .5 * noise(i, 44)), 1, 3)
    for i, x, y in p.scatter(max(32, len(p.cores)), p.floor * .35, p.floor + 3, 45):
        c = p.light(i, rgb("#17382f"))
        if c != CRIT:
            c = mix(c, rgb("#fff27a"), .62)  # fireflies
        p.disc(x + .5, y + .5, 1.5, lambda dx, dy: c, .10)
        p.dot(x, y, c)


def ocean(p):
    p.sky(rgb("#2aa5c4"), rgb("#12719c"), rgb("#0b4a78"), rgb("#0a3158"))

    def rays(x, y, c):
        a = (x - p.w * .5) / (y + p.h * .55)
        return mix(c, rgb("#b8f4ff"), .30 * max(0, math.sin(a * 21 + 1) * math.sin(a * 9 + 2)) * (1 - y / p.floor))
    p.each(rays, 0, p.floor)
    p.ground(rgb("#c9b98a"), rgb("#7d8a78"), rgb("#33566a"))
    p.each(lambda x, y, c: mix(c, rgb("#fff3c4"), .22) if math.sin(x * .5 + 2.2 * math.sin(y * .7)) > .8 else None, p.floor)
    for i in range(12):  # weed and coral at the sides
        s = noise(i, 51)
        x = int((i % 2) * p.w * .74 + s * p.w * .26)
        tall, c = int(p.floor * (.16 + .34 * noise(i, 52))), rgb(("#1f8a6a", "#e8637a", "#2fae7a", "#f09a5a")[i % 4])
        for k in range(tall if i % 4 in (0, 2) else tall // 3):
            sway = int(round(1.6 * math.sin(k * .35 + i)))
            p.dot(x + sway, p.floor + 1 - k, mix(c, rgb("#0b3a60"), .45 - .4 * k / tall), 2 if i % 4 in (0, 2) else 4 - k % 3, 1)
    for i, x, y in p.scatter(max(32, len(p.cores)), 9, p.floor - 4, 53):
        c = p.light(i, rgb("#0f4a70"))
        p.disc(x + 1, y + 1, 1.5, lambda dx, dy: c, .22)  # glowing plankton


def snow(p):
    p.sky(rgb("#0f1a3a"), rgb("#1f3b68"), rgb("#4f7fa8"), rgb("#c3d6e4"))
    p.each(lambda x, y, c: mix(c, rgb("#5ff0b8"), .55 * max(0, 1 - abs(y - p.floor * (.20 + .08 * math.sin(x * .13) + .04 * math.sin(x * .31))) / (p.floor * .13))
                               * (.55 + .45 * math.sin(x * .9))), 0, p.floor)  # northern lights
    for seed, base, high, c in ((61, 1.0, .52, "#6f93b5"), (62, 1.0, .34, "#486a90")):
        def top(x):
            return p.floor * base - p.floor * high * (.35 + .65 * abs(math.sin(x * .055 + seed))) - 3 * smooth(x / 3, 1, seed)
        p.each(lambda x, y, k: None if y < top(x) else rgb("#eef5fb") if y < top(x) + p.floor * .10 + 3 * math.sin(x * 1.3) else rgb(c), 0, p.floor)
    p.ground(rgb("#f2f7fc"), rgb("#b9cde0"), rgb("#6f8cab"))
    k, a = 0, max(10, p.w // 4)
    for side in (0, 1):  # two cabins
        x = 1 if side == 0 else p.w - a - 1
        wall = max(8, int(p.floor * .30))
        p.dot(x, p.floor - wall, rgb("#5b3a2c"), a, wall + 1)
        for r in range(a // 2 + 1):
            p.dot(x + r - 1, p.floor - wall - r - 1, rgb("#f4f8fc") if r < a // 2 else rgb("#d5e2ee"), a - 2 * r + 2, 1)
        for y in range(p.floor - wall + 2, p.floor - 2, 4):
            for i in range(x + 2, x + a - 2, 3):
                p.dot(i, y, p.light(k, rgb("#3a2820")), 2, 2)
                k += 1
    for i in range(p.w * p.h // 90):  # snowflakes
        p.dot(int(noise(i, 63) * p.w), int(noise(i, 64) * p.floor), rgb("#dfeaf5"))


PLACES = dict(city=city, space=space, forest=forest, ocean=ocean, snow=snow)


def paint(name, w, h, floor, cores, state, hue):
    """A card of w x h cells with the place on it. floor is a row of cells."""
    c, night = card(w, h), state == "sleep"
    p = Picture(2 * w - 4, 4 * h - 8, max(4, 4 * floor - 4), cores, night)
    if name in PLACES:
        PLACES[name](p)
    else:
        photo(p, name)

    def grade(x, y, k):
        if night:
            k = mix(k, (16, 20, 46), .45)
        if state == "hot":
            k = mix(k, hue, .24)
        # dark at the top, where the name is, and towards the edges
        edge = min(1, ((x - p.w / 2) / (p.w * .62)) ** 4 + max(0, (y - p.floor) / (p.h - p.floor + 1)) * .35)
        return mix(k, CARD_LOW, max(.55 - y / 14 if y < 8 else 0, .55 * edge))
    p.each(grade)
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            a, b = 2 * x - 2, 4 * y - 4
            ch, ink, paper = render.cell([p.px[b + j][a + i] for j in range(4) for i in (0, 1)], CARD_LOW)
            c.c[y][x] = (ch, ink, paper, False)
    return c


# ---------------------------------------------------------------- your own pictures
def folder():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "voxtop", "backgrounds")


def path_of(name):
    if not isinstance(name, str) or not name or clean(name) != name:
        raise ArtError(f"no such background: {name}")
    return os.path.join(folder(), name + ".json")


def builtin(name):
    return name == "room" or name in PLACES


def names():
    try:
        mine = sorted(f[:-5] for f in os.listdir(folder()) if f.endswith(".json") and clean(f[:-5]) == f[:-5])
    except OSError:
        mine = []
    return ["room", *PLACES, *(n for n in mine if n != "room" and n not in PLACES)]


@functools.lru_cache(2)
def stored(name, stamp):
    with open(path_of(name)) as f:
        d = json.loads(f.read(1 << 20))
    w, h, raw = int(d["w"]), int(d["h"]), base64.b64decode(d["rgb"])
    if not (0 < w <= 256 and 0 < h <= 256 and len(raw) == 3 * w * h):
        raise ValueError
    return w, h, raw


def photo(p, name):
    """Your picture, cropped to fill the card; the threads are a row of lamps on the ground."""
    try:
        w, h, raw = stored(name, os.stat(path_of(name)).st_mtime_ns)
    except (ArtError, OSError, ValueError, KeyError, TypeError):
        return space(p)
    k = max(p.w / w, p.h / h)
    left, top = (w - p.w / k) / 2, (h - p.h / k) / 2

    def at(x, y, c):
        # average of the picture under this pixel
        x0, y0 = left + x / k, top + y / k
        xs = range(max(0, int(x0)), min(w, max(int(x0) + 1, int(x0 + 1 / k))))
        ys = range(max(0, int(y0)), min(h, max(int(y0) + 1, int(y0 + 1 / k))))
        s = [raw[3 * (j * w + i):3 * (j * w + i) + 3] for j in ys for i in xs]
        return mix(tuple(sum(v[q] for v in s) // len(s) for q in range(3)), CARD_LOW, .18) if s else c
    p.each(at)
    for i in range(p.w // 4):
        p.dot(4 * i + 1, p.floor, p.light(i), 2, 2)


def add(src, name=None):
    """Keep a picture (link or file) as a background. -> name"""
    if name is not None:
        given, name = name, clean(name)
        if not name:
            raise ArtError(f"use letters and digits for the name, not {given!r}")
        if name == "room" or name in PLACES:
            raise ArtError(f"{name} is a built-in background; choose another name")
    w, h, raw = art.load_picture(src)
    if name is None:
        name = base = name_from(src)
        n, taken = 2, names()
        while name in taken:
            name, n = f"{base[:20].strip('-')}-{n}", n + 1
    keep(path_of(name), json.dumps(dict(w=w, h=h, rgb=base64.b64encode(raw).decode())), "background")
    return name


def remove(name):
    if name == "room" or name in PLACES:
        raise ArtError(f"{name} is built in and cannot be removed")
    try:
        os.unlink(path_of(name))
    except FileNotFoundError:
        raise ArtError(f"no such background: {name}")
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
        raise ArtError(f"there is already a background called {new}")
    try:
        os.rename(path_of(old), path_of(new))
    except FileNotFoundError:
        raise ArtError(f"no such background: {old}")
    except OSError as e:
        raise ArtError(f"could not rename {old} ({e.strerror})")
    return new
