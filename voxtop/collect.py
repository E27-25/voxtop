"""Collects one sample of the whole server from /proc and /sys. Read-only, and any file may be missing."""
import collections, os, re, time

from .gpu import gpus, num, read
from .queues import QueueWatch, clean, username

PROC, SYS = "/proc", "/sys"  # tests point these at a made-up machine
NCPU, TICK, PAGE = os.cpu_count() or 1, os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
SHELLS = {"bash", "sh", "zsh", "fish", "dash", "ash", "ksh", "tcsh", "sudo", "su", "tini", "docker-init", "dumb-init",
          "catatonit", "conmon", "login", "sshd", "sshd-session"}
LOGINS = {"ssh", "sshd", "cron", "crond", "atd"}  # services whose children are people's own jobs


def listdir(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def uptime():
    return num(read(f"{PROC}/uptime")) or time.clock_gettime(time.CLOCK_BOOTTIME)


def cpu_temp():
    """Hottest CPU package in °C, or None"""
    ok = lambda vals: [v / 1000 for v in vals if 0 < v < 150000]
    chips = []
    for d in listdir(f"{SYS}/class/hwmon"):
        d = f"{SYS}/class/hwmon/{d}"
        if re.fullmatch(r"coretemp|k8temp|k10temp|zenpower|via_cputemp|(cpu|soc)\d*[-_]?thermal", read(f"{d}/name").strip()):
            # temp1 is the whole package; some boards leave it out
            chips += ok([num(read(f"{d}/temp1_input"))]) or ok(num(read(f"{d}/{f}")) for f in listdir(d) if re.fullmatch(r"temp\d+_input", f))
    if chips:
        return max(chips)
    zones = [(read(f"{SYS}/class/thermal/{z}/type").strip().lower(), num(read(f"{SYS}/class/thermal/{z}/temp")))
             for z in listdir(f"{SYS}/class/thermal") if z.startswith("thermal_zone")]
    for kind in ("x86_pkg_temp", "cpu", "soc", "acpitz"):  # best first; acpitz is a guess of the mainboard
        temps = ok(v for name, v in zones if kind in name)
        if temps:
            return max(temps)


# only these are ever touched: asking a dead network mount for its size would hang
LOCAL_FS = set("ext2 ext3 ext4 xfs btrfs zfs f2fs jfs reiserfs bcachefs ntfs ntfs3 fuseblk vfat exfat hfsplus".split())


def space(path):
    """(used, free for users) in bytes"""
    try:
        s = os.statvfs(path)
    except OSError:
        return 0, 0
    return (s.f_blocks - s.f_bfree) * s.f_frsize, s.f_bavail * s.f_frsize


def disks():
    """[(mount, used%, free bytes)], first "/" and then every other local file system once"""
    mounts = {"/": ("/", "")}
    for line in read(f"{PROC}/mounts").splitlines():
        f = line.split()
        if len(f) > 2:
            mnt = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), f[1])  # a space is written \040
            mounts[mnt] = f[0], f[2]
    seen, found = set(), {}
    for mnt, (dev, fs) in mounts.items():
        if mnt != "/" and (fs not in LOCAL_FS or dev in seen or dev.startswith("/dev/loop")
                           or re.match(r"/(boot|efi|snap|var/snap|var/lib/snapd)(/|$)", mnt) or not os.path.isdir(mnt)):
            continue  # (containers have single files mounted, such as /etc/hosts)
        seen.add(dev)
        used, free = space(mnt)
        if used + free:
            # the datasets of a ZFS pool share its free space: count them as one disk
            disk = found.setdefault(dev.split("/")[0] if fs == "zfs" else mnt, [clean(mnt), 0, free])
            disk[1] += used
    return [(mnt, 100 * used / (used + free), free) for mnt, used, free in found.values()]


def traffic():
    """{(device, direction): bytes} of the network cards"""
    devs = {}
    for l in read(f"{PROC}/net/dev").splitlines()[2:]:
        dev, _, v = l.rpartition(":")
        v = v.split()
        if len(v) > 8:
            devs[dev.strip()] = int(v[0]), int(v[8])
    # physical cards; without any (container, some clouds) everything that does not just pass on traffic
    use = [d for d in devs if os.path.exists(f"{SYS}/class/net/{d}/device")] or [d for d in devs if not re.match(
        r"lo$|docker|podman|veth|br-|br\d|virbr|vnet|lxc|lxd|cni|flannel|cali|cilium|kube|dummy|ifb|tun|tap|wg|tailscale|zt|sit|gre|ip6", d)]
    return {(d, i): devs[d][i] for d in use for i in (0, 1)}


