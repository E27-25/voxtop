"""Drawing kit: colours, a canvas of cells, cards, rings, numerals and charts."""
import functools, math, os, unicodedata

# Everything is drawn on small canvases of cells (glyph, ink, paper, bold). Round shapes are sampled
# at 8 x 16 points per cell; each cell gets the block glyph that fits best, and what the glyph cannot
# follow is blended into its two colours, so edges are several times finer than half-block pixels.
RST = "\x1b[0m"
rgb = lambda h: (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))


def mix(a, b, f):
    return (round(a[0] + (b[0] - a[0]) * f), round(a[1] + (b[1] - a[1]) * f), round(a[2] + (b[2] - a[2]) * f))


PAGE_BG, CARD, CARD_LOW = rgb("#080a10"), rgb("#1c2233"), rgb("#11141d")
INK, SOFT, MUTED, FAINT = rgb("#eef1f6"), rgb("#b4bccb"), rgb("#7f899b"), rgb("#4a5365")
GOOD, WARN, CRIT = rgb("#35c26b"), rgb("#f5b53d"), rgb("#ff5d5d")
# one hue per resource, used everywhere; order checked for colour-blind separation on the card colour
HUE = {k: rgb(v) for k, v in dict(CPU="#3b8cff", RAM="#e561b5", GPU="#1fc98d", VRAM="#9a6bff", DISK="#22b8d6").items()}
TIP = {k: mix(v, (255, 255, 255), .38) for k, v in HUE.items()}
# colours along each ring, from 12 o'clock to the tip
GRAD = {k: [rgb(x) for x in v.split()] for k, v in dict(
    CPU="#5b5bf6 #3b8cff #45d4ff", RAM="#a44df0 #e561b5 #ff9ac0", GPU="#0fa3a3 #1fc98d #a5f07a",
    VRAM="#5a5cf0 #9a6bff #e58bff", DISK="#2f7df0 #22b8d6 #6ff0d8", HOT="#c81e5b #ff4d5e #ff9d6b").items()}
KIND = {k: rgb(v) for k, v in {"AI": "#b08cff", "Database": "#4f9cf5", "Web": "#2fc4c9", "Worker": "#ee7fc0", "Script": "#4ade9a",
                               "Tool": "#93a1b8", "Editor": "#7a86ff", "System": "#6b7890", "App": "#b9cf62"}.items()}
HEAT = [rgb(x) for x in "#252d42 #2559b0 #2f8fe8 #59c8ff #c4f1ff".split()]


def ramp(stops, f):
    f = max(0., min(1., f)) * (len(stops) - 1)
    i = min(int(f), len(stops) - 2)
    return mix(stops[i], stops[i + 1], f - i)


def hsize(b, tail=""):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1000 or unit == "TB":
            return f"{b:.0f} {unit}{tail}" if unit in ("B", "KB", "MB") or b >= 100 else f"{b:.1f} {unit}{tail}"
        b /= 1024


@functools.lru_cache(None)
def wide(ch):
    return unicodedata.east_asian_width(ch) in "WF"


def cut(s, w):
    return s if len(s) <= w else s[:max(0, w - 1)] + "…" if w > 0 else ""


def span(s):
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min"


def days(s):
    return f"{s / 86400:.0f} days" if s >= 172800 else f"{s / 3600:.0f} h" if s >= 7200 else f"{s / 60:.0f} min"


FULL_COLOUR = True  # False: nearest of the 256 standard colours
CODES = {}


def sgr(layer, c):
    """Escape code for a colour as ink (38) or paper (48)"""
    key = layer, c
    if key not in CODES:
        if len(CODES) > 20000:
            CODES.clear()
        if FULL_COLOUR:
            CODES[key] = "\x1b[%d;2;%d;%d;%dm" % (layer, *c)
        else:
            cube = [min(range(6), key=lambda i: abs((0, 95, 135, 175, 215, 255)[i] - v)) for v in c]
            grey = max(0, min(23, round((sum(c) / 3 - 8) / 10)))
            away = lambda q: sum((a - b) ** 2 for a, b in zip(c, q))
            use_grey = away((8 + 10 * grey,) * 3) < away([(0, 95, 135, 175, 215, 255)[i] for i in cube])
            CODES[key] = "\x1b[%d;5;%dm" % (layer, 232 + grey if use_grey else 16 + 36 * cube[0] + 6 * cube[1] + cube[2])
    return CODES[key]


