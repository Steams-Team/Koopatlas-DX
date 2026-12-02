"""
kdx/newerport.py - Newer Super Mario Bros. Wii's world maps as Deluxe worlds, all at once.

Newer's maps (Koopatlas .kpmap + the mod's Maps/*.kpbin.LZ) hold 14 worlds on 13 maps; Deluxe loads twelve world
archives (rules.SLOTS). PLAN puts each Newer world in the Deluxe slot closest to its place in the game; maps that hold
several worlds (Fullmap: 6, MountainBackside: 2) are split by kdx.koopatlas.world_regions. The worlds Deluxe has no
archive for are listed in LEFT_OUT with why.

    results = port_all(kpmap_dir, game_dir, romfs_root, out_dir, mod_root=None)
"""
from __future__ import annotations

from pathlib import Path

# (Deluxe slot, Newer map, region (Newer level world) or None for the whole map, name)
PLAN = [
    ("W1", "YoshiIsland", None, "Yoshi's Island"),
    ("W2a", "Fullmap", 2, "Rubble Ruins"),
    ("W3", "Fullmap", 3, "Mushroom Peaks"),
    ("W4", "MountainBackside", 4, "Sakura Village"),
    ("W5a", "MountainBackside", 5, "Freezeflame Glacier"),
    ("W5b", "Flamesinside", None, "Freezeflame Volcano"),
    ("W6a", "Fullmap", 6, "Pumpkin Boneyard"),
    ("W7", "StarrySky", None, "Starry Skies"),
    ("W8a", "KoopaPlanet", None, "Koopa Planet"),
    ("W8b", "KoopaPlanetUnd", 8, "Koopa Core"),
    ("W9a", "Goldwood", None, "Goldwood Forest"),
    ("W9b", "WSEL", None, "World Select"),          # Newer's hub: its pipes lead to every world (newer style Fw pipes)
]
# Newer maps or parts with no Deluxe archive left (the course-select cache 0x6016A300 loads exactly twelve).
LEFT_OUT = [
    ("Sewer", None, "Soggy Sewers", "Rubble Ruins' second map; Deluxe's World 2 has one archive (W2a)"),
    ("Fullmap", 7, "Sky Mountain (7-1 to 7-3)", "the first part of Starry Skies, on another map than its rest"),
    ("Fullmap", 10, "Bombard Cliffs", "secret world E"),
    ("Minimega", None, "Mini-Mega Island", "secret world B"),
    ("CrystalCaverns", None, "Crystal Caves", "secret world D"),
    ("SkyCity", None, "Himmelstadt", "secret world C"),
    ("Special", None, "SPECIAL", "the bonus world 10"),
    ("Bonus", None, "Special World", "its slot (W9b) holds Newer's world-select hub, whose pipes reach every world"),
]


def port_one(slot, kp_map, region, name, kpmap_dir, game_dir, romfs_root, out_dir, fit_slots="hook"):
    """Import one Newer world into <out_dir>/<slot> <name>/ as a World Maker map. Returns (project, report, path)."""
    from . import koopatlas, rules
    world = int(slot[1])
    variant = slot[2:] if slot[2:] in ("a", "b") else ""
    folder = Path(out_dir) / ("%s %s" % (slot, name.replace("'", "")))
    rom = Path(romfs_root) if romfs_root else None
    exists = (lambda f: (rom / f).exists()) if rom else None
    house = castle = None
    p, rep = koopatlas.import_map(Path(kpmap_dir) / (kp_map + ".kpmap"), folder, world=world, fit_slots=fit_slots,
                                  course_exists=exists, game_dir=game_dir, region=region, name=name,
                                  house_model=None, castle_model=None)   # Newer's own art only (no Deluxe models)
    p.variant = variant
    p.name = name
    if rom:
        swapped = secret_standins(p, rom)
        if swapped:
            rep["summary"].append("Stand-in courses with a secret goal for levels whose secret exit opens a path: %s." %
                                  ", ".join("%s %s" % (q, f[len("Course/"):-len(".sarc")]) for q, f in swapped))
    if slot not in rules.SLOTS:
        raise ValueError("%s is not a Deluxe world archive" % slot)
    target = folder / ("%s.kdxmap" % name.replace("'", "").replace(" ", "_"))
    p.save(str(target))
    return p, rep, target


