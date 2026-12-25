<h1 align="center">voxtop</h1>
<p align="center"><b>Your server, its queue and its GPUs at a glance, kept company by a 3D character of your choice.</b></p>
<p align="center"><img src="docs/demo.gif" alt="voxtop showing usage rings, jobs, a Slurm queue and a voxel robot" width="900"></p>

`htop` shows you hundreds of processes. voxtop answers the questions you really have:
**Is the GPU free? Who is using it? What is waiting in the queue? Is anything about to go wrong?**

- **Usage rings** for CPU, RAM, GPU, VRAM and disk, with history. Amber from 75 %, red from 85 %; a busy GPU stays green, because that is what it is for.
- **Jobs, not processes.** Everything a program started is one row with a plain name, its owner, and its share of CPU, RAM and VRAM.
- **The batch queue**: what is running and who is next.
- **A 3D companion** that naps when the server is idle, works when it is busy, overheats when it is hot, and tells you what matters. Give it any look with a link.
- **A place of its own**: a server room, a city at dusk, space, a forest, the ocean or the snow. The small lights in it are your real CPU threads.
- **Light and harmless.** Pure Python, no dependencies, no root, no server to run. It only reads.

## Install

Needs Linux and Python 3.8 or newer; tmux is recommended.

```sh
git clone https://github.com/E27-25/voxtop && cd voxtop
./install.sh            # for you
sudo ./install.sh       # or for everyone on the server
```

If your shell then says `voxtop: command not found`, run
`echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc` and open a new terminal.

Or `pipx install git+https://github.com/E27-25/voxtop`. Then:

```sh
voxtop                  # opens in its own tmux session; Ctrl-b d leaves it running
voxtop demo             # an imaginary server, to have a look around
```

A window of about 154 x 42 or more shows everything; smaller ones leave out the character and the side panel first.

| Key | | Key | |
|---|---|---|---|
| `c` `m` `g` `t` | sort by CPU, RAM, VRAM, time | `a` | next avatar |
| `i` | add your own picture: paste a link or a path | `l` | your collection: preview, rename, delete |
| `space` | stroke your companion | `←` `→` | turn it round |
| `u` | only my jobs / all jobs | `p` | side panel: automatic, memory, queue, off |
| `b` | next background | `?` | show all keys |
| `q` | quit | `Ctrl-b` `d` | leave it running in tmux |

## Change the avatar

<p align="center"><img src="docs/avatars.png" alt="The built-in characters" width="900"></p>

```sh
voxtop avatar                                   # list them
voxtop avatar mochi                             # switch
voxtop avatar https://example.com/my-art.png    # sculpt a new one from a link
voxtop avatar ~/art/dragon.glb --name dragon    # or from a file
voxtop avatar --remove dragon                   # delete one of yours
voxtop avatar --rename dragon smaug             # give it another name
voxtop avatar off                               # no character
```

An open dashboard changes within two seconds.

| Art | Becomes |
|---|---|
| PNG, GIF, JPEG, WebP, BMP | a plump voxel figure; GIFs stay animated |
| GLB, VRM, OBJ, STL | the 3D model itself |
| a photo without a clear background | a framed picture |
| a web page | its preview picture |

Pictures with a transparent or plain background and a bold shape work best, and pixel art is perfect. You can also ask
an AI assistant for "a cute pixel-art mascot, front view, transparent background" and use the link to the result.
JPEG, WebP and BMP need [Pillow](https://python-pillow.org) or ffmpeg. Please use art you have the right to use.

## Change the background

```sh
voxtop background                               # list them: room, city, space, forest, ocean, snow
voxtop background ocean                         # switch
voxtop background https://example.com/view.jpg  # your own picture, from a link or a file
```

Calm pictures with little detail work best, because the character stands in front.

## Queues

Slurm, PBS/Torque, Grid Engine, LSF and task-spooler are found by themselves. For anything else:

```sh
voxtop set queue folder:~/queue        # job files in running/, pending/, done/, failed/
voxtop set queue "command:my-queue"    # a command printing  state|id|user|age_seconds|name
voxtop reload
```

## Good to know

- **GPUs:** NVIDIA through `nvidia-smi`, AMD through the kernel. Several GPUs share one ring and get a list of their own.
- **CPU per job** is a share of the whole machine: one busy thread out of 32 is 3 %.
- **Colours:** made for 24-bit terminals. If they look wrong, try `voxtop set color 256`.
- **Privacy:** voxtop sends nothing anywhere. It only goes online when you give it a link to art.
- **Containers** show the program's name, because container names need extra rights.

**Update:** `git pull && ./install.sh`, then `voxtop reload`. **Uninstall:** delete `~/.local/bin/voxtop`
and `~/.config/voxtop` (settings and your avatars).

## What has been tested

Runs on a real server with Ubuntu, an NVIDIA GPU, Docker and tmux 3.4. **AMD GPUs and the batch schedulers have only been tested
with sample data so far**, because the author has none at hand. If something looks wrong on your machine, please open an
issue with the output of `squeue`, `qstat`, `bjobs` or `tsp` (remove names you want to keep private).

## Develop

```sh
python3 -m voxtop demo
python3 -m unittest discover -s tests
```

New characters are a few lines each in [`voxtop/models.py`](voxtop/models.py). Contributions are welcome.

MIT licensed.
