"""Adding, choosing, renaming and deleting avatars and backgrounds, and the reading of keys, pastes and clicks."""
import os, re, shlex, textwrap, threading, unicodedata, urllib.parse

from .draw import *
from .art import ArtError, is_link

OPEN, CLOSE = "\x1b[?1000h\x1b[?1006h", "\x1b[?1006l\x1b[?1000l"  # mouse clicks
NAMED = {"[D": "left", "OD": "left", "[C": "right", "OC": "right", "[H": "home", "OH": "home", "[1~": "home", "[F": "end", "OF": "end",
         "[4~": "end", "[3~": "delete", "[Z": "tab",
         "[A": "up", "OA": "up", "[B": "down", "OB": "down"}
PLAIN = {"\r": "enter", "\n": "enter", "\t": "tab", "\x7f": "back", "\x08": "back", "\x15": "clear", "\x17": "word", "\x01": "home",
         "\x05": "end", "\x03": "esc", "\x16": "ctrl-v"}


class Keys:
    """Bytes from the terminal -> [(kind, value)]: char, paste, click, or the name of a special key"""

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data
        out = []
        while self.buf:
            b = self.buf
            if b.startswith(b"\x1b[200~"):
                end = b.find(b"\x1b[201~")
                if end < 0:
                    if len(b) > 1 << 16:  # nobody pastes a path this long
                        self.buf = b""
                    break
                out.append(("paste", b[6:end].decode("utf-8", "ignore")))
                self.buf = b[end + 6:]
                continue
            if b.startswith(b"\x1b_"):  # the terminal answers a question about pictures
                end = b.find(b"\x1b\\")
                if end < 0:
                    if len(b) > 500:
                        self.buf = b""
                    break
                out.append(("answer", b[2:end].decode("ascii", "ignore")))
                self.buf = b[end + 2:]
                continue
            if b[:1] == b"\x1b":
                m = re.match(rb"\x1b(\[[0-?]*[ -/]*[@-~]|O[@-~])", b)
                if not m:
                    if len(b) == 1 or re.fullmatch(rb"\x1b(\[[0-?]*[ -/]*|O)", b):
                        break  # the rest may still be on its way; idle() decides
                    self.buf = b[1:]
                    out.append(("esc", ""))
                    continue
                self.buf, code = b[m.end():], m[1].decode()
                click = re.fullmatch(r"\[<(\d+);(\d+);(\d+)M", code)
                if click and int(click[1]) == 0:
                    out.append(("click", (int(click[2]) - 1, int(click[3]) - 1)))
                elif click and int(click[1]) in (64, 65):  # the wheel
                    out.append((("up", "down")[int(click[1]) - 64], ""))
                elif code in NAMED:
                    out.append((NAMED[code], ""))
                continue
            n = 1 if b[0] < 0xC0 else 2 if b[0] < 0xE0 else 3 if b[0] < 0xF0 else 4
            if len(b) < n:
                break
            self.buf, ch = b[n:], b[:n].decode("utf-8", "ignore")
            if ch in PLAIN:
                out.append((PLAIN[ch], ""))
            elif ch and ch.isprintable():
                out.append(("char", ch))
        return out

    def idle(self):
        """Nothing followed: a lone escape byte was the Esc key"""
        alone, self.buf = self.buf == b"\x1b", self.buf if self.buf.startswith((b"\x1b[200~", b"\x1b_G")) else b""
        return [("esc", "")] if alone else []


def tidy(text):
    """What terminals and file managers paste -> a plain link or path"""
    text = next((l.strip() for l in text.splitlines() if l.strip()), "")
    text = "".join(c for c in text if c.isprintable())
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1]
    if text.lower().startswith("file://"):
        text = urllib.parse.unquote(urllib.parse.urlsplit(text).path)
    elif "\\" in text and not is_link(text) and not re.match(r"[A-Za-z]:\\", text) and not os.path.exists(os.path.expanduser(text)):
        try:
            parts = shlex.split(text)
        except ValueError:
            parts = []
        if len(parts) == 1:  # my\ picture.png
            text = parts[0]
    return text[:4096]


def look(text):
    """(can it work, what to say about it)"""
    if not text:
        return False, "A link, or the path of a picture on this server."
    if is_link(text):
        return True, "This is a link. Press Enter to use it."
    path = os.path.expanduser(text)
    if os.path.isfile(path):
        return True, "Found the file. Press Enter to use it."
    if os.path.isdir(path):
        return False, "This is a folder. Add the name of the picture."
    if re.match(r"[A-Za-z]:[\\/]|/Users/|/Volumes/", text):
        return False, "This file is on your own computer. Copy it to this server first, or use a link."
    if re.match(r"[\w-]+(\.[\w-]+)+/", text):
        return False, "No such file. If it is a link, start it with https://"
    return False, "There is no such file on this server."


