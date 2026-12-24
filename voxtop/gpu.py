"""Graphics cards: NVIDIA through nvidia-smi, AMD through sysfs (no ROCm tools needed)."""
import collections, functools, glob, os, re, shutil, subprocess, time


def read(path):
    """Text of a (proc, sysfs) file, or "" if it is missing, unreadable or gone by now."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def num(text):
    """First number in a text; "[N/A]", "[Not Supported]" and "" count as 0."""
    m = re.match(r"\s*-?\d+(\.\d+)?", text)
    return float(m[0]) if m else 0.0


def gpus(sys="/sys", proc="/proc"):
    """[(name, util%, used, total, temp, watts, cap)], Counter{pid: vram bytes}"""
    cards, procs = nvidia()
    more, others = amd(sys, proc)
    procs.update(others)
    return cards + more, procs


# ------------------------------------------------------------------- NVIDIA
WSL = "/usr/lib/wsl/lib/nvidia-smi"  # often not in PATH there
last = 0, ([], collections.Counter())  # when, and what, nvidia-smi answered last
retry_at, pause = 0, 60  # without nvidia-smi or its driver, look again only once a minute


def nvidia_smi(query):
    """Rows of cells, or None if there is no working nvidia-smi."""
    exe = shutil.which("nvidia-smi") or shutil.which(WSL)
    if not exe:
        return None
    try:
        r = subprocess.run([exe, query, "--format=csv,noheader,nounits"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    return [[c.strip() for c in l.split(",")] for l in r.stdout.decode("utf-8", "replace").splitlines()]


def nvidia():
    global retry_at, pause, last
    # one failed or slow answer is no reason to say that the cards are gone
    before = last[1] if time.monotonic() - last[0] < 30 else ([], collections.Counter())
    if time.monotonic() < retry_at:
        return before[0], before[1].copy()
    rows = nvidia_smi("--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit")
    if rows is None:
        retry_at = time.monotonic() + pause
        return before[0], before[1].copy()
    pause = 5  # it does work here, so a failure is only a hiccup
    cards = [(r[0].replace("NVIDIA ", ""), num(r[1]), num(r[2]) * 2**20, num(r[3]) * 2**20, *map(num, r[4:]))
             for r in rows if len(r) == 7]
    procs = collections.Counter()
    for r in nvidia_smi("--query-compute-apps=pid,used_memory") or []:
        if len(r) == 2 and r[0].isdigit():
            procs[int(r[0])] += num(r[1]) * 2**20  # also with "[N/A]": the pid does use the card
    last = time.monotonic(), (cards, procs.copy())
    return cards, procs


# ---------------------------------------------------------------------- AMD
@functools.lru_cache(None)
def pci_name(device, ids="/usr/share/misc/pci.ids"):
    """'73bf' -> 'Radeon RX 6800/6800 XT / 6900 XT', if the system has the PCI name list."""
    block = re.search(r"^1002 .*\n((?:[\t#].*\n)*)", read(ids) or read("/usr/share/hwdata/pci.ids"), re.M)
    m = re.search(rf"^\t{re.escape(device)}  (.+)", block[1], re.M) if block else None
    if not m:
        return "AMD GPU"
    pretty = re.search(r"\[(.+)\]", m[1])  # code name [name on the box]
    return pretty[1] if pretty else m[1]


def amd(sys="/sys", proc="/proc"):
    cards = []
    for d in sorted(glob.glob(f"{sys}/class/drm/card*/device"), key=lambda d: (len(d), d)):
        total = num(read(f"{d}/mem_info_vram_total"))
        if not re.search(r"/card\d+/device$", d) or read(f"{d}/vendor").strip() != "0x1002" or not total:
            continue
        name = read(f"{d}/product_name").strip() or pci_name(read(f"{d}/device").strip().replace("0x", ""))
        hw = (glob.glob(f"{d}/hwmon/hwmon*") or [d])[0]
        watts = num(read(f"{hw}/power1_average")) or num(read(f"{hw}/power1_input"))
        cards.append((name, num(read(f"{d}/gpu_busy_percent")), num(read(f"{d}/mem_info_vram_used")), total,
                      num(read(f"{hw}/temp1_input")) / 1e3, watts / 1e6, num(read(f"{hw}/power1_cap")) / 1e6))
    return cards, amd_procs(sys, proc) if cards else collections.Counter()


def amd_procs(sys="/sys", proc="/proc"):
    """Video memory per process: ROCm programs of every user, graphics programs of this user only."""
    procs = collections.Counter()
    for path in glob.glob(f"{sys}/class/kfd/kfd/proc/[0-9]*/vram_*"):
        procs[int(path.split("/")[-2])] += int(num(read(path)))
    for d in glob.glob(f"{proc}/[0-9]*"):
        pid, clients = int(os.path.basename(d)), {}
        try:
            if os.stat(d).st_uid != os.getuid() or procs[pid]:
                continue
            for fd in os.listdir(f"{d}/fd"):
                if not os.readlink(f"{d}/fd/{fd}").startswith("/dev/dri/"):
                    continue
                info = dict(re.findall(r"^([\w-]+):\s*(.+)", read(f"{d}/fdinfo/{fd}"), re.M))
                m = re.match(r"(\d+)\s*([KMG]?)", info.get("drm-memory-vram", ""))
                if m:  # duplicated descriptors report the same client again
                    clients[info.get("drm-pdev"), info.get("drm-client-id", fd)] = int(m[1]) * 1024 ** " KMG".index(m[2] or " ")
        except OSError:
            pass  # the process ended, or is not ours to look into
        if any(clients.values()):
            procs[pid] = sum(clients.values())
    return +procs  # drops the zeros
