"""
kdx/terrainkit.py - the terrain builder of the 3D world: islands whose edges are a short chunk of cliff repeated along
an outline curve (the Blender "array along a closed NURBS curve" technique), with filled tops, hills, ramps, style
blends, paths and baked shadows.

    spec = {"format": "kdx-terrain", "version": 1,
            "islands": [{"outline": [[x, z], ...], "curve": "catmull", "style": "W1-gake", "height": 160, "base": 0,
                         "blend": {"style": "W2a-dansou", "start": 0.25, "end": 0.6, "width": 150}}],
            "hills": [{"x": .., "z": .., "radius": 300, "height": 80}],
            "ramps": [{"a": [x, z], "b": [x, z], "width": 120}],
            "paths": [{"points": [[x, z], ...], "width": 40}],
            "sea": {"on": True, "level": 0, "color": [0.22, 0.5, 0.85]},
            "bake": {"on": True, "azimuth": 35, "elevation": 55}}
    save_spec(spec, "island.kdxterrain")            # the project's ground model is this file (model3d.load builds it)
    model = build(spec, out_dir)                     # ObjModel: walls, tops, ramps, paths (bake textures in out_dir)

A chunk (Preset) is laid along +x from 0 to its length, y up (0 = the ground it stands on, its top at `height`), z the
offset outwards from the outline (positive = outside). Every copy of it along a curve is stretched so a whole number
fits exactly, and its texture repeats a whole number of times per chunk, so the copies join without a seam.

Presets: `generic` ships with the app (from the sample .blend); the others are cut from each vanilla world's own cliffs
the first time the game's romfs is known (extract_vanilla), into Koopatlas DX's cache, like assetkit.course_ring: the
app itself carries no game files.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np

from .objmodel import ObjModel, Part

FORMAT = "kdx-terrain"
VERSION = 1
EXTENSION = ".kdxterrain"
PRESET_DIR = Path(__file__).resolve().parent / "terrain_presets"
DEFAULT_STYLE = "generic"
PATH_TEXTURE = PRESET_DIR / "path_orange.png"
LIFT_PATH = 1.5              # paths float this far over the ground (no z-fighting)
CAP_SINK = -0.2              # tops sit this far under the walls' top edge (negative: just over it, under the grass edge)


# ---- curves ---------------------------------------------------------------------------------------------------------
def _catmull(P, closed, per_span):
    n = len(P)
    idx = (lambda i: i % n) if closed else (lambda i: min(max(i, 0), n - 1))
    out = []
    spans = n if closed else n - 1
    for i in range(spans):
        p0, p1, p2, p3 = P[idx(i - 1)], P[idx(i)], P[idx(i + 1)], P[idx(i + 2)]
        for k in range(per_span):
            t = k / per_span
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    if not closed:
        out.append(P[-1])
    return np.asarray(out)


def _bspline(P, closed, per_span):
    """Uniform cubic B-spline: what Blender draws for a cyclic NURBS of order 4 with unit weights (open: clamped by
    repeating the end points, so it starts and ends on them)."""
    if not closed:
        P = np.vstack([P[:1], P[:1], P, P[-1:], P[-1:]])
    n = len(P)
    spans = n if closed else n - 3
    out = []
    for i in range(spans):
        p0, p1, p2, p3 = (P[(i + k) % n] for k in range(4))
        for k in range(per_span):
            t = k / per_span
            b0, b1 = (1 - t) ** 3 / 6, (3 * t ** 3 - 6 * t ** 2 + 4) / 6
            b2, b3 = (-3 * t ** 3 + 3 * t ** 2 + 3 * t + 1) / 6, t ** 3 / 6
            out.append(b0 * p0 + b1 * p1 + b2 * p2 + b3 * p3)
    if not closed:
        out.append(P[-1])
    return np.asarray(out)


class Curve:
    """A smooth curve through (catmull) or guided by (nurbs) control points in the ground plane (x, z), sampled densely
    and measured, so points can be asked for by arc length s."""

    def __init__(self, points, closed=True, kind="catmull", per_span=24):
        P = np.asarray(points, np.float64).reshape(-1, 2)
        if len(P) < (3 if closed else 2):
            raise ValueError("a curve needs at least %d points" % (3 if closed else 2))
        self.closed = closed
        Q = (_bspline if kind == "nurbs" else _catmull)(P, closed, per_span) if len(P) > 2 or closed else \
            np.linspace(P[0], P[1], per_span + 1)
        keep = np.r_[True, np.linalg.norm(np.diff(Q, axis=0), axis=1) > 1e-6]
        self.q = Q[keep]
        ring = np.vstack([self.q, self.q[:1]]) if closed else self.q
        seg = np.linalg.norm(np.diff(ring, axis=0), axis=1)
        self.s = np.r_[0.0, np.cumsum(seg)]
        self.length = float(self.s[-1])
        self._ring = ring
        x, z = ring[:-1, 0], ring[:-1, 1]
        area = 0.5 * float(np.sum(x * np.roll(z, -1) - np.roll(x, -1) * z)) if closed else 1.0
        self.side = 1.0 if area >= 0 else -1.0    # outward = side * (t_z, -t_x)
        d = np.diff(ring, axis=0)
        d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
        if closed:
            vt = d + np.roll(d, 1, axis=0)
            vt = np.vstack([vt, vt[:1]])
        else:
            vt = np.vstack([d[:1], d[:-1] + d[1:], d[-1:]])
        self._tan = vt / np.maximum(np.linalg.norm(vt, axis=1, keepdims=True), 1e-12)

    def at(self, s):
        """(points (n, 2), unit tangents (n, 2), outward normals (n, 2)) at arc lengths s (wrapped on a closed curve,
        clamped on an open one)."""
        s = np.asarray(s, np.float64)
        s = np.mod(s, self.length) if self.closed else np.clip(s, 0, self.length)
        i = np.clip(np.searchsorted(self.s, s, side="right") - 1, 0, len(self.s) - 2)
        f = ((s - self.s[i]) / np.maximum(self.s[i + 1] - self.s[i], 1e-12))[..., None]
        p = self._ring[i] * (1 - f) + self._ring[i + 1] * f
        t = self._tan[i] * (1 - f) + self._tan[i + 1] * f
        t /= np.maximum(np.linalg.norm(t, axis=-1, keepdims=True), 1e-12)
        n = self.side * np.stack([t[..., 1], -t[..., 0]], axis=-1)
        return p, t, n

    def polygon(self, offset=0.0, step=None):
        """The curve moved `offset` outwards (negative: inwards), as points every `step` (default: its own samples)."""
        s = self.s[:-1] if step is None else np.linspace(0, self.length, max(8, int(self.length / step)), endpoint=False)
        p, _t, n = self.at(s)
        return p + n * offset


def _cross2(a, b):
    """z of the cross product of 2D vectors (broadcasting)."""
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def inside(poly, pts):
    """Even-odd point-in-polygon for many points: bool (n,)."""
    pts = np.asarray(pts, np.float64).reshape(-1, 2)
    a, b = np.asarray(poly, np.float64), np.roll(np.asarray(poly, np.float64), -1, axis=0)
    x, z = pts[:, 0:1], pts[:, 1:2]
    cross = ((a[None, :, 1] > z) != (b[None, :, 1] > z))
    xi = a[None, :, 0] + (z - a[None, :, 1]) * (b[None, :, 0] - a[None, :, 0]) / np.where(
        np.abs(b[None, :, 1] - a[None, :, 1]) < 1e-12, 1e-12, b[None, :, 1] - a[None, :, 1])
    return (np.count_nonzero(cross & (x < xi), axis=1) % 2) == 1


# ---- filling a polygon (the island tops) ----------------------------------------------------------------------------
def _clip(poly, axis, value, keep_above):
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ia = (a[axis] >= value) if keep_above else (a[axis] <= value)
        ib = (b[axis] >= value) if keep_above else (b[axis] <= value)
        if ia:
            out.append(a)
        if ia != ib:
            t = (value - a[axis]) / (b[axis] - a[axis])
            q = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
            q[axis] = value
            out.append(tuple(q))
    return out


def _area2(poly):
    return sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
               for i in range(len(poly)))


def _ear_clip(poly):
    """Triangles (index triples) of a simple (or weakly simple, as clipping leaves them) polygon."""
    idx = list(range(len(poly)))
    if _area2(poly) < 0:
        idx.reverse()
    tris, guard = [], 0
    P = poly
    while len(idx) > 3 and guard < 4 * len(poly) ** 2:
        guard += 1
        found = False
        m = len(idx)
        for k in range(m):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % m]
            a, b, c = P[i0], P[i1], P[i2]
            cr = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if cr < -1e-9:
                continue
            ok = True
            if cr > 1e-9:
                for j in idx:
                    if j in (i0, i1, i2):
                        continue
                    p = P[j]
                    d1 = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
                    d2 = (c[0] - b[0]) * (p[1] - b[1]) - (c[1] - b[1]) * (p[0] - b[0])
                    d3 = (a[0] - c[0]) * (p[1] - c[1]) - (a[1] - c[1]) * (p[0] - c[0])
                    if d1 > 1e-9 and d2 > 1e-9 and d3 > 1e-9:
                        ok = False
                        break
                if ok:
                    tris.append((i0, i1, i2))
            if ok:
                idx.pop(k)
                found = True
                break
        if not found:                       # stuck (a self-touching piece): fan the rest
            break
    for k in range(1, len(idx) - 1):
        tris.append((idx[0], idx[k], idx[k + 1]))
    return tris


def fill_polygon(poly, cell):
    """A polygon (x, z points) filled with a mesh of about cell-sized triangles: whole grid cells inside, the cells the
    outline crosses clipped to it. Returns (vertices (n, 2), triangles (m, 3)), counter-clockwise seen from above
    (y up: x right, z towards the viewer)."""
    poly = [tuple(map(float, p)) for p in poly]
    xs, zs = [p[0] for p in poly], [p[1] for p in poly]
    x0, z0 = math.floor(min(xs) / cell) * cell, math.floor(min(zs) / cell) * cell
    nx, nz = int(math.ceil((max(xs) - x0) / cell)) + 1, int(math.ceil((max(zs) - z0) / cell)) + 1
    verts, tris, key = [], [], {}

    def vid(p):
        k = (round(p[0], 4), round(p[1], 4))
        if k not in key:
            key[k] = len(verts)
            verts.append(k)
        return key[k]
    for j in range(nz):
        za, zb = z0 + j * cell, z0 + (j + 1) * cell
        band = _clip(_clip(poly, 1, za, True), 1, zb, False)
        if len(band) < 3:
            continue
        for i in range(nx):
            xa, xb = x0 + i * cell, x0 + (i + 1) * cell
            piece = _clip(_clip(band, 0, xa, True), 0, xb, False)
            if len(piece) < 3 or abs(_area2(piece)) < 1e-6:
                continue
            if abs(abs(_area2(piece)) / 2 - cell * cell) < 1e-6 * cell * cell:
                a, b, c, d = vid((xa, za)), vid((xb, za)), vid((xb, zb)), vid((xa, zb))
                tris += [(a, d, c), (a, c, b)]
                continue
            ids = [vid(p) for p in piece]
            for t in _ear_clip(piece):
                tri = (ids[t[0]], ids[t[1]], ids[t[2]])
                if len(set(tri)) == 3:
                    tris.append(tri)
    V = np.asarray(verts, np.float64).reshape(-1, 2)
    T = np.asarray(tris, np.int64).reshape(-1, 3)
    if len(T):                              # seen from above (+y), x right and z down the screen: clockwise in (x, z)
        a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
        cr = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        T = np.where((cr > 0)[:, None], T[:, [0, 2, 1]], T)
    return V, T


# ---- presets (chunks) -----------------------------------------------------------------------------------------------
class Layer:
    """One mesh of a chunk: triangle corners (n*3, 3) in chunk space, their uvs, its texture."""

    def __init__(self, name, positions, uvs, texture=None, color=(0.6, 0.45, 0.3), mode="opaque"):
        self.name = name
        self.positions = np.asarray(positions, np.float32).reshape(-1, 3)
        self.uvs = np.asarray(uvs, np.float32).reshape(-1, 2)
        self.texture, self.color, self.mode = texture, tuple(color), mode


class Preset:
    def __init__(self, pid, label, layers, length, height, top_texture=None, top_repeat=200.0, top_color=(0.3, 0.7, 0.3),
                 world="", cap_z=None, folder=None, rim=None, rim_length=0.0, rim_label=""):
        self.id, self.label, self.layers = pid, label, layers
        # The grass cap edge (NSMBU's hanging grass leaves round a top): a Layer in world units, laid along +x from 0 to
        # rim_length, y = 0 at the top (leaves hang below), z = 0 at the top's edge (positive: hanging out over the
        # wall). Its texture None means the island's own top texture.
        self.rim, self.rim_length, self.rim_label = rim, float(rim_length), rim_label
        self.length, self.height = float(length), float(height)
        self.top_texture, self.top_repeat, self.top_color = top_texture, float(top_repeat), tuple(top_color)
        self.world = world
        self.folder = folder
        if cap_z is None:                   # the top edge's inner side: where the filled top meets the wall
            P = np.concatenate([l.positions for l in layers])
            top = P[P[:, 1] >= self.height - 0.05 * self.height]
            cap_z = float(top[:, 2].min()) if len(top) else 0.0
        self.cap_z = float(cap_z)

    @property
    def default_height(self):
        """A height a new island of this style looks right at (the game's cliffs about twice their visible height)."""
        if self.id == DEFAULT_STYLE:
            return 160.0
        return float(round(min(max(2.0 * self.height, 60.0), 300.0) / 10.0) * 10.0)

    @property
    def thumbnail(self):
        t = Path(self.folder) / "thumb.png" if self.folder else None
        return str(t) if t and t.exists() else None


def save_preset(preset, folder):
    """Write a preset folder: preset.json, mesh.npz, its textures (copied in) and a thumbnail."""
    import shutil
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def own(tex, name):
        if not tex:
            return None
        dst = folder / (name + Path(tex).suffix.lower())
        if Path(tex).resolve() != dst.resolve():
            shutil.copyfile(tex, dst)
        return dst.name
    meta = {"id": preset.id, "label": preset.label, "world": preset.world, "length": preset.length,
            "height": preset.height, "cap_z": preset.cap_z, "top_repeat": preset.top_repeat,
            "top_color": list(preset.top_color), "top_texture": own(preset.top_texture, "top"), "layers": []}
    arrays = {}
    if preset.rim is not None:
        meta["rim"] = {"texture": own(preset.rim.texture, "rim"), "length": preset.rim_length, "label": preset.rim_label,
                       "color": list(preset.rim.color)}
        arrays["rim_pos"], arrays["rim_uv"] = preset.rim.positions, preset.rim.uvs
    for i, l in enumerate(preset.layers):
        meta["layers"].append({"name": l.name, "texture": own(l.texture, "layer%d" % i), "color": list(l.color),
                               "mode": l.mode})
        arrays["pos%d" % i], arrays["uv%d" % i] = l.positions, l.uvs
    np.savez_compressed(folder / "mesh.npz", **arrays)
    (folder / "preset.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    preset.folder = folder
    write_thumbnail(load_preset(folder), folder / "thumb.png")
    return folder


def load_preset(folder):
    folder = Path(folder)
    meta = json.loads((folder / "preset.json").read_text(encoding="utf-8"))
    arr = np.load(folder / "mesh.npz")
    tex = lambda n: str(folder / n) if n else None
    layers = [Layer(m["name"], arr["pos%d" % i], arr["uv%d" % i], tex(m.get("texture")), m.get("color", (0.6, 0.45, 0.3)),
                    m.get("mode", "opaque")) for i, m in enumerate(meta["layers"])]
    rm = meta.get("rim")
    rim = Layer("rim", arr["rim_pos"], arr["rim_uv"], tex(rm.get("texture")), rm.get("color", (0.3, 0.65, 0.3))) \
        if rm and "rim_pos" in arr else None
    return Preset(meta["id"], meta["label"], layers, meta["length"], meta["height"], tex(meta.get("top_texture")),
                  meta.get("top_repeat", 200.0), meta.get("top_color", (0.3, 0.7, 0.3)), meta.get("world", ""),
                  meta.get("cap_z"), folder, rim, rm.get("length", 0.0) if rm else 0.0, rm.get("label", "") if rm else "")


def cache_presets_dir():
    from .model3d import cache_dir
    return cache_dir("terrain_presets")


_presets = {}


def presets(refresh=False):
    """{id: Preset}: the shipped ones and those cut from the game (cache), shipped first."""
    if refresh or not _presets:
        _presets.clear()
        for base in (PRESET_DIR, cache_presets_dir()):
            if not base.is_dir():
                continue
            for d in sorted(base.iterdir()):
                if (d / "preset.json").exists():
                    try:
                        p = load_preset(d)
                    except (OSError, ValueError, KeyError):
                        continue
                    _presets.setdefault(p.id, p)
    return _presets


def best_style():
    """The style a new island starts with: World 1's grass cliff when the game's styles are there."""
    return "W1-gake" if "W1-gake" in presets() else DEFAULT_STYLE


def preset(pid):
    ps = presets()
    if not ps:
        from .objmodel import ObjError
        raise ObjError("No terrain styles were found (%s is missing: the app was built without it)." % PRESET_DIR)
    return ps.get(pid) or ps.get(DEFAULT_STYLE) or next(iter(ps.values()))


def write_thumbnail(preset, path, size=96):
    """A small picture of the style: a strip of its top over its wall texture (or colours)."""
    from .model3d import write_png
    img = np.zeros((size, size, 4), np.uint8)
    img[..., 3] = 255

    def fill(rows, tex, color, uv_rows=None):
        h = rows.stop - rows.start
        rgba = _read_rgba(tex)
        if rgba is None:
            img[rows, :, :3] = (np.asarray(color[:3]) * 255).astype(np.uint8)
            return
        th, tw = rgba.shape[:2]
        v0, v1 = uv_rows or (0.0, 1.0)
        ys = ((v0 + (v1 - v0) * (np.arange(h) + 0.5) / h) % 1.0 * th).astype(int) % th
        xs = (np.arange(size) * tw / size).astype(int) % tw
        img[rows, :, :3] = rgba[ys][:, xs, :3]
    top = size // 3
    fill(slice(0, top), preset.top_texture, preset.top_color)
    wall = max(preset.layers, key=lambda l: np.ptp(l.positions[:, 1]) * np.ptp(l.positions[:, 0]))
    v = wall.uvs[:, 1]
    fill(slice(top, size), wall.texture, wall.color, (float(v.min()), float(v.max())))
    write_png(path, img)


def _read_rgba(path):
    """A picture as (h, w, 4) uint8, or None."""
    if not path or not Path(path).exists():
        return None
    from PyQt5 import QtGui
    img = QtGui.QImage(str(path))
    if img.isNull():
        return None
    img = img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    ptr = img.constBits()
    ptr.setsize(img.byteCount())
    return np.frombuffer(bytes(ptr), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 4] \
        .reshape(img.height(), img.width(), 4).copy()


# ---- chunks cut from the game's cliffs ------------------------------------------------------------------------------
# (preset id, world, label, cliff shape, top (ground) material, whole texture repeats per chunk). The cliff shapes are
# long belts whose u repeats along them (W1 polySurface1478__mtGake: u 0..31.7 over ~3200 units) and whose v runs up
# them; the top is the world's own ground texture, laid flat at its own scale.
VANILLA = [
    ("W1-gake", "W1", "World 1 grass cliff", "polySurface1478__mtGake", "mtGrass", 1),
    ("W2a-dansou", "W2a", "World 2 desert strata", "belt01__mtDansou", "mtSandEdge", 1),
    ("W3-kaigan", "W3", "World 3 coast wall", "belt022__mtKaiganWall", "mtIwaYuka", 1),
    ("W5a-gakedark", "W5a", "World 5 jungle cliff", "beltmodel30__mtGakeDark", "mtGrassReflection", 1),
    ("W5b-obake", "W5b", "World 5 haunted wall", "polySurface3310__mtKaiganWall", "mtTuti", 1),
    ("W6a-stripe", "W6a", "World 6 striped rock", "polySurface1333__mtStripeWall", "mtGroundPink", 1),
    ("W8a-gakelight", "W8a", "World 8 volcanic cliff", "hills03__mtGakeLight", "mtGrassPeace", 1),
    ("W8b-peachwall", "W8b", "World 8 castle wall", "belanda__mtPeachWallStar", "mtRockGround", 1),
    ("W9a-gake", "W9a", "World 9 cliff", "beltmodel20__mtGake", "mtGrass", 1),
]


# The game's grass cap edges: belts of hanging leaf triangles whose u repeats along them (W1 rim__mtGrassReflection: u
# 0..16.4 round the shore). Cut with their real triangles (resampling would fill the gaps between the leaves).
RIMS = {"W1-gake": ("rim__mtGrassReflection", "World 1 grass edge"),
        "W5a-gakedark": ("beltmodel38__mtGrassReflection", "World 5 grass edge")}


def _clip_u(P, U, N, lo, hi):
    """The triangles cut to lo <= u <= hi (positions, uvs and normals interpolated), as corner arrays."""
    T = np.concatenate([P.reshape(-1, 3, 3), U.reshape(-1, 3, 2), N.reshape(-1, 3, 3)], axis=2).astype(np.float64)
    umin, umax = T[:, :, 3].min(axis=1), T[:, :, 3].max(axis=1)
    keep = (umax >= lo) & (umin <= hi) & (umax - umin < 0.5)
    out = []
    for tri in T[keep]:
        poly = list(tri)
        for val, above in ((lo, True), (hi, False)):
            res = []
            for i in range(len(poly)):
                a, b = poly[i], poly[(i + 1) % len(poly)]
                ia = a[3] >= val if above else a[3] <= val
                ib = b[3] >= val if above else b[3] <= val
                if ia:
                    res.append(a)
                if ia != ib:
                    t = (val - a[3]) / (b[3] - a[3])
                    q = a + (b - a) * t
                    q[3] = val
                    res.append(q)
            poly = res
            if len(poly) < 3:
                break
        for k in range(1, len(poly) - 1):
            out += [poly[0], poly[k], poly[k + 1]]
    if not out:
        return None
    A = np.asarray(out)
    return A[:, 0:3], A[:, 3:5], A[:, 5:8]


def extract_rim(P, U, N, periods=1, bins=24, extra=()):
    """A grass edge cut from a game belt: `periods` whole texture repeats where both cuts fall between leaves, its real
    triangles straightened along the belt (arc length -> x, out from the edge -> z, y = 0 at its top). extra: the
    shape's loose pieces [(P, U, N)] (the game's front row of leaves is separate leaves): those along the cut are
    kept whole and laid along it by where they stand. Returns (positions, uvs, length) or None."""
    u_min, u_max = float(U[:, 0].min()), float(U[:, 0].max())
    if u_max - u_min < periods + 0.02:
        return None
    best = None
    eu = np.stack([U.reshape(-1, 3, 2)[:, k, 0] for k in (0, 1, 2)], axis=1)
    ey = np.stack([P.reshape(-1, 3, 3)[:, k, 1] for k in (0, 1, 2)], axis=1)

    def cut_height(u):                       # how far down the cut through u reaches (a leaf, or just the band)
        ys = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            ua, ub = eu[:, i], eu[:, j]
            m = (ua - u) * (ub - u) <= 0
            m &= np.abs(ub - ua) > 1e-9
            t = (u - ua[m]) / (ub[m] - ua[m])
            ys.append(ey[m, i] + (ey[m, j] - ey[m, i]) * t)
        ys = np.concatenate(ys)
        return float(np.ptp(ys)) if len(ys) else 0.0
    starts = np.arange(u_min + 0.01, u_max - periods - 0.01 + 1e-9, 1.0 / 128)
    cost = np.array([cut_height(u) + cut_height(u + periods) for u in starts])
    starts = starts[np.argsort(cost, kind="stable")[:24]]      # the cuts that fall between leaves
    for start in starts:
        cut = _clip_u(P, U, N, start, start + periods)
        if cut is None or len(cut[0]) < 18:
            continue
        cp, cu, cn = cut
        us = start + np.linspace(0, periods, bins + 1)
        c = np.full((bins + 1, 2), np.nan)
        for k, u in enumerate(us):
            m = np.abs(cu[:, 0] - u) <= periods / bins
            if m.any():
                c[k] = cp[m][:, [0, 2]].mean(axis=0)
        ok = ~np.isnan(c[:, 0])
        if ok.mean() < 0.9:
            continue
        for d in (0, 1):
            c[:, d] = np.interp(us, us[ok], c[ok, d])
        chord = c[-1] - c[0]
        L = float(np.linalg.norm(chord))
        if L < 1e-3:
            continue
        dev = np.abs(_cross2(chord / L, c - c[0])).max() / L
        vr = cut_height(start) + cut_height(start + periods)          # leaves cut at the ends: avoided
        score = dev + 10 * vr / max(float(np.ptp(cp[:, 1])), 1e-6)
        if best is None or score < best[0]:
            best = (score, start, cut, c, us)
    if best is None:
        return None
    _score, u0, (cp, cu, cn), c, us = best
    t = np.gradient(c, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
    n = np.stack([t[:, 1], -t[:, 0]], axis=1)
    j = np.clip((cu[:, 0] - u0) / periods * (len(us) - 1), 0, len(us) - 1)
    j0 = np.minimum(j.astype(int), len(us) - 2)
    f = (j - j0)[:, None]
    cc = c[j0] * (1 - f) + c[j0 + 1] * f
    nn = n[j0] * (1 - f) + n[j0 + 1] * f
    nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-12)
    sgn = 1.0
    if float(np.sum(cn[:, [0, 2]] * nn)) < 0:                # out = the way the leaves face
        nn, sgn = -nn, -1.0
    arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
    x = np.interp(j, np.arange(len(us)), arc)
    z = np.einsum("ij,ij->i", cp[:, [0, 2]] - cc, nn)
    # level: the belt's top along it (a belt climbing a slope) brought to y = 0 everywhere
    ytop = np.full(len(us), np.nan)
    for k, u in enumerate(us):
        m = np.abs(cu[:, 0] - u) <= periods / (len(us) - 1)
        if m.any():
            ytop[k] = cp[m, 1].max()
    okt = ~np.isnan(ytop)
    ytop = np.interp(np.arange(len(us)), np.nonzero(okt)[0], ytop[okt])
    y = cp[:, 1] - np.interp(j, np.arange(len(us)), ytop)
    top = y > -0.15 * max(float(-y.min()), 1e-6)
    z0 = float(np.percentile(z[top], 5)) if top.any() else 0.0
    z = z - z0
    # the two ends made to meet: the difference between them shared out along the piece, by v
    vv = np.linspace(cu[:, 1].min(), cu[:, 1].max(), 16)
    e0, e1 = np.abs(cu[:, 0] - u0) < 1e-6, np.abs(cu[:, 0] - u0 - periods) < 1e-6
    if e0.sum() >= 2 and e1.sum() >= 2:
        def prof(m, a):
            o = np.argsort(cu[m, 1])
            return np.interp(vv, cu[m, 1][o], a[m][o])
        w = (x / max(arc[-1], 1e-6))
        for a in (y, z):
            p0, p1 = prof(e0, a), prof(e1, a)
            mid = (p0 + p1) / 2
            a += np.interp(cu[:, 1], vv, mid - p0) * (1 - w) + np.interp(cu[:, 1], vv, mid - p1) * w
    pos = np.c_[x, y, z].astype(np.float32)
    uv = np.c_[cu[:, 0] - u0, cu[:, 1]].astype(np.float32)
    # the loose leaves along the cut (the front row), whole, by where they stand
    depth = max(float(-y.min()), 1e-6)
    tt = np.stack([t[:, 0], t[:, 1]], axis=1)
    nb = n * sgn
    ext_p, ext_u = [], []
    for eP, eU, _eN in extra:
        cen = eP.reshape(-1, 3).mean(axis=0)
        d = np.linalg.norm(c - cen[[0, 2]], axis=1)
        k = int(d.argmin())
        if k == 0 or k == len(us) - 1:                         # off the ends of the cut
            continue
        lat = float(np.dot(cen[[0, 2]] - c[k], nb[k])) - z0
        drop = float(ytop[k] - cen[1])
        if abs(lat) > depth or not -0.25 * depth < drop < depth:
            continue
        q = eP.reshape(-1, 3).astype(np.float64)
        kk = np.linalg.norm(c[None] - q[:, None, [0, 2]], axis=2).argmin(axis=1)
        ex = arc[kk] + np.einsum("ij,ij->i", q[:, [0, 2]] - c[kk], tt[kk])
        ez = np.einsum("ij,ij->i", q[:, [0, 2]] - c[kk], nb[kk]) - z0
        ey = q[:, 1] - ytop[kk]
        ext_p.append(np.c_[ex, ey, ez])
        ext_u.append(eU.reshape(-1, 2))
    if ext_p:
        pos = np.vstack([pos] + [e.astype(np.float32) for e in ext_p])
        uv = np.vstack([uv] + [e.astype(np.float32) for e in ext_u])
    T = pos.reshape(-1, 3, 3)
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    if float((fn[:, 2] + fn[:, 1]).sum()) < 0:
        pos = pos.reshape(-1, 3, 3)[:, [0, 2, 1]].reshape(-1, 3)
        uv = uv.reshape(-1, 3, 2)[:, [0, 2, 1]].reshape(-1, 2)
    return pos, uv, float(arc[-1])


def leafy_rim(length=84.0, leaves=4, hang=36.0, out=12.0, under=10.0):
    """A grass cap edge made here (world units): a band over the top's edge and two staggered rows of pointed,
    cupped leaves hanging out over the wall, laid from x = 0 to length so its copies meet without a seam (the back
    row's leaf on the join is cut in two halves, one at each end). Its uvs use the top's own texture."""
    w = length / leaves
    pos, uv = [], []

    def quad(a, b, c, d, ua, ub, uc, ud):
        for q, t in ((a, ua), (b, ub), (c, uc), (a, ua), (c, uc), (d, ud)):
            pos.append(q); uv.append(t)

    def leaf(cx, width, hang_, dz, dy, s_lo=-1.0, s_hi=1.0, ns=4, nt=5):
        S = np.linspace(s_lo, s_hi, ns + 1)
        Tt = np.linspace(0, 1, nt + 1)

        def P(s, t):
            half = width / 2 * (1 - t) ** 0.9 * (1 + 0.25 * math.sin(math.pi * t))
            return [cx + s * half, dy - hang_ * t, dz + out * (1 - (1 - t) ** 2) - 2.5 * s * s * (1 - t)]

        for i in range(ns):
            for k in range(nt):
                a, b = P(S[i], Tt[k]), P(S[i + 1], Tt[k])
                c, d = P(S[i + 1], Tt[k + 1]), P(S[i], Tt[k + 1])
                ux = lambda q: q[0] / length
                vy = lambda t: 0.35 + 0.6 * t
                quad(a, d, c, b, (ux(a), vy(Tt[k])), (ux(d), vy(Tt[k + 1])), (ux(c), vy(Tt[k + 1])), (ux(b), vy(Tt[k])))
    # the band: from under the top out to the leaves' root
    for i in range(leaves * 2):
        x0, x1 = i * w / 2, (i + 1) * w / 2
        quad([x0, 0.0, -under], [x0, 0.0, 0.5], [x1, 0.0, 0.5], [x1, 0.0, -under],
             (x0 / length, 0.0), (x0 / length, 0.3), (x1 / length, 0.3), (x1 / length, 0.0))
    for k in range(leaves):                                   # back row: a little higher and in, on the joins
        cx = k * w
        if k == 0:
            leaf(0.0, w * 0.95, hang * 0.8, -1.5, 0.3, 0.0, 1.0, 2)
            leaf(length, w * 0.95, hang * 0.8, -1.5, 0.3, -1.0, 0.0, 2)
        else:
            leaf(cx, w * 0.95, hang * 0.8, -1.5, 0.3)
    for k in range(leaves):                                   # front row
        leaf((k + 0.5) * w, w, hang, 0.5, 0.0)
    pos = np.asarray(pos, np.float32)
    uv = np.asarray(uv, np.float32)
    T = pos.reshape(-1, 3, 3)
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    flip = (fn[:, 2] + fn[:, 1]) < 0                          # face out and up
    o = np.arange(len(pos)).reshape(-1, 3)
    o[flip] = o[flip][:, [0, 2, 1]]
    return pos[o.ravel()], uv[o.ravel()]


def _split_strips(part):
    """The part's triangles grouped into connected strips (shared corner positions), biggest u range first, each as
    (corner positions (n*3, 3), uvs (n*3, 2), normals)."""
    from . import assetkit
    objs = assetkit.pieces([part], merge_inside=False)
    out = []
    for o in objs:
        P = np.concatenate([p.positions for p in o.parts])
        U = np.concatenate([p.uvs for p in o.parts])
        N = np.concatenate([p.normals for p in o.parts])
        out.append((P, U, N))
    return sorted(out, key=lambda t: -float(np.ptp(t[1][:, 0])))


def _resample(P, U, u_lo, u_hi, v_lo, v_hi, nu, nv):
    """Positions on a regular (u, v) grid, read off the triangles that cover each node (NaN where none does)."""
    G = np.full((nu + 1, nv + 1, 3), np.nan)
    us, vs = np.linspace(u_lo, u_hi, nu + 1), np.linspace(v_lo, v_hi, nv + 1)
    T, W = P.reshape(-1, 3, 3).astype(np.float64), U.reshape(-1, 3, 2).astype(np.float64)
    span = np.ptp(W[:, :, 0], axis=1)
    keep = span < max(2.0, 0.25 * float(np.ptp(W[:, :, 0])))  # a triangle across a u seam (u jumps back) is skipped
    for t, w in zip(T[keep], W[keep]):
        lo, hi = w.min(axis=0), w.max(axis=0)
        if hi[0] < u_lo or lo[0] > u_hi or hi[1] < v_lo or lo[1] > v_hi:
            continue
        ji = np.nonzero((us >= lo[0] - 1e-9) & (us <= hi[0] + 1e-9))[0]
        ii = np.nonzero((vs >= lo[1] - 1e-9) & (vs <= hi[1] + 1e-9))[0]
        if not len(ji) or not len(ii):
            continue
        uu, vv = np.meshgrid(us[ji], vs[ii], indexing="ij")
        d = (w[1, 0] - w[0, 0]) * (w[2, 1] - w[0, 1]) - (w[2, 0] - w[0, 0]) * (w[1, 1] - w[0, 1])
        if abs(d) < 1e-14:
            continue
        b1 = ((uu - w[0, 0]) * (w[2, 1] - w[0, 1]) - (w[2, 0] - w[0, 0]) * (vv - w[0, 1])) / d
        b2 = ((w[1, 0] - w[0, 0]) * (vv - w[0, 1]) - (uu - w[0, 0]) * (w[1, 1] - w[0, 1])) / d
        b0 = 1 - b1 - b2
        ok = (b0 >= -1e-6) & (b1 >= -1e-6) & (b2 >= -1e-6)
        pos = b0[..., None] * t[0] + b1[..., None] * t[1] + b2[..., None] * t[2]
        sub = G[np.ix_(ji, ii)]
        sub[ok] = pos[ok]
        G[np.ix_(ji, ii)] = sub
    return G


def extract_strip(P, U, N, periods=1, cols_per_period=16, rows=12, ground=0.0):
    """A chunk layer cut from a cliff belt: the straightest stretch of `periods` whole texture repeats, resampled on a
    regular grid, straightened along its centre line (arc length -> x, offset from the line -> z, outwards positive,
    height -> y above `ground`) and with its two end profiles made equal, so copies join without a seam.
    Returns (positions (n*3, 3), uvs (n*3, 2), length, top height) or None."""
    u_min, u_max = float(U[:, 0].min()), float(U[:, 0].max())
    if u_max - u_min < periods + 0.02:
        return None
    nu, nv = periods * cols_per_period, rows
    best = None
    # any start will do: a window of whole texture repeats joins its own copies seamlessly
    for start in np.arange(u_min + 0.01, u_max - periods - 0.01 + 1e-9, 0.125):
        sel = (U[:, 0] >= start) & (U[:, 0] <= start + periods)
        if sel.sum() < 6:
            continue
        v_lo, v_hi = float(np.percentile(U[sel, 1], 2)), float(np.percentile(U[sel, 1], 98))
        if v_hi - v_lo < 0.05:
            continue
        G = _resample(P, U, start, start + periods, v_lo, v_hi, nu, nv)
        good = ~np.isnan(G[..., 0])
        if good.mean() < 0.85 or not good.any(axis=1).all():
            continue
        for j in range(nu + 1):                              # holes at the belt's edges: the nearest node in its column
            col = G[j]
            ok = ~np.isnan(col[:, 0])
            if not ok.all():
                idx = np.arange(nv + 1)
                near = np.array([idx[ok][np.argmin(np.abs(idx[ok] - i))] for i in idx])
                G[j] = col[near]
        c = G[:, :, [0, 2]].mean(axis=1)
        chord = c[-1] - c[0]
        L = float(np.linalg.norm(chord))
        if L < 1e-3:
            continue
        dev = np.abs(_cross2(chord / L, c - c[0])).max() / L
        score = dev + 0.25 * (1 - good.mean())
        if best is None or score < best[0]:
            best = (score, start, G, v_lo, v_hi)
    if best is None:
        return None
    _score, u0, G, v_lo, v_hi = best
    c = G[:, :, [0, 2]].mean(axis=1)
    k = np.array([0.25, 0.5, 0.25])                          # a lightly smoothed centre line
    cs = c.copy()
    cs[1:-1] = k[0] * c[:-2] + k[1] * c[1:-1] + k[2] * c[2:]
    t = np.gradient(cs, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
    n = np.stack([t[:, 1], -t[:, 0]], axis=1)
    # which side is out: the belt's own normals face out (the game draws front faces only)
    inwin = (U[:, 0] >= u0) & (U[:, 0] <= u0 + periods)
    if inwin.any():
        jn = np.clip(((U[inwin, 0] - u0) / periods * nu).astype(int), 0, nu)
        if float(np.sum(N[inwin][:, [0, 2]] * n[jn])) < 0:
            n = -n
    x = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(cs, axis=0), axis=1))]
    z = np.einsum("jik,jk->ji", G[:, :, [0, 2]] - cs[:, None, :], n)
    y = G[:, :, 1] - ground
    # level top and bottom edges: each column stretched to the window's own top and bottom (a belt cut by the sea or
    # climbing a slope would otherwise give every copy a slanted, toothed edge)
    lo_c, hi_c = y.min(axis=1, keepdims=True), y.max(axis=1, keepdims=True)
    lo_a, hi_a = float(np.median(lo_c)), float(np.median(hi_c))
    y = lo_a + (y - lo_c) / np.maximum(hi_c - lo_c, 1e-6) * (hi_a - lo_a)
    w = np.linspace(0, 1, nu + 1)[:, None]                   # end profiles meet halfway: both ends the same
    my, mz = (y[0] + y[-1]) / 2, (z[0] + z[-1]) / 2
    y = y + (my - y[0])[None] * (1 - w) + (my - y[-1])[None] * w
    z = z + (mz - z[0])[None] * (1 - w) + (mz - z[-1])[None] * w
    X = np.broadcast_to(x[:, None], y.shape)
    grid = np.stack([X, y, z], axis=-1)
    us, vs = np.linspace(0, periods, nu + 1), np.linspace(v_lo, v_hi, nv + 1)
    uvg = np.stack(np.meshgrid(us, vs, indexing="ij"), axis=-1)
    pos, uv = [], []
    for j in range(nu):
        for i in range(nv):
            a, b, cc, d = (j, i), (j + 1, i), (j + 1, i + 1), (j, i + 1)
            for tri in ((a, b, cc), (a, cc, d)):
                pos += [grid[q] for q in tri]
                uv += [uvg[q] for q in tri]
    pos, uv = np.asarray(pos, np.float32), np.asarray(uv, np.float32)
    T = pos.reshape(-1, 3, 3)
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    if float(fn[:, 2].sum()) < 0:                           # face out (+z)
        order = np.arange(len(pos)).reshape(-1, 3)[:, [0, 2, 1]].ravel()
        pos, uv = pos[order], uv[order]
    return pos, uv, float(x[-1]), float(np.nanmax(y))


