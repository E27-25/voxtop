import os, re, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from voxtop import draw
from voxtop.draw import wide
from voxtop.queues import clean
from voxtop.demo import DemoSampler
from voxtop.view import View, friendly, mood, thoughts

bare = lambda line: re.sub(r"\x1b\[[0-9;]*m", "", line)


class Page(unittest.TestCase):
    def page(self, w, h, gpus=1, calm=False, change=None, **k):
        s = DemoSampler(gpus, calm).sample()
        if change:
            change(s)
        lines = View(glide=False).frame(s, w, h, t=3, **k)
        self.assertEqual(len(lines), h)
        self.assertEqual({len(bare(l)) for l in lines}, {w - 1}, (w, h, gpus))
        return "\n".join(map(bare, lines))

    def test_fits_every_size(self):
        for w in (2, 3, 5, 10, 40, 80, 99, 120, 154, 240):
            for h in (3, 10, 24, 32, 42, 60):
                for gpus in (0, 1, 8):
                    self.page(w, h, gpus)

    def test_no_height(self):
        self.assertEqual(View(glide=False).frame(DemoSampler().sample(), 0, 0), [])

    def test_shows_queue_jobs_and_avatar(self):
        text = self.page(154, 42)
        for word in ("train.py", "Queue", "Slurm", "eval-mmlu", "Bit", "demo-server"):
            self.assertIn(word, text)

    def test_wide_and_hostile_names(self):
        def names(s):
            s["queue"]["waiting"][0]["name"] = clean("训练大模型🚀 e\u0301te\u200b")
            s["jobs"][0]["cmd"] = clean("数据预处理程序数据预处理程序.py --model 模型模型模型模型模型")
            s["disks"].append(("/x\x1b]52;c;aGk=\x07", 99, 1e9))
        s = DemoSampler().sample()
        names(s)
        for w in range(60, 200, 7):
            for t in (.1, 8, 15):
                for l in View(glide=False).frame(s, w, 42, t=t):
                    l = bare(l)
                    self.assertTrue(l.isprintable(), repr(l))
                    self.assertEqual(sum(2 if wide(c) else 1 for c in l), w - 1)

    def test_only_mine(self):
        self.assertNotIn("PostgreSQL", self.page(154, 42, mine=True))

    def test_bare_machine(self):
        def strip(s):
            s.update(temp=None, swap=(0, 0), queue=None, jobs=[], disks=[("/", 10, 5e9)])
        self.assertIn("No jobs", self.page(154, 42, 0, change=strip))

    def test_256_colours(self):
        draw.FULL_COLOUR = False
        draw.CODES.clear()
        try:
            lines = View(glide=False).frame(DemoSampler().sample(), 154, 42, t=1)
            self.assertNotIn("8;2;", "".join(lines))
        finally:
            draw.FULL_COLOUR = True
            draw.CODES.clear()


class Words(unittest.TestCase):
    def test_friendly_names(self):
        self.assertEqual(friendly("celery -A shop beat")[0], "Celery scheduler")
        self.assertEqual(friendly("train.py --model /x/llama --lr 3e-4")[:2], ("train.py", "llama"))
        friendly(""), friendly("-"), friendly("a =")

    def test_mood(self):
        s = DemoSampler(calm=True).sample()
        self.assertEqual(mood(s), "sleep")
        s["temp"] = 95
        self.assertEqual(mood(s), "hot")
        self.assertIn("95", thoughts(s)[0])


if __name__ == "__main__":
    unittest.main()
