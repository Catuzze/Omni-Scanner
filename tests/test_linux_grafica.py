"""7.32: la grafica su Linux (beta).

Le funzioni che esistono solo su Windows (EC-gfxProgram, accesso Distech ricordato, Npcap) si
nascondono su Linux e restano com'erano su Windows; gli IP aggiunti dal simulatore ci sono se si puo'
chiedere il permesso (pkexec, che conftest.py toglie), l'aggiornamento da soli solo nella AppImage. La piattaforma si simula con `core.piattaforma` (WINDOWS/LINUX):
`backend.platform` la legge alla creazione del Backend."""
import sys
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import distech, piattaforma  # noqa: E402
from core.edizione import CURRENT as EDITION  # noqa: E402
from tests import finestra as f  # noqa: E402
from tests.test_distech import HANDLER, make_distech  # noqa: E402


def simula(monkeypatch, sistema):
    monkeypatch.setattr(piattaforma, "WINDOWS", sistema == "windows")
    monkeypatch.setattr(piattaforma, "LINUX", sistema == "linux")
    monkeypatch.setattr(piattaforma, "in_container", lambda: False)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    return f.make_app(tmp_path_factory, "test_linux_grafica")


@pytest.fixture
def gfx(monkeypatch):
    opened = []
    monkeypatch.setattr(distech, "gfx_handler", lambda: HANDLER)
    monkeypatch.setattr(distech, "open_gfx", opened.append)
    distech.remove(EDITION)
    yield opened
    distech.remove(EDITION)


# ---------------------------------------------------------------- le proprieta' per il QML
@pytest.mark.parametrize("sistema, c_e", [("linux", False), ("windows", True)])
def test_proprieta_della_piattaforma(monkeypatch, sistema, c_e):
    from frontend.platform_info import PlatformInfo
    simula(monkeypatch, sistema)
    info = PlatformInfo()
    assert info.name == ("windows" if c_e else "linux")
    assert info.isWindows is c_e and info.isLinux is (not c_e)
    assert info.ipAlias is c_e and info.distechOpen is c_e and info.dpapi is c_e and info.autoUpdate is c_e
    assert info.supports("ip_alias") is c_e
    assert info.supports("una_funzione_qualunque") is True      # quello che non e' solo Windows c'e' sempre


def test_porta_seriale_di_esempio():
    from frontend.platform_info import SERIAL_EXAMPLE
    assert SERIAL_EXAMPLE == ("/dev/ttyUSB0" if sys.platform.startswith("linux") else "COM3")


def test_porte_seriali_in_ordine_naturale(app, monkeypatch):
    from types import SimpleNamespace
    from serial.tools import list_ports
    from frontend.backend import Backend
    fake = [SimpleNamespace(device=d, description="n/a") for d in
            ("/dev/ttyUSB10", "/dev/ttyUSB2", "COM10", "COM2")]
    monkeypatch.setattr(list_ports, "comports", lambda: fake)
    backend = Backend()
    try:
        names = [p["port"] for p in backend.serialPorts()]
        if not sys.platform.startswith("linux"):  # su Linux core.seriale tiene solo le /dev/tty* vere
            assert names.index("COM2") < names.index("COM10")
        assert names.index("/dev/ttyUSB2") < names.index("/dev/ttyUSB10")
    finally:
        backend.shutdown()


# ---------------------------------------------------------------- Distech
def esplora_con_distech(ctx, tmp_path):
    b = ctx.backend.bacnet
    assert f.until(lambda: b.gfxInstalled or True)
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert f.until(lambda: b.running)
    b.discover()
    assert f.until(lambda: not b.discovering and b.devices.count > 2)
    f.go(ctx, ctx.win.property("bacnetOffset"))
    controller = b.devices.items[1]["instance"]
    make_distech(b, controller)
    b.selectNode(f"dev:{controller}")
    assert f.until(lambda: b.deviceInfo.get("instance") == controller)
    f.spin(0.3)
    return b, controller


def test_distech_visibile_su_windows(app, gfx, tmp_path, monkeypatch):
    simula(monkeypatch, "windows")
    ctx = f.open_window(tmp_path, monkeypatch)
    try:
        assert ctx.backend.platform.property("distechOpen") is True
        b, _ = esplora_con_distech(ctx, tmp_path)
        assert f.until(lambda: b.gfxInstalled)
        assert f.visible(ctx, "openGfxButton") and f.visible(ctx, "distechAccessButton")
        assert f.own_errors(ctx) == []
    finally:
        f.close_window(ctx)


