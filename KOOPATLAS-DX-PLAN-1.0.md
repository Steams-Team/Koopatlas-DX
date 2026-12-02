# Koopatlas DX — next update plan (1.0)

Source: the requests and the 13 reference clips reviewed on 2026-11-20 (the clips are not in the repository).

## What the clips show

- **Clips 1-12 (Wii U, NSMBW World 1 in 3D)** show what has to happen after a course is cleared:
  - The flag and "Course Clear!" play, then an iris transition goes back to the map.
  - The cleared level disc turns from red to blue.
  - The way on is revealed as a trail of dots growing along the path, and new level discs pop up.
  - World events play:
    - a wooden bridge drops in over the river;
    - the tower takes a white flag once its boss is beaten;
    - the castle door opens.
  - The camera pans to whatever was unlocked, then comes back to Mario.
- **Mario moves in different ways**:
  - he walks;
  - he climbs the wooden steps down into the pit;
  - he crosses bridges;
  - he goes into the tower and the castle;
  - he rides the cannon.
- **Clip 13 (Custom World Maps, NSMBU)** shows Koopatlas-style 2D maps for every theme: grass, desert, jungle, snow, cliffs, sky, lava and Bowser's castle. They have:
  - layered tiles and animated decorations (doodads) such as ships, trees and clouds;
  - small islands joined by paths;
  - iris zoom transitions between maps.

## What the game already gives us (checked in the romfs and nsmbud-reverse)

- **Route types are the "actions"**: column 1 of every `routeWn.csv`, across all 12 worlds (number of segments in brackets):
  - roads and ground: 道 road (351), 石 stone (216), 坂 slope (136), 砂 sand (75), 雪 snow (45);
  - jumping and bridges: ジャンプ jump (207), 木 wood bridge (163), 石橋 stone bridge (7);
  - clouds and ice: 雲 cloud (115), 氷坂 ice slope (79), 氷 ice (27);
  - climbing: はしご ladder (5), はしご右 ladder right (1), はしご岩 rock ladder (4), はしご岩右/左 rock ladder right/left (2 each), ツタ vine (3).

  The second column is always empty: we still have to find out whether the game reads it (a free "properties" slot).
- **Point flags are the point actions** (column 2 of `pointWn.csv`, 77 different ones):
  - pipes: `dokan`, `dokan2`, `dokanW8`;
  - travel: `balloon1/2`, `bubble1/2`, `boarding`, `station`, `coaster`, `water`;
  - links to other maps: `link1-3`;
  - rainbows: `RainbowA-D`;
  - walking and the camera: `stop`, `nonstop`, `onestop`, `merge`, `restart`, `focus`, `fix`, `fixX`, `fixY`, `noUI`;
  - switches: `switchA/B`;
  - cutscenes: `W7Demo`, `W5bDemo`, `shadowDemo`, `shadowRoute`;
  - map enemies: `W2Enemy…`, `W1PakkunA`, `Chorobon…`, `KoopaJr…`.
- **Already reversed** (`nsmbud-reverse/reverse-engineering/FindingsG`):
  - point records and their neighbours, walking, and opening paths;
  - path hide/reveal (`MaskRouteAnimation`);
  - route-named animations (`initRouteAnimCore_` starts the skeletal, colour and tex-SRT anims named after a route);
  - the course clear-slot table (123 entries, 14 per world);
  - map enemies;
  - 120 event sequences (`event_sequences.csv`, steps not named yet).
- **Already in Koopatlas DX**:
  - DAE, OBJ and FBX import, and DAE and OBJ export;
  - a 3D view with point dragging, undo and a texture/material model editor;
  - the World Maker (2D) and the model writer;
  - hidden paths.

  Missing: FBX export, move/rotate/scale gizmos, and in-place replacement of a world's own shapes.

## Phases (each ends with an in-game test)

### Phase 1 — Polished UI and model tools (app only, no RE)
**Done in 0.9.7:**
- theme (dark/light), toolbar with icons, Panels menu with the Log, remembered layout, status bar with the world size meter;
- move/turn/scale gizmo (W/E/R, X for local axes, snapping, Ctrl to invert);
- FBX export of worlds, models and single shapes (checked in Blender 5.1);
- Replace shape from DAE/FBX/OBJ;
- the size verdict in exports;
- the 2D ground stored in BC1.

**Still open in phase 1:**
- a single Outliner for every editor;
- multi-select, mirror and duplicate in the world models editor;
- replacing a shape while keeping its game material and route mask (it is an added object for now);
- a start page with recent projects;
- texture export in every BNTX format.

