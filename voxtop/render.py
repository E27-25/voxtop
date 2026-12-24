"""Software 3D renderer: faces -> z-buffer -> terminal cells. No dependencies."""
import math

from .models import EYE_LOW, EYE_TOP, GLOW

# glyphs on a 2 x 4 pixel cell; bit = row * 2 + column
MASKS = [("▀", 0b00001111), ("▌", 0b01010101), ("▘", 0b00000101), ("▝", 0b00001010), ("▖", 0b01010000),
         ("▗", 0b10100000), ("▚", 0b10100101), ("▂", 0b11000000), ("▆", 0b11111100)]
MASKS = [(ch, [i for i in range(8) if m >> i & 1], [i for i in range(8) if not m >> i & 1]) for ch, m in MASKS]
LIGHT = (-.38, .52, .76)
EYE_LINE = (52, 44, 66)


PITCH = .20  # the camera looks down a little


def bounds(models):
    """(middle height, reach up, reach down, radius, foot radius) that fits every frame at every angle"""
    pts = {p for faces in models for q, *_ in faces for p in q}
    lo, hi = min(p[1] for p in pts), max(p[1] for p in pts)
    mid, c, s = (lo + hi) / 2, math.cos(PITCH), math.sin(PITCH)
    far = [(math.hypot(p[0], p[2]), p[1] - mid) for p in pts]
    return (mid, max(y * c + r * s for r, y in far), max(r * s - y * c for r, y in far), max(r for r, _ in far) or 1,
            max(r for r, y in far if y < (hi - lo) * .3 - (hi - lo) / 2 + 1e-6) or 1)


def scale(box, w, h):
    """(pixels per unit, x and y of the figure's middle). Leaves 2 pixels above to hop and 1 below."""
    _, up, down, radius, _ = box
    k = max(.001, min((w - 1.5) / radius, (4 * h - 4) / (up + down)))
    spare = 4 * h - 4 - k * (up + down)
    return k, w, 2.5 + spare * .6 + up * k


def ground(box, w, h):
    """Where the shadow goes: (x, y, x radius, y radius) in pixels"""
    k, ox, oy = scale(box, w, h)
    ry = max(1.6, box[4] * k * math.sin(PITCH) * 1.3)
    return ox, min(4 * h - ry * .7, oy + (box[2] - box[4] * math.sin(PITCH)) * k), min(w - .5, box[4] * k * 1.12), ry


def render(faces, box, w, h, yaw, pitch=PITCH, lift=0., shift=0., blink=False, glow=(90, 230, 255), tint=None):
    """Draw into w x h cells. Returns rows of 8-pixel lists; a pixel is an rgb tuple or None."""
    W, H, mid = 2 * w, 4 * h, box[0]
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    k, ox, oy = scale(box, w, h)
    ox, oy = ox + shift, oy - lift
    zb, px = [-1e9] * (W * H), [None] * (W * H)
    lx, ly, lz = LIGHT
    seen, eyes = {}, {}
    for quad, col, mat, smooth in faces:
        if mat in (EYE_TOP, EYE_LOW):
            eyes.setdefault(quad[0][0] + quad[2][0] > 0, []).append((quad, col, mat))
        p = []
        for v in quad:
            q = seen.get(v)
            if q is None:
                x, y, z = v[0] * cy + v[2] * sy, v[1] - mid, v[2] * cy - v[0] * sy
                q = seen[v] = (ox + x * k, oy - (y * cp - z * sp) * k, (y * sp + z * cp) * k)
            p.append(q)
        (ax, ay, az), (bx, by, bz), (cx, cy2, cz) = p[0], p[1], p[2]
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy2 - ay, cz - az
        area = ux * vy - uy * vx
        back = area >= 0  # y points down here, so a face seen from behind has a positive area
        if len(p) == 4 and back or abs(area) < 1e-6:  # voxel faces are closed: skip the ones turned away
            continue
        # shade
        if smooth:
            nx, ny, nz = smooth[0] * cy + smooth[2] * sy, smooth[1], smooth[2] * cy - smooth[0] * sy
            ny, nz = ny * cp - nz * sp, ny * sp + nz * cp
            if back:  # the inside of a thin or open surface
                nx, ny, nz = -nx, -ny, -nz
        else:
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, area
            n = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
            if nz < 0:
                nx, ny, nz = -nx, -ny, -nz
            nx, ny, nz = nx / n, -ny / n, nz / n
        if mat == GLOW:
            col, s = glow, 1.06
        else:
            if mat in (EYE_TOP, EYE_LOW):
                col = None  # filled in below with the skin around it; the eye itself is stamped on last
            s = .52 + .54 * max(0., nx * lx + ny * ly + nz * lz) + .10 * ny + .10 * max(0., 1 - nz) ** 2
        if col is not None:
            r, g, b = col
            if tint:
                r, g, b = r + (tint[0] - r) * tint[3], g + (tint[1] - g) * tint[3], b + (tint[2] - b) * tint[3]
            shade = (min(255, int(r * s)), min(255, int(g * s)), min(255, int(b * s)))
        else:
            shade = "lid"
        xs, ys = [q[0] for q in p], [q[1] for q in p]
        x0, x1 = max(0, math.ceil(min(xs) - .5)), min(W - 1, math.floor(max(xs) - .5))
        y0, y1 = max(0, math.ceil(min(ys) - .5)), min(H - 1, math.floor(max(ys) - .5))
        inv, quadlike = 1 / area, len(p) == 4
        for y in range(y0, y1 + 1):
            qy = y + .5 - ay
            for x in range(x0, x1 + 1):
                qx = x + .5 - ax
                s1, t1 = (qx * vy - qy * vx) * inv, (ux * qy - uy * qx) * inv  # q = s1*u + t1*v
                if quadlike:  # parallelogram a, b, c, d: v = u + (d - a)
                    if not (-.001 <= t1 <= 1.001 and -.001 <= s1 + t1 <= 1.001):
                        continue
                elif s1 < 0 or t1 < 0 or s1 + t1 > 1:
                    continue
                z, i = az + s1 * uz + t1 * vz, y * W + x
                if z > zb[i]:
                    zb[i], px[i] = z, shade
    for i, c in enumerate(px):
        if c == "lid":
            j = i - W
            while j >= 0 and px[j] == "lid":
                j -= W
            px[i] = px[j] if j >= 0 and px[j] else EYE_LINE
    if eyes and cy * cp > .3:
        stamp(px, W, H, eyes, blink, glow, lambda x, y, z: (
            ox + (x * cy + z * sy) * k, oy - ((y - mid) * cp - (z * cy - x * sy) * sp) * k), k)
    return [[[px[(4 * r + a) * W + 2 * c + b] for a in range(4) for b in (0, 1)] for c in range(w)] for r in range(h)]