class Line:
    """One line of text that can be edited"""

    def __init__(self, text=""):
        self.text, self.at = text, len(text)

    def insert(self, new):
        self.text = (self.text[:self.at] + new + self.text[self.at:])[:4096]
        self.at = min(len(self.text), self.at + len(new))

    def key(self, kind, value=""):
        """True if the key was one for the line"""
        a, b = {"back": (max(0, self.at - 1), self.at), "delete": (self.at, self.at + 1), "clear": (0, len(self.text)),
                "word": (len(re.sub(r"[^/\s]*[/\s]*$", "", self.text[:self.at])), self.at)}.get(kind, (0, 0))
        if kind == "char":
            self.insert(value)
        elif kind in ("left", "right", "home", "end"):
            self.at = {"left": max(0, self.at - 1), "right": min(len(self.text), self.at + 1), "home": 0, "end": len(self.text)}[kind]
        elif kind in ("back", "delete", "clear", "word"):
            self.text, self.at = self.text[:a] + self.text[b:], a
        else:
            return False
        return True

    def draw(self, c, x, y, w, t, empty="", tall=False):
        """A field of w cells, with a blinking caret unless t is None"""
        field, room = mix(CARD, (255, 255, 255), .10), w - 2
        if room < 3:
            return
        for row in (y - 1, y, y + 1) if tall else (y,):
            c.text(x, row, " " * w, INK, False, field)
        # one item per cell: combining marks are left out, wide characters get a NUL as their second half
        show = lambda s: "".join(ch + "\0" * wide(ch) for ch in unicodedata.normalize("NFC", s) if unicodedata.category(ch) not in ("Mn", "Me", "Cf"))
        before, after = show(self.text[:self.at]), show(self.text[self.at:])
        before = before[max(0, len(before) - room + 1 + min(4, len(after))):].lstrip("\0")  # keep the caret in sight
        if not self.text:
            c.text(x + 2, y, cut(empty, room - 1), MUTED, False, field)
        at = c.text(x + 1, y, before, INK, False, field)
        c.text(at, y, cut(after, max(0, x + 1 + room - at)), INK, False, field)
        if t is not None and int(t * 2) % 2 == 0:
            c.text(at, y, after[:1 + after[1:2].count("\0")] or " ", field, True, INK)


class Box:
    """What the box for adding and the list have in common: two kinds, buttons, a place in the middle of the window"""
    KINDS = ("avatar", "background")

    def __init__(self, stores, kind):
        self.stores, self.kind, self.closed, self.error, self.spots = stores, kind, False, "", []

    def hit(self, where):
        """The name of the button at this place of the window"""
        return next((k for k, x0, x1, y in self.spots if x0 <= where[0] < x1 and where[1] == y), "")

    def button(self, c, x, y, key, label, name, on=False, hue=GOOD, off=False):
        text = f" {key} {label} "
        if x + len(text) < c.w - 1 and 0 < y < c.h - 1:
            c.text(x, y, text, MUTED if off else INK if on else SOFT, on, mix(CARD, hue, .55 if on else .04 if off else .16))
            self.spots.append((name, self.left + x, self.left + x + len(text), self.top + y))
        return x + len(text) + 2

    def tabs(self, c, y):
        x = 4
        for kind, label in zip(self.KINDS, self.LABELS):
            x = self.button(c, x, y, "●" if kind == self.kind else "○", label, kind, kind == self.kind)
        c.text(x + 1, y, cut("Tab switches", max(0, c.w - x - 4)), MUTED)

    def place(self, W, H, w, h):
        self.left, self.top, self.spots = (W - w) // 2, (H - h) // 2, []

    def lines(self, W, H, w, rows):
        bg = sgr(48, PAGE_BG)
        out = [bg + " " * W] * self.top + [bg + " " * self.left + l + bg + " " * (W - w - self.left) for l in rows]
        return [l + RST for l in out + [bg + " " * W] * (H - len(out))]