def secret_standins(p, rom):
    """Give every level that plays a stand-in course (node "course_from") and whose secret exit opens something a
    Deluxe course that has a secret goal: the same world's courses first, then the nearest worlds', ones no other point
    plays first. W1's Switch Shift Grove (W108) played Deluxe 1-3, which has none, so its path down the cliff to the
    Yellow Switch Palace could never open (2026-12-01). Returns [(point, new course file)]."""
    from . import rules
    rom = Path(rom)
    cache = {}

    def secret(f):
        if f not in cache:
            try:
                cache[f] = bool(rules.level_goals(rom / f)["secret"])
            except Exception:
                cache[f] = False
        return cache[f]
    used = {n.get("course_from") for n in p.nodes.values() if n.get("course_from")}
    out = []
    for q, n in sorted(p.nodes.items()):
        f = n.get("course_from")
        row = list(n.get("row", [])) + [""] * 9
        if not f or not (row[6] or row[7]) or secret(f):
            continue
        w = int(q[1]) if q[1:2].isdigit() else 1
        pool = ["Course/%d-%d.sarc" % (w2, i) for w2 in sorted(range(1, 10), key=lambda x: (abs(x - w), x))
                for i in range(1, 13)]
        pick = next((c for c in pool if c not in used and (rom / c).exists() and secret(c)), None) or             next((c for c in pool if (rom / c).exists() and secret(c)), None)
        if pick:
            n["course_from"] = pick
            used.add(pick)
            out.append((q, pick))
    return out


def template_castle(rom, slot, folder):
    """The castle of the world archive a port replaces, as a model file for a scenery object: {"path", "centre" (x, lowest
    y, z of the shapes in the game's world), "width", "front" (from the centre to the front)}, or None. Vanilla castles are
    shapes of the world's ground model (World 1: castle__mtObject, castle__mtObjectBase)."""
    import numpy as np
    from . import worldedit
    from .world import World
    arc = Path(rom) / "Model" / ("CS_%s.Nin_NX_NVN.szs" % slot)
    if not arc.exists():
        return None
    try:
        w = World(arc)
        shapes = worldedit.world_shapes(w)
    except Exception:
        return None
    picks = [(m, s, p) for m, s, _mat, p in shapes if s.lower().startswith("castle")]
    if not picks:
        return None
    P = np.concatenate([np.asarray(p.positions) for _m, _s, p in picks])
    lo, hi = P.min(axis=0), P.max(axis=0)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / ("castle_%s.dae" % slot)
    worldedit.export_dae(w, sorted({m for m, _s, _p in picks}), str(out), shapes={(m, s) for m, s, _p in picks})
    return {"path": str(out), "centre": [float((lo[0] + hi[0]) / 2), float(lo[1]), float((lo[2] + hi[2]) / 2)],
            "width": float(hi[0] - lo[0]), "front": float(hi[2] - (lo[2] + hi[2]) / 2)}


