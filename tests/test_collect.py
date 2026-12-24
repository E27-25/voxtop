import os, sys, tempfile, unittest
from collections import Counter
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from voxtop import collect as C

HEX = "0123456789ab" + "c" * 52


class Fake(unittest.TestCase):
    """A made-up machine in a temporary folder"""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.gpus = [], Counter()
        for k, v in dict(PROC=self.root + "/proc", SYS=self.root + "/sys", gpus=lambda *a: self.gpus).items():
            p = mock.patch.object(C, k, v)
            p.start()
            self.addCleanup(p.stop)

    def put(self, path, text):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def process(self, pid, cmd, sid=None, ticks=0, rss=0, cgroup="0::/user.slice", state="S", flags=0, start=1000):
        self.put(f"proc/{pid}/stat", f"{pid} (a) b) {state} 1 {pid} {sid or pid} 0 -1 {flags} 0 0 0 0 {ticks} 0 0 0 20 0 1 0 {start} 0 {rss}\n")
        self.put(f"proc/{pid}/cmdline", "\0".join(cmd) + "\0" if cmd else "")
        self.put(f"proc/{pid}/statm", f"{rss * 2} {rss} 0 0 0 0 0\n")
        self.put(f"proc/{pid}/cgroup", cgroup + "\n")


class Pieces(Fake):
    def test_label(self):
        for argv, want in ((["/usr/bin/python3", "-u", "/a/b/train.py", "--data", "/x/y"], "train.py --data y"),
                           (["python3.11", "-m", "http.server"], "http.server"), (["nginx: worker process"], "nginx worker process"),
                           (["bash"], "bash"), (["x", "\x1b[2J"], "x  [2J"), ([], "?"), ([" "], "?")):
            self.assertEqual(C.label(argv), want)

    def test_container(self):
        for cg in (f"0::/system.slice/docker-{HEX}.scope", f"12:cpu:/docker/{HEX}\n0::/", f"0::/machine.slice/libpod-{HEX}.scope/container",
                   f"0::/kubepods.slice/kubepods-pod1.slice/cri-containerd-{HEX}.scope", f"5:memory:/kubepods/burstable/pod12-34/{HEX}",
                   f"0::/system.slice/containerd.service/kubepods-pod1.slice:cri-containerd:{HEX}", f"0::/k/crio-{HEX}.scope"):
            self.assertEqual(C.container(cg), HEX[:12], cg)
        for cg in ("", "0::/", "0::/user.slice/user-1000.slice/session-3.scope", f"0::/machine.slice/libpod-conmon-{HEX}.scope"):
            self.assertIsNone(C.container(cg), cg)

    def test_cpu_temp(self):
        self.assertIsNone(C.cpu_temp())
        self.put("sys/class/thermal/thermal_zone0/type", "acpitz\n")
        self.put("sys/class/thermal/thermal_zone0/temp", "27800\n")
        self.assertEqual(C.cpu_temp(), 27.8)
        self.put("sys/class/thermal/thermal_zone1/type", "cpu-thermal\n")
        self.put("sys/class/thermal/thermal_zone1/temp", "51000\n")
        self.assertEqual(C.cpu_temp(), 51)
        self.put("sys/class/hwmon/hwmon0/name", "nvme\n")
        self.put("sys/class/hwmon/hwmon0/temp1_input", "80000\n")
        for i, t in ((1, 45000), (2, 62000)):  # two sockets
            self.put(f"sys/class/hwmon/hwmon{i}/name", "coretemp\n")
            self.put(f"sys/class/hwmon/hwmon{i}/temp1_input", f"{t}\n")
        self.assertEqual(C.cpu_temp(), 62)

    def disks(self, mounts, sizes):
        self.put("proc/mounts", mounts)
        with mock.patch.object(C, "space", lambda p: sizes[p]), \
             mock.patch.object(C.os.path, "isdir", lambda p: p != "/etc/hosts"):  # KeyError: touched a mount it must skip
            return C.disks()

    def test_disks(self):
        got = self.disks("""\
proc /proc proc rw 0 0
/dev/loop1 /snap/core/1 squashfs ro 0 0
/dev/sda1 /boot/efi vfat rw 0 0
/dev/mapper/vg-root / ext4 rw 0 0
/dev/mapper/vg-root /var/bind ext4 rw 0 0
/dev/sdb1 /mnt/my\\040data xfs rw 0 0
nas:/export /nfs nfs4 rw 0 0
//nas/x /smb cifs rw 0 0
tank /tank zfs rw 0 0
tank/home /tank/home zfs rw 0 0
/dev/sdc1 /broken ext4 rw 0 0
""", {"/": (25, 75), "/mnt/my data": (50, 50), "/tank": (0, 40), "/tank/home": (60, 40), "/broken": (0, 0)})
        self.assertEqual(got, [("/", 25, 75), ("/mnt/my data", 50, 50), ("/tank", 60, 40)])

    def test_disks_in_a_container(self):
        got = self.disks("overlay / overlay rw 0 0\n/dev/sda1 /etc/hosts ext4 rw 0 0\n/dev/sda1 /data ext4 rw 0 0\n",
                         {"/": (1, 1), "/data": (1, 3)})
        self.assertEqual(got, [("/", 50, 1), ("/data", 25, 3)])
        self.assertEqual(self.disks("", {"/": (1, 1)}), [("/", 50, 1)])

    def test_network(self):
        row = " {}:{} 0 0 0 0 0 0 0 {} 0 0 0 0 0 0 0\n"
        self.put("proc/net/dev", "head\nhead\n" + "".join(row.format(*r) for r in (
            ("lo", 9, 9), ("eth0", 100, 50), ("docker0", 7, 7), ("veth12", 7, 7), ("br-1a", 7, 7))))
        self.assertEqual(C.traffic(), {("eth0", 0): 100, ("eth0", 1): 50})  # no physical card
        self.put("proc/net/dev", "head\nhead\n" + row.format("eth0", 1, 1) + row.format("enp1s0", 20, 30))
        self.put("sys/class/net/enp1s0/device/vendor", "")
        self.assertEqual(C.traffic(), {("enp1s0", 0): 20, ("enp1s0", 1): 30})

    def test_block_devices(self):
        devs = "sda sda1 nvme0n1 nvme0n1p2 nvme10n1 vda xvda1 mmcblk0 mmcblk0p1 mmcblk0boot0 loop0 dm-0 md0 sr0 zram0".split()
        self.put("proc/diskstats", "".join(f"  8 0 {d} 1 0 2 0 1 0 4 0 0 0 0\n" for d in devs))
        got = C.disk_traffic()
        self.assertEqual({d for d, _ in got}, {"sda", "nvme0n1", "nvme10n1", "vda", "xvda1", "mmcblk0"})
        self.assertEqual((got["sda", 0], got["sda", 1]), (1024, 2048))


