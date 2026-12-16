@echo off
setlocal
cd /d "%~dp0"
python -m PyInstaller --clean --noconfirm Scanner.spec || exit /b 1
python -m core.legale installer build\termini.txt || exit /b 1
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=ISCC.exe"
"%ISCC%" /DTermini=build\termini.txt installer.iss || exit /b 1
