# Contributing to voxtop

Thank you for helping! Bug reports, ideas, new characters, new platforms and better words are all welcome, and small changes count.

## Where to start

| You want to | Do this |
|---|---|
| report a bug | open an [issue](https://github.com/E27-25/voxtop/issues) with your system, `python3 --version`, `tmux -V`, `voxtop --version`, what you did and what you saw |
| suggest something big | open an issue first, so nobody writes code that does not fit |
| fix something small | send a pull request right away |
| bring voxtop to the Mac | see [Mac support](#mac-support) |

Please remove host names, user names and job names you want to keep private from screenshots and output.
If you find a security problem, do not post the details in public. Open an issue that only asks for a private way to talk.

## Set up

You need Python 3.8 or newer and git. There is nothing to install with pip.

```sh
# fork the repository on GitHub first
git clone https://github.com/YOUR-NAME/voxtop && cd voxtop
python3 -m voxtop demo                     # an imaginary server, best for working on the looks
python3 -m voxtop ui                       # this machine (Linux), without tmux
python3 -m unittest discover -s tests      # all tests
```

## Send a change

1. Make a branch from `main`: `git switch -c mac-support`.
2. Keep it to one topic. Several small pull requests are easier to review than one big one.
3. Add or change tests for what you did, and run them all.
4. Update the README if people will notice the change.
5. Push the branch to your fork and open a pull request to `main`. Say what changes and why, how you tested it and on which system.
   For anything visible, add a screenshot.

The tests run by themselves on Python 3.8, 3.10 and 3.13, and have to pass before merging.
A maintainer reviews every pull request. Drafts and questions are fine.

## Rules of the project

- **No required dependencies.** Only the Python standard library. Optional helpers such as Pillow are fine if voxtop also works without them.
- **Python 3.8 still works.** No `match`, no `X | Y` types.
- **It only watches.** voxtop never changes the system, needs no root, and sends nothing anywhere.
- **It never crashes on missing data.** A file, tool or sensor may be absent, slow or give nonsense. Leave the value out or use 0, and give every
  outside command a time limit.
- **It stays light.** It runs all day on busy servers.
- **Text from outside is not trusted.** Pass names of jobs, users and files through `clean()` from `voxtop/queues.py` before showing them.
- **Plain words on screen.** Someone new to servers should understand them.
- Match the style around you: short functions, clear names, and comments that say why.

## Find your way

| File | What it does |
|---|---|
| `voxtop/cli.py` | commands, keys, tmux and the main loop |
| `voxtop/collect.py` | reads CPU, memory, disks, network and jobs from Linux |
| `voxtop/gpu.py` | NVIDIA and AMD graphics cards |
| `voxtop/queues.py` | Slurm and the other batch queues |
| `voxtop/view.py`, `draw.py` | the cards on the screen, and the tools to draw them |
| `voxtop/models.py` | the built-in characters |
| `voxtop/avatars.py`, `render.py` | moving and drawing the companion |
| `voxtop/art.py` | turns pictures and 3D files into avatars |
| `voxtop/backgrounds.py` | the places behind the companion |
| `voxtop/dialog.py` | adding, renaming and deleting pictures |
| `voxtop/demo.py` | the imaginary server |

## Mac support

voxtop reads `/proc` and `/sys`, which only exist on Linux, so it cannot watch a Mac yet. Help is very welcome.

**The idea:** the screen does not care where the numbers come from. It gets one dictionary from `Sampler.sample()`. A Mac version needs its
own `Sampler` that returns the same dictionary, and the drawing code can stay almost as it is.

1. Add `voxtop/collect_mac.py` with a class `Sampler` that has a `sample()` method.
2. In `start()` in `voxtop/cli.py`, choose it when `sys.platform == "darwin"`.
3. Use `DemoSampler.sample()` in `voxtop/demo.py` as the example of what to return:

| Key | Meaning |
|---|---|
| `host`, `up`, `load` | name of the machine, seconds since it started, load average |
| `cpu`, `cores` | percent in total, and a list with the percent of each core |
| `mem`, `swap` | `(used, total)` in bytes |
| `net`, `io` | `[in, out]` and `[read, written]` in bytes per second |
| `gpus` | a list of `(name, percent, memory used, memory total, °C, watts, watt limit)`; memory in bytes |
| `jobs` | a list of `dict(cpu, mem, gpu, age, n, best=(rank, name, pid), user, uid)` |
| `disks`, `total` | `[(mount, percent used, bytes free)]`, and `(used, free)` of the main disk |
| `temp` | CPU °C, or `None` |
| `queue` | `None` without a batch queue |
| `count`, `hist` | how many samples so far, and the past values for the charts, as in `collect.py` |

Places to look: `sysctl`, `vm_stat`, `ps`, `netstat -ibn`, `iostat`, and `ioreg` for the graphics chip. `powermetrics` needs root, so it cannot be
required. On Apple silicon the graphics chip shares the main memory, so decide in the pull request what the VRAM ring should show.

Put the reading of each tool's output in a function of its own that takes text. Then it can be tested with saved output on any system, the way
`tests/test_queues.py` and `tests/test_collect.py` do. Tests for Linux have to keep passing.

One thing in `voxtop/view.py` does need care: `owner()` calls user numbers below 1000 "system", but people on a Mac start at 501.

A first pull request with only CPU, memory and jobs is a great start. The rest can follow.

## A new character

Characters are a few lines each in `voxtop/models.py`. Copy one you like, change it, and look at it with
`python3 -m voxtop once --demo --avatar NAME`. Bold shapes and big eyes read best at this size.

## Research code and other people's work

- Only send code, pictures and data that you may share. For code from a lab or a company, ask the co-authors or the employer first.
- Leave out unpublished results, private data, passwords and keys. Git keeps them forever, even after they are deleted.
- If a method comes from a paper, link it in a comment and in the pull request.
- If code comes from another project, say where it is from and check that its licence fits MIT.
- Heavy or special parts should be optional, so voxtop stays small for everyone else.

By contributing you agree that your work is shared under the [MIT licence](LICENSE) of this project.

## Be kind

Be patient and friendly, talk about the work and not the person, and assume good intentions. Questions from beginners are welcome.
