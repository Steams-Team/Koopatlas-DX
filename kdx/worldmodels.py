"""
kdx/worldmodels.py - the World models tab: the models inside the opened game world (CS_W*.szs), in 3D.

Every model and shape of the world is listed and drawn with its textures. Select a shape (a pipe, a tree) or an added
object by clicking it (Select mode, Q), then move, turn or scale it with the gizmo (W / E / R) or by typing; untick a
shape to take it out of the world, replace it with a model file, give it its own texture, give a texture new pixels
everywhere it is used, add objects from model files (FBX, DAE, OBJ, Wii) and export any model as DAE/FBX/OBJ.

Every change is one undo step on the main window's undo stack and goes straight into world.model_edits, so the 3D view
shows it at once (Viewport.refresh_model_edits); the model writer applies the edits when the world is exported
(kdx.worldedit), so the files you opened stay as they are.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import numpy as np
from PyQt5 import QtCore, QtGui, QtWidgets

from . import model3d, modelref, objmodel, worldedit
from .editor3d import Item, SceneView, decompose, gizmo_options

MODE_HINTS = {
    "select": "Select (Q): click a shape or an object to select it. Nothing moves.",
    "move": "Move (W): drag the selected item over the ground, or drag an arrow to move along one axis. Shift: up/down.",
    "turn": "Turn (E): drag a ring to turn about that axis; dragging the item turns it about up (Shift: X, Ctrl: Z).",
    "scale": "Scale (R): drag an axis handle to stretch one way, the centre square or the item to scale it evenly.",
}
VIEW_HINT = "Right drag: orbit · middle drag: pan · wheel: zoom · F: frame the selection · Delete: take it out"
FIELDS = (("position", "Position", -1e6, 1e6, 1), ("rotation", "Turn (°)", -360, 360, 1), ("scale", "Scale", -1e4, 1e4, 3))


def model_extensions():
    """The file endings the model loader reads (from kdx.model3d.FORMATS)."""
    return sorted(set(re.findall(r"\*(\.\w+)", model3d.FORMATS.split(";;")[0])))


def check_model_file(path):
    """(ObjModel, None) or (None, a sentence saying what is wrong with the file)."""
    p = Path(path)
    if not p.is_file():
        return None, "%s was not found." % p
    if p.suffix.lower() not in model_extensions():
        return None, ("%s files are not 3D models Koopatlas DX can read. Use FBX, DAE (COLLADA), OBJ, glTF or a Wii "
                      "model (.brres, .arc)." % (p.suffix or "Files without an ending"))
    try:
        raw = modelref.load_raw(p, False)
    except Exception as e:                                       # any parser problem is a message, not a crash
        return None, "%s could not be read: %s" % (p.name, e)
    if not any(len(q.positions) for q in raw.parts):
        return None, "%s has no triangles to show." % p.name
    return raw, None


def bounds(model):
    P = np.concatenate([q.positions for q in model.parts if len(q.positions)]).astype(np.float64)
    return P.min(axis=0), P.max(axis=0)


def foot_of(lo, hi):
    """The bottom centre of a box: what stands on the ground."""
    return [float((lo[0] + hi[0]) / 2), float(lo[1]), float((lo[2] + hi[2]) / 2)]


def sane_scale(size, want=None):
    """(scale factor, note) for a model 'size' units across: 1 unless it is far off (a model made in metres is a speck
    in a world ~4000 units wide). want: the size of the shape it replaces."""
    size = max(float(size), 1e-6)
    if want is not None:
        r = float(want) / size
        if 0.2 <= r <= 5:
            return 1.0, ""
        return float("%.3g" % r), "scaled ×%.3g to the size of the shape it replaces" % float("%.3g" % r)
    if size < 5:
        r = float("%.3g" % (100.0 / size))
        return r, "it is tiny (%.2g units), so it was scaled ×%g" % (size, r)
    if size > 40000:
        r = float("%.3g" % (2000.0 / size))
        return r, "it is huge (%.0f units), so it was scaled ×%g" % (size, r)
    return 1.0, ""


def _scale_value(sc):
    sc = [float(c) for c in sc]
    return sc[0] if max(sc) - min(sc) < 1e-9 else sc


class WorldModelsPanel(QtWidgets.QWidget):
    """The World models tab. host: the MainWindow (its undo stack, model_edits_changed()); None gives the panel its own
    undo stack (tests)."""
    statusMessage = QtCore.pyqtSignal(str)

    def __init__(self, host=None, parent=None):
        super().__init__(parent)
        self.host = host
        self._own_undo = QtWidgets.QUndoStack(self) if host is None else None
        self.world = None
        self.shapes = []
        self._loaded_for = None
        self._raw_cache = {}
        self._build()
        self._show_page()

    # ---- state ----------------------------------------------------------------------------------------------------
    @property
    def undo(self):
        return self.host.undo if self.host is not None else self._own_undo

    @property
    def edits(self):
        e = self.world.model_edits
        if e is None:
            e = self.world.model_edits = worldedit.empty()
        for k, v in worldedit.EMPTY.items():
            e.setdefault(k, copy.deepcopy(v))
        return e

    def set_world(self, world):
        self.world = world
        self._loaded_for = None
        self.view.selected = None
        self._show_page()
        if world is not None and self.isVisible():
            self._load()

    def showEvent(self, e):
        super().showEvent(e)
        if self.world is not None and self._loaded_for is not self.world:
            QtCore.QTimer.singleShot(0, self._load)

    def _show_page(self):
        self.pages.setCurrentIndex(1 if self.world is not None else 0)

    def _load(self):
        if self.world is None or self._loaded_for is self.world:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.shapes = worldedit.world_shapes(self.world)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._loaded_for = self.world
        self._centred_cache, self._raw_cache = {}, {}
        self._albedo = {(mo.name, s.name): mo.materials[s.material_index].albedo for mo in self.world.model.models
                        for s in mo.shapes if s.material_index < len(mo.materials)}
        self._shape_info = {(mo.name, s.name): s for mo in self.world.model.models for s in mo.shapes}
        self._bones = {mo.name: mo.bones for mo in self.world.model.models}
        self.terrain = worldedit.terrain_model_name(self.world)
        self.header.setText("<b>%s</b> · the ground model is <b>%s</b>. Click a shape or object to select it. Every "
                            "change shows in the 3D view right away and goes into the game when you export "
                            "(File › Export). Ctrl+Z undoes." % (self.world.archive_name, self.terrain))
        self.edits                                            # fills in missing keys
        self.sync(frame=True)

    def sync(self, frame=False):
        """Show world.model_edits as they are now (after any change, undo or redo)."""
        if self.world is None or self._loaded_for is not self.world:
            return
        self._fill_tree()
        self._fill_objects()
        self._fill_textures()
        sel = self.view.selected
        if isinstance(sel, tuple) and sel[0] == "object" and not 0 <= sel[1] < len(self.edits["add"]):
            self.view.selected = None
        elif isinstance(sel, tuple) and sel[0] == "shape" and tuple(sel[1:]) in self._removed():
            self.view.selected = None
        self._refresh_view(frame=frame)
        self._selection_changed()
        if hasattr(self, "terrain_panel"):
            self.terrain_panel.sync()

    def _change(self, text, fn, select=None):
        """One undo step: fn(edits copy) changes the copy; nothing happens when it changes nothing."""
        w = self.world
        old = copy.deepcopy(self.edits)
        new = copy.deepcopy(old)
        fn(new)
        if new == old:
            return False

        def setv(v):
            w.model_edits = copy.deepcopy(v)

        def after():
            if self.world is w:
                if select is not None:
                    self.view.selected = select
                self.sync()
            if self.host is not None and hasattr(self.host, "model_edits_changed"):
                self.host.model_edits_changed(self.shapes if self._loaded_for is w else None)
        if self.host is not None:
            from .mainwindow import EditCommand
            cmd = EditCommand(text, lambda: setv(new), lambda: setv(old), after)
        else:
            cmd = _Command(text, lambda: setv(new), lambda: setv(old), after)
        self.undo.push(cmd)
        return True

    def _say(self, text, ms=8000):
        self.statusMessage.emit(text)
        if self.host is not None:
            self.host.statusBar().showMessage(text, ms)

    # ---- UI -------------------------------------------------------------------------------------------------------
    def _build(self):
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.pages = QtWidgets.QStackedWidget()
        outer.addWidget(self.pages)
        empty = QtWidgets.QLabel("Open a world first (Worlds panel or File › Open).\nIts models will show here, ready to "
                                 "move, replace, retexture or add to.")
        empty.setAlignment(QtCore.Qt.AlignCenter)
        empty.setObjectName("hint")
        self.pages.addWidget(empty)
        split = QtWidgets.QSplitter()
        self.pages.addWidget(split)

        # left: lists and the selected item
        self.left = QtWidgets.QStackedWidget()          # page 0: the lists, page 1: an object's material editor
        lw = QtWidgets.QWidget(); lv = QtWidgets.QVBoxLayout(lw); lv.setContentsMargins(6, 6, 6, 6)
        self.header = QtWidgets.QLabel(); self.header.setWordWrap(True)
        lv.addWidget(self.header)
        self.lists = QtWidgets.QTabWidget()
        # shapes
        sw = QtWidgets.QWidget(); sl = QtWidgets.QVBoxLayout(sw); sl.setContentsMargins(4, 4, 4, 4)
        self.filter = QtWidgets.QLineEdit(); self.filter.setPlaceholderText("Find a shape or material…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        sl.addWidget(self.filter)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Model / shape", "Material", "Triangles"])
        self.tree.itemChanged.connect(self._tree_changed)
        self.tree.itemSelectionChanged.connect(self._tree_selected)
        self.tree.setToolTip("Untick a shape to take it out of the world. Click one to select it.")
        sl.addWidget(self.tree, 1)
        row = QtWidgets.QHBoxLayout()
        for text, slot, tip in (("Bring all back", self._keep_all, "Tick every shape again"),
                                ("Export model…", self._export_model, "Save the selected model as DAE, FBX or OBJ"),
                                ("Export world…", self._export_all, "Save every model of the world in one file")):
            b = QtWidgets.QPushButton(text); b.setToolTip(tip); b.clicked.connect(slot); row.addWidget(b)
        sl.addLayout(row)
        self.lists.addTab(sw, "Shapes")
        # added objects
        ow = QtWidgets.QWidget(); ol = QtWidgets.QVBoxLayout(ow); ol.setContentsMargins(4, 4, 4, 4)
        self.obj_note = QtWidgets.QLabel(); self.obj_note.setWordWrap(True); self.obj_note.setObjectName("hint")
        ol.addWidget(self.obj_note)
        self.obj_list = QtWidgets.QListWidget()
        self.obj_list.currentRowChanged.connect(self._object_row)
        ol.addWidget(self.obj_list, 1)
        row = QtWidgets.QHBoxLayout()
        for text, slot, tip in (("Add a model…", self._add_object, "Add a model file (FBX, DAE, OBJ, glTF, Wii) "
                                                                   "where the 3D view is looking"),
                                ("Copy", self._copy_object, "A copy of the selected object, next to it"),
                                ("Remove", self._remove_object, "Take the selected object out (a replaced shape "
                                                                "comes back)")):
            b = QtWidgets.QPushButton(text); b.setToolTip(tip); b.clicked.connect(slot); row.addWidget(b)
        ol.addLayout(row)
        self.lists.addTab(ow, "Added objects")
        # textures
        tw = QtWidgets.QWidget(); tl = QtWidgets.QVBoxLayout(tw); tl.setContentsMargins(4, 4, 4, 4)
        note = QtWidgets.QLabel("A new picture for a texture changes it everywhere it is used.")
        note.setWordWrap(True); note.setObjectName("hint")
        tl.addWidget(note)
        self.tex_list = QtWidgets.QTreeWidget()
        self.tex_list.setHeaderLabels(["Texture", "Size", "New picture"])
        self.tex_list.setIconSize(QtCore.QSize(40, 40))
        tl.addWidget(self.tex_list, 1)
        row = QtWidgets.QHBoxLayout()
        for text, slot in (("New picture…", self._replace_texture), ("Save as PNG…", self._save_texture),
                           ("Use the game's", self._revert_texture)):
            b = QtWidgets.QPushButton(text); b.clicked.connect(slot); row.addWidget(b)
        tl.addLayout(row)
        self.lists.addTab(tw, "Textures")
        self._terrain_tab = self.lists.count()          # filled in once the 3D view exists (below)
        lv.addWidget(self.lists, 1)

        # the selected shape or object
        box = QtWidgets.QGroupBox("Selected")
        bl = QtWidgets.QVBoxLayout(box)
        self.sel_label = QtWidgets.QLabel(); self.sel_label.setWordWrap(True)
        self.sel_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        bl.addWidget(self.sel_label)
        form = QtWidgets.QFormLayout()
        self.fields = {}
        for key, label, lo, hi, dec in FIELDS:
            h = QtWidgets.QHBoxLayout(); spins = []
            for axis in "XYZ":
                sp = QtWidgets.QDoubleSpinBox(); sp.setRange(lo, hi); sp.setDecimals(dec); sp.setKeyboardTracking(False)
                sp.setPrefix(axis + " "); sp.setSingleStep(0.1 if key == "scale" else 5.0)
                sp.editingFinished.connect(self._fields_edited); h.addWidget(sp); spins.append(sp)
            self.fields[key] = spins
            form.addRow(label, h)
        bl.addLayout(form)
        self.shape_row = QtWidgets.QWidget(); r1 = QtWidgets.QHBoxLayout(self.shape_row); r1.setContentsMargins(0, 0, 0, 0)
        for text, slot, tip in (("Replace with a model…", self._replace_shape,
                                 "Put a model file where this shape stands; the shape is taken out"),
                                ("Own texture…", self._retexture_shape, "Give only this shape another picture"),
                                ("Game texture", self._shape_texture_back, "Back to its own texture"),
                                ("Reset", self._reset_shape, "Back where the game has it")):
            b = QtWidgets.QPushButton(text); b.setToolTip(tip); b.clicked.connect(slot); r1.addWidget(b)
        bl.addWidget(self.shape_row)
        self.object_row = QtWidgets.QWidget(); r2 = QtWidgets.QHBoxLayout(self.object_row); r2.setContentsMargins(0, 0, 0, 0)
        for text, slot, tip in (("Materials…", self._edit_object, "Hide materials, change how they are drawn or "
                                                                   "their texture"),
                                ("Change file…", self._change_file, "Use another model file (keeps where it stands)"),
                                ("To the ground", self._drop_object, "Stand it on the ground below it")):
            b = QtWidgets.QPushButton(text); b.setToolTip(tip); b.clicked.connect(slot); r2.addWidget(b)
        bl.addWidget(self.object_row)
        r3 = QtWidgets.QHBoxLayout()
        for text, slot in (("Frame (F)", self._frame), ("Export…", self._export_selected)):
            b = QtWidgets.QPushButton(text); b.clicked.connect(slot); r3.addWidget(b)
        r3.addStretch(1)
        bl.addLayout(r3)
        self.sel_box = box
        lv.addWidget(box)
        self.info = QtWidgets.QLabel(); self.info.setWordWrap(True); self.info.setObjectName("hint")
        lv.addWidget(self.info)
        self.problems = QtWidgets.QLabel(); self.problems.setWordWrap(True)
        self.problems.setStyleSheet("color: #f87171")
        self.problems.hide()
        lv.addWidget(self.problems)
        self.left.addWidget(lw)
        split.addWidget(self.left)

        # right: the 3D view
        right = QtWidgets.QWidget(); rv = QtWidgets.QVBoxLayout(right); rv.setContentsMargins(0, 0, 0, 0)
        bar = QtWidgets.QHBoxLayout(); bar.setContentsMargins(6, 4, 6, 0)
        self.view = SceneView()
        self.view.modes = ("select", "move", "turn", "scale")
        grp = QtWidgets.QButtonGroup(self)
        self.mode_buttons = {}
        for key, text in (("select", "Select (Q)"), ("move", "Move (W)"), ("turn", "Turn (E)"), ("scale", "Scale (R)")):
            b = QtWidgets.QToolButton(); b.setText(text); b.setCheckable(True)
            b.setToolTip(MODE_HINTS[key])
            b.clicked.connect(lambda _=False, k=key: self.view.set_mode(k))
            grp.addButton(b); bar.addWidget(b)
            self.mode_buttons[key] = b
        bar.addSpacing(12)
        for wdg in gizmo_options(self.view, "world_models_gizmo"):
            bar.addWidget(wdg)
        cull = QtWidgets.QCheckBox("Front faces only"); cull.setChecked(True)
        cull.setToolTip("Draw only the faces the game draws (the back of a one-sided wall is see-through)")
        cull.toggled.connect(lambda on: (setattr(self.view, "cull", on), self.view.update()))
        bar.addWidget(cull)
        bar.addStretch(1)
        rv.addLayout(bar)
        self.view.modeChanged.connect(self._mode_changed)
        self.view.show_points = False
        self.view.lock_ground = True
        self.view.select_first = True
        self.view.picked.connect(self._picked)
        self.view.objectEdited.connect(self._dragged)
        self.view.statusMessage.connect(self._say)
        self.view.ground_height = self._ground_height
        rv.addWidget(self.view, 1)
        self.hint = QtWidgets.QLabel(); self.hint.setObjectName("hint"); self.hint.setWordWrap(True)
        rv.addWidget(self.hint)
        split.addWidget(right)
        split.setSizes([470, 930])
        split.setStretchFactor(1, 1)
        mode = QtCore.QSettings("KoopatlasDX", "KoopatlasDX").value("world_models/mode", "select") or "select"
        self.view.mode = mode if mode in self.view.modes else "select"
        self._mode_changed(self.view.mode)
        dl = QtWidgets.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Delete), self.view)
        dl.setContext(QtCore.Qt.WidgetShortcut)
        dl.activated.connect(self._delete_selected)
        # terrain: islands built here (kdx.terrainui) join the world as one added object
        from .terrainui import TerrainPanel, WorldModelsHost
        self.terrain_panel = TerrainPanel(WorldModelsHost(self))
        sa = QtWidgets.QScrollArea(); sa.setWidget(self.terrain_panel); sa.setWidgetResizable(True)
        sa.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.lists.insertTab(self._terrain_tab, sa, "Terrain")
        self.lists.setTabToolTip(self._terrain_tab, "Terrain builder: draw islands on the world, pick a game style, "
                                                    "Build (one added object)")
        self.lists.currentChanged.connect(lambda i: None if i == self._terrain_tab else self.terrain_panel.leave())

    def _mode_changed(self, mode):
        if mode in self.mode_buttons:
            self.mode_buttons[mode].setChecked(True)
        self.hint.setText("%s  ·  %s" % (MODE_HINTS.get(mode, ""), VIEW_HINT))
        self.view.setCursor(QtCore.Qt.ArrowCursor if mode == "select" else QtCore.Qt.CrossCursor)
        QtCore.QSettings("KoopatlasDX", "KoopatlasDX").setValue("world_models/mode", mode)

    # ---- shapes ---------------------------------------------------------------------------------------------------
    def _removed(self):
        return set(worldedit.removed_keys(self.edits))

    def _fill_tree(self):
        self.tree.blockSignals(True)
        open_ = {self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())
                 if self.tree.topLevelItem(i).isExpanded()}
        self.tree.clear()
        removed = self._removed()
        replaced = {tuple(o["replaces"]) for o in self.edits["add"] if o.get("replaces")}
        moved = {worldedit.split_key(k) for k, e in self.edits["shapes"].items() if worldedit.shape_edit_active(e)}
        models = {}
        for mname, sname, mat, part in self.shapes:
            top = models.get(mname)
            if top is None:
                top = models[mname] = QtWidgets.QTreeWidgetItem([mname, "", ""])
                top.setFlags(top.flags() | QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsAutoTristate)
                if mname == self.terrain:
                    top.setToolTip(0, "The ground model: added objects go in here")
                self.tree.addTopLevelItem(top)
            key = (mname, sname)
            label = sname + ("  (replaced)" if key in replaced else "  (changed)" if key in moved else "")
            it = QtWidgets.QTreeWidgetItem([label, mat, str(part.triangle_count)])
            it.setData(0, QtCore.Qt.UserRole, key)
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(0, QtCore.Qt.Unchecked if key in removed else QtCore.Qt.Checked)
            top.addChild(it)
        for name, top in models.items():
            top.setText(2, str(sum(int(top.child(i).text(2)) for i in range(top.childCount()))))
            top.setExpanded(name in open_)
        self.tree.resizeColumnToContents(0)
        self.tree.blockSignals(False)
        self._apply_filter(self.filter.text())
        self._select_tree()

    def _apply_filter(self, text):
        t = text.strip().lower()
        for ti in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(ti)
            shown = 0
            for i in range(top.childCount()):
                c = top.child(i)
                hit = not t or t in c.text(0).lower() or t in c.text(1).lower()
                c.setHidden(not hit)
                shown += hit
            top.setHidden(bool(t) and not shown and t not in top.text(0).lower())
            if t and shown:
                top.setExpanded(True)

    def _tree_changed(self, item, col):
        """A tick changed. Ticking a model changes all its shapes (one signal each): they become one undo step, after
        the tree has finished."""
        if col != 0 or getattr(self, "_tree_pending", False):
            return
        self._tree_pending = True
        QtCore.QTimer.singleShot(0, self._tree_commit)

    def _tree_commit(self):
        self._tree_pending = False
        keys = []
        for ti in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(ti)
            for i in range(top.childCount()):
                it = top.child(i)
                if it.checkState(0) != QtCore.Qt.Checked:
                    keys.append(list(it.data(0, QtCore.Qt.UserRole)))
        before = self._removed()
        diff = {tuple(k) for k in keys} ^ before
        what = next(iter(diff))[1] if len(diff) == 1 else "%d shapes" % len(diff)

        def fn(e):
            e["remove"] = keys
        text = ("Take out %s" if len(keys) > len(before) else "Bring back %s") % what
        if not self._change(text, fn):
            self._fill_tree()

    def _keep_all(self):
        self._change("Bring every shape back", lambda e: e.__setitem__("remove", []))

    def _tree_selected(self):
        it = self.tree.currentItem()
        key = it.data(0, QtCore.Qt.UserRole) if it else None
        if key:
            self.view.selected = ("shape",) + tuple(key)
            self.view.update()
            self._selection_changed()

    def _select_tree(self):
        sel = self.view.selected
        want = tuple(sel[1:]) if isinstance(sel, tuple) and sel[0] == "shape" else None
        self.tree.blockSignals(True)
        if want is None:
            self.tree.setCurrentItem(None)
        else:
            for ti in range(self.tree.topLevelItemCount()):
                top = self.tree.topLevelItem(ti)
                if top.text(0) != want[0]:
                    continue
                for i in range(top.childCount()):
                    if tuple(top.child(i).data(0, QtCore.Qt.UserRole)) == want:
                        self.tree.setCurrentItem(top.child(i))
                        self.tree.scrollToItem(top.child(i))
        self.tree.blockSignals(False)

    def _selected_models(self):
        sel = self.view.selected
        if isinstance(sel, tuple) and sel[0] == "shape":
            return [sel[1]]
        it = self.tree.currentItem()
        if it is None:
            return None
        key = it.data(0, QtCore.Qt.UserRole)
        return [key[0]] if key else [it.text(0)]

    def _export_model(self):
        models = self._selected_models()
        if not models:
            QtWidgets.QMessageBox.information(self, "Export", "Select a model (or one of its shapes) first.")
            return
        self._export(models, models[0])

    def _export_all(self):
        self._export(None, self.world.id)

    def _export(self, models, stem, shapes=None):
        st = QtCore.QSettings("KoopatlasDX", "KoopatlasDX")
        last = st.value("export_model_ext", ".dae") or ".dae"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export (DAE, FBX or OBJ)", "%s%s" % (stem, last),
                                                        model3d.SAVE_FORMATS)
        if not path:
            return
        st.setValue("export_model_ext", Path(path).suffix.lower() or ".dae")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            worldedit.export_model(self.world, models, path, shapes)
        except (ValueError, OSError, model3d.ModelError) as e:
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self, "Export", str(e))
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        self._say("Saved %s (textures as PNG next to it)." % path)

    # ---- choosing a model file ------------------------------------------------------------------------------------
    def _ask_model(self, title):
        """(path, z_up, ObjModel) of a model file the user picks, or None (cancelled, or a message was shown)."""
        st = QtCore.QSettings("KoopatlasDX", "KoopatlasDX")
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, title, st.value("world_models/dir", "") or "",
                                                        model3d.FORMATS)
        if not path:
            return None
        st.setValue("world_models/dir", str(Path(path).parent))
        raw, why = check_model_file(path)
        if raw is None:
            QtWidgets.QMessageBox.warning(self, title, why)
            return None
        z_up = False
        if path.lower().endswith((".obj", ".stl", ".ply")):        # these do not say which way is up
            z_up = QtWidgets.QMessageBox.question(
                self, title, "Was %s made with Z pointing up (Blender's default)?\n\nNo: Y points up." % Path(path).name,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No) == QtWidgets.QMessageBox.Yes
            if z_up:
                try:
                    raw = modelref.load_raw(path, True)
                except Exception as e:
                    QtWidgets.QMessageBox.warning(self, title, "%s could not be read: %s" % (Path(path).name, e))
                    return None
        return str(Path(path).resolve()), z_up, raw

    def _texture_note(self, ref):
        gone = worldedit.missing_textures(ref)
        if not gone:
            return ""
        return " %d of its textures %s not found (%s): %s plain colour." % (
            len(gone), "was" if len(gone) == 1 else "were", ", ".join(Path(g).name for g in gone[:3]) +
            ("…" if len(gone) > 3 else ""), "it shows as" if len(gone) == 1 else "they show as")

    def _free_name(self, base, edits=None):
        names = {o["name"] for o in (edits or self.edits)["add"]}
        name, k = base, 2
        while name in names:
            name, k = "%s %d" % (base, k), k + 1
        return name

    # ---- replacing a game shape -----------------------------------------------------------------------------------
    def _replace_shape(self, path=None):
        """Replace the selected game shape by a model file: the shape is taken out and the file goes into the same model
        (CS_W1_World for a shape of the ground), standing where the shape stood, with the shape's turn and scale. The
        file's own origin does not matter: the bottom centre of its bounds goes to the bottom centre of the shape."""
        cur = self._current_shape()
        if not cur:
            return
        if not path:
            got = self._ask_model("Replace %s with" % cur[1])
        else:
            raw, why = check_model_file(path)
            got = (str(Path(path).resolve()), False, raw) if raw is not None else None
            if got is None:
                QtWidgets.QMessageBox.warning(self, "Replace %s" % cur[1], why)
        if not got:
            return
        path, z_up, raw = got
        mname, sname = cur
        part = self._part(mname, sname)
        pivot = self._centred(mname, sname, part)[0]
        lo, hi = part.positions.min(axis=0), part.positions.max(axis=0)
        m = self._shape_matrix(mname, sname)
        foot = m @ np.r_[0.0, float(lo[1] - pivot[1]), 0.0, 1.0]            # the shape's foot, under its centre
        _pos, rot, sc = decompose(m)
        rlo, rhi = bounds(raw)
        fit, why = sane_scale(float((rhi - rlo).max()), float((hi - lo).max() * max(sc)))
        target = mname if worldedit.can_take_parts(self.world, mname) else self.terrain
        ref = {"name": "%s (replaces %s)" % (Path(path).stem, sname), "path": path, "z_up": z_up,
               "position": [float(c) for c in foot[:3]], "rotation": [float(r) for r in rot],
               "scale": _scale_value([c * fit for c in sc]), "origin": foot_of(rlo, rhi),
               "replaces": [mname, sname], "model": mname}

        def fn(e):
            ref["name"] = self._free_name(ref["name"], e)
            if [mname, sname] not in e["remove"]:
                e["remove"].append([mname, sname])
            e["add"].append(ref)
        if not self._change("Replace %s" % sname, fn, select=("object", len(self.edits["add"]))):
            return
        self.lists.setCurrentIndex(1)
        notes = ["%s replaced by %s, in %s" % (sname, Path(path).name, target)]
        if target != mname:
            notes.append("%s cannot take new parts, so it went into the ground model" % mname)
        if why:
            notes.append(why)
        sh = self._shape_info.get(cur)
        bones = self._bones.get(mname) or []
        if sh is not None and (sh.skin_count or (0 < sh.bone_index < len(bones))):
            notes.append("the new model stands still (it does not follow the old shape's animation)")
        self._say("; ".join(notes) + "." + self._texture_note(ref), 12000)

    # ---- textures -------------------------------------------------------------------------------------------------
    def _fill_textures(self):
        cur = self._current_texture()
        self.tex_list.clear()
        if not hasattr(self, "_textures") or self._loaded_for is not getattr(self, "_tex_world", None):
            self._textures = worldedit.world_textures(self.world)
            self._tex_world = self._loaded_for
            self._icons = {}
        cache = worldedit.cache_for(self.world)
        for name, tex in sorted(self._textures.items()):
            new = self.edits["textures"].get(name, "")
            it = QtWidgets.QTreeWidgetItem([name, "%d×%d" % (tex.width, tex.height), Path(new).name if new else ""])
            src = new or worldedit._texture_png(self.world, name, cache, self._textures)
            if src and src not in self._icons:
                pm = QtGui.QPixmap(src)
                self._icons[src] = QtGui.QIcon(pm.scaled(40, 40, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)) \
                    if not pm.isNull() else None
            if src and self._icons.get(src):
                it.setIcon(0, self._icons[src])
            it.setData(0, QtCore.Qt.UserRole, name)
            self.tex_list.addTopLevelItem(it)
            if name == cur:
                self.tex_list.setCurrentItem(it)
        self.tex_list.resizeColumnToContents(0)

    def _current_texture(self):
        it = self.tex_list.currentItem()
        return it.data(0, QtCore.Qt.UserRole) if it else None

    def _replace_texture(self, path=None):
        name = self._current_texture()
        if not name:
            QtWidgets.QMessageBox.information(self, "New picture", "Pick a texture in the list first.")
            return
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "New picture for %s" % name, "",
                                                            "Images (*.png *.jpg *.jpeg *.bmp *.tga)")
        if not path:
            return
        if QtGui.QImage(path).isNull():
            QtWidgets.QMessageBox.warning(self, "New picture", "%s cannot be read as a picture." % path)
            return
        p = str(Path(path).resolve())
        self._change("New picture for %s" % name, lambda e: e["textures"].__setitem__(name, p))

    def _save_texture(self):
        name = self._current_texture()
        if not name:
            return
        src = self.edits["textures"].get(name) or worldedit._texture_png(self.world, name, worldedit.cache_for(self.world),
                                                                         self._textures)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save texture", "%s.png" % name, "PNG (*.png)")
        if path and src:
            if not QtGui.QImage(src).save(path):
                QtWidgets.QMessageBox.warning(self, "Save texture", "%s could not be written." % path)

    def _revert_texture(self):
        name = self._current_texture()
        if name:
            self._change("Game picture for %s" % name, lambda e: e["textures"].pop(name, None))

    # ---- added objects --------------------------------------------------------------------------------------------
    def _fill_objects(self):
        self.obj_list.blockSignals(True)
        self.obj_list.clear()
        for o in self.edits["add"]:
            why = worldedit.object_problem(o)
            target = worldedit.target_model(self.world, o)
            it = QtWidgets.QListWidgetItem(("⚠ " if why else "") + "%s  —  %s → %s" % (o["name"], Path(o["path"]).name, target))
            it.setToolTip(why or o["path"])
            if why:
                it.setForeground(QtGui.QColor("#f87171"))
            self.obj_list.addItem(it)
        sel = self.view.selected
        if isinstance(sel, tuple) and sel[0] == "object" and 0 <= sel[1] < self.obj_list.count():
            self.obj_list.setCurrentRow(sel[1])
        self.obj_list.blockSignals(False)
        self.obj_note.setText("Objects added to the world. New ones go into the ground model (%s); a model that "
                              "replaces a shape goes into that shape's model." % self.terrain)

    def _object_row(self, row):
        if 0 <= row < len(self.edits["add"]):
            self.view.selected = ("object", row)
            self.view.update()
            self._selection_changed()

    def _current_object(self):
        sel = self.view.selected
        if isinstance(sel, tuple) and sel[0] == "object" and 0 <= sel[1] < len(self.edits["add"]):
            return sel[1]
        return None

    def _add_object(self, path=None):
        if not path:
            got = self._ask_model("Add a model to the world")
        else:
            raw, why = check_model_file(path)
            got = (str(Path(path).resolve()), False, raw) if raw is not None else None
            if got is None:
                QtWidgets.QMessageBox.warning(self, "Add a model", why)
        if not got:
            return
        path, z_up, raw = got
        rlo, rhi = bounds(raw)
        fit, why = sane_scale(float((rhi - rlo).max()))
        t = self.view.target
        h = self._ground_height(float(t[0]), float(t[2]))
        ref = {"name": Path(path).stem, "path": path, "z_up": z_up,
               "position": [float(t[0]), float(h if h is not None else t[1]), float(t[2])],
               "rotation": [0.0, 0.0, 0.0], "scale": fit, "origin": foot_of(rlo, rhi)}

        def fn(e):
            ref["name"] = self._free_name(ref["name"], e)
            e["add"].append(ref)
        if self._change("Add %s" % Path(path).name, fn, select=("object", len(self.edits["add"]))):
            self.lists.setCurrentIndex(1)
            self._say("Added %s to %s%s.%s" % (Path(path).name, self.terrain, "; " + why if why else "",
                                                 self._texture_note(ref)), 10000)

    def _copy_object(self):
        row = self._current_object()
        if row is None:
            return

        def fn(e):
            o = copy.deepcopy(e["add"][row])
            o["name"] = self._free_name(o["name"] + " copy", e)
            o.pop("replaces", None)
            o["position"] = [o["position"][0] + 60.0] + list(o["position"][1:])
            e["add"].append(o)
        self._change("Copy %s" % self.edits["add"][row]["name"], fn, select=("object", len(self.edits["add"])))

    def _remove_object(self):
        row = self._current_object()
        if row is None:
            return
        o = self.edits["add"][row]
        rep = o.get("replaces")

        def fn(e):
            del e["add"][row]
            still = any(x.get("replaces") == rep for x in e["add"])
            if rep and not still and list(rep) in e["remove"]:
                e["remove"].remove(list(rep))                       # the replaced shape comes back
        if self._change("Remove %s" % o["name"], fn, select=None):
            self.view.selected = None
            self.sync()
            if rep:
                self._say("Removed %s; %s is back." % (o["name"], rep[1]))

    def _edit_object(self):
        row = self._current_object()
        if row is None:
            return
        why = worldedit.object_problem(self.edits["add"][row])
        if why:
            QtWidgets.QMessageBox.warning(self, "Materials", "This object cannot be loaded: %s." % why)
            return
        from .modeleditor import ModelEditor
        o = self.edits["add"][row]
        dlg = ModelEditor(o, None, "Materials of %s" % o["name"], self, with_position=True)
        dlg.setWindowFlags(QtCore.Qt.Widget)                       # shown inside the tab, not as a window
        holder = QtWidgets.QWidget(); hl = QtWidgets.QVBoxLayout(holder); hl.setContentsMargins(6, 6, 6, 6)
        title = QtWidgets.QLabel("<b>Materials of %s</b> — OK keeps the changes (one undo step), Cancel drops them."
                                 % o["name"])
        title.setWordWrap(True)
        hl.addWidget(title); hl.addWidget(dlg, 1)
        self.left.addWidget(holder)
        self.left.setCurrentWidget(holder)
        self._material_editor = dlg

        def done(ok):
            if ok:
                new = dlg.ref
                name = o["name"]

                def fn(e):
                    if row < len(e["add"]) and e["add"][row]["name"] == name:
                        e["add"][row] = copy.deepcopy(new)
                self._change("Edit the materials of %s" % name, fn, select=("object", row))
            self.left.setCurrentIndex(0)
            self.left.removeWidget(holder)
            holder.setParent(None)
            self._material_editor = None
        dlg.accepted.connect(lambda: done(True))
        dlg.rejected.connect(lambda: done(False))

    def _change_file(self, path=None):
        row = self._current_object()
        if row is None:
            return
        o = self.edits["add"][row]
        if not path:
            got = self._ask_model("Another file for %s" % o["name"])
        else:
            raw, why = check_model_file(path)
            got = (str(Path(path).resolve()), False, raw) if raw is not None else None
            if got is None:
                QtWidgets.QMessageBox.warning(self, "Change file", why)
        if not got:
            return
        path, z_up, raw = got
        rlo, rhi = bounds(raw)

        def fn(e):
            x = e["add"][row]
            x.update(path=path, z_up=z_up, origin=foot_of(rlo, rhi))
            x.pop("hidden", None); x.pop("edits", None)          # those named the old file's materials
        if self._change("Use %s for %s" % (Path(path).name, o["name"]), fn, select=("object", row)):
            self._say("%s now uses %s.%s" % (o["name"], Path(path).name, self._texture_note(self.edits["add"][row])))

    def _drop_object(self):
        row = self._current_object()
        if row is None:
            return
        p = self.edits["add"][row]["position"]
        h = self._ground_height(float(p[0]), float(p[2]))
        if h is None:
            self._say("There is no ground under %s." % self.edits["add"][row]["name"])
            return
        self._change("Put %s on the ground" % self.edits["add"][row]["name"],
                     lambda e: e["add"][row].__setitem__("position", [float(p[0]), float(h), float(p[2])]),
                     select=("object", row))

    # ---- picking and dragging -------------------------------------------------------------------------------------
    def _picked(self, key):
        if isinstance(key, tuple) and key[0] == "shape":
            self.lists.setCurrentIndex(0)
        elif isinstance(key, tuple) and key[0] == "object":
            self.lists.setCurrentIndex(1)
        self._selection_changed()

    def _dragged(self, key, matrix):
        matrix = np.asarray(matrix, np.float64)
        if isinstance(key, tuple) and key[0] == "shape":
            self._set_shape_matrix(key[1], key[2], matrix, "%s %s" % (self._verb(), key[2]))
        elif isinstance(key, tuple) and key[0] == "object" and 0 <= key[1] < len(self.edits["add"]):
            pos, rot, sc = decompose(matrix)
            row = key[1]

            def fn(e):
                o = e["add"][row]
                o["position"], o["rotation"], o["scale"] = [float(c) for c in pos], [float(r) for r in rot], _scale_value(sc)
            if not self._change("%s %s" % (self._verb(), self.edits["add"][row]["name"]), fn, select=key):
                self._refresh_view()

    def _verb(self):
        return {"move": "Move", "turn": "Turn", "scale": "Scale"}.get(self.view.mode, "Move")

    def _delete_selected(self):
        cur = self._current_shape()
        if cur:
            self._change("Take out %s" % cur[1], lambda e: e["remove"].append(list(cur)) if list(cur) not in e["remove"] else None,
                         select=None)
        elif self._current_object() is not None:
            self._remove_object()

    def _ground_height(self, x, z):
        best = None
        removed = self._removed() if self.world is not None else set()
        for mname, sname, _m, p in self.shapes:
            if mname != getattr(self, "terrain", None) or (mname, sname) in removed:
                continue
            h = objmodel.ObjModel([p]).height_at(x, z)
            if h is not None and (best is None or h > best):
                best = h
        return best

    def _frame(self):
        if self.view.selected is not None:
            self.view.frame_selection()

    def _export_selected(self):
        cur = self._current_shape()
        if cur:
            self._export([cur[0]], cur[1], shapes={cur})
            return
        row = self._current_object()
        if row is not None:
            o = self.edits["add"][row]
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export (DAE, FBX or OBJ)", "%s.dae" % o["name"],
                                                            model3d.SAVE_FORMATS)
            if path:
                try:
                    model3d.save_model(modelref.build(dict(o, position=[0, 0, 0], origin=o.get("origin")), None), path)
                except Exception as e:
                    QtWidgets.QMessageBox.warning(self, "Export", str(e))
                    return
                self._say("Saved %s." % path)

    # ---- the 3D view ----------------------------------------------------------------------------------------------
    def _object_model(self, o):
        """(the object's edited model with its origin at 0, or None, why not)."""
        key = (o.get("path"), o.get("z_up", False), repr(o.get("hidden")), repr(o.get("edits")), repr(o.get("origin")))
        if key not in self._raw_cache:
            why = worldedit.object_problem(o)
            if why:
                self._raw_cache[key] = (None, why)
            else:
                m = modelref.apply_edits(modelref.load_raw(o["path"], o.get("z_up", False)), o)
                if o.get("origin") is not None:
                    t = np.identity(4); t[:3, 3] = [-float(c) for c in o["origin"]]
                    m = m.transformed(t)
                self._raw_cache[key] = (m, None)
        return self._raw_cache[key]

    def _refresh_view(self, frame=False):
        """One item per kept game shape (textures replaced where asked) and one per added object."""
        removed = self._removed()
        items = []
        for mname, sname, _mat, p in self.shapes:
            if (mname, sname) in removed:
                continue
            pivot, local = self._centred(mname, sname, p)
            edit = self.edits["shapes"].get(worldedit.shape_key(mname, sname)) or {}
            tex = edit.get("texture") or self.edits["textures"].get(self._albedo.get((mname, sname)))
            if tex:
                q = local.parts[0].copy()
                q.texture = tex
                local = objmodel.ObjModel([q])
            matrix = (np.asarray(edit["matrix"], np.float64).reshape(4, 4) if edit.get("matrix") is not None
                      else worldedit.translation(pivot))
            items.append(Item(("shape", mname, sname), local, matrix, hash(("shape", mname, sname, tex))))
        problems = []
        for i, o in enumerate(self.edits["add"]):
            model, why = self._object_model(o)
            if model is None:
                problems.append("%s: %s" % (o["name"], why))
                continue
            items.append(Item(("object", i), model, modelref.placement(o),
                              hash(repr((o["path"], o.get("z_up"), o.get("hidden"), o.get("edits"), o.get("origin"))))))
        self.view.set_items(items, frame=frame)
        kept = sum(p.triangle_count for m, s, _mt, p in self.shapes if (m, s) not in removed)
        changed = sum(1 for e in self.edits["shapes"].values() if worldedit.shape_edit_active(e))
        self.info.setText("%d of %d shapes taken out · %d moved or retextured · %d textures with new pictures · %d "
                          "objects added · %s of the game's triangles kept." % (
                              len(removed), len(self.shapes), changed, len(self.edits["textures"]),
                              len(self.edits["add"]), format(kept, ",")))
        self.problems.setText("Not shown and not exported until fixed:\n" + "\n".join("• " + p for p in problems))
        self.problems.setVisible(bool(problems))

    # ---- the selected game shape ----------------------------------------------------------------------------------
    def _centred(self, mname, sname, part):
        """(pivot, the shape moved so its bounds' centre is at the origin): what the gizmo turns and scales about."""
        if (mname, sname) not in self._centred_cache:
            lo, hi = part.positions.min(axis=0), part.positions.max(axis=0)
            pivot = ((lo + hi) / 2).astype(np.float64)
            q = part.copy(positions=(part.positions - pivot).astype(np.float32))
            q.material = "%s/%s" % (mname, sname)
            self._centred_cache[(mname, sname)] = (pivot, objmodel.ObjModel([q]))
        return self._centred_cache[(mname, sname)]

    def _part(self, mname, sname):
        return next(p for m, s, _mt, p in self.shapes if (m, s) == (mname, sname))

    def _current_shape(self):
        key = self.view.selected
        if isinstance(key, tuple) and key[0] == "shape":
            return key[1], key[2]
        return None

    def _shape_matrix(self, mname, sname):
        edit = self.edits["shapes"].get(worldedit.shape_key(mname, sname)) or {}
        if edit.get("matrix") is not None:
            return np.asarray(edit["matrix"], np.float64).reshape(4, 4)
        return worldedit.translation(self._centred(mname, sname, self._part(mname, sname))[0])

    def _selection_changed(self):
        cur, row = self._current_shape(), self._current_object()
        on = cur is not None or row is not None
        self.shape_row.setVisible(cur is not None)
        self.object_row.setVisible(row is not None)
        for spins in self.fields.values():
            for sp in spins:
                sp.blockSignals(True); sp.setEnabled(on)
        if cur:
            mname, sname = cur
            mat = next((mt for m, s, mt, _p in self.shapes if (m, s) == cur), "")
            tex = (self.edits["shapes"].get(worldedit.shape_key(mname, sname)) or {}).get("texture")
            self.sel_label.setText("<b>%s</b><br>in %s · material %s%s" % (
                sname, mname, mat, " · own texture %s" % Path(tex).name if tex else ""))
            pos, rot, sc = decompose(self._shape_matrix(mname, sname))
        elif row is not None:
            o = self.edits["add"][row]
            rep = o.get("replaces")
            self.sel_label.setText("<b>%s</b><br>%s → %s%s" % (
                o["name"], Path(o["path"]).name, worldedit.target_model(self.world, o),
                " · replaces %s" % rep[1] if rep else ""))
            pos, rot, sc = o.get("position", [0, 0, 0]), o.get("rotation", [0, 0, 0]), modelref.scale3(o)
        else:
            self.sel_label.setText("Nothing selected. Click a shape or an object in the 3D view, or pick one in a list.")
            pos = rot = sc = None
        if pos is not None:
            for key, vals in (("position", pos), ("rotation", rot), ("scale", sc)):
                for sp, v in zip(self.fields[key], vals):
                    sp.setValue(float(v))
        for spins in self.fields.values():
            for sp in spins:
                sp.blockSignals(False)
        self._select_tree()
        self.obj_list.blockSignals(True)
        self.obj_list.setCurrentRow(row if row is not None else -1)
        self.obj_list.blockSignals(False)

    def _set_shape_matrix(self, mname, sname, matrix, text):
        pivot = [float(v) for v in self._centred(mname, sname, self._part(mname, sname))[0]]
        key = worldedit.shape_key(mname, sname)
        flat = np.asarray(matrix, np.float64).ravel().tolist()

        def fn(e):
            edit = e["shapes"].setdefault(key, {})
            edit["matrix"], edit["pivot"] = flat, pivot
            if not worldedit.shape_edit_active(edit):
                del e["shapes"][key]
        if not self._change(text, fn, select=("shape", mname, sname)):
            self._refresh_view()                                # a drag that ended where it began

    def _fields_edited(self):
        vals = {k: [sp.value() for sp in spins] for k, spins in self.fields.items()}
        cur, row = self._current_shape(), self._current_object()
        if cur:
            self._set_shape_matrix(cur[0], cur[1], modelref.matrix(vals), "Type a place for %s" % cur[1])
        elif row is not None:
            def fn(e):
                o = e["add"][row]
                o["position"], o["rotation"], o["scale"] = vals["position"], vals["rotation"], _scale_value(vals["scale"])
            self._change("Type a place for %s" % self.edits["add"][row]["name"], fn, select=("object", row))

    def _retexture_shape(self, path=None):
        cur = self._current_shape()
        if not cur:
            return
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Give %s its own texture" % cur[1], "",
                                                            "Images (*.png *.jpg *.jpeg *.bmp *.tga)")
        if not path:
            return
        if QtGui.QImage(path).isNull():
            QtWidgets.QMessageBox.warning(self, "Own texture", "%s cannot be read as a picture." % path)
            return
        p = str(Path(path).resolve())
        pivot = [float(v) for v in self._centred(cur[0], cur[1], self._part(*cur))[0]]

        def fn(e):
            edit = e["shapes"].setdefault(worldedit.shape_key(*cur), {})
            edit.setdefault("pivot", pivot)
            edit["texture"] = p
        self._change("Own texture for %s" % cur[1], fn, select=("shape",) + cur)

    def _shape_texture_back(self):
        cur = self._current_shape()
        if not cur:
            return
        key = worldedit.shape_key(*cur)

        def fn(e):
            edit = e["shapes"].get(key)
            if edit:
                edit.pop("texture", None)
                if not worldedit.shape_edit_active(edit):
                    del e["shapes"][key]
        self._change("Game texture for %s" % cur[1], fn, select=("shape",) + cur)

    def _reset_shape(self):
        cur = self._current_shape()
        if cur:
            self._change("Reset %s" % cur[1], lambda e: e["shapes"].pop(worldedit.shape_key(*cur), None),
                         select=("shape",) + cur)


class _Command(QtWidgets.QUndoCommand):
    """EditCommand without the main window (the panel on its own, in tests)."""

    def __init__(self, text, do, undo, after):
        super().__init__(text)
        self._do, self._undo, self._after = do, undo, after

    def redo(self):
        self._do(); self._after()

    def undo(self):
        self._undo(); self._after()
