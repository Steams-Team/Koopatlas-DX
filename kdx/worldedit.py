"""
kdx/worldedit.py - editing the models inside a game world archive (CS_W*.szs), alongside its points and paths.

    shapes = world_shapes(world)                 # [(model, shape, material, ObjModel part)] in world space
    edits = {"remove": [["CS_W1_World", "pCube342_1__mtIshiyama"]],          # shapes taken out
             "textures": {"Grass_alb": "C:/my/grass.png"},                    # textures given new pixels
             "add": [{"name": "Castle", "path": "castle.dae", "position": [x, y, z], "rotation": [...], "scale": 1}],
             "shapes": {"CS_W1_World/pCube12__mtDokan": {"matrix": [16 floats], "pivot": [x, y, z],  # one shape moved,
                                                          "texture": "C:/my/red.png"}}}                # retextured
    new_bfres = apply(world.bfres_bytes, edits)  # through the model writer's "edit" command; everything else stays
    export_dae(world, ["CS_W1_World"], "w1.dae") # any of the world's models as COLLADA, textures as PNG

Added objects are kdx.modelref references (so they keep their material edits), written into the world's terrain
model (CS_W<n>_World) with copies of its own materials, as World Maker exports do. The World object keeps the edits in
world.model_edits and applies them when it builds its archive.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

import numpy as np

from . import bfres, model3d, modelref
from .objmodel import ObjModel, Part

EMPTY = {"remove": [], "textures": {}, "add": [], "shapes": {}}


def empty():
    return copy.deepcopy(EMPTY)


def removed_keys(edits):
    """[(model, shape)] taken out: the remove list, plus every shape an added object replaces. A replacement always
    takes its shape out, whatever became of the remove list: test mod 14's volcano stayed under its replacement in
    the editor and in game while the remove list had lost it (2026-12-02). Removing the object brings the shape back."""
    edits = edits or {}
    out = [tuple(x) for x in edits.get("remove", [])]
    for o in edits.get("add", []):
        rep = o.get("replaces")
        if rep and tuple(rep) not in out:
            out.append(tuple(rep))
    return out


def has_edits(edits):
    return bool(edits and (edits.get("remove") or edits.get("textures") or edits.get("add")
                           or any(shape_edit_active(e) for e in (edits.get("shapes") or {}).values())))


# ------------------------------------------------------------------------------------------------- one shape's edit
# A shape edit holds the 4x4 the 3D view's gizmo works on: "matrix" places the shape's own origin, "pivot" (the centre
# of its bounds in the game's world space) is where that origin was. The shape's move in world space is
# matrix @ translate(-pivot); identity when the matrix is translate(pivot).
def shape_key(model, shape):
    return "%s/%s" % (model, shape)


def split_key(key):
    return tuple(key.split("/", 1))


def translation(v):
    m = np.identity(4)
    m[:3, 3] = v
    return m


def world_move(edit):
    """The shape's move in world space (4x4), or None."""
    if not edit or edit.get("matrix") is None:
        return None
    return np.asarray(edit["matrix"], np.float64).reshape(4, 4) @ translation(-np.asarray(edit.get("pivot", (0, 0, 0)), np.float64))


def shape_edit_active(edit):
    m = world_move(edit)
    return bool(edit and (edit.get("texture") or (m is not None and not np.allclose(m, np.identity(4), atol=1e-6))))


def local_moves(world, model_name, shape_name, move):
    """([row-major 16 floats], per skin slot) the engine applies to the vertices as stored: bone space for a shape on a
    bone (skin count 0), each slot's bone for rigid skinning, model space for smooth skinning (bfres.build_mesh)."""
    model = next(m for m in world.model.models if m.name == model_name)
    shape = next(s for s in model.shapes if s.name == shape_name)
    bones = model.bones

    def local(b):
        bw = np.identity(4)
        if 0 <= b < len(bones):
            bw[:3, :] = np.asarray(bones[b].world, np.float64)[:12].reshape(3, 4)     # row-major 3x4
        return (np.linalg.inv(bw) @ move @ bw).ravel().tolist()
    if shape.skin_count == 0 and 0 <= shape.bone_index < len(bones):
        return [local(shape.bone_index)], False
    if shape.skin_count == 1:
        slots = list(shape.skin_bone_indices) or [shape.bone_index]
        return [local(b) for b in slots], True
    return [move.ravel().tolist()], False


