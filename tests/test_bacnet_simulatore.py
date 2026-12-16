"""Simulatore BACnet 7.1: il profilo personalizzato e i binary value comandabili.

- i punti scelti dal tecnico: controlli, file .json, comportamento nel tempo;
- il simulatore con quei punti su BACnet/IP in locale: nomi, unita', testi,
  uscite e valori comandabili (un client con una priorita' vince, rilasciando
  si torna al valore del simulatore);
- il BV della Demo: la scrittura resta (prima la simulazione la riscriveva
  dopo un secondo);
- la pagina Simulatore del view-model: aggiungere, modificare, togliere,
  salvare e riaprire, copiare i punti da un dispositivo letto in Esplora.
"""
import json
import os
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import bacnet as bn  # noqa: E402
from core import bacnet_sim as sim_points  # noqa: E402
from core.bacnet_sim import CUSTOM_PROFILE, DEMO_ALL, SimulatedDevices  # noqa: E402
from core.edizione import CURRENT as EDITION  # noqa: E402

POINTS = [
    {"type": "analog-input", "instance": "1", "name": "Temperatura mandata", "units": "degrees-celsius",
     "value": "45,5", "behaviour": "sinusoide", "min": "40", "max": "55", "period": "300"},
    {"type": "analog-output", "instance": "1", "name": "Valvola", "units": "percent", "value": "35"},
    {"type": "binary-value", "instance": "3", "name": "Richiesta caldo", "states": "No, Sì", "value": "Sì"},
    {"type": "multi-state-value", "instance": "1", "name": "Stagione", "states": "Spento, Inverno, Estate",
     "value": "Inverno"},
    {"type": "multi-state-input", "instance": "2", "name": "Modo", "states": "A, B", "value": "1",
     "behaviour": "cicla", "period": "10"},
]


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ punti (senza rete)
def test_punti_controllati_e_normalizzati():
    points = sim_points.check_points(POINTS)
    assert points[0] == {"type": "analog-input", "instance": 1, "name": "Temperatura mandata",
                         "behaviour": "sinusoide", "units": "degrees-celsius", "value": 45.5,
                         "min": 40.0, "max": 55.0, "period": 300.0}
    assert points[2]["value"] == "active" and points[2]["states"] == ["No", "Sì"]    # il testo dello stato vale
    assert points[3]["value"] == 2                                                   # anche il nome dello stato
    assert sim_points.normalize_point({"type": "binary-input", "instance": 4})["name"] == "BI 4"
    bad = [
        ({"type": "loop", "instance": 1}, "tipo di oggetto"),
        ({"type": "analog-input", "instance": "x"}, "istanza"),
        ({"type": "analog-input", "instance": 5000000}, "istanza fuori"),
        ({"type": "analog-input", "instance": 1, "units": "gradi"}, "unità"),
        ({"type": "analog-input", "instance": 1, "value": "tanto"}, "non è un numero"),
        ({"type": "analog-input", "instance": 1, "behaviour": "rampa", "min": 5, "max": 5, "period": 60}, "minimo"),
        ({"type": "analog-input", "instance": 1, "behaviour": "rampa", "min": 0, "max": 5, "period": 1}, "periodo"),
        ({"type": "analog-input", "instance": 1, "behaviour": "alterna"}, "comportamento"),
        ({"type": "binary-output", "instance": 1, "states": "a, b, c"}, "due testi"),
        ({"type": "binary-output", "instance": 1, "value": "forse"}, "active o inactive"),
        ({"type": "multi-state-value", "instance": 1, "states": "solo"}, "almeno due stati"),
        ({"type": "multi-state-value", "instance": 1, "states": "a, b", "value": "3"}, "fuori da 1–2"),
    ]
    for point, message in bad:
        with pytest.raises(ValueError, match=message):
            sim_points.normalize_point(point)
    with pytest.raises(ValueError, match="punto 2: AI 1 c'è già"):
        sim_points.check_points([POINTS[0], dict(POINTS[0], name="Doppione")])


def test_file_dei_punti():
    text = sim_points.points_json(POINTS)
    data = json.loads(text)
    assert data["format"] == EDITION.file_format("bacnet-sim") and len(data["points"]) == len(POINTS)
    assert sim_points.points_from_json(text) == sim_points.check_points(POINTS)
    assert sim_points.points_from_json(json.dumps(POINTS)) == sim_points.check_points(POINTS)   # anche un elenco
    for broken, message in (("{", "JSON"), ('{"format": "altro", "points": []}', "elenco di punti"),
                            ('{"points": [1, 2]}', "elenco di punti")):
        with pytest.raises(ValueError, match=message):
            sim_points.points_from_json(broken)


