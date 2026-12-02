"""Build Koopatlas DX's world-map code (subsdk0 + IPS) with sweet-dx.

    py -3 build.py --nso C:\\path\\to\\main [--sweetdx PATH] [--out DIR]

Copies source/ into build/source, puts your game's main NSO (New Super Mario Bros. U Deluxe v1.0.0, build id
AEE6DCCC06D9C05B42061E2019123A61) at build/source/nso/main and runs sweet-dx. Without --nso it uses source/nso/main if
you put it there (git ignores it). The output is the usual sweet-dx tree:
atmosphere/contents/0100EA80032EA000/exefs/subsdk0 and atmosphere/exefs_patches/.../*.ips.
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source"


def find_sweetdx(given):
    names = ["sweetdx", "sweetdx-x86_64-windows.exe", "sweetdx.exe", "sweetdx-x86_64-linux"]
    cands = [Path(given)] if given else []
    if os.environ.get("SWEETDX"):
        cands.append(Path(os.environ["SWEETDX"]))
    cands += [d / n for d in (HERE, HERE.parent) for n in names]
    for c in cands:
        if c.is_file():
            return c
    for n in names:
        p = shutil.which(n)
        if p:
            return Path(p)
    sys.exit("sweet-dx not found: pass --sweetdx PATH (https://github.com/jabonchan/sweet-dx)")


def toolchain_env():
    """sweet-dx wants clang, clang++, arm-none-eabi-ld and c++filt on PATH; add the usual Windows install folders."""
    dirs = [r"C:\Program Files\LLVM\bin"]
    dirs += sorted(glob.glob(r"C:\Program Files (x86)\Arm GNU Toolchain arm-none-eabi\*\bin"))
    dirs += [r"C:\devkitPro\devkitARM\bin", r"C:\devkitPro\msys2\usr\bin"]
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([d for d in dirs if os.path.isdir(d)] + [env.get("PATH", "")])
    return env


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--nso", help="the game's v1.0.0 main NSO (default: source/nso/main)")
    ap.add_argument("--sweetdx")
    ap.add_argument("--out", help="output folder (must not exist); default build/out-<time>")
    a = ap.parse_args()
    nso = Path(a.nso) if a.nso else SOURCE / "nso" / "main"
    if not nso.is_file():
        sys.exit("The game's main NSO is missing: pass --nso PATH (New Super Mario Bros. U Deluxe v1.0.0 exefs/main).")
    sweetdx = find_sweetdx(a.sweetdx)
    build = HERE / "build"
    src = build / "source"
    if src.exists():
        shutil.rmtree(src)
    shutil.copytree(SOURCE, src, ignore=shutil.ignore_patterns("nso"))
    (src / "nso").mkdir()
    shutil.copy2(nso, src / "nso" / "main")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(a.out) if a.out else build / ("out-" + stamp)
    log = build / ("build-%s.log" % stamp)
    r = subprocess.run([str(sweetdx), "--source=" + str(src), "--output=" + str(out), "--log-file=" + str(log)],
                       env=toolchain_env())
    if r.returncode != 0 or not out.exists():
        sys.exit("sweet-dx failed (exit %d); see %s" % (r.returncode, log))
    print("built", out)
    for f in sorted(out.rglob("*")):
        if f.is_file():
            print("  %s  %d bytes" % (f.relative_to(out), f.stat().st_size))


if __name__ == "__main__":
    main()