def terrain_model_name(world):
    return next((m.name for m in world.model.models if m.name.endswith("_World")), world.model.models[0].name)


# The vertex layout the model writer copies for added parts (Program.cs Needed): a model takes parts only if one of its
# shapes has exactly these attributes.
PART_LAYOUT = {"_p0", "_n0", "_c0", "_u0", "_u1"}


def can_take_parts(world, model_name):
    model = next((m for m in world.model.models if m.name == model_name), None)
    if model is None:
        return False
    return any(0 <= s.vertex_buffer_index < len(model.vertex_buffers)
               and set(model.vertex_buffers[s.vertex_buffer_index].attributes) == PART_LAYOUT for s in model.shapes)


def target_model(world, ref):
    """The model an added object goes into: its "model" (the model of the shape it replaces) when that model can take
    parts, else the world's ground model (CS_W<n>_World)."""
    want = ref.get("model")
    if want and can_take_parts(world, want):
        return want
    return terrain_model_name(world)


def object_problem(ref):
    """Why an added object cannot be loaded (a sentence), or None."""
    from .objmodel import ObjError
    p = Path(ref.get("path", ""))
    if not ref.get("path") or not p.is_file():
        return "the file %s is missing" % (p if ref.get("path") else "(none)")
    try:
        m = modelref.load_raw(p, ref.get("z_up", False))
    except (ObjError, OSError, ValueError, model3d.ModelError) as e:
        return "%s cannot be read: %s" % (p.name, e)
    if not any(len(q.positions) for q in m.parts):
        return "%s has no triangles" % p.name
    return None


def missing_textures(ref):
    """Texture files an added object's model asks for that are not on disk (they export as plain colour)."""
    try:
        m = modelref.apply_edits(modelref.load_raw(ref["path"], ref.get("z_up", False)), ref)
    except Exception:
        return []
    return sorted({str(q.texture) for q in m.parts if q.texture and not Path(str(q.texture)).is_file()})


def used_names(world):
    """Every shape, material and texture name in the world's BFRES (what new names must not clash with)."""
    names = set(world_textures(world))
    for m in world.model.models:
        names |= {s.name for s in m.shapes} | {x.name for x in m.materials}
    return names


def free_prefix(names, base):
    """base, or base2, base3...: a prefix none of the names starts with (as a name prefix "<p>_" or material "mt<P>").
    A world exported with added objects and opened again already has kdxadd_* names."""
    k = 1
    while True:
        p = base if k == 1 else "%s%d" % (base, k)
        mt = "mt" + p.capitalize()
        if not any(n.startswith(p + "_") or (n.startswith(mt) and n[len(mt):len(mt) + 1].isdigit()) for n in names):
            return p
        k += 1


# ------------------------------------------------------------------------------------------------- display / export
def _texture_png(world, name, cache, textures):
    """PNG path of one of the world's textures (decoded once into the cache folder), or None."""
    if not name:
        return None
    out = cache / (re.sub(r"[^\w.-]", "_", name) + ".png")
    if not out.exists():
        tex = textures.get(name)
        if tex is None:
            return None
        try:
            model3d.write_png(out, tex.rgba())
        except Exception:
            return None
    return str(out)


def world_textures(world):
    from . import texture
    try:
        return texture.read_bntx(world.model.external_bytes("textures.bntx"))
    except Exception:
        return {}


def cache_for(world):
    return model3d.cache_dir("world-%s-%s" % (world.id, hashlib.sha1(bytes(world.bfres_bytes[:65536])).hexdigest()[:12]))