def stamp(px, W, H, eyes, blink, glow, project, k):
    """Draw the eyes last, both alike and on whole cells across and half cells down, so they never look chipped."""
    spots = []
    for side in sorted(eyes):
        pts = [p for quad, _, _ in eyes[side] for p in quad]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        spots.append((project((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(p[2] for p in pts)),
                      max(xs) - min(xs), max(ys) - min(ys)))
    wide = 2 * max(1, round(max(s[1] for s in spots) * k * .46))
    tall = 2 * max(1, round(max(s[2] for s in spots) * k / 2))
    top = 2 * round((sum(s[0][1] for s in spots) / len(spots) - tall / 2) / 2)
    left = [2 * round((s[0][0] - wide / 2) / 2) for s in spots]
    if len(left) == 2 and left[1] - left[0] < wide + 2:  # keep them apart
        left[1] = left[0] + wide + 2
    cols = [col for side in eyes for _, col, mat in eyes[side] if mat == EYE_LOW]
    ink = min(cols, key=sum) if cols else EYE_LINE
    lit = sum(ink) > 420  # eyes on a screen
    shine = not lit and wide > 2 and tall > 2 and any(sum(c) > 700 for side in eyes for _, c, _ in eyes[side])
    for x0 in left:
        for y in range(max(0, top), min(H, top + tall)):
            for x in range(max(0, x0), min(W, x0 + wide)):
                if px[y * W + x] is None or blink and y < top + tall - 2:
                    continue
                px[y * W + x] = ((glow if lit else EYE_LINE) if blink else
                                 (255, 255, 255) if shine and y < top + 2 and x < x0 + 2 else ink)


def cell(pixels, paper):
    """Best (glyph, ink, paper) for 8 pixels; empty pixels show the card behind."""
    if not any(pixels):
        return " ", paper, paper
    p = [c or paper for c in pixels]
    if all(c == p[0] for c in p):
        return " ", p[0], p[0]
    best, pick = -1, None
    for ch, a, b in MASKS:
        r = g = l = R = G = L = 0
        for i in a:
            c = p[i]
            r += c[0]; g += c[1]; l += c[2]
        for i in b:
            c = p[i]
            R += c[0]; G += c[1]; L += c[2]
        n, m = len(a), len(b)
        score = (r * r + g * g + l * l) / n + (R * R + G * G + L * L) / m
        if score > best:
            best, pick = score, (ch, (r // n, g // n, l // n), (R // m, G // m, L // m))
    return pick
