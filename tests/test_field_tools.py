"""Calcoli offline, guida, portatile e apertura a finestra minima."""
from zipfile import ZipFile

import pytest
from PySide6.QtCore import QObject, QUrl

from core.calcoli import calculate
from core.edizione import portable_folder
from frontend import aiuto
from tests import finestra
from tests.test_backend_e2e import app
from tools.portable import pack


@pytest.mark.parametrize("mode,data,expected", [
    ("number", ["-1", "DEC", "16"], ["65535", "-1", "FFFF", "1" * 16]),
    ("number", ["FFFFFFFFFFFFFFFF", "HEX", "64"], [str(2**64 - 1), "-1", "F" * 16, "1" * 64]),
    ("number", ["10000000", "BIN", "8"], ["128", "-128", "80", "10000000"]),
    ("address", ["40001", "PLC", "Holding Registers"], ["0", "1", "40001"]),
    ("address", ["1", "1-based", "Coils"], ["0", "1", "00001"]),
    ("scale", ["235", "0,1", "-0.5"], ["23"]),
    ("compare", ["-100", "-98", ""], ["2", "2 %"]),
    ("error", ["1F", "BACnet", "HEX"], ["unknown-object", "31", "0x1F"]),
])
def test_local_calculation(mode, data, expected):
    result = calculate(mode, data)
    assert not result["error"]
    assert [r["value"] for r in result["rows"]] == expected


@pytest.mark.parametrize("mode,data", [
    ("number", ["256", "DEC", "8"]), ("number", ["-129", "DEC", "8"]),
    ("address", ["30001", "PLC", "Holding Registers"]), ("error", ["999", "Modbus", "DEC"]),
    ("scale", ["NaN", "1", "0"]), ("compare", ["100", "Infinity", ""]),
])
def test_invalid_fields(mode, data):
    assert calculate(mode, data)["error"]


@pytest.mark.parametrize("lang", ["it", "en"])
def test_local_manual(lang, tmp_path, monkeypatch):
    opened = []
    model = aiuto.HelpModel(lambda *args: None, None, None, opened.append, lambda: "Catuzze/Omni-Scanner")
    model._manuals = tmp_path
    monkeypatch.setattr(aiuto, "language", lambda: lang)
    guide = tmp_path / f"Omni-Scanner-{lang.upper()}.pdf"
    guide.touch()
    model.openManual()
    assert opened == [QUrl.fromLocalFile(str(guide)).toString()]


def test_portable_package(tmp_path):
    folder = tmp_path / "dist" / "OmniScanner"
    manuals = folder / "_internal" / "manuals"
    manuals.mkdir(parents=True)
    for lang in ("IT", "EN"):
        (manuals / f"Omni-Scanner-{lang}.pdf").touch()
    (tmp_path / "VERSION").write_text("7.29.0")
    (tmp_path / "LICENSE").touch()
    exe = folder / "OmniScanner.exe"
    exe.touch()
    (folder / "omni.exe").touch()   # la riga di comando (Omni.spec)
    (folder / "Data").mkdir()
    (folder / "Data" / "secret.ini").touch()
    assert portable_folder(exe) is None
    with ZipFile(pack(tmp_path)) as package:
        assert "portable.flag" in package.namelist()
        assert "omni.exe" in package.namelist()
        assert "Data/secret.ini" not in package.namelist()
        package.extract("portable.flag", folder)
    assert portable_folder(exe) == folder / "Data"


def test_portable_disables_installer(tmp_path, monkeypatch, app):
    import frontend.backend as module
    monkeypatch.setattr(module, "PORTABLE", tmp_path)
    backend = module.Backend()
    try:
        urls = []
        backend._open_url = urls.append
        backend.startUpdateCheck()
        assert not backend.updateAuto and not backend.updateConfigured
        assert not urls
        backend.checkUpdates(True)
        assert len(urls) == 1 and urls[0].endswith("/releases/latest")
    finally:
        backend.shutdown()


def test_tool_window(app, tmp_path, monkeypatch):
    ctx = finestra.open_window(tmp_path, monkeypatch, 1180, 600)
    try:
        finestra.click(ctx, finestra.named(ctx, "openFieldTools"))
        popup = ctx.win.findChild(QObject, "fieldTools")
        assert finestra.until(lambda: popup.property("opened"))
        tabs = ctx.win.findChild(QObject, "toolTabs")
        for mode, value in [("number", "00FF"), ("address", "40001"), ("scale", "23,5"),
                            ("compare", "2 %"), ("error", "DEC")]:
            tabs.setProperty("current", mode)
            assert finestra.until(lambda: finestra.texts(ctx, value)), (mode, ctx.errors)
        assert not ctx.errors
    finally:
        finestra.close_window(ctx)