def _top_repeat(part):
    """World units per texture repeat of a ground part (least squares u ~ a x + b z)."""
    P, U = part.positions.astype(np.float64), part.uvs.astype(np.float64)
    A = np.c_[P[:, 0], P[:, 2], np.ones(len(P))]
    reps = []
    for k in (0, 1):
        sol, *_ = np.linalg.lstsq(A, U[:, k], rcond=None)
        g = math.hypot(sol[0], sol[1])
        if g > 1e-9:
            reps.append(1.0 / g)
    # an atlas (not laid flat) gives nonsense: kept to a believable range
    return float(np.clip(min(reps), 100.0, 1200.0)) if reps else 300.0


def extract_vanilla(romfs_model_dir, out_dir=None, only=None, log=None):
    """Cut the VANILLA chunks out of the game's worlds into the cache (or out_dir). Returns the preset folders made."""
    from .world import World
    from . import worldedit
    out_dir = Path(out_dir) if out_dir else cache_presets_dir()
    made = []
    by_world = {}
    for row in VANILLA:
        if only is None or row[0] in only:
            by_world.setdefault(row[1], []).append(row)
    for wid, rows in by_world.items():
        src = Path(romfs_model_dir) / ("CS_%s.Nin_NX_NVN.szs" % wid)
        if not src.exists():
            continue
        world = World(src)
        model = next(m.name for m in world.model.models if m.name.endswith("_World"))
        shapes = {sname: (mat, part) for _m, sname, mat, part in worldedit.world_shapes(world, {model})}
        for pid, _w, label, cliff, top, periods in rows:
            if cliff not in shapes:
                log and log("%s: %s not found" % (pid, cliff))
                continue
            mat, part = shapes[cliff]
            strips = _split_strips(part)
            got = None
            strips = [t for t in strips if np.ptp(t[1][:, 0]) >= periods + 0.02]
            strips.sort(key=lambda t: -len(t[0]))
            for P, U, N in strips[:8]:
                ground = 0.0 if P[:, 1].min() < 0 < P[:, 1].max() else float(P[:, 1].min())
                got = extract_strip(P, U, N, periods, ground=ground)
                if got:
                    break
            if not got:
                log and log("%s: no clean stretch of %s" % (pid, cliff))
                continue
            pos, uv, length, height = got
            cands = [p for _s, (m, p) in shapes.items() if m == top and p.texture]
            topp = max(cands, key=lambda p: p.triangle_count) if cands else None
            rim, rim_len, rim_label = None, 0.0, ""
            if pid in RIMS and RIMS[pid][0] in shapes:
                rpart = shapes[RIMS[pid][0]][1]
                rstrips = sorted(_split_strips(rpart), key=lambda t: -len(t[0]))
                loose = [t for t in rstrips if len(t[0]) <= 300]   # separate leaves (the front row)
                for rP, rU, rN in rstrips[:4]:
                    got_rim = extract_rim(rP, rU, rN, extra=loose)
                    if got_rim:
                        rim = Layer("rim", got_rim[0], got_rim[1], rpart.texture, rpart.color)
                        rim_len, rim_label = got_rim[2], RIMS[pid][1]
                        break
            pr = Preset(pid, label, [Layer("wall", pos, uv, part.texture, part.color)], length, height,
                        topp.texture if topp is not None else None, _top_repeat(topp) if topp is not None else 200.0,
                        topp.color if topp is not None else (0.3, 0.7, 0.3), wid, rim=rim, rim_length=rim_len,
                        rim_label=rim_label)
            made.append(save_preset(pr, out_dir / pid))
            log and log("%s: %.0f long, %.0f high" % (pid, length, height))
    presets(refresh=True)
    return made