def port_all(kpmap_dir, game_dir, romfs_root, out_dir, mod_root=None, only=None, log=print):
    """Import (and with mod_root, export) every world of PLAN. Returns ([{slot, name, project, errors, warnings,
    summary, unpacked, archive}], the slot hook's plan for all worlds: rules.global_slot_plan)."""
    from . import project2d, rules
    ported = []
    for slot, kp_map, region, name in PLAN:
        if only and slot not in only:
            continue
        p, rep, target = port_one(slot, kp_map, region, name, kpmap_dir, game_dir, romfs_root, out_dir)
        # Newer's worlds join only through their pipes (as in Newer): no vanilla walk from a castle on to the next
        # world, and so no junctions (W2J0...) and hidden roads in the next world's map. With them Mario could walk
        # from World 2 back to World 1 through the void (2026-12-01).
        p.link_next = False
        ported.append((slot, name, kp_map, p, rep, target))
    link_notes = add_pipes([(slot, kp_map, p) for slot, _n, kp_map, p, _r, _t in ported])
    for note in link_notes:
        log(note)
    # the two maps of a world (W5a/W5b, W8a/W8b, W9a/W9b) are planned together by the slot hook
    names = {slot: list(p.game_nodes()[0]) for slot, _n, _m, p, _r, _t in ported}
    for slot, _n, _m, p, _r, target in ported:
        other = [s_ for s_ in names if s_ != slot and s_[:2] == slot[:2]]
        p.partner_names = [q for s_ in other for q in names[s_]]
        p.save(str(target))
    worlds = {}
    for slot, _n, _m, p, _r, _t in ported:
        nodes = p.game_nodes()[0]
        opn, ops = rules.opens_of(p.point_rows(nodes))
        w = worlds.setdefault(p.world, [[], set(), set()])
        w[0] += list(nodes); w[1] |= opn; w[2] |= ops
    plan = rules.global_slot_plan({w: tuple(v) for w, v in worlds.items()})
    out = []
    for slot, name, kp_map, p, rep, target in ported:
        chk = p.check()
        row = {"slot": slot, "name": name, "map": kp_map, "project": str(target), "import": rep,
               "errors": list(chk.errors), "warnings": list(chk.warnings), "summary": list(chk.summary),
               "points": len(p.point_rows(p.game_nodes()[0])), "routes": len(p.routes), "unpacked": None,
               "archive": None, "slots": {"%d%s" % (c, " secret" if sc else ""): v for (w, c, sc), v in plan.items()
                                          if w == p.world}}
        if mod_root and not chk.errors:          # first pass: as sharp as the archive's own size allows
            row.update(export_one(target, romfs_root, mod_root, texture_limit=FIRST_PASS_TEXTURES))
        log("%s %s: %d points, %d routes, %d errors%s" % (slot, name, row["points"], row["routes"], len(row["errors"]),
                                                           (", %.2f MB unpacked" % (row["unpacked"] / 1e6))
                                                           if row["unpacked"] else ""))
        out.append(row)
    if mod_root:
        rebalance_textures(out, romfs_root, mod_root, log)
        total = sum(r["unpacked"] or 0 for r in out)
        log("World archives together: %.1f MB unpacked (the twelve vanilla ones: 128.4 MB; 131.8 MB is known to boot)."
            % (total / 1e6))
    return out, plan


def add_pipes(ported):
    """Newer's map changes become the framework's pipes (newer map style, source/code/framework/map_pipes.cpp).

    Every ported map gets the newer style (hidden point Fy02). A Koopatlas map change names the target map and the
    target node's mapID (foreignID); when both ends are on ported maps they become one pipe Fw<hh>: the map-change node
    itself is renamed Fw<hh>, so a walk that reaches it goes in at once, as in Newer (the framework takes any number of
    routes on a pipe end and leaves Mario standing on the partner). A start point (W?M0) keeps its name and gets the
    pipe one tile off it instead (_pipe_end). Returns notes."""
    ends = {}                                                    # (kp map, mapID) -> (slot, project, point, change)
    for slot, kp_map, p in ported:
        p.map_style = "newer"
        for q, n in p.nodes.items():
            ch = n.get("kp_change")
            if ch and ch[2] is not None:
                ends.setdefault((kp_map, ch[2]), (slot, p, q, ch))
    notes, done, number = [], set(), 0
    for (kp_map, mid), (slot, p, q, ch) in sorted(ends.items(), key=lambda e: (e[1][0], e[1][2])):
        dest, foreign, _ = ch                    # (q may be renamed already, as the far end of an earlier pipe)
        other = ends.get((dest, foreign))
        key = frozenset([(kp_map, mid), (dest, foreign)])
        if key in done:
            continue
        done.add(key)
        if other is not None and other[1] is p:
            notes.append("%s: %s and %s join two places of one map: a pipe needs two maps (one name each)." % (slot, q, other[2]))
            continue
        if other is None:
            notes.append("%s: %s leads to %s, which is not ported: no pipe." % (slot, q, dest))
            continue
        if number > 0xFF:
            notes.append("%s: no pipe number left for %s." % (slot, q))
            continue
        pid = "Fw%02x" % number
        other = other[:3]
        made = [_pipe_end(s_, p_, q_, pid) for s_, p_, q_ in ((slot, p, q), other)]
        if all(made):
            number += 1
            while number % 16 >= 10:                 # a path's end names must end in a digit (0x60181FC0)
                number += 1
            notes.append("Pipe %s: %s %s <-> %s %s." % (pid, slot, q, other[0], other[2]))
        else:
            for (s_, p_, q_), ok in zip(((slot, p, q), other), made):
                if ok and q_ not in p_.nodes:        # renamed: give the point its name back
                    p_.rename_node(pid, q_)
                    p_.nodes[q_].pop("note", None)
                elif ok:
                    p_.remove_node(pid)
            notes.append("%s: no free side next to %s or %s %s for pipe %s." % (slot, q, other[0], other[2], pid))
    from . import koopatlas
    for slot, _m, p in ported:      # two roads leaving a point the same way (W5a's F116: south twice); link_worlds used
        bends = koopatlas.fix_directions(p)          # to fix these on the maps it gave junctions
        if bends:
            notes.append("%s: %d bends so no two roads leave a point the same way." % (slot, bends))
    return notes


