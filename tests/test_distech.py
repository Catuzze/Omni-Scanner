"""7.22: controller Distech ed EC-gfxProgram da Esplora.

- core/distech.py: riconoscimento (vendor ID 364 o vendor-name), IP solo per BACnet/IP diretto,
  l'indirizzo dc-gfxapp: come lo legge EC-gfxProgram (DC.Plugin.dll 7.10), l'accesso ricordato
  cifrato e illeggibile se il file e' rovinato;
- il view-model (frontend/distech_backend.py): senza accesso chiede il dialogo, con l'accesso apre
  EC-gfxProgram, la password non va mai nel log ne' al QML;
- la finestra vera: pulsante nel dettaglio solo per i Distech, dialogo dell'accesso, "Salva e apri".
Mai EC-gfxProgram vero: open_gfx e gfx_handler sono sostituiti.
"""
import os
import re
from urllib.parse import unquote

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import distech  # noqa: E402
from core.edizione import CURRENT as EDITION  # noqa: E402
from tests import finestra as f  # noqa: E402

@pytest.fixture(autouse=True)
def cifratura_finta(monkeypatch):
    """Fuori da Windows la DPAPI non c'e' e l'accesso non si ricorda (7.32). Qui la si imita,
    con una trasformazione reversibile, per provare il resto del flusso; le prove di
    `senza_dpapi` la tolgono."""
    import sys
    if sys.platform == "win32":
        return
    import base64
    from core import cifratura
    monkeypatch.setattr(distech, "can_remember", lambda: True)
    monkeypatch.setattr(cifratura, "call", lambda name, data, entropy: base64.b85encode(data[::-1]) if name == "CryptProtectData"
                        else base64.b85decode(data)[::-1])


@pytest.fixture(autouse=True)
def _come_su_windows(monkeypatch):
    """7.32: queste prove riguardano le funzioni di Windows (su Linux si nascondono)."""
    from core import piattaforma
    monkeypatch.setattr(piattaforma, "WINDOWS", True)
    monkeypatch.setattr(piattaforma, "LINUX", False)

HANDLER = r"C:\Program Files (x86)\Distech Controls Inc\EC-gfxProgram\DC.Gpl.Application.exe %1"


# ---------------------------------------------------------------- core
def test_riconosce_distech_dal_vendor_id_o_dal_nome():
    assert distech.is_distech(364)
    assert distech.is_distech("364")
    assert distech.is_distech(None, "Distech Controls, Inc.")
    assert not distech.is_distech(999, "BIG Demo Devices")
    assert not distech.is_distech("x", "")


@pytest.mark.parametrize("raw,network,virtual,expected", [
    ("192.168.1.10", None, False, "192.168.1.10"),
    ("192.168.1.10:47808", None, False, "192.168.1.10"),
    ("2001:5", 2001, False, ""),                 # dietro un router (MS/TP)
    ("5", None, True, ""),                       # rete virtuale della Demo
    ("0.0.0.0", None, False, ""),
    ("fe80::1", None, False, ""),
    ("", None, False, ""),
])
def test_ip_solo_per_bacnet_ip_diretto(raw, network, virtual, expected):
    assert distech.ip_host(raw, network, virtual) == expected


def decode(url):
    """Come EC-gfxProgram: dopo dc-gfxapp: decodifica, divide le parole (le virgolette le tengono
    insieme), toglie virgolette/spazi e i trattini in testa, chiave=valore senza maiuscole."""
    assert url.startswith("dc-gfxapp:")
    rest = unquote(url[len("dc-gfxapp:"):])
    words = [w.strip("\"' ").lstrip(" -/") for w in re.findall(r"""[^\s"']+|"[^"]*"|'[^']*'""", rest)]
    kind = url[len("dc-gfxapp:"):].split("%20")[0]
    params = {w.split("=", 1)[0].strip().lower(): w.split("=", 1)[1].strip() for w in words if "=" in w}
    return kind, params


def test_indirizzo_rest_con_https():
    url = distech.gfx_url("192.168.1.10", {"username": "admin", "password": "Segreta1", "https": True})
    kind, params = decode(url)
    assert kind == "rest"
    assert params == {"hostaddress": "192.168.1.10", "username": "admin", "password": "Segreta1",
                      "webservicehttpsenabled": "true", "webservicehttpenabled": "false",
                      "webservicehttpsport": "443", "online": "true"}
    assert " " not in url


def test_indirizzo_http_con_porta_scelta():
    _, params = decode(distech.gfx_url("10.0.0.5", {"username": "tecnico", "password": "x", "https": False,
                                                    "port": "8080"}))
    assert params["webservicehttpport"] == "8080" and params["webservicehttpenabled"] == "true"
    assert "webservicehttpsport" not in params


