"""3D models: a tiny voxel sculpting kit, the built-in characters, and a triangle mesh type.

A model is a list of faces: (corners, rgb, material, normal or None). y is up and +z faces you.
"""
import math

BODY, EYE_TOP, EYE_LOW, GLOW = 0, 1, 2, 3


def rgb(h):
    return (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))


class Voxels:
    def __init__(self):
        self.v = {}

    def put(self, x, y, z, col, mat=BODY):
        self.v[x, y, z] = (col, mat)

    def ball(self, cx, cy, cz, rx, ry, rz, col, where=None):
        for x in range(int(cx - rx) - 1, int(cx + rx) + 2):
            for y in range(int(cy - ry) - 1, int(cy + ry) + 2):
                for z in range(int(cz - rz) - 1, int(cz + rz) + 2):
                    if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 + ((z - cz) / rz) ** 2 <= 1 and (not where or where(x, y, z)):
                        self.put(x, y, z, col)

    def box(self, x0, x1, y0, y1, z0, z1, col, mat=BODY):
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                for z in range(z0, z1 + 1):
                    self.put(x, y, z, col, mat)

    def face(self, x, y, col, mat=BODY):
        """Paint the front-most voxel at (x, y)."""
        zs = [k[2] for k in self.v if k[0] == x and k[1] == y]
        if zs:
            self.put(x, y, max(zs), col, mat)

    def eyes(self, dx, y, col=(28, 26, 44), wide=2, shine=True):
        for side in (-1, 1):
            for i in range(wide):
                x = side * (dx + i)
                self.face(x, y + 1, col, EYE_TOP)
                self.face(x, y, col, EYE_LOW)
            if shine:
                self.face(side * dx + (0 if side > 0 else -wide + 1), y + 1, (255, 255, 255), EYE_TOP)

    def mesh(self):
        """Only the faces you can see from outside."""
        sides = (((1, 0, 0), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))), ((-1, 0, 0), ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0))),
                 ((0, 1, 0), ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0))), ((0, -1, 0), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1))),
                 ((0, 0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))), ((0, 0, -1), ((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0))))
        near = [(a, b, c) for a in range(-2, 3) for b in range(-2, 3) for c in range(-2, 3) if 0 < a * a + b * b + c * c <= 6]
        out = []
        for (x, y, z), (col, mat) in self.v.items():
            open_ = [(d, quad) for d, quad in sides if (x + d[0], y + d[1], z + d[2]) not in self.v]
            if not open_:
                continue
            nx = ny = nz = 0  # the way out of the solid: smooth normals make round things look round
            for a, b, c in near:
                if (x + a, y + b, z + c) not in self.v:
                    nx, ny, nz = nx + a, ny + b, nz + c
            n = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
            for d, quad in open_:
                smooth = tuple(.7 * u / n + .3 * v for u, v in zip((nx, ny, nz), d))
                out.append((tuple((x + a - .5, y + b, z + c - .5) for a, b, c in quad), col, mat, smooth))
        return out


# ---------------------------------------------------------------- built-in characters (original designs)
def bit():
    """A small robot with a screen for a face."""
    m, shell, dark, trim, light = Voxels(), rgb("#e8ecf6"), rgb("#1a2036"), rgb("#8f9bb8"), rgb("#57e6ff")
    m.box(-4, 4, 2, 7, -3, 3, shell)
    m.box(-3, 3, 1, 1, -2, 2, trim)
    m.box(-1, 1, 4, 5, 3, 3, light, GLOW)
    for s in (-1, 1):
        m.box(min(s * 2, s * 3), max(s * 2, s * 3), 0, 0, -2, 3, trim)
        m.box(min(s * 5, s * 6), max(s * 5, s * 6), 3, 6, -1, 1, trim)
        m.box(s * 9, s * 9, 12, 15, -2, 2, light, GLOW)
    m.box(-2, 2, 8, 8, -2, 2, trim)
    m.box(-8, 8, 9, 18, -5, 5, shell)
    for x in (-8, 8):  # softer corners
        for y in (9, 18):
            for z in range(-5, 6):
                m.v.pop((x, y, z), None)
        for z in (-5, 5):
            for y in range(9, 19):
                m.v.pop((x, y, z), None)
    m.box(-6, 6, 11, 16, 5, 5, dark)
    for s in (-1, 1):
        for x in (3, 4):
            m.put(s * x, 14, 5, light, EYE_TOP)
            m.put(s * x, 13, 5, light, EYE_LOW)
    m.box(-1, 1, 11, 11, 5, 5, light, GLOW)
    m.box(0, 0, 19, 20, 0, 0, trim)
    m.box(-1, 1, 21, 22, -1, 1, light, GLOW)
    return m


