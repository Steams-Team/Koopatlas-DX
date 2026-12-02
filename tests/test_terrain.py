#!/usr/bin/env python3
"""
Terrain builder tests (kdx.terrainkit, the World Maker's Terrain tab): curves, filled tops, the chunk sweep and its
seamless joins, hills, ramps, style blends, paths, baked shadows, the .kdxterrain ground, the export's bake textures.

    python tests/test_terrain.py [<romfs folder>]

Without the romfs only the shipped `generic` style is used. With it, every vanilla style is cut from the game's worlds
(into a temporary folder) and checked, and a terrain world is exported (needs the .NET runtime) and must stay under
the size limit. The editor checks need OpenGL 3.3.
"""
import math
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtTest import QTest

fmt = QtGui.QSurfaceFormat()
fmt.setVersion(3, 3); fmt.setProfile(QtGui.QSurfaceFormat.CoreProfile); fmt.setDepthBufferSize(24)
QtGui.QSurfaceFormat.setDefaultFormat(fmt)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
import numpy as np
from kdx import export2d, model3d, modelref, project2d, romfs, terrainkit as tk

results = []


def check(label, ok, detail=""):
    results.append((label, bool(ok)))
    print(("PASS " if ok else "FAIL ") + label + ((" -- " + str(detail)) if (not ok and detail is not None and str(detail)) else ""))


TMP = Path(tempfile.mkdtemp(prefix="kdx_terrain_")).resolve()


def boundary_edges(P, weld=0.01):
    """Edges used by one triangle only (positions welded)."""
    key = np.round(P.astype(np.float64) / weld).astype(np.int64)
    _u, inv = np.unique(key, axis=0, return_inverse=True)
    t = inv.reshape(-1, 3)
    e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    e = e[e[:, 0] != e[:, 1]]
    uniq, cnt = np.unique(e, axis=0, return_counts=True)
    return uniq[cnt == 1], _u * weld


def seamless(pr, H=160.0):
    """A preset swept round a circle has no open edges at its joins: its open edges are exactly n copies of the chunk's
    own open edges that are not on its two ends."""
    ok = True
    for li, layer in enumerate(pr.layers):
        be, V = boundary_edges(layer.positions)
        on_end = lambda i: abs(V[i, 0]) < 0.02 or abs(V[i, 0] - pr.length) < 0.02
        inner = sum(1 for a, b in be if not (on_end(a) and on_end(b)))
        ang = np.linspace(0, 2 * math.pi, 40, endpoint=False)
        c = tk.Curve([[800 * math.cos(a), 800 * math.sin(a)] for a in ang], True)
        parts = tk._sweep(pr, c, 0.0, c.length, 0.0, H, None)
        f = H / pr.height
        n = max(1, int(round(c.length / (pr.length * f))))
        got = len(boundary_edges(parts[li].positions, weld=0.01 * max(f, 1.0))[0])
        ok = ok and got == n * inner
        if got != n * inner:
            print("   %s layer %d: %d open edges, expected %d x %d" % (pr.id, li, got, n, inner))
    return ok


def rim_seamless(pr):
    """The grass edge swept round a circle: its open edges are n copies of the edge's own, minus those on its ends."""
    be, V = boundary_edges(pr.rim.positions)
    L = pr.rim_length
    on_end = lambda i: abs(V[i, 0]) < 0.02 or abs(V[i, 0] - L) < 0.02
    inner = sum(1 for a, b in be if not (on_end(a) and on_end(b)))
    ang = np.linspace(0, 2 * math.pi, 40, endpoint=False)
    spec_ = tk.new_spec(); spec_["sea"]["on"] = False; spec_["bake"]["on"] = False
    spec_["islands"] = [{"outline": [[800 * math.cos(a), 800 * math.sin(a)] for a in ang], "style": pr.id, "height": 160,
                         "rim": pr.id}]
    parts_, _t = tk.build_parts(spec_)
    rim = next(q for q in parts_ if q.material.endswith("_rim"))
    c = tk.Curve(spec_["islands"][0]["outline"], True)
    n = max(1, int(round(c.length / L)))
    got = len(boundary_edges(rim.positions)[0])
    if got != n * inner:
        print("   %s rim: %d open edges, expected %d x %d" % (pr.id, got, n, inner))
    return got == n * inner


