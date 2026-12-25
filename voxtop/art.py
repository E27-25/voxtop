"""Turn art into avatars: decode pictures and 3D files, from a path or a link.

Pictures become puffy voxel figures; GLB / VRM / OBJ / STL files keep their shape, simplified to
terminal size. PNG and GIF are decoded here; JPEG, WebP and BMP need Pillow or ffmpeg.

Everything read here is untrusted. load() therefore works in a child process with a time and memory
limit; sizes are checked before anything is allocated, and nothing from a file is ever executed.
"""
import http.client, io, ipaddress, json, math, os, re, shutil, signal, socket, struct, subprocess, sys
import urllib.parse, urllib.request, zlib

from .models import BODY, Voxels

MAX_BYTES, MAX_PIXELS, MAX_TRIANGLES = 40 << 20, 4096 * 4096, 1000000
MAX_FRAMES, MAX_WORK = 24, 60000000  # frames kept, and pixels looked at, in one animation
MAX_PACKED = 24 << 20                # size of a converted avatar
SECONDS, MEMORY = 60, 1 << 30        # limits for one conversion
GRID = 30                            # a picture is about this many voxels wide or tall
FACES = 5000                         # a 3D file is simplified to about this many triangles


class ArtError(Exception):
    """A problem worth telling the user about in one sentence."""
    def __init__(self, text):  # the text may quote a server or a file: no control characters
        super().__init__("".join(c if c.isprintable() else "?" for c in str(text))[:300])


class Clip(list):
    """Animation frames, each a list of faces, and how long one round takes."""
    def __init__(self, frames, seconds=0.):
        super().__init__(frames)
        self.seconds = seconds or len(self) / 8
        self.hd = None  # the real picture, see hd.py


# ---------------------------------------------------------------- fetching
def private(host):
    """Does this name lead into the local machine or network?"""
    try:
        return any(not ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in socket.getaddrinfo(host, None))
    except (OSError, ValueError):
        return False  # unknown here; perhaps a proxy resolves it


def check_hop(old, new):
    """The user may link anywhere, but a public site must not send us to an address inside the network."""
    a, b = urllib.parse.urlsplit(old), urllib.parse.urlsplit(new)
    if b.scheme not in ("http", "https"):
        raise ArtError("the link redirects somewhere unsupported")
    if a.hostname != b.hostname and private(b.hostname) and not private(a.hostname):
        raise ArtError("the link redirects to a private network address")


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_hop(req.full_url, newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url):
    """(bytes, content type, final address). Speaks http and https only: no file:, ftp: or data:."""
    p, safe = urllib.parse.urlsplit(url), "/%:@!$&'()*+,;=~"
    url = urllib.parse.urlunsplit(p._replace(path=urllib.parse.quote(p.path, safe), query=urllib.parse.quote(p.query, safe + "?[]"), fragment=""))
    web = urllib.request.OpenerDirector()
    for h in (urllib.request.ProxyHandler, urllib.request.HTTPHandler, urllib.request.HTTPSHandler, Redirects,
              urllib.request.HTTPDefaultErrorHandler, urllib.request.HTTPErrorProcessor, urllib.request.UnknownHandler):
        web.add_handler(h())
    web.addheaders = [("User-Agent", "voxtop"), ("Accept", "image/png,image/gif,image/*;q=0.8,*/*;q=0.5")]
    try:
        with web.open(url, timeout=20) as r:
            data, kind, final = r.read(MAX_BYTES + 1), r.headers.get_content_type(), r.geturl()
    except urllib.request.HTTPError as e:
        raise ArtError(f"could not download it (the server answered {e.code})")
    except (OSError, ValueError, http.client.HTTPException) as e:
        if isinstance(getattr(e, "reason", e), socket.gaierror):
            raise ArtError("cannot find that website; check the link and your internet connection")
        raise ArtError(f"could not download it ({getattr(e, 'reason', '') or type(e).__name__})")
    if len(data) > MAX_BYTES:
        raise ArtError("the download is larger than 40 MB")
    return data, kind, final


def read_file(path):
    path = os.path.expanduser(path)
    if not os.path.isfile(path):  # also refuses pipes and devices, which might never end
        raise ArtError(f"no such file: {path}")
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise ArtError(f"could not read the file ({e.strerror})")
    if len(data) > MAX_BYTES:
        raise ArtError("the file is larger than 40 MB")
    return data


def is_link(src):
    return re.match(r"https?://", src, re.I)


def fetch(src):
    """(bytes, address) of a link or file. A web page is followed once, to its preview picture."""
    if not is_link(src):
        if "://" in src or src[:5].lower() == "data:":
            raise ArtError("only http and https links are supported")
        return read_file(src), src
    m = re.match(r"https?://github\.com/([^/]+/[^/]+)/blob/([^?#]+)", src, re.I)
    if m:
        src = f"https://raw.githubusercontent.com/{m[1]}/{m[2]}"
    data, kind, final = download(src)
    if kind == "text/html" and data.lstrip()[:1] == b"<":
        page = data[:1 << 20].decode("utf-8", "ignore")
        for tag in re.findall(r"<meta\b[^<>]{0,2000}>", page, re.I):
            u = re.search(r"content=[\"']([^\"']+)", tag, re.I)
            if u and re.search(r"(og|twitter):image[\"']", tag, re.I):
                url = urllib.parse.urljoin(final, u[1].replace("&amp;", "&"))
                check_hop(final, url)
                data, kind, final = download(url)
                if kind != "text/html":
                    return data, final
                break
        raise ArtError("that link is a web page without a preview picture; use the direct link to the image or model")
    return data, final


def beside(address, name):
    """A file next to a model, such as its material list. Never leaves the folder of the model."""
    name = os.path.basename(name.replace("\\", "/"))
    if name in ("", ".", ".."):
        raise ArtError("bad file name")
    if is_link(address):
        return download(urllib.parse.urljoin(address, "./" + urllib.parse.quote(name)))[0]
    return read_file(os.path.join(os.path.dirname(os.path.abspath(os.path.expanduser(address))), name))


