"""BACnet (7.0, versione di prova): il client.

Il motore (core/bacnet.py) contro dispositivi simulati veri (BACpypes3): sulla
rete virtuale della Demo, dove il Who-Is in broadcast funziona come in
impianto, e su BACnet/IP in locale (UDP su 127.0.0.1, Who-Is all'indirizzo).
Poi i casi difficili dei dispositivi veri (niente ReadPropertyMultiple,
elenco degli oggetti troppo lungo senza segmentazione, COV non accettato) e
la sezione BACnet dell'interfaccia (frontend/bacnet_backend.py).
"""
import os
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bacpypes3.apdu import SimpleAckPDU  # noqa: E402
from bacpypes3.app import Application  # noqa: E402
from bacpypes3.local.analog import AnalogValueObject  # noqa: E402
from bacpypes3.local.device import DeviceObject  # noqa: E402

from core import bacnet as bn  # noqa: E402
from core.bacnet_sim import DEMO_ALL, SimulatedDevices  # noqa: E402
from core.ede import build_ede  # noqa: E402
from core.edizione import DEMO_BRAND, NAME  # noqa: E402

NETWORK = "test-bacnet"


@pytest.fixture
def net():
    """Rete virtuale con i dispositivi della Demo e il client."""
    loop = bn.LoopThread("test")
    sim = SimulatedDevices(loop)
    sim.start_virtual(NETWORK)
    engine = bn.BacnetEngine()
    engine.start_virtual(NETWORK, loop_thread=loop, timeout_s=0.5)
    yield engine, sim, loop
    engine.stop()
    sim.stop()
    loop.stop()


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ valori e testi
def test_oggetti_indirizzi_e_valori():
    oid = bn.parse_object("AI 3")
    assert bn.object_text(oid) == "analog-input,3" and bn.object_short(oid) == "AI 3"
    assert bn.object_text(bn.parse_object("multi-state-value,2")) == "multi-state-value,2"
    assert bn.object_text(bn.parse_object("bo:7")) == "binary-output,7"
    for bad in ("", "AI", "tipo,1", "AI x"):
        with pytest.raises(ValueError):
            bn.parse_object(bad)
    assert str(bn.parse_address("192.168.1.20")) == "192.168.1.20"
    assert str(bn.parse_address("192.168.1.20:47809")) == "192.168.1.20:47809"
    with pytest.raises(ValueError):
        bn.parse_address("192.168.1")
    assert str(bn.parse_interface("10.0.0.5/16")) == "10.0.0.5/16"
    assert str(bn.parse_interface("10.0.0.5")) == "10.0.0.5/24"
    with pytest.raises(ValueError, match="scheda di rete"):
        bn.parse_interface("")
    from bacpypes3.primitivedata import Real
    assert bn.format_value(Real(22.200000762939453)) == "22.2"
    assert bn.format_units("degrees-celsius") == "°C" and bn.format_units("no-units") == ""


def test_errori_in_italiano():
    from bacpypes3.apdu import AbortPDU, RejectPDU
    abort = AbortPDU(reason="segmentation-not-supported")
    error = bn._translate(abort)
    assert error.category == "abort" and error.reason == "segmentation-not-supported"
    assert "segmenti" in error.message
    assert bn._translate(AbortPDU(reason="no-response")).category == "timeout"
    reject = bn._translate(RejectPDU(reason="unrecognized-service"))
    assert reject.category == "reject" and "non supportato" in reject.message


# ------------------------------------------------------------------ rete virtuale
def test_who_is_trova_tutti_i_dispositivi(net):
    engine, _, _ = net
    found = engine.who_is(wait_s=0.5)
    assert [d["instance"] for d in found] == DEMO_ALL           # anche il router e i fan coil dietro di lui
    assert all(d["vendorId"] == 999 and d["maxApdu"] == 1024 for d in found)
    routed = {d["instance"]: d for d in found if d["network"] is not None}
    assert sorted(routed) == [5001, 5002] and routed[5001]["address"] == "2001:5"
    # un intervallo di istanze: rispondono solo quelli dentro
    assert [d["instance"] for d in engine.who_is(2000, 3999, wait_s=0.5)] == [2001, 3001]


