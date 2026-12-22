# Pacchetti Linux (AppImage e .deb): l'app (OmniScanner) e la riga di comando (omni) nella stessa
# cartella, con le librerie in comune. Lo usa tools/linux.sh; quello di Windows e' Scanner.spec.
import os
import re
import sys
from PyInstaller.depend.bindepend import get_imports
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

sys.path.insert(0, SPECPATH)
sys.path.insert(0, os.path.join(SPECPATH, "tools"))
from core.edizione import CURRENT as EDITION  # noqa: E402
import pacchetto_qt  # noqa: E402

_edition_dir = f"edizioni/{EDITION.id}"
datas = [("LICENSE", "."), ("VERSION", "."), ("frontend/qml", "frontend/qml"),
         ("frontend/assets", "frontend/assets"),
         (f"{_edition_dir}/edizione.ini", _edition_dir), (f"{_edition_dir}/app.ico", _edition_dir),
         (f"{_edition_dir}/logo.png", _edition_dir),
         ("core/oui.tsv.gz", "core"), ("core/vendor_properties.csv", "core")]
for lang in ("IT", "EN"):
    guide = f"build/manuali/Omni-Scanner-{lang}.pdf"
    if os.path.isfile(guide):
        datas.append((guide, "manuals"))
datas += collect_data_files("pymodbus")

hidden = (["truststore", "core.lingua_en"] + collect_submodules("pymodbus")
          + collect_submodules("bacpypes3", filter=lambda name: not name.startswith(
              ("bacpypes3.sc", "bacpypes3.rdf", "bacpypes3.mcp"))))
excludes = ["tkinter", "ttkbootstrap", "matplotlib", "truststore._windows"]


def _library(names):
    """Il percorso di una libreria di sistema caricata a mano (ctypes): PyInstaller non la vede."""
    for folder in ("/usr/lib/x86_64-linux-gnu", "/lib/x86_64-linux-gnu", "/usr/lib64", "/usr/lib"):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.exists(path):
                return path
    raise SystemExit(f"manca {names[0]}: installa le librerie elencate in tools/linux.sh")


# la cattura carica libpcap con ctypes: sta nel pacchetto, cosi' non c'e' niente da installare
binaries = [(_library(["libpcap.so.0.8", "libpcap.so.1"]), ".")]

app = Analysis(["main_qt.py"], pathex=["."], binaries=binaries, datas=datas,
               hiddenimports=["PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuickControls2"] + hidden,
               excludes=excludes, noarchive=False)
cli = Analysis(["omni_cli/__main__.py"], pathex=["."], binaries=binaries, datas=[],
               hiddenimports=collect_submodules("omni_cli") + hidden,
               excludes=excludes + ["PySide6", "shiboken6", "frontend"], noarchive=False)

# Dimagrimento: stesse cartelle QML di Windows (QML_KEEP), plugin e librerie di Qt di Linux.
# folderlistmodel: senza il portale del desktop le finestre Apri e Salva sono quelle di Qt, scritte
# in QML, e senza questo modulo l'app cade alla prima apertura
QML_DIRS = tuple(p for p in pacchetto_qt.QML_KEEP if p.endswith("/")) + ("Qt/labs/folderlistmodel/",)
QML_TOP = ("QtQml/qmldir", "QtQml/plugins.qmltypes", "QtQml/libqmlplugin.so",
           "QtQuick/qmldir", "QtQuick/plugins.qmltypes", "QtQuick/libqtquick2plugin.so",
           "QtQuick/Controls/qmldir", "QtQuick/Controls/plugins.qmltypes",
           "QtQuick/Controls/libqtquickcontrols2plugin.so")
# xcb per primo (main_qt.py); wayland solo per un desktop senza XWayland. xdgdesktopportal: le
# finestre Apri/Salva del desktop
PLUGINS = ("platforms/libqxcb.so", "platforms/libqoffscreen.so", "platforms/libqwayland-generic.so",
           "platforms/libqwayland-egl.so", "platformthemes/libqxdgdesktopportal.so",
           "imageformats/libqsvg.so", "imageformats/libqico.so", "iconengines/libqsvgicon.so")
