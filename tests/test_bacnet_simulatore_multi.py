"""Simulatore BACnet 7.11: piu' dispositivi, ognuno gestito da solo.

- un dispositivo per indirizzo IP del PC, tutti sulla stessa porta;
- un router BACnet simulato con i dispositivi dietro, su una rete virtuale (come
  un bus MS/TP dietro un router vero): si trovano col Who-Is e si leggono come
  "rete:MAC", e ognuno si ferma e riparte da solo mentre il router resta;
- la pagina Simulatore del view-model: l'elenco delle voci, la voce scelta nei
  campi, avvio e arresto di una voce o di tutte, salvataggio, il simulatore di
  prima della 7.11 che diventa la prima voce.

In locale: gli indirizzi 127.0.0.x sono tutti del PC. Il Who-Is in broadcast su
127.255.255.255 lo consegna solo il loopback di Linux (come nelle altre prove).
"""
import json
import os
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import bacnet as bn  # noqa: E402
from core.bacnet_sim import CUSTOM_PROFILE, SimulatedDevices  # noqa: E402

LINUX_BROADCAST = pytest.mark.skipif(os.name == "nt", reason="broadcast su 127.255.255.255: solo il loopback di Linux")


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def found(engine, **kwargs):
    return sorted((d["instance"], d["address"]) for d in engine.who_is(**kwargs))


# ------------------------------------------------------------------ motore
def test_un_dispositivo_per_ip_sulla_stessa_porta():
    port = free_udp_port()
    first, second = SimulatedDevices(), SimulatedDevices()
    first.start_ip("127.0.0.41/8", port, 4101, "Primo", "Regolatore ambiente")
    second.start_ip("127.0.0.42/8", port, 4102, "Secondo", "Contatore energia")
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", free_udp_port(), timeout_s=1)
    try:
        assert found(engine, address=f"127.0.0.41:{port}", wait_s=1) == [(4101, f"127.0.0.41:{port}")]
        assert found(engine, address=f"127.0.0.42:{port}", wait_s=1) == [(4102, f"127.0.0.42:{port}")]
        assert bn.format_value(engine.read(4102, "device,4102", "object-name")) == "Secondo"
        first.stop()                                     # l'altro resta in rete
        assert found(engine, address=f"127.0.0.41:{port}", wait_s=0.6) == []
        assert bn.format_value(engine.read(4102, "device,4102", "object-name")) == "Secondo"
    finally:
        engine.stop()
        first.stop()
        second.stop()


def test_router_e_dispositivi_dietro():
    port = free_udp_port()
    router = SimulatedDevices()
    router.start_router("127.0.0.43/8", port, 9200, "Router di prova", 300)
    a, b = SimulatedDevices(), SimulatedDevices()
    try:
        a.start_routed(router, 2, 5201, "Dietro A", "Regolatore ambiente")
        b.start_routed(router, 3, 5202, "Dietro B", "Fan coil")
        assert router.endpoint == f"127.0.0.43/8:{port}" and a.endpoint == "rete 300 · MAC 2"
        with pytest.raises(bn.BacnetError, match="MAC"):
            SimulatedDevices().start_routed(router, 1, 5299, "x", "Fan coil")     # il MAC 1 e' del router
        with pytest.raises(bn.BacnetError, match="rete virtuale"):
            SimulatedDevices().start_router("127.0.0.44/8", port, 9201, "x", 0)
    finally:
        a.stop()
        b.stop()
        router.stop()
    assert not router.running and router.routed_network is None
    with pytest.raises(bn.BacnetError, match="router"):
        SimulatedDevices().start_routed(router, 2, 5203, "x", "Fan coil")


@LINUX_BROADCAST
def test_router_si_trova_col_who_is_e_ogni_dispositivo_va_da_solo():
    port = free_udp_port()
    router, a, b, ip = SimulatedDevices(), SimulatedDevices(), SimulatedDevices(), SimulatedDevices()
    router.start_router("127.0.0.45/8", port, 9300, "Router", 400)
    a.start_routed(router, 2, 5301, "A", "Regolatore ambiente")
    b.start_routed(router, 3, 5302, "B", "Contatore energia")
    ip.start_ip("127.0.0.46/8", port, 6301, "Su un IP", "Luci di piano")
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", port, timeout_s=1, share_port=True)
    try:
        assert found(engine, wait_s=1.5) == [(5301, "400:2"), (5302, "400:3"), (6301, f"127.0.0.46:{port}"),
                                             (9300, f"127.0.0.45:{port}")]
        assert bn.format_value(engine.read(5302, "device,5302", "object-name")) == "B"
        a.stop()                                          # il router e B restano
        assert [i for i, _ in found(engine, wait_s=1.5)] == [5302, 6301, 9300]
        again = SimulatedDevices()
        again.start_routed(router, 2, 5301, "A di nuovo", "Regolatore ambiente")
        try:
            assert [i for i, _ in found(engine, wait_s=1.5)] == [5301, 5302, 6301, 9300]
            assert bn.format_value(engine.read(5301, "device,5301", "object-name")) == "A di nuovo"
        finally:
            again.stop()
    finally:
        engine.stop()
        for sim in (a, b, ip, router):
            sim.stop()


