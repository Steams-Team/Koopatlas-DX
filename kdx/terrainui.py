"""
kdx/terrainui.py - the World Maker's Terrain tab: the terrain builder (kdx.terrainkit) for 3D worlds.

Draw an island's outline on the ground of the 3D view (click to add points, drag them, Ctrl+click to insert, Delete to
remove), pick a style from the thumbnails, set its height and press Build: the islands become the project's 3D ground
(a .kdxterrain file next to the map) and export like any 3D ground. Hills, ramps between levels, paths, a second style
blended in along part of the edge, the sea and baked shadows are set here too.
"""
from __future__ import annotations

import copy
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

from . import terrainkit

MODES = (("off", "View"), ("outline", "Outline"), ("hills", "Hills"), ("ramps", "Ramps"), ("paths", "Paths"))


class MakerHost:
    """The World Maker: the build becomes the map's 3D ground (project.model3d)."""
    sea_default = True
    result = "The islands are the world's 3D ground"

    def __init__(self, maker):
        self.maker = maker
        self.view = maker.view3d

    def ground(self, x, z):
        return self.maker._ground_height(x, z)

    def folder(self):
        p = self.maker.project
        if p.path:
            return Path(p.path).parent / (Path(p.path).stem + "_terrain")
        from .model3d import cache_dir
        return cache_dir("terrain_work")

    def area(self):
        p = self.maker.project
        return [0.0, 0.0, p.width * p.tile_size, p.height * p.tile_size]

    def current(self):
        m = self.maker.project.model3d
        return m.get("path") if m else None

    def commit(self, path, text="Build terrain"):
        ref = {"path": str(path), "scale": 1.0, "offset": [0.0, 0.0, 0.0], "z_up": False}
        self.maker._set_scene(text, ref, [dict(o) for o in self.maker.project.objects])

    def status(self, text):
        self.maker.status(text)

    def show_view(self):
        if hasattr(self.maker, "views"):
            self.maker.views.setCurrentIndex(1)

    def romfs_root(self):
        h = getattr(self.maker, "host", None)
        return h.romfs_root() if h else None


class WorldModelsHost:
    """The World models tab: the build is an added object of the open world (vanilla or any world file), one per
    world, replaced on every Build; it goes into the ground model like any added object."""
    sea_default = False
    result = "The islands join this world as one added object, Terrain"

    def __init__(self, panel):
        self.panel = panel
        self.view = panel.view

    def ground(self, x, z):
        return self.panel._ground_height(x, z)

    def folder(self):
        from .model3d import cache_dir
        w = self.panel.world
        return cache_dir("terrain_work") / (Path(w.archive_name).stem.split(".")[0] if w is not None else "world")

    def area(self):
        return None

    def _row(self):
        w = self.panel.world
        if w is None or not w.model_edits:
            return None
        return next((i for i, o in enumerate(w.model_edits.get("add", []))
                     if str(o.get("path", "")).lower().endswith(terrainkit.EXTENSION)), None)

    def current(self):
        i = self._row()
        return self.panel.edits["add"][i]["path"] if i is not None else None

    def commit(self, path, text="Build terrain"):
        i = self._row()

        def fn(e):
            ref = {"name": "Terrain", "path": str(path), "z_up": False, "position": [0.0, 0.0, 0.0],
                   "rotation": [0.0, 0.0, 0.0], "scale": 1.0}
            if i is None:
                e["add"].append(ref)
            else:
                e["add"][i] = dict(e["add"][i], path=str(path))
        self.panel._change(text, fn)

    def status(self, text):
        self.panel._say(text)

    def show_view(self):
        pass

    def romfs_root(self):
        h = self.panel.host
        return h.romfs_root() if h is not None and hasattr(h, "romfs_root") else None