def _pipe_end(slot, p, q, pid):
    """Make point q pipe end `pid`: a plain stop is renamed; anything else (the start) gets pid one tile off it, on a
    compass side q has no route on. True if done."""
    from . import rules
    n = p.nodes[q]
    if q[:1] == "F" and n.get("kind") == "stop":
        p.rename_node(q, pid)
        p.nodes[pid]["note"] = "Pipe to the other %s" % pid
        return True
    used = set()
    for r in p.routes:
        a, b = rules.route_ends(r["id"])
        o = b if a == q else a if b == q else None
        if o in p.nodes:
            dx, dy = p.nodes[o]["x"] - n["x"], p.nodes[o]["y"] - n["y"]
            used.add((1 if dx > 0 else -1, 0) if abs(dx) >= abs(dy) else (0, 1 if dy > 0 else -1))
    W_, H_ = float(p.width), float(p.height)
    for d in ((0, 1), (1, 0), (-1, 0), (0, -1)):
        x, y = n["x"] + d[0], n["y"] + d[1]
        if d in used or not (0 <= x <= W_ and 0 <= y <= H_):
            continue
        if any(abs(m["x"] - x) < 0.5 and abs(m["y"] - y) < 0.5 for m in p.nodes.values()):
            continue
        p.add_node("stop", x, y, pid)
        p.add_route(pid, q)
        p.nodes[pid]["note"] = "Pipe to the other %s" % pid
        return True
    return False


def rebalance_textures(rows, romfs_root, mod_root, log=print):
    """Second pass: the ported worlds share one texture budget, TEX_SHARE of their vanilla worlds' textures (the GPU
    memory the game keeps for the twelve, F0343). When the first pass (every ground at its picture's own size) used
    more, every ground texture is scaled by the same factor, so each world gives up the same share of sharpness."""
    from . import export2d, romfs
    root = romfs.normalize(str(romfs_root))
    tmpl = dict(romfs.worlds(root))
    done = [r for r in rows if r.get("archive")]
    budget = int(sum(export2d.texture_bytes(tmpl[r["slot"]]) for r in done) * TEX_SHARE)
    for _ in range(3):
        used = {r["slot"]: export2d.texture_bytes(r["archive"]) for r in done}
        total = sum(used.values())
        log("Textures of the ported worlds: %.1f MB of a %.1f MB budget." % (total / 1e6, budget / 1e6))
        if total <= budget:
            return
        ground = {r["slot"]: export2d.texture_bytes(r["archive"], "kdx_terrain") for r in done}
        f = (budget * 0.995 - (total - sum(ground.values()))) / float(sum(ground.values()))
        for r in done:
            limit = int(used[r["slot"]] - ground[r["slot"]] * (1.0 - f))
            r.update(export_one(r["project"], romfs_root, mod_root, texture_limit=limit))
            log("%s: %s" % (r["slot"], next((x for x in r.get("export_summary", []) if "Ground texture" in x),
                                            "ground texture at full size")))


