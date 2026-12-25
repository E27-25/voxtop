<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/banner-dark.svg">
  <img src="docs/banner.svg" alt="voxtop: someone lives in your server. All 18 companions stand together in a small server room, under a string of lamps; in dark mode it is night and they are asleep." width="100%">
</picture>

<p align="center"><b>Your shared Linux server at a glance: its GPUs, its jobs, its queue, and a small 3D companion who tells you what matters.</b></p>

<p align="center">
  <a href="https://github.com/E27-25/voxtop/actions/workflows/test.yml"><img src="https://github.com/E27-25/voxtop/actions/workflows/test.yml/badge.svg" alt="Test status"></a>
  <img src="https://img.shields.io/badge/python-3.8%2B-3b8cff" alt="Python 3.8 or newer">
  <img src="https://img.shields.io/badge/dependencies-none-1fc98d" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-ffc04f" alt="MIT licence"></a>
</p>

<p align="center">
  <a href="docs/voxtop-ad-720.mp4"><img src="docs/ad.gif" alt="The voxtop film: a companion wakes up in a tiny server room, the real dashboard shows who is on the GPU, and characters and backgrounds change. Click to play the video." width="100%"></a>
</p>

<p align="center">
  <a href="#install">Install</a> &nbsp;·&nbsp; <a href="#make-it-yours">Make it yours</a> &nbsp;·&nbsp; <a href="#keys">Keys</a> &nbsp;·&nbsp; <a href="#queues">Queues</a> &nbsp;·&nbsp; <a href="#good-to-know">Good to know</a> &nbsp;·&nbsp; <a href="#what-has-been-tested">What has been tested</a>
</p>

`htop` shows you hundreds of processes. voxtop answers the questions you really have:

<table>
  <tr>
    <td width="50%" valign="top"><img src="docs/answer-gpu.jpg" alt="A graphics card with two fans in a tiny server room" width="100%"><br><b>Is the GPU free?</b><br>Usage rings for CPU, RAM, GPU, VRAM and disk, with history. Amber from 75 %, red from 85 %. A busy GPU stays green, because that is what it is for.</td>
    <td width="50%" valign="top"><img src="docs/answer-who.jpg" alt="A fox, a cat and a penguin standing beside the graphics card" width="100%"><br><b>Who is using it?</b><br>Jobs, not processes. Everything a program started is one row with a plain name, its owner, and its share of CPU, RAM and VRAM.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><img src="docs/answer-queue.jpg" alt="Four small characters waiting in line" width="100%"><br><b>What is waiting in the queue?</b><br>The batch queue: what is running and who is next.</td>
    <td width="50%" valign="top"><img src="docs/answer-hot.jpg" alt="The robot glowing red in a hot room" width="100%"><br><b>Is anything about to go wrong?</b><br>Your companion naps when the server is idle, works when it is busy, overheats when it is hot, and tells you what matters.</td>
  </tr>
</table>

**Light and harmless.** Pure Python, no dependencies, no root, no server to run. It only reads.

## See it

<a href="docs/dashboard.png"><img src="docs/dashboard.png" alt="The voxtop dashboard in a terminal: rings for CPU 30 %, RAM 67 %, GPU 72 %, VRAM 81 % and disk 64 %, a list of jobs with their owners, a Slurm queue, and a robot saying: train.py is on the GPU, using 19.1 GB." width="100%"></a>

<p align="center"><sub>The real thing, showing the imaginary server of <code>voxtop demo</code>. On this page, scenes are models and screens are real.</sub></p>

<img align="right" src="docs/by-install.png" alt="A shiba" height="46">

## Install