PLUGIN_DIRS = ("xcbglintegrations/", "platforminputcontexts/libcompose", "platforminputcontexts/libibus", "wayland-shell-integration/",
               "wayland-decoration-client/", "wayland-graphics-integration-client/")
LIB_DROP = re.compile(
    r"/lib(Qt6(WebEngine|WebChannel|WebView|WebSockets|Pdf|3D|Quick3D|Charts|Graphs|DataVisualization"
    r"|Location|Positioning|Multimedia|SpatialAudio|VirtualKeyboard|Sensors|Scxml|StateMachine"
    r"|RemoteObjects|TextToSpeech|Test|QuickTest|Bluetooth|Nfc|SerialBus|SerialPort|Sql|Designer"
    r"|Help|UiTools|Concurrent|Xml|ShaderTools|QuickTimeline|QuickParticles|QuickEffects"
    r"|QuickVectorImage|LabsAnimation|LabsPlatform|LabsQmlModels|LabsSettings"
    r"|LabsSharedImage|LabsWavefrontMesh|QuickControls2(Fusion|Imagine|Material|Universal|FluentWinUI3)"
    r"|Widgets|PrintSupport|OpenGLWidgets|SvgWidgets|QuickWidgets|Core5Compat|NetworkAuth|HttpServer"
    r"|Protobuf|Grpc|QmlLocalStorage|QmlXmlListModel|WaylandCompositor[A-Za-z]*|WaylandEglCompositor[A-Za-z]*)"
    r"|Qt6Pdf)[^/]*\.so|/QtWebEngine", re.IGNORECASE)


def _keep(dest):
    d = dest.replace("\\", "/")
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


# Librerie che ogni desktop Linux ha gia' e che devono restare le sue: con una libstdc++ o una
# libdrm piu' vecchie nel pacchetto i driver grafici (Mesa) non si caricano. Nel .deb sono
# dipendenze (tools/linux.sh).
SYSTEM = re.compile(r"^lib(stdc\+\+|gcc_s|GL|EGL|GLX|GLdispatch|OpenGL|drm|gbm|X11|X11-xcb|xcb|fontconfig"
                    r"|freetype|expat|z|wayland-client)\.so")


def _prune(binaries):
    """Toglie le librerie che nessun file rimasto usa piu' (GTK, PulseAudio, NSS... le portano i
    moduli di Qt scartati sopra) e quelle di sistema."""
    def is_library(dest):
        folder, name = os.path.split(dest)
        return folder in ("", "PySide6/Qt/lib") and re.match(r"lib.+\.so", name)

    libraries, todo = {}, []
    for entry in binaries:
        dest = entry[0].replace("\\", "/")
        if is_library(dest):
            libraries.setdefault(os.path.basename(dest), []).append(entry)
        else:
            todo.append(entry)
    todo += [e for name, entries in libraries.items() for e in entries
             if name.startswith(("libpython", "libpcap"))]
    kept, seen = [], set()
    while todo:
        entry = todo.pop()
        if entry[0] in seen:
            continue
        seen.add(entry[0])
        kept.append(entry)
        if entry[2] == "SYMLINK":
            needed = [os.path.basename(entry[1])]
        else:
            needed = [name for name, _path in get_imports(entry[1])]
        for name in needed:
            name = os.path.basename(name)
            if not SYSTEM.match(name):
                todo += libraries.get(name, [])
    return kept


for analysis in (app, cli):
    analysis.binaries = _prune([e for e in analysis.binaries if _keep(e[0])])
    analysis.datas = [e for e in analysis.datas if _keep(e[0])]

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name=EDITION.exe,
              debug=False, strip=False, upx=False, console=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="omni",
              debug=False, strip=False, upx=False, console=True)
COLLECT(app_exe, cli_exe, app.binaries, cli.binaries, app.datas, cli.datas,
        strip=False, upx=False, name=EDITION.exe)