# ------------------------------------------------------------------ view-model
@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_simulatore_multi")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def backend(qt_app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def wait_for(condition, timeout=20.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


def rows(b):
    return [(r["kind"], r["instance"], r["state"], r["address"]) for r in b.simDevices.items]


def test_elenco_delle_voci_e_campi_della_voce_scelta(backend):
    b = backend.bacnet
    assert b.simDevices.count == 1 and b.simKind == "ip"             # il simulatore di prima
    b.setField("simInterface", "127.0.0.51/8")
    b.setField("simPort", "47950")
    b.addSimDevice("router")
    assert b.simSelected == 1 and b.simKind == "router" and b.simHasRouter
    assert b.fields["simNetwork"] == "100" and b.fields["simInstance"] == "1235"
    b.setField("simNetwork", "250")
    b.addSimDevice("router")                                          # uno solo: si sceglie quello che c'e'
    assert b.simDevices.count == 2 and b.simSelected == 1
    b.addSimDevice("routed")
    b.addSimDevice("routed")
    assert b.simMac == "3" and b.simRouterNetwork == "250"
    assert [r[0] for r in rows(b)] == ["ip", "router", "routed", "routed"]
    assert [r[1] for r in rows(b)] == ["1234", "1235", "1236", "1237"]
    assert rows(b)[2][3] == "rete 250 · MAC 2"
    b.setField("simName", "Contatore")                                # nella voce scelta, non nelle altre
    b.selectSimDevice(0)
    assert b.fields["simInterface"] == "127.0.0.51/8" and b.fields["simName"] != "Contatore"
    assert b.simDevices.items[3]["name"] == "Contatore"
    b.duplicateSimDevice(0)
    assert b.simSelected == 4 and b.fields["simInstance"] == "1238" and b.simKind == "ip"
    b.removeSimDevice(4)
    assert b.simDevices.count == 4 and b.simSelected == 3


def test_ogni_voce_ha_i_suoi_punti_e_tutto_resta_salvato(backend):
    from frontend.bacnet_backend import BacnetBackend
    b = backend.bacnet
    b.setField("simProfile", CUSTOM_PROFILE)
    assert b.saveCustomPoint({"type": "analog-value", "instance": "7", "name": "Setpoint", "value": "21"}, -1)
    b.addSimDevice("ip")
    assert b.customPoints.count == 0                                   # la voce nuova non ha i punti dell'altra
    b.setField("simProfile", CUSTOM_PROFILE)
    assert b.saveCustomPoint({"type": "binary-value", "instance": "1", "name": "Pompa"}, -1)
    b.selectSimDevice(0)
    assert [r["name"] for r in b.customPoints.items] == ["Setpoint"]
    again = BacnetBackend()
    try:
        assert again.simDevices.count == 2 and again.simSelected == 0
        assert [r["name"] for r in again.customPoints.items] == ["Setpoint"]
        again.selectSimDevice(1)
        assert [r["name"] for r in again.customPoints.items] == ["Pompa"]
    finally:
        again.shutdown()


def test_simulatore_di_prima_diventa_la_prima_voce(qt_app):
    from PySide6.QtCore import QSettings
    from core import bacnet_sim as sim_points
    from frontend.bacnet_backend import BacnetBackend
    settings = QSettings()
    settings.clear()
    settings.setValue("bacnet/simInterface", "127.0.0.52/8")
    settings.setValue("bacnet/simPort", "47960")
    settings.setValue("bacnet/simInstance", "777")
    settings.setValue("bacnet/simName", "Il mio simulatore")
    settings.setValue("bacnet/simProfile", CUSTOM_PROFILE)
    settings.setValue("bacnet/simPoints", sim_points.points_json(
        sim_points.check_points([{"type": "analog-input", "instance": 3, "name": "Mandata"}])))
    b = BacnetBackend()
    try:
        assert b.simDevices.count == 1 and b.simKind == "ip"
        assert (b.fields["simInterface"], b.fields["simPort"], b.fields["simInstance"]) == ("127.0.0.52/8", "47960", "777")
        assert b.fields["simName"] == "Il mio simulatore" and b.fields["simProfile"] == CUSTOM_PROFILE
        assert [r["name"] for r in b.customPoints.items] == ["Mandata"]
        assert json.loads(settings.value("bacnet/simDevices", "[]") or "[]") == []    # si salva al primo cambio
    finally:
        b.shutdown()


