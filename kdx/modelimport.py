"""
kdx/modelimport.py - more 3D model formats for kdx.model3d: glTF 2.0 (.gltf / .glb, what Sketchfab and most model
sites give), model archives (.zip), and everything Blender can open (.blend, .3ds, .stl, .ply, .usd, .x3d, .abc...)
through a Blender installed on this computer.

    model = modelimport.load_gltf("volcano.glb")      # a kdx.objmodel.ObjModel, like every other reader
    model = modelimport.load_zip("pack.zip")           # the best model file inside the archive
    model = modelimport.load_with_blender("hut.blend") # converted to glTF by Blender (no Blender: ModelError)

glTF is read here, no extra packages: node transforms (matrix or TRS) are baked in, primitives become triangles
(strips and fans too), one Part per material with its base colour texture (embedded images are written to the cache
folder; JPEG/WebP become PNG), base colour factor, alpha mode (OPAQUE / MASK / BLEND -> opaque / mask / translucent),
double sidedness, vertex colours (COLOR_0) and KHR_texture_transform. The spec/gloss extension's diffuse texture is
used when there is no base colour texture. glTF is Y up with the top-left UV origin, as the game is.

A file that needs something this reader cannot do (Draco or meshopt compressed meshes) is passed to Blender.
Blender runs in the background with --factory-startup and --disable-autoexec, so scripts inside a downloaded .blend
file never run.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

import numpy as np

GLTF_EXTENSIONS = (".gltf", ".glb")
BLENDER_EXTENSIONS = (".blend", ".3ds", ".stl", ".ply", ".usd", ".usda", ".usdc", ".usdz", ".x3d", ".wrl", ".abc")
ARCHIVE_EXTENSIONS = (".zip",)
# what to pick in an archive, best first
PREFERENCE = (".glb", ".gltf", ".fbx", ".dae", ".obj", ".blend") + BLENDER_EXTENSIONS

_CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0, 5125: 4294967295.0}
_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def _err(msg):
    from .model3d import ModelError
    return ModelError(msg)


# ------------------------------------------------------------------------------------------------------------ glTF
class _Gltf:
    def __init__(self, path):
        self.path = Path(path)
        data = self.path.read_bytes()
        self.bin = None
        if data[:4] == b"glTF":                                    # binary: header, JSON chunk, BIN chunk
            _magic, _ver, total = struct.unpack_from("<III", data, 0)
            off, js = 12, None
            while off + 8 <= min(total, len(data)):
                n, kind = struct.unpack_from("<II", data, off)
                chunk = data[off + 8:off + 8 + n]
                if kind == 0x4E4F534A:
                    js = chunk
                elif kind == 0x004E4942 and self.bin is None:
                    self.bin = chunk
                off += 8 + n
            if js is None:
                raise _err("%s: no JSON chunk (not a glTF binary)." % self.path.name)
            self.j = json.loads(js.decode("utf-8"))
        else:
            try:
                self.j = json.loads(data.decode("utf-8-sig"))
            except ValueError:
                raise _err("%s is not a glTF file." % self.path.name)
        self.buffers = {}
        self.tag = hashlib.sha1(data[:1 << 20] + str(len(data)).encode()).hexdigest()[:16]

    def unsupported(self):
        req = set(self.j.get("extensionsRequired", []))
        return sorted(req & {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_mesh_quantization"})

    def buffer(self, i):
        if i not in self.buffers:
            b = self.j["buffers"][i]
            uri = b.get("uri")
            if uri is None:
                if self.bin is None:
                    raise _err("%s: buffer %d has no data." % (self.path.name, i))
                self.buffers[i] = self.bin
            elif uri.startswith("data:"):
                self.buffers[i] = base64.b64decode(uri.split(",", 1)[1])
            else:
                from urllib.parse import unquote
                f = self.path.parent / unquote(uri)
                if not f.is_file():
                    raise _err("%s: its buffer %s is missing (keep the .bin next to the .gltf)." % (self.path.name, uri))
                self.buffers[i] = f.read_bytes()
        return self.buffers[i]

    def view(self, i):
        v = self.j["bufferViews"][i]
        buf = self.buffer(v["buffer"])
        off = v.get("byteOffset", 0)
        return buf[off:off + v["byteLength"]], v.get("byteStride")

    def accessor(self, i):
        """Accessor i as a float32 (count, n) array (normalized integers scaled to 0..1 / -1..1)."""
        a = self.j["accessors"][i]
        ct, n, count = a["componentType"], _COUNT[a["type"]], a["count"]
        dt = np.dtype(_CT[ct]).newbyteorder("<")
        if "bufferView" in a:
            raw, stride = self.view(a["bufferView"])
            off = a.get("byteOffset", 0)
            item = dt.itemsize * n
            stride = stride or item
            if stride == item:
                arr = np.frombuffer(raw, dt, count * n, off).reshape(count, n)
            else:
                rows = np.frombuffer(raw, np.uint8, (count - 1) * stride + item, off) if count else np.zeros(0, np.uint8)
                arr = np.lib.stride_tricks.as_strided(rows, (count, item), (stride, 1)).copy().view(dt).reshape(count, n)
            arr = arr.astype(np.float64)
        else:
            arr = np.zeros((count, n), np.float64)
        sp = a.get("sparse")
        if sp:
            ii = self._raw(sp["indices"], sp["count"], 1).astype(np.int64).ravel()
            vv = self._raw(sp["values"], sp["count"], n, ct)
            arr[ii] = vv
        if a.get("normalized") and ct in _NORM:
            arr = arr / _NORM[ct]
            if ct in (5120, 5122):
                arr = np.maximum(arr, -1.0)
        return arr.astype(np.float32)

    def _raw(self, ref, count, n, ct=None):
        ct = ct or ref["componentType"]
        raw, _stride = self.view(ref["bufferView"])
        dt = np.dtype(_CT[ct]).newbyteorder("<")
        return np.frombuffer(raw, dt, count * n, ref.get("byteOffset", 0)).reshape(count, n).astype(np.float64)

    def image_file(self, ti):
        """The texture index ti's image as a file path (embedded images written to the cache), or None."""
        from .model3d import cache_dir
        tex = (self.j.get("textures") or [])[ti] if ti is not None and ti < len(self.j.get("textures") or []) else None
        if tex is None:
            return None
        src = tex.get("source")
        for ext in ("EXT_texture_webp", "KHR_texture_basisu", "MSFT_texture_dds"):
            src = (tex.get("extensions", {}).get(ext) or {}).get("source", src) if src is None else src
        if src is None:
            return None
        img = self.j["images"][src]
        uri = img.get("uri")
        if uri and not uri.startswith("data:"):
            from urllib.parse import unquote
            f = self.path.parent / unquote(uri)
            if not f.is_file():
                f = self.path.parent / "textures" / Path(unquote(uri)).name
            return _png(str(f), cache_dir("gltf_" + self.tag), "img%d" % src) if f.is_file() else None
        if uri:
            mime = uri[5:uri.index(";")] if ";" in uri else ""
            data = base64.b64decode(uri.split(",", 1)[1])
        else:
            data = self.view(img["bufferView"])[0]
            mime = img.get("mimeType", "")
        ext = {"image/jpeg": ".jpg", "image/webp": ".webp", "image/ktx2": ".ktx2"}.get(mime, ".png")
        out = cache_dir("gltf_" + self.tag) / ("img%d%s" % (src, ext))
        if not out.exists():
            out.write_bytes(bytes(data))
        return _png(str(out), out.parent, "img%d" % src)