def test_dati_del_dispositivo_e_oggetti(net):
    engine, _, _ = net
    engine.who_is(wait_s=0.5)
    details = engine.device_details(1001)
    assert details["object-name"] == "Regolatore ufficio 1"
    assert details["vendor-name"] == f"{DEMO_BRAND} Demo Devices" and details["model-name"] == "RA-200"
    assert details["location"] == "Piano 1, ufficio 1"
    oids = engine.object_list(1001)
    assert [bn.object_short(o) for o in oids][:4] == ["DEV 1001", "NP 1", "AI 1", "AI 2"]
    rows = {bn.object_short(r["oid"]): r["values"] for r in engine.objects_summary(1001, oids)}
    assert bn.format_value(rows["AI 1"]["object-name"]) == "Temperatura ambiente"
    assert bn.format_units(rows["AI 1"]["units"]) == "°C"
    assert 18 < float(rows["AI 1"]["present-value"]) < 25
    assert [bn.format_value(t) for t in rows["MSV 1"]["state-text"]] == ["Spento", "Comfort", "Economy", "Antigelo"]
    assert bn.format_value(rows["BI 1"]["active-text"]) == "Aperta"
    everything = dict(engine.read_all(1001, "analog-value,1"))
    assert bn.format_value(everything["priority-array"]) == "tutte libere"
    assert bn.format_value(everything["relinquish-default"]) == "21"


def test_scrittura_con_priorita_e_rilascio(net):
    engine, _, _ = net
    engine.who_is(wait_s=0.5)
    engine.write(1001, "AV 1", "present-value", "23,5", priority=8)
    assert bn.format_value(engine.read(1001, "AV 1", "present-value")) == "23.5"
    assert bn.format_value(engine.read(1001, "AV 1", "priority-array")) == "8: 23.5"
    engine.write(1001, "AV 1", "present-value", "25", priority=12)
    assert bn.format_value(engine.read(1001, "AV 1", "present-value")) == "23.5"   # comanda ancora l'8
    engine.write(1001, "AV 1", "present-value", "", priority=8)                   # rilascio
    assert bn.format_value(engine.read(1001, "AV 1", "present-value")) == "25"
    engine.write(1001, "AV 1", "present-value", "null", priority=12)
    assert bn.format_value(engine.read(1001, "AV 1", "present-value")) == "21"   # relinquish-default
    engine.write(1001, "BO 1", "present-value", "on", priority=8)
    assert bn.format_value(engine.read(1001, "BO 1", "present-value")) == "active"
    engine.write(1001, "MSV 1", "present-value", "3")
    assert bn.format_value(engine.read(1001, "MSV 1", "present-value")) == "3"
    engine.write(1001, "AV 2", "out-of-service", "sì")
    assert bn.format_value(engine.read(1001, "AV 2", "out-of-service")) == "sì"


def test_errori_di_scrittura_e_lettura(net):
    engine, _, _ = net
    engine.who_is(wait_s=0.5)
    with pytest.raises(bn.BacnetError, match="non va bene"):
        engine.write(1001, "AV 1", "present-value", "abc", priority=8)
    with pytest.raises(bn.BacnetError, match="priorità"):
        engine.write(1001, "AV 1", "present-value", "1", priority=17)
    with pytest.raises(bn.BacnetError) as exc:
        engine.read(1001, "AI 99", "present-value")
    assert exc.value.category == "error" and "oggetto inesistente" in exc.value.message
    with pytest.raises(bn.BacnetError, match="sconosciuto"):
        engine.read(7777, "device,7777", "object-name")


def test_cov_manda_i_cambi(net):
    engine, sim, _ = net
    engine.who_is(wait_s=0.5)
    events = []
    key = engine.cov_start(3001, "AI 1", lambda k, ev, data: events.append((ev, data)))
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline and sum(ev == "value" and d[0] == "present-value" for ev, d in events) < 3:
        time.sleep(0.1)
    engine.cov_stop(key)
    assert ("mode", ("cov", "")) in events
    values = [float(d[1]) for ev, d in events if ev == "value" and d[0] == "present-value"]
    assert len(values) >= 3 and len(set(values)) >= 2       # la potenza cambia, arrivano le notifiche


def test_senza_cov_si_legge_ogni_tanto(net):
    """Il device object non accetta COV: si ripiega sulla lettura periodica."""
    engine, _, _ = net
    engine.who_is(wait_s=0.5)
    events = []
    key = engine.cov_start(1001, "device,1001", lambda k, ev, data: events.append((ev, data)), poll_s=1)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(ev == "mode" for ev, _ in events):
        time.sleep(0.1)
    engine.cov_stop(key)
    modes = [d for ev, d in events if ev == "mode"]
    assert modes and modes[0][0] == "polling" and modes[0][1]