class AddPicture(Box):
    LABELS = ("Avatar", "Background")

    def __init__(self, stores, kind="avatar", text=""):
        super().__init__(stores, kind)
        self.line, self.busy, self.done = Line(tidy(text)), False, None
        self.check()

    def check(self):
        self.error, (self.ready, self.hint) = "", look(self.line.text.strip())

    def key(self, kind, value=""):
        if kind == "click":
            kind = self.hit(value)
        if kind == "esc":
            self.closed = True
        if self.busy or self.closed:
            return
        if kind == "tab":
            self.kind = self.KINDS[self.kind == "avatar"]
        elif kind in self.KINDS:
            self.kind = kind
        elif kind == "enter":
            self.confirm()
        elif kind == "paste":  # a paste is a whole link or path, so it replaces what was there
            self.line = Line(tidy(value))
            self.check()
        elif kind == "ctrl-v":
            self.error = "Ctrl-V does not reach your clipboard from here. Paste with Ctrl-Shift-V, Cmd-V or a right click."
        elif self.line.key(kind, value):
            self.check()

    def confirm(self):
        self.check()  # the file may be there by now
        if not self.ready:
            self.error = self.hint
            return
        self.busy = True
        threading.Thread(target=self.work, args=(self.stores[self.kind], self.kind, self.line.text.strip()), daemon=True).start()

    def work(self, store, kind, text):
        try:
            name = store.add(text)
            if self.closed:  # cancelled meanwhile
                store.remove(name)
            else:
                self.done = kind, name
        except ArtError as e:
            self.error = str(e)
        except Exception as e:
            self.error = f"That did not work ({type(e).__name__})."
        self.busy = False

    def draw(self, W, H, t):
        """Exactly H lines of W columns, with the box in the middle"""
        w, h = min(W, 76), min(H, 16)
        self.place(W, H, w, h)
        c, tight = card(w, h, GOOD), h < 16
        heading(c, "Add your picture", GOOD)
        tabs, field, note_y, buttons = (2, 4, 5, 7) if tight else (3, 6, 9, 12)
        self.tabs(c, tabs)
        if h > field + 1:
            self.line.draw(c, 4, field, w - 8, None if self.busy else t, "Paste a link or a path here", not tight)
        if self.busy:
            note, ink = "◐◓◑◒"[int(t * 6) % 4] + (" Sculpting your avatar..." if self.kind == "avatar" else " Painting your background..."), INK
        elif self.error:
            note, ink = self.error[:1].upper() + self.error[1:], WARN
        else:
            note, ink = self.hint, GOOD if self.ready else SOFT
        for i, line in enumerate(textwrap.wrap(note, max(8, w - 9))[:2]):
            if note_y + i < h - 1:
                c.text(5, note_y + i, cut(line, w - 7), ink)
        x = self.button(c, 4, buttons, "Enter", "Confirm", "enter", self.ready and not self.busy)
        self.button(c, x, buttons, "Esc", "Cancel", "esc", hue=CRIT)
        if not tight:
            c.text(4, 14, cut("Best: a bold shape on a plain or transparent background." if self.kind == "avatar" else
                              "Best: a calm picture with little detail.", w - 8), MUTED)
        return self.lines(W, H, w, c.lines())