def rim_ends_meet(pr, tol=0.15):
    """The game's leaves overlap in two rows, so no cut misses them all: the belt's two cut ends must still meet
    closely (every end point within tol of the rim's depth of a point on the other end). The loose front-row leaves
    are kept whole, so they may reach past the ends."""
    P, L = pr.rim.positions, pr.rim_length
    e0, e1 = P[np.abs(P[:, 0]) < 0.01][:, 1:], P[np.abs(P[:, 0] - L) < 0.01][:, 1:]   # the belt's two cuts
    if not len(e0) or not len(e1):
        return False
    d = np.sqrt(((e1[:, None] - e0[None]) ** 2).sum(-1))
    depth = float(-P[:, 1].min())
    return max(d.min(1).max(), d.min(0).max()) < tol * depth


# ---- curves and tops ---------------------------------------------------------------------------------------------------
sq = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]
cm = tk.Curve(sq, True, "catmull", per_span=32)
check("a smooth (Catmull-Rom) outline passes through its points",
      all(np.min(np.linalg.norm(cm.q - p, axis=1)) < 1e-6 for p in np.asarray(sq, float)))
ang = np.linspace(0, 2 * math.pi, 16, endpoint=False)
circle = [[500 * math.cos(a), 500 * math.sin(a)] for a in ang]
cn = tk.Curve(circle, True, "nurbs", per_span=32)
r = np.linalg.norm(cn.q, axis=1)
check("a closed NURBS (uniform cubic B-spline) of points on a circle stays a circle just inside it (as Blender draws it)",
      np.all(r < 500) and np.all(r > 480) and np.ptp(r) < 2, (r.min(), r.max()))
check("arc length of the circle curve is about 2 pi r", abs(cn.length - 2 * math.pi * r.mean()) < 5, cn.length)
p, t, n = cn.at(np.linspace(0, cn.length, 50))
check("outward normals point away from the inside, whichever way the outline was drawn",
      np.all(np.einsum("ij,ij->i", n, p) > 0) and
      np.all(np.einsum("ij,ij->i", tk.Curve(circle[::-1], True, "nurbs").at([10.0])[2], tk.Curve(circle[::-1], True, "nurbs").at([10.0])[0]) > 0))
V, T = tk.fill_polygon(cm.polygon(), 40.0)
tri = V[T]
area = 0.5 * np.abs((tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) - (tri[:, 1, 1] - tri[:, 0, 1]) * (tri[:, 2, 0] - tri[:, 0, 0])).sum()
poly = cm.polygon()
parea = 0.5 * abs(np.sum(poly[:, 0] * np.roll(poly[:, 1], -1) - np.roll(poly[:, 0], -1) * poly[:, 1]))
check("the island top fills its outline exactly (grid cells clipped to the curve)", abs(area - parea) / parea < 1e-3, (area, parea))
star = [[(400 if k % 2 else 900) * math.cos(a), (400 if k % 2 else 900) * math.sin(a)] for k, a in enumerate(np.linspace(0, 2 * math.pi, 10, endpoint=False))]
V2, T2 = tk.fill_polygon(star, 50.0)
tri = V2[T2]
a2 = 0.5 * np.abs((tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) - (tri[:, 1, 1] - tri[:, 0, 1]) * (tri[:, 2, 0] - tri[:, 0, 0])).sum()
s = np.asarray(star)
sa = 0.5 * abs(np.sum(s[:, 0] * np.roll(s[:, 1], -1) - np.roll(s[:, 0], -1) * s[:, 1]))
check("a concave (star) outline is filled without spilling over", abs(a2 - sa) / sa < 1e-3, (a2, sa))
cr = (tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) - (tri[:, 1, 1] - tri[:, 0, 1]) * (tri[:, 2, 0] - tri[:, 0, 0])
check("the top's triangles all face up (the game draws front faces only)", np.all(cr <= 1e-9))

# ---- the shipped style and a built island ------------------------------------------------------------------------------
ps = tk.presets(refresh=True)
gen = ps.get("generic")
check("the generic style (the sample .blend's wall and skirt) ships with the app", gen is not None and len(gen.layers) == 2
      and all(Path(l.texture).exists() for l in gen.layers) and Path(gen.top_texture).exists() and gen.thumbnail)
check("generic: its copies join without a seam (no open edges at the joins)", gen is not None and seamless(gen))
check("generic carries the leafy grass edge (hanging leaves, the top's own texture)", gen is not None and gen.rim is not None
      and gen.rim.texture is None and gen.rim.positions[:, 1].min() < -20 and gen.rim.positions[:, 2].max() > 5)