def test_comportamenti_nel_tempo():
    ramp = sim_points.point_signal(sim_points.normalize_point(
        {"type": "analog-input", "instance": 1, "behaviour": "rampa", "min": 10, "max": 20, "period": 100}))
    assert ramp(0) == 10 and ramp(50) == 15 and ramp(150) == 15
    for behaviour in ("sinusoide", "casuale"):
        signal = sim_points.point_signal(sim_points.normalize_point(
            {"type": "analog-input", "instance": 1, "behaviour": behaviour, "min": 10, "max": 20, "period": 60}))
        values = [signal(t) for t in range(0, 600, 3)]
        assert all(10 - 1e-9 <= v <= 20 + 1e-9 for v in values) and max(values) - min(values) > 5
    toggle = sim_points.point_signal(sim_points.normalize_point(
        {"type": "binary-input", "instance": 1, "behaviour": "alterna", "period": 20}))
    assert (toggle(1), toggle(11)) == ("active", "inactive")
    cycle = sim_points.point_signal(sim_points.normalize_point(
        {"type": "multi-state-input", "instance": 1, "states": "a, b, c", "behaviour": "cicla", "period": 10}))
    assert [cycle(t) for t in (0, 10, 20, 30)] == [1, 2, 3, 1]
    assert sim_points.point_signal(sim_points.normalize_point({"type": "analog-value", "instance": 1})) is None


# ------------------------------------------------------------------ in rete, in locale
def test_simulatore_personalizzato_su_bacnet_ip():
    sim_port, client_port = free_udp_port(), free_udp_port()
    sim = SimulatedDevices()
    with pytest.raises(bn.BacnetError, match="non ha punti"):
        sim.start_ip("127.0.0.1/8", sim_port, 777, "Vuoto", CUSTOM_PROFILE, [])
    sim.start_ip("127.0.0.1/8", sim_port, 777, "Centrale di prova", CUSTOM_PROFILE, POINTS)
    engine = bn.BacnetEngine()
    try:
        engine.start_ip("127.0.0.1/8", client_port, timeout_s=0.5)
        engine.who_is(address=f"127.0.0.1:{sim_port}", wait_s=1)
        names = {bn.object_text(o) for o in engine.object_list(777)}
        assert {"analog-input,1", "analog-output,1", "binary-value,3", "multi-state-value,1",
                "multi-state-input,2"} <= names
        assert bn.format_value(engine.read(777, "analog-input,1", "object-name")) == "Temperatura mandata"
        assert str(engine.read(777, "analog-input,1", "units")) == "degrees-celsius"
        assert 40 <= float(engine.read(777, "analog-input,1", "present-value")) <= 55
        assert bn.format_value(engine.read(777, "binary-value,3", "active-text")) == "Sì"
        assert bn.format_value(engine.read(777, "multi-state-value,1", "present-value")) == "2"
        # un BV comandabile: la scrittura con priorita' resta, il rilascio torna al valore del simulatore
        engine.write(777, "binary-value,3", "present-value", "inactive", priority=8)
        time.sleep(1.5)
        assert str(engine.read(777, "binary-value,3", "present-value")) == "inactive"
        engine.write(777, "binary-value,3", "present-value", "", priority=8)
        assert str(engine.read(777, "binary-value,3", "present-value")) == "active"
        # l'uscita analogica: comandata e rilasciata
        engine.write(777, "analog-output,1", "present-value", "80", priority=8)
        rows = {r["object"]: r for r in sim.snapshot()}
        assert rows["AO 1"]["commanded"] == "8: 80" and rows["AO 1"]["value"] == "80 %"
        engine.write(777, "analog-output,1", "present-value", "", priority=8)
        assert float(engine.read(777, "analog-output,1", "present-value")) == 35
        # il multistato che cicla cambia da solo
        assert str(engine.read(777, "multi-state-input,2", "present-value")) in ("1", "2")
    finally:
        engine.stop()
        sim.stop()


def test_bv_della_demo_tiene_la_scrittura():
    """Il BV "Presenza" della Demo e' simulato (cambia da solo): prima una
    scrittura durava un secondo, ora vince finche' non si rilascia."""
    loop = bn.LoopThread("test-sim-bv")
    sim = SimulatedDevices(loop)
    sim.start_virtual("test-sim-bv")
    engine = bn.BacnetEngine()
    try:
        engine.start_virtual("test-sim-bv", loop_thread=loop, timeout_s=0.5)
        engine.who_is(wait_s=0.5)
        assert engine.read(1001, "binary-value,1", "priority-array") is not None
        for value in ("inactive", "active", "inactive"):
            engine.write(1001, "binary-value,1", "present-value", value, priority=8)
            time.sleep(1.3)                              # piu' di un passo del simulatore
            assert str(engine.read(1001, "binary-value,1", "present-value")) == value
        engine.write(1001, "binary-value,1", "present-value", "", priority=8)     # rilascio: niente errori
        rows = {r["object"]: r for r in sim.snapshot() if r["device"] == 1001}
        assert rows["BV 1"]["commanded"] == ""
    finally:
        engine.stop()
        sim.stop()
        loop.stop()


# ------------------------------------------------------------------ la pagina Simulatore
@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_simulatore")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=8.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