def link_worlds(ported, romfs_root):
    """Make the vanilla ways between worlds hold together when several worlds are replaced at once.

    In the game a world's exit opens points and paths inside the next world's map: World 1's castle opens W201 and the
    paths RW2J0W2M0 and RW2M0W201 of World 2, and its walk ends on World 2's junction W2J0. With only World 1 replaced,
    World 2 is vanilla and has them; with World 2 ported too it does not, and the game is left with names no map has
    (the ported worlds crashed in game). So, for every ported world A whose castle leads on:
    - the junction points its walk ends on (W2J0, W3J1, W5J3, W8J0...) are added to the next world B at their vanilla
      place, with a hidden road to the point the vanilla path goes to (RW2J0W2M0: W2J0 to W2M0);
    - the other paths and points it opens in B are kept when B has them, else left out (A.link_drop): B's own roads
      from its start are open from the start anyway.
    Worlds that are not ported keep the vanilla links. Returns notes."""
    from . import koopatlas, romfs, rules
    from .world import World
    root = romfs.normalize(str(romfs_root)) if romfs_root else None
    if root is None:
        return ["No ROMFS: the links between worlds were not checked."]
    tmpl = {wid: World(p) for wid, p in romfs.worlds(root)}
    by_world = {}
    for slot, p in ported:
        by_world.setdefault(p.world, []).append((slot, p))
    notes = []

    def owner(name):
        """The ported project whose map should hold this name (by its world digit), or None (vanilla world)."""
        if len(name) < 2 or not name[1].isdigit():
            return None
        cands = by_world.get(int(name[1]), [])
        if not cands:
            return None
        for slot, q in cands:                                    # the map whose template has it (W5J3: W5a)
            if name in tmpl[slot].point_ids or tmpl[slot].has_bone(name):
                return slot, q
        return cands[0]

    def paths_of(q):
        return {pid for pid, _w in rules.map_paths(q.point_rows(), q.route_rows())}

    for slot, a in ported:
        if not getattr(a, "link_next", False) or slot not in tmpl:
            continue
        t = tmpl[slot]
        tnames = set(t.point_ids)
        foreign = lambda n: n not in tnames and n[:1] == "W" and n[1:2] != str(t.number)
        drop = []
        for trow in t.point_rows:
            pid = trow[1]
            if pid not in a.nodes or t.position(pid) is None:
                continue
            for ncol, pcol in ((3, 4), (6, 7)):
                tp = rules.paths(trow[pcol] if len(trow) > pcol else "")
                if not any(foreign(e) for x in tp for e in (rules.route_ends(x) or ())):
                    continue
                walk_ends = {e for x in tp for e in (rules.route_ends(x) or ()) if foreign(e) and
                             any(not foreign(o) for o in rules.route_ends(x))}
                for path in tp:
                    ends = rules.route_ends(path) or ()
                    far = [e for e in ends if foreign(e)]
                    if not far:
                        continue
                    hit = owner(far[0])
                    if hit is None:
                        continue                                  # a vanilla world: it has the vanilla names
                    bslot, b = hit
                    tb = tmpl[bslot]
                    near = [e for e in ends if not foreign(e)]
                    if near:                                      # the walk out of A: its far end must be in B
                        e = far[0]
                        if e not in b.nodes:
                            pos = tb.position(e)
                            if pos is None:
                                drop.append(path)
                                continue
                            b.nodes[e] = {"kind": "link" if e[2:3] == "J" else "stop",
                                          "x": min(max(pos[0] / b.tile_size, 0.0), b.width - 0.01),
                                          "y": min(max(pos[2] / b.tile_size, 0.0), b.height - 0.01),
                                          "pos": list(pos), "camera": [0.0, 0.0, 0.0],
                                          "row": ["", e, "", "", "", "", "", "", ""], "junction": True,
                                          "junction_from": a.world}
                            notes.append("%s: junction %s added (World %d's way on ends there)." % (bslot, e, a.world))
                        continue
                    x, y = ends                                   # a path inside B
                    junc = [e for e in (x, y) if b.nodes.get(e, {}).get("junction")]
                    if junc and x in b.nodes and y in b.nodes:    # from a junction we added: a hidden road
                        if path not in paths_of(b):
                            b.routes.append({"id": "R%s%s" % (x, y), "type": "道", "kp": "Invisible", "hidden": True})
                            notes.append("%s: hidden road %s from the junction." % (bslot, path))
                        continue
                    if not (x in b.nodes and y in b.nodes and path in paths_of(b)):
                        drop.append(path)
                for n in rules.split(trow[ncol] if len(trow) > ncol else ""):
                    hit = owner(n) if foreign(n) else None
                    if hit is not None and n not in hit[1].nodes:
                        drop.append(n)
        add = []
        for bslot, b in ported:
            start = b.start_node()
            for jn, n in list(b.nodes.items()):
                if n.get("junction_from") != a.world or not start or jn == start:
                    continue
                if any(jn in (rules.route_ends(r["id"]) or ()) for r in b.routes):
                    continue
                b.routes.append({"id": "R%s%s" % (jn, start), "type": "道", "kp": "Invisible", "hidden": True})
                add.append("R%s%s" % (jn, start))
                notes.append("%s: hidden road R%s%s, so World %d's way on reaches the start." % (bslot, jn, start, a.world))
        a.link_add = sorted(set(add) | set(getattr(a, "link_add", []) or []))
        a.link_drop = sorted(set(drop))
        if a.link_drop:
            notes.append("%s: the way on leaves out %s (not in the next world's map)." % (slot, ", ".join(a.link_drop)))
    for slot, b in ported:
        if any(n.get("junction") for n in b.nodes.values()):
            koopatlas.fix_directions(b)
    return notes


