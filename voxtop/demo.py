"""An imaginary server, for screenshots and for trying voxtop without any load."""
import math, os, random, time

GB = 2 ** 30
JOBS = [  # name, user, cpu %, RAM GB, VRAM GB, hours, processes
    ("train.py --model llama-3-8b", "you", 6.2, 21.4, 19.1, 5.4, 9), ("vllm serve --model qwen3-4b", "ada", 2.1, 6.3, 0, 31, 4),
    ("postgres", "docker", 1.4, 3.8, 0, 960, 14), ("jupyter-lab", "grace", .8, 2.2, 0, 52, 3), ("vite --port 5173", "docker", .3, .4, 0, 80, 2),
    ("celery -A shop worker", "docker", .6, 1.1, 0, 960, 8), ("redis-server", "docker", .2, .3, 0, 960, 1), ("ollama serve", "you", .4, .5, 0, 3.2, 1),
    ("preprocess.py --dataset wiki", "linus", 11.5, 4.7, 0, .7, 16), ("nginx worker", "docker", .1, .1, 0, 960, 9), ("VS Code server", "you", .3, 1.3, 0, 26, 12),
    ("tmux new-session -s lab", "you", 0, .1, 0, 700, 1), ("dockerd", "root", .2, .2, 0, 960, 40), ("snapd", "root", 0, .05, 0, 960, 1),
    ("gunicorn web:app", "docker", .5, .9, 0, 300, 9), ("rsync backup", "root", .9, .1, 0, .4, 2), ("mongod", "docker", .3, 1.2, 0, 960, 1)]


class DemoSampler:
    def __init__(self, gpus=1, calm=False):
        self.n, self.calm, self.count, self.rnd = gpus, calm, 170, random.Random(5)
        self.hist = {}

    def wave(self, k, i):
        a = math.sin(i / 23 + k) + .6 * math.sin(i / 7.3 + 2 * k) + .35 * math.sin(i / 3.1 + 3 * k)
        return a / 1.95

    def values(self, i):
        q = .06 if self.calm else 1
        v = dict(cpu=q * (38 + 22 * self.wave(1, i)), ram=20 + (48 + 3 * self.wave(2, i)) * (.2 if self.calm else 1),
                 down=q * 5e7 * (1 + .8 * self.wave(3, i)), up=q * 1.6e7 * (1 + .8 * self.wave(4, i)),
                 rd=q * 2.4e8 * max(.02, self.wave(5, i)), wr=q * 9e7 * max(.02, self.wave(6, i)))
        for g in range(self.n):
            v[f"gpu{g}"] = 0 if self.calm else max(0, min(100, 78 + 20 * self.wave(7 + g, i)))
            v[f"vram{g}"] = 1 if self.calm else 80 + 2 * self.wave(17 + g, i) if g % 4 != 3 else 3
            if g % 4 == 3:
                v[f"gpu{g}"] = 0
        return v

    def sample(self):
        self.count += 1
        rows = [self.values(i) for i in range(self.count - 170, self.count)]
        hist = {k: [r[k] for r in rows] for k in rows[0]}
        now, total, size = rows[-1], 128 * GB, (24 if self.n < 2 else 80) * GB
        me, jobs = os.getuid(), []
        for i, (name, user, cpu, ram, vram, hours, n) in enumerate(JOBS):
            vram = vram if self.n else 0
            if self.calm and (vram or cpu > 1.5):
                continue
            uid = {"you": me, "root": 0, "docker": 999}.get(user, 40000 + i)
            jobs.append(dict(cpu=cpu * (.9 + .2 * self.rnd.random()) * (.2 if self.calm else 1), mem=ram * GB, gpu=vram * GB,
                             age=hours * 3600 + 2 * self.count, n=n, best=(0, name, 4000 + i), user=user, uid=uid))
        cores = [max(0, min(100, now["cpu"] + 55 * self.wave(30 + 1.7 * c, self.count))) for c in range(32)]
        item = lambda i, n, u, a=None: dict(id=str(i), name=n, user=u, age=a, note="")
        queue = dict(source="Slurm", running=[item(812, "llama-3-8b-sft", "ada", 19400)], waiting=[] if self.calm else [
            item(813, "eval-mmlu", "ada"), item(814, "tokenise-wiki", "linus"), item(815, "ablation-lr-3e4", "grace"), item(816, "ablation-lr-1e4", "grace")],
            done=None, failed=None)
        if self.calm:
            queue["running"] = []
        return dict(cpu=now["cpu"], cores=cores, mem=(now["ram"] / 100 * total, total), swap=(.6 * GB, 8 * GB), net=[now["down"], now["up"]],
                    io=[now["rd"], now["wr"]], jobs=jobs, temp=41 if self.calm else 63 + 6 * self.wave(8, self.count), load=now["cpu"] * .32,
                    gpus=[("RTX 4090" if self.n < 2 else "A100", now[f"gpu{g}"], now[f"vram{g}"] / 100 * size, size,
                           31 + .45 * now[f"gpu{g}"], 20 + 3.9 * now[f"gpu{g}"], 450) for g in range(self.n)],
                    disks=[("/", 64, 340 * GB), ("/data", 71, 2300 * GB), ("/scratch", 22, 5600 * GB)], up=86400 * 40.2,
                    total=(600 * GB, 340 * GB), count=self.count, hist=hist, host="demo-server", queue=queue)