@pytest.mark.parametrize("password", ["con spazi dentro", "per%cento", "a=b&c?d#e", "àèìòù€"])
def test_password_con_caratteri_speciali_arriva_intera(password):
    _, params = decode(distech.gfx_url("10.0.0.5", {"username": "admin", "password": password}))
    assert params["password"] == password


@pytest.mark.parametrize("password", ['vir"golette', "apo'strofo", " spazio in testa", ""])
def test_password_non_passabile_la_chiede_ec_gfxprogram(password):
    _, params = decode(distech.gfx_url("10.0.0.5", {"username": "admin", "password": password}))
    assert "password" not in params


@pytest.mark.parametrize("access", [
    {"username": ""}, {"username": "con spazio"}, {"username": 'a"b'},
    {"username": "admin", "port": "zero"}, {"username": "admin", "port": "70000"},
])
def test_accesso_non_valido(access):
    with pytest.raises(ValueError):
        distech.check_access(access.get("username"), "", True, access.get("port"))


def test_accesso_ricordato_e_dimenticato():
    distech.remove(EDITION)
    assert distech.load(EDITION) is None
    saved = distech.save(EDITION, {"username": "admin", "password": "Segreta1", "https": False, "port": "80"})
    assert distech.load(EDITION) == saved == {"username": "admin", "password": "Segreta1", "https": False, "port": 80}
    assert b"Segreta1" not in distech.path(EDITION).read_bytes() or not os.name == "nt"
    assert distech.remove(EDITION)
    assert distech.load(EDITION) is None


def test_senza_dpapi_l_accesso_non_si_ricorda_e_non_si_scrive_in_chiaro(monkeypatch, tmp_path):
    monkeypatch.setattr(distech, "can_remember", lambda: False)
    distech.remove(EDITION)
    with pytest.raises(OSError, match="non si ricorda"):
        distech.save(EDITION, {"username": "admin", "password": "Segreta1"})
    assert not distech.path(EDITION).exists()
    # un vecchio file "in chiaro" (formato delle versioni di prova) non si legge mai
    distech.path(EDITION).parent.mkdir(parents=True, exist_ok=True)
    import base64
    distech.path(EDITION).write_bytes(b"plain:" + base64.b64encode(b'{"username":"a","password":"Segreta1"}'))
    assert distech.load(EDITION) is None
    distech.remove(EDITION)


def test_file_rovinato_non_si_legge():
    distech.path(EDITION).parent.mkdir(parents=True, exist_ok=True)
    distech.path(EDITION).write_bytes(b"dpapi:non-base64!")
    assert distech.load(EDITION) is None
    distech.remove(EDITION)


@pytest.mark.skipif(os.name != "nt", reason="DPAPI solo su Windows")
def test_su_windows_la_password_e_cifrata():
    distech.save(EDITION, {"username": "admin", "password": "Segreta1"})
    data = distech.path(EDITION).read_bytes()
    assert data.startswith(b"dpapi:") and b"Segreta1" not in data and b"admin" not in data
    distech.remove(EDITION)


# ---------------------------------------------------------------- view-model
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    return f.make_app(tmp_path_factory, "test_distech")


@pytest.fixture
def gfx(monkeypatch):
    opened = []
    monkeypatch.setattr(distech, "gfx_handler", lambda: HANDLER)
    monkeypatch.setattr(distech, "open_gfx", opened.append)
    distech.remove(EDITION)
    yield opened
    distech.remove(EDITION)


def make_distech(b, instance, address="192.168.1.50", network=None):
    """Una riga dell'elenco diventa un controller Distech su BACnet/IP."""
    for row, item in enumerate(b.devices.items):
        if item["instance"] == instance:
            b.devices.update(row, {"vendorId": distech.VENDOR_ID, "vendor": "Distech Controls, Inc.",
                                   "rawAddress": address, "network": network, "virtual": False})
            return
    raise AssertionError(instance)


@pytest.fixture
def demo(app, gfx):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    lines = []
    backend.bacnet._log_fn = lambda message, level="info": lines.append(message)
    b = backend.bacnet
    assert f.until(lambda: b.gfxInstalled)
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert f.until(lambda: b.running)
    b.discover()
    assert f.until(lambda: not b.discovering and b.devices.count > 2)
    yield backend, b, lines
    backend.shutdown()
    QCoreApplication.processEvents()


def test_i_dispositivi_della_demo_non_sono_distech(demo):
    _, b, _ = demo
    for item in b.devices.items:
        assert item["vendorId"] == 999
        assert not b.isDistech(item["instance"]) and b.gfxHost(item["instance"]) == ""