PORT_SHARE = 0.97     # of the vanilla archive's unpacked size: a full port stays under the game's cache
TEX_SHARE = 0.93      # of the vanilla archive's texture bytes ...
TEX_FLOOR = 3_500_000  # ... but at least this: the ten budgets add up to 55.4 MB of the vanilla 58.6 MB
FIRST_PASS_TEXTURES = 32_000_000   # a full port's first pass: no texture limit of its own (rebalance_textures shares)
PORT_FLOOR = 12_000_000   # but at least this (W6a/W7/W8b are 8-9 MB). What must fit is the twelve together: under the
                          # vanilla 128.4 MB (134.2 MB crashed, 131.8 booted); port_all logs the total. With the hidden
                          # models' textures stubbed (2026-12-01) the full port came to about 100 MB.


# How the game places the worlds (F0241, 0x601A02F8): W3's GrandCentral bone is the origin, and each neighbour is moved
# so its connectW<k> bone meets the same bone of the world it hangs from: (parent, child, bone). W5b also has a
# connectW5b; W8b and W9b have none (the game puts a world's second map +20000 on X).
WORLD_LINKS = [("W3", "W9a", "connectW9"), ("W3", "W4", "connectW4"), ("W4", "W5a", "connectW5"),
               ("W5a", "W6a", "connectW6"), ("W6a", "W7", "connectW7"), ("W7", "W8a", "connectW8"),
               ("W3", "W2a", "connectW3"), ("W2a", "W1", "connectW2"), ("W5a", "W5b", "connectW5b")]
REGION_ORDER = ["W3", "W2a", "W1", "W4", "W5a", "W6a", "W7", "W8a", "W9a"]
REGION = 40000.0          # units between two worlds' regions (on Z; second maps sit +20000 on X)
SECOND_MAP = 20000.0


def world_places(romfs_root):
    return _world_places(str(romfs_root))


@__import__("functools").lru_cache(maxsize=4)
def _world_places(romfs_root):
    """{slot: {link bone: (x, y, z)}}: link bones that put every world of a full port in a region of its own, REGION
    apart on Z. The Newer maps start at their corner and are far larger than the vanilla worlds, so with the vanilla
    bones they lay over each other: one world's ground, clouds and actors showed inside another (2026-12-01). The parent
    side of each link keeps its vanilla bone; the child's is set so the game's own alignment lands it in its region."""
    from . import romfs
    from .world import World
    tmpl = {wid: World(p) for wid, p in romfs.worlds(romfs.normalize(str(romfs_root)))}
    gc = tmpl["W3"].position("GrandCentral")
    origin = {"W3": tuple(-c for c in gc)}
    for k, slot in enumerate(REGION_ORDER):
        origin[slot] = (origin["W3"][0], origin["W3"][1], origin["W3"][2] + REGION * k)
    origin["W5b"] = (origin["W5a"][0] + SECOND_MAP, origin["W5a"][1], origin["W5a"][2])
    places = {}
    for parent, child, bone in WORLD_LINKS:
        if parent in tmpl and child in tmpl and tmpl[parent].has_bone(bone) and tmpl[child].has_bone(bone):
            pv = tmpl[parent].position(bone)
            places.setdefault(child, {})[bone] = tuple(pv[i] + origin[parent][i] - origin[child][i] for i in range(3))
    return places