- A single main window with dockable panels:
  - Outliner (world → models → shapes / points / routes / objects);
  - Properties (every field of the selection);
  - Asset browser (game worlds, Wii, your models);
  - a log.
- A dark/light theme, icons, a toolbar, a status bar, remembered layouts, and a start page with recent projects.
- 3D tools:
  - move / rotate / scale gizmos with W/E/R keys;
  - local/world space, snapping (grid, angle, to the ground), and typed values;
  - duplicate, mirror, frame selection and multi-select;
  - all with undo.
- Model I/O like Yaz0loom-DX / Switch Toolbox:
  - export any world shape, model or the whole world as DAE or FBX (an FBX writer is new), with textures;
  - replace a shape or model from DAE/FBX/OBJ, keeping its material and the route mask;
  - re-export to the world archive;
  - texture export and replace (from Yaz0loom-DX's BNTX code where it fits).
- The archive size meter: unpacked size vs the limit (about 13.6 MB, see the Yoshi's Island crash), shown live.

### Phase 2 — Routes and actions
**Done in 0.9.8:**
- RE of the route action (23 names → player AnimType; walk/slide/climb/jump rules; column 2 unread);
- point-flag enums;
- every route drawn by its action in all four views, with icons, arrows and problem marks;
- action palette, Action brush, right-click menus, route picking in 3D;
- walk test per action.

**Done in 0.9.9:**
- RE of pipes, cannons and links (F0317-F0321): warp-pipe network, island pipe → `Fs01`, cannon `W<n>S0` → first path its exit opens, `link1-5` between a/b maps;
- Point action bar (warp pipe, island pipe, cannon, link, map Yoshi, lift), badges and warp/cannon arcs in 2D and 3D, checks.

**Done in 0.9.10:**
- RE: climbs need vertical routes (calcConnect_ slots, z counts); climbs onto map-enemy points become the ambush; NetWalk = Walk + animation;
- climb checks + Make vertical; plain-language flags (flaghelp) and points (pointhelp); flags dialog with search;
- point panel sections + Unlock next point; maker Connect / + Level plots; curve left/right / straighten.

**Done in 0.9.11:**
- RE: the stick gives only compass directions (getDirFromKeyMask_), so climbs must run between pass-through points; Deluxe flag readers checked (1Up/Shuffle/Slot, merge, egg, water spouts, board1, restart);
- main window: + Level / + Stop / + Point / + Bend with preview, Connect + auto-unlock, ground/point/route menus, Insert point, Delete; export rebuilds the map-point model (engine `marker`);
- Fix climb, move arrows (X/Y/Z), unlock cards.

**Features in the Koopatlas reference video** (Custom World Maps, NSMBU Wii U mod), for phases 3-5:
- iris-wipe (circle) transition on map changes, centred on Mario;
- a hub map of pipes, one per world (pipes between maps);
- pipes and cave holes inside one map that teleport Mario to another pipe or hole (tunnels);
- bridges between islands, ladders, beanstalks and vines into the clouds, block bridges over lava;
- decorations and animated scenery: palm trees, Toad houses, switch palace, airships, castles, towers, ghost houses, Bill Blasters, waterfalls, lava, drifting clouds, Boos;
- painted 2D maps with level dots, path dots and the level-name banner.

Native vs framework: pipes inside one map can be built natively as a tunnel trick, with points below the ground and a vertical drop and rise under the pipe models. Map-to-map pipes, the hub and the iris wipe need framework code (phase 5).

**Next in phase 2:**
- drawing routes as curves (several bends at once);
- framework actions (swim, crawl, speed) through hooks on `ReadAction_` and `setAction_`, as a generic world-map feature.

- **RE**:
  - Find where `CourseSelectPlayer` turns the route type string into a movement (the animation, speed and sound per type).
  - Find whether the empty second column is read.
  - Find how pipes (`dokan` pairs, `dokanW8`), cannons and `link` points move Mario between points and maps.
- **Editor**:
  - each segment gets an action dropdown (the 17 vanilla types), with a preview of Mario's animation;
  - point actions: pipe / pipe warp within the map, world warp (`link`), cannon, balloon/bubble ride, stop, focus and camera fix;
  - routes are drawn as splines with handles, insert/delete bends, auto-K naming, and the direction-slot check live.
- **New actions** (swim, crawl, tunnel, run, fall, pipe cannon, custom properties) need framework code in `nsmbud-reverse/source`, as generic world-map features. (The NSMBW-port code stays in its overlay.)

### Phase 3 — Animations and world events
- **RE**:
  - name the event sequence steps;
  - work out what each world event does:
    - the bridge drop;
    - the tower flag and break;
    - the castle door;
    - the camera pan to new unlocks;
    - the `switchA/B` sets;
    - Demo points.
- **Editor**:
  - play the world's own skeletal, colour and tex-SRT anims;
  - attach an animation to a scenery object;
  - a keyframe editor (position/rotation/scale, colour, UV scroll) to make new animations;
  - export to FSKA/FMAA in the world archive;
  - route-named animations, so an event plays when a path opens (as the game's bridge does).

**Done in 0.10.0 (phase 3, part 1):**
- RE: path appear animations = model + skeletal anim named like the unlock path (root bone r<name>), with _fts/_fcl extras; Synchro ambient; event anims; appear columns unused in vanilla (F0326);
- Events and animations panel (path/ambient/event animations, who opens each, issues), ▶ preview of one model's animation in 3D, 🎬 on unlock cards;
- copy a vanilla appear animation onto another path (engine `routecopy`), undoable, added on export.

**Done in 0.10.1:** landing stops after climbs; new appear animations from the ground model's shapes with presets (rise / drop / pop / grow, engine `routemake`); the mask route animation is the road material `mt<path>a`.

**Done in 0.10.2:** preview of pending (new/copied) appear animations, built in a temp copy and drawn from it; appear animations for objects added from DAE/FBX (their parts kept apart, model edits applied first); keyframe editor (move/turn/scale timeline, linear/smooth, preview in 3D; engine routemake rotate + cubic curves); RE F0328-F0331: W6 traps (trapA/B blocking + trap anim), switchA/B state and the ? switch event, W8a dark-cloud actor and demos, the route-open camera (midpoint of the path's ends).

**Done in 0.10.3 (fixes from the in-game test):** roads through the ground (check, red in 3D, Follow the ground bends; inserted points and landing stops on the ground); checks see the bones the export builds (no false path-bone errors); choose a level for a new level point (copied to Course/ on export).

**Next in phase 3:** in-game test of 0.10.0-0.10.2 (copies, new and custom appear animations, added objects); new mask roads (mt<path>a) for new paths; colour and UV-scroll keys (FMAA _fcl/_fts) in the keyframe editor; attach an animation to any scenery object (ambient loops); confirm statically or in game that W6's ? switch event (0x5B) runs the trap toggle; framework hooks if custom worlds need W6-style traps elsewhere.

**Rendering (separate task):** adopt Yaz0loom-DX's Maxwell shader translator (`dvdx/shader`, Ryujinx-derived, MIT) so the 3D view draws worlds with the game's own shaders.

### Phase 4 — Secret exits and unique paths
- **RE**:
  - `IsCourseUraClear`, and the clear-slot entries a course needs for a secret goal;
  - how the secret path's look differs.
- **Editor**:
  - per level, "normal exit opens …" and "secret exit opens …" pickers (point table columns 3/4 and 6/7);
  - a distinct path style for secret routes;
  - a check that every secret goal has a slot.

**Done in 0.11.0 (phase 4, part 1):** RE F0332: the clear-slot mapper (CourseSlot_getIndex) transliterated, so the 123 normal and 82 secret slots per world are known; checks for levels and secret exits the save can't record (W106 in World 1); + Level picks tracked numbers; point panel shows save tracking; roads only a secret exit opens drawn pink.

**Next in phase 4:** the 2D map's secret-road style; in-game test. (Goal poles: done in 0.12.0. Slots for untracked levels: the framework slot hook, 0.16.0.)

**Done in 0.12.0:** level goal poles read (Goal Pole 31 / 503 / 630 / 631, nybble 5 = secret; F0333) with checks for secret exits that can't be found and secret goals with nothing to open; Open the level in Yaz0moto (working copy, exported into the mod); stick directions per point (compass dialog, bends make a road leave a chosen way), Branch to another point with free directions, 3D compass; camera X/Y/Z arrows (lifted when the camera is on the point).

### Phase 5 — The 2D World Maker, Koopatlas-style
- **Layers**: tiles, doodads (animated: scroll, sway, bob, rotate, frames), paths and nodes.
- **Node types**: level, stop, Toad house, pipe, warp, map link.
- **Unlock criteria**: an expression per path, as in Koopatlas, e.g. "1-2 secret OR 1-3".
- **World properties**: music, fog, camera bounds, sky.
- Several maps per world, and iris transitions between them.
- It exports through the same model writer, as a flat 3D world with a top-down camera (MarioOffset).

**Done in 0.12.0 (phase 5, part 1):** Koopatlas-style unlock expressions ('1-2 secret OR 1-3') in the main editor and the World Maker; AND refused (no native equivalent).

**Next in phase 5:** animated doodads (scroll, sway, bob, rotate; through the world's Synchro model and its 400-frame loop, which the game plays by name); world properties (music = phase 6, fog/sky/camera bounds need RE); several maps per world and iris transitions (framework).

**Phase 5 look (from the Custom World Maps video, 24 frames studied):** painted islands standing on textured cliffs, often 2-3 tiers; sand rims around grass; thick orange roads with round level nodes; lots of decorations (palms, round trees, giant mushrooms, houses, pyramid, castles, airships, fences, barrels); water, waterfalls, clouds and space backgrounds; ships and clouds drifting.

**Done in 0.13.0 (phase 5, part 2):** Picture ground (your own drawn map; fit the map to it); animated images (PNG, GIF frames, PNG strips; bob, sway, spin, drift, pulse; live in the editor; baked as their first frame on export); Islands tool (tiers 1-3, themed cliff walls, the painted map on the tops, points on the plateaus; exported as two extra shapes sharing the map texture); RE F0334 (how worlds animate: CS_W<n>_fts, decoration model names, suffix classification).

**Done in 0.14.0 (phase 5, part 3):**
- Moving images in game, through `CS_W<n>_Synchro`: every world builds it and loops the bone animation of that name (F0335). This replaces the CS_W<n>_fts plan, whose binding was unconfirmed.
- Engine command `synchro`: one quad per GIF frame with stepped scale keys; bob/sway/spin/drift/pulse as Hermite bone keys; one shared loop.
- Picture over the tiles; islands from the picture's transparency; corner handles to resize images.

**Done in 0.14.1:**
- The World Maker's Paths toolbar row; the main toolbar's point buttons drive the World Maker.
- The Route tool draws whole paths: bends, Follow the road (traced over the picture, kdx/roadtrace.py), branching off a road, Enter / right-click / double-click / Shift-click / Backspace / Esc, one undo step.
- Add needed points (start, castle, W1S0, enemy-flag points).

**Done in 0.14.2:**
- Straight paths by default.
- Right-click menus to add points.
- Alt / arrow fine moves.
- The toolbar action applies to the selected path.
- Point / path properties and checks in the main window's right docks.
- Needed points labelled and highlighted.
- Side column in tabs; the editor's docks hidden in the maker.

**Next in phase 5:** an in-game test of the moving images. Rounded outlines, drop shadows and theme presets are done in 0.16.0; several maps per world and iris transitions still need framework code (Newer port report).

**Done in 0.15.0 (Koopatlas import):**
- `kdx/koopatlas.py`: `.kpmap` -> World Maker map. Layers become the picture, moving doodads keyframed images, nodes points, paths routes with actions, plus unlocks and music.
- The world-select map and three Newer worlds check clean.
- Not yet done: Koopatlas map changes (`mapChange` nodes) as links between imported worlds; associate layers appearing only when their path opens (they are drawn as opened); slope tile objects.

**Done in 0.15.1:**
- Tiles from the mod's game files (`.kpbin` sectors + `Maps/Texture` GX textures, LZ11).
- Stand-in ground without them.
- Path art from associate layers, fading in on opening (route material + fade mask); Reveal preview; "Appears when" on images.
- Map-change nodes named after their destination.
- Right-click "Change to" / "Mark as".
- Done in 0.16.0: the framework slot hook, the sweeping reveal, and moving associate doodads (they appear with their path in the editor; in game they move from the start).

### Phase 6 — World map music
**Done in 0.15.0:**
- RE F0336: map music = SEQ_BGM_MAP track mask per world.
- Framework hook `map_music.cpp` / `map_music.hks` (0x6080D540): a hidden point Fm01-Fm09 picks a world's part.
- World Maker Music field.
- Done in 0.16.0: custom songs as map music (hidden point Fn<nn>, BgmSceneLabels[8], F0339) and a Music field for vanilla worlds in the main editor.

- **RE**: how the map picks its BGM, per world and variant.
- **Framework**: a hook so a world can name a sound, including nsmbudx-music's `CUSTOM_BGM_nn`.
- **Koopatlas DX**: a "Music" field per world, with a preview through nsmbudx-music's renderer.

### Phase 7 — Newer, complete (requested 2026-11-23)
- Framework slot hook: every world keeps clears for all its levels (not 5 in World 1), generalising the `patches/nsmbw-w1` course-slot hook.
- Every Koopatlas path type Newer uses: walk / sand / snow / water, jump, ladders, swim, fall, run, pipe, door, launch star, invisible (tunnels and hidden roads).
- A full port of Newer's worlds that works on Deluxe, and a list of the custom code each part needs.
- Finish every "Next" item still open in phases 1-6.

**Done in 0.16.0 (phase 7):**
- Framework slot hook `code/framework/course_slots.cpp` (`0x6040E5B0`): hidden points `Fq<course>` / `Fr<course>`.
  - Borrows, in order: the world's unused tracked courses, then courses whose exit opens nothing, then other worlds' unused entries.
  - Never Toad houses, never enemy courses unless allowed.
  - Mirrored in `kdx.rules` (`slot_plan`, `global_slot_plan`): checks, Change to, Map > More levels per world.
  - The NSMBW port uses it; the one-off `NsmbwW1_courseSlot` is gone.
  - RE F0337.
- All 20 Koopatlas path animations mapped onto Deluxe route actions:
  - water/swim become 水;
  - fall/launch star/TJumped become jump;
  - pipe/door/cave/invisible become hidden roads.
  - Route tooltips and the walk test show the Newer kind. RE F0338: no native swim/hide/in-map pipe.
- Newer's LevelInfo.bin: level kinds (tower, castle, ghost house, airship, houses, shops, switch palaces), names, and stand-in Deluxe courses for Newer's Wii levels.
- Port of Newer: `kdx/newerport.py` and World Maker > Port Newer….
  - 12 worlds in the 12 archives; Fullmap and MountainBackside are split per world.
  - The slot hook is planned for all of them.
  - 10 export under 13.6 MB; W9a/W9b need a ground donor (engine).
  - The Newer port report (kept with the work in progress, not in the repository) lists what needs custom code; that code is now in `custom_code/`.
  - Crash fix after the first in-game test: the engine keeps the template's other models and animations, bones hidden (`keep_extras`; actors bind them by name), and `newerport.link_worlds` adds the junctions a castle opens in the next ported world. Second in-game crash (shader setup, main `0x60886B90`): written archives now keep the Yaz0 unpack alignment 0x2000 (`archive.yaz0_alignment`). RE F0340.
- Sweeping path reveal (mask v along the path), its editor preview, and moving associate doodads tied to their path in the editor.
- Map music from custom songs (`Fn<nn>` → `CUSTOM_BGM_<nn>` through `BgmSceneLabels[8]`, F0339), a song list read from the mod's Sound.bfsar, and a Music field for vanilla worlds in the main editor.
- Phase 5 look:
  - rounded island corners (in game too) with shadows;
  - theme presets (cliffs, sea, road colours);
  - painted roads.
- Still open (needs code, see the report):
  - several maps per world with iris transitions, and map-change links;
  - extra archives for the six Newer worlds left out;
  - hiding Mario on pipe/door paths, swim/launch-star animations;
  - one-way paths;
  - star-coin and AND unlocks.
- Not tested in game yet (user tests): the slot hook, custom map songs, sweep reveal, the Newer port mod.

### Phase 8 — All worlds together (2D and 3D)
- See every world rendered, connected as in the game.
- Move and turn worlds and change how they connect, for new Wii U-style layouts and the paths between worlds.
- A Wii-style world system: world pipes and world teleports (NSMBW / Newer style).

### Phase 9 — In-game preview
- A Koopatlas DX character model stands in for the player. Walk the world you made: paths, path types and how the player moves on them.
- Preview path reveals and secret paths after "beating" levels.
- The camera is placed exactly as the game places it.

### Phase 10 — Custom animations and events in 3D mode
- Easy custom animations and events for models in the editor.
- Easy world Synchro animations (`CS_W<n>_Synchro`).

## Order and how the work splits
- Phase 1 is app-only and can start now.
- The RE parts of phases 2, 3, 4 and 6 are independent of each other. They need IDA (`Reverse/main.idb`), REA and Lean REA, and could run as separate sessions.
- Phases 2-5's editor work follows its RE.
- Still open from before: Yoshi's Island test mod 14 (13.5 MB) is on the SD and hasn't been played.
