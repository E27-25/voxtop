"""Command line, tmux session and the main loop."""
import argparse, difflib, os, re, select, shutil, subprocess, sys, threading, time

try:
    import termios, tty
except ImportError:  # Windows
    sys.exit("voxtop runs on Linux. On Windows, connect to your server with ssh and run it there, or use WSL:\n"
             "https://github.com/E27-25/voxtop#install")

from . import __version__, config, draw

SESSION, FPS = "voxtop", 8


def tmux(*a, **k):
    return subprocess.run(["tmux", "-u", *a], **k)


def myself(*extra):
    """The command that starts this very program again, however it was installed."""
    me = os.path.realpath(sys.argv[0])
    here = os.path.dirname(me) if os.path.basename(me) == "__main__.py" else me
    return [sys.executable, here, *extra]


def tmux_version():
    v = re.search(r"(\d+)\.(\d+)", tmux("-V", stdout=subprocess.PIPE).stdout.decode() or "")
    return (int(v[1]), int(v[2])) if v else (0, 0)


def inner():
    """What runs inside tmux. A tmux server that is already up has its own, older environment, so hand over ours."""
    keep = {k: os.environ[k] for k in ("XDG_CONFIG_HOME", "TS_SOCKET", "SLURM_CONF", "SGE_ROOT", "PBS_CONF_FILE") if k in os.environ}
    if not os.environ.get("TMUX") and tmux_version() >= (3, 2):
        keep["VOXTOP_COLOR"] = "full" if full_colour("auto") else "256"
    return ["env", *(f"{k}={v}" for k, v in keep.items()), *myself("ui")]