check("the leafy grass edge's copies join without a seam", gen is not None and rim_seamless(gen))
outline = [[1500 + r * math.cos(a), 1200 + r * math.sin(a)] for a, r in zip(np.linspace(0, 2 * math.pi, 8, endpoint=False),
                                                                          [900, 700, 1000, 650, 950, 800, 1050, 700])]
inner = [[1500 + 300 * math.cos(a), 1100 + 250 * math.sin(a)] for a in np.linspace(0, 2 * math.pi, 6, endpoint=False)]
spec = tk.new_spec()
spec["islands"] = [{"outline": outline, "style": "generic", "height": 160},
                   {"outline": inner, "style": "generic", "height": 120, "base": 160}]
spec["hills"] = [{"x": 1900, "z": 1500, "radius": 350, "height": 90}]
spec["ramps"] = [{"a": [1500, 1600], "b": [1500, 1200], "width": 110}]
spec["paths"] = [{"points": [[900, 1200], [1300, 1600], [1500, 1700]], "width": 45}]
spec["sea"]["area"] = [0, 0, 3000, 2400]
path = tk.save_spec(spec, TMP / "terrain")
check("a spec is saved under a name of its content (a changed terrain is a new file: undo keeps the old one)",
      path.suffix == ".kdxterrain" and tk.save_spec(spec, TMP / "terrain") == path and
      tk.save_spec(dict(spec, hills=[]), TMP / "terrain") != path)
m = model3d.load(path)
mats = [q.material for q in m.parts]
check("model3d.load builds a .kdxterrain: walls, tops, grass edges, ramp, path and sea",
      sum(x == "terrain/generic_rim" for x in mats) == 2 and any("generic_0" in x for x in mats) and sum(x.endswith("generic_top") for x in mats) == 2 and "terrain/ramp_top" in mats
      and "terrain/path" in mats and "terrain/sea" in mats, mats)
check("the tiers stand where asked: the top at 160, the upper tier at 280, a hill 90 higher, the sea at 0",
      abs(tk.height_at(spec, 1300, 1500) - 160) < 1e-6 and abs(tk.height_at(spec, 1500, 1100) - 280) < 1e-6
      and abs(tk.height_at(spec, 1900, 1500) - 250) < 1e-6 and tk.height_at(spec, 50, 50) == 0)
top = next(q for q in m.parts if q.material.endswith("_top"))
check("the top is a filled, textured surface just under the wall's rim", top.texture and Path(top.texture).exists()
      and abs(float(np.median(top.positions[:, 1])) - (160 - tk.CAP_SINK)) < 30)
ramp = next(q for q in m.parts if q.material == "terrain/ramp_top")
check("the ramp climbs from the lower top to the upper tier", ramp.positions[:, 1].min() < 165 and ramp.positions[:, 1].max() > 275,
      (ramp.positions[:, 1].min(), ramp.positions[:, 1].max()))
pth = next(q for q in m.parts if q.material == "terrain/path")
hp = tk.Terrain(spec); hp.resolve_ramps()
under = hp.top_height(pth.positions[:, [0, 2]])
check("the path follows the ground (hills and ramps included) a little above it",
      np.all(np.abs(pth.positions[:, 1] - under - tk.LIFT_PATH) < 1e-3) and pth.mode == "mask" and Path(pth.texture).exists())
rim = [q for q in m.parts if q.material == "terrain/generic_rim"][1]           # the upper tier's (no hill there)
check("the grass edge hangs from the top's edge (its top at the island's top, leaves below, the top's texture)",
      abs(float(rim.positions[:, 1].max()) - 280.3) < 1 and rim.positions[:, 1].min() < 260
      and rim.texture == gen.top_texture, (rim.positions[:, 1].min(), rim.positions[:, 1].max()))
top2 = [q for q in m.parts if q.material == "terrain/generic_top"][1]
band = np.nonzero(rim.positions[:, 1] > rim.positions[:, 1].max() - 0.5)[0]
check("the grass edge merges with the top: its band lies on the top (a hair over it), not a step",
      len(band) > 20 and 0 < rim.positions[band, 1].max() - top2.positions[:, 1].max() < 0.2,
      (rim.positions[band, 1].max(), top2.positions[:, 1].max()))