def world_shapes(world, models=None):
    """[(model name, shape name, material name, Part)] for the world's shapes, in world space (bind pose). The Part's
    texture is its material's albedo, decoded to PNG; its mode and culling follow the material."""
    cache = cache_for(world)
    textures = world_textures(world)
    out = []
    for model in world.model.models:
        if models is not None and model.name not in models:
            continue
        for shape in model.shapes:
            try:
                m = bfres.build_mesh(model, {shape.name})
            except Exception:
                continue
            if not m.faces:
                continue
            V = np.asarray(m.vertices, np.float32)
            F = np.asarray([f[:3] for f in m.faces], np.int64)
            UV = np.asarray(m.uvs, np.float32) if len(m.uvs) == len(m.vertices) else np.zeros((len(V), 2), np.float32)
            have = np.array([n is not None for n in m.normals]) if len(m.normals) == len(m.vertices) else np.zeros(len(V), bool)
            N = np.zeros((len(V), 3), np.float32)
            if have.any():
                N[have] = np.asarray([n for n in m.normals if n is not None], np.float32)
            tri = V[F]
            fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
            nrm = np.where(have[F][..., None], N[F], fn[:, None, :])
            mat = model.materials[shape.material_index] if shape.material_index < len(model.materials) else None
            tex = _texture_png(world, mat.albedo if mat else None, cache, textures)
            from .scene import material_color
            part = Part(shape.name, tri.reshape(-1, 3), nrm.reshape(-1, 3).astype(np.float32), UV[F].reshape(-1, 2), tex,
                        material_color(model.name, mat.name if mat else ""), mat.blend_mode if mat else "opaque",
                        (mat.cull == "none") if mat else False)
            out.append((model.name, shape.name, mat.name if mat else "", part))
    return out


def export_dae(world, models, path, shapes=None):
    """Write some of the world's models (or all, models=None) as one file, a material per shape: COLLADA, or binary
    FBX when path ends in .fbx. shapes: only these (model, shape) pairs."""
    parts = []
    for mname, sname, _mat, p in world_shapes(world, set(models) if models else None):
        if shapes is not None and (mname, sname) not in shapes:
            continue
        q = p.copy()
        q.material = "%s__%s" % (mname, sname) if len(models or ()) != 1 else sname
        parts.append(q)
    if not parts:
        raise ValueError("Nothing to export: the chosen models have no triangles.")
    return model3d.save_model(ObjModel(parts), path)


export_model = export_dae