def ensure_vanilla(romfs_model_dir):
    """Cut the vanilla chunks once (when the cache has none of them). True if they are there afterwards."""
    have = presets()
    missing = [r[0] for r in VANILLA if r[0] not in have]
    if missing and romfs_model_dir and Path(romfs_model_dir).is_dir():
        extract_vanilla(romfs_model_dir, only=set(missing))
    return all(r[0] in presets() for r in VANILLA)


# ---- building ---------------------------------------------------------------------------------------------------------
def _smooth_normals(P):
    """Per-corner normals averaged over the corners at the same place (smooth across chunk joins)."""
    T = P.reshape(-1, 3, 3).astype(np.float64)
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    key = np.round(P.astype(np.float64) / 0.01).astype(np.int64)
    _u, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    acc = np.zeros((inv.max() + 1, 3))
    np.add.at(acc, inv, np.repeat(fn, 3, axis=0))
    n = acc[inv]
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    return n.astype(np.float32)


class Hills:
    def __init__(self, hills):
        self.h = [(float(h["x"]), float(h["z"]), max(float(h.get("radius", 200)), 1.0), float(h.get("height", 60)))
                  for h in hills]

    def __call__(self, xz):
        xz = np.asarray(xz, np.float64).reshape(-1, 2)
        out = np.zeros(len(xz))
        for x, z, r, h in self.h:
            t = np.clip(1 - np.hypot(xz[:, 0] - x, xz[:, 1] - z) / r, 0, 1)
            out += h * t * t * (3 - 2 * t)
        return out


