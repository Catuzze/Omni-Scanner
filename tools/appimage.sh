#!/usr/bin/env bash
# AppImage per Linux (7.32, beta): da Ubuntu produce dist/<Exe>-<VERSION>-x86_64.AppImage.
#
# Cosa fa: un ambiente Python a parte (venv) con le dipendenze e PyInstaller; PyInstaller in
# modalita' cartella (spec generato qui sotto, quello di Windows non si tocca); i file Qt che
# l'interfaccia non usa si scartano (come tools/pacchetto_qt.py per Windows); la cartella va in
# una AppDir con AppRun, .desktop e icona dell'edizione; appimagetool (scaricato dalle release
# su github.com) la impacchetta.
#
# Uso:   tools/appimage.sh                       # edizione di partenza (omni)
#        SCANNER_EDIZIONE=big tools/appimage.sh  # un'altra edizione
# Variabili: PYTHON (default python3, serve la 3.13), APPIMAGETOOL (percorso di un appimagetool
# gia' scaricato), BUILD_DIR (default build/appimage), VENV (default <BUILD_DIR>/venv).
# Sul PC dove la si usa servono le librerie di sistema di Qt per xcb: libxcb-cursor0,
# libxkbcommon-x11-0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-render-util0,
# libxcb-shape0, libxcb-xinerama0, libxcb-xkb1 (su Ubuntu: apt install <pacchetti>).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
BUILD_DIR="${BUILD_DIR:-$ROOT/build/appimage}"
VENV="${VENV:-$BUILD_DIR/venv}"
VERSION="$(tr -d '[:space:]' < VERSION)"
ARCH="x86_64"
export SCANNER_EDIZIONE="${SCANNER_EDIZIONE:-omni}"
EDIZIONE_DIR="edizioni/$SCANNER_EDIZIONE"

[ "$(uname -s)" = "Linux" ] || { echo "Questo script gira solo su Linux." >&2; exit 1; }
[ "$(uname -m)" = "$ARCH" ] || { echo "AppImage solo per $ARCH (qui: $(uname -m))." >&2; exit 1; }
[ -f "$EDIZIONE_DIR/edizione.ini" ] || { echo "Edizione '$SCANNER_EDIZIONE' non trovata in edizioni/." >&2; exit 1; }

# nome e exe dell'edizione (dal suo edizione.ini, il codice non nomina mai un prodotto)
read -r NOME EXE < <("$PYTHON" - "$EDIZIONE_DIR/edizione.ini" <<'PY'
import configparser, sys
c = configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8")
print(c["prodotto"]["nome"].replace(" ", "_"), c["prodotto"]["exe"])
PY
)
NOME_VISIBILE="${NOME//_/ }"
OUT="$ROOT/dist/${NOME}-${VERSION}-${ARCH}.AppImage"

echo "==> $NOME_VISIBILE $VERSION ($SCANNER_EDIZIONE) -> $OUT"
mkdir -p "$BUILD_DIR" "$ROOT/dist"

# 1. ambiente Python
if [ ! -x "$VENV/bin/python" ]; then
    echo "==> ambiente Python in $VENV"
    "$PYTHON" -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r requirements-frontend.txt pyinstaller

# 2. spec di PyInstaller per Linux (cartella, senza icona e versione di Windows)
SPEC="$BUILD_DIR/appimage.spec"
cat > "$SPEC" <<PYSPEC
import os
import re
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.environ["APPIMAGE_ROOT"]
EDIZIONE_DIR = "edizioni/" + os.environ["SCANNER_EDIZIONE"]
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from core.edizione import CURRENT as EDITION  # noqa: E402
import pacchetto_qt  # noqa: E402

def P(path):
    return os.path.join(ROOT, path)


datas = [(P("LICENSE"), "."), (P("frontend/qml"), "frontend/qml"), (P("frontend/assets"), "frontend/assets"),
         (P("VERSION"), "."), (P(EDIZIONE_DIR + "/edizione.ini"), EDIZIONE_DIR),
         (P(EDIZIONE_DIR + "/logo.png"), EDIZIONE_DIR), (P(EDIZIONE_DIR + "/anteprima-256.png"), EDIZIONE_DIR),
         (P("core/oui.tsv.gz"), "core")]
for lang in ("IT", "EN"):
    guide = P("build/manuali/Omni-Scanner-" + lang + ".pdf")
    if os.path.isfile(guide):
        datas.append((guide, "manuals"))
datas += collect_data_files("pymodbus")

a = Analysis(
    [P("main_qt.py")], pathex=[ROOT], binaries=[], datas=datas,
    hiddenimports=["PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuickControls2", "truststore",
                   "core.lingua_en"] + collect_submodules("pymodbus")
    + collect_submodules("bacpypes3", filter=lambda name: not name.startswith(
        ("bacpypes3.sc", "bacpypes3.rdf", "bacpypes3.mcp"))),
    excludes=["tkinter", "ttkbootstrap", "matplotlib", "truststore._windows"],
    noarchive=False,
)

