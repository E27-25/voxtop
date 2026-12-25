"""HD companions: the real picture instead of voxels, for terminals that can show pictures. No dependencies.

A sheet is one picture or a short loop: (w, h, 256 RGBA colours, frames of one byte per dot, seconds).
Moving it only shifts, repeats and drops rows or columns of bytes, which is quick even in plain Python."""
import base64, functools, math, os, pkgutil, re, struct, subprocess, sys, zlib
from collections import OrderedDict

SIDE, LOOP_SIDE = 512, 256    # longest side of a still and of an animation
EDGE, COLOURS = 4, 58         # colour numbers: 0 nothing, 1-3 shadow, then soft edges, then full colours
LOOPS = ("bao", "bit")        # built-in avatars that have an HD version
CELL = 2.1                    # a terminal cell is about this much taller than wide
CHUNK = 4096


class Sheet:
    def __init__(self, w, h, palette, frames, seconds=0., loop=False):
        self.w, self.h, self.palette, self.frames, self.seconds, self.loop = w, h, palette, frames, seconds, loop
        self.done = OrderedDict()

    def pack(self):
        return dict(w=self.w, h=self.h, seconds=round(self.seconds, 2), palette=base64.b64encode(self.palette).decode(),
                    frames=[base64.b64encode(zlib.compress(f, 9)).decode() for f in self.frames])


def unpack(d, loop=False):
    """The reverse of Sheet.pack(), or None: the file may have been damaged or edited."""
    try:
        w, h, palette = int(d["w"]), int(d["h"]), base64.b64decode(d["palette"])
        if not (0 < w <= 1024 and 0 < h <= 1024 and len(palette) == 1024 and 0 < len(d["frames"]) <= 64):
            return None
        frames = [zlib.decompressobj().decompress(base64.b64decode(f), w * h + 1) for f in d["frames"]]
        if any(len(f) != w * h for f in frames):
            return None
        return Sheet(w, h, palette, frames, min(600., max(0., float(d.get("seconds", 0)))), loop)
    except (LookupError, ValueError, TypeError, AttributeError, zlib.error):
        return None


@functools.lru_cache(4)
def bundled(name):
    """The HD version that comes with voxtop, or None"""
    if name not in LOOPS:
        return None
    import json
    try:
        return unpack(json.loads(zlib.decompress(pkgutil.get_data("voxtop", f"loops/{name}.z"))), True)
    except (OSError, ValueError, zlib.error, TypeError):
        return None