def disk_traffic():
    """{(device, direction): bytes} of whole disks; a partition counts only if its disk is not listed"""
    rows = {f[2]: f for f in (l.split() for l in read(f"{PROC}/diskstats").splitlines()) if len(f) > 9}
    out = {}
    for dev, f in rows.items():
        m = re.fullmatch(r"(nvme\d+n\d+|mmcblk\d+|(?:sd|vd|xvd|hd)[a-z]+)(?:p?\d+)?", dev)
        if m and (m[1] == dev or m[1] not in rows):
            out[dev, 0], out[dev, 1] = int(f[5]) * 512, int(f[9]) * 512
    return out


def label(argv):
    """Turn a command line into something a person recognises."""
    if len(argv) == 1:
        argv = argv[0].split()  # programs that rewrite their own title
    if not argv:
        return "?"
    exe = os.path.basename(argv[0].rstrip(":")) or argv[0]
    rest = argv[1:]
    if re.match(r"(python|node|bash|sh|perl|ruby)[\d.]*$", exe):
        while rest and rest[0].startswith("-") and rest[0] not in ("-m", "-c"):
            rest = rest[1:]
        if rest and rest[0] == "-m":
            rest = rest[1:]
        elif rest and rest[0] != "-c":
            rest = [os.path.basename(rest[0])] + rest[1:]
        if rest:
            exe, rest = rest[0], rest[1:]
    return clean(" ".join([exe] + [os.path.basename(a) if a.startswith("/") else a for a in rest])) or "?"


def container(cgroup):
    """Short id of the Docker, Podman, containerd or Kubernetes container in a /proc/PID/cgroup text, or None"""
    # .../docker-<64 hex>.scope, /docker/<64 hex>, libpod-..., cri-containerd-..., /kubepods/.../<64 hex>; conmon is Podman's helper
    m = re.search(r"(?<!conmon)[-/:]([0-9a-f]{12})[0-9a-f]{52}(?![0-9a-f])", cgroup)
    return m[1] if m else None