def launch(reload=False):
    """Open the dashboard in its own tmux session, or come back to it."""
    target = "=" + SESSION
    if tmux("has-session", "-t", target, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        if reload:
            sys.exit("No dashboard is open. Start it with: voxtop")
        w, h = shutil.get_terminal_size((160, 50))
        tmux("new-session", "-d", "-s", SESSION, "-n", "server", "-x", str(w), "-y", str(h), *inner(), check=True)
    elif reload:
        tmux("respawn-pane", "-k", "-t", target + ":", *inner(), check=True)
    for k, v in {"status-style": "bg=#080a10 fg=#7f899b", "mouse": "on", "status-left": "", "status-right-length": "90",
                 "status-right": "#[fg=#b4bccb]#{prefix} d#[fg=#7f899b] leave (keeps running)  ",
                 "window-status-format": "", "window-status-current-format": ""}.items():
        tmux("set-option", "-t", target + ":", k, v, stderr=subprocess.DEVNULL)
    if reload:
        print("Dashboard restarted.")
        return 0
    inside = os.environ.get("TMUX")
    rgb = ["-T", "RGB"] if tmux_version() >= (3, 2) and not inside and full_colour("auto") else []  # let 24-bit colour through
    os.execvp("tmux", ["tmux", "-u", *rgb, "switch-client" if inside else "attach-session", "-t", target])


def leave():
    """Quitting ends the session: first bring everyone who came from another tmux session back there."""
    ask = lambda *a: tmux(*a, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode("utf-8", "replace")
    if not os.environ.get("TMUX_PANE") or ask("display", "-p", "-t", os.environ["TMUX_PANE"], "#{session_name}").strip() != SESSION:
        return
    for l in ask("list-clients", "-t", "=" + SESSION, "-F", "#{client_name}\t#{client_last_session}").splitlines():
        client, _, before = l.partition("\t")
        if before and before != SESSION:
            ask("switch-client", "-c", client, "-t", "=" + before)


def full_colour(setting):
    if setting != "auto":
        return setting == "full"
    if os.environ.get("VOXTOP_COLOR"):  # found out before tmux hid the real terminal
        return os.environ["VOXTOP_COLOR"] == "full"
    if os.environ.get("TERM_PROGRAM") == "Apple_Terminal" or os.environ.get("TERM") in ("linux", "screen", "xterm"):
        return False
    return True


class Feed(threading.Thread):
    """Samples in the background so a slow nvidia-smi never stutters the animation."""

    def __init__(self, sampler, queue=None, every=2.0):
        super().__init__(daemon=True)
        self.sampler, self.queue, self.every, self.seen = sampler, queue, every, True
        self.sampler.sample()
        time.sleep(.5)
        self.data = self.take()

    def take(self):
        s = self.sampler.sample()
        if self.queue:
            self.queue.seen = self.seen
            s["queue"] = self.queue.data
            if not s["queue"] and self.queue.kind in ("folder", "command"):  # chosen by hand, so say that it is silent
                s["queue"] = dict(source=self.queue.kind, running=[], waiting=[], silent=True)
        s.setdefault("queue", None)
        return s

    def run(self):
        while True:
            time.sleep(self.every if self.seen else 5 * self.every)
            try:
                self.data = self.take()
            except Exception:  # e.g. a mount vanished mid-read: keep the last good data
                pass


class Program:
    """Notices that the installed file was replaced while the dashboard was running"""

    def __init__(self):
        self.path = os.path.realpath(sys.argv[0])
        self.old = self.last = None if os.path.basename(self.path) == "__main__.py" else self.state()  # not while developing

    def state(self):
        try:
            s = os.stat(self.path)
            return s.st_ino, s.st_mtime_ns, s.st_size
        except OSError:
            return None

    def renewed(self):
        now, before = self.state() if self.old else None, self.last
        self.last = now
        if not now or now == self.old or now != before:  # gone, the same, or perhaps still being written
            return False
        self.old = now  # ask each new file only once
        try:
            return not subprocess.run([sys.executable, self.path, "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode
        except (OSError, subprocess.SubprocessError):
            return False

    def restart(self):
        os.execv(sys.executable, [sys.executable, self.path, *sys.argv[1:]])


def watched():
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return True
    r = subprocess.run(["tmux", "display", "-p", "-t", pane, "#{session_attached}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return r.stdout.strip() != b"0"


def start(args, conf):
    from .view import View
    draw.FULL_COLOUR = full_colour(conf["color"])
    if args.demo:
        from .demo import DemoSampler
        feed = Feed(DemoSampler(args.gpus, args.calm))
    else:
        from .collect import Sampler
        from .queues import QueueWatch
        try:
            watch = QueueWatch(conf["queue"])
        except ValueError as e:
            sys.exit(f"voxtop: {e}")
        watch.start()
        feed = Feed(Sampler(), watch)
    return feed, View(conf["avatar"], conf["panel"], glide=args.command == "ui", background=conf["background"])


def once(args):
    conf = config.load()
    if args.avatar:
        conf["avatar"] = args.avatar
    if args.background:
        conf["background"] = args.background
    feed, view = start(args, conf)
    if feed.queue:
        time.sleep(1)  # give the scheduler a moment to answer
        feed.data = feed.take()
    w, h = shutil.get_terminal_size((160, 50))
    print("\n".join(view.frame(feed.data, w, h, t=args.at)), flush=True)
    return 0


def ui(args):
    from . import avatars, backgrounds, hd
    from .avatars import Avatar, names
    from .dialog import CLOSE, OPEN, AddPicture, Keys, Library
    from .view import View
    if not sys.stdin.isatty():
        sys.exit("voxtop needs a terminal; use 'voxtop once' to print a single frame")
    conf, stamp = config.load(), config.stamp()
    feed, view = start(args, conf)
    feed.start()
    sort, mine, fd = "c", False, sys.stdin.fileno()
    saved, write = termios.tcgetattr(fd), sys.stdout.write
    keys, box, kind = Keys(), None, "avatar"

    def remember():
        nonlocal stamp
        if not args.demo:
            try:
                config.save(**{k: conf[k] for k in ("avatar", "background", "panel", "quality")})
                stamp = config.stamp()
            except OSError:
                pass  # a read-only home: the change just is not remembered

    def use(what, name):
        conf[what] = name
        if what == "avatar":
            view.avatar = Avatar(name)
        else:
            view.background = name
        remember()
    screen, asked, tries, drawn, noted = hd.Screen(write), 0, 0, None, 0

    def dress():
        """Real picture or voxels: what was chosen, if there is a picture and the terminal can show it"""
        if view.avatar:
            view.avatar.hd = conf["quality"] == "hd" and bool(screen.works)
        view.note = "" if time.monotonic() > noted or not view.avatar else (
            "Back to pixels!" if conf["quality"] != "hd" else "One moment..." if screen.works is None else
            "This terminal cannot show pictures, so I stay in pixels." if not screen.works else "This is the real me!" if view.avatar.sheet else
            "I only come in pixels. Bit, Bao and your own pictures have HD." if avatars.builtin(view.avatar.name) else
            "Add my picture once more with i, then I can be HD.")
    stores, sample, program = dict(avatar=avatars, background=backgrounds), None, Program()

    def preview(who, where, w, h, t):
        """The avatar's card as it would look"""
        nonlocal sample
        if not sample or (sample.wanted, sample.background) != (who, where):
            sample = View(who, glide=False, background=where)
            sample.keys, sample.wanted = False, who
        return sample.companion(w, h, feed.data, t)

    def show(new=None):
        """Open a box over the dashboard, or close it"""
        nonlocal box, last
        box, last = new, []
        view.help = False
        tty.setcbreak(fd)
        if box:  # Ctrl-C and Ctrl-V are ordinary keys in the box
            mode = termios.tcgetattr(fd)
            mode[3] &= ~(termios.ISIG | termios.IEXTEN)
            termios.tcsetattr(fd, termios.TCSANOW, mode)
    try:
        tty.setcbreak(fd)
        # clicks only inside tmux: elsewhere the mouse should go on selecting and pasting
        write("\x1b[?1049h\x1b[?25l\x1b[?2004h\x1b[2J" + (OPEN if os.environ.get("TMUX") else ""))
        dims, seen, check, last, who = None, True, 0, [], None
        while True:
            t0, now = time.monotonic(), os.get_terminal_size(fd)
            if t0 - check > 2:
                seen, check = watched(), t0
                feed.seen = seen
                if conf["quality"] == "hd" and seen and screen.pane:  # another terminal may be looking now
                    now_who = screen.tmux("list-clients", "-t", screen.pane, "-F", "#{client_name} #{client_created} #{client_termtype}")
                    if who not in (None, now_who):
                        screen.works, tries, asked = None, 0, 0
                    who, drawn = now_who, None  # and tmux may have painted over the picture
                if not box and program.renewed():  # a new version was installed: go on with that one
                    write(CLOSE + "\x1b[?2004l")
                    sys.stdout.flush()
                    termios.tcsetattr(fd, termios.TCSADRAIN, saved)
                    program.restart()
                if config.stamp() != stamp:  # "voxtop avatar ..." in another window takes effect here
                    stamp, conf = config.stamp(), config.load()
                    view.avatar = Avatar(conf["avatar"]) if conf["avatar"] != "off" else None
                    view.panel, view.background = conf["panel"], conf["background"]
                    if not screen.works:
                        screen.works, asked, tries = None, 0, 0
            if now != dims:
                dims, last = now, []
                screen.clear()
                screen.locate()
                write("\x1b[2J")
            if conf["quality"] == "hd" and seen and screen.works is None and t0 - asked > 1:
                asked, tries = t0, tries + 1
                if tries > 3:
                    screen.works = False
                else:
                    screen.ask()
            dress()
            if isinstance(box, AddPicture) and box.done:
                use(*box.done)
                show()
            if seen or not last:
                lines = box.draw(dims[0] - 1, dims[1], t0) if box else view.frame(feed.data, *dims, sort=sort, mine=mine)
                shot = None if box else view.picture
                x0 = view.pet_at[0] if shot else 0
                # send only the lines that changed; the erase paints the spare last column
                fresh = [(i, l) for i, l in enumerate(lines) if i >= len(last) or last[i] != l]
                if shot and last:  # and leave the companion's cells alone when only the rest of the line is new
                    for i, l in fresh:
                        (a, b), (c, d) = hd.split(l[:-len(draw.RST)], x0), hd.split(last[i][:-len(draw.RST)], x0)
                        write((f"\x1b[{i + 1}H{a}{draw.RST}" if a != c else "") + (f"\x1b[{i + 1};{x0 + 1}H{b}\x1b[K{draw.RST}" if b != d else ""))
                else:
                    write("".join(f"\x1b[{i + 1}H{l[:-len(draw.RST)]}\x1b[K{draw.RST}" for i, l in fresh))
                sys.stdout.flush()
                last = lines
                if shot:
                    (x, y, rows), feel, step = shot
                    state = view.avatar.key, shot, x0, view.pet_at[1]
                    if state != drawn or fresh or not screen.shown:
                        if screen.pane and fresh:
                            time.sleep(.025)  # tmux paints a little after it is told to
                        screen.show(hd.picture(view.avatar.sheet, feel, step), x0 + x, view.pet_at[1] + y, rows)
                        sys.stdout.flush()
                    drawn = state
                elif screen.shown:
                    screen.clear()
            wait = (1 / FPS if box or view.moving or view.animated else .25) - (time.monotonic() - t0) if seen else 2
            if keys.buf:
                wait = .05
            if select.select([fd], [], [], max(.01, wait))[0]:
                raw = os.read(fd, 4096)
                if not raw:
                    return 0
                events = keys.feed(raw)
            else:
                events = keys.idle()
            for what, k in events:
                if what == "answer":
                    screen.answer(k)
                    continue
                if box:
                    box.key(what, k)
                    kind = box.kind
                    if box.closed:
                        show()
                    elif isinstance(box, Library) and box.add:
                        show(AddPicture(stores, kind))
                    continue
                if what == "paste":  # a picture pasted or dropped on the dashboard itself
                    show(AddPicture(stores, kind, k))
                    continue
                if what == "click":  # on the name of a key: that key; on the avatar: pet it
                    k = "" if view.help else view.clicked(last, *k)
                elif what in ("left", "right") and view.avatar and not view.help:
                    view.avatar.turned = (view.avatar.turned + (1 if what == "right" else -1)) % 12
                    continue
                else:
                    k = k.lower() if what == "char" else ""
                if view.help or k == "?":
                    view.help = not view.help
                    if k != "q":
                        continue
                if k == "q":
                    leave()
                    return 0
                if k in ("c", "m", "g", "t"):
                    sort = k
                elif k == "u":
                    mine = not mine
                elif k == "i":
                    show(AddPicture(stores, kind))
                elif k == "l":
                    show(Library(stores, conf, use, preview, kind))
                elif k == " " and view.avatar:
                    view.avatar.pet(time.monotonic())
                elif k == "p":
                    conf["panel"] = view.next_panel()
                elif k == "a":
                    every = names()
                    at = every.index(conf["avatar"]) + 1 if conf["avatar"] in every else 0
                    conf["avatar"] = every[at % len(every)]
                    view.avatar = Avatar(conf["avatar"])
                elif k == "h":
                    conf["quality"] = "pixel" if conf["quality"] == "hd" else "hd"
                    screen.works, asked, tries, noted = None, 0, 0, time.monotonic() + 6
                elif k == "b":
                    every = backgrounds.names()
                    at = every.index(conf["background"]) + 1 if conf["background"] in every else 0
                    conf["background"] = view.background = every[at % len(every)]
                if k in ("a", "b", "p", "h"):
                    remember()
    except KeyboardInterrupt:
        leave()
        return 0
    finally:
        write(CLOSE + "\x1b[?2004l\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def avatar(args):
    from . import avatars
    return look(args, "avatar", avatars, "Sculpting...", "PNG, GIF, JPEG, WebP, GLB, VRM, OBJ, STL")


def background(args):
    from . import backgrounds
    return look(args, "background", backgrounds, "Painting...", "PNG, GIF, JPEG, WebP")


def look(args, what, store, busy, kinds):
    """List, switch, add or remove avatars or backgrounds"""
    from .art import ArtError, is_link
    first, extra = store.names()[0], ("off",) if what == "avatar" else ()
    try:
        if args.remove:
            store.remove(args.remove)
            print(f"Removed {args.remove}.")
            if config.load()[what] == args.remove:
                config.save(**{what: first})
                print(f"Your {what} is now {first}.")
            return 0
        if args.rename:
            old, new = args.rename
            name = store.rename(old, new)
            if config.load()[what] == old:
                config.save(**{what: name})
            print(f"{old} is now called {name}.")
            return 0
        if args.source in (None, "list"):
            now = config.load()[what]
            for n in store.names():
                print(("* " if n == now else "  ") + n)
            print(f"\nSwitch:  voxtop {what} NAME\nAdd art: voxtop {what} LINK-OR-FILE [--name NAME]   ({kinds})")
            return 0
        name = args.source
        if name in extra or name in store.names():
            if args.name:
                print("(--name only works together with a link or file.)")
        else:
            if not is_link(name) and not os.path.exists(os.path.expanduser(name)):
                if re.match(r"[\w-]+(\.[\w-]+)+/", name):
                    sys.exit(f"voxtop: no such file: {name}\nIf it is a link, start it with https://")
                close = difflib.get_close_matches(name.lower(), store.names(), 1)
                sys.exit(f"voxtop: there is no {what} or file called {name!r}." + (f" Did you mean {close[0]}?" if close else "") +
                         f"\nRun 'voxtop {what}' to see all names.")
            print(busy, flush=True)
            name = store.add(args.source, args.name)
            print(f"Saved as {name!r}." + ("" if args.name else " To choose the name yourself, add --name NAME."))
        config.save(**{what: name})
        print(f"{name} is now your {what}. An open dashboard changes within two seconds." if name != "off" else "Avatar hidden.")
        return 0
    except ArtError as e:
        sys.exit(f"voxtop: {e}")


def settings(args):
    if args.key == "colour":
        args.key = "color"
    if args.key and args.value is not None:
        if args.key in ("avatar", "background"):
            args.source, args.name, args.remove, args.rename = args.value, None, None, None
            return {"avatar": avatar, "background": background}[args.key](args)
        if args.key == "queue":
            from .queues import QueueWatch, clean, run
            try:
                QueueWatch(args.value)
            except ValueError as e:
                sys.exit(f"voxtop: {e}")
        if args.key in config.CHOICES and args.value not in config.CHOICES[args.key]:
            sys.exit(f"voxtop: {args.key} is one of {', '.join(config.CHOICES[args.key])}")
        if args.key == "queue" and args.value.startswith("folder:"):  # the dashboard may start in another directory
            args.value = "folder:" + os.path.abspath(os.path.expanduser(args.value[7:].strip()))
            if not any(os.path.isdir(os.path.join(args.value[7:], d)) for d in ("running", "pending", "waiting", "queued")):
                print(f"Note: {args.value[7:]} has no 'running' or 'pending' folder yet.")
        if args.key == "queue" and args.value.startswith("command:"):
            r = run(args.value[8:], stderr=subprocess.STDOUT)
            if r and r[0]:
                print(f"Note: the command failed: {clean((r[1].strip().splitlines() or ['it gave no answer'])[-1])}")
            elif r and r[1].strip() and not any(l.count("|") >= 4 for l in r[1].splitlines()):
                print("Note: the command must print lines like  state|id|user|age_seconds|name")
        config.save(**{args.key: args.value})
        print("Saved." + (" Run 'voxtop reload' to apply it to an open dashboard." if args.key in ("queue", "color") else ""))
        return 0
    for k, v in config.load().items():
        if args.key not in (None, k):
            continue
        print(f"{k:8} {v:24} {config.HELP[k]}")
    return 0


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    p = argparse.ArgumentParser(prog="voxtop", description="Watch a server, its queue and its GPUs, with a 3D companion. "
                                "Without a command it opens in its own tmux session.",
                                epilog="Keys: c m g t sort by CPU, RAM, VRAM, time | u only my jobs | a next avatar | b next background | i add your picture | l your collection | space pet the companion | h HD or pixel look | p side panel | ? all keys | q quit")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", metavar="command")

    def screen(name, text):
        c = sub.add_parser(name, help=text)
        c.set_defaults(demo=False, gpus=1, calm=False, avatar=None, background=None, at=None)
        return c
    screen("ui", "run in this terminal, without tmux")
    c = screen("once", "print one frame and exit")
    c.add_argument("--demo", action="store_true", help="show an imaginary server")
    for q in (c, screen("demo", "try it on an imaginary server")):
        q.add_argument("--gpus", type=int, default=1, help="number of imaginary GPUs")
        q.add_argument("--calm", action="store_true", help="an idle imaginary server")
    c.add_argument("--avatar", help="use this avatar for the frame")
    c.add_argument("--background", help="use this background for the frame")
    c.add_argument("--at", type=float, help="animation time in seconds")
    sub.add_parser("reload", help="restart the dashboard inside its tmux session")
    for what, off in (("avatar", "; off hides it"), ("background", "")):
        c = sub.add_parser(what, help=f"list, switch or add {what}s")
        c.add_argument("source", nargs="?", help=f"{what} name, link or file{off}")
        c.add_argument("--name", help=f"name for a new {what}")
        c.add_argument("--remove", metavar="NAME", help=f"delete one of your {what}s")
        c.add_argument("--rename", nargs=2, metavar=("OLD", "NEW"), help=f"rename one of your {what}s")
    c = sub.add_parser("set", help="show or change settings")
    c.add_argument("key", nargs="?", choices=[*sorted(config.DEFAULTS), "colour"], metavar="KEY", help="avatar, background, color, panel, quality or queue")
    c.add_argument("value", nargs="?")
    args = p.parse_args()
    if args.command in ("ui", "demo"):
        if args.command == "demo":
            args.command, args.demo = "ui", True
        return ui(args)
    if args.command in ("once", "avatar", "background", "set"):
        try:
            return {"once": once, "avatar": avatar, "background": background, "set": settings}[args.command](args)
        except BrokenPipeError:  # voxtop once | head
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
            return 0
        except OSError as e:
            sys.exit(f"voxtop: {e.strerror or e}{': ' + str(e.filename) if e.filename else ''}")
    if not shutil.which("tmux"):
        if args.command == "reload":
            sys.exit("voxtop: tmux is not installed")
        args.demo, args.gpus, args.calm, args.command = False, 1, False, "ui"
        return ui(args)  # no tmux: still useful in this terminal
    return launch(args.command == "reload")