def test_avvio_e_arresto_di_una_voce_o_di_tutte(backend):
    b = backend.bacnet
    port = free_udp_port()
    b.setField("simInterface", "127.0.0.53/8")
    b.setField("simPort", str(port))
    b.addSimDevice("routed")                                          # dietro un router che non c'e'
    b.toggleSimulator()
    assert not b.simRunning and "router" in b.simError
    assert b.simDevices.items[1]["state"] == "Non partito" and b.simDevices.items[1]["error"]
    b.addSimDevice("router")
    b.setField("simInterface", "127.0.0.54/8")
    b.setField("simPort", str(port))
    b.selectSimDevice(1)
    b.toggleSimulator()                                               # parte anche il router
    try:
        assert b.simRunning, b.simError
        assert b.simActive == 2 and [r["running"] for r in b.simDevices.items] == [False, True, True]
        assert b.simEndpoint == "rete 100 · MAC 2"
        b.addSimDevice("ip")
        b.setField("simInterface", "127.0.0.55/8")
        b.setField("simPort", str(port))
        b.setField("simInstance", b.simDevices.items[1]["instance"])  # la stessa istanza di una voce in rete
        b.toggleSimulator()
        assert not b.simRunning and "istanza" in b.simError
        b.setField("simInstance", "4444")
        b.startAllSims()                                              # in sottofondo
        assert wait_for(lambda: b.simStarting == 0)
        assert b.simActive == 4, [r["error"] for r in b.simDevices.items]
        assert b.simSummary == "4 simulati"
        b.selectSimDevice(2)                                          # il router: si ferma con chi sta dietro
        b.toggleSimulator()
        assert b.simActive == 2 and [r["running"] for r in b.simDevices.items] == [True, False, False, True]
    finally:
        b.stopAllSims()
    assert b.simActive == 0 and b.simSummary == ""


def test_tanti_dispositivi_partono_in_sottofondo(backend):
    """7.12: "Avvia tutti" con tanti dispositivi non ferma la finestra; ognuno su un suo IP."""
    b = backend.bacnet
    port = free_udp_port()
    b.setField("simInterface", "127.0.3.1/8")
    b.setField("simPort", str(port))
    assert b.addSimRange("127.0.3.2/8", "39", "Fan coil") == ""
    for row in range(1, 40):
        b.selectSimDevice(row)
        b.setField("simPort", str(port))
    started = time.monotonic()
    b.startAllSims()
    assert time.monotonic() - started < 1.0                   # la finestra resta libera
    assert b.simStarting > 0 and "Avvio…" in [r["state"] for r in b.simDevices.items]
    try:
        assert wait_for(lambda: b.simStarting == 0, timeout=60)
        assert b.simActive == 40, [r["error"] for r in b.simDevices.items if r["error"]]
    finally:
        b.stopAllSims()



def test_ferma_tutti_durante_l_avvio_non_lascia_nessuno_in_rete(backend):
    """7.12: Ferma tutti (o Ferma) mentre i dispositivi partono in sottofondo: chi arriva dopo
    si ferma da solo; Avvia/Ferma su una voce in avvio non fa nulla."""
    b = backend.bacnet
    port = free_udp_port()
    b.setField("simInterface", "127.0.5.1/8")
    b.setField("simPort", str(port))
    assert b.addSimRange("127.0.5.2/8", "19", "Fan coil") == ""
    for row in range(1, 20):
        b.selectSimDevice(row)
        b.setField("simPort", str(port))
    b.startAllSims()
    assert b.simStarting == 20
    b.toggleSimDevice(3)                                      # in avvio: niente
    assert b.simStarting == 20 and b.simActive == 0
    b.stopAllSims()
    assert b.simStarting == 0 and [r["state"] for r in b.simDevices.items] == ["Fermo"] * 20
    started = time.monotonic()
    while time.monotonic() - started < 5:                     # gli avvii in volo arrivano e si fermano
        wait_for(lambda: False, timeout=0.2)
    assert b.simActive == 0 and not any(r["running"] for r in b.simDevices.items)
    b.toggleSimDevice(0)                                      # e la voce riparte normalmente
    try:
        assert b.simActive == 1
    finally:
        b.stopAllSims()


def test_togli_tutti(backend):
    """7.12: Togli tutti ferma e toglie ogni voce (router e dietro il router compresi); ne resta
    una nuova su un IP, salvata. Mentre si aggiungono IP non fa nulla."""
    from PySide6.QtCore import QSettings
    b = backend.bacnet
    port = free_udp_port()
    b.setField("simInterface", "127.0.6.1/8")
    b.setField("simPort", str(port))
    assert b.addSimRange("127.0.6.2/8", "5", "Fan coil") == ""
    b.addSimDevice("router")
    b.setField("simInterface", "127.0.6.20/8")
    b.addSimDevice("routed")
    for row in range(b.simDevices.count):
        b.selectSimDevice(row)
        if b.simKind != "routed":
            b.setField("simPort", str(port))
    b.startAllSims()
    assert wait_for(lambda: b.simStarting == 0) and b.simActive == 8
    b._sim_busy = "Aggiunta di 127.0.6.30…"                        # IP in aggiunta: aspetta
    b.removeAllSimDevices()
    assert b.simDevices.count == 8 and b.simActive == 8
    b._sim_busy = ""
    b.removeAllSimDevices()
    items = b.simDevices.items
    assert b.simActive == 0 and len(items) == 1 and items[0]["kind"] == "ip" and items[0]["state"] == "Fermo"
    assert b.simSelected == 0 and b.simKind == "ip" and b.fields["simInstance"] == "1234"
    assert not b.simHasRouter
    saved = json.loads(QSettings().value("bacnet/simDevices"))
    assert len(saved) == 1 and saved[0]["kind"] == "ip"