Needs Linux and Python 3.8 or newer. [tmux](https://github.com/tmux/tmux) is recommended.

```sh
git clone https://github.com/E27-25/voxtop && cd voxtop
./install.sh            # for you
sudo ./install.sh       # or for everyone on the server
```

Or `pipx install git+https://github.com/E27-25/voxtop`.

**Run it** to watch the machine you are on. It opens in its own tmux session, and <kbd>Ctrl-b</kbd> <kbd>d</kbd> leaves it running:

```sh
voxtop
```

**Only want a look?** This shows an imaginary server, not yours:

```sh
voxtop demo
```

> [!TIP]
> If your shell says `voxtop: command not found`, run
> `echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc` and open a new terminal.

<details>
<summary><b>On Windows</b></summary>

voxtop needs Linux, and Windows can run Linux inside itself with [WSL](https://learn.microsoft.com/windows/wsl/install). All commands below are for
PowerShell, Command Prompt or the VS Code terminal.

**1. Install WSL,** once, in a PowerShell opened with "Run as administrator". Restart the PC afterwards:

```powershell
wsl --install
```

**2. Install voxtop,** line by line:

```powershell
wsl -u root apt update
wsl -u root apt install -y git python3 tmux
wsl -u root git clone https://github.com/E27-25/voxtop /opt/voxtop
wsl -u root /opt/voxtop/install.sh
```

**3. Run it:**

```powershell
wsl voxtop
```

**Only want a look?** This shows an imaginary server, not your PC:

```powershell
wsl voxtop demo
```

**Update it:**

```powershell
wsl -u root git -C /opt/voxtop pull
wsl -u root /opt/voxtop/install.sh
```

It shows the Linux side of your PC, not your Windows programs. WSL has not been tested yet; please open an
[issue](https://github.com/E27-25/voxtop/issues) if something fails.

**To watch a Linux server from Windows** you do not need WSL. Install voxtop on the server, then run `ssh you@your-server` and `voxtop`.

</details>

A window of about 154 x 42 or more shows everything; smaller ones leave out the character and the side panel first.

<img align="right" src="docs/by-yours.png" alt="A small dragon" height="46">

## Make it yours

Press <kbd>i</kbd> and paste a link or the path of a picture: it becomes your avatar or your background. Press <kbd>l</kbd> for your
collection, where you can try them all on, rename them and delete them.

<p><img src="docs/collection.png" alt="The collection in voxtop: a list of avatars with buttons to use, add, rename and delete, beside a live preview of a bee in front of hot-air balloons, with hearts around it" width="100%"></p>

### Change the companion

Press <kbd>a</kbd> for the next one, or <kbd>space</kbd> to pet it. Eighteen are built in:

<p><img src="docs/companions.jpg" alt="The 18 built-in companions: bit, mochi, ember, boo, inky, pip, lotl, spike, kip, momo, bao, yuzu, mame, nibs, puddle, dot, fluff and mori" width="100%"></p>

**Or bring your own picture.** voxtop sculpts it into a figure:

<p><img src="docs/own-avatar.jpg" alt="Before and after: a flat drawing of a bee, and the same bee as a voxel figure on the voxtop card" width="100%"></p>

```sh
voxtop avatar https://example.com/my-art.png    # sculpt a new one from a link
voxtop avatar ~/art/dragon.glb --name dragon    # or from a file
voxtop avatar                                   # list them
voxtop avatar mochi                             # switch
voxtop avatar --rename dragon smaug             # give it another name
voxtop avatar --remove smaug                    # delete one of yours
voxtop avatar off                               # no character
```

An open dashboard changes within two seconds.

<details>
<summary><b>Which art works, and what it becomes</b></summary>

| Art | Becomes |
|---|---|
| PNG, GIF, JPEG, WebP, BMP | a plump voxel figure; GIFs stay animated |
| GLB, VRM, OBJ, STL | the 3D model itself |
| a photo without a clear background | a framed picture |
| a web page | its preview picture |

Pictures with a transparent or plain background and a bold shape work best, and pixel art is perfect. You can also ask
an AI assistant for "a cute pixel-art mascot, front view, transparent background" and use the link to the result.
JPEG, WebP and BMP need [Pillow](https://python-pillow.org) or ffmpeg. Please use art you have the right to use.

</details>

### Show the real picture (HD)

Press <kbd>h</kbd>, or run `voxtop set quality hd`. Your picture is then shown as it is, cut out from its background, and it still
breathes, hops, spins and sleeps. Bit and Bao have HD versions of their own.

<p><img src="docs/hd.gif" alt="Three voxtop cards side by side: the panda Bao in the pixel look, the same card with a furry HD panda, and a glossy HD robot" width="100%"></p>

- **It is a choice:** the pixel look stays the default, and <kbd>h</kbd> switches back. The other built-in characters only come in pixels.
- **Your terminal has to show pictures.** Tested with the terminal engine of VS Code, also inside tmux 3.3 or newer. Kitty and Ghostty use the
  same method outside tmux, but have not been tested. If a terminal cannot do it, your companion says so and stays in pixels.
- **In VS Code, switch pictures on first:** open Settings, search for `terminal.integrated.enableImages` and tick it. Also check that
  `terminal.integrated.gpuAcceleration` is not `off`. Then press <kbd>h</kbd> twice.
- **It sends more data** over ssh: up to about 400 KB each second while you are looking.
- **Added your picture with an older version?** Add it once more.

### Change the background

Press <kbd>b</kbd> for the next one. The small lights in each place are your real CPU threads (in the room, the blue ones).

<p><img src="docs/places.jpg" alt="The six built-in backgrounds, each as a model beside the real voxtop card: room, city, space, forest, ocean and snow" width="100%"></p>

**Or use your own picture:**

<p><img src="docs/own-background.jpg" alt="Before and after: a drawing of hot-air balloons over a valley, and the voxtop card with that valley behind the companion" width="100%"></p>

```sh
voxtop background https://example.com/view.jpg  # your own picture, from a link or a file
voxtop background                               # list them: room, city, space, forest, ocean, snow
voxtop background ocean                         # switch
```

Calm pictures with little detail work best, because the character stands in front.

<img align="right" src="docs/by-keys.png" alt="A hamster with a seed" height="46">

## Keys

| Key | | Key | |
|---|---|---|---|
| <kbd>a</kbd> | next avatar | <kbd>b</kbd> | next background |
| <kbd>i</kbd> | add your own picture | <kbd>l</kbd> | your collection |
| <kbd>space</kbd> | pet your companion | <kbd>←</kbd> <kbd>→</kbd> | turn it round |
| <kbd>c</kbd> <kbd>m</kbd> <kbd>g</kbd> <kbd>t</kbd> | sort by CPU, RAM, VRAM, time | <kbd>u</kbd> | only my jobs / all jobs |
| <kbd>p</kbd> | side panel: automatic, memory, queue, off | <kbd>h</kbd> | HD or pixel look |
| <kbd>Ctrl-b</kbd> <kbd>d</kbd> | leave it running in tmux | <kbd>?</kbd> | show all keys |
| <kbd>q</kbd> | quit | | |

Inside tmux you can also click: on the names of the keys, on the buttons, and on your companion. Hold <kbd>Shift</kbd> to select text as usual.
You can also paste a link or path straight onto the dashboard.

<img align="right" src="docs/by-queues.png" alt="A capybara with a yuzu on its head" height="46">

## Queues

Slurm, PBS/Torque, Grid Engine, LSF and task-spooler are found by themselves. For anything else:

```sh
voxtop set queue folder:~/queue        # job files in running/, pending/, done/, failed/
voxtop set queue "command:my-queue"    # a command printing  state|id|user|age_seconds|name
voxtop reload
```

<img align="right" src="docs/by-notes.png" alt="A ghost" height="46">

## Good to know

- **GPUs:** NVIDIA through `nvidia-smi`, AMD through the kernel. Several GPUs in one server share one ring and get a list of their own.
- **Clusters:** voxtop shows the server it runs on, plus the queue of the whole cluster if there is a scheduler such as Slurm. Run it on each server you want to watch.
- **CPU per job** is a share of the whole machine: one busy thread out of 32 is 3 %.
- **Colours:** made for 24-bit terminals. If they look wrong, try `voxtop set color 256`.
- **Privacy:** voxtop sends nothing anywhere. It only goes online when you give it a link to art.
- **Containers** show the program's name, because container names need extra rights.

<img align="right" src="docs/by-tested.png" alt="A robot" height="46">

## What has been tested

Runs on a real server with Ubuntu, an NVIDIA GPU, Docker and tmux 3.4.

> [!IMPORTANT]
> **AMD GPUs and the batch schedulers have only been tested with sample data so far**, because the author has none at hand.
> If something looks wrong on your machine, please open an [issue](https://github.com/E27-25/voxtop/issues) with the output
> of `squeue`, `qstat`, `bjobs` or `tsp` (remove names you want to keep private).

## Update and uninstall

| Installed with | Update | Uninstall |
|---|---|---|
| `./install.sh` | `git pull && ./install.sh` | delete `~/.local/bin/voxtop` |
| `sudo ./install.sh` | `git pull && sudo ./install.sh` | delete `/usr/local/bin/voxtop` (needs sudo) |
| `pipx` | `pipx upgrade voxtop` | `pipx uninstall voxtop` |

An open dashboard notices the update and restarts by itself. Your settings, avatars and backgrounds are in `~/.config/voxtop`; delete that folder too if you want nothing left.

<img align="right" src="docs/by-develop.png" alt="A mushroom" height="46">

## Develop

```sh
python3 -m voxtop demo
python3 -m unittest discover -s tests
```

New characters are a few lines each in [`voxtop/models.py`](voxtop/models.py). Contributions are welcome.

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/room-night.jpg">
  <img src="docs/room-day.jpg" alt="The tiny server room: a robot in front of two server racks, a graphics card and a wall screen showing voxtop. By day it works; in dark mode it is night and the robot naps." width="100%">
</picture>

<p align="center"><a href="LICENSE">MIT licensed</a> &nbsp;·&nbsp; Film made with <a href="https://github.com/heygen-com/hyperframes">HyperFrames</a></p>