check("... with the top's texture laid exactly as on the top (no seam in the grass)",
      rim.texture == top2.texture and np.allclose(rim.uvs[band], rim.positions[band][:, [0, 2]] / gen.top_repeat, atol=3e-3)
      and np.allclose(top2.uvs, top2.positions[:, [0, 2]] / gen.top_repeat, atol=1e-4))
check("... the top's normal where it starts to hang (no change of light at the join)",
      np.all(rim.normals[band, 1] > 0.99), rim.normals[band, 1].min())
check("... and the top's own baked shadows (one map, read at the edge)", rim.bake == top2.bake)
fl = tk.new_spec(); fl["sea"]["on"] = False
fl["islands"] = [{"outline": circle, "style": "generic", "height": 160}]
fm = model3d.load(tk.save_spec(fl, TMP / "terrain"))
ftop = next(q for q in fm.parts if q.material == "terrain/generic_top")
bimg = tk._read_rgba(ftop.bake)[..., 0].astype(float) / 240
edge_v = tk._sample(bimg, ftop.bake_uvs[np.linalg.norm(ftop.positions[:, [0, 2]], axis=1) > 0.9 * np.linalg.norm(ftop.positions[:, [0, 2]], axis=1).max()])
check("a floating island (no sea) has no dark ring round the edge of its top", edge_v.min() > 0.85, edge_v.min())
def no_sliver(style, rim_):
    """Seen from above or the side, no cliff shows between the top and its grass edge: every point of the cliff's top
    ring is under the top or the grass edge."""
    sp_ = tk.new_spec(); sp_["sea"]["on"] = False; sp_["bake"]["on"] = False
    sp_["islands"] = [{"outline": circle, "style": style, "height": 80, "rim": rim_}]
    ps_ = tk.build_parts(sp_)[0]
    wall = next(q for q in ps_ if q.material.endswith("_0_0"))
    rim_ = objmodel.ObjModel([q for q in ps_ if q.material.endswith(("_rim", "_top"))])   # covered by either
    ring = wall.positions[wall.positions[:, 1] > wall.positions[:, 1].max() - 0.5][::7]
    over = [rim_.height_at(float(x), float(z)) for x, _y, z in ring]
    under = np.mean([o is not None and o > y for o, (_x, y, _z) in zip(over, ring)])
    # and no gap to see through: straight down anywhere across the join meets the top or the edge's band
    t_ = tk.Terrain(sp_); isl_ = t_.islands[0]
    reach = tk._cap_reach(isl_["spec"], isl_["preset"], isl_["f"])
    pts_ = [p_ + n_ * r_ for r_ in np.linspace(reach - 8, reach + 1, 7)
            for p_, n_ in zip(*[a_[::9] for a_ in isl_["curve"].at(np.linspace(0, isl_["curve"].length, 400))[::2]])]
    hit = np.mean([rim_.height_at(float(q[0]), float(q[1])) is not None for q in pts_])
    return min(under, hit)
from kdx import objmodel
for st_, rm_ in (("generic", "style"),) + ((("W1-gake", "style"), ("W9a-gake", "W5a-gakedark")) if "W1-gake" in ps else ()):
    fr = no_sliver(st_, rm_)
    check("no sliver of cliff and no gap between the top and the grass edge (%s, %s edge): %.0f%% covered"
          % (st_, rm_, 100 * fr), fr > 0.97, fr)
none_spec = dict(spec, islands=[dict(i, rim="none") for i in spec["islands"]])
check("Grass edge None leaves it out", not any(q.material.endswith("_rim") for q in tk.build_parts(none_spec)[0]))
hill_wall = [q for q in m.parts if q.material == "terrain/generic_0_0"][0]
check("the wall's top follows the hill where the hill reaches the edge (seamless with the top)",
      hill_wall.positions[:, 1].max() > 160 + 10, hill_wall.positions[:, 1].max())
for q in m.parts:
    tri_ = q.positions.reshape(-1, 3, 3)
    fn = np.cross(tri_[:, 1] - tri_[:, 0], tri_[:, 2] - tri_[:, 0])
    if q.material.endswith(("_top", "/sea", "/path", "ramp_top")):
        if not np.all(fn[:, 1] >= -1e-3):
            check("%s faces up" % q.material, False)
check("every top, path and the sea face up", True)