class Library(Box):
    """All avatars and backgrounds with a live preview: use, rename, delete"""
    LABELS = ("Avatars", "Backgrounds")

    def __init__(self, stores, now, apply, preview, kind="avatar"):
        """now: {kind: name in use}; apply(kind, name) changes it; preview(avatar, background, w, h, t) -> lines"""
        super().__init__(stores, kind)
        self.now, self.apply, self.preview = now, apply, preview
        self.mode, self.line, self.add = "", None, False
        self.pick = {k: now[k] if now[k] in stores[k].names() else stores[k].names()[0] for k in self.KINDS}
        self.fresh()

    def fresh(self):
        self.names = self.stores[self.kind].names()
        if self.pick[self.kind] not in self.names:
            self.pick[self.kind] = self.now[self.kind] if self.now[self.kind] in self.names else self.names[0]

    @property
    def name(self):
        return self.pick[self.kind]

    @property
    def fixed(self):
        return self.stores[self.kind].builtin(self.name)

    def step(self, by):
        at = self.names.index(self.name) + by
        self.pick[self.kind] = self.names[max(0, min(len(self.names) - 1, at))]

    def key(self, kind, value=""):
        self.error = ""
        if kind == "click":
            kind = self.hit(value)
            if kind.startswith("/") and not self.mode:  # a line of the list; a second click uses it
                kind, self.pick[self.kind] = "enter" if kind[1:] == self.name else "", kind[1:]
        elif kind == "char" and self.mode != "rename":
            kind = {"r": "rename", "d": "delete", "x": "delete", "i": "add", "a": "avatar", "b": "background", "k": "up", "j": "down",
                    "l": "esc", "q": "esc", " ": "enter"}.get(value.lower(), "") if not self.mode else {"y": "enter", "n": "esc"}.get(value.lower(), "")
        try:
            if self.mode:
                self.answer(kind, value)
            elif kind == "esc":
                self.closed = True
            elif kind in ("up", "down"):
                self.step(-1 if kind == "up" else 1)
            elif kind in ("home", "end"):
                self.step(len(self.names) * (-1 if kind == "home" else 1))
            elif kind in ("tab", "left", "right") or kind in self.KINDS:
                self.kind = kind if kind in self.KINDS else self.KINDS[self.kind == "avatar"]
                self.fresh()
            elif kind == "enter":
                self.apply(self.kind, self.name)
                self.closed = True
            elif kind == "add":
                self.add = True
            elif kind in ("rename", "delete"):
                if self.fixed:
                    self.error = f"{self.name} is built in. You can {kind} the ones you added."
                else:
                    self.mode, self.line = kind, Line(self.name)
        except ArtError as e:
            self.error = str(e)
            self.mode = ""
            self.fresh()

    def answer(self, kind, value):
        """Keys while a new name is typed or a deletion waits for a yes"""
        store, old = self.stores[self.kind], self.name
        if kind == "esc":
            self.mode = ""
        elif kind == "enter" and self.mode == "delete":
            store.remove(old)
            at = self.names.index(old)
            self.names = store.names()
            self.pick[self.kind], self.mode = self.names[min(at, len(self.names) - 1)], ""
            if self.now[self.kind] == old:
                self.apply(self.kind, self.names[0])
        elif kind == "enter":
            new = store.rename(old, self.line.text)
            self.names, self.pick[self.kind], self.mode = store.names(), new, ""
            if self.now[self.kind] == old:
                self.apply(self.kind, new)
        elif self.mode == "rename":
            if kind == "paste":
                self.line.insert(tidy(value))
            else:
                self.line.key(kind, value)

    def draw(self, W, H, t):
        side = 36 if W >= 96 and H >= 14 else 0
        w1, h = min(W - (side + 2 if side else 0), 58), min(H, 30)
        self.place(W, H, w1 + (side + 2 if side else 0), h)
        c = card(w1, h, GOOD)
        heading(c, "Your collection", GOOD, f"{len(self.names)} {self.kind}s", MUTED)
        self.tabs(c, 3)
        rows = max(1, h - 11)
        at = self.names.index(self.name)
        first = max(0, min(at - rows // 2, len(self.names) - rows))
        for i, n in enumerate(self.names[first:first + rows]):
            y = 5 + i
            if y >= h - 1:
                break
            on = n == self.name
            if on:
                c.text(3, y, " " * (w1 - 6), INK, False, mix(CARD, GOOD, .28))
            c.text(4, y, "▸" if on else " ", GOOD, True)
            c.text(6, y, cut(n, max(0, w1 - 26)), INK if on else SOFT, on)
            c.right(w1 - 4, y, "in use" if n == self.now[self.kind] else "built in" if self.stores[self.kind].builtin(n) else "yours",
                    GOOD if n == self.now[self.kind] else MUTED)
            self.spots.append(("/" + n, self.left + 3, self.left + w1 - 3, self.top + y))
        for show, y, arrow in ((first > 0, 5, "▲"), (first + rows < len(self.names), 4 + rows, "▼")):
            if show:
                c.text(w1 - 3, y, arrow, MUTED)
        y = h - 5
        if y > 5 and self.mode == "rename":
            c.text(4, y, "New name", SOFT)
            self.line.draw(c, 13, y, max(5, w1 - 17), t)
            x = self.button(c, 4, y + 2, "Enter", "Save", "enter", True)
            self.button(c, x, y + 2, "Esc", "Cancel", "esc", hue=CRIT)
        elif y > 5 and self.mode == "delete":
            c.text(4, y, cut(f"Delete {self.name}? This cannot be undone.", w1 - 8), WARN, True)
            x = self.button(c, 4, y + 2, "y", "Delete", "enter", True, CRIT)
            self.button(c, x, y + 2, "Esc", "Keep", "esc")
        elif y > 5:
            if self.error:
                c.text(4, y, cut(self.error[:1].upper() + self.error[1:], w1 - 8), WARN)
            x = self.button(c, 4, y + 1, "Enter", "Use", "enter", True)
            self.button(c, x, y + 1, "i", "Add a picture", "add")
            x = self.button(c, 4, y + 3, "r", "Rename", "rename", off=self.fixed)
            x = self.button(c, x, y + 3, "d", "Delete", "delete", hue=CRIT, off=self.fixed)
            self.button(c, x, y + 3, "Esc", "Close", "esc")
        out = c.lines()
        if side:
            gap = sgr(48, PAGE_BG) + "  "
            out = [a + gap + b for a, b in zip(out, self.preview(self.pick["avatar"], self.pick["background"], side, h, t))]
        return self.lines(W, H, w1 + (side + 2 if side else 0), out)