def _png(path, folder, stem):
    """path itself when Qt reads it as is (PNG/JPEG), else a PNG copy made with Pillow, else None."""
    if path.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tga")):
        return path
    out = Path(folder) / (stem + ".png")
    if out.exists():
        return str(out)
    try:
        from PIL import Image
        Image.open(path).convert("RGBA").save(out)
        return str(out)
    except Exception:
        return None


def _node_matrix(node):
    if "matrix" in node:
        return np.asarray(node["matrix"], np.float64).reshape(4, 4).T        # glTF is column major
    t = np.asarray(node.get("translation", (0, 0, 0)), np.float64)
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    s = np.asarray(node.get("scale", (1, 1, 1)), np.float64)
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * s
    m[:3, 3] = t
    return m


def _triangles(mode, idx):
    if mode == 4:
        return idx[:len(idx) // 3 * 3]
    if mode == 5:                                                   # strip
        out = []
        for k in range(len(idx) - 2):
            a, b, c = idx[k], idx[k + 1], idx[k + 2]
            out += (a, b, c) if k % 2 == 0 else (b, a, c)
        return np.asarray(out, np.int64)
    if mode == 6:                                                   # fan
        return np.asarray([v for k in range(1, len(idx) - 1) for v in (idx[0], idx[k], idx[k + 1])], np.int64)
    return np.zeros(0, np.int64)                                    # points and lines draw nothing


def _uv_transform(uv, info):
    tt = (info or {}).get("extensions", {}).get("KHR_texture_transform")
    if not tt:
        return uv
    ox, oy = tt.get("offset", (0, 0))
    sx, sy = tt.get("scale", (1, 1))
    r = tt.get("rotation", 0.0)
    c, s = np.cos(r), np.sin(r)
    u, v = uv[:, 0] * sx, uv[:, 1] * sy
    return np.c_[c * u + s * v + ox, -s * u + c * v + oy].astype(np.float32)


def load_gltf(path):
    """A glTF 2.0 file (.gltf with its .bin and images, or .glb) as an ObjModel. Compressed meshes go to Blender."""
    from .model3d import _finish, _part
    g = _Gltf(path)
    need = g.unsupported()
    if need:
        if find_blender():
            return load_with_blender(path)
        raise _err("%s uses %s; install Blender (blender.org) and Koopatlas DX converts it." % (g.path.name, ", ".join(need)))
    j = g.j
    mats = j.get("materials") or []
    groups = {}                                                     # material index -> [arrays]

    def walk(ni, parent):
        node = j["nodes"][ni]
        m = parent @ _node_matrix(node)
        if "mesh" in node:
            add_mesh(j["meshes"][node["mesh"]], m)
        for c in node.get("children", []):
            walk(c, m)

    def add_mesh(mesh, m):
        nm = np.linalg.inv(m[:3, :3]).T
        for prim in mesh.get("primitives", []):
            at = prim.get("attributes", {})
            if "POSITION" not in at:
                continue
            pos = g.accessor(at["POSITION"])[:, :3]
            idx = g.accessor(prim["indices"]).ravel().astype(np.int64) if "indices" in prim else np.arange(len(pos))
            tri = _triangles(prim.get("mode", 4), idx)
            tri = tri[(tri >= 0) & (tri < len(pos))][:len(tri) // 3 * 3]
            if not len(tri):
                continue
            p = pos[tri] @ m[:3, :3].T + m[:3, 3]
            nrm = g.accessor(at["NORMAL"])[tri][:, :3] @ nm.T if "NORMAL" in at else None
            mi = prim.get("material", -1)
            mat = mats[mi] if 0 <= mi < len(mats) else {}
            pbr = mat.get("pbrMetallicRoughness", {})
            info = pbr.get("baseColorTexture") or (mat.get("extensions", {}).get(
                "KHR_materials_pbrSpecularGlossiness", {}).get("diffuseTexture"))
            uvset = "TEXCOORD_%d" % ((info or {}).get("texCoord", 0))
            uv = _uv_transform(g.accessor(at[uvset])[tri][:, :2], info) if uvset in at else None
            col = None
            if "COLOR_0" in at:
                c = g.accessor(at["COLOR_0"])[tri]
                col = np.c_[c[:, :3], c[:, 3] if c.shape[1] > 3 else np.ones(len(c))]
            groups.setdefault(mi, []).append((p, nrm, uv, col))

    scenes = j.get("scenes") or []
    roots = scenes[j.get("scene", 0)]["nodes"] if scenes else range(len(j.get("nodes", [])))
    for r in roots:
        walk(r, np.eye(4))
    parts = []
    for mi, items in groups.items():
        mat = mats[mi] if 0 <= mi < len(mats) else {}
        pbr = mat.get("pbrMetallicRoughness", {})
        sg = mat.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness", {})
        info = pbr.get("baseColorTexture") or sg.get("diffuseTexture")
        factor = pbr.get("baseColorFactor") or sg.get("diffuseFactor") or (1, 1, 1, 1)
        tex = g.image_file(info.get("index")) if info else None
        mode = {"MASK": "mask", "BLEND": "translucent"}.get(mat.get("alphaMode", "OPAQUE"), "opaque")
        n = sum(len(x[0]) for x in items)
        pos = np.concatenate([x[0] for x in items])
        nrm = np.concatenate([x[1] if x[1] is not None else np.zeros((len(x[0]), 3)) for x in items])
        uv = np.concatenate([x[2] if x[2] is not None else np.zeros((len(x[0]), 2)) for x in items])
        cols = None
        if any(x[3] is not None for x in items) or (tex and tuple(factor[:3]) != (1, 1, 1)):
            cols = np.concatenate([x[3] if x[3] is not None else np.ones((len(x[0]), 4)) for x in items])
            if tex:                                                 # a tinted texture: the tint as vertex colour
                cols = cols * np.asarray(factor[:4], np.float32)
        color = tuple(factor[:3]) if not tex else (0.8, 0.8, 0.8)
        name = mat.get("name") or ("material%d" % mi if mi >= 0 else "default")
        if n:
            parts.append(_part(name, pos, nrm, uv, cols, tex, color, mode, bool(mat.get("doubleSided"))))
    return _finish(parts, path)


# ---------------------------------------------------------------------------------------------------------- archives
def _safe_extract(zf, dest):
    dest = Path(dest).resolve()
    for info in zf.infolist():
        target = (dest / info.filename).resolve()
        if dest not in target.parents and target != dest:
            continue                                                # zip-slip: a path that leaves the folder
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def pick_model(folder):
    """The best model file in a folder tree (by format, then by size), or None."""
    from .model3d import EXTENSIONS
    files = [f for f in Path(folder).rglob("*") if f.is_file() and f.suffix.lower() in set(EXTENSIONS) | set(PREFERENCE)]
    if not files:
        return None
    rank = {e: i for i, e in enumerate(PREFERENCE)}
    return min(files, key=lambda f: (rank.get(f.suffix.lower(), 99), -f.stat().st_size))


def load_zip(path, **kw):
    from .model3d import cache_dir, load
    path = Path(path)
    tag = hashlib.sha1(("%s|%d|%d" % (path.resolve(), path.stat().st_size, path.stat().st_mtime_ns)).encode()).hexdigest()[:16]
    dest = cache_dir("zip_" + tag)
    try:
        with zipfile.ZipFile(path) as zf:
            _safe_extract(zf, dest)
    except zipfile.BadZipFile:
        raise _err("%s is not a zip archive." % path.name)
    f = pick_model(dest)
    if f is None:
        raise _err("%s holds no model file Koopatlas DX can read." % path.name)
    return load(f, **kw)


# ----------------------------------------------------------------------------------------------------------- Blender
def find_blender():
    """blender.exe (newest install, or KDX_BLENDER / PATH), or None."""
    env = os.environ.get("KDX_BLENDER")
    if env and Path(env).is_file():
        return env
    cands = []
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        base = Path(root) / "Blender Foundation" if root else None
        if base and base.is_dir():
            cands += [p / "blender.exe" for p in base.iterdir() if (p / "blender.exe").is_file()]
    steam = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam/steamapps/common/Blender/blender.exe"
    if steam.is_file():
        cands.append(steam)
    if cands:
        def ver(p):
            import re
            return tuple(int(x) for x in re.findall(r"\d+", p.parent.name)) or (0,)
        return str(max(cands, key=ver))
    return shutil.which("blender")


_SCRIPT = r'''
import bpy, sys
src, out = sys.argv[sys.argv.index("--") + 1:][:2]
ext = src.lower().rsplit(".", 1)[-1]
if ext == "blend":
    bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ops = {"fbx": "bpy.ops.import_scene.fbx", "glb": "bpy.ops.import_scene.gltf", "gltf": "bpy.ops.import_scene.gltf",
           "obj": "bpy.ops.wm.obj_import", "stl": "bpy.ops.wm.stl_import", "ply": "bpy.ops.wm.ply_import",
           "usd": "bpy.ops.wm.usd_import", "usda": "bpy.ops.wm.usd_import", "usdc": "bpy.ops.wm.usd_import",
           "usdz": "bpy.ops.wm.usd_import", "abc": "bpy.ops.wm.alembic_import", "x3d": "bpy.ops.import_scene.x3d",
           "wrl": "bpy.ops.import_scene.x3d", "3ds": "bpy.ops.import_scene.max3ds", "dae": "bpy.ops.wm.collada_import"}
    op = ops.get(ext)
    if op is None:
        sys.exit(3)
    eval(op)(filepath=src)
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_apply=True, export_yup=True,
                          export_animations=False, export_cameras=False, export_lights=False)
'''


def load_with_blender(path, timeout=300):
    """Convert a model with Blender to .glb in the cache, then read that."""
    from .model3d import cache_dir
    exe = find_blender()
    path = Path(path)
    if not exe:
        raise _err("%s needs Blender to be read: install Blender (blender.org), or export the model as .glb, .fbx, "
                   ".dae or .obj." % path.name)
    st = path.stat()
    tag = hashlib.sha1(("%s|%d|%d" % (path.resolve(), st.st_size, st.st_mtime_ns)).encode()).hexdigest()[:16]
    out = cache_dir("blender_" + tag) / (path.stem + ".glb")
    if not out.exists():
        script = cache_dir("blender_" + tag) / "convert.py"
        script.write_text(_SCRIPT, encoding="utf-8")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            r = subprocess.run([exe, "--background", "--factory-startup", "--disable-autoexec", "--python", str(script),
                                "--", str(path.resolve()), str(out)], capture_output=True, text=True, timeout=timeout,
                               creationflags=flags)
        except subprocess.TimeoutExpired:
            raise _err("Blender took too long converting %s." % path.name)
        if not out.exists():
            tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-4:])
            raise _err("Blender could not convert %s:\n%s" % (path.name, tail))
    g = _Gltf(out)
    if g.unsupported():
        raise _err("Blender's conversion of %s is still compressed." % path.name)
    return load_gltf(out)
