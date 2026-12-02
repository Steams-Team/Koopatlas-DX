# -*- mode: python ; coding: utf-8 -*-
# The one build recipe for Windows and Linux: BUILD_WINDOWS_EXE.bat and BUILD_LINUX.sh both run
#   python -m PyInstaller --noconfirm --clean KoopatlasDX.spec
# (never PyInstaller with command-line options: those write a new .spec and drop the data files below).
import sys
from PyInstaller.utils.hooks import collect_submodules

WINDOWS = sys.platform.startswith("win")

hiddenimports = ['OpenGL.arrays.numpymodule']
hiddenimports += ['OpenGL.platform.win32'] if WINDOWS else ['OpenGL.platform.glx', 'OpenGL.platform.egl']
hiddenimports += collect_submodules('kdx')

# FastYZ (Yaz0) for this system; without it Koopatlas DX falls back to its slower Python compressor
binaries = [('kdx/fastyz/fastyz_win64.dll', 'kdx/fastyz')] if WINDOWS else [('kdx/fastyz/libfastyz.so', 'kdx/fastyz')]

# Data the code finds next to its own modules (Path(__file__).parent / ...):
#   kdx/engine           the model writer (.NET; the same files run on Windows and Linux with the .NET runtime)
#   kdx/terrain_presets  the terrain builder's shipped styles
datas = [('kdx/engine', 'kdx/engine'),
         ('kdx/terrain_presets', 'kdx/terrain_presets'),
         ('kdx/fastyz/LICENSE', 'kdx/fastyz'),
         ('kdx/shader/LICENSE-Ryujinx.txt', 'kdx/shader')]


a = Analysis(
    ['koopatlasdx.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='KoopatlasDX',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='KoopatlasDX',
)
