import fcntl, os, pty, re, select, struct, subprocess, sys, tempfile, termios, time, unittest, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from voxtop.art import ArtError
from voxtop import avatars, backgrounds
from voxtop.demo import DemoSampler
from voxtop.dialog import AddPicture, Keys, Library, look, tidy
from voxtop.draw import wide
from voxtop.view import View

bare = lambda l: re.sub(r"\x1b\[[0-9;]*m", "", l)


def png(path, n=24):
    """A red disc on a transparent background"""
    raw = b"".join(b"\0" + b"".join(b"\xe0\x30\x30\xff" if (x - n / 2) ** 2 + (y - n / 2) ** 2 < n * n / 5 else b"\0\0\0\0" for x in range(n)) for y in range(n))
    part = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b""))


class Store:
    def __init__(self, error=None):
        self.error, self.got, self.gone = error, [], []

    def add(self, src):
        if self.error:
            raise ArtError(self.error)
        self.got.append(src)
        return "new"

    def remove(self, name):
        self.gone.append(name)


def wait(box):
    for _ in range(200):
        if not box.busy:
            return
        time.sleep(.01)


class Reading(unittest.TestCase):
    def test_keys_in_any_pieces(self):
        data = "aก\x1b[200~https://x.org/ü.png\x1b[201~\x1b[D\x1b[<0;12;5M\x1b[<0;12;5m\r".encode()
        want = [("char", "a"), ("char", "ก"), ("paste", "https://x.org/ü.png"), ("left", ""), ("click", (11, 4)), ("enter", "")]
        self.assertEqual(Keys().feed(data), want)
        k, out = Keys(), []
        for i in range(len(data)):
            out += k.feed(data[i:i + 1])
        self.assertEqual(out, want)

    def test_escape_alone(self):
        k = Keys()
        self.assertEqual(k.feed(b"\x1b"), [])
        self.assertEqual(k.idle(), [("esc", "")])
        self.assertEqual((k.idle(), k.buf), ([], b""))

    def test_endless_paste_is_dropped(self):
        k = Keys()
        k.feed(b"\x1b[200~" + b"x" * 70000)
        self.assertEqual(k.buf, b"")

    def test_tidy(self):
        for given, want in (("  'my cat.png'\n", "my cat.png"), ('"/a b.png"', "/a b.png"), ("/a/my\\ cat\\(1\\).png ", "/a/my cat(1).png"),
                            ("file:///a/my%20cat.png", "/a/my cat.png"), ("\n\nhttps://x.org/a.png?b=1\nmore", "https://x.org/a.png?b=1"),
                            ("C:\\Users\\me\\cat.png", "C:\\Users\\me\\cat.png"), ("a\x1b[31mb", "a[31mb"), ("", "")):
            self.assertEqual(tidy(given), want)

    def test_look(self):
        with tempfile.TemporaryDirectory() as d:
            png(d + "/cat.png")
            self.assertTrue(look(d + "/cat.png")[0])
            self.assertIn("folder", look(d)[1])
        self.assertTrue(look("https://x.org/a.png")[0])
        self.assertIn("own computer", look("C:\\Users\\me\\cat.png")[1])
        self.assertIn("https://", look("x.org/a.png")[1])