for name, ol in (("counter-clockwise", circle), ("clockwise", circle[::-1])):
    sp_ = tk.new_spec(); sp_["sea"]["on"] = False; sp_["bake"]["on"] = False
    sp_["islands"] = [{"outline": ol, "style": "generic", "height": 160, "rim": "generic"}]
    ok_ = True
    for q in tk.build_parts(sp_)[0]:
        if not q.material.endswith(("_0_0", "_rim")):
            continue
        tri_ = q.positions.reshape(-1, 3, 3).astype(np.float64)
        fn = np.cross(tri_[:, 1] - tri_[:, 0], tri_[:, 2] - tri_[:, 0])
        out = np.einsum("ij,ij->i", fn[:, [0, 2]], tri_.mean(axis=1)[:, [0, 2]])
        ok_ = ok_ and (out > 0).mean() > 0.8
    check("walls and grass edges face out (the game draws front faces only), outline drawn %s" % name, ok_)


# ---- style blend ------------------------------------------------------------------------------------------------------
b = dict(spec["islands"][0], blend={"style": "generic", "start": 0.2, "end": 0.5, "width": 150})
alt = ps.get("W1-gake") or gen
b["blend"]["style"] = alt.id
segs = tk._segments(tk.Terrain(dict(spec, islands=[b])).islands[0])
check("a blended style covers its stretch and the first style the rest, overlapping by the change length",
      len(segs) == 2 and abs((segs[0][1] - segs[0][0]) + (segs[1][1] - segs[1][0]) - tk.Curve(outline, True).length) < 1e-6
      and segs[1][2].id == alt.id and segs[0][4] == (75.0, 75.0), [(s0, s1, pr.id) for s0, s1, pr, _t, _e in segs])

# ---- baked shadows ------------------------------------------------------------------------------------------------------
bake_dir = path.with_suffix(".bake")
pngs = sorted(x.name for x in bake_dir.glob("*.png"))
check("baking writes a top-down map and one strip per wall sweep", "bake_top.png" in pngs and len(pngs) >= 3, pngs)
check("every part has its own bake texture, bake uvs in 0..1 and a preview shade",
      all(q.bake and Path(q.bake).exists() and q.bake_uvs is not None and len(q.bake_uvs) == len(q.positions)
          and q.bake_uvs.min() >= 0 and q.bake_uvs.max() <= 1 and q.preview_shade is not None for q in m.parts))
img = tk._read_rgba(bake_dir / "bake_top.png")[..., 0].astype(int)
sea = next(q for q in m.parts if q.material == "terrain/sea")
uv = sea.bake_uvs
far = img[int(0.02 * img.shape[0]), int(0.02 * img.shape[1])]
check("open ground keeps the neutral bake (240) and the sea under the cliffs is darker",
      abs(far - 240) <= 12 and img.min() < 200, (far, img.min()))
ed = m.parts[0].copy()
check("copies of a part (edits, placing) keep their bake", ed.bake == m.parts[0].bake and ed.bake_uvs is m.parts[0].bake_uvs)
tex, parts = export2d.model_parts(m, TMP, prefix="kdx")
bakes = {p_["textures"]["bake0"] for p_ in parts}
check("the export gives the parts their own bake textures (not the neutral kdx_bake0) through _u1",
      "kdx_bake0" not in bakes and all(t["name"] in {x["name"] for x in tex} for t in [{"name": n} for n in bakes]), bakes)
vtx = np.frombuffer((TMP / "kdx_v00.vtx").read_bytes(), np.float32).reshape(-1, 14)
check("the bake uvs are written as the lightmap uvs (floats 8-9)", vtx[:, 8:10].min() >= 0 and vtx[:, 8:10].max() <= 1
      and not np.allclose(vtx[:, 8:10], vtx[:, 6:8]))
spec_nb = dict(spec, bake={"on": False})
m2 = model3d.load(tk.save_spec(spec_nb, TMP / "terrain"))
check("with baking off the parts keep the export's neutral bake", all(q.bake is None for q in m2.parts))

# ---- the project's ground ---------------------------------------------------------------------------------------------
pj = project2d.Project(40, 32)
pj.set_model3d(path, False, 1.0, [0, 0, 0])
check("a .kdxterrain is the project's 3D ground (heights for points come from it)",
      abs(pj.height_at(1300 / pj.tile_size, 1500 / pj.tile_size) - 160) < 2 and pj.scene_model() is not None)
pj.save(TMP / "maps" / "t.kdxmap") if (TMP / "maps").mkdir() is None else None
pj2 = project2d.Project.load(TMP / "maps" / "t.kdxmap")
check("the map saves and reopens with its terrain", pj2.terrain_model() is not None and
      len(pj2.terrain_model().parts) == len(m.parts))