class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h, self.bg = w, h, bg
        self.c = [[(" ", bg, bg, False)] * w for _ in range(h)]

    def text(self, x, y, s, ink=INK, bold=False, bg=None):
        """Write s at column x (clipped); returns the column after it."""
        if 0 <= y < self.h:
            row = self.c[y]
            if not s.isprintable():  # nothing may steer the terminal; NUL is the second half of a wide character
                s = "".join(ch if ch == "\0" or ch.isprintable() else " " for ch in s)
            for ch in s:
                if 0 <= x < self.w:
                    row[x] = (ch, ink, bg or row[x][2], bold)
                x += 1
        return x

    def paper(self, x, y):
        return self.c[y][x][2] if 0 <= y < self.h and 0 <= x < self.w else self.bg

    def right(self, x, y, s, ink=INK, bold=False, bg=None):
        """Write s so that it ends just before column x."""
        return self.text(x - len(s), y, s, ink, bold, bg)

    def bar(self, x, y, w, frac, hue, track=True):
        """Thin rounded meter with half-cell steps."""
        n = max(0, min(2 * w, round(frac * 2 * w)))
        if track:
            self.text(x, y, "━" * w, mix(self.paper(x, y), SOFT, .16))
        for i in range((n + 1) // 2):
            ink = mix(hue, (255, 255, 255), .30 * i / max(1, w - 1))
            self.text(x + i, y, "━" if 2 * i + 1 < n or n > 1 and track else "╸", ink)

    def chip(self, x, y, s, hue, bold=False, fill=.18):
        """Text on a soft pill; half blocks make its ends narrower than a full cell."""
        base = self.paper(x, y)
        pill = mix(base, hue, fill)
        self.text(x, y, "▐", pill)
        x = self.text(x + 1, y, s, mix(hue, (255, 255, 255), .35), bold, pill)
        return self.text(x, y, "▌", pill)

    def lines(self):
        out = []
        for row in self.c:
            s, ink, bg, bold = [], None, None, False
            for i, (ch, f, b, bo) in enumerate(row):
                if ch == "\0":
                    if i and row[i - 1][0] >= "\u1100" and wide(row[i - 1][0]):
                        continue
                    ch = " "
                elif ch >= "\u1100" and wide(ch) and (i + 1 == len(row) or row[i + 1][0] != "\0"):
                    ch = " "  # its other half was cut off
                if b != bg:
                    s.append(sgr(48, b)); bg = b
                if ch != " ":
                    if bo != bold:
                        s.append("\x1b[1m" if bo else "\x1b[22m"); bold = bo
                    if f != ink:
                        s.append(sgr(38, f)); ink = f
                s.append(ch)
            out.append("".join(s) + ("\x1b[22m" if bold else ""))
        return out


ones = getattr(int, "bit_count", None) or (lambda n: bin(n).count("1"))  # Python < 3.10


def shape(test):
    """8 x 16 sample points of a cell as a bit mask; test(x, y) with x in 0..8, y in 0..16"""
    return sum(1 << (y * 8 + x) for y in range(16) for x in range(8) if test(x + .5, y + .5))


FULL = (1 << 128) - 1
QUAD = [shape(lambda x, y: (x > 4) == a and (y > 8) == b) for b in (0, 1) for a in (0, 1)]
GLYPHS = [(" ", 0)] + [(ch, shape(lambda x, y: y > 16 - 2 * i)) for i, ch in enumerate("▁▂▃▄▅▆▇", 1)]
GLYPHS += [(ch, shape(lambda x, y: x < i)) for i, ch in enumerate("▏▎▍▌▋▊▉", 1)]
GLYPHS += [(ch, sum(q for i, q in enumerate(QUAD) if bits >> i & 1)) for ch, bits in
           (("▘", 1), ("▝", 2), ("▖", 4), ("▗", 8), ("▚", 9), ("▞", 6))]


def fit(a, b, ca, cb, bg):
    """Best cell for samples a in colour ca, samples b in colour cb, the rest in colour bg."""
    best = None
    na, nb = ones(a), ones(b)
    for ch, g in GLYPHS:
        n = ones(g)
        ga, gb = ones(a & g), ones(b & g)
        cost = 0
        for m, u, v in ((n, ga, gb), (128 - n, na - ga, nb - gb)):
            if m:
                cost += u + .09 * v - (u + .3 * v) ** 2 / m  # spread of brightness inside each part
        if best is None or cost < best[0] - 1e-9:
            best = (cost, ch, n, ga, gb)
    _, ch, n, ga, gb = best

    def blend(m, u, v):
        if m and u + v < .10 * m:  # drop specks, keep edges crisp
            u = v = 0
        elif u + v > .90 * m:
            u, v = u * m / (u + v), v * m / (u + v)
        return tuple(round((ca[i] * u + cb[i] * v + bg[i] * (m - u - v)) / m) for i in range(3)) if m else bg
    return ch, blend(n, ga, gb), blend(128 - n, na - ga, nb - gb), False


CORNERS = {}


def corner(bg, i, j):
    """Cell (i, j) of a rounded card; negative numbers count from the right / bottom edge."""
    if (bg, i, j) not in CORNERS:
        R, fx, fy = 13, i < 0, j < 0
        a, b = -1 - i if fx else i, -1 - j if fy else j

        def inside(x, y):
            X, Y = (8 - x if fx else x) + 8 * a, (16 - y if fy else y) + 16 * b - 8
            return Y >= 0 and (X >= R or Y >= R or (X - R) ** 2 + (Y - R) ** 2 <= R * R)
        CORNERS[bg, i, j] = fit(shape(inside), 0, bg, bg, PAGE_BG)
    return CORNERS[bg, i, j]


def card(w, h, hue=None, tint=None):
    """A rounded card lit from above: lighter at the top, with a breath of its own colour.
    Its first and last rows are half height, so gaps look the same in both directions."""
    c = Canvas(w, h, CARD_LOW)
    if not FULL_COLOUR:
        hue = tint = None
    papers = []
    for y in range(h):
        p = mix(CARD, CARD_LOW, min(1, y / max(1, min(h - 1, 16)))) if FULL_COLOUR else (38, 38, 38)
        if tint:
            p = mix(p, tint, .07)
        papers.append(mix(p, hue, .15 * max(0, 1 - y / 7) ** 1.4) if hue else p)
        c.c[y] = [(" ", p, papers[y], False)] * w
    c.c[0] = [("▄", papers[0], PAGE_BG, False)] * w
    c.c[-1] = [("▀", papers[-1], PAGE_BG, False)] * w
    for i in (0, 1, -1, -2) if w > 1 and h > 1 else ():
        for j in (0, 1, -1, -2):
            c.c[j][i] = corner(papers[j], i, j)
    return c


def heading(c, name, hue, detail="", ink=MUTED):
    c.text(2, 1, "●", mix(hue, (255, 255, 255), .15))
    x = c.text(4, 1, name, INK, True)
    if detail and x + 1 + len(detail) <= c.w - 2:
        c.right(c.w - 2, 1, detail, ink)
    return x


RING = {}


def ring(d):
    """Geometry of a donut d columns wide and d/2 rows high, in sample points (8 per column)."""
    if d not in RING:
        c = d * 4
        R, wide = c - .5, max(10, d * 1.05)
        cells = []
        for row in range(d // 2):
            for col in range(d):
                turns = {}
                for y in range(16):
                    for x in range(8):
                        dx, dy = col * 8 + x + .5 - c, row * 16 + y + .5 - c
                        if R - wide <= math.hypot(dx, dy) <= R:
                            turns[1 << (y * 8 + x)] = (math.atan2(dx, -dy) / (2 * math.pi) % 1, dx, dy)
                if turns:
                    a = [t[0] for t in turns.values()]
                    cells.append((col, row, sum(turns), turns, min(a), max(a), col * 8 + 4 - c, row * 16 + 8 - c))
        RING[d] = R - wide / 2, wide / 2, cells
    return RING[d]


def halo(c, x0, y0, d, hue, reach, power=.20):
    """Soft light around a ring; full strength beside the lit part (reach = 0..1 of the turn)."""
    if not FULL_COLOUR:
        return
    mid, half, _ = ring(d)
    for row in range(-1, d // 2 + 1):
        for col in range(-2, d + 2):
            y, x = y0 + row, x0 + col
            if not (1 < y < c.h - 1 and 1 <= x < c.w - 1):
                continue
            dx, dy = col * 8 + 4 - d * 4, row * 16 + 8 - d * 4
            a = math.atan2(dx, -dy) / (2 * math.pi) % 1
            far = max(0, min(a - reach, 1 - a)) if reach > .004 else 1
            g = power * math.exp(-((math.hypot(dx, dy) - mid) / (half * 1.9)) ** 2) * (.22 + .78 * math.exp(-(far / .05) ** 2))
            ch, f, b, bo = c.c[y][x]
            c.c[y][x] = (ch, f, mix(b, hue, g), bo)


def donut(c, x0, y0, d, pct, key):
    """Smooth ring: the lit arc is the usage, with round ends, a gradient along it and a soft glow."""
    mid, half, cells = ring(d)
    calm = key == "GPU"  # full use of a GPU is what it is for
    stops = GRAD["HOT" if pct >= 85 and not calm else key]
    f = max(0., min(1., pct / 100))
    ends = [(mid * math.sin(2 * math.pi * a), -mid * math.cos(2 * math.pi * a)) for a in (0, f)]
    halo(c, x0, y0, d, stops[1], f)
    for col, row, mask, turns, lo, hi, cx, cy in cells:
        lit = 0
        if f > .004:
            near = [e for e in ends if math.hypot(cx - e[0], cy - e[1]) < half + 9]
            if hi <= f:
                lit = mask
            elif near or lo <= f:
                for bit, (a, dx, dy) in turns.items():
                    if a <= f or any((dx - ex) ** 2 + (dy - ey) ** 2 <= half * half for ex, ey in near):
                        lit |= bit
        a = (lo + hi) / 2 if hi - lo < .5 else 0
        if a > f:  # inside a round end: take the colour of the nearer end
            a = f if a - f < 1 - a else 0
        ink = ramp(stops, a / max(f, .30))
        if 75 <= pct < 85 and not calm:  # the last part of the arc warms up to amber
            ink = mix(ink, WARN, max(0., min(1., (a - .52) / .18)))
        paper = c.c[y0 + row][x0 + col][2]
        c.c[y0 + row][x0 + col] = fit(lit, mask & ~lit, ink, mix(mix(paper, SOFT, .07), stops[1], .15), paper)


def shares(c, x0, y0, d, parts):
    """Pie of several parts: [(share 0..1, colour)], with a hairline between neighbours."""
    _, _, cells = ring(d)
    edges, a = [], 0
    for p, col in parts:
        edges.append((a, a + p, col))
        a += p
    slit = .006 if len(parts) > 1 else 0
    for col, row, mask, turns, *_ in cells:
        got = {}
        for bit, (t, _, _) in turns.items():
            for i, (lo, hi, _) in enumerate(edges):
                if lo + slit <= t < hi - slit:
                    got[i] = got.get(i, 0) | bit
                    break
        best = sorted(got, key=lambda i: -ones(got[i]))[:2]
        if best:
            m = [got[i] for i in best] + [0]
            inks = [edges[i][2] for i in best] * 2
            c.c[y0 + row][x0 + col] = fit(m[0], m[1], inks[0], inks[1], c.c[y0 + row][x0 + col][2])


# numerals 3 cells wide and 3 rows high, drawn on quarter-cell pixels
DIGITS = {k: v.split() for k, v in {
    "0": ".####. ##..## ##..## ##..## ##..## .####.", "1": "..##.. .###.. ..##.. ..##.. ..##.. .####.",
    "2": ".####. ##..## ....## ..###. .##... ######", "3": "#####. ....## ..###. ....## ....## #####.",
    "4": "##..## ##..## ##..## .##### ....## ....##", "5": "###### ##.... #####. ....## ##..## .####.",
    "6": ".####. ##.... #####. ##..## ##..## .####.", "7": "###### ....## ...##. ..##.. ..##.. ..##..",
    "8": ".####. ##..## .####. ##..## ##..## .####.", "9": ".####. ##..## ##..## .##### ....## .####."}.items()}
QUADS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"


def big(c, cx, y, n, ink, sub=SOFT, tight=False):
    """Three-row number centred on column cx, with a small % at its foot."""
    s = str(n)
    x = cx - (4 * len(s)) // 2
    for ch in s:
        g = DIGITS[ch]
        for row in range(3):
            for col in range(3):
                bits = sum(1 << i for i, (dy, dx) in enumerate(((0, 0), (0, 1), (1, 0), (1, 1))) if g[2 * row + dy][2 * col + dx] == "#")
                c.text(x + col, y + row, QUADS[bits], mix(ink, sub, .22 * row))
        x += 4
    if tight:  # no room beside the number
        c.text(cx - 1, y + 3, "%", sub)
    else:
        c.text(x, y + 2, "%", sub)


def nice(m, steps=(10, 25, 50, 100)):
    return next((s for s in steps if m * 1.4 <= s), steps[-1])


def buckets(vals, count, w):
    """The newest history averaged into at most w columns; bucket edges stay put as data scrolls."""
    vals, k = list(vals), 1
    while len(vals) > (w - 1) * k and k < 8:
        k *= 2
    out, first = {}, count - len(vals)
    for i, v in enumerate(vals):
        out.setdefault((first + i) // k, []).append(v)
    return [sum(v) / len(v) for v in out.values()][-w:]


BELOW = [[sum(1 << (y * 8 + x) for y in range(k, 16)) for k in range(17)] for x in range(8)]


def area(c, x, y, w, h, vals, top, hue):
    """Smooth area chart, newest at the right edge: bright line, fill fading downwards."""
    vals = list(vals)[-w:]
    off, full = w - len(vals), 16 * h
    for i in range(off):
        c.text(x + i, y + h - 1, "▁", mix(c.paper(x + i, y + h - 1), SOFT, .14))
    if not vals:
        return
    ys = [full - 3 - max(0, min(1, v / top)) * (full - 5) for v in vals]
    line = mix(hue, (255, 255, 255), .22)
    for i in range(len(vals)):
        pts = []
        for k in range(8):  # height at each sample column, eased between neighbouring values
            p = i + (k + .5) / 8 - .5
            a = max(0, min(len(ys) - 1, math.floor(p)))
            b, f = min(len(ys) - 1, a + 1), max(0, p - a)
            f = f * f * (3 - 2 * f)
            pts.append(ys[a] + (ys[b] - ys[a]) * f)
        for row in range(h):
            under = edge = 0
            for k, v in enumerate(pts):
                t = max(0, min(16, round(v) - 16 * row))
                u = max(0, min(16, round(v) + 3 - 16 * row))
                edge |= BELOW[k][t] & ~BELOW[k][u]
                under |= BELOW[k][u]
            if under or edge:
                paper = c.paper(x + off + i, y + row)
                c.c[y + row][x + off + i] = fit(edge, under, line, mix(paper, hue, .42 * (1 - .6 * row / h) if FULL_COLOUR else .5), paper)