class Box(unittest.TestCase):
    def setUp(self):
        self.a, self.b = Store(), Store()
        self.box = AddPicture(dict(avatar=self.a, background=self.b))

    def test_paste_and_confirm(self):
        self.box.key("enter")
        self.assertTrue(self.box.error)
        self.box.key("tab")
        self.box.key("char", "x")
        self.box.key("paste", " https://x.org/a.png ")
        self.box.key("enter")
        wait(self.box)
        self.assertEqual((self.b.got, self.a.got, self.box.done), (["https://x.org/a.png"], [], ("background", "new")))

    def test_edit(self):
        for ch in "/ab/cd":
            self.box.key("char", ch)
        for k in ("left", "back", "home", "delete", "end"):
            self.box.key(k)
        self.assertEqual((self.box.line.text, self.box.line.at), ("ab/d", 4))
        self.box.key("word")
        self.assertEqual(self.box.line.text, "ab/")
        self.box.key("clear")
        self.assertEqual(self.box.line.text, "")

    def test_error_keeps_the_text(self):
        self.a.error = "that is not a picture"
        self.box.key("paste", "https://x.org/a")
        self.box.key("enter")
        wait(self.box)
        self.assertIn("That is not a picture", "\n".join(map(bare, self.box.draw(100, 40, 0))))
        self.assertEqual((self.box.done, self.box.line.text), (None, "https://x.org/a"))

    def test_cancel_while_working(self):
        self.box.closed = True
        self.box.work(self.a, "avatar", "https://x.org/a")
        self.assertEqual((self.a.gone, self.box.done), (["new"], None))

    def test_clicks(self):
        self.box.key("paste", "https://x.org/a.png")
        lines = list(map(bare, self.box.draw(120, 40, 0)))

        def click(word):
            y = next(i for i, l in enumerate(lines) if word in l)
            self.box.key("click", (lines[y].index(word), y))
        click("Background")
        self.assertEqual(self.box.kind, "background")
        click("Confirm")
        wait(self.box)
        self.assertEqual(self.box.done, ("background", "new"))
        click("Cancel")
        self.assertTrue(self.box.closed)

    def test_fits_every_size(self):
        for text in ("", "https://x.org/" + "a" * 300, "/รูป/น้องแมว.png", "图片" * 60):
            for at in (0, len(text) // 2, len(text)):
                self.box.key("clear")
                self.box.key('paste', text)
                self.box.line.at = min(at, len(self.box.line.text))
                for W in (1, 2, 5, 12, 20, 59, 80, 153):
                    for H in (1, 3, 8, 12, 15, 42):
                        lines = [bare(l) for l in self.box.draw(W, H, 0)]
                        self.assertEqual(len(lines), H)
                        self.assertEqual({sum(2 if wide(c) else 1 for c in l) for l in lines}, {W}, (W, H, text[:9], at))


class Collection(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.old, os.environ["XDG_CONFIG_HOME"] = os.environ.get("XDG_CONFIG_HOME"), self.home.name
        png(self.home.name + "/cat.png")
        avatars.add(self.home.name + "/cat.png")
        backgrounds.add(self.home.name + "/cat.png", "hill")
        self.now, data = dict(avatar="cat", background="room"), DemoSampler().sample()

        def preview(who, where, w, h, t):
            v = View(who, glide=False, background=where)
            v.keys = False
            return v.companion(w, h, data, t)
        self.lib = Library(dict(avatar=avatars, background=backgrounds), self.now, self.now.__setitem__, preview)

    def tearDown(self):
        os.environ.pop("XDG_CONFIG_HOME")
        if self.old is not None:
            os.environ["XDG_CONFIG_HOME"] = self.old
        self.home.cleanup()

    def test_rename_the_one_in_use(self):
        self.lib.key("char", "r")
        self.lib.key("clear")
        for ch in "My Dog!":
            self.lib.key("char", ch)
        self.lib.key("enter")
        self.assertEqual((self.now["avatar"], self.lib.name, avatars.custom()), ("my-dog", "my-dog", ["my-dog"]))

    def test_bad_names(self):
        for text, word in (("mochi", "already"), ("แมว", "a-z"), ("../x/../bit", None)):
            self.lib.key("char", "r")
            self.lib.key("clear")
            self.lib.key("paste", text)
            self.lib.key("enter")
            if word:
                self.assertIn(word, self.lib.error)
        self.assertEqual(avatars.custom(), ["x-bit"])
        with self.assertRaises(ArtError):
            avatars.rename("bit", "bob")
        with self.assertRaises(ArtError):
            backgrounds.rename("nothing", "bob")

    def test_delete_needs_a_yes(self):
        self.lib.key("char", "d")
        self.lib.key("char", "n")
        self.assertEqual(avatars.custom(), ["cat"])
        self.lib.key("char", "d")
        self.lib.key("char", "y")
        self.assertEqual((avatars.custom(), self.now["avatar"]), ([], "bit"))

    def test_built_in_ones_stay(self):
        self.lib.key("home")
        for k in "rd":
            self.lib.key("char", k)
            self.assertEqual(self.lib.mode, "")
            self.assertIn("built in", self.lib.error)

    def test_clicks(self):
        def click(word):
            lines = list(map(bare, self.lib.draw(153, 42, 0)))
            y = next(i for i, l in enumerate(lines) if word in l)
            self.lib.key("click", (lines[y].index(word), y))
        click("Backgrounds")
        click("hill")
        self.assertEqual((self.lib.kind, self.lib.name), ("background", "hill"))
        click("Delete")
        click("Keep")
        click("hill")
        self.assertEqual((self.now["background"], self.lib.closed), ("hill", True))

    def test_fits_every_size(self):
        for mode in ("", "rename", "delete"):
            self.lib.mode = ""
            if mode:
                self.lib.key("char", mode[0])
            for W in (1, 5, 20, 59, 95, 96, 153):
                for H in (1, 3, 8, 12, 14, 22, 42):
                    lines = [bare(l) for l in self.lib.draw(W, H, 1)]
                    self.assertEqual((len(lines), {len(l) for l in lines}), (H, {W}), (W, H, mode))

    def test_no_avatar(self):
        self.now["avatar"] = "off"
        Library(self.lib.stores, self.now, None, self.lib.preview, "background").draw(153, 42, 0)


class Play(unittest.TestCase):
    def test_stroke_and_click(self):
        v, data = View("mochi", glide=False), DemoSampler(1, True).sample()
        lines = v.frame(data, 154, 42, t=100)
        text = list(map(bare, lines))
        y = next(i for i, l in enumerate(text) if "a b i l" in l)
        x = text[y].index("a b i l")
        self.assertEqual([v.clicked(lines, x + i, y) for i in (0, 2, 4, 6)], list("abil"))
        self.assertEqual(v.clicked(lines, x, y + 6), " ")
        self.assertEqual(v.clicked(lines, text[y].index("m RAM") + 2, y), "m")
        self.assertEqual((v.clicked(lines, 5, 5), v.clicked(lines, 999, 999)), ("", ""))
        for i in range(8):
            v.avatar.pet(100 + i)
            for k in range(30):
                page = "\n".join(map(bare, v.frame(data, 154, 42, t=100 + i + k / 10)))
                self.assertEqual({len(l) for l in page.split("\n")}, {153})
                if (i, k) == (0, 20):
                    self.assertIn("Oh, hello!", page)
                    self.assertIn("♥", page)
        self.assertNotIn("♥", "".join(map(bare, v.frame(data, 154, 42, t=200))))


class Whole(unittest.TestCase):
    def run_keys(self, steps, home):
        """Runs the real dashboard in a pseudo terminal; steps are (bytes to type, pattern to wait for)"""
        pid, fd = pty.fork()
        if not pid:
            os.environ.update(XDG_CONFIG_HOME=home, TERM="xterm-256color", PYTHONDONTWRITEBYTECODE="1")
            os.environ.pop("TMUX", None)
            os.environ.pop("TMUX_PANE", None)
            os.chdir(ROOT)
            os.execv(sys.executable, [sys.executable, "-m", "voxtop", "ui"])
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 154, 0, 0))
        try:
            for keys, want in steps:
                if keys:
                    os.write(fd, keys)
                seen, end = "", time.time() + 25
                while not re.search(want, seen):
                    self.assertLess(time.time(), end, f"no {want!r} after {keys!r}")
                    if select.select([fd], [], [], .2)[0]:
                        try:
                            seen += re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", os.read(fd, 65536).decode("utf-8", "ignore"))
                        except OSError:
                            break
            os.write(fd, b"q")
            end = time.time() + 5
            while time.time() < end:
                if select.select([fd], [], [], .1)[0]:
                    try:
                        os.read(fd, 65536)
                    except OSError:
                        pass
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    pid = 0
                    return status
            self.fail("q did not quit")
        finally:
            if pid:
                os.kill(pid, 9)
                os.waitpid(pid, 0)
            os.close(fd)

    def test_i_paste_enter(self):
        with tempfile.TemporaryDirectory() as home:
            cat = os.path.join(home, "my cat.png")
            png(cat)
            paste = b"\x1b[200~'" + cat.encode() + b"'\x1b[201~"
            status = self.run_keys([(b"", "CPU"), (b"i", "Add your picture"), (b"\x03", "Jobs"),  # Ctrl-C only cancels
                                    (b"i", "Paste a link"), (paste, "Found the file"), (b"\r", "My-cat"),
                                    (paste, "Found the file"), (b"\t\r", "My-cat"),
                                    (b"l", "Your collection"), (b"\x1b", "Jobs"), (b" ", "I am My-cat|Oh, hello!")], home)  # on an idle machine it was asleep
            self.assertEqual(status, 0)
            with open(os.path.join(home, "voxtop", "config.json")) as f:
                text = f.read()
            self.assertEqual(text.count("my-cat"), 2, text)


if __name__ == "__main__":
    unittest.main()