# ---- the game's styles -----------------------------------------------------------------------------------------------
root = romfs.normalize(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("KDX_ROMFS", ""))
if root is None:
    print("SKIP vanilla styles and export (pass the romfs folder)")
else:
    md = romfs.model_dir(root)
    made = tk.extract_vanilla(md, TMP / "presets")
    check("a style is cut from every vanilla world on the list (%d)" % len(tk.VANILLA), len(made) == len(tk.VANILLA),
          sorted(Path(x).name for x in made))
    for d in made:
        pr = tk.load_preset(d)
        ok = pr.length > 10 and pr.height > 10 and Path(pr.layers[0].texture).exists() and pr.top_texture \
            and abs(float(np.ptp(pr.layers[0].uvs[:, 0])) - round(float(np.ptp(pr.layers[0].uvs[:, 0])))) < 1e-4
        check("%s: whole texture repeats per chunk, its texture and top kept, joins seamless" % pr.label,
              ok and seamless(pr), (pr.length, pr.height, np.ptp(pr.layers[0].uvs[:, 0])))
        if pr.id in tk.RIMS:
            check("%s: the game's grass edge is cut too (its own leaves and texture, joins seamless)" % pr.label,
                  pr.rim is not None and pr.rim.texture and pr.rim_length > 50 and pr.rim.positions[:, 1].min() < -15
                  and rim_ends_meet(pr), None if pr.rim is None else (pr.rim_length, pr.rim.positions.min(0)))
    ok, msg = export2d.engine_status()
    if not ok:
        print("SKIP terrain export: " + msg)
    else:
        from kdx.maker2d import WorldMaker
        mk = WorldMaker()
        mk.open(str(ROOT / "samples" / "Starter Island.kdxmap"))
        p = mk.project
        W, D = p.width * p.tile_size, p.height * p.tile_size
        sp = tk.new_spec()
        sp["islands"] = [{"outline": [[W * 0.02, D * 0.02], [W * 0.98, D * 0.02], [W * 0.98, D * 0.98], [W * 0.02, D * 0.98]],
                          "style": "W1-gake" if "W1-gake" in tk.presets(refresh=True) else "generic", "height": 40}]
        sp["paths"] = [{"points": [[W * 0.3, D * 0.5], [W * 0.7, D * 0.5]], "width": 40}]
        sp["sea"]["area"] = [0, 0, W, D]
        tp = tk.save_spec(sp, TMP / "terrain")
        p.set_model3d(tp, False, 1.0, [0, 0, 0])
        template = next(x for wid, x in romfs.worlds(root) if wid == "W1")
        written, rep = export2d.export_world(p, mk.render_image(with_nodes=False), template, TMP / "mod", md)
        check("a terrain world exports with no rule errors", not rep.errors, rep.errors)
        check("it stays under the size limit (%.2f MB)" % (rep.unpacked_size / 1e6), rep.unpacked_size <= export2d.WORLD_SIZE_SAFE)
        from kdx import archive
        blob = next(d for n, d in archive.read_szs(written[0])[0] if n.endswith(".bfres"))
        check("the exported world carries the baked shadow textures", b"kdx_b00" in bytes(blob))

    # the World models tab: a Terrain tab next to Shapes / Added objects / Textures, building into the open world
    from kdx.world import World
    from kdx.worldmodels import WorldModelsPanel
    from kdx import worldedit
    nw = World(Path(md) / "CS_W1.Nin_NX_NVN.szs")
    wd = WorldModelsPanel()
    wd.setAttribute(QtCore.Qt.WA_DontShowOnScreen); wd.resize(1400, 860); wd.show()
    wd.set_world(nw); wd._load()
    tabs = [wd.lists.tabText(i) for i in range(wd.lists.count())]
    check("World models has a Terrain tab after Shapes, Added objects and Textures", tabs == ["Shapes", "Added objects",
                                                                                           "Textures", "Terrain"], tabs)
    wt = wd.terrain_panel
    check("in World models the sea is off by default (the world has its own)", not wt.spec["sea"]["on"])
    wt.spec["islands"] = [{"outline": [[-200, -300], [300, -300], [300, 200], [-200, 200]], "style": "generic",
                           "height": 120, "base": 0, "rim": "style"}]
    wt.build()
    add = wd.edits["add"]
    check("Build adds the islands to the world as one added object (Terrain)", len(add) == 1 and add[0]["name"] == "Terrain"
          and add[0]["path"].endswith(".kdxterrain") and not worldedit.object_problem(add[0]), add)
    wt.spec["islands"][0]["height"] = 90
    wt.build()
    check("building again replaces it (still one object, the new terrain)", len(wd.edits["add"]) == 1 and
          wd.edits["add"][0]["path"] != add[0]["path"])
    wd.undo.undo()
    check("undo goes back to the previous build", wd.edits["add"][0]["path"] == add[0]["path"])
    wd.undo.undo()
    check("and once more takes it out", not wd.edits["add"])
    wd.undo.redo()
    if export2d.engine_status()[0]:
        out = worldedit.apply(nw.bfres_bytes, wd.edits, nw)
        check("the model writer puts the terrain into the world with its baked shadows",
              b"kdxadd" in bytes(out) and b"_b00" in bytes(out))

