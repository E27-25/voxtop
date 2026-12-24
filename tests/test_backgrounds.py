import os, struct, subprocess, sys, tempfile, unittest, zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from voxtop import backgrounds as B
from voxtop.art import ArtError
from voxtop.demo import DemoSampler
from voxtop.view import View


def png(path, w, h, colour):
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress((b"\0" + bytes(colour) * w) * h)) + chunk(b"IEND", b""))


class Places(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        p = mock.patch.dict(os.environ, XDG_CONFIG_HOME=self.root)
        p.start()
        self.addCleanup(p.stop)

    def test_every_place_at_every_size_and_mood(self):
        for name in B.names():
            for w, h in ((16, 12), (28, 19), (40, 30)):
                for state in ("sleep", "work", "hot"):
                    for cores in ([], [50], [0, 100] * 64):
                        if name != "room":
                            c = B.paint(name, w, h, h - 7, cores, state, (255, 90, 60))
                            self.assertEqual({len(r) for r in c.c} | {len(c.c)}, {w, h})

    def test_lights_follow_the_threads(self):
        for name in B.PLACES:
            look = lambda v: B.paint(name, 30, 22, 16, [v] * 32, "work", (0, 200, 100)).lines()
            self.assertNotEqual(look(2), look(90), name)

    def test_own_picture(self):
        f = os.path.join(self.root, "Beach day.png")
        png(f, 300, 120, (220, 40, 30))
        self.assertEqual(B.add(f), "beach-day")
        self.assertEqual(B.add(f), "beach-day-2")
        self.assertIn("beach-day", B.names())
        ink, paper = B.paint("beach-day", 30, 22, 16, [5], "work", (0, 200, 100)).c[8][15][1:3]
        self.assertGreater(paper[0], 3 * paper[1])
        B.remove("beach-day")
        for bad in ("beach-day", "../../config", "room", ""):
            with self.assertRaises(ArtError):
                B.remove(bad)
        with self.assertRaises(ArtError):
            B.add(f, "city")
        with open(f, "w") as x:
            x.write("not a picture")
        with self.assertRaises(ArtError):
            B.add(f)

    def test_missing_or_damaged_picture_still_draws(self):
        os.makedirs(B.folder())
        with open(B.path_of("bad"), "w") as f:
            f.write('{"w": 9, "h": 9, "rgb": "AAAA"}')
        for name in ("bad", "gone"):
            self.assertEqual(len(View(background=name, glide=False).frame(DemoSampler().sample(), 154, 42, t=1)), 42)

    def test_command_line(self):
        run = lambda *a: subprocess.run([sys.executable, "-m", "voxtop", *a], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).stdout.decode()
        self.assertIn("ocean is now your background", run("background", "ocean"))
        self.assertIn("* ocean", run("background"))
        self.assertIn("Did you mean forest?", run("background", "forrest"))
        self.assertIn("kip is now your avatar", run("avatar", "kip"))


if __name__ == "__main__":
    unittest.main()