class Terrain:
    """A spec turned into islands that can be asked for their height anywhere (hills, ramps), then into parts."""

    def __init__(self, spec):
        self.spec = spec
        self.islands = []
        for isl in spec.get("islands", []):
            pts = isl.get("outline") or []
            if len(pts) < 3:
                continue
            c = Curve(pts, True, isl.get("curve", "catmull"))
            pr = preset(isl.get("style", DEFAULT_STYLE))
            H = max(float(isl.get("height", 120)), 1.0)
            f = H / pr.height
            reach = _cap_reach(isl, pr, f)
            poly = c.polygon(reach)
            self.islands.append({"spec": isl, "curve": c, "preset": pr, "H": H, "base": float(isl.get("base", 0)),
                                 "f": f, "poly": poly, "hills": None, "reach": reach})
        # each hill belongs to the highest island holding its centre
        for h in spec.get("hills", []):
            best = None
            for isl in self.islands:
                if inside(isl["poly"], [[h["x"], h["z"]]])[0] and (best is None or isl["base"] + isl["H"] > best["base"] + best["H"]):
                    best = isl
            if best is not None:
                best.setdefault("hill_list", []).append(h)
        for isl in self.islands:
            isl["hills"] = Hills(isl.get("hill_list", []))
        self.ramps = [r for r in spec.get("ramps", []) if r.get("a") and r.get("b")]

    def top_height(self, xz, floor=0.0):
        """Ground height at many (x, z): the highest island top over each (with its hills), else 0."""
        xz = np.asarray(xz, np.float64).reshape(-1, 2)
        h = np.full(len(xz), float(floor))              # outside every island: the sea / ground, or open air
        for isl in self.islands:
            m = inside(isl["poly"], xz)
            if m.any():
                h[m] = np.maximum(h[m], isl["base"] + isl["H"] + isl["hills"](xz[m]))
        for r in self.ramps:
            a, b = np.asarray(r["a"], float), np.asarray(r["b"], float)
            ha, hb = r["_ha"], r["_hb"]
            d = b - a
            L = max(float(np.linalg.norm(d)), 1e-6)
            t = ((xz - a) @ d) / (L * L)
            off = np.abs(_cross2(d / L, xz - a))
            m = (t >= 0) & (t <= 1) & (off <= float(r.get("width", 100)) / 2)
            if m.any():
                h[m] = np.maximum(h[m], ha + (hb - ha) * (t[m] * t[m] * (3 - 2 * t[m])))
        return h

    def resolve_ramps(self):
        """Each ramp's end heights, from the ground under its two ends (before the ramps themselves count)."""
        keep, self.ramps = self.ramps, []
        for r in keep:
            r["_ha"], r["_hb"] = (float(v) for v in self.top_height([r["a"], r["b"]]))
        self.ramps = keep


