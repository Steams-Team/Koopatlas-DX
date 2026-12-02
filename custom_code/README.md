# Koopatlas DX world-map code

The game code behind Koopatlas DX's world-map features, as source you can build, read and reuse. It is the
world-map part of the nsmbud-reverse framework (a [sweet-dx](https://github.com/jabonchan/sweet-dx) mod for
*New Super Mario Bros. U Deluxe* v1.0.0 on Switch), plus the code used by the NSMBW and Newer ports. Sprites,
power-ups, player models and the rest of the framework are not here.

No game files are included. You need your own `main` NSO from the game's exefs, v1.0.0
(build id `AEE6DCCC06D9C05B42061E2019123A61`).

## What each part does

Every hook calls the game's own code unless a map asks for something with a hidden point (a point with no road to it).
Koopatlas DX writes those points when you export. Vanilla maps behave as before.

| File | Hidden point | What it does |
| --- | --- | --- |
| `code/framework/worldmap.cpp` | `Fy00` / `Fy01` / `Fy02` | Reads the parsed maps and logs one line per map at boot. It picks each map's style: nsmbu (none or `Fy00`), wii (`Fy01`) or newer (`Fy02`). |
| `code/framework/map_guards.cpp` | (none) | Guards against world-map null reads that crash the game (path step `main+0x1D8500`, walk stop, walk end, level entry). They only act where the game would crash, on every style. |
| `code/framework/map_pipes.cpp` | `Fw<hh>` on `Fy02` maps | Newer-style pipes: walking onto a pipe point takes Mario to the point with the same name on another map, with the pipe animation. |
| `code/framework/map_music.cpp` | `Fm01`-`Fm09`, `Fn<nn>` | The map plays another world's map music, or a custom song `CUSTOM_BGM_<nn>` added to Sound.bfsar. |
| `code/framework/map_speed.cpp` + `map_speed_asm.s` | `Fv<d1><d2>` | Gives a path its own walking speed (Koopatlas's path speed). |
| `code/framework/course_slots.cpp` | `Fq<hh>`, `Fr<hh>` | Allows more levels per world than the save tracks. A marked course borrows an unused course's clear and star-coin entry, so its exits open paths. |
| `code/nsmbw/nsmbw_w1.cpp` | `Fy01` maps only | Fixes for the NSMBW World 1 port. The map enemy is World 2's Goomba, and refused walks are logged. |
| `code/framework/log.cpp` | | Log output (Ryujinx log / debug channel). |

The other folders:
- `hooks/` holds the sweet-dx patches: addresses are RVAs, `VA - 0x60000000`.
- `symbols/` holds the game addresses the code calls.
- `include/` holds the headers.

The comments name the evidence for each address as ledger numbers (`F0274` and so on). These refer to the findings
ledger in nsmbud-reverse.

## Build

You need:
- [sweet-dx](https://github.com/jabonchan/sweet-dx)
- clang/clang++ (LLVM)
- `arm-none-eabi-ld` (Arm GNU Toolchain or devkitARM)
- `c++filt`
- Python 3

```
py -3 build.py --nso C:\path\to\main --sweetdx C:\path\to\sweetdx-x86_64-windows.exe
```

On Linux, use `python3 build.py --nso ... --sweetdx ...`. You can also put the NSO at `source/nso/main` (git ignores
it) and sweet-dx on PATH or in `$SWEETDX`; the flags are then optional.

The output lands in `build/out-<time>/atmosphere/`:
- `contents/0100EA80032EA000/exefs/subsdk0`
- `exefs_patches/0100EA80032EA000/AEE6DCCC06D9C05B42061E2019123A61.ips`

Copy that `atmosphere` folder to your SD card or emulator mod folder.

This build is a `subsdk0`, like the full framework and other code mods. Install only one of them. The full
nsmbud-reverse framework already contains all of this code.

Note that sweet-dx does not report a game function that has no address in `symbols/`. The build succeeds, but the
code crashes when it reaches that call. When you add code that calls the game, add its address to a `.sym` file.

## Credits and license

- Code and reverse engineering: Steam's SMBDX Development Team (nsmbud-reverse).
- Most headers under `include/` (`nintendo/`, `core/`, `util/`, `audio/sound.h`, `level/level.h`) are adapted from
  RicBent's [codedx](https://github.com/RicBent/codedx), licensed under GPL-3.0 (`LICENSE-codedx.txt`). Keep that
  license with them when you redistribute.
- Built with jabonchan's [sweet-dx](https://github.com/jabonchan/sweet-dx).