# ---- the Terrain tab (OpenGL) ------------------------------------------------------------------------------------------
from kdx.maker2d import WorldMaker
mk = WorldMaker(); mk.setAttribute(QtCore.Qt.WA_DontShowOnScreen); mk.resize(1500, 900); mk.show()
for _ in range(5):
    app.processEvents()
tp_ = mk.terrain_panel
idx = next(i for i in range(mk.side_tabs.count()) if mk.side_tabs.tabText(i) == "Terrain")
mk.side_tabs.setCurrentIndex(idx)
for _ in range(5):
    app.processEvents()
v = mk.view3d
check("the Terrain tab shows the 3D world and the style thumbnails", mk.views.currentIndex() == 1 and tp_.styles.count() >= 1)
acts = {a.text(): a for tb in mk.findChildren(QtWidgets.QToolBar) for a in tb.actions()}
check("the 3D world has a Terrain builder row (New island, Outline, Hills, Ramps, Paths, Done, Rebuild)",
      all(k in acts for k in ("New island", "Outline", "Hills", "Ramps", "Paths", "Done", "Rebuild")))
mk.side_tabs.setCurrentIndex(0)
acts["Hills"].trigger()
check("a toolbar button brings the Terrain tab and the 3D world forward in its edit mode",
      mk.side_tabs.currentIndex() == idx and mk.views.currentIndex() == 1 and tp_.mode == "hills")
acts["Done"].trigger()
check("Done gives the view its clicks back", tp_.mode == "off" and v.edit_points is None)
check("the island's Grass edge choices: the style's own, none, the leafy one",
      tp_.rim.findData("style") >= 0 and tp_.rim.findData("none") >= 0 and tp_.rim.findData("generic") >= 0)
if not v._ready:
    print("SKIP Terrain tab clicks: no OpenGL 3.3 context")