class TerrainPanel(QtWidgets.QWidget):
    def __init__(self, host, parent=None):
        """host: MakerHost (the World Maker) or WorldModelsHost (the World models tab)."""
        super().__init__(parent)
        self.host = host
        self.spec = terrainkit.new_spec()
        self.spec["sea"]["on"] = host.sea_default
        self.built_path = None
        self.mode = "off"
        self.island = -1
        self.ramp = -1
        self.path = -1
        self.hill = -1
        self._filling = False
        self._pending = None                           # the undo step's name while a commit waits for the timer
        self._commit_timer = QtCore.QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(150)
        self._commit_timer.timeout.connect(self._commit)
        self._snap = {}                                # heights when the handles were placed (for the Y arrow)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        intro = QtWidgets.QLabel("<b>New island</b>, then click round it in the 3D view: the island builds as you go. "
                                 "Pick a style, drag points (or their arrows: the green one sets the height). "
                                 "Every change is one Ctrl+Z. %s." % host.result)
        intro.setWordWrap(True)
        v.addWidget(intro)

        sbox = QtWidgets.QGroupBox("Style")
        sv = QtWidgets.QVBoxLayout(sbox)
        self.styles = QtWidgets.QListWidget()
        self.styles.setViewMode(QtWidgets.QListView.IconMode)
        self.styles.setIconSize(QtCore.QSize(64, 64))
        self.styles.setResizeMode(QtWidgets.QListView.Adjust)
        self.styles.setMovement(QtWidgets.QListView.Static)
        self.styles.setWordWrap(True)
        self.styles.setGridSize(QtCore.QSize(92, 100))
        self.styles.setMinimumHeight(220)
        self.styles.itemClicked.connect(self._style_picked)
        sv.addWidget(self.styles)
        self.b_game = QtWidgets.QPushButton("Get the game's styles")
        self.b_game.setToolTip("Cut a piece of every vanilla world's cliffs (one texture repeat, so it loops without a "
                               "seam) out of your game files, once. They are kept in Koopatlas DX's cache.")
        self.b_game.clicked.connect(self.get_game_styles)
        sv.addWidget(self.b_game)
        v.addWidget(sbox)

        mbox = QtWidgets.QGroupBox("Edit in the 3D view")
        mv = QtWidgets.QVBoxLayout(mbox)
        row = QtWidgets.QHBoxLayout()
        self.mode_buttons = {}
        grp = QtWidgets.QButtonGroup(self)
        for key, text in MODES:
            b = QtWidgets.QToolButton(); b.setText(text); b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            grp.addButton(b); row.addWidget(b)
            self.mode_buttons[key] = b
        self.mode_buttons["off"].setChecked(True)
        mv.addLayout(row)
        self.hint = QtWidgets.QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: gray")
        mv.addWidget(self.hint)
        v.addWidget(mbox)

        ibox = QtWidgets.QGroupBox("Islands")
        iv = QtWidgets.QVBoxLayout(ibox)
        self.isl_list = QtWidgets.QListWidget(); self.isl_list.setMaximumHeight(90)
        self.isl_list.currentRowChanged.connect(self._island_selected)
        iv.addWidget(self.isl_list)
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("New island"); b.clicked.connect(self.new_island); row.addWidget(b)
        b = QtWidgets.QPushButton("Remove"); b.clicked.connect(self.remove_island); row.addWidget(b)
        iv.addLayout(row)
        f = QtWidgets.QFormLayout()
        self.height = self._spin(10, 3000, 160, "How high the island's top stands above its base")
        self.base = self._spin(-1000, 3000, 0, "Where its cliff starts: 0 = the sea; another island's height = a tier "
                                               "standing on it")
        self.curve = QtWidgets.QComboBox()
        self.curve.addItem("Smooth, through the points", "catmull")
        self.curve.addItem("NURBS (like Blender's curve)", "nurbs")
        self.curve.activated.connect(self._island_edited)
        self.blend = QtWidgets.QComboBox()
        self.blend.activated.connect(self._island_edited)
        self.rim = QtWidgets.QComboBox()
        self.rim.setToolTip("The grass cap edge: leaves hanging from the top's edge over the cliff (the game's own from "
                            "World 1 or 5, or a leafy one that takes the top's texture)")
        self.rim.activated.connect(self._island_edited)
        self.rim_size = self._spin(10, 500, 100, "Size of the grass edge's leaves (% of the game's size)")
        self.blend_from = self._spin(0, 100, 25, "Where along the edge the second style starts (% of the way round)")
        self.blend_to = self._spin(0, 100, 60, "Where it ends")
        self.blend_width = self._spin(0, 2000, 150, "How long the change from one style to the other is")
        for w in (self.height, self.base, self.blend_from, self.blend_to, self.blend_width, self.rim_size):
            w.editingFinished.connect(self._island_edited)
        f.addRow("Height", self.height)
        f.addRow("Base", self.base)
        f.addRow("Edge curve", self.curve)
        rrow = QtWidgets.QHBoxLayout(); rrow.addWidget(self.rim, 1); rrow.addWidget(self.rim_size); rrow.addWidget(QtWidgets.QLabel("%"))
        f.addRow("Grass edge", rrow)
        f.addRow("Blend in style", self.blend)
        brow = QtWidgets.QHBoxLayout(); brow.addWidget(self.blend_from); brow.addWidget(QtWidgets.QLabel("to"))
        brow.addWidget(self.blend_to); brow.addWidget(QtWidgets.QLabel("%"))
        f.addRow("  along the edge", brow)
        f.addRow("  change length", self.blend_width)
        iv.addLayout(f)
        v.addWidget(ibox)

        obox = QtWidgets.QGroupBox("Hills, ramps and paths")
        of = QtWidgets.QFormLayout(obox)
        self.hill_radius = self._spin(20, 5000, 300, "The selected hill's radius")
        self.hill_height = self._spin(-1000, 2000, 80, "The selected hill's height (negative: a dip)")
        for w in (self.hill_radius, self.hill_height):
            w.editingFinished.connect(self._hill_edited)
        of.addRow("Hill radius", self.hill_radius)
        of.addRow("Hill height", self.hill_height)
        self.ramp_list = QtWidgets.QComboBox(); self.ramp_list.activated.connect(self._ramp_selected)
        self.ramp_width = self._spin(20, 1000, 120, "The selected ramp's width")
        self.ramp_width.editingFinished.connect(self._ramp_edited)
        row = QtWidgets.QHBoxLayout(); row.addWidget(self.ramp_list, 1)
        b = QtWidgets.QPushButton("New"); b.clicked.connect(self.new_ramp); row.addWidget(b)
        b = QtWidgets.QPushButton("Remove"); b.clicked.connect(self.remove_ramp); row.addWidget(b)
        of.addRow("Ramp", row)
        of.addRow("Ramp width", self.ramp_width)
        self.path_list = QtWidgets.QComboBox(); self.path_list.activated.connect(self._path_selected)
        self.path_width = self._spin(5, 500, 40, "The selected path's width")
        self.path_width.editingFinished.connect(self._path_edited)
        row = QtWidgets.QHBoxLayout(); row.addWidget(self.path_list, 1)
        b = QtWidgets.QPushButton("New"); b.clicked.connect(self.new_path); row.addWidget(b)
        b = QtWidgets.QPushButton("Remove"); b.clicked.connect(self.remove_path); row.addWidget(b)
        of.addRow("Path", row)
        of.addRow("Path width", self.path_width)
        v.addWidget(obox)

        wbox = QtWidgets.QGroupBox("Sea and shadows")
        wf = QtWidgets.QFormLayout(wbox)
        self.sea = QtWidgets.QCheckBox("Sea round the islands"); self.sea.setChecked(host.sea_default)
        self.sea.toggled.connect(self._world_edited)
        self.sea_level = self._spin(-1000, 1000, 0, "Height of the sea")
        self.sea_level.editingFinished.connect(self._world_edited)
        self.bake = QtWidgets.QCheckBox("Bake shadows (ambient occlusion and the sun)"); self.bake.setChecked(True)
        self.bake.setToolTip("Rebaked on every Build into the game's Bake textures: darker under cliffs and in their "
                             "shade, the export's neutral light elsewhere.")
        self.bake.toggled.connect(self._world_edited)
        self.sun_az = self._spin(0, 360, 35, "Where the sun stands (degrees round from +z)")
        self.sun_el = self._spin(5, 90, 55, "How high the sun stands (degrees)")
        for w in (self.sun_az, self.sun_el):
            w.editingFinished.connect(self._world_edited)
        wf.addRow(self.sea); wf.addRow("Sea level", self.sea_level)
        wf.addRow(self.bake)
        srow = QtWidgets.QHBoxLayout(); srow.addWidget(self.sun_az); srow.addWidget(QtWidgets.QLabel("high")); srow.addWidget(self.sun_el)
        wf.addRow("Sun", srow)
        v.addWidget(wbox)

        self.info = QtWidgets.QLabel(); self.info.setWordWrap(True)
        v.addWidget(self.info)

        view = host.view
        view.editPointsChanged.connect(self._points_changed)
        view.editSelected.connect(self._handle_selected)
        view.editPointsMoving.connect(self._points_moving)
        view.editCancel.connect(lambda: self.set_mode("off"))
        self.fill_styles()
        self.refresh()

    def _spin(self, lo, hi, val, tip):
        s = QtWidgets.QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(0); s.setValue(val)
        s.setKeyboardTracking(False); s.setToolTip(tip)
        return s

    # ---- styles -------------------------------------------------------------------------------------------------------
    def fill_styles(self):
        current = self._island().get("style") if self._island() else terrainkit.best_style()
        self.styles.clear()
        self.blend.blockSignals(True)
        self.blend.clear()
        self.blend.addItem("None", None)
        self.rim.clear()
        self.rim.addItem("The style's own (if it has one)", "style")
        self.rim.addItem("None", "none")
        for pid, pr in terrainkit.presets().items():
            if pr.rim is not None:
                self.rim.addItem(pr.rim_label or pr.label, pid)
        for pid, pr in terrainkit.presets().items():
            it = QtWidgets.QListWidgetItem(QtGui.QIcon(pr.thumbnail) if pr.thumbnail else QtGui.QIcon(), pr.label)
            it.setData(QtCore.Qt.UserRole, pid)
            it.setToolTip("%s\nchunk %.0f long, %.0f high (scaled to the island's height)" % (pr.label, pr.length, pr.height))
            self.styles.addItem(it)
            if pid == current:
                self.styles.setCurrentItem(it)
            self.blend.addItem(pr.label, pid)
        self.blend.blockSignals(False)
        have = all(r[0] in terrainkit.presets() for r in terrainkit.VANILLA)
        self.b_game.setVisible(not have)

    def get_game_styles(self):
        from . import romfs
        root = self.host.romfs_root()
        model_dir = romfs.model_dir(root) if root else None
        if not model_dir or not Path(model_dir).is_dir():
            QtWidgets.QMessageBox.information(self, "Terrain styles", "Set the game's romfs folder first (File menu): "
                                              "the styles are cut from its worlds.")
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            made = terrainkit.extract_vanilla(model_dir)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.fill_styles()
        self.host.status("%d terrain styles cut from the game's worlds." % len(made))

    def _style_picked(self, item):
        isl = self._island()
        if isl is None:
            return
        isl["style"] = item.data(QtCore.Qt.UserRole)
        self.refresh()
        self._changed("Terrain style")

    # ---- islands, hills, ramps, paths ------------------------------------------------------------------------------
    def _island(self):
        isl = self.spec["islands"]
        return isl[self.island] if 0 <= self.island < len(isl) else None

    def new_island(self):
        it = self.styles.currentItem()
        pid = it.data(QtCore.Qt.UserRole) if it else terrainkit.best_style()
        pr = terrainkit.presets().get(pid)
        self.spec["islands"].append({"outline": [], "style": pid,
                                     "height": pr.default_height if pr else 160.0, "base": 0.0, "curve": "catmull",
                                     "rim": "style"})
        self.island = len(self.spec["islands"]) - 1
        self.set_mode("outline")
        self.refresh()
        self.host.status("Click round the island on the ground of the 3D view (3 points or more).")

    def remove_island(self):
        if self._island() is not None:
            del self.spec["islands"][self.island]
            self.island = min(self.island, len(self.spec["islands"]) - 1)
            self.refresh()
            self._changed("Remove island")

    def _island_selected(self, row):
        if self._filling:
            return
        self.island = row
        self.refresh()

    def _island_edited(self):
        isl = self._island()
        if isl is None or self._filling:
            return
        isl["height"], isl["base"] = self.height.value(), self.base.value()
        isl["curve"] = self.curve.currentData()
        isl["rim"], isl["rim_size"] = self.rim.currentData() or "style", self.rim_size.value() / 100.0
        other = self.blend.currentData()
        if other:
            isl["blend"] = {"style": other, "start": self.blend_from.value() / 100.0, "end": self.blend_to.value() / 100.0,
                            "width": self.blend_width.value()}
        else:
            isl.pop("blend", None)
        self.refresh()
        self._changed("Island settings")

    def _hill_edited(self):
        hills = self.spec["hills"]
        if 0 <= self.hill < len(hills):
            hills[self.hill]["radius"], hills[self.hill]["height"] = self.hill_radius.value(), self.hill_height.value()
            self.refresh()
            self._changed("Hill size")

    def new_ramp(self):
        self.spec["ramps"].append({"a": None, "b": None, "width": self.ramp_width.value(), "points": []})
        self.ramp = len(self.spec["ramps"]) - 1
        self.set_mode("ramps")
        self.refresh()
        self.host.status("Click the ramp's foot, then its top (on the higher island).")

    def remove_ramp(self):
        if 0 <= self.ramp < len(self.spec["ramps"]):
            del self.spec["ramps"][self.ramp]
            self.ramp = min(self.ramp, len(self.spec["ramps"]) - 1)
            self.refresh()
            self._changed("Remove ramp")

    def _ramp_selected(self, i):
        self.ramp = i
        self.set_mode("ramps")

    def _ramp_edited(self):
        if 0 <= self.ramp < len(self.spec["ramps"]):
            self.spec["ramps"][self.ramp]["width"] = self.ramp_width.value()
            self._changed("Ramp width")

    def new_path(self):
        self.spec["paths"].append({"points": [], "width": self.path_width.value()})
        self.path = len(self.spec["paths"]) - 1
        self.set_mode("paths")
        self.refresh()
        self.host.status("Click along the path on the ground; it follows the ground's height.")

    def remove_path(self):
        if 0 <= self.path < len(self.spec["paths"]):
            del self.spec["paths"][self.path]
            self.path = min(self.path, len(self.spec["paths"]) - 1)
            self.refresh()
            self._changed("Remove path")

    def _path_selected(self, i):
        self.path = i
        self.set_mode("paths")

    def _path_edited(self):
        if 0 <= self.path < len(self.spec["paths"]):
            self.spec["paths"][self.path]["width"] = self.path_width.value()
            self._changed("Path width")

    def _world_edited(self):
        if self._filling:
            return
        sea = self.spec.setdefault("sea", {})
        sea["on"], sea["level"] = self.sea.isChecked(), self.sea_level.value()
        self.spec["bake"] = {"on": self.bake.isChecked(), "azimuth": self.sun_az.value(), "elevation": self.sun_el.value()}
        self._changed("Sea and shadows")

    # ---- the 3D view's handles --------------------------------------------------------------------------------------
    def set_mode(self, mode):
        if mode == "outline" and self._island() is None:
            if self.spec["islands"]:
                self.island = 0
            else:
                return self.new_island()
        self.mode = mode
        self.mode_buttons[mode].setChecked(True)
        if mode != "off":
            self.host.show_view()
            self.host.view.selected = None             # no object gizmo while handles are edited
            self.host.view.setFocus()
        self.host.view.edit_selected = -1
        self.refresh()

    def _ground(self, x, z):
        """The ground under (x, z): this terrain's own top where it has one, else the host's ground."""
        t = getattr(self, "_terrain", None)
        if t is not None:
            th = float(t.top_height([[x, z]], -1e9)[0])
            if th > -1e8:
                return th
        try:
            h = self.host.ground(x, z)
        except Exception:
            h = None
        return float(h) if h is not None else 0.0

    def _handles(self):
        """(points [x, y, z], closed) for the current mode's target."""
        if self.mode == "outline" and self._island() is not None:
            isl = self._island()
            y = float(isl.get("base", 0)) + float(isl.get("height", 160))
            return [[x, y, z] for x, z in isl["outline"]], True
        if self.mode == "hills":
            return [[h["x"], self._ground(h["x"], h["z"]), h["z"]] for h in self.spec["hills"]], False
        if self.mode == "ramps" and 0 <= self.ramp < len(self.spec["ramps"]):
            r = self.spec["ramps"][self.ramp]
            return [[p[0], self._ground(*p), p[1]] for p in (r["a"], r["b"]) if p], False
        if self.mode == "paths" and 0 <= self.path < len(self.spec["paths"]):
            return [[x, self._ground(x, z), z] for x, z in self.spec["paths"][self.path]["points"]], False
        return None, False

    def _apply_y(self, pts):
        """The green arrow: an outline handle moved up or down changes the island's height, a hill's its height."""
        sel = self.host.view.edit_selected
        shown = self._snap.get("y")
        if shown is None or len(pts) != len(shown) or not 0 <= sel < len(pts):
            return
        dy = float(pts[sel][1]) - shown[sel]
        if abs(dy) < 1e-6:
            return
        if self.mode == "outline" and self._island() is not None:
            self._island()["height"] = max(10.0, round(self._snap["height"] + dy))
        elif self.mode == "hills" and sel < len(self.spec["hills"]):
            self.spec["hills"][sel]["height"] = round(self._snap["hills"][sel] + dy)

    def _points_moving(self, pts):
        self._apply_points(pts)
        self.host.view.edit_lines = self._lines()

    def _points_changed(self, pts):
        added = len(pts) - len(self._snap.get("y") or [])
        self._apply_points(pts)
        self.refresh()
        self._changed({1: "Add terrain point", -1: "Remove terrain point"}.get(added, "Move terrain point"))

    def _apply_points(self, pts):
        self._apply_y(pts)
        xz = [[float(p[0]), float(p[2])] for p in pts]
        if self.mode == "outline" and self._island() is not None:
            self._island()["outline"] = xz
        elif self.mode == "hills":
            old = self.spec["hills"]
            if len(xz) == len(old):                    # moved: each hill keeps its size
                new = [dict(h, x=x, z=z) for h, (x, z) in zip(old, xz)]
            else:                                      # added or removed: the others are found where they stood
                left = list(old)
                new = []
                for x, z in xz:
                    m = next((h for h in left if abs(h["x"] - x) < 1e-6 and abs(h["z"] - z) < 1e-6), None)
                    if m is not None:
                        left.remove(m)
                    new.append(dict(m) if m else {"x": x, "z": z, "radius": self.hill_radius.value(),
                                                  "height": self.hill_height.value()})
            self.spec["hills"] = new
        elif self.mode == "ramps" and 0 <= self.ramp < len(self.spec["ramps"]):
            r = self.spec["ramps"][self.ramp]
            xz = xz[-2:]
            r["a"], r["b"] = (xz[0] if xz else None), (xz[1] if len(xz) > 1 else None)
        elif self.mode == "paths" and 0 <= self.path < len(self.spec["paths"]):
            self.spec["paths"][self.path]["points"] = xz

    def _handle_selected(self, i):
        if self.mode == "hills":
            self.hill = i
            if 0 <= i < len(self.spec["hills"]):
                h = self.spec["hills"][i]
                self.hill_radius.setValue(h.get("radius", 300)); self.hill_height.setValue(h.get("height", 80))

    def _lines(self):
        try:
            self._terrain = terrainkit.Terrain(self.spec)
            self._terrain.resolve_ramps()
        except Exception:                              # no styles at all: lines on the host's ground
            self._terrain = None
        out = []
        for i, isl in enumerate(self.spec["islands"]):
            if len(isl["outline"]) < 3:
                if len(isl["outline"]) == 2 and i == self.island:
                    y = float(isl.get("base", 0)) + float(isl.get("height", 160))
                    out.append(([[x, y, z] for x, z in isl["outline"]], (1.0, 0.6, 0.1, 0.9)))
                continue
            c = terrainkit.Curve(isl["outline"], True, isl.get("curve", "catmull"), per_span=12)
            y = float(isl.get("base", 0)) + float(isl.get("height", 160))
            poly = [[x, y + 1, z] for x, z in c.polygon()]
            poly.append(poly[0])
            out.append((poly, (1.0, 0.6, 0.1, 0.95) if i == self.island else (1.0, 1.0, 1.0, 0.6)))
        for i, p in enumerate(self.spec["paths"] if self.mode == "paths" else []):
            if len(p["points"]) >= 2:
                c = terrainkit.Curve(p["points"], False, "catmull", per_span=8)
                out.append(([[x, self._ground(x, z) + 3, z] for x, z in c.polygon()] +
                            [[p["points"][-1][0], self._ground(*p["points"][-1]) + 3, p["points"][-1][1]]],
                            (0.95, 0.55, 0.15, 0.95 if i == self.path else 0.5)))
        for r in self.spec["ramps"] if self.mode == "ramps" else []:
            if r.get("a") and r.get("b"):
                out.append(([[r["a"][0], self._ground(*r["a"]) + 3, r["a"][1]], [r["b"][0], self._ground(*r["b"]) + 3, r["b"][1]]],
                            (0.6, 0.9, 1.0, 0.9)))
        return out

    # ---- refresh --------------------------------------------------------------------------------------------------
    def refresh(self, keep_handles=False):
        self._filling = True
        try:
            self.isl_list.clear()
            for isl in self.spec["islands"]:
                pr = terrainkit.presets().get(isl.get("style"))
                self.isl_list.addItem("%s · %d points · %g high" % (pr.label if pr else isl.get("style"),
                                                                    len(isl["outline"]), isl.get("height", 160)))
            if 0 <= self.island < self.isl_list.count():
                self.isl_list.setCurrentRow(self.island)
            isl = self._island()
            for w in (self.height, self.base, self.curve, self.blend, self.blend_from, self.blend_to, self.blend_width,
                      self.rim, self.rim_size):
                w.setEnabled(isl is not None)
            if isl is not None:
                self.height.setValue(isl.get("height", 160)); self.base.setValue(isl.get("base", 0))
                self.curve.setCurrentIndex(max(0, self.curve.findData(isl.get("curve", "catmull"))))
                self.rim.setCurrentIndex(max(0, self.rim.findData(isl.get("rim", "style"))))
                self.rim_size.setValue(100 * float(isl.get("rim_size", 1.0)))
                bl = isl.get("blend") or {}
                self.blend.setCurrentIndex(max(0, self.blend.findData(bl.get("style"))))
                self.blend_from.setValue(bl.get("start", 0.25) * 100); self.blend_to.setValue(bl.get("end", 0.6) * 100)
                self.blend_width.setValue(bl.get("width", 150))
                for k in range(self.styles.count()):
                    if self.styles.item(k).data(QtCore.Qt.UserRole) == isl.get("style"):
                        self.styles.setCurrentRow(k)
            self.ramp_list.clear()
            for i, r in enumerate(self.spec["ramps"]):
                self.ramp_list.addItem("Ramp %d" % (i + 1))
            self.ramp_list.setCurrentIndex(self.ramp)
            if 0 <= self.ramp < len(self.spec["ramps"]):
                self.ramp_width.setValue(self.spec["ramps"][self.ramp].get("width", 120))
            self.path_list.clear()
            for i, p in enumerate(self.spec["paths"]):
                self.path_list.addItem("Path %d (%d points)" % (i + 1, len(p["points"])))
            self.path_list.setCurrentIndex(self.path)
            if 0 <= self.path < len(self.spec["paths"]):
                self.path_width.setValue(self.spec["paths"][self.path].get("width", 40))
            sea = self.spec.get("sea") or {}
            self.sea.setChecked(sea.get("on", True)); self.sea_level.setValue(sea.get("level", 0))
            b = self.spec.get("bake") or {}
            self.bake.setChecked(b.get("on", True))
            self.sun_az.setValue(b.get("azimuth", 35)); self.sun_el.setValue(b.get("elevation", 55))
        finally:
            self._filling = False
        self.hint.setText({
            "off": "The 3D view works as usual. Pick Outline, Hills, Ramps or Paths to edit the terrain.",
            "outline": "Click to add points round the island (it builds from the third). Drag a point, or one of its "
                       "arrows (green: the island's height). Ctrl+click inserts a point; right click or Delete "
                       "removes one; Esc: done.",
            "hills": "Click on a top to add a hill. Drag it, or its green arrow to raise or lower it; radius below. "
                     "Right click removes it; Esc: done.",
            "ramps": "Click the ramp's foot, then its top: it climbs between the two levels. Esc: done.",
            "paths": "Click along the path; it is laid over the ground, following hills and ramps. Right click "
                     "removes a point; Esc: done."}[self.mode])
        view = self.host.view
        lines = self._lines()                          # (also the terrain the handles stand on)
        if not keep_handles:
            pts, closed = self._handles()
            view.edit_points, view.edit_closed = pts, closed
            if pts is None:
                view.edit_selected = -1
            elif view.edit_selected >= len(pts):
                view.edit_selected = len(pts) - 1
            isl = self._island()
            self._snap = {"y": [q[1] for q in pts] if pts else None,
                          "height": float(isl.get("height", 160)) if isl else 0.0,
                          "hills": [float(h.get("height", 80)) for h in self.spec["hills"]]}
            view.edit_plane_y = (float(isl.get("base", 0)) + float(isl.get("height", 160))
                                 if self.mode == "outline" and isl else None)
            view.edit_axes = (True, self.mode in ("outline", "hills"), True)
        view.edit_lines = lines if self.mode != "off" else []   # in View mode the terrain is seen as it is
        view.update()

    def sync(self):
        """Pick up the host's terrain (after an undo, or a map / world opened with one)."""
        path = self.host.current()
        if path and str(path).lower().endswith(terrainkit.EXTENSION):
            if path != self.built_path:
                try:
                    self.spec = terrainkit.load_spec(path)
                except (OSError, ValueError):
                    return
                self.built_path = path
                if not 0 <= self.island < len(self.spec["islands"]):
                    self.island = len(self.spec["islands"]) - 1
                self.refresh()
        elif self.built_path is not None:              # undone back to no terrain (or replaced by a model)
            self.built_path = None
            if self._pending is None:
                self.spec = terrainkit.new_spec()
                self.spec["sea"]["on"] = self.host.sea_default
                self.island = -1
                self.refresh()

    def leave(self):
        """The tab was left: the 3D view goes back to its own clicks."""
        if self.mode != "off":
            self.set_mode("off")

    # ---- building -------------------------------------------------------------------------------------------------
    def _changed(self, text):
        """The spec changed: built and committed shortly (rapid changes become one undo step)."""
        if self._filling:
            return
        self._pending = text
        self._commit_timer.start()

    def _commit(self):
        text, self._pending = self._pending or "Terrain", None
        self.build(text, quiet=True)

    def build(self, text="Build terrain", quiet=False):
        """Build the islands now and hand them to the host as one undo step. quiet: no message when there is
        nothing to build yet (an island of fewer than three points is kept, waiting for more)."""
        from . import modelref, objmodel
        self._commit_timer.stop()
        self._pending = None
        spec = copy.deepcopy(self.spec)
        if not any(len(i.get("outline") or []) >= 3 for i in spec["islands"]):
            if not quiet:
                QtWidgets.QMessageBox.information(self, "Build terrain", "Draw an island first: New island, then "
                                                  "click three or more points round it in the 3D view.")
            else:
                n = len(self._island()["outline"]) if self._island() else 0
                self.info.setText("%d more point%s and the island appears." % (3 - n, "" if 3 - n == 1 else "s")
                                  if self._island() is not None and n < 3 else "")
            return
        sea = spec.setdefault("sea", {"on": self.host.sea_default})
        if self.host.area():
            sea["area"] = self.host.area()
        path = terrainkit.save_spec(spec, self.host.folder())
        if self.built_path and Path(self.built_path).resolve() == path.resolve():
            return                                     # nothing changed
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            model = modelref.load_raw(path)                # built once here (and kept for the scene)
        except objmodel.ObjError as e:
            QtWidgets.QMessageBox.warning(self, "Build terrain", str(e))
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.built_path = str(path.resolve())
        self.host.commit(self.built_path, text)
        tris = sum(q.triangle_count for q in model.parts)
        n = sum(1 for i in spec["islands"] if len(i.get("outline") or []) >= 3)
        self.info.setText("%d island%s, %s triangles%s. %s (Ctrl+Z undoes each change); the export keeps the world "
                          "under the size limit." % (
                              n, "" if n == 1 else "s", format(tris, ","),
                              ", shadows baked" if (spec.get("bake") or {}).get("on", True) else "", self.host.result))

