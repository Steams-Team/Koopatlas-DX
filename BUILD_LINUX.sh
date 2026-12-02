#!/usr/bin/env bash
# Build Koopatlas DX for Linux (x86-64): dist/KoopatlasDX/KoopatlasDX
#   chmod +x BUILD_LINUX.sh && ./BUILD_LINUX.sh
# Needs Python 3.9+ with venv, and internet once for PyInstaller and the requirements. The build goes into its own
# virtual environment (.venv-build), so it works on distributions that block pip install --user (PEP 668).
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if ! "$PY" -c "import venv" 2>/dev/null; then
    echo "Python's venv module is missing. On Debian/Ubuntu: sudo apt install python3-venv" >&2
    exit 1
fi
echo "Building Koopatlas DX (needs internet once for PyInstaller and the requirements)."
"$PY" -m venv .venv-build
.venv-build/bin/python -m pip install --upgrade pip
.venv-build/bin/python -m pip install pyinstaller -r requirements.txt
# Build from KoopatlasDX.spec: it picks Linux's FastYZ (libfastyz.so) and OpenGL backends and lists the data files.
.venv-build/bin/python -m PyInstaller --noconfirm --clean KoopatlasDX.spec
chmod +x dist/KoopatlasDX/KoopatlasDX
# build/ is PyInstaller's scratch space; its executable has no _internal folder and does not run
rm -rf build/KoopatlasDX

# Qt draws through the system's X11/xcb libraries (not bundled): say which are missing on this computer
QXCB=dist/KoopatlasDX/_internal/PyQt5/Qt5/plugins/platforms/libqxcb.so
MISSING=""
if [ -f "$QXCB" ] && command -v ldd >/dev/null; then
    MISSING=$(ldd "$QXCB" 2>/dev/null | awk '/not found/ {print $1}' | sort -u | tr '\n' ' ')
fi

echo
echo "Done. Run dist/KoopatlasDX/KoopatlasDX (keep the whole dist/KoopatlasDX folder together)."
echo
echo "What the program needs on the computer that runs it:"
echo "  - OpenGL 3.3 drivers and the X11/xcb libraries Qt uses. On Debian/Ubuntu:"
echo "      sudo apt install libgl1 libegl1 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \\"
echo "                       libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xfixes0 libxcb-xkb1"
echo "    (Fedora: sudo dnf install xcb-util-image xcb-util-keysyms xcb-util-renderutil xcb-util-wm libxkbcommon-x11)"
echo "  - The .NET 8 runtime, to export worlds (the model writer): https://dotnet.microsoft.com/download/dotnet/8.0"
echo "      (Ubuntu: sudo apt install dotnet-runtime-8.0)"
if [ -n "$MISSING" ]; then
    echo
    echo "This computer is missing libraries Qt needs to open the window: $MISSING"
    echo "Install them with the command above, or the program stops at start with"
    echo "'Could not load the Qt platform plugin xcb'."
fi
