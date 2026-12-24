"""Batch queues: which jobs run and wait in Slurm, PBS, Grid Engine, LSF, task-spooler, a folder or a custom command.

Each parse_* function turns the text of one scheduler into
    dict(source="Slurm", running=[item], waiting=[item], done=int or None, failed=int or None)
with item = dict(id, name, user, age in seconds or None, note), or None if the text is something else.
"""
import functools, os, pwd, re, shutil, signal, socket, subprocess, threading, time, unicodedata
import xml.etree.ElementTree as ET

from .draw import wide


def clean(text):
    """One printable line: other people's job names must not be able to steer the terminal.
    A wide character (Chinese, emoji ...) is followed by a NUL, so that len() counts columns; Canvas.lines drops it."""
    if text.isascii() and text.isprintable():
        return text.strip()
    out = []
    for c in unicodedata.normalize("NFC", text.replace("\0", "")):
        if unicodedata.category(c) in ("Mn", "Me", "Cf"):  # takes no column of its own
            continue
        out.append((c + "\0" if wide(c) else c) if c.isprintable() else " ")
    return "".join(out).strip()


@functools.lru_cache(None)
def username(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def item(id, name, user="", age=None, note=""):
    return dict(id=clean(id), name=clean(name) or "?", user=clean(user), age=None if age is None else max(0, age), note=clean(note))


def result(source, running=(), waiting=(), done=None, failed=None):
    return dict(source=source, running=list(running), waiting=list(waiting), done=done, failed=failed)


def seconds(text):
    """'1-02:03:04', '26:03:04' or '03:04' -> seconds"""
    m = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)(?:\.\d+)?", text.strip())
    if m:
        d, h, mi, s = (int(x or 0) for x in m.groups())
        return ((d * 24 + h) * 60 + mi) * 60 + s


def since(text, form, now=None):
    """Seconds since a local time written in the given strptime form"""
    try:
        return max(0, (now or time.time()) - time.mktime(time.strptime(text.strip(), form)))
    except (ValueError, OverflowError):
        return None


# --------------------------------------------------------------- schedulers
SLURM = ["squeue", "-h", "-S", "-p,i", "-o", "%i|%T|%u|%M|%V|%R|%j"]  # the name last: it may contain a |
LSF = ["bjobs", "-noheader", "-u", "all", "-o", "jobid jobindex stat user run_time submit_time queue job_name delimiter='|'"]


def parse_slurm(text, now=None):
    q = result("Slurm")
    rows = [l.split("|", 6) for l in text.splitlines() if l.strip()]
    good = [r for r in rows if len(r) == 7]
    if rows and not good:
        return None
    for id, state, user, used, submitted, reason, name in good:
        note = reason[1:-1] if reason.startswith("(") and reason.endswith(")") else reason
        note = "" if note == "None" else note
        if state in ("PENDING", "REQUEUED", "REQUEUE_HOLD", "REQUEUE_FED", "SPECIAL_EXIT", "RESV_DEL_HOLD"):
            q["waiting"].append(item(id, name, user, since(submitted, "%Y-%m-%dT%H:%M:%S", now), note))
        elif state in ("RUNNING", "COMPLETING", "CONFIGURING", "STAGE_OUT", "SIGNALING", "RESIZING", "SUSPENDED", "STOPPED"):
            extra = "" if state == "RUNNING" else state.lower()
            q["running"].append(item(id, name, user, seconds(used), " ".join(filter(None, [extra, note]))))
    return q


def parse_pbs(text, now=None):
    """Output of `qstat -f` (PBS Pro, OpenPBS, Torque)"""
    blocks = re.split(r"^Job Id:\s*", text.replace("\n\t", ""), flags=re.M)  # long values continue after a tab
    if blocks[0].strip():
        return None
    q = result("PBS")
    for b in blocks[1:]:
        id, f = b.split("\n", 1)[0].split(".")[0], dict(re.findall(r"^ +([\w.]+) = (.*)", b, re.M))
        state, user = f.get("job_state", ""), f.get("Job_Owner", "").split("@")[0]
        name, queue = f.get("Job_Name", ""), f.get("queue", "")
        if state in ("R", "E", "B", "S", "U"):
            note = {"E": "ending ", "S": "suspended ", "U": "suspended "}.get(state, "") + queue
            q["running"].append(item(id, name, user, seconds(f.get("resources_used.walltime", "")), note))
        elif state in ("Q", "H", "W", "T", "M"):
            note = "held" if state == "H" else f.get("comment", queue)
            q["waiting"].append(item(id, name, user, since(f.get("qtime", ""), "%a %b %d %H:%M:%S %Y", now), note))
    return q