# ------------------------------------------------------------------ dispositivi difficili
def _extra_device(loop, instance, mac, count, app_class=Application, **device):
    async def build():            # gli oggetti BACpypes3 si creano nel loop
        dev = DeviceObject(objectIdentifier=("device", instance), objectName=f"Difficile {instance}",
                           vendorIdentifier=999, **device)
        return app_class.from_object_list([dev, bn.virtual_port(NETWORK, mac)] + _values(count))
    return loop.call(build(), 10)


def _values(n):
    return [AnalogValueObject(objectIdentifier=("analog-value", i), objectName=f"Valore {i}", presentValue=float(i),
                              statusFlags=[0, 0, 0, 0], eventState="normal", outOfService=False, units="percent")
            for i in range(1, n + 1)]


class NoRpmApplication(Application):
    """Un dispositivo vecchio: niente ReadPropertyMultiple (risponde con un reject)."""
    do_ReadPropertyMultipleRequest = None


def test_dispositivo_senza_read_property_multiple(net):
    engine, _, loop = net
    app = _extra_device(loop, 5001, 40, 6, NoRpmApplication)
    try:
        engine.who_is(5001, 5001, wait_s=0.5)
        rows = engine.objects_summary(5001, engine.object_list(5001))
        assert 5001 in engine._no_rpm                        # se ne accorge e legge una proprieta' alla volta
        named = {bn.object_short(r["oid"]): bn.format_value(r["values"]["object-name"]) for r in rows}
        assert named["AV 6"] == "Valore 6"
        assert dict(engine.read_all(5001, "analog-value,2"))["present-value"] == 2.0
    finally:
        loop.call(_close(app), 5)


def test_elenco_oggetti_lungo_senza_segmentazione(net):
    """320 oggetti non stanno in una risposta, e il dispositivo non segmenta:
    l'elenco si legge un elemento alla volta."""
    engine, _, loop = net
    app = _extra_device(loop, 5002, 41, 320, segmentationSupported="no-segmentation",
                        maxApduLengthAccepted=480)
    try:
        engine.who_is(5002, 5002, wait_s=0.5)
        steps = []
        oids = engine.object_list(5002, progress=lambda done, total: steps.append((done, total)))
        assert len(oids) == 322 and steps[-1] == (322, 322)
        rows = engine.objects_summary(5002, oids)
        assert len(rows) == 322 and bn.format_value(rows[-1]["values"]["object-name"]) == "Valore 320"
    finally:
        loop.call(_close(app), 5)


class SilentCovApplication(Application):
    """Accetta l'iscrizione COV ma non manda notifiche: come l'ECY-203 con un altro client iscritto
    dallo stesso PC, che prendeva la nostra iscrizione per un rinnovo di quella dell'altro."""

    async def do_SubscribeCOVRequest(self, apdu):
        await self.response(SimpleAckPDU(context=apdu))


def test_cov_accettato_ma_senza_notifiche(net):
    """7.6.1: senza la notifica iniziale il monitor non resta fermo: si legge ogni tanto."""
    engine, _, loop = net
    app = _extra_device(loop, 5003, 42, 2, SilentCovApplication)
    try:
        engine.who_is(5003, 5003, wait_s=0.5)
        events = []
        key = engine.cov_start(5003, "analog-value,2", lambda k, ev, data: events.append((ev, data)),
                               poll_s=1, first_s=1.5)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not any(ev == "value" for ev, _ in events):
            time.sleep(0.1)
        engine.cov_stop(key)
        modes = [d for ev, d in events if ev == "mode"]
        assert modes[0] == ("cov", "") and modes[1][0] == "silent" and "client BACnet" in modes[1][1]
        values = [float(d[1]) for ev, d in events if ev == "value" and d[0] == "present-value"]
        assert values and values[0] == 2.0
    finally:
        loop.call(_close(app), 5)


def test_numeri_di_processo_cov_non_partono_da_1():
    """7.6.1: un valore a caso, lontano dai numeri piccoli che usano gli altri programmi."""
    for _ in range(5):
        first = next(bn.BacnetEngine()._cov_ids)
        assert 1 << 16 <= first < 1 << 21


async def _close(app):
    app.close()


