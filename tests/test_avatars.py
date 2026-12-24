"""Avatars: decoders, 3D files, hostile input, the store and the animation. All files are made in memory."""
import http.server, json, math, os, struct, sys, tempfile, threading, time, unittest, zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from voxtop import art, avatars, models, render  # noqa: E402

MOODS = ("sleep", "calm", "work", "hot")
RED, GREEN, BLUE, CLEAR = (255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (0, 0, 0, 0)


def card(x, y):
    return 20, 24, 36


# ---------------------------------------------------------------- file makers
def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def filtered(line, prev, bpp, f):
    out = bytearray()
    for i, v in enumerate(line):
        a, b, c = (line[i - bpp], prev[i], prev[i - bpp]) if i >= bpp else (0, prev[i], 0)
        near = min((a, b, c), key=lambda q: abs(a + b - c - q))  # min() keeps the first, as PNG wants
        out.append((v - (0, a, b, (a + b) // 2, near)[f]) & 255)
    return bytes([f]) + out


def make_png(samples, w, h, ctype, depth, lace=False, extra=b""):
    """samples[y][x] is a tuple of channel values; the filter changes from line to line."""
    ch, raw = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype], b""
    passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)) if lace else ((0, 0, 1, 1),)
    for x0, y0, dx, dy in passes:
        prev = None
        for n, y in enumerate(range(y0, h, dy)):
            bits = "".join(format(v, f"0{depth}b") for x in range(x0, w, dx) for v in samples[y][x])
            if not bits:
                continue
            bits += "0" * (-len(bits) % 8)
            line = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
            raw += filtered(line, prev or bytes(len(line)), max(1, ch * depth // 8), n % 5)
            prev = line
    head = struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, lace)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + extra + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def simple_png(rows):
    """Rows of RGBA tuples."""
    return make_png(rows, len(rows[0]), len(rows), 6, 8)


def lzw_pack(pixels, least):
    """A valid but plain LZW stream, with growing codes."""
    reset, bits, have, out = 1 << least, 0, 0, bytearray()
    words, size, word = {bytes([i]): i for i in range(reset)}, least + 1, b""

    def put(code):
        nonlocal bits, have
        bits |= code << have
        have += size
        while have >= 8:
            out.append(bits & 255)
            bits >>= 8
            have -= 8
    put(reset)
    n = reset + 2
    for p in pixels:
        if word + bytes([p]) in words:
            word += bytes([p])
            continue
        put(words[word])
        words[word + bytes([p])] = n
        n += 1
        if n > 1 << size:
            size += 1
        word = bytes([p])
    put(words[word])
    put(reset + 1)
    out.append(bits & 255)
    return bytes(out)


def make_gif(w, h, frames, palette):
    """frames: (x, y, w, h, pixels, transparent index or None, disposal, interlaced)"""
    out = b"GIF89a" + struct.pack("<HHBBB", w, h, 0x81, 0, 0) + b"".join(bytes(c[:3]) for c in palette)
    for x, y, fw, fh, pixels, clear, dispose, lace in frames:
        out += b"!\xf9\x04" + struct.pack("<BHB", dispose << 2 | (clear is not None), 20, clear or 0) + b"\0"
        rows = [pixels[i * fw:(i + 1) * fw] for i in range(fh)]
        if lace:
            rows = [rows[i] for i in (*range(0, fh, 8), *range(4, fh, 8), *range(2, fh, 4), *range(1, fh, 2))]
        out += b"," + struct.pack("<HHHHB", x, y, fw, fh, 64 if lace else 0) + b"\x02"
        data = lzw_pack([v for r in rows for v in r], 2)
        for i in range(0, len(data), 255):
            out += bytes([len(data[i:i + 255])]) + data[i:i + 255]
        out += b"\0"
    return out + b";"



def cube_triangles():
    v = models.Voxels()
    v.put(0, 0, 0, (0, 0, 0))
    return [t for q, *_ in v.mesh() for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]


def make_glb(doc, blob=b""):
    text = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    body = struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


def quad_glb(material=None, image=None, node=None, **more):
    """A square facing the viewer, with texture coordinates."""
    blob = struct.pack("<12f", 0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0) + struct.pack("<8f", 0, 1, 1, 1, 1, 0, 0, 0) + struct.pack("<6H", 0, 1, 2, 0, 2, 3)
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": 48}, {"buffer": 0, "byteOffset": 48, "byteLength": 32}, {"buffer": 0, "byteOffset": 80, "byteLength": 12}]
    doc = {"asset": {"version": "2.0"}, "bufferViews": views, "nodes": [dict(node or {}, mesh=0)], "scenes": [{"nodes": [0]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3"}, {"bufferView": 1, "componentType": 5126, "count": 4, "type": "VEC2"},
                         {"bufferView": 2, "componentType": 5123, "count": 6, "type": "SCALAR"}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}], "materials": [material or {}]}
    if image:
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(image)})
        blob += image
        doc.update(images=[{"bufferView": 3, "mimeType": "image/png"}], textures=[{"source": 0}])
    doc.update(more)
    return make_glb(doc, blob)