class Sampler:
    """sample() returns everything the interface shows; s["queue"] only if a QueueWatch spec is given here."""
    def __init__(self, queue="off"):
        self.prev, self.info, self.t = {}, {}, None
        self.stat, self.net, self.io = {}, {}, {}
        self.count, self.hist = 0, collections.defaultdict(lambda: collections.deque(maxlen=400))
        self.home = container(read(f"{PROC}/self/cgroup"))  # inside a container, its own id says nothing
        self.queue = QueueWatch(queue)
        self.queue.start()

    def identify(self, pid, sid, cmd, comm):
        """(cmd, group, user, name, is a shell, uid) of a new process, or None if it is gone"""
        try:
            uid = os.stat(f"{PROC}/{pid}").st_uid
        except OSError:
            return None
        cg = read(f"{PROC}/{pid}/cgroup")
        box, svc = container(cg), re.search(r"/system\.slice/(?:.*/)?([^/\n]+)\.service", cg)
        argv = [a for a in cmd.split("\0") if a] or [comm]
        user, name = username(uid), label(argv)
        if box and box != self.home:
            gid, user = ("box", box), "docker"
        elif ".vscode-server" in cmd:
            gid, name = ("code", uid), "VS Code server"
        elif svc and uid != os.getuid() and svc[1].split("@")[0] not in LOGINS:
            gid = ("svc", svc[1])
        else:
            gid = ("sid", uid, sid)
        return cmd, gid, user, name, os.path.basename(argv[0]).lstrip("-").rstrip(":") in SHELLS, uid

    def procs(self, dt, vram):
        """Processes grouped into jobs: a container, a service, or a session"""
        now, jobs, seen = uptime(), {}, {}
        for pid in filter(str.isdigit, listdir(PROC)):
            raw = read(f"{PROC}/{pid}/stat")
            f = raw[raw.rfind(")") + 2:].split()
            if len(f) < 20 or f[0] in "ZX" or int(f[6]) & 0x200000:  # vanished, zombie, kernel thread
                continue
            key, ticks = (int(pid), f[19]), int(f[11]) + int(f[12])
            cmd = read(f"{PROC}/{pid}/cmdline")
            info = self.info.get(key)
            if not info or info[0] != cmd:
                info = self.identify(pid, f[3], cmd, raw[raw.find("(") + 1:raw.rfind(")")])
                if not info:
                    continue
            pid = key[0]
            seen[key] = (info, ticks)
            _, gid, user, name, shell, uid = info
            delta = max(0, ticks - self.prev.get(key, ticks))
            sm = read(f"{PROC}/{pid}/statm").split()
            j = jobs.setdefault(gid, dict(cpu=0, mem=0, gpu=0, age=0, n=0, best=None, user=user, uid=uid))
            j["cpu"] += 100 * delta / TICK / dt / NCPU if dt else 0
            j["mem"] += max(0, int(sm[1]) - int(sm[2])) * PAGE if len(sm) > 2 else 0
            j["gpu"] += vram.get(pid, 0)
            j["n"] += 1
            rank = (pid in vram, not shell, ticks)  # name the job after its busiest real program
            if j["best"] is None or rank > j["best"][0]:
                j["best"] = (rank, name, pid)
                j["age"] = max(0, now - int(f[19]) / TICK)  # age of the program shown, not of its parent shell
        self.info = {k: v[0] for k, v in seen.items()}
        self.prev = {k: v[1] for k, v in seen.items()}
        return list(jobs.values())

    def cpu(self):
        """(total %, [% per core]) since the last call"""
        cur, pct = {}, {}
        for l in read(f"{PROC}/stat").splitlines():
            f = l.split()
            if l.startswith("cpu") and len(f) > 5:
                cur[f[0]] = a, i = sum(map(int, f[1:9])), int(f[4]) + int(f[5])
                oa, oi = self.stat.get(f[0], (a, i))
                pct[f[0]] = max(0.0, min(100.0, 100 * (1 - (i - oi) / (a - oa)))) if a > oa else 0.0
        self.stat = cur
        return pct.pop("cpu", 0.0), list(pct.values()) or [0.0] * NCPU

    def sample(self):
        t = time.monotonic()
        dt = t - self.t if self.t else 0
        self.t = t
        s = dict(host=clean(os.uname().nodename))
        s["cpu"], s["cores"] = self.cpu()

        m = {k: int(v) * 1024 for k, v in re.findall(r"^(\w+):\s+(\d+)", read(f"{PROC}/meminfo"), re.M)}
        get = lambda k: m.get(k, 0)
        total = get("MemTotal") or 1  # never 0: the interface divides by it
        avail = m.get("MemAvailable", get("MemFree") + get("Buffers") + get("Cached"))  # missing before Linux 3.14
        s["mem"] = (max(0, total - avail) if m else 0, total)
        s["swap"] = (get("SwapTotal") - get("SwapFree"), get("SwapTotal"))

        def rate(new, old):  # only devices seen before: a new one would add its whole past at once
            return [sum(max(0, v - old[k]) for k, v in new.items() if k[1] == i and k in old) / dt if dt else 0 for i in (0, 1)]
        net, io = traffic(), disk_traffic()
        s["net"], s["io"] = rate(net, self.net), rate(io, self.io)
        self.net, self.io = net, io

        s["gpus"], vram = gpus(SYS, PROC)
        s["jobs"] = self.procs(dt, vram)
        s["disks"], s["temp"], s["total"] = disks(), cpu_temp(), space("/")
        s["load"], s["up"] = num(read(f"{PROC}/loadavg")), uptime()
        s["queue"] = self.queue.data
        if dt:  # the first pass has nothing to compare with, so its rates are not real
            new = dict(cpu=s["cpu"], ram=100 * s["mem"][0] / total, down=s["net"][0], up=s["net"][1], rd=s["io"][0], wr=s["io"][1])
            for i, g in enumerate(s["gpus"]):
                new[f"gpu{i}"], new[f"vram{i}"] = g[1], 100 * g[2] / g[3] if g[3] else 0
            for k, v in new.items():
                self.hist[k].append(v)
            self.count += 1
        s["count"] = self.count
        s["hist"] = {k: list(v) for k, v in self.hist.items()}
        return s
