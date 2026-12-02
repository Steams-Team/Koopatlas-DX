# Koopatlas DX

A world-map editor for *New Super Mario Bros. U Deluxe* (Switch, v1.0.0). It opens the game's world maps
(`romfs/Model/CS_W*.Nin_NX_NVN.szs`) in two views. The **2D map** is seen from above, like Treeki's Koopatlas for
NSMBW. The **3D view** is the game's own world. Changes are exported into a LayeredFS mod folder, and the game files
you opened are never modified.

Version 0.17.0. Changes in each release are in [CHANGELOG.md](CHANGELOG.md).

## What it does
**Edit the game's worlds**
- Edit points, routes and route types, unlock flags and camera offsets.
- Add levels and points anywhere.
- Use every path action the game has: climbs, pipes, cannons, jumps and links.
- Add secret exits.
- Make events and animations that make anything appear when a path opens.

**Build your own worlds**
- The **World Maker** draws Koopatlas-style 2D worlds from your own art or tilesets, with animated and keyframed
  images.
- 3D worlds can be built from the game's shapes or from your own models (FBX, DAE, OBJ).

**Edit the 3D world** (**World models** tab)
- **Shapes:** the game's own shapes.
- **Added objects:** imported models.
- **Textures**
- **Terrain:** a builder that sweeps a cliff along a curve, with the game's own cliff and grass-edge styles, hills,
  ramps, paths and baked shadows.

**Port worlds**
- NSMBW worlds and Newer / Koopatlas worlds come with their paths, pipes between maps, music and more than the usual
  number of levels per world.
- Some of this needs the world-map code in [custom_code/](custom_code/README.md).

**See it as the game draws it**
- *View > Shading > Game shaders* uses the world's own shader programs. See
  [docs/GAME-SHADERS.md](docs/GAME-SHADERS.md).
- Preview animations, and ride along a path.

**Export**
- Writes to `atmosphere/contents/0100EA80032EA000/romfs/Model/`.
- Files are read back and checked after writing.
- Worlds are kept under the game's 13.65 MB limit.
- A **Checks** panel lists problems before you export.

## Install and run
1. Install Python 3.10 or newer.
2. Windows: double-click `launch_koopatlasdx.bat`. Any system: `python -m pip install -r requirements.txt`, then
   `python koopatlasdx.py`.
3. On first start, pick your dump's `romfs` folder (its parent or its `Model` folder also work).
4. The **Worlds** panel lists every world by name. Double-click one to open it.

Exporting needs the .NET 8 runtime ([download](https://dotnet.microsoft.com/download/dotnet/8.0)), which runs the model
writer. Game shaders need OpenGL 4.5; the rest of the 3D view needs OpenGL 3.3.

## Build a stand-alone app
- **Windows:** `BUILD_WINDOWS_EXE.bat`. It makes `dist\KoopatlasDX\KoopatlasDX.exe`.
- **Linux:** `./BUILD_LINUX.sh`. It makes `dist/KoopatlasDX/KoopatlasDX` and lists any system libraries the window
  still needs.

Both build from `KoopatlasDX.spec`, which bundles the model writer and the terrain styles. Keep the whole
`dist/KoopatlasDX` folder together. PyInstaller's scratch copy in `build/` does not run: it fails with "Failed to load
Python DLL". The scripts delete it.

## World-map code (custom_code)
Some world-map features need game code. That code is in [custom_code/](custom_code/README.md) as
[sweet-dx](https://github.com/jabonchan/sweet-dx) source:
- map styles (Fy01 Wii, Fy02 Newer) and Newer pipes between maps
- map music
- path speed
- more levels per world
- crash guards for custom maps
- the NSMBW World 1 fixes

Build it with your own game NSO. No game files are in this repository.

## Plans
- [KOOPATLAS-DX-PLAN.md](KOOPATLAS-DX-PLAN.md): how the world files work, and the original plan (3D and 2D methods).
- [KOOPATLAS-DX-ROADMAP.md](KOOPATLAS-DX-ROADMAP.md): the road to a full editor (paths, cameras, previews, 2D worlds).
- [KOOPATLAS-DX-PLAN-1.0.md](KOOPATLAS-DX-PLAN-1.0.md): the plan for 1.0, by phase. The changelog's phase numbers refer
  to it.

## Status
**Tested automatically** on the game's real files:
- offset tables write back byte for byte, and exports reopen with the edits
- model import and the NSMBW port
- texture encoding
- the terrain builder
- the World Maker and World models interfaces

**Please test on a backup.** Some things have not all been checked in game yet:
- camera offset edits
- the terrain's baked shadows and style blends
- some flag meanings

Each release's notes in the changelog say what was tested in game.

## Tests
```
python tests/test_core.py <folder with CS_*.szs, *OffsetData*.bin and CommonMsg_USen files>
python tests/test_gui.py <same folder>        (Linux without a display: xvfb-run -a python3 tests/test_gui.py ...)
python tests/test_models.py [<romfs> [<NSMBW folder>]]
python tests/test_export.py <romfs>           (needs the .NET runtime; skipped otherwise)
python tests/test_textures.py <romfs>
python tests/test_terrain.py [<romfs>]
python tests/test_render.py <romfs>           (real OpenGL: textures, animations, ride along, game shaders)
```
Game files are not included. Checks that need a romfs are skipped without one.

## Credits
- Named after Treeki's Koopatlas for NSMBW.
- BFRES writing: KillzXGaming's BfresLibrary (MIT).
- Game shaders: the Yaz0loom-DX Maxwell translator, built on Ryujinx / Ryubing (MIT; `kdx/shader/LICENSE-Ryujinx.txt`).
- World-map code: nsmbud-reverse, with headers from RicBent's codedx (GPL-3.0; `custom_code/LICENSE-codedx.txt`).