@pytest.fixture
def backend(qt_app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def test_pagina_simulatore_punti(backend, tmp_path):
    import shiboken6
    from frontend.bacnet_backend import BacnetBackend
    b = backend.bacnet
    assert CUSTOM_PROFILE in b.profiles and b.customProfile == CUSTOM_PROFILE
    assert b.pointTypes[0] == "analog-input" and b.pointBehaviours["binary"] == ["fisso", "alterna"]
    assert b.pointFamily("multi-state-output") == "multi" and b.unitSymbol("degrees-celsius") == "°C"
    for point in POINTS:
        assert b.saveCustomPoint(point, -1), b.customError
    rows = b.customPoints.items
    assert [r["object"] for r in rows] == ["AI 1", "AO 1", "BV 3", "MSV 1", "MSI 2"]
    assert rows[0]["value"] == "45.5 °C" and rows[0]["behaviour"] == "sinusoide 40–55 °C, ogni 300 s"
    assert rows[2]["value"] == "Sì (active)" and rows[3]["value"] == "Inverno (2)"
    assert b.nextPointInstance("analog-input") == 2
    # errori: detti nella pagina, il punto non entra
    assert not b.saveCustomPoint({"type": "analog-input", "instance": "1", "name": "Doppio"}, -1)
    assert "AI 1" in b.customError and b.customPoints.count == 5
    assert not b.saveCustomPoint({"type": "analog-input", "instance": "9", "units": "boh"}, -1)
    assert "boh" in b.customError
    # modifica: la riga si riapre nei campi e si salva al suo posto
    fields = b.customPoint(0)
    assert fields["value"] == "45.5" and fields["min"] == "40" and fields["period"] == "300"
    fields.update(name="Mandata", behaviour="fisso")
    assert b.saveCustomPoint(fields, 0) and b.customError == ""
    assert b.customPoints.items[0]["name"] == "Mandata" and b.customPoints.items[0]["behaviour"] == "fisso"
    b.removeCustomPoint(1)
    assert [r["object"] for r in b.customPoints.items] == ["AI 1", "BV 3", "MSV 1", "MSI 2"]
    # restano salvati: un view-model nuovo li ritrova. Si distrugge subito, qui:
    # lasciato al garbage collector, Python potrebbe liberarlo nel thread di
    # BACpypes3 di un test successivo, e un QObject distrutto fuori dal suo
    # thread fa cadere il processo
    again = BacnetBackend()
    try:
        assert [r["object"] for r in again.customPoints.items] == ["AI 1", "BV 3", "MSV 1", "MSI 2"]
    finally:
        shiboken6.delete(again)
    # file .json: salva e riapri
    path = tmp_path / "centrale.json"
    b.saveCustomPointsFile(str(path))
    b.clearCustomPoints()
    assert b.customPoints.count == 0
    b.openCustomPointsFile(str(path))
    assert b.customPoints.count == 4 and b.customError == ""
    (tmp_path / "rotto.json").write_text("non json", encoding="utf-8")
    b.openCustomPointsFile(str(tmp_path / "rotto.json"))
    assert "rotto.json" in b.customError and b.customPoints.count == 4
    # si avvia con i punti scelti
    b.setField("simInterface", "127.0.0.1/8")
    b.setField("simPort", str(free_udp_port()))
    b.setField("simProfile", CUSTOM_PROFILE)
    b.toggleSimulator()
    try:
        assert b.simRunning, b.simError
        assert [r["object"] for r in b.simRows.items] == ["AI 1", "BV 3", "MSV 1", "MSI 2"]
    finally:
        b.toggleSimulator()
    assert not b.simRunning


def test_copia_da_esplora(backend):
    b = backend.bacnet
    assert b.copyableDevice == ""
    b.copyDeviceToCustom()
    assert "Esplora" in b.customError
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    b.selectNode("dev:1001")
    assert wait_for(lambda: not b.objectsLoading and b.copyableDevice.startswith("device,1001"))
    b.copyDeviceToCustom()
    rows = {r["object"]: r for r in b.customPoints.items}
    # ingressi, uscite e valori con nomi, unita' e testi; registri, orari, file... non si simulano
    assert {"AI 1", "AI 2", "AI 3", "AV 1", "AV 2", "BI 1", "BO 1", "BV 1", "MSV 1", "MSV 2"} <= set(rows)
    assert not any(key.startswith(("TL", "SCH", "CAL", "NC", "FILE", "SV", "NP")) for key in rows)
    assert rows["AI 1"]["name"] == "Temperatura ambiente" and rows["AI 1"]["value"].endswith("°C")
    assert rows["BO 1"]["value"] in ("Chiusa (inactive)", "Aperta (active)")
    assert rows["MSV 1"]["value"] == "Comfort (2)"
    assert b.fields["simProfile"] == CUSTOM_PROFILE and b.fields["simName"] == "Regolatore ufficio 1"