def export_one(kdxmap, romfs_root, mod_root, texture_limit=None, places=None):
    """Export a ported World Maker map into mod_root. Returns {unpacked, archive, export_errors, export_warnings}."""
    from . import export2d, romfs
    from .maker2d import WorldMaker
    from .tileset import TILE
    root = romfs.normalize(str(romfs_root))
    model_dir = romfs.model_dir(root)
    mk = WorldMaker()
    if not mk.open(str(kdxmap)):
        return {"export_errors": ["could not open %s" % kdxmap]}
    slot = mk.project.slot
    template = next(p for wid, p in romfs.worlds(root) if wid == slot)
    notes = []
    for attempt in range(4):
        try:
            # the twelve world archives share one cache the size of the vanilla ones: a ported world may not outgrow
            # the archive it replaces (all ten at 13 MB left no room for CS_W9b, and the game read a null file)
            limit = min(export2d.WORLD_SIZE_SAFE, max(PORT_FLOOR, int(export2d.unpacked_size(template) * PORT_SHARE)))
            # ... and the twelve worlds' textures share the GPU memory the game keeps for the vanilla ones (58.6 MB for
            # these ten): 69.9 MB of ported textures pushed the boot particle shaders past its end (F0343)
            tlimit = texture_limit or max(TEX_FLOOR, int(export2d.texture_bytes(template) * TEX_SHARE))
            pic = mk.picture_image()                     # baked at the picture's own resolution (no resampling)
            scale = pic.width() / float(mk.project.width * TILE) if pic is not None else 1.0
            # drop_decorations: the template's optional vanilla scenery (ocean, quicksand, Peach's castle walls...) is
            # drawn by the game even with its bones hidden, so it stood about in the Newer maps (2026-12-01)
            written, rep = export2d.export_world(mk.project, mk.render_image(with_nodes=False, moving=False, scale=scale), template,
                                                 Path(mod_root), model_dir, size_limit=limit, texture_limit=tlimit,
                                                 drop_decorations=True,
                                                 link_bones=(places if places is not None else world_places(romfs_root)).get(slot),
                                                 clear_models=["CS_%s_CloudBG" % slot])
            break
        except export2d.ExportError as e:
            fix = castle_side_fix(mk.project, str(e), attempt)
            castle = "W%dC0" % mk.project.world
            if not fix and mk.project.link_next and ("has no free direction" in str(e) or castle in str(e) or attempt == 3):
                mk.project.link_next = False             # every side of the castle has a road (W6a)
                fix = ("the castle has a road on every side, so the vanilla walk on to the next world was left out "
                       "(Castle leads on unticked); free one side of the castle in the World Maker to get it back")
            if not fix:
                return {"export_errors": [str(e)], "export_notes": notes}
            notes.append(fix)
            mk.project.save(str(kdxmap))
    else:
        return {"export_errors": ["the castle's way on to the next world found no free side"], "export_notes": notes}
    return {"unpacked": rep.unpacked_size, "archive": str(written[0]), "export_errors": list(rep.errors),
            "export_warnings": list(rep.warnings), "export_summary": list(rep.summary), "export_notes": notes}


def castle_side_fix(p, message, attempt):
    """When the vanilla walk on to the next world (copied next to the castle on export) leaves the castle the same
    way as one of the map's roads, give that road a bend to another side. Returns a note, or None."""
    import re
    from . import rules
    m = re.search(r"Routes (R\w{8}) and (R\w{8}) leave (W\w{3}) in the same direction \((\w+)\)", message)
    if not m:
        return None
    mine = [r for r in p.routes if r["id"] in (m.group(1), m.group(2))]
    castle, way = m.group(3), m.group(4)
    if not mine or castle not in p.nodes:
        return None
    r = mine[0]
    a, b = rules.route_ends(r["id"])
    other = b if a == castle else a
    sides = [(0, -1), (0, 1)] if way in ("east", "west") else [(1, 0), (-1, 0)]
    dx, dy = sides[attempt % 2]
    c, o = p.nodes[castle], p.nodes[other]
    k = p.add_node("bend", c["x"] + dx * 0.9 + (o["x"] - c["x"]) * 0.1, c["y"] + dy * 0.9 + (o["y"] - c["y"]) * 0.1)
    extra = {x: r[x] for x in ("kp", "hidden") if x in r}
    p.routes = [x for x in p.routes if x["id"] != r["id"]]
    made = [p.add_route(castle, k, r["type"]), p.add_route(k, other, r["type"])] if a == castle else         [p.add_route(other, k, r["type"]), p.add_route(k, castle, r["type"])]
    for x in p.routes:
        if x["id"] in made:
            x.update(extra)
    return "%s: road %s got a bend (%s) so the walk on to the next world keeps the %s side." % (castle, r["id"], k, way)
