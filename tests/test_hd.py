import json, os, re, struct, sys, tempfile, unittest, zlib
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from voxtop import art, avatars, demo, hd, view
from voxtop.dialog import Keys


def drawing(path, w=300, h=260):
    """A red disc with a dark outline on white"""
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            d = ((x - 150) ** 2 + (y - 130) ** 2) ** .5
            row += bytes((200, 30, 40) if d < 90 else (20, 20, 25) if d < 100 else (255, 255, 255))
        rows.append(b"\0" + bytes(row))
    part = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">2I5B", w, h, 8, 2, 0, 0, 0)) +
                part(b"IDAT", zlib.compress(b"".join(rows))) + part(b"IEND", b""))


class Sheets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, XDG_CONFIG_HOME=cls.home.name)
        cls.env.start()
        cls.file = os.path.join(cls.home.name, "ball.png")
        drawing(cls.file)
        cls.name = avatars.add(cls.file)

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.home.cleanup()

    def test_own_picture_keeps_its_detail(self):
        s = avatars.Avatar(self.name).sheet
        self.assertTrue(195 <= s.w <= 203 and 195 <= s.h <= 203, (s.w, s.h))
        self.assertEqual(s.frames[0][0], 0)  # the white is gone
        middle = s.frames[0][s.h // 2 * s.w + s.w // 2]
        self.assertTrue(all(abs(a - b) < 6 for a, b in zip(s.palette[4 * middle:4 * middle + 4], (200, 30, 40, 255))))

    def test_every_pose_is_a_readable_png(self):
        for sheet in (avatars.Avatar(self.name).sheet, hd.bundled("bit"), hd.bundled("bao")):
            W, H, _, _ = hd.canvas(sheet)
            for mood in ("calm", "work", "hot", "sleep"):
                for i in range(5):
                    w, h, px, _ = next(iter(art.png(hd.picture(sheet, mood, hd.pose(sheet, i * 1.37, mood)))))
                    self.assertEqual((w, h, len(px)), (W, H, 4 * W * H))
            for trick in avatars.TRICKS:
                for k in range(11):
                    w, h, px, _ = next(iter(art.png(hd.picture(sheet, "calm", hd.pose(sheet, 3, "calm", k / 10.01, trick)))))
                    self.assertEqual((w, h), (W, H))

    def test_damaged_sheet_leaves_the_voxels(self):
        path = avatars.path_of(self.name)
        with open(path) as f:
            d = json.load(f)
        for bad in ({}, None, {**d["hd"], "w": 7}, {**d["hd"], "palette": "xx"}, {**d["hd"], "frames": ["AAAA"]}, {**d["hd"], "w": 10 ** 9}):
            self.assertIsNone(hd.unpack(bad))
            self.assertTrue(len(art.unpack({**d, "hd": bad})))

    def test_card(self):
        v = view.View(self.name)
        s = demo.DemoSampler().sample()
        v.frame(s, 154, 42, t=1)
        self.assertIsNone(v.picture)  # pixels unless chosen
        v.avatar.hd = True
        for W, H in ((154, 42), (200, 60), (120, 34)):
            v.frame(s, W, H, t=1)
            (x, y, rows), _, _ = v.picture
            self.assertTrue(x >= 2 and y >= 2 and y + rows < v.pet_at[3])
        v.avatar = avatars.Avatar("kip")  # no HD version: voxels
        v.avatar.hd = True
        v.frame(s, 154, 42, t=1)
        self.assertIsNone(v.picture)

    def test_split(self):
        line = "\x1b[48;2;1;2;3mab\x1b[1mcd\x1b[22mef"
        for x in range(7):
            a, b = hd.split(line, x)
            self.assertEqual(a + b, line)
            self.assertEqual(re.sub(r"\x1b\[[0-9;]*m", "", a), "abcdef"[:x])


class Terminal(unittest.TestCase):
    def test_answer_among_keys(self):
        k = Keys()
        self.assertEqual(k.feed(b"a\x1b_Gi=31;O"), [("char", "a")])
        self.assertEqual(k.idle(), [])
        self.assertEqual(k.feed(b"K\x1b\\b"), [("answer", "Gi=31;OK"), ("char", "b")])

    def screen(self, **env):
        out = []
        with mock.patch.dict(os.environ, env):
            if not env:
                os.environ.pop("TMUX", None)
            return hd.Screen(out.append), out

    def test_works_only_after_ok(self):
        s, out = self.screen()
        s.ask()
        self.assertIn("a=q", out[0])
        self.assertIsNone(s.works)
        s.answer("Gi=31;ENOTSUP")
        self.assertFalse(s.works)
        s.answer("Gi=31;OK")
        self.assertTrue(s.works)

    def test_tmux_wraps_and_places_last(self):
        s, out = self.screen(TMUX="x", TMUX_PANE="%1")
        s.tmux = lambda *a: "3 5 on top" if a[0] == "display" else "xterm.js(6.1.0)\n"
        s.ask()
        s.show(b"x" * 9000, 10, 20, 7)
        parts = out[-1].split("\x1bPtmux;")[1:]
        self.assertTrue(all(p.endswith("\x1b\\") for p in parts))
        self.assertEqual(len(parts), 4)
        self.assertIn("[25;16H", parts[-1])  # 20 + pane 3 + status line 1 + 1 ; 10 + 5 + 1
        self.assertIn("a=p", parts[-1])

    def test_tmux_with_another_terminal(self):
        s, out = self.screen(TMUX="x", TMUX_PANE="%1")
        s.tmux = lambda *a: "xterm.js(6.1.0)\nkitty(0.40)\n"
        s.ask()
        self.assertEqual((s.works, out), (False, []))


if __name__ == "__main__":
    unittest.main()
