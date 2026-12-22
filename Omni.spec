# omni.exe: la riga di comando per Windows (console), accanto all'exe dell'app.
# Un solo file senza Qt: usa solo core/ e omni_cli/. Si costruisce da build.bat dopo Scanner.spec:
#   python -m PyInstaller --clean --noconfirm Omni.spec   ->   dist\omni.exe
import re
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

_version = open("VERSION", encoding="utf-8").read().strip().split("-")[0]
_parts = [int(re.match(r"\d+", p).group()) for p in _version.split(".")]
APP_VERSION = tuple((_parts + [0, 0, 0, 0])[:4])

sys.path.insert(0, SPECPATH)
from core.edizione import CURRENT as EDITION  # noqa: E402

_edition_dir = f"edizioni/{EDITION.id}"
datas = [
    ("VERSION", "."),                       # omni_cli/main.py legge la versione da qui
    (f"{_edition_dir}/edizione.ini", _edition_dir),
    ("core/oui.tsv.gz", "core"),            # produttori dal MAC (core/oui.py)
    ("core/vendor_properties.csv", "core"), # nomi delle proprieta' proprietarie (core/bacnet_vendor.py)
]
datas += collect_data_files("pymodbus")

a = Analysis(
    ["omni_cli/__main__.py"], pathex=["."], binaries=[], datas=datas,
    hiddenimports=[
        "truststore", "truststore._windows",
        "core.lingua_en",
        # i comandi si caricano per nome con importlib (omni_cli.main.MODULES)
    ] + collect_submodules("omni_cli") + collect_submodules("pymodbus")
    + collect_submodules("bacpypes3", filter=lambda name: not name.startswith(
        ("bacpypes3.sc", "bacpypes3.rdf", "bacpypes3.mcp"))),
    # niente interfaccia grafica: omni.exe non deve portarsi dietro Qt
    excludes=["PySide6", "shiboken6", "tkinter", "ttkbootstrap", "matplotlib", "frontend"],
    noarchive=False,
)

_ver = ".".join(map(str, APP_VERSION))
_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=APP_VERSION, prodvers=APP_VERSION),
    kids=[
        StringFileInfo([StringTable("041004B0", [
            StringStruct("CompanyName", EDITION.publisher),
            StringStruct("FileDescription", f"{EDITION.name} - riga di comando"),
            StringStruct("FileVersion", _ver),
            StringStruct("InternalName", "omni"),
            StringStruct("OriginalFilename", "omni.exe"),
            StringStruct("ProductName", EDITION.name),
            StringStruct("ProductVersion", _ver),
            StringStruct("LegalCopyright", f"Copyright \u00a9 {EDITION.author}"),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0410, 1200])]),
    ],
)

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="omni", debug=False, strip=False, upx=False,
    console=True,           # e' un programma da terminale
    icon=f"{_edition_dir}/app.ico", version=_info,
)