def near(a, b, by=12):
    return all(abs(p - q) <= by for p, q in zip(a, b))


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        env = mock.patch.dict(os.environ, XDG_CONFIG_HOME=os.path.join(self.dir.name, "config"))
        env.start()
        self.addCleanup(env.stop)

    def file(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path


# ---------------------------------------------------------------- pictures
class Pictures(Files):
    def test_png_of_every_kind(self):
        w, h = 11, 13
        for lace in (False, True):
            for ctype, depths in ((0, (1, 2, 4, 8, 16)), (2, (8, 16)), (3, (1, 2, 4, 8)), (4, (8, 16)), (6, (8, 16))):
                for depth in depths:
                    ch, top = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype], (1 << depth) - 1
                    rows = [[tuple((x * 7919 + y * 104729 + c * 31337 + x * y) % (top + 1) for c in range(ch)) for x in range(w)] for y in range(h)]
                    pal = [((i * 5) % 256, (i * 11) % 256, 255 - i) for i in range(top + 1)] if ctype == 3 else []
                    extra = chunk(b"PLTE", b"".join(map(bytes, pal))) + chunk(b"tRNS", b"\0\x80") if pal else b""
                    if ctype in (0, 2):
                        extra = chunk(b"tRNS", struct.pack(f">{ch}H", *rows[2][3]))
                    (gw, gh, px, _), = art.png(make_png(rows, w, h, ctype, depth, lace, extra))
                    self.assertEqual((gw, gh), (w, h))
                    for y in range(h):
                        for x in range(w):
                            v = rows[y][x]
                            s = [c >> 8 if depth == 16 else c * 255 // top for c in v]
                            want = {0: lambda: (s[0],) * 3 + (0 if v == rows[2][3] else 255,), 2: lambda: (*s, 0 if v == rows[2][3] else 255),
                                    3: lambda: pal[v[0]] + ((0, 128)[v[0]] if v[0] < 2 else 255,), 4: lambda: (s[0],) * 3 + (s[1],), 6: lambda: tuple(s)}[ctype]()
                            self.assertEqual(tuple(px[4 * (y * w + x):4 * (y * w + x) + 4]), want, (ctype, depth, lace, x, y))

    def test_gif_animation(self):
        pal = [(0, 0, 0), RED, GREEN, BLUE]
        frames = [(0, 0, 9, 9, [1] * 81, None, 1, False), (2, 2, 3, 3, [2, 0, 2, 0, 2, 0, 2, 0, 2], 0, 2, False),
                  (0, 0, 9, 9, [3 if i // 9 == 4 else 0 for i in range(81)], 0, 3, True), (8, 8, 1, 1, [2], None, 1, False)]
        got = list(art.gif(make_gif(9, 9, frames, pal)))
        at = lambda n, x, y: tuple(got[n][2][4 * (y * 9 + x):4 * (y * 9 + x) + 4])
        self.assertEqual(len(got), 4)
        self.assertEqual(got[0][3], .2)
        self.assertEqual((at(0, 0, 0), at(1, 2, 2), at(1, 3, 2), at(1, 8, 8)), (RED, GREEN, RED, RED))
        self.assertEqual((at(2, 2, 2), at(2, 3, 4), at(2, 0, 3)), (CLEAR, BLUE, RED))  # cleared; interlaced line; untouched
        self.assertEqual((at(3, 0, 4), at(3, 8, 8)), (RED, GREEN))                     # line taken back

    def test_gif_with_long_codes_and_cut_end(self):
        w = 120
        pixels = [(x * x + y * 3 + x * y // 7) % 4 for y in range(w) for x in range(w)]
        pal = [(0, 0, 0), RED, GREEN, BLUE]
        data = make_gif(w, w, [(0, 0, w, w, pixels, None, 1, False)] * 2, pal)
        got = list(art.gif(data))
        self.assertEqual(bytes(got[0][2]), b"".join(bytes(pal[p][:3]) + b"\xff" for p in pixels))
        frames, _ = art.pictures(data[:len(data) - 3000])
        self.assertGreaterEqual(len(frames), 1)

    def test_many_frames_are_thinned(self):
        data = make_gif(8, 8, [(0, 0, 8, 8, [1 + i % 3] * 64, None, 1, False) for i in range(200)], [(0, 0, 0), RED, GREEN, BLUE])
        frames, seconds = art.pictures(data)
        self.assertTrue(8 <= len(frames) <= art.MAX_FRAMES)
        self.assertAlmostEqual(seconds, 40, delta=1)

    def test_enlarged_pixel_art_keeps_its_pixels(self):
        small = [[RED if (x + y) % 3 else CLEAR for x in range(12)] for y in range(12)]
        big = [[c for c in row for _ in range(20)] for row in small for _ in range(20)]
        frames, _ = art.pictures(simple_png(big))
        self.assertEqual(frames[0][:2], (12, 12))

    def test_backdrop_is_removed_and_figure_is_thick(self):
        rows = [[RED if (x - 20) ** 2 + (y - 20) ** 2 < 200 else (255, 255, 255, 255) for x in range(40)] for y in range(40)]
        clip = art.convert(self.file("ball.png", simple_png(rows)))
        self.assertTrue(all(c[0] > 200 and c[1] < 60 for _, c, _, _ in clip[0]))
        self.assertGreater(max(p[2] for q, *_ in clip[0] for p in q), 3)


# ---------------------------------------------------------------- 3D files
class Shapes(Files):
    def colours(self, clip):
        return [c for _, c, _, _ in clip[0]]

    def test_obj_with_materials_and_texture(self):
        self.file("a.mtl", b"newmtl one\nKd 1 0 0\nnewmtl two\nmap_Kd ../elsewhere/tex.png\n")
        self.file("tex.png", simple_png([[GREEN] * 4] * 2 + [[BLUE] * 4] * 2))
        text = b"mtllib a.mtl\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 2 0 0\nv 2 1 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n" \
               b"usemtl one\nf 2 5 6 3\nusemtl two\nf 1/1 2/2 -4/3 -3/4\n"
        clip = art.convert(self.file("a.obj", text))
        for t, c, _, _ in clip[0]:
            x, y = (sum(p[i] for p in t) / 3 for i in (0, 1))
            if x > 1:
                self.assertGreater(c[0] - max(c[1:]), 120, c)
            elif abs(y - 5.5) > 2:  # texture coordinates start at the bottom in OBJ files
                self.assertTrue(c[1] > 200 if y > 5.5 else c[2] > 200, (y, c))

    def test_stl_both_ways(self):
        tris = cube_triangles()
        binary = bytes(80) + struct.pack("<I", len(tris)) + b"".join(struct.pack("<12fH", 0, 0, 0, *[v for p in t for v in p], 0) for t in tris)
        text = b"solid x\n" + b"".join(b"facet normal 0 0 0\nouter loop\n" + b"".join(b"vertex %f %f %f\n" % p for p in t) + b"endloop\nendfacet\n" for t in tris)
        a, b = art.convert(self.file("a.stl", binary)), art.convert(self.file("b.stl", text))
        self.assertEqual(len(a[0]), 12)
        self.assertEqual(sorted(t for t, *_ in a[0]), sorted(t for t, *_ in b[0]))

    def test_glb_transform_colour_texture(self):
        half = math.sqrt(.5)
        clip = art.glb(quad_glb({"pbrMetallicRoughness": {"baseColorFactor": [0, .5, 0, 1]}}, node={"scale": [1, 4, 1], "rotation": [0, 0, half, half], "translation": [5, 5, 5]}))
        xs, ys = ([p[i] for t, *_ in clip[0] for p in t] for i in (0, 1))
        self.assertAlmostEqual(max(xs) - min(xs), 22, 2)  # tall square laid on its side
        self.assertAlmostEqual(max(ys) - min(ys), 5.5, 2)
        self.assertTrue(near(clip[0][0][1], (0, 186, 0)), clip[0][0][1])
        image = simple_png([[RED, GREEN], [BLUE, (255, 255, 255, 255)]])
        clip = art.glb(quad_glb({"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}, image))
        seen = {(x > 0, y > 11): c for (x, y), c in (((sum(p[0] for p in t) / 3, sum(p[1] for p in t) / 3), c) for t, c, *_ in clip[0]) if abs(x) > 3 and abs(y - 11) > 3}
        self.assertTrue(near(seen[False, True], RED, 40) and near(seen[True, True], GREEN, 40) and near(seen[False, False], BLUE, 40), seen)

    def test_heavy_model_is_simplified(self):
        n, tris = 110, []
        at = lambda i, j: (math.sin(math.pi * i / n) * math.cos(2 * math.pi * j / n), math.cos(math.pi * i / n), math.sin(math.pi * i / n) * math.sin(2 * math.pi * j / n))
        for i in range(n):
            for j in range(n):
                tris += [((at(i, j), at(i + 1, j + 1), at(i + 1, j)), None), ((at(i, j), at(i, j + 1), at(i + 1, j + 1)), None)]
        faces = art.build(tris)[0]
        self.assertTrue(1500 < len(faces) <= art.FACES * 1.2, len(faces))
        for t, _, _, normal in faces:  # smooth normals still point outwards
            out = [sum(p[i] for p in t) / 3 - (11 if i == 1 else 0) for i in range(3)]
            self.assertGreaterEqual(sum(a * b for a, b in zip(out, normal)), 0)


# ---------------------------------------------------------------- hostile files
class Hostile(Files):
    def refuse(self, data, name="x.bin", say=""):
        t = time.time()
        with self.assertRaisesRegex(art.ArtError, say):
            art.convert(self.file(name, data))
        self.assertLess(time.time() - t, 3)

    def test_pictures(self):
        head = lambda w, h, depth=8, kind=6: b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, kind, 0, 0, 0))
        self.refuse(head(1 << 31, 1 << 31) + chunk(b"IDAT", zlib.compress(b"")))
        self.refuse(head(0, 5))
        self.refuse(head(4, 4) + chunk(b"IDAT", b"rubbish"))
        self.refuse(head(4, 4, 3) + chunk(b"IDAT", zlib.compress(bytes(99))))
        self.refuse(b"\x89PNG\r\n\x1a\n")
        gif = b"GIF89a" + struct.pack("<HHBBB", 4, 4, 0, 0, 0)
        self.refuse(gif + b"," + struct.pack("<HHHHB", 0, 0, 65535, 65535, 0) + b"\x08\x01\x00\x00;")
        self.refuse(gif + b"," + struct.pack("<HHHHB", 0, 0, 4, 4, 0) + b"\xc8\x01\x00\x00;")
        for magic in (b"%!PS-Adobe-3.0 EPSF-3.0\n", b"%PDF-1.4", b"MZ", b"\0" * 50, b""):  # never handed to a decoder
            self.refuse(magic, say="unknown file type")

    def test_lzw_never_unpacks_more_than_wanted(self):
        self.assertEqual(len(art.lzw(lzw_pack([1] * 100000, 2), 2, 50)), 50)

    def test_glb(self):
        def broken(**more):
            return quad_glb(None, None, None, **more)
        many = {"bufferView": 0, "componentType": 5126, "count": 1 << 40, "type": "VEC3"}
        self.refuse(broken(accessors=[many] * 3), say="damaged")
        self.refuse(broken(accessors=[dict(many, count=-4)] * 3))
        self.refuse(broken(accessors=[dict(many, count=4, componentType=1)] * 3))
        self.refuse(broken(accessors="no"))
        self.refuse(broken(nodes=[{"mesh": 0, "matrix": [1, 2]}]))
        self.refuse(broken(scenes=[{"nodes": [99]}]))
        self.refuse(make_glb(b"[" * 100000))
        self.refuse(make_glb(b"{}"))
        self.refuse(broken(extensionsRequired=["KHR_draco_mesh_compression"]), say="Draco")
        nodes = [{"mesh": 0, "children": [1, 1, 0]}, {"children": [0, 1, 1]}]  # loops, and 2^60 paths
        self.assertEqual(len(art.convert(self.file("loop.glb", broken(nodes=nodes)))[0]), 2)
        with mock.patch.object(art, "MAX_TRIANGLES", 500):  # a small mesh used very often
            self.refuse(broken(nodes=[{"mesh": 0}] * 1000, scenes=[{"nodes": list(range(1000))}]), say="too detailed")

    def test_text_models(self):
        self.refuse(b"v 1 2 3\nf 1 2 3\n", "a.obj")
        self.refuse(b"v nan nan nan\nv 1 1 1\nv 1e999 0 0\nf 1 2 3\n", "a.obj", "no usable")
        self.refuse(b"v 1 1 1\nv 1 1 1\nv 1 1 1\nf 1 2 3\n", "a.obj")
        self.refuse(b"solid x\nfacet\nvertex 1 2\n", "a.stl")
        self.refuse(bytes(80) + b"\xff\xff\xff\xff", "a.stl")

    def test_side_files_stay_in_the_folder(self):
        os.mkdir(os.path.join(self.dir.name, "in"))
        self.file("secret.mtl", b"newmtl m\nKd 1 0 0\n")
        model = os.path.join(self.dir.name, "in", "a.obj")
        for name in ("../secret.mtl", os.path.join(self.dir.name, "secret.mtl"), "..", "~", "file:///etc/passwd"):
            with self.assertRaises(art.ArtError):
                art.beside(model, name)
        with mock.patch.object(art, "download", return_value=(b"", "", "")) as get:
            art.beside("https://example.org/a/b.obj?x=/y/z", "http://10.0.0.1/../c d.mtl")
        get.assert_called_once_with("https://example.org/a/c%20d.mtl")

    def test_paths_and_schemes(self):
        for src in ("file:///etc/passwd", "ftp://example.org/a.png", "data:image/png;base64,AAAA", "/dev/zero", "/no/such", self.dir.name):
            with self.assertRaises(art.ArtError):
                art.fetch(src)
        self.assertNotIn("\x1b", str(art.ArtError("bad \x1b[2J name")))

    def test_limits_of_the_child(self):
        fifo = os.path.join(self.dir.name, "pipe")
        os.mkfifo(fifo)
        with self.assertRaises(art.ArtError):
            art.load(fifo)
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2400, 2400, 8, 6, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress((b"\4" + b"\7" * 9600) * 2400)) + chunk(b"IEND", b"")
        t = time.time()
        with self.assertRaisesRegex(art.ArtError, "gave up"):
            art.load(self.file("slow.png", png), seconds=.05)
        self.assertLess(time.time() - t, 2)


class Web(Files):
    """Links, against a small server on this machine."""
    @classmethod
    def setUpClass(cls):
        image = simple_png([[RED] * 8 for _ in range(8)])

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.split("?")[0]
                if path.startswith("/to-"):
                    self.send_response(302)
                    self.send_header("Location", {"/to-file": "file:///etc/passwd", "/to-ftp": "ftp://127.0.0.1/x", "/to-self": "/to-self", "/to-image": "/a.png"}[path])
                    self.end_headers()
                    return
                if path == "/drip":
                    self.send_response(200)
                    self.end_headers()
                    try:
                        for _ in range(100):
                            self.wfile.write(b"x")
                            time.sleep(.1)
                    except OSError:
                        pass
                    return
                page = path in ("/page", "/loop")
                body = b'<html><meta property="og:image" content="%s"></html>' % (b"/a.png" if path == "/page" else b"/loop") if page else image
                self.send_response(200 if path != "/gone" else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8" if page else "image/png")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.daemon_threads = True
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, no_proxy="127.0.0.1")
        env.start()
        self.addCleanup(env.stop)

    def test_links(self):
        for path in ("/a.png", "/page", "/to-image", "/a b.png?q=é"):
            self.assertEqual(art.fetch(self.url + path)[0][:4], b"\x89PNG")
        for path in ("/to-file", "/to-ftp", "/to-self", "/loop", "/gone"):
            with self.assertRaises(art.ArtError):
                art.fetch(self.url + path)
        self.assertEqual(avatars.add(self.url + "/art/Red%20Dot.png?size=2"), "red-dot")

    def test_public_site_cannot_lead_inside(self):
        with mock.patch.object(art, "private", lambda host: host != "example.org"):
            for new in ("http://127.0.0.1/x", "http://10.0.0.5/x", "file:///etc/passwd"):
                with self.assertRaises(art.ArtError):
                    art.check_hop("https://example.org/a", new)
            art.check_hop("http://10.0.0.5/a", "http://10.0.0.6/b")  # the user's own network is fine
        self.assertTrue(art.private("127.0.0.1") and art.private("::1") and art.private("169.254.169.254"))
        self.assertFalse(art.private("8.8.8.8"))

    def test_slow_server(self):
        t = time.time()
        with self.assertRaisesRegex(art.ArtError, "gave up"):
            art.load(self.url + "/drip", seconds=.6)
        self.assertLess(time.time() - t, 3)


# ---------------------------------------------------------------- store and animation
class Store(Files):
    def picture(self, name="Blue Dot!.png"):
        return self.file(name, simple_png([[BLUE if 1 < x < 9 else CLEAR for x in range(10)] for _ in range(10)]))

    def test_add_list_remove(self):
        self.assertEqual(avatars.names(), list(models.BUILTIN))
        self.assertEqual(avatars.names()[:6], ["bit", "mochi", "ember", "boo", "inky", "pip"])
        src = self.picture()
        self.assertEqual([avatars.add(src), avatars.add(src), avatars.add(src, "A ../b")], ["blue-dot", "blue-dot-2", "a-b"])
        self.assertEqual(avatars.names()[len(models.BUILTIN):], ["a-b", "blue-dot", "blue-dot-2"])
        self.assertEqual(sorted(os.listdir(avatars.folder())), ["a-b.json", "blue-dot-2.json", "blue-dot.json"])
        avatars.remove("a-b")
        self.assertNotIn("a-b", avatars.names())
        for bad in ("bit", "a-b", "", "../blue-dot", "/etc/passwd", ".."):
            with self.assertRaises(art.ArtError):
                avatars.remove(bad)
        for bad in ("bit", "BIT", "///", ""):
            with self.assertRaises(art.ArtError):
                avatars.add(src, bad)
        self.assertEqual(avatars.add(self.picture("Boo.png")), "boo-2")

    def test_names_from_links(self):
        for src, want in (("https://example.org/art/Dragon%20Boy.png?x=1", "dragon-boy"), ("https://example.org/", "example-org"),
                          ("https://example.org/fox/image.png", "fox"), ("https://example.org/%2e%2e%2f%2e%2e%2fetc", "etc"), ("/x/" + "a" * 90 + ".gif", "a" * 24)):
            self.assertEqual(avatars.name_from(src), want)

    def test_pack_round_trip(self):
        clip = art.Clip([models.pip().mesh()], 3)
        back = art.unpack(json.loads(json.dumps(art.pack(clip))))
        self.assertEqual(back.seconds, 3)
        for a, b in zip(clip[0], back[0]):
            self.assertEqual((a[0], a[1], a[2]), (b[0], b[1], b[2]))

    def test_broken_avatar_becomes_bit(self):
        good = avatars.add(self.picture(), "mine")
        self.assertEqual(avatars.Avatar(good).name, "mine")
        path = avatars.path_of(good)
        with open(path) as f:
            d = json.load(f)
        far, index, face = (json.loads(json.dumps(d)) for _ in range(3))
        far["frames"][0][0][0] = 10 ** 9
        index["frames"][0][1][1] = 10 ** 6
        face["frames"][0][1][0] = 7
        for text in ("", "{", "null", "[]", "{}", "NaN", "[" * 100000, '{"voxtop":1,"frames":[[[],[]]]}', *map(json.dumps, (far, index, face))):
            with open(path, "w") as f:
                f.write(text)
            self.assertEqual(avatars.Avatar(good).name, "bit", text[:40])
        for name in ("nobody", "../x", "", None, 5):
            a = avatars.Avatar(name)
            self.assertEqual((a.name, len(a.draw(8, 4, 0, "calm", card))), ("bit", 4))


class Motion(Files):
    def test_every_character_in_every_mood(self):
        for name in models.BUILTIN:
            a = avatars.Avatar(name)
            self.assertEqual(a.name, name)
            for mood in MOODS + ("confused",):
                rows = a.draw(26, 12, 3.3, mood, card)
                self.assertEqual((len(rows), {len(r) for r in rows}), (12, {26}))
                for ch, ink, paper, bold in (c for r in rows for c in r):
                    self.assertEqual(len(ch), 1)
                    self.assertTrue(all(type(v) is int and 0 <= v < 256 for v in ink + paper))
                self.assertEqual(rows[0][0], (" ", card(0, 0), card(0, 0), False))
        for w, h in ((0, 0), (1, 1), (2, 1), (1, 9), (60, 3), (70, 30)):
            self.assertEqual(len(avatars.Avatar("bit").draw(w, h, 1, "sleep", card)), h)

    def test_nothing_is_cut_off(self):
        for name in models.BUILTIN:
            a = avatars.Avatar(name)
            for step in range(24):
                for lift in (0, 2):
                    px = render.render(a.clip[0], a.box, 26, 12, step * math.pi / 12, lift=lift)
                    edge = [c for x in range(26) for c in px[0][x][:2] + px[11][x][6:]] + [c for y in range(12) for i in range(4) for c in (px[y][0][2 * i], px[y][25][2 * i + 1])]
                    self.assertFalse(any(edge), (name, step, lift))

    def test_eyes(self):
        a = avatars.Avatar("mochi")
        self.assertTrue(all(a.pose(t / 8, "sleep")[3] for t in range(400)))
        shut = sum(a.pose(t / 8, "calm")[3] for t in range(4000)) / 4000
        self.assertTrue(.01 < shut < .12, shut)
        self.assertTrue(any(abs(a.pose(t / 8, "calm")[0]) > 3 for t in range(400)))      # a full turn
        self.assertTrue(all(abs(a.pose(t / 8, "sleep")[0]) < .6 for t in range(4000)))  # not while asleep

    def test_animation_plays(self):
        ink = [(0, 0, 0), RED, GREEN, BLUE]
        shape = lambda c: [c if 2 <= x < 10 and 2 <= y < 10 else 0 for y in range(12) for x in range(12)]
        src = self.file("blink.gif", make_gif(12, 12, [(0, 0, 12, 12, shape(c), 0, 2, False) for c in (1, 2, 3)], ink))
        a = avatars.Avatar(avatars.add(src))
        self.assertEqual((len(a.clip), a.seconds), (3, .6))
        middle = [max(range(3), key=a.draw(20, 10, t, "calm", card)[5][10][2].__getitem__) for t in (.1, .3, .5, .7)]
        self.assertEqual(middle, [0, 1, 2, 0])

    def test_cache_is_bounded_and_safe(self):
        a = avatars.Avatar("boo")
        first = a.draw(20, 10, 1, "calm", card)
        first[5][10] = None  # the caller may scribble on its copy
        self.assertIsNotNone(a.draw(20, 10, 1, "calm", card)[5][10])
        self.assertEqual(a.draw(20, 10, 1, "calm", lambda x, y: (200, 0, 0))[0][0][2], (200, 0, 0))
        with mock.patch.object(avatars, "CACHED_CELLS", 1000):
            for t in range(40):
                a.draw(20, 10, t, "work", card)
            self.assertLessEqual(len(avatars.Avatar.frames_drawn), 5)


if __name__ == "__main__":
    unittest.main()