def _sweep(pr, curve, s0, s1, base, H, hills, tucks=(0.0, 0.0), ext=(0.0, 0.0), tag="", top_sink=0.0):
    """The preset's layers repeated along curve[s0..s1] (s1 may pass the end of a closed curve), as Parts with their
    s (arc length) per corner for the wall bake. ext: extra length before/after, over which the chunk sinks `tucks`
    units inwards (a style blend: each style disappears into the other)."""
    f = H / pr.height
    lw = pr.length * f
    span = (s1 + ext[1]) - (s0 - ext[0])
    n = max(1, int(round(span / lw)))
    stretch = span / (n * lw)
    parts = []
    for li, layer in enumerate(pr.layers):
        X = layer.positions
        k = np.arange(n)[:, None]
        S = (s0 - ext[0]) + (k * pr.length + X[None, :, 0]) * f * stretch
        S = S.reshape(-1)
        p, _t, nrm = curve.at(S)
        z = np.tile(X[:, 2], n) * f
        tuck = np.zeros_like(S)
        if ext[0] > 0:
            tuck += tucks[0] * np.clip((s0 - S) / ext[0], 0, 1)
        if ext[1] > 0:
            tuck += tucks[1] * np.clip((S - s1) / ext[1], 0, 1)
        z = z - tuck
        y = np.tile(X[:, 1], n) * f
        lift = hills(p) if hills is not None else 0.0
        Y = base + y * (1 + lift / H) - tuck * 0.15
        if top_sink > 0:                         # the top ring tucked under the grass edge (no sliver of cliff)
            Y = Y - top_sink * np.clip(np.tile(X[:, 1], n) / max(pr.height, 1e-6), 0, 1) ** 6
        xz = p + nrm * z[:, None]
        pos = np.c_[xz[:, 0], Y, xz[:, 1]].astype(np.float32)
        uv = np.tile(layer.uvs, (n, 1))
        S_ = S
        if curve.side > 0:                       # (along, up, out) is a mirror on this outline: keep faces facing out
            o = np.arange(len(pos)).reshape(-1, 3)[:, [0, 2, 1]].ravel()
            pos, uv, S_ = pos[o], uv[o], S[o]
        part = Part("terrain/%s%s_%d" % (pr.id, tag, li), pos, _smooth_normals(pos), uv, layer.texture, layer.color,
                    layer.mode)
        part.sweep = {"s": S_ - (s0 - ext[0]), "length": span, "ybot": float(base + min(0.0, X[:, 1].min()) * f),
                      "ytop": float(base + X[:, 1].max() * f + (max(hills.h, key=lambda h: h[3])[3] if hills and hills.h else 0)),
                      "curve": curve, "s0": s0 - ext[0]}
        parts.append(part)
    return parts