# ------------------------------------------------------------------ BACnet/IP vera, in locale
def test_bacnet_ip_in_locale():
    sim_port, client_port = free_udp_port(), free_udp_port()
    sim = SimulatedDevices()
    sim.start_ip("127.0.0.1/8", sim_port, 555, "Simulatore di prova", "Centrale termica")
    engine = bn.BacnetEngine()
    try:
        engine.start_ip("127.0.0.1/8", client_port, timeout_s=0.5)
        found = engine.who_is(address=f"127.0.0.1:{sim_port}", wait_s=1)
        assert [(d["instance"], d["address"]) for d in found] == [(555, f"127.0.0.1:{sim_port}")]
        assert engine.device_details(555)["object-name"] == "Simulatore di prova"
        engine.write(555, "AO 1", "present-value", "80", priority=8)
        assert bn.format_value(engine.read(555, "AO 1", "present-value")) == "80"
        rows = {r["object"]: r for r in sim.snapshot()}
        assert rows["AO 1"]["commanded"] == "8: 80" and rows["AO 1"]["value"] == "80 %"
        assert rows["BO 1"]["value"] == "In marcia (active)"
        # porta occupata: detto chiaro, niente attesa infinita
        with pytest.raises(bn.BacnetError, match="già usata"):
            bn.BacnetEngine().start_ip("127.0.0.1/8", sim_port)
        # un dispositivo che non risponde: timeout (0,5 s, un tentativo ripetuto)
        engine.add_device(9, f"127.0.0.1:{free_udp_port()}")
        started = time.monotonic()
        with pytest.raises(bn.BacnetError) as exc:
            engine.read(9, "device,9", "object-name")
        assert exc.value.category == "timeout" and time.monotonic() - started < 4
    finally:
        engine.stop()
        sim.stop()


def test_parametri_sbagliati():
    engine = bn.BacnetEngine()
    for interface, port, message in (("", 47808, "scheda di rete"), ("10.0.0.1/24", 70000, "porta"),
                                     ("abc", 47808, "non valida")):
        with pytest.raises(bn.BacnetError, match=message):
            engine.start_ip(interface, port)
    with pytest.raises(bn.BacnetError, match="non avviato"):
        engine.who_is()


# ------------------------------------------------------------------ EDE
def test_ede():
    ede, states = build_ede("Impianto", "Omni-Scanner", [{"instance": 1001, "name": "Reg", "objects": [
        {"type": "analog-input", "instance": 1, "name": "Temp", "description": "", "value": "21.5",
         "units": "degrees-celsius", "states": []},
        {"type": "multi-state-value", "instance": 1, "name": "Modo", "value": "2", "states": ["Off", "Auto"]},
        {"type": "binary-output", "instance": 1, "name": "Pompa; A", "value": "active", "states": ["Ferma", "In marcia"]},
        {"type": "binary-value", "instance": 2, "name": "Altro", "value": "inactive", "states": ["Ferma", "In marcia"]},
    ]}])
    lines = ede.splitlines()
    assert lines[0] == "#Engineering-Data-Exchange - B.I.G.-EU" and lines[1] == "PROJECT_NAME;Impianto"
    rows = [line.split(";") for line in lines if line[:1].isdigit()]
    assert all(len(r) == 16 for r in rows)
    assert rows[0][:5] == ["1001_AI1", "1001", "Temp", "0", "1"] and rows[0][14] == "62"   # °C = 62
    assert rows[1][3] == "19" and rows[1][9] == "Y" and rows[1][13] == "1"
    assert rows[2][2] == "Pompa, A" and rows[2][13] == "2" and rows[3][13] == "2"          # stessi testi, stesso riferimento
    assert states.splitlines()[2:] == ["1;Off;Auto", "2;Ferma;In marcia"]