# ---------------------------------------------------------------- pictures: every decoder yields (width, height, RGBA bytes, seconds)
def check_size(w, h):
    if not 0 < w * h <= MAX_PIXELS or w < 0:
        raise ArtError("the picture is too large (at most 16 megapixels)" if w * h else "the picture is empty")


def png(data):
    pos, idat, pal, trns, head = 8, [], b"", b"", None
    while pos + 8 <= len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            pal = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if not head:
        raise ArtError("the PNG file is damaged")
    w, h, depth, ctype, _, _, lace = head
    check_size(w, h)
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if not ch or depth not in {0: (1, 2, 4, 8, 16), 3: (1, 2, 4, 8)}.get(ctype, (8, 16)):
        raise ArtError("the PNG file is damaged")
    # colour of every grey level or palette entry
    top, table = (1 << min(depth, 8)) - 1, []
    key = struct.unpack(f">{ch}H", trns[:2 * ch]) if ctype in (0, 2) and len(trns) >= 2 * ch else None
    if key and depth == 16:
        key = tuple(k >> 8 for k in key)
    if ch == 1:
        for v in range(top + 1):
            if ctype == 3:
                table.append((pal[3 * v:3 * v + 3] + b"\0\0\0")[:3] + bytes((trns[v] if v < len(trns) else 255,)))
            else:
                table.append(bytes((v * 255 // top,)) * 3 + (b"\0" if key == (v,) else b"\xff"))
    # an interlaced file holds seven small pictures: (first x, first y, step x, step y)
    passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)) if lace else ((0, 0, 1, 1),)
    parts = [(x, y, dx, dy, (w - x + dx - 1) // dx, (h - y + dy - 1) // dy) for x, y, dx, dy in passes]
    size = sum(((pw * ch * depth + 7) // 8 + 1) * ph for *_, pw, ph in parts if pw > 0 and ph > 0)
    raw, pos = zlib.decompressobj().decompress(b"".join(idat), size), 0  # never unpacks more than the picture needs
    if len(raw) < size:
        raise ArtError("the PNG file is damaged")
    out, bpp = bytearray(4 * w * h), max(1, ch * depth // 8)
    canvas = memoryview(out).cast("I")
    for x0, y0, dx, dy, pw, ph in parts:
        if pw <= 0 or ph <= 0:
            continue
        stride = (pw * ch * depth + 7) // 8
        prev = bytearray(stride)
        for y in range(y0, h, dy):
            f, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + stride])
            pos += 1 + stride
            if f == 1:
                for i in range(bpp, stride):
                    line[i] = (line[i] + line[i - bpp]) & 255
            elif f == 2:
                line = bytearray([(a + b) & 255 for a, b in zip(line, prev)])
            elif f == 3:
                for i in range(stride):
                    line[i] = (line[i] + ((line[i - bpp] if i >= bpp else 0) + prev[i]) // 2) & 255
            elif f == 4:
                for i in range(stride):
                    a, b, c = (line[i - bpp], prev[i], prev[i - bpp]) if i >= bpp else (0, prev[i], 0)
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            prev = line
            if depth == 16:
                line = line[::2]
            elif depth < 8:
                line = [line[i * depth // 8] >> (8 - depth - i * depth % 8) & top for i in range(pw)]
            if ch == 1:
                rgba = b"".join([table[v] for v in line])
            elif ch == 4:
                rgba = line
            else:
                rgba = bytearray(b"\xff" * (4 * pw))
                for c, at in enumerate((0, 1, 2) if ch == 3 else (0, 0, 0, 1)):
                    rgba[c::4] = line[at::ch]
                if key:
                    rgba[3::4] = bytes([0 if c == key else 255 for c in zip(line[::3], line[1::3], line[2::3])])
            canvas[y * w + x0:(y + 1) * w:dx] = memoryview(rgba).cast("I")
    canvas.release()
    yield w, h, bytes(out), 0


def lzw(body, least, want):
    """Unpack the pixels of one GIF frame, never more than wanted."""
    if not 1 <= least <= 8:
        raise ArtError("the GIF file is damaged")
    reset, end = 1 << least, (1 << least) + 1
    words = [bytes((i,)) for i in range(reset)] + [b"", b""]
    size, last, bits, have, out = least + 1, None, 0, 0, bytearray()
    for byte in body:
        bits |= byte << have
        have += 8
        while have >= size:
            code = bits & (1 << size) - 1
            bits >>= size
            have -= size
            if code == reset:
                del words[end + 1:]
                size, last = least + 1, None
                continue
            if code == end or len(out) >= want:
                return out[:want]
            if code < len(words):
                word = words[code]
            elif last:
                word = last + last[:1]
            else:
                raise ArtError("the GIF file is damaged")
            out += word
            if last is not None and len(words) < 4096:
                words.append(last + word[:1])
                if len(words) == 1 << size and size < 12:
                    size += 1
            last = word
    return out[:want]


def gif(data):
    w, h, flags = struct.unpack("<HHB", data[6:11])
    check_size(w, h)
    pos, table = 13, b""

    def blocks(p):
        out = bytearray()
        while p < len(data) and data[p]:  # a file cut short still shows what is there
            out += data[p + 1:p + 1 + data[p]]
            p += data[p] + 1
        return out, p + 1

    def colours(flags, p):
        n = 3 << (flags & 7) + 1 if flags & 128 else 0
        return data[p:p + n], p + n
    table, pos = colours(flags, pos)
    canvas, clear, dispose, delay = bytearray(4 * w * h), -1, 0, 0
    while pos < len(data) and data[pos] in b"!,":
        if data[pos] == 0x21:
            kind = data[pos + 1]
            body, pos = blocks(pos + 2)
            if kind == 0xF9 and len(body) >= 4:
                dispose, delay, clear = body[0] >> 2 & 7, body[1] | body[2] << 8, body[3] if body[0] & 1 else -1
            continue
        x0, y0, fw, fh, fl = struct.unpack("<HHHHB", data[pos + 1:pos + 10])
        check_size(fw, fh)
        pal, pos = colours(fl, pos + 10)
        pal = (pal or table).ljust(768, b"\0")
        ink = [pal[3 * i:3 * i + 3] + b"\xff" for i in range(256)]
        least = data[pos]
        body, pos = blocks(pos + 1)
        out = lzw(body, least, fw * fh)
        before = bytes(canvas) if dispose == 3 else None
        rows = [*range(0, fh, 8), *range(4, fh, 8), *range(2, fh, 4), *range(1, fh, 2)] if fl & 64 else range(fh)
        for r, y in enumerate(rows):
            row = out[r * fw:r * fw + min(fw, w - x0)] if x0 < w and y0 + y < h else b""
            at = 4 * ((y0 + y) * w + x0)
            if clear < 0 or clear not in row:
                canvas[at:at + 4 * len(row)] = b"".join([ink[v] for v in row])
            else:
                for i, v in enumerate(row):
                    if v != clear:
                        canvas[at + 4 * i:at + 4 * i + 4] = ink[v]
        yield w, h, bytes(canvas), (delay if delay > 1 else 10) / 100
        if dispose == 2:
            for y in range(y0, min(h, y0 + fh)):
                n = 4 * max(0, min(fw, w - x0))
                canvas[4 * (y * w + x0):4 * (y * w + x0) + n] = bytes(n)
        elif before:
            canvas[:] = before
        clear, dispose, delay = -1, 0, 0


def with_pillow(data):
    from PIL import Image, ImageOps, ImageSequence
    im = Image.open(io.BytesIO(data))  # only reached for the five formats that pictures() lets through
    check_size(*im.size)
    for f in ImageSequence.Iterator(im):
        sec = (f.info.get("duration") or 100) / 1000
        f = ImageOps.exif_transpose(f).convert("RGBA")
        yield (*f.size, f.tobytes(), sec)


def with_ffmpeg(data, fmt):
    """One still frame, scaled down and handed over as a plain PNG."""
    cmd = ["ffmpeg", "-v", "error", "-threads", "1", "-protocol_whitelist", "pipe", "-max_pixels", str(MAX_PIXELS), "-f", fmt + "_pipe", "-i", "pipe:0",
           "-frames:v", "1", "-vf", "scale='min(512,iw)':'min(512,ih)':force_original_aspect_ratio=decrease,format=rgba",
           "-threads", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"]
    try:
        r = subprocess.run(cmd, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        raise ArtError("ffmpeg could not read that picture")
    if r.returncode or r.stdout[:4] != b"\x89PNG":
        raise ArtError("the picture is damaged or uses something unsupported")
    yield from png(r.stdout)


def native(w, h, px):
    """How many times pixel art was enlarged (1 if it was not)."""
    g, row = math.gcd(w, h), 4 * w
    dots = memoryview(px).cast("I")
    if px == px[:4] * (w * h):
        return 1
    for y in range(0, h, max(1, h // 60)):
        line = dots[y * w:(y + 1) * w].tolist()
        for x in range(1, w):
            if line[x] != line[x - 1] and x % g:
                g = math.gcd(g, x)
        if g == 1:
            return 1
    for y in range(1, h):
        if y % g and px[y * row:(y + 1) * row] != px[(y - 1) * row:y * row]:
            g = math.gcd(g, y)
    return g


def pictures(data, limit=256):
    """Decode, keep at most MAX_FRAMES evenly spread frames, and shrink them. -> [(w, h, RGBA)], seconds"""
    fmt = ("png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "gif" if data[:4] == b"GIF8" else "jpeg" if data[:3] == b"\xff\xd8\xff" else
           "webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else "bmp" if data[:2] == b"BM" else None)
    if not fmt:
        raise ArtError("unknown file type; use PNG, GIF, JPEG, WebP, GLB, VRM, OBJ or STL")
    ways, big = [], fmt == "png" and len(data) > 24 and struct.unpack(">I", data[16:20])[0] * struct.unpack(">I", data[20:24])[0] > 6000000
    try:
        import PIL  # noqa: F401
        ways.append(with_pillow)
    except ImportError:
        pass
    if fmt in ("png", "gif"):
        ways.append(png if fmt == "png" else gif)
    if fmt != "gif" and shutil.which("ffmpeg"):  # quicker than our own decoder for a huge PNG
        ways.insert(len(ways) - 1 if big else len(ways), lambda d: with_ffmpeg(d, fmt))
    if not ways:
        raise ArtError("JPEG, WebP and BMP need Pillow or ffmpeg; or use a PNG or GIF")
    problem = None
    for way in ways:
        keep, every, factor, seconds, work = [], 1, 0, 0., 0
        try:
            for i, (w, h, px, sec) in enumerate(way(data)):
                factor = factor or (native(w, h, px) if max(w, h) > 32 else 1)
                if factor == 1 or max(w, h) / factor < 8:
                    factor = max(1, -(-max(w, h) // limit))
                seconds += sec
                if i % every == 0:
                    if factor > 1:  # take the middle pixel of every block; averaging comes later
                        dots, half = memoryview(px).cast("I"), factor // 2
                        px = b"".join([dots[y * w + half:(y + 1) * w:factor].tobytes() for y in range(half, h, factor)])
                        w, h = len(range(half, w, factor)), len(range(half, h, factor))
                    keep.append((w, h, px))
                if len(keep) > 2 * MAX_FRAMES:
                    keep, every = keep[::2], every * 2
                work += w * h * factor * factor + 5000
                if work > MAX_WORK:
                    break
        except ArtError as e:
            problem = e
        except MemoryError:
            raise
        except Exception as e:  # a decoder may fail in any way on a damaged file
            problem = ArtError(f"the picture is damaged ({type(e).__name__})")
        if keep:  # a damaged end still leaves the frames before it
            return keep[::-(-len(keep) // MAX_FRAMES)], seconds
    raise problem or ArtError("the picture is empty")


# ---------------------------------------------------------------- picture -> voxel figure
def lifted(colours):
    """Dark figures vanish on a dark terminal: raise them, keeping the hue. Small dark details stay crisp."""
    lum = [.30 * c[0] + .59 * c[1] + .11 * c[2] for c in colours]
    floor = 62 if sum(1 for v in lum if v < 62) > .2 * len(lum) else 26
    return [tuple(min(255, int(v + max(0, floor - l) * k)) for v, k in zip(c, (.95, .98, 1.2))) for c, l in zip(colours, lum)]


def cutout(w, h, px):
    """(alpha mask, is it a figure). A plain backdrop is removed from the edges inwards."""
    alpha = bytearray(px[3::4])
    if sum(1 for a in alpha if a < 100) > .02 * w * h:
        return alpha, True
    corners = [px[4 * i:4 * i + 3] for i in (0, w - 1, (h - 1) * w, h * w - 1)]
    r, g, b = corners[0]
    near = 48 if r + g + b > 150 else 20  # dark figures on black need a finer eye

    def like(c):
        return abs(c[0] - r) + abs(c[1] - g) + abs(c[2] - b) < near
    if not all(map(like, corners)):
        return alpha, False
    todo = [i for i in range(w * h) if i < w or i >= w * (h - 1) or i % w in (0, w - 1)]
    gone = []
    while todo:
        i = todo.pop()
        if alpha[i]:
            if not like(px[4 * i:4 * i + 3]):
                continue
            alpha[i] = 0
            gone.append(i)
            x = i % w
            if x:
                todo.append(i - 1)
            if x < w - 1:
                todo.append(i + 1)
            if i >= w:
                todo.append(i - w)
            if i < w * (h - 1):
                todo.append(i + w)
    if min(w, h) > 100:  # the soft rim still carries the backdrop colour: drop one more pixel
        for i in gone:
            for j in (i - 1, i + 1, i - w, i + w):
                if 0 <= j < w * h:
                    alpha[j] = 0
    if sum(1 for a in alpha if a) > .04 * w * h:
        return alpha, bool(gone)
    return bytearray(b"\xff" * (w * h)), False


def voxelise(frames):
    """Each picture becomes a figure that is thickest in the middle, like a plush toy."""
    cuts = [cutout(*f) for f in frames]
    solid = not any(figure for _, figure in cuts)
    boxes = []
    for (w, h, _), (alpha, _) in zip(frames, cuts):
        ys = [y for y in range(h) if max(alpha[y * w:(y + 1) * w]) > 100]
        xs = [x for x in range(w) if max(alpha[x::w]) > 100]
        if ys and xs:
            boxes.append((xs[0], ys[0], xs[-1] + 1, ys[-1] + 1))
    if not boxes:
        raise ArtError("the picture is completely transparent")
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    wide, tall = max(b[2] for b in boxes) - x0, max(b[3] for b in boxes) - y0
    step = max(1., max(wide, tall) / GRID)
    if step < 3 and max(wide, tall) / round(step) <= GRID * 1.2:
        step = round(step)  # whole pixels keep pixel art crisp
    gw, gh = math.ceil(wide / step - 1e-6), math.ceil(tall / step - 1e-6)
    spans = [[range(int(o + g * step), max(int(o + g * step) + 1, int(o + (g + 1) * step))) for g in range(n)] for o, n in ((x0, gw), (y0, gh))]
    out = []
    for (w, h, px), (alpha, _) in zip(frames, cuts):
        grid = {}
        for gy, ys in enumerate(spans[1]):
            for gx, xs in enumerate(spans[0]):
                r = g = b = n = 0
                for y in ys:
                    for i in range(y * w + xs[0], y * w + min(w, xs[-1] + 1)) if y < h else ():
                        if alpha[i] > 100:
                            r, g, b, n = r + px[4 * i], g + px[4 * i + 1], b + px[4 * i + 2], n + 1
                if n and n >= .42 * len(xs) * len(ys):
                    grid[gx, gy] = (r // n, g // n, b // n)
        if not solid:
            grid = dict(zip(grid, lifted(list(grid.values()))))
        m = Voxels()
        rim = [(x, y) for x in range(-1, gw + 1) for y in range(-1, gh + 1) if (x, y) not in grid
               and ((x - 1, y) in grid or (x + 1, y) in grid or (x, y - 1) in grid or (x, y + 1) in grid)]
        for (x, y), col in grid.items():
            deep = 1
            if not solid:  # rounder and thicker the further away the outline is
                deep = int(1.55 * math.sqrt(min((x - a) ** 2 + (y - b) ** 2 for a, b in rim) ** .5 - .6))
            for z in range(-deep, deep + 1):
                m.put(x - gw // 2, gh - 1 - y, z, col)
        if solid:  # a photo: give it a frame
            for x in range(-1, gw + 1):
                for y in range(-1, gh + 1):
                    if x in (-1, gw) or y in (-1, gh):
                        for z in (-1, 0, 1, 2):
                            m.put(x - gw // 2, y, z, (236, 238, 246))
        if m.v:
            out.append(m.mesh())
    if not out:
        raise ArtError("nothing recognisable is left of that picture at terminal size")
    return out


# ---------------------------------------------------------------- 3D files -> triangles
# A triangle is (corners, paint); paint is None or (linear rgb, texture, uv of corners, colours of corners, cut out?)
LINEAR = [(i / 255) ** 2.2 for i in range(256)]
SPOTS = ((1 / 3, 1 / 3, 1 / 3), (.7, .15, .15), (.15, .7, .15), (.15, .15, .7), (.45, .45, .1), (.1, .45, .45), (.45, .1, .45))


def linear(c):
    return tuple(max(0., min(1., float(v))) ** 2.2 for v in c)


def look(paint, spots):
    """Colours of a triangle at some spots; see-through ones are left out."""
    base, tex, uv, tints, cut = paint
    if not tex and not tints:
        return [base]
    out = []
    for a, b, c in spots:
        r, g, bl = base
        if tex:
            w, h, px = tex
            u, v = (a * uv[0][i] + b * uv[1][i] + c * uv[2][i] for i in (0, 1))
            j = 4 * (min(h - 1, int(v % 1 * h)) * w + min(w - 1, int(u % 1 * w)))
            if cut and px[j + 3] < 110:
                continue
            r, g, bl = r * LINEAR[px[j]], g * LINEAR[px[j + 1]], bl * LINEAR[px[j + 2]]
        if tints:
            t = [a * p + b * q + c * s for p, q, s in zip(*tints)]
            r, g, bl = r * t[0], g * t[1], bl * t[2]
        out.append((r, g, bl))
    return out


def split(paint, i, j):
    """Paint at the middle of the edge between corners i and j."""
    base, tex, uv, tints, cut = paint
    mid = lambda v: v and tuple((a + b) / 2 for a, b in zip(v[i], v[j]))
    return mid(uv), mid(tints)


def swap(paint, k, new):
    """The same paint with corner k replaced."""
    base, tex, uv, tints, cut = paint
    uv, tints = ([new[n] if q == k else c for q, c in enumerate(v)] if v else None for n, v in enumerate((uv, tints)))
    return base, tex, uv, tints, cut


def build(tris, turn=True):
    """Scale to 22 units, bake textures into face colours, and merge what is finer than a terminal pixel."""
    tris = [t for t in tris if all(-1e30 < v < 1e30 for p in t[0] for v in p)]  # also drops NaN
    if not tris:
        raise ArtError("the 3D file contains no usable triangles")
    axes = [[p[i] for t in tris for p in t[0]] for i in range(3)]
    lo, hi = [min(a) for a in axes], [max(a) for a in axes]
    del axes
    size = max(b - a for a, b in zip(lo, hi))
    if not size > 0:
        raise ArtError("the 3D file contains no usable triangles")
    x0, y0, z0, k = (lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2, 22 / size
    # something long that points at the viewer is hard to recognise: show it at an angle
    a = 1. if turn and hi[2] - lo[2] > 1.5 * (hi[0] - lo[0]) else 0.
    co, si = math.cos(a) * k, math.sin(a) * k

    def place(p):
        x, z = p[0] - x0, p[2] - z0
        return x * co + z * si, (p[1] - y0) * k, z * co - x * si
    spots = SPOTS if len(tris) < 30000 else SPOTS[:1]
    todo, small, plain = [(tuple(map(place, t)), paint) for t, paint in tris], [], True
    room = 2 * FACES
    del tris
    while todo:
        t, paint = todo.pop()
        if paint:
            seen = look(paint, spots)
            if not seen:
                continue
            col = [sum(c[i] for c in seen) / len(seen) for i in range(3)]
            plain = False
            if room > 0 and len(seen) > 1 and max(abs(c[i] - col[i]) for c in seen for i in range(3)) > .06:
                e, i, j = max((math.dist(t[i], t[j]), i, j) for i, j in ((0, 1), (1, 2), (2, 0)))
                if e > .8:  # a large face with a picture on it: cut the longest edge in two
                    room, new, mid = room - 1, split(paint, i, j), tuple((a + b) / 2 for a, b in zip(t[i], t[j]))
                    for q in (i, j):
                        todo.append((tuple(mid if n == q else p for n, p in enumerate(t)), swap(paint, q, new)))
                    continue
        else:
            col = None
        small.append((t, col))
    if not small:
        raise ArtError("the 3D file is completely transparent")
    grid = 48 if len(small) > FACES else 0
    while True:
        faces, points = merge(small, 22 / grid if grid else .001)
        if len(faces) <= FACES * 1.2 or 0 < grid <= 12:
            break
        grid = grid * 4 // 5 if grid else 48
    if not faces:
        raise ArtError("nothing recognisable is left of that model at terminal size")
    return [finish(faces, points, plain, .45 if grid else 0)]


def merge(small, cell):
    """Join corners that share a grid cell. -> {corner keys: [weight, colour]}, {key: [n, position, normal, weight, colour]}"""
    faces, points = {}, {}
    for t, col in small:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        area = math.sqrt(nx * nx + ny * ny + nz * nz) + 1e-9
        r, g, b = col or (.8, .8, .8)
        r, g, b = r * area, g * area, b * area
        keys = []
        for p in t:
            q = round(p[0] / cell), round(p[1] / cell), round(p[2] / cell)
            keys.append(q)
            s = points.get(q)
            if s is None:
                s = points[q] = [0] * 11
            for i, v in enumerate((1, p[0], p[1], p[2], nx, ny, nz, area, r, g, b)):
                s[i] += v
        a, b_, c = keys
        if a != b_ and b_ != c and a != c:
            f = faces.setdefault(frozenset(keys), [keys, 0, 0, 0, 0])
            f[1] += area; f[2] += r; f[3] += g; f[4] += b
    return faces, points


def finish(faces, points, plain, blur):
    out, where = [], {q: tuple(round(v / s[0], 3) for v in s[1:4]) for q, s in points.items()}
    unit = lambda v: tuple(c / (math.sqrt(sum(d * d for d in v)) or 1) for c in v)
    normal = {q: unit(s[4:7]) for q, s in points.items()}
    for keys, w, *col in faces.values():
        a, b, c = t = tuple(where[q] for q in keys)
        u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
        n = unit((u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]))
        soft = unit([sum(normal[q][i] for q in keys) for i in range(3)])
        smooth = soft if sum(p * q for p, q in zip(n, soft)) > .7 else n  # hard edges stay hard
        if plain:  # no colours in the file: a pleasant gradient from bottom to top
            f = min(1, a[1] / 22)
            rgb = (150 - int(60 * f), 120 + int(90 * f), 255)
        else:  # when much was merged, a little of the neighbourhood calms down noisy textures
            near = [sum(points[q][8 + i] / points[q][7] for q in keys) / 3 for i in range(3)]
            rgb = [255 * min(1, max(0, (1 - blur) * p / w + blur * q)) ** (1 / 2.2) for p, q in zip(col, near)]
        out.append((t, rgb, BODY, smooth))
    return out if plain else [(t, rgb, mat, n) for (t, _, mat, n), rgb in zip(out, lifted([f[1] for f in out]))]


def limited(tris):
    if len(tris) > MAX_TRIANGLES:
        raise ArtError("the 3D model is too detailed (more than a million triangles)")


def obj(text, side=None):
    verts, tints, uvs, paint, now, out, books = [], [], [], {}, None, [], 0

    def materials(name):
        mine, base = None, (.8, .8, .8)
        for line in side(name).decode("utf-8", "ignore").splitlines():
            q = line.split()
            if q[:1] == ["newmtl"]:
                mine, base = " ".join(q[1:]), (.8, .8, .8)
            elif mine is None or len(q) < 2:
                continue
            elif q[0] == "Kd" and len(q) >= 4:
                base = linear(q[1:4])
                paint[mine] = (base, paint.get(mine, (0, None))[1])
            elif q[0] == "map_Kd" and sum(1 for p in paint.values() if p[1]) < 8:
                try:
                    paint[mine] = (base if max(base) > .05 else (1, 1, 1), pictures(side(q[-1]), 512)[0][0])
                except ArtError:
                    pass  # shown without this texture
    for line in text.splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            verts.append((float(p[1]), float(p[2]), float(p[3])))
            tints.append(linear(p[4:7]) if len(p) >= 7 else None)
        elif p[0] == "vt":
            uvs.append((float(p[1]), 1 - float(p[2])))
        elif p[0] == "f":
            ids = [q.split("/") for q in p[1:]]
            at = [int(q[0]) for q in ids]
            at = [i - 1 if i > 0 else len(verts) + i for i in at]
            base, tex = now or ((1, 1, 1), None)
            uv = [int(q[1]) for q in ids] if tex and all(len(q) > 1 and q[1] for q in ids) else None
            uv = uv and [uvs[i - 1 if i > 0 else len(uvs) + i] for i in uv]
            tint = [tints[i] for i in at]
            tint = tint if all(tint) else None
            for a in range(1, len(at) - 1):
                three = (0, a, a + 1)
                out.append((tuple(verts[at[i]] for i in three), (base, tex if uv else None, uv and [uv[i] for i in three],
                                                                 tint and [tint[i] for i in three], False) if now or tint else None))
            limited(out)
        elif p[0] == "usemtl":
            now = paint.get(" ".join(p[1:]))
        elif p[0] == "mtllib" and side and books < 2:
            books += 1
            try:
                materials(line.split(None, 1)[1].strip())
            except (ArtError, ValueError):
                pass  # colours are optional
    return build(out)


def stl(data):
    n = struct.unpack("<I", data[80:84])[0] if len(data) >= 84 else 0
    if n and len(data) >= 84 + 50 * n:
        limited(range(n))
        tris = [struct.unpack_from("<9f", data, 96 + 50 * i) for i in range(n)]
    else:
        nums = [float(v) for line in data.splitlines() if line.strip().startswith(b"vertex") for v in line.split()[1:4]]
        tris = [nums[i:i + 9] for i in range(0, len(nums) - 8, 9)]
        limited(tris)
    return build([(tuple((t[i], t[i + 2], -t[i + 1]) for i in (0, 3, 6)), None) for t in tris])  # z is up in STL files


def mul(a, b):
    """Product of two 4 x 4 matrices, stored column by column as in glTF."""
    return [a[r] * b[c] + a[4 + r] * b[c + 1] + a[8 + r] * b[c + 2] + a[12 + r] * b[c + 3] for c in (0, 4, 8, 12) for r in range(4)]


def pose(n):
    """Matrix of a glTF node."""
    if "matrix" in n:
        m = [float(v) for v in n["matrix"]]
        if len(m) != 16:
            raise ValueError
        return m
    x, y, z, w = n.get("rotation", (0, 0, 0, 1))
    sx, sy, sz = n.get("scale", (1, 1, 1))
    tx, ty, tz = n.get("translation", (0, 0, 0))
    return [(1 - 2 * (y * y + z * z)) * sx, 2 * (x * y + z * w) * sx, 2 * (x * z - y * w) * sx, 0,
            2 * (x * y - z * w) * sy, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z + x * w) * sy, 0,
            2 * (x * z + y * w) * sz, 2 * (y * z - x * w) * sz, (1 - 2 * (x * x + y * y)) * sz, 0, tx, ty, tz, 1]


def glb(data):
    """Binary glTF, including VRM characters: node tree, skins in their rest pose, colours and textures."""
    pos, doc, blob = 12, None, b""
    while pos + 8 <= len(data):
        n, kind = struct.unpack("<I4s", data[pos:pos + 8])
        if kind == b"JSON" and doc is None:
            doc = json.loads(data[pos + 8:pos + 8 + n])
        elif kind == b"BIN\0":
            blob = blob or data[pos + 8:pos + 8 + n]
        pos += 8 + n
    if not isinstance(doc, dict):
        raise ArtError("the GLB file is damaged")
    if {"KHR_draco_mesh_compression", "EXT_meshopt_compression"} & set(doc.get("extensionsRequired", [])):
        raise ArtError("this GLB file is compressed; export it without Draco or meshopt compression")
    nodes, rows, textures, budget = doc.get("nodes", []), {}, {}, [8000000]

    def accessor(i):
        if i not in rows:
            a = doc["accessors"][i]
            code, unit = {5120: ("b", 127), 5121: ("B", 255), 5122: ("h", 32767), 5123: ("H", 65535), 5125: ("I", 1), 5126: ("f", 1)}[a["componentType"]]
            n, v = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]], doc["bufferViews"][a["bufferView"]]
            s, count = struct.Struct("<" + code * n), a["count"]
            start, stride = v.get("byteOffset", 0) + a.get("byteOffset", 0), v.get("byteStride") or s.size
            if min(start, stride, count) < 0 or start + stride * (count - 1) + s.size > len(blob):
                raise ArtError("the GLB file is damaged")
            budget[0] -= count * n
            if budget[0] < 0:
                raise ArtError("the 3D model is too detailed")
            got = [s.unpack_from(blob, start + k * stride) for k in range(count)]
            rows[i] = [tuple(c / unit for c in r) for r in got] if a.get("normalized") else got
        return rows[i]

    def texture(i):
        if i not in textures:
            textures[i] = None
            try:
                t = doc["textures"][i]
                source = t.get("source", t.get("extensions", {}).get("EXT_texture_webp", {}).get("source"))
                v = doc["bufferViews"][doc["images"][source]["bufferView"]]
                if len(textures) <= 32:
                    start = v.get("byteOffset", 0)
                    textures[i] = pictures(blob[start:start + v["byteLength"]], 512)[0][0]
            except (ArtError, KeyError, IndexError, TypeError):
                pass  # shown without this texture
        return textures[i]

    def material(prim):
        mat = doc["materials"][prim["material"]] if "material" in prim else {}
        old = mat.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness", {})
        pbr = mat.get("pbrMetallicRoughness", {})
        base = pbr.get("baseColorFactor") or old.get("diffuseFactor") or (1, 1, 1, 1)
        tex = pbr.get("baseColorTexture") or old.get("diffuseTexture")
        mode = mat.get("alphaMode", "OPAQUE")
        return [min(1., max(0., float(c))) for c in base], texture(tex["index"]) if tex else None, (tex or {}).get("texCoord", 0), mode
    # where every node is; each is visited once, so loops in the file do no harm
    vrm = doc.get("extensions", {})
    old, bones = "VRM" in vrm, (vrm.get("VRM") or vrm.get("VRMC_vrm") or {}).get("humanoid", {}).get("humanBones", {})
    bones = {b["bone"]: b["node"] for b in bones} if isinstance(bones, list) else {k: b["node"] for k, b in bones.items()}
    arms = {bones.get("leftUpperArm"), bones.get("rightUpperArm")}
    head, scenes = bones.get("head", -1), doc.get("scenes")
    todo = [(i, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]) for i in (scenes[doc.get("scene", 0)].get("nodes", []) if scenes else range(len(nodes)))]
    world = {}
    while todo:
        i, m = todo.pop()
        if i in world:
            continue
        m = mul(m, pose(nodes[i]))
        if i in arms:  # VRM characters stand with arms stretched out: lower them
            x, y, a = m[12], m[13], -1.15 if m[12] > 0 else 1.15
            c, s = math.cos(a), math.sin(a)
            m = mul([c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, x - c * x + s * y, y - s * x - c * y, 0, 1], m)
        elif i == head:  # and get a big head, or the face would be five pixels wide
            m = mul(m, [2.2, 0, 0, 0, 0, 2.2, 0, 0, 0, 0, 2.2, 0, 0, 0, 0, 1])
        world[i] = m
        todo += [(c, m) for c in nodes[i].get("children", [])]

    def placed(prim, i):
        """Corner positions, bent by the skeleton if there is one."""
        P, at, skin = accessor(prim["attributes"]["POSITION"]), prim["attributes"], nodes[i].get("skin")
        if skin is None or "JOINTS_0" not in at or "WEIGHTS_0" not in at:
            m = world[i]
            return [tuple(m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r] for r in range(3)) for p in P]
        skin = doc["skins"][skin]
        back = accessor(skin["inverseBindMatrices"]) if "inverseBindMatrices" in skin else None
        mats = [mul(world.get(j, world[i]), back[k]) if back else world.get(j, world[i]) for k, j in enumerate(skin["joints"])]
        out = []
        for p, js, ws in zip(P, accessor(at["JOINTS_0"]), accessor(at["WEIGHTS_0"])):
            q, total = [0., 0., 0.], sum(ws) or 1
            for j, w in zip(js, ws):
                if w:
                    m = mats[j]
                    for r in range(3):
                        q[r] += w / total * (m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r])
            out.append(tuple(q))
        return out
    out, some = [], False
    for i in world:
        for prim in doc["meshes"][nodes[i]["mesh"]]["primitives"] if "mesh" in nodes[i] else []:
            at = prim["attributes"]
            if prim.get("mode", 4) != 4 or "POSITION" not in at:
                continue
            base, tex, uvset, mode = material(prim)
            if mode == "BLEND" and base[3:] and base[3] < .3:
                continue  # glass
            P = placed(prim, i)
            budget[0] -= 3 * len(P)
            ids = [r[0] for r in accessor(prim["indices"])] if "indices" in prim else range(len(P))
            uv = accessor(at[f"TEXCOORD_{uvset}"]) if tex and f"TEXCOORD_{uvset}" in at else None
            tint = accessor(at["COLOR_0"]) if "COLOR_0" in at else None
            some = some or uv or tint or min(base[:3]) < .99
            for k in range(0, len(ids) - 2, 3):
                t = ids[k:k + 3]
                out.append((tuple(P[q] for q in t), (base[:3], tex if uv else None, uv and [uv[q] for q in t], tint and [tint[q][:3] for q in t], mode != "OPAQUE")))
            limited(out)
            if budget[0] < 0:
                raise ArtError("the 3D model is too detailed")
    if not some:
        out = [(t, None) for t, _ in out]
    if head in world:  # and a short body to go with the big head
        neck = world[head][13]
        out = [(tuple((p[0], neck + (p[1] - neck) * (1 if p[1] > neck else .55), p[2]) for p in t), c) for t, c in out]
    if old:  # VRM 0 characters look away from the viewer
        out = [(tuple((-p[0], p[1], -p[2]) for p in t), c) for t, c in out]
    return build(out, not bones)


# ---------------------------------------------------------------- everything together
def convert(src):
    """Link or path -> Clip, right here, without a time limit. Use load() instead."""
    data, address = fetch(src)
    ext = os.path.splitext(urllib.parse.urlsplit(address).path if is_link(address) else address)[1].lower()
    head = data[:4096]
    try:
        if data[:4] == b"glTF":
            return Clip(glb(data))
        if ext == ".gltf" or head.lstrip()[:1] == b"{" and b'"asset"' in data:
            raise ArtError("a .gltf file comes in several parts; use the .glb version instead")
        if ext == ".stl" or head[:6] == b"solid " and b"facet" in head:
            return Clip(stl(data))
        if ext == ".obj" or re.search(rb"^v\s+-?[\d.]", head, re.M) and b"\0" not in head:
            return Clip(obj(data.decode("utf-8", "ignore"), lambda name: beside(address, name)))
        frames, seconds = pictures(data)
        clip = Clip(voxelise(frames), seconds)
        try:  # the real picture as well, for the HD look
            from . import hd
            clip.hd = hd.make(frames if len(frames) > 1 else pictures(data, 1024)[0], seconds, cutout)
        except (ArtError, MemoryError):
            pass
        return clip
    except (LookupError, struct.error, ValueError, TypeError, AttributeError, ArithmeticError, RecursionError) as e:
        raise ArtError(f"the file is damaged or uses something unsupported ({type(e).__name__})")


def pack(clip):
    """Clip -> plain numbers and lists, small enough to keep as JSON."""
    colours, normals, frames = {}, {}, []
    for faces in clip:
        points, flat = {}, []
        for corners, col, mat, normal in faces:
            flat.append(len(corners))
            flat += [points.setdefault(tuple(round(v * 50) for v in p), len(points)) for p in corners]
            flat += [colours.setdefault(tuple(col), len(colours)), mat,
                     -1 if normal is None else normals.setdefault(tuple(round(v * 25) for v in normal), len(normals))]
        frames.append([[v for p in points for v in p], flat])
    out = {"voxtop": 1, "seconds": round(clip.seconds, 2), "colours": list(colours), "normals": list(normals), "frames": frames}
    return {**out, "hd": clip.hd.pack()} if clip.hd else out


def unpack(d):
    """The reverse of pack(). Checks everything, since the file may have been damaged or edited."""
    def triples(flat, scale, top):
        if len(flat) % 3 or not all(type(v) is int and abs(v) <= top for v in flat):
            raise ValueError
        flat = [v / scale for v in flat]
        return list(zip(flat[::3], flat[1::3], flat[2::3]))
    try:
        if d["voxtop"] != 1 or not 0 < len(d["frames"]) <= MAX_FRAMES:
            raise ValueError
        colours = [tuple(c) for c in d["colours"]]
        if not all(len(c) == 3 and all(type(v) is int and 0 <= v < 256 for v in c) for c in colours):
            raise ValueError
        normals, frames = triples([v for n in d["normals"] for v in n], 25, 50), []
        for points, flat in d["frames"]:
            points, faces, i = triples(points, 50, 10000), [], 0
            while i < len(flat):
                n = flat[i]
                *ids, col, mat, normal = flat[i + 1:i + n + 4]
                if n not in (3, 4) or len(ids) != n or min(ids) < 0 or col < 0 or not 0 <= mat <= 3:
                    raise ValueError
                faces.append((tuple([points[k] for k in ids]), colours[col], mat, normals[normal] if normal >= 0 else None))
                i += n + 4
            if not 0 < len(faces) <= 20000:
                raise ValueError
            frames.append(faces)
        clip = Clip(frames, min(600., max(0., float(d["seconds"]))))
        if "hd" in d:
            from . import hd
            clip.hd = hd.unpack(d["hd"])
        return clip
    except (LookupError, ValueError, TypeError, AttributeError):
        raise ArtError("the stored avatar is damaged; add it again")


def child():
    """Runs in the child process: convert argv[2], answer in JSON."""
    import resource
    for kind, limit in ((resource.RLIMIT_AS, MEMORY), (resource.RLIMIT_CPU, SECONDS), (resource.RLIMIT_CORE, 0)):
        hard = resource.getrlimit(kind)[1]
        limit = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
        resource.setrlimit(kind, (limit, limit))
    signal.alarm(SECONDS + 5)  # in case the parent is gone
    try:
        if sys.argv[3] == "picture":
            w, h, px = pictures(fetch(sys.argv[2])[0], 160)[0][0]
            flat = bytes(v * px[i | 3] // 255 for i, v in enumerate(px) if i % 4 != 3)  # transparent parts become black
            answer = {"w": w, "h": h, "rgb": flat.hex()}
        else:
            answer = pack(convert(sys.argv[2]))
    except ArtError as e:
        answer = {"error": str(e)}
    except MemoryError:
        answer = {"error": "converting it needs too much memory"}
    sys.stdout.write(json.dumps(answer, separators=(",", ":")))


def load(src, seconds=SECONDS):
    """Link or path -> Clip"""
    return unpack(apart(src, "figure", seconds))


def load_picture(src, seconds=SECONDS):
    """Link or path -> (width, height, RGB bytes), at most 160 pixels a side"""
    d = apart(src, "picture", seconds)
    return d["w"], d["h"], bytes.fromhex(d["rgb"])


def apart(src, what, seconds):
    """Converts in a child process, so a hostile file cannot hang or bloat the dashboard."""
    if not src or "\0" in src:
        raise ArtError("give a link or a file name")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = "import sys; sys.path[0] = sys.argv[1]; from voxtop.art import child; child()"
    p = subprocess.Popen([sys.executable, "-c", code, root, src, what], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        answer = p.communicate(timeout=seconds)[0]
    except subprocess.TimeoutExpired:
        raise ArtError(f"gave up after {seconds:g} seconds; try a smaller file")
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)  # its own group: takes ffmpeg along
            p.communicate()
    if len(answer) > MAX_PACKED:
        raise ArtError("the converted art is too large; try a simpler file")
    try:
        d = json.loads(answer)
    except ValueError:
        raise ArtError("the file could not be converted; it may be damaged or too complex")
    if "error" in d:
        raise ArtError(d["error"])
    return d