def test_senza_accesso_chiede_il_dialogo_poi_apre(demo, gfx):
    _, b, lines = demo
    instance = b.devices.items[0]["instance"]
    make_distech(b, instance)
    assert b.isDistech(instance) and b.gfxHost(instance) == "192.168.1.50"
    assert b.openGfx(instance) == "access"
    assert gfx == []
    assert b.setDistechAccess("admin", "Segreta1", True, "443", True, False) == ""
    assert b.distechAccess == {"set": True, "saved": True, "username": "admin", "https": True, "port": "443",
                               "hasPassword": True}
    assert distech.load(EDITION)["password"] == "Segreta1"
    assert b.openGfx(instance) == ""
    assert f.until(lambda: gfx)
    _, params = decode(gfx[0])
    assert params["hostaddress"] == "192.168.1.50" and params["password"] == "Segreta1"
    assert not any("Segreta1" in line for line in lines)
    assert any("EC-gfxProgram" in line and "https://192.168.1.50:443" in line for line in lines)


def test_venti_controller_con_un_solo_accesso(demo, gfx):
    _, b, _ = demo
    instances = [d["instance"] for d in b.devices.items][:3]
    for n, instance in enumerate(instances):
        make_distech(b, instance, f"192.168.1.{60 + n}")
    b.setDistechAccess("admin", "Segreta1", True, "", False, False)
    assert distech.load(EDITION) is None                       # non ricordato: solo in memoria
    for instance in instances:
        assert b.openGfx(instance) == ""
    assert f.until(lambda: len(gfx) == 3)
    assert [decode(u)[1]["hostaddress"] for u in gfx] == ["192.168.1.60", "192.168.1.61", "192.168.1.62"]


def test_password_vuota_nel_dialogo_tiene_quella_di_prima(demo):
    _, b, _ = demo
    b.setDistechAccess("admin", "Segreta1", True, "443", True, False)
    assert b.setDistechAccess("admin", "", False, "80", True, True) == ""
    assert distech.load(EDITION) == {"username": "admin", "password": "Segreta1", "https": False, "port": 80}
    b.forgetDistechAccess()
    assert distech.load(EDITION) is None and not b.distechAccess["set"]


def test_dietro_un_router_o_senza_ec_gfxprogram_non_si_apre(demo, gfx):
    _, b, _ = demo
    instance = b.devices.items[0]["instance"]
    make_distech(b, instance, "2001:5", network=2001)
    assert b.isDistech(instance) and b.gfxHost(instance) == ""
    assert "BACnet/IP" in b.openGfx(instance)
    make_distech(b, instance)
    b._gfx_handler = ""
    assert "non è installato" in b.openGfx(instance)
    assert gfx == []


def test_errore_di_windows_va_nel_log(demo, monkeypatch):
    _, b, lines = demo
    instance = b.devices.items[0]["instance"]
    make_distech(b, instance)
    b.setDistechAccess("admin", "x", True, "443", False, False)

    def fail(url):
        raise OSError("accesso negato")
    monkeypatch.setattr(distech, "open_gfx", fail)
    results = []
    b.gfxOpened.connect(lambda i, ok, text: results.append((i, ok, text)))
    assert b.openGfx(instance) == ""
    assert f.until(lambda: results)
    assert results[0][0] == instance and not results[0][1] and "accesso negato" in results[0][2]


# ---------------------------------------------------------------- finestra vera
def test_pulsante_e_dialogo_in_esplora(app, gfx, tmp_path, monkeypatch):
    ctx = f.open_window(tmp_path, monkeypatch)
    try:
        b = ctx.backend.bacnet
        assert f.until(lambda: b.gfxInstalled)
        b.setField("demo", "true")
        b.setField("whoWait", "0.5")
        b.start()
        assert f.until(lambda: b.running)
        b.discover()
        assert f.until(lambda: not b.discovering and b.devices.count > 2)
        f.go(ctx, ctx.win.property("bacnetOffset"))
        plain, controller = (d["instance"] for d in b.devices.items[:2])
        make_distech(b, controller)
        b.selectNode(f"dev:{plain}")
        assert f.until(lambda: b.deviceInfo.get("instance") == plain)
        f.spin(0.3)
        assert not f.visible(ctx, "openGfxButton")
        b.selectNode(f"dev:{controller}")
        assert f.until(lambda: b.deviceInfo.get("instance") == controller)
        f.click(ctx, f.named(ctx, "openGfxButton"))
        dialog = f.named(ctx, "distechPassword")
        assert gfx == []
        dialog.setProperty("text", "Segreta1")
        f.shot(ctx, tmp_path / "dialogo.png")
        f.click(ctx, f.named(ctx, "distechConfirm"))
        assert f.until(lambda: gfx)
        assert decode(gfx[0])[1]["password"] == "Segreta1"
        assert f.until(lambda: not f.visible(ctx, "distechPassword"))
        f.click(ctx, f.named(ctx, "openGfxButton"))                 # la seconda volta: niente dialogo
        assert f.until(lambda: len(gfx) == 2)
        assert not f.visible(ctx, "distechPassword")
        assert f.own_errors(ctx) == []
    finally:
        f.close_window(ctx)