else:
    def drag_move(pt):                                       # QTest.mouseMove carries no buttons: a real drag event
        QtWidgets.QApplication.sendEvent(v, QtGui.QMouseEvent(QtCore.QEvent.MouseMove, QtCore.QPointF(pt),
                                                              QtCore.Qt.NoButton, QtCore.Qt.LeftButton,
                                                              QtCore.Qt.NoModifier))

    def click(pos, button=QtCore.Qt.LeftButton, mods=QtCore.Qt.NoModifier):
        sx, sy = v.project(pos)
        QTest.mouseClick(v, button, mods, QtCore.QPoint(int(sx), int(sy)))
        QTest.qWait(400)                                     # the change is built and committed after a moment

    tp_.new_island()
    isl = tp_._island()
    H = isl["height"]
    check("a new island starts with the best style there is and a height that suits it",
          isl["style"] == tk.best_style() and H == tk.preset(isl["style"]).default_height, isl)
    p = mk.project
    W, D = p.width * p.tile_size, p.height * p.tile_size
    v.target = np.array([W / 2, 0, D / 2]); v.distance = max(W, D) * 1.2; v.yaw, v.pitch = 0.0, 1.2
    QTest.qWait(50)
    steps0 = mk.undo.count()
    click((W * 0.3, H, D * 0.3)); click((W * 0.7, H, D * 0.3))
    check("two points: nothing built yet, and the panel says how many more", mk.project.model3d is None
          and "1 more point" in tp_.info.text(), tp_.info.text())
    click((W * 0.7, H, D * 0.7))
    check("the third point builds the island at once (no Build button needed)", mk.project.model3d is not None
          and abs(mk.project.height_at(W * 0.55 / p.tile_size, D * 0.4 / p.tile_size) - H) < 3)
    click((W * 0.3, H, D * 0.7))
    outl = tp_.spec["islands"][0]["outline"]
    check("points go exactly where clicked, on the island's top edge (4 points)", len(outl) == 4 and
          abs(outl[0][0] - W * 0.3) < W * 0.01 and abs(outl[2][1] - D * 0.7) < D * 0.01, outl)
    check("the handles sit on the outline curve (at the island's top)", all(abs(q[1] - H) < 1e-6 for q in v.edit_points))
    check("each change after the third point is its own undo step", mk.undo.count() - steps0 == 2, mk.undo.count() - steps0)
    mk.undo.undo()
    check("Ctrl+Z takes the last point back (the panel and the view follow)", len(tp_.spec["islands"][0]["outline"]) == 3
          and len(v.edit_points) == 3)
    mk.undo.redo()
    check("Ctrl+Y puts it back", len(tp_.spec["islands"][0]["outline"]) == 4 and len(v.edit_points) == 4)
    click(v.edit_points[0])
    check("clicking a point selects it and shows its X, Y and Z arrows", v.edit_selected == 0 and len(v._handle_arrows()) == 3)
    k, a, b = next(t for t in v._handle_arrows() if t[0] == 1)
    sa, sb = v.project(a), v.project(b)
    grab = QtCore.QPoint(int(sa[0] + 0.7 * (sb[0] - sa[0])), int(sa[1] + 0.7 * (sb[1] - sa[1])))
    QTest.mousePress(v, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, grab)
    for dy in range(5, 65, 5):
        drag_move(QtCore.QPoint(grab.x(), grab.y() - dy)); app.processEvents()
    QTest.mouseRelease(v, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, QtCore.QPoint(grab.x(), grab.y() - 60))
    QTest.qWait(400)
    H2 = tp_.spec["islands"][0]["height"]
    check("dragging the green arrow up raises the island", H2 > H + 5 and
          abs(mk.project.height_at(W * 0.5 / p.tile_size, D * 0.5 / p.tile_size) - H2) < 3, (H, H2))
    x0 = tp_.spec["islands"][0]["outline"][0][0]
    k, a, b = next(t for t in v._handle_arrows() if t[0] == 0)
    sa, sb = v.project(a), v.project(b)
    grab = QtCore.QPoint(int(sa[0] + 0.7 * (sb[0] - sa[0])), int(sa[1] + 0.7 * (sb[1] - sa[1])))
    QTest.mousePress(v, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, grab)
    for dx in range(5, 45, 5):
        drag_move(QtCore.QPoint(grab.x() + dx, grab.y())); app.processEvents()
    QTest.mouseRelease(v, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, QtCore.QPoint(grab.x() + 40, grab.y()))
    QTest.qWait(400)
    o0 = tp_.spec["islands"][0]["outline"][0]
    check("the red arrow moves the point along x only", o0[0] > x0 + 5 and abs(o0[1] - outl[0][1]) < 1e-6, (x0, o0))
    click(v.edit_points[3], QtCore.Qt.RightButton)
    check("right click on a point removes it", len(tp_.spec["islands"][0]["outline"]) == 3)
    tp_.set_mode("hills")
    click((W * 0.55, H2, D * 0.45))
    check("Hills: a click on the top adds a hill there, and it is built", len(tp_.spec["hills"]) == 1 and
          mk.project.height_at(W * 0.55 / p.tile_size, D * 0.45 / p.tile_size) > H2 + 20)
    QTest.keyClick(v, QtCore.Qt.Key_Escape)
    check("Esc finishes editing (the view's own clicks are back)", tp_.mode == "off" and v.edit_points is None)
    check("the 3D view shows the terrain as the ground", v.item("ground") is not None and
          any("terrain/" in q.material for q in v.item("ground").model.parts))
    while mk.project.model3d is not None and mk.undo.canUndo():
        mk.undo.undo()
    check("undoing every step takes the terrain away again, and the panel empties", mk.project.model3d is None
          and not tp_.spec["islands"], tp_.spec["islands"])
    mk.undo.redo()
    tp_.leave()

print()
print("%d/%d passed" % (sum(ok for _l, ok in results), len(results)))
sys.exit(0 if all(ok for _l, ok in results) else 1)