# ------------------------------------------------------------------ interfaccia
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=15.0):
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
def backend(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def messages(backend, level=None):
    return [i["message"] for i in backend._log.items if level is None or i["level"] == level]


def test_demo_dall_interfaccia(backend, tmp_path):
    from PySide6.QtCore import QUrl
    b = backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    assert b.demo and "rete virtuale" in b.endpoint
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    devices = {d["instance"]: d for d in b.devices.items}
    assert devices[2001]["name"] == "Centrale termica" and devices[2001]["modelName"] == "CT-500"
    assert devices[2001]["address"].endswith("(virtuale)")
    assert devices[5001]["address"] == "rete 2001 · MAC 5"                 # dietro il router
    # oggetti, valori con i testi degli stati, filtro
    b.openDevice(1001)
    assert wait_for(lambda: not b.objectsLoading and b.objects.count > 0)
    rows = {r["short"]: r for r in b.objects.items}
    assert rows["AI 1"]["units"] == "°C" and rows["BI 1"]["value"] in ("Aperta (active)", "Chiusa (inactive)")
    assert rows["MSV 1"]["value"] == "Comfort (2)"          # gli stati partono da 1
    b.setField("filter", "setpoint")
    assert [r["short"] for r in b.objects.items] == ["AV 1", "AV 2"]
    b.setField("filter", "")
    # proprieta' e scrittura
    b.openObject("analog-value,1")
    assert wait_for(lambda: not b.propertiesLoading and b.properties.count > 5)
    results = []
    b.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    b.write("analog-value,1", "present-value", "22,5", "8")
    assert wait_for(lambda: results)
    assert results[0][0] and "Scritto 22,5" in results[0][1]
    assert wait_for(lambda: {p["name"]: p["value"] for p in b.properties.items}.get("priority-array") == "8: 22.5")
    b.release("analog-value,1", "8")
    assert wait_for(lambda: len(results) == 2)
    assert results[1][0] and "Rilasciata la priorità 8" in results[1][1]
    b.write("analog-value,1", "present-value", "abc", "8")
    assert wait_for(lambda: len(results) == 3)
    assert not results[2][0] and "non va bene" in results[2][1]
    # monitor COV
    b.openDevice(3001)
    assert wait_for(lambda: not b.objectsLoading and b.objects.count > 0)
    b.watchMany(["analog-input,1", "analog-input,5", "analog-input,1"])      # il doppione non si aggiunge
    assert b.cov.count == 2 and b.covActive == 2
    assert wait_for(lambda: all(r["mode"] == "COV" and r["count"] >= 1 for r in b.cov.items), 8)
    b.unwatch(0)
    assert b.cov.count == 1 and b.covActive == 1
    # EDE dei dispositivi aperti
    b.exportEde(QUrl.fromLocalFile(str(tmp_path / "impianto.csv")))
    ede = (tmp_path / "impianto_EDE.csv").read_text(encoding="utf-8-sig")
    assert "1001_AV1;1001;Setpoint comfort;2;1" in ede and "3001_AI5;3001;Frequenza;0;5" in ede
    assert (tmp_path / "impianto_StateTexts.csv").exists()
    b.stop()
    assert wait_for(lambda: b.state == "stopped")
    assert any(m.startswith("BACnet avviato in Demo") for m in messages(backend, "success"))


def test_porta_occupata_dall_interfaccia(backend):
    busy = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    busy.bind(("127.0.0.1", 0))
    try:
        b = backend.bacnet
        b.setField("demo", "false")
        b.setField("interface", "127.0.0.1/8")
        b.setField("port", str(busy.getsockname()[1]))
        b.start()
        assert wait_for(lambda: b.state == "stopped" and b.error)
        assert "già usata" in b.error
        assert any("BACnet non avviato" in m for m in messages(backend, "error"))
    finally:
        busy.close()


def test_simulatore_dall_interfaccia(backend):
    b = backend.bacnet
    b.setField("simInterface", "127.0.0.1/8")
    b.setField("simPort", str(free_udp_port()))
    b.setField("simInstance", "4321")
    b.setField("simProfile", "Contatore energia")
    b.toggleSimulator()
    assert b.simRunning and b.simEndpoint.startswith("127.0.0.1/8:")
    assert wait_for(lambda: b.simRows.count == 8)
    assert {r["object"] for r in b.simRows.items} >= {"AI 1", "AI 6", "TL 1", "TLM 1"}
    b.toggleSimulator()
    assert not b.simRunning and b.simRows.count == 0
    assert b.interfaces                                    # almeno la scheda di loopback


def test_log_diviso_per_protocollo(backend):
    """Ogni riga del log sa da che protocollo viene; il filtro tiene anche le
    righe dell'app (avvio, aggiornamenti) con tutti e due."""
    backend.clearLog()
    backend.log("Lettura riuscita: slave 1, holding register 0")
    backend.bacnet.log("BACnet: 3 dispositivi hanno risposto al Who-Is")
    backend.log(f"Aggiornamenti: {NAME} 7.0 è l'ultima versione", "success")
    view = backend.logModel
    sources = [i["source"] for i in backend._log.items]
    assert sources == ["modbus", "bacnet", "app"]
    view.source = "bacnet"
    assert view.count == 2
    view.source = "modbus"
    assert view.count == 2
    view.level = "success"
    assert view.count == 1
    view.level, view.source = "", ""
    assert view.count == 3
    text = backend.diagnostics()
    assert "bacpypes3 " in text and "BACnet: fermo · 0 dispositivi" in text