# ---------------------------------------------------------------- picture -> sheet
def smaller(w, h, px, alpha, k):
    """k x k dots become one, averaged; see-through dots do not colour their neighbours"""
    W, H, out, soft = w // k, h // k, bytearray(), bytearray()
    for y in range(H):
        for x in range(W):
            r = g = b = a = 0
            for j in range(y * k, y * k + k):
                for i in range(j * w + x * k, j * w + x * k + k):
                    v = alpha[i]
                    if v:
                        r += px[4 * i] * v; g += px[4 * i + 1] * v; b += px[4 * i + 2] * v; a += v
            out += bytes((r // a, g // a, b // a, 255)) if a else b"\0\0\0\0"
            soft.append(a // (k * k))
    return W, H, out, soft


def feather(w, h, alpha):
    """A hard outline gets soft: every dot at the rim becomes as solid as its surroundings"""
    out = bytearray(alpha)
    for y in range(h):
        row = alpha[y * w:(y + 1) * w]
        if not any(row):
            continue
        up, down = alpha[(y - 1) * w:y * w] if y else row, alpha[(y + 1) * w:(y + 2) * w] if y < h - 1 else row
        for x in range(w):
            if row[x]:
                a, b = max(0, x - 1), min(w, x + 2)
                s, n = sum(up[a:b]) + sum(row[a:b]) + sum(down[a:b]), 3 * (b - a)
                if s < 255 * n:
                    out[y * w + x] = min(row[x], int(s / n * 1.15))
    return out


def choose(counts, n):
    """At most n colours for {rgb: how often}: split the widest box at its middle (median cut). -> {rgb: index}, colours"""
    def spread(box):
        return max((max(c[i] for c, _ in box) - min(c[i] for c, _ in box), i) for i in range(3))
    boxes = [list(counts.items())] if counts else []
    sizes = [(spread(b)[0] * sum(k for _, k in b) ** .35, b) for b in boxes]
    while sizes and len(sizes) < n:
        sizes.sort(key=lambda s: s[0])
        size, box = sizes.pop()
        if not size:
            sizes.append((size, box))
            break
        axis = spread(box)[1]
        box.sort(key=lambda c: c[0][axis])
        half, seen, cut = sum(k for _, k in box) / 2, 0, 1
        for i, (_, k) in enumerate(box[:-1]):
            seen, cut = seen + k, i + 1
            if seen >= half:
                break
        for part in (box[:cut], box[cut:]):
            sizes.append((spread(part)[0] * sum(k for _, k in part) ** .35, part))
    index, colours = {}, []
    for i, (_, box) in enumerate(sizes):
        total = sum(k for _, k in box)
        colours.append(tuple(sum(c[j] * k for c, k in box) // total for j in range(3)))
        index.update((c, i) for c, _ in box)
    return index, colours


def make(frames, seconds, cutout):
    """[(w, h, RGBA)] -> Sheet. cutout: finds the figure, see art.cutout"""
    ready = []
    for w, h, px in frames:
        alpha, figure = cutout(w, h, px)
        k = -(-max(w, h) // (SIDE if len(frames) == 1 else LOOP_SIDE))
        if k > 1:
            w, h, px, alpha = smaller(w, h, px, alpha, k)
        if figure:
            alpha = feather(w, h, alpha)
        else:  # a photo: round corners
            r = max(2, min(w, h) // 14)
            for y in range(r):
                cut = r - int(math.sqrt(r * r - (r - y - .5) ** 2))
                for row in (y, h - 1 - y):
                    alpha[row * w:row * w + cut] = alpha[(row + 1) * w - cut:(row + 1) * w] = bytes(cut)
        ready.append((w, h, px, alpha))
    boxes = []
    for w, h, _, alpha in ready:
        ys = [y for y in range(h) if max(alpha[y * w:(y + 1) * w]) > 60]
        xs = [x for x in range(w) if max(alpha[x::w]) > 60]
        if ys and xs:
            boxes.append((xs[0], ys[0], xs[-1] + 1, ys[-1] + 1))
    if not boxes:
        return None
    x0, y0, x1, y1 = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
    W, H, solid, rim, cells = x1 - x0, y1 - y0, {}, {}, []
    for w, h, px, alpha in ready:
        dots = []
        for y in range(y0, y1):
            for i in range(y * w + x0, y * w + x1):
                a = alpha[i] if y < h and i < (y + 1) * w else 0
                if a < 24:
                    dots.append(None)
                    continue
                full = a > 232
                c = (px[4 * i] & 252, px[4 * i + 1] & 252, px[4 * i + 2] & 252)
                (solid if full else rim)[c] = (solid if full else rim).get(c, 0) + 1
                dots.append((c, -1 if full else min(2, (a - 24) // 70)))
        cells.append(dots)
    many, colours = choose(solid, 256 - COLOURS)
    few, edges = choose(rim, (COLOURS - EDGE) // 3)
    palette = bytearray(1024)
    palette[7], palette[11], palette[15] = 40, 80, 120  # the shadow: black, more and more solid
    for i, c in enumerate(edges):
        for level, a in enumerate((60, 128, 200)):
            palette[4 * (EDGE + 3 * i + level):4 * (EDGE + 3 * i + level) + 4] = bytes((*c, a))
    for i, c in enumerate(colours):
        palette[4 * (COLOURS + i):4 * (COLOURS + i) + 4] = bytes((*c, 255))
    number = {None: 0}
    number.update({(c, -1): COLOURS + i for c, i in many.items()})
    number.update({(c, level): EDGE + 3 * i + level for c, i in few.items() for level in range(3)})
    return Sheet(W, H, bytes(palette), [bytes(map(number.__getitem__, dots)) for dots in cells], seconds)


# ---------------------------------------------------------------- sheet -> moving picture
def png(w, rows, palette):
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rgb = b"".join([palette[i:i + 3] for i in range(0, 1024, 4)])
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">2I5B", w, len(rows), 8, 3, 0, 0, 0)) + part(b"PLTE", rgb) +
            part(b"tRNS", palette[3::4]) + part(b"IDAT", zlib.compress(b"\0" + b"\0".join(rows), 6)) + part(b"IEND", b""))


def tinted(palette, mood):
    """Night falls over a sleeper, and heat turns it red"""
    r, g, b, k = {"sleep": (16, 22, 58, .42), "hot": (255, 62, 30, .22)}.get(mood, (0, 0, 0, 0))
    if not k:
        return palette
    out = bytearray(palette)
    for i in range(16, 1024, 4):
        out[i:i + 3] = bytes((int(p + (q - p) * k) for p, q in zip(palette[i:i + 3], (r, g, b))))
    return bytes(out)


def canvas(sheet):
    """(width, height, dots at each side, dots above) of the moving picture"""
    side, top = (sheet.h // 40, sheet.h // 14) if sheet.loop else (sheet.h // 12, sheet.h // 9)
    return sheet.w + 2 * side, sheet.h + top + (0 if sheet.loop else sheet.h // 24), side, top


def pose(sheet, t, mood, happy=None, trick=""):
    """What the figure does now, in whole steps: (frame, lean, stretch, lift, shift, width in 1/16)"""
    wave = lambda period: math.sin(2 * math.pi * t / period)
    frame = int(t / sheet.seconds * len(sheet.frames)) % len(sheet.frames) if len(sheet.frames) > 1 and sheet.seconds > 0 else 0
    if happy is not None:
        lift = round(8 * abs(math.sin(4 * math.pi * happy)))
        wide = round(16 * math.cos(4 * math.pi * happy * happy * (3 - 2 * happy))) if trick == "spin" else 16
        lean = round(5 * math.sin(6 * math.pi * happy)) if trick == "dance" and not sheet.loop else 0
        return frame, lean, 0, lift, 0, wide or 1
    if mood == "sleep":
        return 9 if sheet.loop else 0, 0, round(2 * wave(5.5)), 0, 0, 16
    shift = (0, 1, 0, -1)[int(t * 8) % 4] if mood == "hot" else 0
    if sheet.loop:
        return frame, 0, 0, 0, shift, 16
    if mood == "calm":
        return frame, round(3 * wave(6.4)), round(2 * wave(3.2)), 0, shift, 16
    return frame, round(4 * wave(3.6)), round(2 * wave(.9)), round(3 * abs(wave(1.8))), shift, 16


def picture(sheet, mood, step):
    """The PNG for one pose"""
    key = mood if mood in ("sleep", "hot") else "", step
    if key in sheet.done:
        sheet.done.move_to_end(key)
        return sheet.done[key]
    frame, lean, stretch, lift, shift, wide = step
    w, h, dots = sheet.w, sheet.h, sheet.frames[frame % len(sheet.frames)]
    W, H, side, top = canvas(sheet)
    rows = [dots[y * w:(y + 1) * w] for y in range(h)]
    if wide != 16:  # turned away from us: narrower, and mirrored on its back
        n = max(2, w * abs(wide) // 16)
        pick = [min(w - 1, int((x + .5) * w / n)) for x in range(n)]
        pick, left = pick[::-1] if wide < 0 else pick, (w - n) // 2
        rows = [bytes(left) + bytes([r[i] for i in pick]) + bytes(w - n - left) for r in rows]
    tall = round(h * (1 + stretch * .006))
    up, ground, out = round(lift * top / 9), top + h, []
    for y in range(H):
        k = y - (ground - up - tall)
        if 0 <= k < tall:
            move = side + round(lean * .01 * (tall - k)) + shift * max(1, side // 8)
            move = max(0, min(2 * side, move))
            out.append(bytes(move) + rows[k * h // tall] + bytes(2 * side - move))
        else:
            out.append(bytes(W))
    if not sheet.loop:  # a soft shadow on the floor; the loops bring their own
        base = [x for r in rows[-max(1, h // 12):] for x in (len(r) - len(r.lstrip(b"\0")), len(r.rstrip(b"\0"))) if any(r)]
        a, b = (min(base), max(base)) if base else (0, w)
        cx, rx, ry = side + (a + b) / 2, max(4, (b - a) / 2 * (1.12 - .03 * lift)), h / 24
        for y in range(max(0, int(ground - ry)), H):
            row = bytearray(out[y])
            for x in range(max(0, int(cx - rx)), min(W, int(cx + rx) + 1)):
                if not row[x]:
                    d = ((x + .5 - cx) / rx) ** 2 + ((y + .5 - ground) / ry) ** 2
                    if d < 1:
                        row[x] = 3 if d < .45 else 2 if d < .75 else 1
            out[y] = bytes(row)
    sheet.done[key] = png(W, out, tinted(sheet.palette, mood))
    while len(sheet.done) > 96:
        sheet.done.popitem(last=False)
    return sheet.done[key]


def fit(sheet, w, h, cell=CELL):
    """(x, y, columns, rows) of the picture inside w x h cells: in the middle, standing at the bottom"""
    W, H, _, _ = canvas(sheet)
    across = W / H * cell  # columns for each row
    rows = max(1, min(h, int(w / across)))
    cols = max(1, min(w, round(rows * across)))
    return (w - cols) // 2, h - rows, cols, rows


# ---------------------------------------------------------------- the terminal
def split(line, x):
    """One line with colour codes, cut in two at column x"""
    n = i = 0
    while n < x and i < len(line):
        m = CODE.match(line, i)
        if m:
            i = m.end()
        else:
            i, n = i + 1, n + 1
    return line[:i], line[i:]
CODE = re.compile(r"\x1b\[[0-9;]*m")


class Screen:
    """Shows pictures with the kitty graphics protocol, also through tmux (3.3 or newer)"""

    def __init__(self, write):
        self.write, self.pane = write, os.environ.get("TMUX_PANE") if os.environ.get("TMUX") else None
        self.works, self.shown, self.turn = None, None, 0  # works: None means not known yet
        self.top = self.left = 0

    def wrap(self, s):
        return "\x1bPtmux;" + s.replace("\x1b", "\x1b\x1b") + "\x1b\\" if self.pane else s

    def tmux(self, *a):
        r = subprocess.run(["tmux", *a], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return r.stdout.decode("utf-8", "replace") if not r.returncode else ""

    def ask(self):
        """Can this terminal show pictures? The reply goes to answer()"""
        if self.pane:
            kinds = self.tmux("list-clients", "-t", self.pane, "-F", "#{client_termtype}").splitlines()
            self.tmux("set-option", "-p", "-t", self.pane, "allow-passthrough", "on")
            # real pictures stay behind when tmux writes over them, except in terminals built on xterm.js, such as VS Code
            if not kinds or not all(k.startswith("xterm.js") for k in kinds):
                self.works = False
                return
            self.locate()
        self.write(self.wrap("\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\"))
        sys.stdout.flush()

    def locate(self):
        """Where our pane is on the whole screen of tmux"""
        seen = self.tmux("display", "-p", "-t", self.pane, "#{pane_top} #{pane_left} #{status} #{status-position}").split() if self.pane else []
        if len(seen) == 4:
            self.top, self.left = int(seen[0]) + (seen[3] == "top" and seen[2] != "off"), int(seen[1])

    def answer(self, text):
        if text.startswith("Gi=31"):
            self.works = text.endswith(";OK")

    def show(self, data, x, y, rows):
        """Send the parts first and place the picture with one last command: tmux may move the cursor in between"""
        self.turn = 1 - self.turn
        d, out = base64.b64encode(data).decode(), []
        for i in range(0, len(d), CHUNK):
            out.append(f"\x1b_G{f'a=t,f=100,i={32 + self.turn},q=2,' if not i else ''}m={int(i + CHUNK < len(d))};{d[i:i + CHUNK]}\x1b\\")
        out.append(f"\x1b7\x1b[{self.top + y + 1};{self.left + x + 1}H\x1b_Ga=p,i={32 + self.turn},p=1,r={rows},C=1,q=2\x1b\\\x1b8" +
                   ("" if self.pane or self.shown is None else f"\x1b_Ga=d,d=i,i={33 - self.turn},q=2\x1b\\"))
        self.write("".join(map(self.wrap, out)))
        self.shown = x, y, rows

    def clear(self):
        if self.shown:
            self.write(self.wrap("\x1b_Ga=d,d=a,q=2\x1b\\"))
            self.shown = None
