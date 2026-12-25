"""Settings in ~/.config/voxtop/config.json, re-read by a running dashboard when they change."""
import json, os

FOLDER = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "voxtop")
PATH = os.path.join(FOLDER, "config.json")
DEFAULTS = {"avatar": "bit", "background": "room", "queue": "auto", "panel": "auto", "color": "auto", "quality": "pixel"}
CHOICES = {"panel": ("auto", "memory", "queue", "off"), "color": ("auto", "full", "256"), "quality": ("pixel", "hd")}
HELP = {"avatar": "name of an avatar, or off", "background": "name of a background", "queue": "auto, off, folder:PATH or command:CMD",
        "panel": "auto, memory, queue or off", "color": "auto, full or 256",
        "quality": "pixel, or hd: the real picture, in terminals that can show pictures"}


def load():
    try:
        with open(PATH) as f:
            saved = json.load(f)
        return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS and isinstance(v, str)}}
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)


def save(**new):
    c = {**load(), **new}
    os.makedirs(FOLDER, exist_ok=True)
    tmp = f"{PATH}.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, PATH)
    return c


def stamp():
    try:
        return os.stat(PATH).st_mtime_ns
    except OSError:
        return 0