def critter(main, belly, ear, inner, patch=None, tail=None):
    """Shared body for the cat and the fox. Without an ear colour the caller adds its own ears."""
    m = Voxels()
    m.ball(0, 5, -1, 5.4, 5.6, 4.6, main)
    m.ball(0, 4.5, 1, 3.6, 4.4, 3.6, belly, lambda x, y, z: z > 1)
    for s in (-1, 1):
        m.ball(s * 2.6, .8, 2.6, 1.9, 1.3, 2.2, belly)
        for i in range(5 if ear else 0):
            for x in range(3 + i // 2, 9 - i):
                m.put(s * x, 17 + i, 1, inner if x in (5, 6) and i in (1, 2) else ear)
                m.box(s * x, s * x, 17 + i, 17 + i, -1, 0, ear)
    t = tail or main
    for i in range(9):  # curled tail
        m.ball(5 + min(i, 4) * .7, 2.5 + i * .95, -4.5, 1.5, 1.3, 1.5, t if i < 6 else (belly if patch is None else patch))
    m.ball(0, 13.5, 0, 8.4, 6, 6, main)
    if patch:
        m.ball(4.5, 15.5, 1, 5, 5, 6, patch, lambda x, y, z: (x, y, z) in m.v and m.v[x, y, z][0] == main)
    return m


def mochi():
    """A calico cat."""
    m = critter(rgb("#fff3e2"), rgb("#ffffff"), rgb("#f7a35c"), rgb("#ff9db5"), patch=rgb("#f7a35c"))
    m.eyes(3, 13)
    m.face(0, 12, rgb("#ff7f9d"))
    for s in (-1, 1):
        m.face(s, 11, rgb("#b98a78"))
        m.face(s * 6, 11, rgb("#ffb3c4"))
        m.face(s * 5, 11, rgb("#ffb3c4"))
    return m


def ember():
    """A little fox with big ears."""
    red, cream, dark = rgb("#ff7a3d"), rgb("#fff1e0"), rgb("#4a2a33")
    m = critter(red, cream, None, None, tail=red)
    for s in (-1, 1):
        m.ball(s * 5.4, 10.3, 2.2, 2.7, 2.1, 3.2, cream)  # cheeks
        for i in range(8):  # tall ears, leaning outwards, with dark tips
            for x in range(3 + i // 2, 10 - i // 3):
                inside = 0 < i < 5 and 4 + i // 2 <= x <= 8 - i // 3
                m.box(s * x, s * x, 16 + i, 16 + i, -1, 0, dark if i > 5 else red)
                m.put(s * x, 16 + i, 1, dark if inside or i > 5 else red)
    m.ball(0, 10.6, 5, 2.6, 1.9, 3.6, cream)  # snout
    m.box(-1, 1, 12, 12, 7, 8, rgb("#2b2130"))
    m.eyes(4, 13)
    return m


def boo():
    """A friendly ghost."""
    m, w, low = Voxels(), rgb("#f1efff"), rgb("#cbc4ff")
    m.ball(0, 12, 0, 8, 9, 7, w, lambda x, y, z: y >= 11)
    for y in range(3, 12):
        m.ball(0, y, 0, 8, .9, 7, w if y > 5 else low)
    for x in range(-8, 9):
        for z in range(-7, 8):
            if (x / 8) ** 2 + (z / 7) ** 2 <= 1 and (x + 20) % 5 < 3:
                m.put(x, 2, z, low)
                if (x + 20) % 5 == 1:
                    m.put(x, 1, z, low)
    for s in (-1, 1):
        m.ball(s * 8.6, 10, 2, 1.8, 1.6, 1.8, w)
    m.eyes(3, 13)
    m.face(0, 10, rgb("#5b4d8c")); m.face(0, 9, rgb("#5b4d8c"))
    for s in (-1, 1):
        m.face(s * 5, 11, rgb("#ffb0d0")); m.face(s * 6, 11, rgb("#ffb0d0"))
    return m


def inky():
    """An octopus, always multitasking."""
    m, a, b, spot = Voxels(), rgb("#a678ff"), rgb("#7f55e0"), rgb("#d9c2ff")
    m.ball(0, 13, 0, 7.6, 7.4, 6.8, a)
    for i, (x, z) in enumerate(((-7, 3), (-3, 6), (3, 6), (7, 3), (-7, -3), (-3, -6), (3, -6), (7, -3))):
        for k in range(6):
            f = k / 5
            m.ball(x * (.55 + .55 * f), 6 - k * 1.05, z * (.55 + .55 * f), 1.6, 1.3, 1.6, a if k % 2 else b)
        m.ball(x * 1.25, 1.6, z * 1.2, 1.4, 1.2, 1.4, spot)
    for x, y in ((-3, 18), (2, 19), (5, 17)):
        m.face(x, y, spot)
    m.eyes(3, 12)
    m.face(-1, 10, b); m.face(0, 10, b); m.face(1, 10, b)
    return m


def pip():
    """A penguin with a scarf."""
    m, navy, white, beak, scarf = Voxels(), rgb("#3a4a7a"), rgb("#f7f9ff"), rgb("#ffb03a"), rgb("#ff5d6c")
    m.ball(0, 7, 0, 7, 7.4, 5.6, navy)
    m.ball(0, 6.4, 1.6, 5.2, 6.2, 4.8, white, lambda x, y, z: z > 1)
    m.ball(0, 15, 0, 7, 6, 5.8, navy)
    for s in (-1, 1):
        m.ball(s * 2.6, 14.2, 2, 3, 3.4, 4.3, white, lambda x, y, z: z > 2)
        m.ball(s * 7.4, 7.5, 0, 1.5, 4.2, 2.4, navy)
        m.ball(s * 3, .5, 2.6, 2.3, 1, 2.8, beak)
    m.ball(0, 10.4, 0, 6.6, 1.3, 5.8, scarf)
    m.box(3, 4, 6, 9, 5, 5, scarf)
    m.box(-1, 1, 12, 13, 6, 7, beak)
    m.eyes(2, 14, shine=False)
    return m


def lotl():
    """An axolotl with feathery gills."""
    m, pink, pale, gill = Voxels(), rgb("#ffb3cf"), rgb("#ffe3ee"), rgb("#e8447f")
    m.ball(0, 5, -1, 5, 5.4, 4.4, pink)
    m.ball(0, 4.6, 1, 3.6, 4.2, 3.4, pale, lambda x, y, z: z > 1)
    for i in range(10):  # tail with a fin
        m.ball(3 + i * .75, 2 + i * .3, -4 - i * .25, 1.6, 1.7 - i * .06, 1.3, pink)
        m.box(round(3 + i * .75), round(3 + i * .75), round(3.5 + i * .3), round(5 + i * .3), -5 - i // 4, -5 - i // 4, gill)
    for s in (-1, 1):
        m.ball(s * 2.8, .8, 2.4, 1.9, 1.3, 2.2, pink)
        m.ball(s * 5, 6.4, 2, 1.8, 1.3, 1.6, pink)
        for up, y in ((.75, 16), (.12, 13), (-.45, 10.5)):  # three gills on each side
            for i in range(6):
                m.ball(s * (7.6 + i * .95), y + up * i, -.5, 1.1, 1.15 if i < 5 else .8, 1.1, gill if i % 2 or i > 3 else pink)
    m.ball(0, 13, 0, 8.6, 5.4, 6, pink)
    m.eyes(5, 13)
    for x, y in ((-2, 11), (-1, 10), (0, 10), (1, 10), (2, 11)):
        m.face(x, y, rgb("#a83a68"))
    for s in (-1, 1):
        m.face(s * 6, 11, rgb("#ff86b0")); m.face(s * 5, 11, rgb("#ff86b0"))
    return m


def spike():
    """A cactus in a pot, never thirsty."""
    m, green, rib, pot, rim = Voxels(), rgb("#57c26e"), rgb("#3a9a58"), rgb("#d9794a"), rgb("#f0965f")
    for y in range(0, 6):
        m.ball(0, y, 0, 4.6 + y * .28, .9, 4.6 + y * .28, pot)
    m.ball(0, 6, 0, 7, .9, 7, rim); m.ball(0, 7, 0, 7, .9, 7, rim)
    m.ball(0, 7.6, 0, 5.8, .7, 5.8, rgb("#5a3d36"))
    m.ball(0, 15, 0, 5.8, 9, 5.4, green, lambda x, y, z: y > 7)
    for s, y in ((-1, 12), (1, 14)):
        for i in range(5):
            m.ball(s * (5 + i), y, 0, 1.8, 1.7, 1.8, green)
        for i in range(5):
            m.ball(s * 9.4, y + i, 0, 1.8, 1.7, 1.8, green)
    for (x, y, z), (col, _) in list(m.v.items()):
        if col == green and (x % 3 == 0 and y > 17 or z < 1 and (x + z) % 3 == 0):
            m.put(x, y, z, rib)
    m.eyes(2, 14)
    for x in (-1, 0, 1):
        m.face(x, 12, rgb("#1f5a38"))
    for s in (-1, 1):
        m.face(s * 4, 12, rgb("#ff9db5"))
    for x, z in ((-2, 0), (2, 0), (0, -2), (0, 2)):  # flower
        m.ball(x, 24.4, z, 2, 1.2, 2, rgb("#ff6fa5"))
    m.ball(0, 25.4, 0, 1.5, 1.1, 1.5, rgb("#ffd75e"))
    return m


def kip():
    """A baby dragon."""
    m, teal, belly, horn, wing = Voxels(), rgb("#35c3b1"), rgb("#ffe9b0"), rgb("#fff3d6"), rgb("#ff8f5a")
    m.ball(0, 5.5, -1, 5.6, 6, 4.8, teal)
    m.ball(0, 5, 1, 3.8, 4.8, 3.8, belly, lambda x, y, z: z > 1)
    for i in range(9):  # tail
        m.ball(4 + i * .8, 1.8 + max(0, i - 4) * .7, -3.5, 2 - i * .12, 1.7 - i * .1, 1.7 - i * .1, teal)
    m.ball(11.4, 5.6, -3.5, 1.5, 1.5, 1, wing)
    for s in (-1, 1):
        m.ball(s * 3, .8, 2.6, 2, 1.3, 2.4, teal)
        for i in range(8):  # wings
            m.box(min(s * (4 + i), s * (5 + i)), max(s * (4 + i), s * (5 + i)), 7 + i // 2 + (i % 3 == 0), 10 + i // 2 + min(i, 3), -5, -5, wing)
        for i in range(5):  # horns
            m.ball(s * (4 + i * .55), 18.4 + i, -1, 1.5 - i * .2, 1, 1.5 - i * .2, horn)
    m.ball(0, 14, 0, 7.6, 5.8, 6, teal)
    m.ball(0, 11.8, 4.4, 4.4, 2.5, 3.6, belly)
    for z in range(-6, 5, 2):  # crest
        m.box(0, 0, 18, 21 - abs(z) // 2, z, z, wing)
    for s in (-1, 1):
        m.face(s * 2, 13, rgb("#8a6a4a"))
        m.face(s * 6, 12, rgb("#ff9f8a"))
    m.eyes(4, 14)
    return m


def chibi(main, belly, head=(8.4, 6.2, 6.2), feet=None, arms=True):
    """A round little body with a big head; the head's middle is at height 13.5"""
    m = Voxels()
    m.ball(0, 5, -.5, 5.4, 5.4, 4.6, main)
    m.ball(0, 4.6, 1, 3.7, 4.2, 3.7, belly, lambda x, y, z: z > 1)
    for s in (-1, 1):
        m.ball(s * 2.8, .8, 2.4, 2, 1.3, 2.4, feet or main)
        if arms:
            m.ball(s * 5, 6, 1.8, 1.7, 1.5, 1.9, feet or main)
    m.ball(0, 13.5, 0, *head, main)
    return m


def cheeks(m, x, y, col="#ffa3b8", wide=2):
    for s in (-1, 1):
        for i in range(wide):
            m.face(s * (x + i), y, rgb(col))


def momo():
    """A bunny with one floppy ear."""
    m, fur, white, pink = chibi(rgb("#fbeef0"), rgb("#ffffff")), rgb("#fbeef0"), rgb("#ffffff"), rgb("#ffb0c6")
    for i in range(10):  # one ear up, one folded over
        m.ball(-3.8 - i * .12, 18.5 + i, -.5, 2.1 if 1 < i < 8 else 1.6, 1, 1.4, fur)
        if 1 < i < 8:
            m.box(-4 - (i > 5), -3 - (i > 5), 18 + i, 18 + i, 1, 1, pink)
    for i in range(5):
        m.ball(3.8, 18.5 + i, -.5, 2.1, 1, 1.4, fur)
    for i in range(6):
        m.ball(4.6 + i * .75, 23.4 - i * .85, .4, 1.7, 1.5, 1.4, fur)
    m.ball(9, 18.6, .8, 1.3, 1.5, 1.1, pink)
    m.ball(0, 3.4, -5.4, 2.4, 2.4, 2, white)  # tail
    m.ball(0, 11, 4.6, 2.8, 1.6, 2, white)
    m.face(0, 12, rgb("#ff7f9d"))
    m.eyes(4, 13)
    cheeks(m, 6, 11)
    return m


def bao():
    """A panda with a bamboo leaf."""
    white, black, leaf = rgb("#fbfbf7"), rgb("#33343f"), rgb("#6fcf6a")
    m = chibi(white, white, (8.8, 6.4, 6.2), feet=black)
    m.ball(0, 7.6, -.4, 5.6, 1.6, 4.8, black)
    for s in (-1, 1):
        m.ball(s * 6.4, 19, -.5, 2.6, 2.6, 1.7, black)
        for x, y in ((3, 12), (4, 12), (5, 12), (6, 12), (3, 13), (4, 13), (5, 13), (6, 13), (3, 14), (4, 14), (5, 14), (4, 11), (5, 11), (6, 11), (4, 15)):
            m.face(s * x, y, black)
        for y, mat in ((14, EYE_TOP), (13, EYE_LOW)):
            m.face(s * 4, y, rgb("#ffffff"), mat)
    m.box(-1, 1, 11, 11, 6, 6, rgb("#2b2b35"))
    m.box(0, 0, 19, 21, 0, 0, rgb("#4ea353"))
    for i in range(4):
        m.ball(1.4 + i, 21.4 + i * .5, 0, 1.2, .9, 1.3, leaf)
    cheeks(m, 7, 10, wide=1)
    return m


def yuzu():
    """A capybara, calm at any load, with a yuzu on its head."""
    fur, dark, light = rgb("#b5835a"), rgb("#7d5638"), rgb("#cda27a")
    m = Voxels()
    m.ball(0, 5.5, -2, 6.6, 6, 6.6, fur)
    m.ball(0, 5, 2, 4, 4.4, 3.4, light, lambda x, y, z: z > 2)
    for s in (-1, 1):
        m.ball(s * 3.4, .9, 2.8, 2, 1.4, 2.4, dark)
        m.ball(s * 6, 18, -2.6, 1.6, 1.7, 1.2, dark)
    m.ball(0, 13, 0, 7.4, 6, 6, fur)
    m.box(-4, 4, 9, 13, 3, 8, light)  # the famous square snout
    for x in (-4, 4):
        for y in (9, 13):
            m.box(x, x, y, y, 3, 8, light)
            m.v.pop((x, y, 8), None)
    m.box(-2, -2, 12, 12, 8, 8, dark); m.box(2, 2, 12, 12, 8, 8, dark)
    m.box(-1, 1, 10, 10, 8, 8, dark)
    m.eyes(4, 14)
    m.ball(0, 21.2, -.5, 3.1, 2.7, 3.1, rgb("#ffc233"))
    m.box(0, 0, 24, 24, 0, 0, rgb("#5b8f45")); m.box(1, 2, 24, 24, 0, 0, rgb("#6fbf58"))
    return m


def mame():
    """A shiba puppy with a green scarf."""
    tan, cream, dark = rgb("#eda35a"), rgb("#fff4e4"), rgb("#4a3438")
    m = chibi(tan, cream, (8.4, 6, 6), feet=cream)
    for s in (-1, 1):
        for i in range(5):
            for x in range(4 + i // 2, 9 - i // 2):
                m.box(s * x, s * x, 17 + i, 17 + i, -1, 1, tan)
                if 0 < i < 4 and 5 <= x <= 6:
                    m.put(s * x, 17 + i, 1, rgb("#ffd9c4"))
        m.ball(s * 5, 11, 2.6, 2.9, 2.5, 3.2, cream)
        m.face(s * 4, 16, cream); m.face(s * 3, 16, cream)
    m.ball(0, 10.8, 4.8, 3, 2, 2.6, cream)
    m.box(-1, 1, 12, 12, 7, 7, dark)
    m.face(0, 10, dark); m.face(1, 9, rgb("#ff7d90")); m.face(0, 9, rgb("#ff7d90"))
    for i in range(12):  # curled tail
        a = i * .5
        m.ball(2 + 2.6 * math.cos(a), 8 + 2.6 * math.sin(a), -5, 1.4, 1.4, 1.4, tan if i < 9 else cream)
    m.ball(0, 8.4, 0, 6, 1.2, 5.4, rgb("#3fbf8a"))
    m.eyes(4, 13)
    cheeks(m, 7, 11, wide=1)
    return m


def nibs():
    """A hamster saving a seed for later."""
    gold, white, pink = rgb("#f2b56b"), rgb("#fffaf0"), rgb("#ffb3bd")
    m = Voxels()
    m.ball(0, 9, 0, 8.8, 9, 7.2, gold)
    m.ball(0, 6.4, 1.2, 7, 6.6, 6.6, white, lambda x, y, z: z > 1)
    for s in (-1, 1):
        m.ball(s * 5.6, 17, -.4, 2.6, 2.5, 1.5, gold)
        m.ball(s * 5.6, 17, .8, 1.5, 1.5, .9, pink)
        m.ball(s * 5.4, 8.6, 3, 3.4, 2.7, 3.6, white)  # full cheeks
        m.ball(s * 3.2, .4, 3, 2, 1, 2.2, pink)
        m.ball(s * 2.6, 4.8, 7, 1.3, 1.1, 1.2, pink)
    for y in range(3, 8):  # the seed
        m.box(-(y < 6), (y < 6), y, y, 8, 9, rgb("#4b4450") if y % 2 else rgb("#efe6d8"))
    m.face(0, 10, rgb("#ff8597"))
    m.eyes(3, 11)
    cheeks(m, 6, 9)
    return m


def puddle():
    """A frog with a water lily."""
    green, pale, dark = rgb("#7fd36b"), rgb("#f1f7c9"), rgb("#3f8f4a")
    m = chibi(green, pale, (9, 5.4, 6.4), feet=rgb("#5fbb58"))
    m.ball(0, 11, 1.2, 7.4, 3, 5.8, pale, lambda x, y, z: z > 1 and y < 12)
    for s in (-1, 1):  # eyes on top
        m.ball(s * 5, 18.4, 1.4, 3, 2.9, 2.9, green)
        for x in (4, 5):
            m.put(s * x, 19, 4, rgb("#1c1a2c"), EYE_TOP)
            m.put(s * x, 18, 4, rgb("#1c1a2c"), EYE_LOW)
        m.put(4 if s > 0 else -5, 19, 4, rgb("#ffffff"), EYE_TOP)
    for x in range(-5, 6):
        m.face(x, 11 if abs(x) > 3 else 10, dark)
    m.ball(0, 19, -2.4, 4.6, 1.5, 4, rgb("#3f9c55"))  # the leaf
    m.ball(0, 21, -1.6, 2, 1.3, 2, rgb("#ff9ec4")); m.ball(0, 22.2, -1.6, 1.1, 1, 1.1, rgb("#ffe27a"))
    cheeks(m, 7, 12, wide=1)
    return m


def dot():
    """A duckling in a sailor hat."""
    yellow, pale, beak, navy = rgb("#ffd84f"), rgb("#fff0a8"), rgb("#ff9838"), rgb("#3e62b8")
    m = Voxels()
    m.ball(0, 5.2, -.6, 6, 5.2, 5.6, yellow)
    m.ball(0, 4.6, 1.4, 4.2, 4, 4.4, pale, lambda x, y, z: z > 1)
    for s in (-1, 1):
        m.ball(s * 2.6, .2, 2.6, 2.1, .9, 2.8, beak)
        m.ball(s * 6.2, 5.8, -.6, 1.4, 2.7, 3.2, rgb("#f7c22f"))
    for i in range(4):
        m.ball(0, 6 + i, -5.6 - i * .6, 2 - i * .4, 1.2, 1.5, yellow)
    m.ball(0, 13.4, 0, 7.6, 6.2, 6.2, yellow)
    m.ball(0, 11.6, 6, 3, 1.3, 2.6, beak)
    m.box(-2, 2, 11, 11, 7, 7, rgb("#e07a22"))
    m.ball(0, 19.2, -.4, 5.4, 1.1, 4.8, rgb("#ffffff")); m.ball(0, 20.4, -.4, 5, 1, 4.4, navy)
    m.ball(0, 21.6, -.4, 5.6, 1.2, 5, rgb("#ffffff")); m.ball(0, 23.2, -.4, 1.2, 1.1, 1.2, rgb("#ff6a6a"))
    m.eyes(4, 13)
    cheeks(m, 6, 11)
    return m


def fluff():
    """A sheep to count while the job runs."""
    wool, shade, face = rgb("#fffaf2"), rgb("#eadcd6"), rgb("#f6cdb8")
    m = Voxels()
    for x, y, z, r in ((0, 6, -.5, 5.4), (-4, 5, 1, 3.4), (4, 5, 1, 3.4), (-3, 8, 1.4, 3.2), (3, 8, 1.4, 3.2), (0, 4, 2.4, 3.6), (0, 7, 3, 3)):
        m.ball(x, y, z, r, r * .92, r * .9, wool if (x + y) % 2 else shade)
    for s in (-1, 1):
        m.ball(s * 3, .6, 2, 1.7, 1.5, 1.9, rgb("#8a6a72"))
        for i in range(5):
            m.ball(s * (7 + i * .8), 14.6 - i * .55, 0, 1.4, 1.5, 1.2, face if i < 4 else rgb("#ff9fb0"))
    m.ball(0, 13, .6, 6.8, 5.6, 5.6, face)
    for i in range(9):  # curls around the face
        a = math.pi * (i / 8 * 1.24 - .12)
        m.ball(6.6 * math.cos(a), 14.6 + 5 * math.sin(a), -.4, 2.5, 2.4, 3.6, wool if i % 2 else shade)
    m.ball(0, 19.6, 2, 2.8, 2.2, 2.6, wool)
    m.ball(0, 15, -3, 7, 6, 4, wool)
    m.eyes(3, 12)
    m.face(0, 11, rgb("#c9707f")); m.face(-1, 10, rgb("#a86470")); m.face(1, 10, rgb("#a86470"))
    cheeks(m, 5, 10, "#ff9fb0", 1)
    return m


def mori():
    """A mushroom from the forest background."""
    stem, cap, low, spot = rgb("#fff1dc"), rgb("#f0604f"), rgb("#f7cfae"), rgb("#fff8ee")
    m = Voxels()
    for y in range(0, 12):
        r = 6.4 - .14 * y if y > 1 else 5.6
        m.ball(0, y, 0, r, .9, r * .92, stem)
    m.ball(0, 12, 0, 10.4, 1.6, 9.4, low)
    m.ball(0, 12.6, 0, 11, 9.4, 10, cap, lambda x, y, z: y >= 13)
    for x, y, z, r in ((-5, 18, 6, 2.6), (3.5, 20, 4, 2.2), (7.6, 16, 4, 2.3), (-9, 15, 1, 2), (0, 15.4, 9, 1.9), (0, 21, -5, 2.6), (6, 17, -6, 2.4), (-6, 17, -6, 2.4)):
        for k, (c, _) in list(m.v.items()):
            if c == cap and (k[0] - x) ** 2 + (k[1] - y) ** 2 + (k[2] - z) ** 2 <= r * r * 1.5:
                m.put(*k, spot)
    for s in (-1, 1):
        m.ball(s * 6.6, 5, 1.4, 1.5, 1.2, 1.4, stem)
        m.ball(s * 2.6, .3, 3.6, 1.8, 1, 2, low)
    m.eyes(2, 7)
    m.face(0, 5, rgb("#b0584c"))
    cheeks(m, 4, 5)
    m.box(-9, -8, 1, 2, 3, 4, rgb("#69b95e")); m.box(-9, -9, 3, 4, 3, 3, rgb("#8fd67a"))
    return m


BUILTIN = {"bit": bit, "mochi": mochi, "ember": ember, "boo": boo, "inky": inky, "pip": pip,
           "lotl": lotl, "spike": spike, "kip": kip, "momo": momo, "bao": bao, "yuzu": yuzu,
           "mame": mame, "nibs": nibs, "puddle": puddle, "dot": dot, "fluff": fluff, "mori": mori}