def test_distech_nascosto_su_linux(app, gfx, tmp_path, monkeypatch):
    simula(monkeypatch, "linux")
    ctx = f.open_window(tmp_path, monkeypatch)
    try:
        assert ctx.backend.platform.property("distechOpen") is False
        b, controller = esplora_con_distech(ctx, tmp_path)
        assert not b.gfxInstalled                         # il lavoro non cerca EC-gfxProgram
        assert not f.visible(ctx, "openGfxButton") and not f.visible(ctx, "distechAccessButton")
        assert f.own_errors(ctx) == []
    finally:
        f.close_window(ctx)


def test_accesso_distech_non_si_ricorda_su_linux(app, gfx, monkeypatch):
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    simula(monkeypatch, "linux")
    QSettings().clear()
    backend = Backend()
    try:
        b = backend.bacnet
        salvati = []
        monkeypatch.setattr(distech, "save", lambda *a: salvati.append(a))
        assert b.setDistechAccess("admin", "x", True, "443", True, False) == ""
        assert salvati == [] and not b.distechAccess["saved"] and b.distechAccess["set"]
    finally:
        backend.shutdown()


# ---------------------------------------------------------------- IP aggiunti dal simulatore
def avvio_simulatore(backend, monkeypatch):
    from core import ip_alias
    b = backend.bacnet
    chiamate = []
    monkeypatch.setattr(ip_alias, "add_addresses", lambda *a, **k: chiamate.append(a) or {})
    b.addSimDevice("ip")
    b.setField("simInterface", "10.99.88.77")           # un IP che il PC non ha
    return b, chiamate


def test_simulatore_su_linux_non_aggiunge_ip(app, monkeypatch):
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    simula(monkeypatch, "linux")
    QSettings().clear()
    backend = Backend()
    try:
        b, chiamate = avvio_simulatore(backend, monkeypatch)
        row = b.simSelected
        assert b.simMissingIps(row) == ["10.99.88.77"]
        b.startSimsAddingIps(row)
        assert chiamate == [] and not b.simRunning
        assert "ip addr add" in b.simError and "10.99.88.77" in b.simError
    finally:
        backend.shutdown()


def test_pagina_simulatore_si_apre_su_linux_e_windows(app, tmp_path, monkeypatch):
    for sistema in ("linux", "windows"):
        simula(monkeypatch, sistema)
        ctx = f.open_window(tmp_path, monkeypatch)
        try:
            f.go(ctx, ctx.win.property("bacnetOffset") + 6)           # Simulatore
            f.spin(0.3)
            # la voce "Togli gli IP aggiunti" e' un'Action con `hidden` legato a questa proprieta'
            assert ctx.backend.platform.property("ipAlias") is (sistema == "windows")
            assert f.own_errors(ctx) == []
        finally:
            f.close_window(ctx)


# ---------------------------------------------------------------- aggiornamenti
def test_aggiornamento_su_linux_apre_la_pagina(app, monkeypatch):
    from PySide6.QtCore import QSettings
    from core import updates
    from frontend.backend import Backend
    simula(monkeypatch, "linux")
    QSettings().clear()
    backend = Backend()
    try:
        aperti = []
        monkeypatch.setattr(backend, "_open_url", aperti.append)
        monkeypatch.setattr(updates, "can_self_update", lambda: False)
        monkeypatch.setattr(updates, "configured", lambda repo=None: True)
        backend._update = updates.Update("9.9.9", "x-Setup.exe", "https://esempio.test/x.exe", 1, None, None,
                                         "https://esempio.test/pagina", "")
        backend.installUpdate()
        assert aperti == ["https://esempio.test/pagina"]
        assert backend._update_state != "downloading"
    finally:
        backend.shutdown()


# ---------------------------------------------------------------- la finestra vera su Linux
def test_finestra_su_linux_senza_errori(app, tmp_path, monkeypatch):
    simula(monkeypatch, "linux")
    ctx = f.open_window(tmp_path, monkeypatch)
    try:
        assert ctx.backend.platform.property("name") == "linux"
        for page in range(1, 8):
            f.go(ctx, page)
        f.go(ctx, ctx.win.property("pageCapture"))
        f.spin(0.3)
        assert f.own_errors(ctx) == []
    finally:
        f.close_window(ctx)