# ------------------------------------------------------------------------------------------------------- applying
def apply(bfres_bytes, edits, world, max_texture=2048, keep_temp=False, info=None):
    """New BFRES bytes with the edits applied by the model writer (kdx-bfres edit). info (a dict) receives
    "object_shapes": {added object name: [shape names in the terrain model]} for the objects that have their own appear
    animation (world.route_makes "objects"): their parts are kept apart from the other objects'."""
    from . import export2d
    from .texture import encode_bc1
    from PyQt5 import QtGui
    ok, msg = export2d.engine_status()
    if not ok:
        raise export2d.ExportError(msg)
    for ref in edits.get("add", []):
        why = object_problem(ref)
        if why:
            raise export2d.ExportError("The added object “%s” cannot be exported: %s. Point it at the file again "
                                       "(World models tab > Added > Replace file…) or remove it." % (ref.get("name", "object"), why))
    names = used_names(world)
    shp = free_prefix(names, "kdxshp")
    tmp = Path(tempfile.mkdtemp(prefix="kdx_worldedit_"))
    try:
        (tmp / "in.bfres").write_bytes(bytes(bfres_bytes))
        spec = {"input": str(tmp / "in.bfres"), "output": str(tmp / "out.bfres"),
                "remove_shapes": [{"model": m, "shape": s} for m, s in removed_keys(edits)],
                "replace_textures": [], "textures": [], "add": None}
        for i, (name, png) in enumerate(sorted(edits.get("textures", {}).items())):
            img = QtGui.QImage(png)
            if img.isNull():
                raise export2d.ExportError("The texture %s cannot be read." % png)
            rgba, tw, th = export2d.image_rgba(png, max_texture, (1, 1, 1))
            px = np.frombuffer(rgba, np.uint8).reshape(th, tw, 4)
            f = tmp / ("rep%02d" % i)
            if px[..., 3].min() < 250:                           # keeps its alpha: RGBA8
                f.write_bytes(rgba)
                spec["replace_textures"].append({"name": name, "width": tw, "height": th, "rgba": str(f)})
            else:
                f.write_bytes(encode_bc1(px))
                spec["replace_textures"].append({"name": name, "width": tw, "height": th, "bc1": str(f)})
        removed = set(removed_keys(edits))
        albedo = {(mo.name, sh.name): mo.materials[sh.material_index].albedo for mo in world.model.models
                  for sh in mo.shapes if sh.material_index < len(mo.materials)}
        spec["shape_edits"] = []
        for i, (key, e) in enumerate(sorted((edits.get("shapes") or {}).items())):
            mname, sname = split_key(key)
            if (mname, sname) in removed or not shape_edit_active(e):
                continue
            item = {"model": mname, "shape": sname}
            move = world_move(e)
            if move is not None and not np.allclose(move, np.identity(4), atol=1e-6):
                item["matrices"], item["per_slot"] = local_moves(world, mname, sname, move)
            if e.get("texture"):
                rgba, tw, th = export2d.image_rgba(e["texture"], max_texture, (1, 1, 1))
                px = np.frombuffer(rgba, np.uint8).reshape(th, tw, 4)
                f = tmp / ("shp%02d" % i)
                tex = {"name": "%s_%02d" % (shp, i), "width": tw, "height": th}
                if px[..., 3].min() < 250:
                    f.write_bytes(rgba); tex["rgba"] = str(f)
                else:
                    f.write_bytes(encode_bc1(px)); tex["bc1"] = str(f)
                spec["textures"].append(tex)
                item["texture"], item["replace"] = tex["name"], albedo.get((mname, sname))
            spec["shape_edits"].append(item)
        # Added objects, grouped by the model they go into: the ground model, or the model of the shape a replacement
        # replaces. The writer adds parts to one model per run, so each further model is one more run on the result.
        groups = {}
        terrain = terrain_model_name(world)
        for ref in edits.get("add", []):
            groups.setdefault(target_model(world, ref), []).append(ref)
        order = sorted(groups, key=lambda m: (m != terrain, m))
        runs = []
        for k, target in enumerate(order):
            prefix = free_prefix(names, "kdxadd")
            names |= {prefix + "_", "mt%s0" % prefix.capitalize()}            # taken for the next group
            sub = tmp / ("add%d" % k)
            sub.mkdir()
            runs.append((target, _add_spec(world, groups[target], target, sub, prefix, max_texture,
                                           info if target == terrain else None)))
        data = bytes(bfres_bytes)
        first = True
        for target, (textures, add) in runs or [(None, ([], None))]:
            s = spec if first else {"input": "", "output": "", "remove_shapes": [], "replace_textures": [],
                                    "textures": [], "shape_edits": [], "add": None}
            s = dict(s, input=str(tmp / "in.bfres"), output=str(tmp / "out.bfres"))
            s["textures"] = list(s["textures"]) + textures
            s["add"] = add
            (tmp / "in.bfres").write_bytes(data)
            (tmp / "spec.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
            export2d.run_engine("edit", tmp / "spec.json")
            data = (tmp / "out.bfres").read_bytes()
            first = False
        bfres.BfresFile.parse(data)                               # our own reader must read what the engine wrote
        return data
    finally:
        if not keep_temp:
            shutil.rmtree(tmp, ignore_errors=True)


def _add_spec(world, refs, target, tmp, prefix, max_texture, info):
    """(new textures, the writer's "add" {model, parts}) for added objects going into one model. Parts are written in
    the space of the model's root bone (identity for the ground models)."""
    from . import export2d
    parts = []
    model = next(m for m in world.model.models if m.name == target)
    to_model = np.identity(4)
    if model.bones:
        bw = np.identity(4)
        bw[:3, :] = np.asarray(model.bones[0].world, np.float64)[:12].reshape(3, 4)
        to_model = np.linalg.inv(bw)
    for ref in refs:
        m = modelref.build(ref, None)
        if not np.allclose(to_model, np.identity(4), atol=1e-9):
            m = m.transformed(to_model)
        for p in m.parts:
            q = p.copy()
            q.material = "%s/%s" % (ref.get("name", "object"), p.material)
            if q.texture and not Path(str(q.texture)).is_file():   # a texture that is gone: plain colour, not a failure
                q.texture = None
            parts.append(q)
    animated = {o for m in getattr(world, "route_makes", []) for o in m.get("objects", [])} if info is not None else ()
    mtex, mparts = export2d.model_parts(ObjModel(parts), tmp, max_texture, prefix=prefix, separate=animated)
    if info is not None:
        info["object_shapes"] = {}
    for p in mparts:
        obj = p.pop("object", None)
        if obj and info is not None:
            info["object_shapes"].setdefault(obj, []).append(p["name"])
    helpers = {"specular": prefix + "_black", "bake0": prefix + "_bake0", "bake1": prefix + "_bake1"}
    for p in mparts:
        p["textures"] = dict(p["textures"], **helpers)
    (tmp / "black.rgba").write_bytes(b"\x00\x00\x00\xff" * 256)
    (tmp / "bake0.rgba").write_bytes(export2d.BAKE0)
    mtex = mtex + [
        {"name": prefix + "_black", "width": 16, "height": 16, "rgba": str(tmp / "black.rgba")},
        {"name": prefix + "_bake0", "width": 16, "height": 16, "rgba": str(tmp / "bake0.rgba")},
        {"name": prefix + "_bake1", "width": 16, "height": 16, "neutral_light": export2d.NEUTRAL_LIGHT}]
    return mtex, {"model": target, "parts": mparts}


# ------------------------------------------------------------------------------------------------- live preview
def preview(world, edits, shapes=None):
    """What the edits look like, for the 3D view (no model writer needed): (hide {model: {shape names}} - shapes the
    world's own drawing leaves out; extra {model: [Part in world space]} - those shapes moved / retextured, and the
    added objects in the model they go into; problems [sentences] - objects that cannot be shown).
    shapes: world_shapes(world) when the caller has it already."""
    edits = edits or {}
    removed = set(removed_keys(edits))
    shape_edits = {split_key(k): e for k, e in (edits.get("shapes") or {}).items() if shape_edit_active(e)}
    retex = edits.get("textures") or {}
    albedo = {(mo.name, s.name): mo.materials[s.material_index].albedo for mo in world.model.models
              for s in mo.shapes if s.material_index < len(mo.materials)}
    redraw = set(shape_edits) | {k for k, a in albedo.items() if a in retex}
    hide, extra, problems = {}, {}, []
    for key in removed | redraw:
        hide.setdefault(key[0], set()).add(key[1])
    if redraw - removed:
        if shapes is None:
            shapes = world_shapes(world, {k[0] for k in redraw})
        for mname, sname, _mat, part in shapes:
            key = (mname, sname)
            if key not in redraw or key in removed:
                continue
            e = shape_edits.get(key) or {}
            q = part.copy()
            tex = e.get("texture") or retex.get(albedo.get(key))
            if tex:
                q.texture = tex
            move = world_move(e)
            if move is not None:
                q = ObjModel([q]).transformed(move).parts[0]
            extra.setdefault(mname, []).append(q)
    for ref in edits.get("add", []):
        why = object_problem(ref)
        if why:
            problems.append("%s: %s" % (ref.get("name", "object"), why))
            continue
        extra.setdefault(target_model(world, ref), []).extend(modelref.build(ref, None).parts)
    return hide, extra, problems
