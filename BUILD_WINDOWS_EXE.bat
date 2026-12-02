@echo off
cd /d "%~dp0"
echo Building Koopatlas DX (needs internet once for PyInstaller and the requirements).
py -3 -m pip install --user pyinstaller -r requirements.txt
if errorlevel 1 (echo Installation failed.& pause & exit /b 1)
rem Build from KoopatlasDX.spec: it lists the data files (model writer, terrain styles) the app needs.
py -3 -m PyInstaller --noconfirm --clean KoopatlasDX.spec
if errorlevel 1 (echo Build failed.& pause & exit /b 1)
rem build\ is PyInstaller's scratch space; its KoopatlasDX.exe has no _internal folder and fails with
rem "Failed to load Python DLL". Remove it so only the working copy in dist\ is left.
if exist build\KoopatlasDX rmdir /s /q build\KoopatlasDX
echo.
echo Done. Run dist\KoopatlasDX\KoopatlasDX.exe (keep the whole dist\KoopatlasDX folder together).
explorer dist\KoopatlasDX
pause
