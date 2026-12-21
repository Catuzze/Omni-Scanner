import os
import re
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

# La versione sta solo nel file VERSION (la leggono anche l'app e installer.iss)
# "6.5-beta1": nei dati dell'exe va solo la parte numerica (6.5.0.0)
_version = open("VERSION", encoding="utf-8").read().strip().split("-")[0]
_parts = [int(re.match(r"\d+", p).group()) for p in _version.split(".")]
APP_VERSION = tuple((_parts + [0, 0, 0, 0])[:4])

sys.path.insert(0, SPECPATH)
from core.edizione import CURRENT as EDITION  # noqa: E402

_edition_dir = f"edizioni/{EDITION.id}"
datas = [("LICENSE", "."), ("frontend/qml", "frontend/qml"), ("frontend/assets", "frontend/assets"), ("VERSION", "."),
         (f"{_edition_dir}/edizione.ini", _edition_dir), (f"{_edition_dir}/app.ico", _edition_dir),
         (f"{_edition_dir}/logo.png", _edition_dir),
         # produttori delle schede di rete dal MAC (core/oui.py lo cerca in core/ sotto _MEIPASS)
         ("core/oui.tsv.gz", "core"),
         # nomi delle proprieta' proprietarie BACnet (core/bacnet_vendor.py)
         ("core/vendor_properties.csv", "core")]
# CI generates both PDFs before freezing. Source-only builds can use GitHub.
for lang in ("IT", "EN"):
    guide = f"build/manuali/Omni-Scanner-{lang}.pdf"
    if os.path.isfile(guide):
        datas.append((guide, "manuals"))
datas += collect_data_files("pymodbus")

a = Analysis(
    ["main_qt.py"], pathex=["."], binaries=[], datas=datas,
    hiddenimports=[
        "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuickControls2",
        # importato dentro una funzione (core/updates.py): senza, l'exe tornerebbe
        # in silenzio alla verifica dei certificati di Python
        "truststore", "truststore._windows",
        # il dizionario inglese (7.0) si carica solo al primo cambio di lingua
        "core.lingua_en",
    ] + collect_submodules("pymodbus")
    # BACnet (7.0): tutti i moduli di BACpypes3 tranne quelli con dipendenze
    # facoltative che non usiamo (BACnet/SC, RDF, MCP)
    + collect_submodules("bacpypes3", filter=lambda name: not name.startswith(
        ("bacpypes3.sc", "bacpypes3.rdf", "bacpypes3.mcp"))),
    excludes=["tkinter", "ttkbootstrap", "matplotlib"],
    noarchive=False,
)

# --- Dimagrimento -----------------------------------------------------------
# L'hook di PySide6 copia TUTTI i moduli QML e le DLL da cui dipendono (~340 MB): il filtro,
# sta in tools/pacchetto_qt.py (QML_KEEP, PLUGIN_KEEP, DLL_DROP).
# Dopo una modifica agli import QML: ricompilare e lanciare tools/check_dist.py.
sys.path.insert(0, os.path.join(SPECPATH, "tools"))
from pacchetto_qt import keep as _keep  # noqa: E402

a.binaries = [e for e in a.binaries if _keep(e[0])]
a.datas = [e for e in a.datas if _keep(e[0])]

# Dettagli dell'exe (Proprieta' > Dettagli in Windows)
_ver = ".".join(map(str, APP_VERSION))


def version_info(name, description):
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=APP_VERSION, prodvers=APP_VERSION),
        kids=[
            StringFileInfo([StringTable("041004B0", [
                StringStruct("CompanyName", EDITION.publisher),
                StringStruct("FileDescription", description),
                StringStruct("FileVersion", _ver),
                StringStruct("InternalName", name),
                StringStruct("OriginalFilename", f"{name}.exe"),
                StringStruct("ProductName", EDITION.name),
                StringStruct("ProductVersion", _ver),
                StringStruct("LegalCopyright", f"Copyright \u00a9 {EDITION.author}"),   # 7.15.1: l'autore
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0410, 1200])]),
        ],
    )


pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name=EDITION.exe, debug=False, strip=False, upx=False,
    console=False, disable_windowed_traceback=False,
    icon=f"{_edition_dir}/app.ico", version=version_info(EDITION.exe, f"{EDITION.name} - Modbus e BACnet"),
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=EDITION.exe)