def rim_source(isl):
    """The preset whose grass edge goes round an island, or None: island "rim" = "style" (its own style's edge, if it
    has one), "none", or a preset id (that preset's edge, e.g. "generic" for the leafy one)."""
    choice = isl["spec"].get("rim", "style")
    if choice == "none":
        return None
    pr = isl["preset"] if choice == "style" else presets().get(choice)
    return pr if pr is not None and pr.rim is not None else None


def _rim_band(spec_isl, pr, f):
    """The grass edge an island gets, laid out across the edge: (g, edge, z across the edge per corner, y below its
    top per corner, corners' x along it, the edge's length), or None."""
    choice = spec_isl.get("rim", "style")
    src = None if choice == "none" else (pr if choice == "style" else presets().get(choice))
    if src is None or src.rim is None:
        return None
    g = max(float(spec_isl.get("rim_size", 1.0)), 0.05)
    edge = pr.cap_z * f + 0.5 - 4.0 * g
    X = src.rim.positions
    return g, edge, edge + X[:, 2] * g, (X[:, 1] - X[:, 1].max()) * g, X[:, 0], src.rim_length


def _cap_reach(spec_isl, pr, f):
    """How far out the top reaches: to the wall's top edge, and with a grass edge on under its band all along (the
    band does not always reach in as far as the wall: the top must, or the sky shows through between them)."""
    reach = pr.cap_z * f + 0.5
    band = _rim_band(spec_isl, pr, f)
    if band is None:
        return reach
    _g, _edge, zr, y, x, L = band
    flat = y > -0.1 * max(float(-y.min()), 1e-6)
    if not flat.any():
        return reach
    bins = np.clip((x[flat] / max(L, 1e-6) * 24).astype(int), 0, 23)
    inner = [float(zr[flat][bins == b].min()) for b in range(24) if (bins == b).any()]
    outer = [float(zr[flat][bins == b].max()) for b in range(24) if (bins == b).any()]
    # as far out under the band as it goes everywhere (seen from behind, under the band there is top, not sky)
    return max(reach, max(inner) + 1.5, float(np.percentile(outer, 25)) - 1.0)


def _rim_sink(isl):
    """How far the cliff's top must sink to stay under the grass edge: the edge's surface where it passes over the
    wall's top, at its lowest along the edge (plus a margin). 0 without a grass edge."""
    src = rim_source(isl)
    if src is None:
        return 0.0
    g = max(float(isl["spec"].get("rim_size", 1.0)), 0.05)
    pr, f = isl["preset"], isl["f"]
    edge = pr.cap_z * f + 0.5 - 4.0 * g
    P = np.concatenate([l.positions for l in pr.layers])
    wall_top = P[P[:, 1] >= pr.height * 0.98]
    r0, r1 = (float(wall_top[:, 2].min()) * f, float(wall_top[:, 2].max()) * f) if len(wall_top) else (0.0, 0.0)
    X = src.rim.positions
    zr = edge + X[:, 2] * g
    y = (X[:, 1] - X[:, 1].max()) * g
    # the band only (the hanging leaves, the loose front row among them, do not cover the wall's top)
    near = (zr >= r0 - 1.5) & (zr <= r1 + 1.5) & (y > -0.15 * max(float(-y.min()), 1e-6))
    if not near.any():
        return 2.0
    bins = np.clip((X[near, 0] / max(src.rim_length, 1e-6) * 24).astype(int), 0, 23)
    lows = [float(y[near][bins == b].max()) for b in range(24) if (bins == b).any()]
    return max(0.0, -min(lows)) + 0.6


def _rim_parts(isl):
    src = rim_source(isl)
    if src is None:
        return []
    g = max(float(isl["spec"].get("rim_size", 1.0)), 0.05)
    c, H, base, f = isl["curve"], isl["H"], isl["base"], isl["f"]
    lw = src.rim_length * g
    n = max(1, int(round(c.length / lw)))
    stretch = c.length / (n * lw)
    X = src.rim.positions
    k = np.arange(n)[:, None]
    S = ((k * src.rim_length + X[None, :, 0]) * g * stretch).reshape(-1)
    p, _t, nrm = c.at(S)
    pr = isl["preset"]
    edge = pr.cap_z * f + 0.5 - 4.0 * g                        # where the top ends (the edge reaches in over it)
    z = edge + np.tile(X[:, 2], n) * g
    top = base + H + isl["hills"](p) + 0.3                     # just over the top (H - CAP_SINK): no step, no fight
    drop = -np.tile(X[:, 1] - X[:, 1].max(), n) * g            # how far below the top each corner hangs
    Y = top - drop
    xz = p + nrm * z[:, None]
    pos = np.c_[xz[:, 0], Y, xz[:, 1]].astype(np.float32)
    # The edge merges with the top: the top's own texture, laid from above exactly as on the top and carried on down
    # the leaves (so the band over the top's edge is the top itself), the top's normal where it starts to hang, and
    # the top's bake read at the edge.
    rep_ = max(pr.top_repeat, 1e-6)
    uv = np.c_[xz[:, 0] / rep_, xz[:, 1] / rep_ + drop / rep_].astype(np.float32)
    bxz = p + nrm * (edge - 2.0)
    if c.side > 0:                               # mirrored on this outline (see _sweep)
        o = np.arange(len(pos)).reshape(-1, 3)[:, [0, 2, 1]].ravel()
        pos, uv, drop, bxz = pos[o], uv[o], drop[o], bxz[o]
    nr = _smooth_normals(pos)
    depth = max(float(drop.max()), 1e-6)
    w = np.clip(drop / (0.35 * depth), 0, 1)[:, None]          # 0 on the band, 1 a third of the way down
    nr = (np.array([0.0, 1.0, 0.0]) * (1 - w) + nr * w)
    nr = (nr / np.maximum(np.linalg.norm(nr, axis=1, keepdims=True), 1e-12)).astype(np.float32)
    part = Part("terrain/%s_rim" % src.id, pos, nr, uv, pr.top_texture, pr.top_color)
    part.planar = True                           # baked with the top (one map: no change of shade at the edge)
    part.bake_xz = bxz.astype(np.float32)
    return [part]


def _cap(isl, cell):
    """The filled top. With a grass edge its rim curls down under the edge's band (like the game's rounded lip), so
    there is no open seam to see under from any side."""
    pr, H, base, c = isl["preset"], isl["H"], isl["base"], isl["curve"]
    curl = _rim_sink(isl) + 1.0 if rim_source(isl) is not None else 0.0
    w = max(2.5 * curl, 6.0) if curl else 0.0
    if curl:                                     # the curl starts outside the wall's top edge (never under it)
        Pw = np.concatenate([l.positions for l in pr.layers])
        top_ring = Pw[Pw[:, 1] >= pr.height * 0.98]
        r1 = float(top_ring[:, 2].max()) * isl["f"] if len(top_ring) else -1e9
        w = min(w, isl["reach"] - (r1 + 0.5))
        if w < 2.0:
            curl, w = 0.0, 0.0
    V, T = fill_polygon(c.polygon(isl["reach"] - w) if curl else isl["poly"], cell)
    if not len(T):
        return []
    y = base + H - CAP_SINK + isl["hills"](V)
    P3 = np.c_[V[:, 0], y, V[:, 1]]
    pos = P3[T.reshape(-1)].astype(np.float32)
    if curl:                                     # the curled ring: rows from the flat top out to the reach
        sp, _t, nn = c.at(c.s[:-1])
        rows = []
        for k in range(4):
            q = k / 3.0
            xz = sp + nn * (isl["reach"] - w * (1 - q))
            rows.append(np.c_[xz[:, 0], base + H - CAP_SINK + isl["hills"](xz) - curl * q * q, xz[:, 1]])
        ring = []
        m = len(sp)
        for k in range(3):
            a, b = rows[k], rows[k + 1]
            for i in range(m):
                j = (i + 1) % m
                ring += [a[i], b[i], b[j], a[i], b[j], a[j]]
        ring = np.asarray(ring, np.float32)
        Tr = ring.reshape(-1, 3, 3)
        fn = np.cross(Tr[:, 1] - Tr[:, 0], Tr[:, 2] - Tr[:, 0])
        if float(fn[:, 1].sum()) < 0:
            ring = Tr[:, [0, 2, 1]].reshape(-1, 3)
        pos = np.vstack([pos, ring])
    uv = (pos[:, [0, 2]] / pr.top_repeat).astype(np.float32)
    part = Part("terrain/%s_top" % pr.id, pos, _smooth_normals(pos), uv, pr.top_texture, pr.top_color)
    part.planar = True
    return [part]