class Whole(Fake):
    KEYS = {"host", "cpu", "cores", "mem", "swap", "net", "io", "gpus", "jobs", "disks", "temp", "load", "up", "total", "count", "hist", "queue"}

    def test_empty_machine(self):
        s = C.Sampler()
        for _ in range(2):
            got = s.sample()
        self.assertEqual(set(got), self.KEYS)
        self.assertEqual((got["cpu"], got["swap"], got["net"], got["io"], got["jobs"], got["temp"], got["queue"]),
                         (0, (0, 0), [0, 0], [0, 0], [], None, None))
        self.assertGreater(got["mem"][1], 0)
        self.assertEqual(got["count"], 1)

    def test_two_samples(self):
        disk = "8 0 sda 1 0 {} 0 1 0 0 0 0 0 0\n"
        self.put("proc/uptime", "100.0 1.0\n")
        self.put("proc/meminfo", "MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 600 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
        self.put("proc/stat", "cpu 0 0 0 100 0 0 0 0 0 0\ncpu0 0 0 0 100 0 0 0 0 0 0\nintr 5\n")
        self.put("proc/diskstats", disk.format(0))
        self.process(2, [], flags=0x200000)  # kernel thread
        self.process(9, [], state="Z")
        self.process(10, ["bash"], sid=10, ticks=50)
        self.process(11, ["python3", "train.py"], sid=10, ticks=10, rss=5, start=2000)
        self.process(20, ["postgres"], cgroup=f"0::/system.slice/docker-{HEX}.scope")
        self.process(21, ["postgres: writer"], cgroup=f"0::/system.slice/docker-{HEX}.scope")
        self.put("proc/30/stat", "")  # vanished while we were reading
        self.gpus = [("Card", 50, 25, 100, 60, 100, 200)], Counter({11: 25})
        s = C.Sampler()
        with mock.patch.object(C.time, "monotonic", side_effect=[1000, 1002]), mock.patch.object(C, "NCPU", 1), mock.patch.object(C, "TICK", 100):
            s.sample()
            self.put("proc/stat", "cpu 50 0 0 150 0 0 0 0 0 0\ncpu0 50 0 0 150 0 0 0 0 0 0\ncpu1 9 0 0 9 0 0 0 0 0 0\n")
            self.put("proc/diskstats", disk.format(8) + disk.format(999).replace("sda", "sdb"))  # sdb was just plugged in
            self.process(11, ["python3", "train.py"], sid=10, ticks=110, rss=5, start=2000)
            got = s.sample()
        self.assertEqual((got["cpu"], got["cores"]), (50, [50, 0]))
        self.assertEqual(got["mem"], (400 * 1024, 1000 * 1024))
        self.assertEqual(got["io"], [2048, 0])
        jobs = {j["user"]: j for j in got["jobs"]}
        self.assertEqual(len(got["jobs"]), 2)
        self.assertEqual(jobs["docker"]["n"], 2)
        mine = next(j for j in got["jobs"] if j["user"] != "docker")
        self.assertEqual((mine["best"][1:], mine["n"], mine["gpu"], mine["age"]), (("train.py", 11), 2, 25, 80))
        self.assertAlmostEqual(mine["cpu"], 50)
        self.assertEqual(mine["mem"], 5 * C.PAGE)
        self.assertEqual((got["hist"]["gpu0"], got["hist"]["vram0"], got["hist"]["rd"]), ([50], [25], [2048]))

    def test_inside_a_container(self):
        self.put("proc/self/cgroup", f"3:cpu:/docker/{HEX}\n")
        self.process(1, ["app"], cgroup=f"3:cpu:/docker/{HEX}")
        self.assertNotEqual(C.Sampler().sample()["jobs"][0]["user"], "docker")


@unittest.skipUnless(os.path.exists("/proc/stat"), "needs Linux")
class Real(unittest.TestCase):
    def test_this_machine(self):
        s = C.Sampler()
        s.sample()
        got = s.sample()
        self.assertEqual(set(got), Whole.KEYS)
        self.assertTrue(got["jobs"] and got["host"] and got["up"] > 0)
        self.assertTrue(0 < got["mem"][0] <= got["mem"][1])
        self.assertTrue(all(0 <= p <= 100 for _, p, _ in got["disks"]))


if __name__ == "__main__":
    unittest.main()