# Dimagrimento: stesse cartelle QML di Windows (QML_KEEP), plugin e librerie di Qt di Linux.
QML_DIRS = tuple(p for p in pacchetto_qt.QML_KEEP if p.endswith("/"))
QML_TOP = ("QtQml/qmldir", "QtQml/plugins.qmltypes", "QtQml/libqmlplugin.so",
           "QtQuick/qmldir", "QtQuick/plugins.qmltypes", "QtQuick/libqtquick2plugin.so",
           "QtQuick/Controls/qmldir", "QtQuick/Controls/plugins.qmltypes",
           "QtQuick/Controls/libqtquickcontrols2plugin.so")
PLUGINS = ("platforms/libqxcb.so", "platforms/libqoffscreen.so", "imageformats/libqsvg.so",
           "imageformats/libqico.so", "iconengines/libqsvgicon.so")
PLUGIN_DIRS = ("xcbglintegrations/", "platforminputcontexts/")
LIB_DROP = re.compile(
    r"/lib(Qt6(WebEngine|WebChannel|WebView|WebSockets|Pdf|3D|Quick3D|Charts|Graphs|DataVisualization"
    r"|Location|Positioning|Multimedia|SpatialAudio|VirtualKeyboard|Sensors|Scxml|StateMachine"
    r"|RemoteObjects|TextToSpeech|Test|QuickTest|Bluetooth|Nfc|SerialBus|SerialPort|Sql|Designer"
    r"|Help|UiTools|Concurrent|Xml|ShaderTools|QuickTimeline|QuickParticles|QuickEffects"
    r"|QuickVectorImage|LabsAnimation|LabsPlatform|LabsFolderListModel|LabsQmlModels|LabsSettings"
    r"|LabsSharedImage|LabsWavefrontMesh|QuickControls2(Fusion|Imagine|Material|Universal|FluentWinUI3)"
    r"|Widgets|PrintSupport|OpenGLWidgets|SvgWidgets|QuickWidgets|Core5Compat|NetworkAuth|HttpServer"
    r"|Protobuf|Grpc|QmlLocalStorage|QmlXmlListModel|Wayland[A-Za-z]*)|Qt6Pdf)[^/]*\.so"
    r"|/QtWebEngine", re.IGNORECASE)


def _keep(dest):
    d = dest.replace("\\\\", "/")
    m = re.match(r"^PySide6/Qt/(qml|plugins|translations)/(.*)$", d)
    if m:
        kind, rest = m.groups()
        if kind == "qml":
            return rest.startswith(QML_DIRS) or rest in QML_TOP
        if kind == "plugins":
            return rest in PLUGINS or rest.startswith(PLUGIN_DIRS)
        return False
    if d.startswith("PySide6/Qt/resources/") or d.startswith("PySide6/Qt/libexec/"):
        return False
    return not LIB_DROP.search("/" + d)


a.binaries = [e for e in a.binaries if _keep(e[0])]
a.datas = [e for e in a.datas if _keep(e[0])]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=EDITION.exe, debug=False, strip=False, upx=False,
          console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=EDITION.exe)
PYSPEC

echo "==> PyInstaller"
APPIMAGE_ROOT="$ROOT" "$VENV/bin/python" -m PyInstaller --clean --noconfirm \
    --workpath "$BUILD_DIR/pyi" --distpath "$BUILD_DIR/dist" "$SPEC"

# 3. AppDir
APPDIR="$BUILD_DIR/$NOME.AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a "$BUILD_DIR/dist/$EXE" "$APPDIR/usr/lib/$EXE"
ICONA="$(echo "$EXE" | tr '[:upper:]' '[:lower:]')"
cp "$EDIZIONE_DIR/anteprima-256.png" "$APPDIR/$ICONA.png"
cp "$EDIZIONE_DIR/anteprima-256.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/$ICONA.png"
ln -sf "$ICONA.png" "$APPDIR/.DirIcon"
cat > "$APPDIR/$ICONA.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$NOME_VISIBILE
Comment=Modbus, BACnet/IP e strumenti di rete per tecnici
Comment[en]=Modbus, BACnet/IP and network tools for technicians
Exec=$EXE
Icon=$ICONA
Terminal=false
Categories=Network;Utility;Development;
StartupWMClass=$EXE
DESKTOP
cp "$APPDIR/$ICONA.desktop" "$APPDIR/usr/share/applications/"
cat > "$APPDIR/AppRun" <<APPRUN
#!/bin/sh
HERE="\$(dirname "\$(readlink -f "\$0")")"
exec "\$HERE/usr/lib/$EXE/$EXE" "\$@"
APPRUN
chmod +x "$APPDIR/AppRun"

# 4. appimagetool dalle release su github.com
TOOL="${APPIMAGETOOL:-$BUILD_DIR/appimagetool-$ARCH.AppImage}"
if [ ! -x "$TOOL" ]; then
    echo "==> scarico appimagetool"
    curl -fsSL -o "$TOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-$ARCH.AppImage"
    chmod +x "$TOOL"
fi

# 5. impacchettamento (--appimage-extract-and-run: funziona anche senza FUSE, per esempio in un container)
rm -f "$OUT"
ARCH="$ARCH" "$TOOL" --appimage-extract-and-run --no-appstream "$APPDIR" "$OUT"
chmod +x "$OUT"
echo "==> fatto: $OUT ($(du -h "$OUT" | cut -f1))"
echo "    prova: $OUT --appimage-extract-and-run"