def _ramp_parts(terrain, r, cell):
    a, b = np.asarray(r["a"], float), np.asarray(r["b"], float)
    ha, hb = r["_ha"], r["_hb"]
    w = float(r.get("width", 100))
    isl = max(terrain.islands, key=lambda i: inside(i["poly"], [b])[0] * (i["base"] + i["H"]), default=None)
    pr = isl["preset"] if isl else preset(DEFAULT_STYLE)
    d = b - a
    L = max(float(np.linalg.norm(d)), 1e-6)
    t_ = d / L
    side = np.array([t_[1], -t_[0]])
    n = max(2, int(L / max(cell / 2, 1)))
    ts = np.linspace(0, 1, n + 1)
    hs = ha + (hb - ha) * ts * ts * (3 - 2 * ts)
    centre = a[None] + d[None] * ts[:, None]
    cols = 4
    top, uv = [], []
    for j in range(n):
        for i in range(cols):
            q = []
            for (jj, ii) in ((j, i), (j + 1, i), (j + 1, i + 1), (j, i + 1)):
                xz = centre[jj] + side * (ii / cols - 0.5) * w
                q.append((np.array([xz[0], hs[jj] + 0.2, xz[1]]), xz / pr.top_repeat))
            for tri in ((0, 2, 1), (0, 3, 2)):
                for k in tri:
                    top.append(q[k][0]); uv.append(q[k][1])
    parts = []
    pos = np.asarray(top, np.float32)
    T = pos.reshape(-1, 3, 3)
    if float(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])[:, 1].sum()) < 0:
        order = np.arange(len(pos)).reshape(-1, 3)[:, [0, 2, 1]].ravel()
        pos, uv = pos[order], np.asarray(uv)[order]
    p = Part("terrain/ramp_top", pos, _smooth_normals(pos), np.asarray(uv, np.float32), pr.top_texture, pr.top_color)
    p.planar = True
    parts.append(p)
    wall = max(pr.layers, key=lambda l: np.ptp(l.positions[:, 1]))
    v0, v1 = float(wall.uvs[:, 1].min()), float(wall.uvs[:, 1].max())
    period = pr.length * (max(ha, hb, 1.0) / pr.height) / max(float(np.ptp(wall.uvs[:, 0])), 1e-6)
    low = min(ha, hb) - 4.0
    sp, su = [], []
    for sgn in (-1, 1):
        for j in range(n):
            e0, e1 = centre[j] + side * sgn * w / 2, centre[j + 1] + side * sgn * w / 2
            y0, y1 = hs[j], hs[j + 1]
            if max(y0, y1) - low < 1.0:
                continue
            quad = [(e0, low), (e1, low), (e1, y1), (e0, y0)]
            u = [ts[j] * L / period, ts[j + 1] * L / period]
            for k in (0, 1, 2, 0, 2, 3):
                e, yy = quad[k]
                sp.append([e[0], yy, e[1]])
                frac = (yy - low) / max(max(ha, hb) - low, 1.0)
                su.append([u[0] if k in (0, 3) else u[1], v1 - (v1 - v0) * frac])
    if sp:
        spos = np.asarray(sp, np.float32)
        T = spos.reshape(-1, 3, 3)
        fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        cen = T.mean(axis=1)[:, [0, 2]]
        out = np.einsum("ij,ij->i", fn[:, [0, 2]], cen - (a + b) / 2) < 0
        order = np.arange(len(spos)).reshape(-1, 3)
        order[out] = order[out][:, [0, 2, 1]]
        order = order.ravel()
        spos, su = spos[order], np.asarray(su, np.float32)[order]
        q = Part("terrain/ramp_wall", spos, _smooth_normals(spos), su, wall.texture, wall.color)
        q.planar = True
        parts.append(q)
    return parts


def _path_parts(terrain, path):
    pts = path.get("points") or []
    if len(pts) < 2:
        return []
    w = float(path.get("width", 40))
    c = Curve(pts, False, "catmull")
    n = max(2, int(c.length / (w / 3)))
    s = np.linspace(0, c.length, n + 1)
    p, t, nrm = c.at(s)
    cols = 4
    across = np.linspace(-0.5, 0.5, cols + 1)
    grid = p[:, None, :] - nrm[:, None, :] * (across[None, :, None] * w)
    h = terrain.top_height(grid.reshape(-1, 2)).reshape(n + 1, cols + 1) + LIFT_PATH
    pos, uv = [], []
    for j in range(n):
        for i in range(cols):
            q = [(j, i), (j + 1, i), (j + 1, i + 1), (j, i + 1)]
            for tri in ((0, 1, 2), (0, 2, 3)):
                for k in tri:
                    jj, ii = q[k]
                    pos.append([grid[jj, ii, 0], h[jj, ii], grid[jj, ii, 1]])
                    uv.append([s[jj] / (w * 2.0), 1.0 - ii / cols])
    pos = np.asarray(pos, np.float32)
    uv = np.asarray(uv, np.float32)
    T = pos.reshape(-1, 3, 3)
    if float(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])[:, 1].sum()) < 0:
        order = np.arange(len(pos)).reshape(-1, 3)[:, [0, 2, 1]].ravel()
        pos, uv = pos[order], uv[order]
    tex = str(PATH_TEXTURE) if PATH_TEXTURE.exists() else None
    part = Part("terrain/path", pos, _smooth_normals(pos), uv, tex, (0.93, 0.55, 0.15), "mask" if tex else "opaque")
    part.wrap = ("repeat", "clamp")
    part.planar = True
    return [part]


def _segments(isl):
    """[(s0, s1, preset, (tuck before, after), (ext before, after))] around an island: one style, or two blended."""
    c, pr = isl["curve"], isl["preset"]
    bl = isl["spec"].get("blend") or {}
    other = bl.get("style")
    if not other or other == pr.id:
        return [(0.0, c.length, pr, (0, 0), (0, 0))]
    a = float(bl.get("start", 0.25)) % 1.0 * c.length
    b = float(bl.get("end", 0.6)) % 1.0 * c.length
    if b <= a:
        b += c.length
    width = min(max(float(bl.get("width", 150)), 0.0), (b - a) / 2, (c.length - (b - a)) / 2)
    tuck = 0.12 * isl["H"]
    pb = preset(other)
    return [(b, a + c.length, pr, (tuck, tuck), (width / 2, width / 2)),
            (a, b, pb, (tuck, tuck), (width / 2, width / 2))]


def build_parts(spec, cell=None):
    """(parts, terrain): every wall, top, ramp and path of a spec (no baking)."""
    terrain = Terrain(spec)
    terrain.resolve_ramps()
    parts = []
    for isl in terrain.islands:
        cell_ = cell or max(20.0, min(80.0, isl["curve"].length / 120))
        for k, (s0, s1, pr, tucks, ext) in enumerate(_segments(isl)):
            H = isl["H"]
            parts += _sweep(pr, isl["curve"], s0, s1, isl["base"], H, isl["hills"], tucks, ext, tag="_%d" % k,
                            top_sink=_rim_sink(isl))
        parts += _cap(isl, cell_)
        parts += _rim_parts(isl)
    for r in terrain.ramps:
        parts += _ramp_parts(terrain, r, cell or 40.0)
    for p in spec.get("paths", []):
        parts += _path_parts(terrain, p)
    parts += _sea_parts(spec, parts)
    return parts, terrain


def _sea_parts(spec, parts):
    """The sea (or flat ground) round the islands: a sheet at sea.level over sea.area ([x0, z0, x1, z1], default the
    islands' footprint and a third more), in cells so the baked shadows fall on it."""
    sea = spec.get("sea") or {}
    if not sea.get("on", True) or not parts:
        return []
    area = sea.get("area")
    if not area:
        allp = np.concatenate([p.positions for p in parts])
        lo, hi = allp.min(axis=0), allp.max(axis=0)
        m = 0.33 * max(hi[0] - lo[0], hi[2] - lo[2])
        area = [lo[0] - m, lo[2] - m, hi[0] + m, hi[2] + m]
    x0, z0, x1, z1 = (float(v) for v in area)
    n = 32
    xs, zs = np.linspace(x0, x1, n + 1), np.linspace(z0, z1, n + 1)
    y = float(sea.get("level", 0.0))
    pos = []
    for j in range(n):
        for i in range(n):
            a, b, c, d = (xs[i], zs[j]), (xs[i + 1], zs[j]), (xs[i + 1], zs[j + 1]), (xs[i], zs[j + 1])
            for q in (a, d, c, a, c, b):                    # counter-clockwise seen from above
                pos.append([q[0], y, q[1]])
    pos = np.asarray(pos, np.float32)
    nrm = np.tile(np.array([0, 1, 0], np.float32), (len(pos), 1))
    tex = sea.get("texture")
    rep = float(sea.get("repeat", 400.0))
    part = Part("terrain/sea", pos, nrm, (pos[:, [0, 2]] / rep).astype(np.float32), tex if tex and Path(tex).exists() else None,
                tuple(sea.get("color", (0.22, 0.5, 0.85))))
    part.planar = True
    return [part]


# ---- baked shadows ----------------------------------------------------------------------------------------------------
def _sun(spec):
    b = spec.get("bake") or {}
    az, el = math.radians(float(b.get("azimuth", 35))), math.radians(float(b.get("elevation", 55)))
    return np.array([math.cos(el) * math.sin(az), math.sin(el), math.cos(el) * math.cos(az)])