def parse_sge(text, now=None):
    """Output of `qstat -xml -u '*'` (Grid Engine; the plain table cuts names at 10 letters)"""
    try:
        root = ET.fromstring(text.strip())
    except ET.ParseError:
        return None
    if root.tag != "job_info":
        return None
    q = result("Grid Engine")
    for j in root.iter("job_list"):
        get = lambda k: j.findtext(k) or ""
        state, tasks = get("state"), get("tasks")
        id = get("JB_job_number") + (f"[{tasks}]" if tasks else "")
        age = since((get("JAT_start_time") or get("JB_submission_time"))[:19], "%Y-%m-%dT%H:%M:%S", now)
        if j.get("state") == "running" or "w" not in state and re.search("[rtsST]", state):
            note = ("suspended " if re.search("[sST]", state) else "") + get("queue_name")
            q["running"].append(item(id, get("JB_name"), get("JB_owner"), age, note))
        else:
            q["waiting"].append(item(id, get("JB_name"), get("JB_owner"), age,
                                     "error" if "E" in state else "held" if "h" in state else ""))
    return q


def parse_lsf(text, now=None):
    q = result("LSF")
    rows = [l.split("|", 7) for l in text.splitlines()]
    good = [r for r in rows if len(r) == 8]
    if not good and text.strip() and not re.search(r"No (unfinished )?job found", text):
        return None
    year = time.localtime(now).tm_year
    for id, index, state, user, used, submitted, queue, name in good:
        id += f"[{index}]" if index.strip() not in ("", "0", "-") else ""
        if state in ("RUN", "USUSP", "SSUSP", "PROV", "UNKWN"):
            m = re.match(r"\d+", used)  # "93 second(s)"
            note = queue if state == "RUN" else f"{state.lower()} {queue}"
            q["running"].append(item(id, name, user, int(m[0]) if m else None, note))
        elif state in ("PEND", "PSUSP", "WAIT"):
            # "Dec 24 10:15" has no year: this one, or the last one if that would be in the future
            t = time.time() if now is None else now
            stamp = " ".join(submitted.split()[:3])
            ahead = since(f"{stamp} {year}", "%b %d %H:%M %Y", t + 86400) == 0
            q["waiting"].append(item(id, name, user, since(f"{stamp} {year - ahead}", "%b %d %H:%M %Y", t),
                                     "held" if state == "PSUSP" else queue))
    return q


def parse_tsp(text, now=None, user=None):
    """Output of `tsp -l`; it knows no start times. Each user has an own queue."""
    lines, user = text.splitlines(), user or username(os.getuid())
    if not lines or not re.match(r"ID\s+State", lines[0]):
        return None
    q = result("task-spooler", done=0, failed=0)
    for l in lines[1:]:
        m = re.match(r"(\d+)\s+(\w+)\s+(\(.*?\)|\S+)\s+(.*)", l)
        if not m:
            continue
        id, state, _, rest = m.groups()
        if state == "finished":
            q["done" if re.match(r"0\s", rest) else "failed"] += 1
        elif state in ("running", "queued", "allocating"):
            tag = re.match(r"\[(?![ \[])([^\]]+)\](?!&&)", rest)  # tsp -L label; [3]&& means "after job 3"
            q["waiting" if state == "queued" else "running"].append(item(id, tag[1] if tag else rest, user))
    return q


def parse_command(text, now=None):
    """Lines of state|id|user|age_seconds|name from the user's own command"""
    q, count = result("Queue"), {"done": None, "failed": None}
    for l in text.splitlines():
        f = [x.strip() for x in l.split("|", 4)]
        if len(f) < 5:
            continue
        state = f[0].lower()
        if state in count:
            count[state] = (count[state] or 0) + 1
        elif state in ("running", "waiting", "pending", "queued"):
            age = float(f[3]) if re.fullmatch(r"\d+(\.\d+)?", f[3]) else None
            q["running" if state == "running" else "waiting"].append(item(f[1], f[4], f[2], age))
    return dict(q, **count)