class HeightGrid:
    """The terrain's top heights rasterised once (size x size over x0, z0 .. + ext), sampled bilinearly; 0 outside."""

    def __init__(self, terrain, x0, z0, ext, size, floor=0.0):
        self.x0, self.z0, self.cell, self.size = x0, z0, ext / size, size
        g = (np.arange(size) + 0.5) * self.cell
        X, Z = np.meshgrid(x0 + g, z0 + g)
        self.xz = np.c_[X.ravel(), Z.ravel()]
        self.floor = float(floor)
        self.h = terrain.top_height(self.xz, floor).reshape(size, size)

    def __call__(self, xz):
        xz = np.asarray(xz, np.float64).reshape(-1, 2)
        fx = (xz[:, 0] - self.x0) / self.cell - 0.5
        fz = (xz[:, 1] - self.z0) / self.cell - 0.5
        i0, j0 = np.floor(fz).astype(int), np.floor(fx).astype(int)
        tz, tx = fz - i0, fx - j0
        n = self.size

        def at(i, j):
            ok = (i >= 0) & (i < n) & (j >= 0) & (j < n)
            return np.where(ok, self.h[np.clip(i, 0, n - 1), np.clip(j, 0, n - 1)], self.floor)
        return (at(i0, j0) * (1 - tx) * (1 - tz) + at(i0, j0 + 1) * tx * (1 - tz) + at(i0 + 1, j0) * (1 - tx) * tz
                + at(i0 + 1, j0 + 1) * tx * tz)


def _shade(heights, xz, y, nrm, sun, reach, steps=10, dirs=8):
    """Light (0..1) at points: open sky (heightfield horizons) times sunlight (not in shadow, facing the sun).
    heights: a HeightGrid."""
    xz = np.asarray(xz, np.float64)
    occl = np.zeros(len(xz))
    wsum = np.zeros(len(xz))
    for k in range(dirs):
        a = 2 * math.pi * k / dirs
        d = np.array([math.cos(a), math.sin(a)])
        w = np.clip(0.35 + nrm[:, [0, 2]] @ d, 0, None) if nrm is not None else np.ones(len(xz))
        horizon = np.zeros(len(xz))
        for i in range(1, steps + 1):
            r = reach * (i / steps) ** 1.5
            h = heights(xz + d * r) - y
            horizon = np.maximum(horizon, np.clip(h / r, 0, None))
        occl += w * np.sin(np.arctan(horizon))
        wsum += w
    sky = 1 - occl / np.maximum(wsum, 1e-9)
    lit = np.ones(len(xz))
    sd = sun[[0, 2]] / max(np.linalg.norm(sun[[0, 2]]), 1e-9)
    rise = sun[1] / max(np.linalg.norm(sun[[0, 2]]), 1e-6)
    for i in range(1, 17):
        r = reach * 1.5 * (i / 16) ** 1.3
        h = heights(xz + sd * r)
        lit = np.where(h > y + rise * r + 1.0, 0.0, lit)
    ndl = np.clip((nrm @ sun) / max(sun[1], 1e-3), 0, 1) if nrm is not None else 1.0
    return np.clip(sky, 0, 1) * (0.55 + 0.45 * lit * ndl)


def bake(parts, terrain, out_dir, size=160):
    """Ambient occlusion and sun shadow into bake textures (the game's Bake_*_b00 slot: 240 = open, lit ground):
    one top-down map for the tops, ramps and paths, one strip per wall sweep (along it, up it). Sets each Part's
    `bake` (PNG path), `bake_uvs` and `preview_shade` (what the 3D view multiplies its colour by)."""
    from .model3d import write_png
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sun = _sun(terrain.spec)
    allp = np.concatenate([p.positions for p in parts])
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    pad = 0.02 * max(hi[0] - lo[0], hi[2] - lo[2], 1.0)
    x0, z0 = lo[0] - pad, lo[2] - pad
    ext = max(hi[0] - lo[0], hi[2] - lo[2]) + 2 * pad
    reach = max(float(max((i["H"] for i in terrain.islands), default=100.0)) * 2.5, 50.0)
    # tops: a top-down map
    sea = terrain.spec.get("sea") or {}
    # with no sea the islands float: what lies round them is open air, not ground that shades their walls
    floor = float(sea.get("level", 0.0)) if sea.get("on", True) else -1e5
    grid = HeightGrid(terrain, x0, z0, ext, size, floor)
    xz, Y = grid.xz, grid.h.ravel()
    gz, gx = np.gradient(grid.h, grid.cell)
    gx, gz = gx.ravel(), gz.ravel()
    nrm = np.c_[-gx, np.ones(len(gx)), -gz]
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    nrm[np.abs(gx) + np.abs(gz) > 2.0] = (0, 1, 0)           # a cliff edge in the map: not a slope
    top = _shade(grid, xz, Y, nrm, sun, reach)
    if floor < -1e4:                             # open air round floating islands: nothing there to shade, and
        top[Y < -1e4] = 1.0                      # no black for the blur and the texture filter to bleed onto the edge
    top = _blur(top.reshape(size, size))
    top_png = out_dir / "bake_top.png"
    _write_bake(write_png, top_png, top)
    walls = []
    for i, p in enumerate(parts):
        if getattr(p, "planar", False):
            p.bake = str(top_png)
            bxz = getattr(p, "bake_xz", None)
            bxz = p.positions[:, [0, 2]] if bxz is None else bxz
            p.bake_uvs = np.c_[(bxz[:, 0] - x0) / ext, (bxz[:, 1] - z0) / ext].astype(np.float32)
            p.preview_shade = _sample(top, p.bake_uvs)
        elif getattr(p, "sweep", None):
            sw = p.sweep
            key = (id(sw["curve"]), sw["s0"], sw["length"], sw.get("rim", False))
            found = next((w for w in walls if w[0] == key), None)
            if found is None:
                cols = int(min(1024, max(64, sw["length"] / 10))) // 4 * 4
                rows = 24
                ss = sw["s0"] + (np.arange(cols) + 0.5) / cols * sw["length"]
                pp, _t, nn = sw["curve"].at(ss)
                ys = sw["ybot"] + (np.arange(rows) + 0.5) / rows * (sw["ytop"] - sw["ybot"])
                PX = np.repeat(pp + nn * 2.0, rows, axis=0)
                NN = np.c_[np.repeat(nn[:, 0], rows), np.zeros(cols * rows), np.repeat(nn[:, 1], rows)]
                YY = np.tile(ys, cols)
                img = _blur(_shade(grid, PX, YY, NN, sun, reach).reshape(cols, rows).T * 0.92, wrap=sw["curve"].closed)
                png = out_dir / ("bake_wall%02d.png" % len(walls))
                _write_bake(write_png, png, img)
                found = (key, png, img)
                walls.append(found)
            _k, png, img = found
            p.bake = str(png)
            p.bake_uvs = np.c_[np.clip(sw["s"] / sw["length"], 0, 1),
                               np.clip((p.positions[:, 1] - sw["ybot"]) / max(sw["ytop"] - sw["ybot"], 1e-6), 0, 1)
                               ].astype(np.float32)
            p.preview_shade = _sample(img, p.bake_uvs)
    return parts


def _blur(img, r=2, passes=2, wrap=False):
    """A soft box blur (the horizon steps would leave rings round every cliff). wrap: the strip's two ends meet."""
    out = np.asarray(img, np.float64)
    for _ in range(passes):
        for axis in (0, 1):
            mode = "wrap" if (wrap and axis == 1) else "edge"
            pad = [(0, 0), (0, 0)]
            pad[axis] = (r, r)
            q = np.pad(out, pad, mode=mode)
            c = np.cumsum(q, axis=axis)
            c = np.concatenate([np.zeros_like(np.take(c, [0], axis=axis)), c], axis=axis)
            n = out.shape[axis]
            out = (np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis) - np.take(c, np.arange(0, n), axis=axis)) / (2 * r + 1)
    return out


def _write_bake(write_png, path, shade):
    v = np.clip(np.round(240 * shade), 40, 255).astype(np.uint8)
    rgba = np.dstack([v, v, v, np.full_like(v, 255)])
    write_png(path, rgba)


def _sample(img, uv):
    h, w = img.shape
    i = np.clip((uv[:, 1] * h).astype(int), 0, h - 1)
    j = np.clip((uv[:, 0] * w).astype(int), 0, w - 1)
    return (np.clip(240 * img[i, j], 40, 255) / 240.0).astype(np.float32)


# ---- spec files -------------------------------------------------------------------------------------------------------
def new_spec():
    return {"format": FORMAT, "version": VERSION, "islands": [], "hills": [], "ramps": [], "paths": [],
            "sea": {"on": True, "level": 0.0, "color": [0.22, 0.5, 0.85]},
            "bake": {"on": True, "azimuth": 35, "elevation": 55}}


def save_spec(spec, folder):
    """Write the spec as <folder>/terrain_<hash>.kdxterrain (a new name per content: undo keeps the old file).
    Returns its path."""
    data = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    path = Path(folder) / ("terrain_%s%s" % (hashlib.sha1(data.encode()).hexdigest()[:12], EXTENSION))
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(data, encoding="utf-8")
    return path


def load_spec(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != FORMAT:
        raise ValueError("%s is not a Koopatlas DX terrain." % Path(path).name)
    return data


def build(spec, out_dir=None):
    """The terrain as an ObjModel (bake textures written into out_dir when baking is on)."""
    parts, terrain = build_parts(spec)
    if parts and (spec.get("bake") or {}).get("on", True) and out_dir is not None:
        bake(parts, terrain, out_dir)
    model = ObjModel(parts)
    return model


def load(path):
    """A .kdxterrain file as an ObjModel (model3d.load calls this): built next to it, bakes in <file>.bake/."""
    path = Path(path)
    from .objmodel import ObjError
    try:
        spec = load_spec(path)
    except (OSError, ValueError) as e:
        raise ObjError(str(e))
    model = build(spec, path.with_suffix(".bake"))
    if not model.parts:
        raise ObjError("%s has no islands yet." % path.name)
    model.path = path
    return model


def height_at(spec, x, z):
    """Ground height of a spec at one point (islands, hills, ramps)."""
    t = Terrain(spec)
    t.resolve_ramps()
    return float(t.top_height([[x, z]])[0])