# ------------------------------------------------------------------- folder
@functools.lru_cache(4096)
def title(path, mtime):
    """The '# title: ...' line near the top of a job file, or None (mtime: look again after a change)"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(8192).splitlines()[:20]
    except OSError:
        return None
    return next((m[1] for m in (re.match(r"\s*#+\s*title:\s*(\S.*)", l, re.I) for l in head) if m), None)


def folder(path, now=None):
    """A directory with subfolders running, pending (or waiting, queued), done, failed; one file per job"""
    now, path, found = now or time.time(), os.path.expanduser(path), {}
    for sub in ("running", "pending", "waiting", "queued", "done", "failed"):
        try:
            with os.scandir(os.path.join(path, sub)) as it:
                found[sub] = [e for e in it if not e.name.startswith(".") and not e.name.endswith("~") and e.is_file()]
        except OSError:
            continue

    def items(*subs):
        for e in sorted((e for s in subs for e in found.get(s, [])), key=lambda e: e.name):
            try:
                st = e.stat()
            except OSError:
                continue  # moved on just now
            stem = os.path.splitext(e.name)[0]
            number = re.match(r"\d+", stem)  # ctime: when the file was moved here
            yield item(number[0] if number else stem, title(e.path, st.st_mtime) or stem, username(st.st_uid), now - st.st_ctime)
    if found:
        return result("Queue", items("running"), items("pending", "waiting", "queued"),
                      *(len(found[s]) if s in found else None for s in ("done", "failed")))


# ------------------------------------------------------------------ polling
def run(cmd, timeout=10, limit=32 << 20, stderr=subprocess.DEVNULL):
    """(exit code, output) of a command (list, or shell line); None if it cannot start. It can neither hang nor flood us."""
    try:
        p = subprocess.Popen(cmd, shell=isinstance(cmd, str), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr,
                             start_new_session=True, env=dict(os.environ, SLURM_TIME_FORMAT="standard"))
    except OSError:
        return None

    def kill():
        try:
            os.killpg(p.pid, signal.SIGKILL)  # with its children, which would keep the pipe open
        except OSError:
            pass
    timer = threading.Timer(timeout, kill)
    timer.daemon = True
    timer.start()
    with p:
        out = p.stdout.read(limit)
        full = len(out) == limit
        if full:
            kill()
    timer.cancel()
    if full:  # a huge queue: go on with the complete lines
        return 0, out[:out.rfind(b"\n") + 1].decode("utf-8", "replace")
    return p.returncode, out.decode("utf-8", "replace")


def ask(parse, cmd, **kw):
    r = run(cmd, **kw)
    return parse(r[1]) if r and (r[0] == 0 or parse is parse_lsf) else None  # bjobs may fail when there are no jobs


def alive(path):
    """Does a server listen on this socket, or is it just a leftover file?"""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(path)
        return True
    except OSError:
        return False


def detect():
    """The first scheduler on this machine that answers"""
    if shutil.which("squeue"):
        yield lambda: ask(parse_slurm, SLURM)
    if shutil.which("qstat"):  # two different programs share this name; only Grid Engine knows -xml
        yield lambda: ask(parse_sge, ["qstat", "-xml", "-u", "*"])
        yield lambda: ask(parse_pbs, ["qstat", "-f"])
    if shutil.which("bjobs"):
        yield lambda: ask(parse_lsf, LSF, stderr=subprocess.STDOUT)  # "No unfinished job found" is an error message
    # only `tsp`: `ts` is often the timestamp tool of moreutils. Asking would start its server, so look for the socket.
    sock = os.environ.get("TS_SOCKET") or f"{os.environ.get('TMPDIR') or '/tmp'}/socket-ts.{os.getuid()}"
    if shutil.which("tsp") and alive(sock):
        yield lambda: ask(parse_tsp, ["tsp", "-l"])


class QueueWatch(threading.Thread):
    """Polls in the background: a scheduler that is slow or down never blocks the dashboard.

    spec: "auto", "off", "folder:PATH" or "command:CMD". Call start(), then read .data (None: no queue).
    Set .seen = False to pause while nobody is looking.
    """
    def __init__(self, spec="auto", every=15):
        super().__init__(daemon=True)
        kind, _, arg = spec.partition(":")
        if spec not in ("auto", "off") and not (kind in ("folder", "command") and arg.strip()):
            raise ValueError(f"queue must be auto, off, folder:PATH or command:CMD, not {spec!r}")
        self.kind, self.arg, self.every = kind, arg.strip(), every
        self.data, self.seen, self.misses = None, True, 0

    def look(self):
        if self.kind == "folder":
            return folder(self.arg)
        if self.kind == "command":
            return ask(parse_command, self.arg)
        if self.kind == "auto":
            return next((d for d in (look() for look in detect()) if d), None)

    def poll(self):
        """Look once, now; run() does this again and again."""
        data = self.look()
        self.misses = 0 if data else self.misses + 1
        if data or self.misses >= 3:  # one failed answer is no reason to drop the queue from the screen
            self.data = data

    def run(self):
        while self.kind != "off":
            t = time.monotonic()
            try:
                self.poll()
            except Exception:  # odd output must not end the thread; the last good data stays
                pass
            took = time.monotonic() - t
            time.sleep(max(self.every, 10 * took))  # be gentle with a scheduler that is slow
            while not self.seen:
                time.sleep(1)
