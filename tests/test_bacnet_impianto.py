"""7.16: l'impianto dietro i dispositivi simulati, i guasti e i problemi a richiesta.

- l'impianto (core/bacnet_plant.py) a tempo accelerato, senza rete: il regolatore scalda fino al
  setpoint attivo (Comfort solo in orario), chiude la valvola con la finestra aperta, la CO2
  segue la presenza; la centrale porta la mandata sulla curva climatica, una miscelatrice forzata
  la manda in allarme, in estate pompa e bruciatore si fermano; fan coil, contatore e luci;
- comando e stato reale: il feedback-value arriva dopo la corsa dell'attuatore, il bruciatore in
  blocco non si accende e scatta "comando non eseguito" (COMMAND_FAILURE);
- i guasti di un oggetto (reliability, bloccato, fuori servizio) e i problemi di un dispositivo
  (non risponde, lento, scritture rifiutate, senza COV) visti da un client sulla rete virtuale;
- la pagina Simulatore del view-model: comandi, log, stato nell'elenco, comportamento del profilo.
"""
import asyncio
import os
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bacpypes3.basetypes import BinaryPV  # noqa: E402
from bacpypes3.primitivedata import Null, Real, Unsigned  # noqa: E402

from core import bacnet as bn  # noqa: E402
from core import bacnet_sim as sim  # noqa: E402
from core.bacnet_plant import BoilerPlant, make_plant  # noqa: E402

NETWORK = "test-impianto"


@pytest.fixture
def loop():
    thread = bn.LoopThread("test-impianto")
    yield thread
    thread.stop()


class Device:
    """Un dispositivo simulato senza rete, con il suo impianto, fatto andare a mano."""

    def __init__(self, loop, profile):
        self.loop = loop

        async def build():
            objects = sim.build_objects(profile)
            app = sim.SimApplication.from_object_list([sim.build_device(9100, "Prova", profile)]
                                                      + [o for o, _ in objects])
            return app, objects

        self.app, objects = loop.call(build(), 10)
        self.objects = {f"{o.objectIdentifier[0]},{int(o.objectIdentifier[1])}": o for o, _ in objects}
        self.plant = make_plant(profile, objects)
        self.t = 0

    def __getitem__(self, key):
        return self.objects[key]

    def run(self, seconds):
        """seconds secondi di impianto, a passi di un secondo (in un attimo)."""
        async def go():
            for _ in range(int(seconds)):
                self.t += 1
                self.plant.step(float(self.t), 1.0)
            await asyncio.sleep(0)

        self.loop.call(go(), 30)

    def set(self, key, value):
        """Come farebbe il simulatore (ingressi) o un cambio a mano."""
        self.loop.call(self._set(key, value), 5)

    async def _set(self, key, value):
        setattr(self.objects[key], "presentValue", value)

    def write(self, key, value, priority=8):
        """Come un client: WriteProperty con una priorita' (None rilascia)."""
        async def go():
            obj = self.objects[key]
            typed = (Null(()) if value is None else BinaryPV(value) if isinstance(value, str)
                     else Unsigned(value) if isinstance(value, int) else Real(value))
            await obj.write_property("presentValue", typed, priority=priority)

        self.loop.call(go(), 5)

    def value(self, key):
        raw = self.objects[key].presentValue
        try:
            return float(raw)
        except (TypeError, ValueError):
            return str(raw)

    def close(self):
        self.loop.call(self._close(), 5)

    async def _close(self):
        self.app.close()


@pytest.fixture
def device(loop):
    made = []

    def make(profile):
        made.append(Device(loop, profile))
        return made[-1]

    yield make
    for d in made:
        d.close()


# ------------------------------------------------------------------ l'impianto, senza rete
def test_regolatore_scalda_fino_al_setpoint(device):
    room = device("Regolatore ambiente")
    room.set("multi-state-value,2", 1)                    # l'orario dice Occupato
    room.set("binary-input,1", "inactive")
    room.write("analog-value,1", 24.0)                    # setpoint comfort scritto da un client
    room.run(2)
    valve = room["binary-output,1"]
    assert str(valve.presentValue) == "active"            # fa freddo: la regolazione apre
    assert str(valve.feedbackValue) == "inactive"         # ma la valvola e' ancora in corsa
    room.run(20)
    assert str(valve.feedbackValue) == "active"
    start = room.value("analog-input,1")
    room.run(600)
    assert room.value("analog-input,1") > start + 1.5     # in 10 minuti si sente
    room.run(1200)
    assert abs(room.value("analog-input,1") - 24.0) < 1.0  # e poi ci resta attorno
    # fuori orario vale l'economy (18): la valvola chiude, la stanza si raffredda
    room.set("multi-state-value,2", 2)
    room.run(2)
    assert str(valve.presentValue) == "inactive"
    room.run(1800)
    assert abs(room.value("analog-input,1") - 18.0) < 1.0


def test_finestra_aperta_e_co2(device):
    room = device("Regolatore ambiente")
    room.set("multi-state-value,2", 1)
    room.write("analog-value,1", 26.0)
    room.run(30)
    assert str(room["binary-output,1"].presentValue) == "active"
    room.set("binary-input,1", "active")                  # finestra aperta
    before = room.value("analog-input,1")
    room.run(3)
    assert str(room["binary-output,1"].presentValue) == "inactive"
    room.run(300)
    assert room.value("analog-input,1") < before - 1.0
    # la CO2 sale con la presenza e scende senza
    room.set("binary-input,1", "inactive")
    room.write("binary-value,1", "active")
    co2 = room.value("analog-input,3")
    room.run(600)
    assert room.value("analog-input,3") > max(co2, 900)
    room.write("binary-value,1", "inactive")
    room.run(1200)
    assert room.value("analog-input,3") < 500
    # Spento: niente riscaldamento anche al freddo
    room.write("multi-state-value,1", 1)
    room.run(3)
    assert str(room["binary-output,1"].presentValue) == "inactive"


def test_centrale_curva_climatica_e_valvola_forzata(device):
    plant = device("Centrale termica")
    plant.set("analog-input,3", 5.0)                      # esterna: la curva chiede 63 °C
    plant.run(1800)
    curve = BoilerPlant.curve(5.0)
    assert abs(plant.value("analog-input,1") - curve) < 2.0
    assert plant.value("analog-input,2") < plant.value("analog-input,1")     # il ritorno e' piu' freddo
    # un client forza la miscelatrice: la mandata sale oltre il limite e va in allarme
    plant.write("analog-output,1", 100.0)
    plant.run(240)
    assert plant.value("analog-input,1") > 67.5
    assert str(plant["analog-input,1"].eventState) == "high-limit"
    # rilasciata: la regolazione riparte da dove era, non da zero
    plant.write("analog-output,1", None)
    plant.run(2)
    assert plant.value("analog-output,1") > 30
    plant.run(1200)
    assert abs(plant.value("analog-input,1") - curve) < 3.0
    # estate: pompa e bruciatore si fermano da soli, l'acqua si raffredda
    plant.write("multi-state-value,1", 3)
    plant.run(20)
    assert str(plant["binary-output,1"].presentValue) == "inactive"
    assert str(plant["binary-output,1"].feedbackValue) == "inactive"
    hot = plant.value("analog-input,1")
    plant.run(900)
    assert plant.value("analog-input,1") < hot - 10


def test_bruciatore_in_blocco_comando_non_eseguito(device):
    plant = device("Centrale termica")
    burner = plant["binary-output,2"]
    plant.loop.call(_set_attr(burner, "timeDelay", 1), 5)     # il ritardo vero e' 30 s
    plant.run(5)
    assert str(burner.feedbackValue) == "active" and str(burner.eventState) == "normal"
    plant.set("binary-input,1", "active")                 # blocco bruciatore
    plant.run(12)
    assert str(burner.presentValue) == "active"           # comandato acceso...
    assert str(burner.feedbackValue) == "inactive"        # ...ma spento davvero
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and str(burner.eventState) != "offnormal":
        time.sleep(0.1)
    assert str(burner.eventState) == "offnormal"
    assert [int(b) for b in burner.ackedTransitions][0] == 0          # da riconoscere (classe 1)
    assert "stato reale: Spento" in sim._value_text(burner)
    plant.set("binary-input,1", "inactive")               # riarmo: dopo la corsa torna acceso
    plant.run(12)
    assert str(burner.feedbackValue) == "active"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and str(burner.eventState) != "normal":
        time.sleep(0.1)
    assert str(burner.eventState) == "normal"


async def _set_attr(obj, name, value):
    setattr(obj, name, value)


def test_attuatore_bloccato_non_segue_il_comando(device):
    plant = device("Centrale termica")
    pump = plant["binary-output,1"]
    plant.run(5)
    plant.loop.call(_set_attr(pump, "_frozen", True), 5)
    plant.write("binary-output,1", "inactive")
    plant.run(30)
    assert str(pump.presentValue) == "inactive" and str(pump.feedbackValue) == "active"
    assert "stato reale: In marcia" in sim._value_text(pump)


def test_fan_coil_contatore_e_luci(device):
    fan = device("Fan coil")
    fan.write("analog-value,1", 26.0)
    fan.run(2)
    assert str(fan["binary-output,1"].presentValue) == "active"
    fan.write("multi-state-value,1", 1)                   # Spento: valvola chiusa
    fan.run(2)
    assert str(fan["binary-output,1"].presentValue) == "inactive"

    meter = device("Contatore energia")
    meter.set("analog-input,1", 36.0)
    meter.set("analog-input,3", 230.0)
    meter.set("analog-input,6", 0.9)
    energy = meter.value("analog-input,2")
    meter.run(3600)
    assert meter.value("analog-input,2") == pytest.approx(energy + 36.0, abs=0.05)
    # 7.17: le misure hanno le cifre di un sensore vero (qui una decimale)
    assert meter.value("analog-input,4") == pytest.approx(36000 / (3 * 230 * 0.9), abs=0.05)

    lights = device("Luci di piano")
    lights.set("binary-input,5", "active")
    lights.run(1)
    assert str(lights["binary-output,5"].presentValue) == "active"
    lights.set("binary-input,5", "inactive")
    lights.run(20)
    assert str(lights["binary-output,5"].presentValue) == "active"       # resta accesa 30 s
    lights.run(15)
    assert str(lights["binary-output,5"].presentValue) == "inactive"
    lights.write("binary-output,5", "active")             # scritta con una priorita' resta
    lights.run(60)
    assert str(lights["binary-output,5"].presentValue) == "active"


def test_profili_senza_impianto():
    assert make_plant(sim.CUSTOM_PROFILE, []) is None and make_plant(None, []) is None


# ------------------------------------------------------------------ guasti e problemi, sulla rete
@pytest.fixture
def net(loop):
    devices = sim.SimulatedDevices(loop)
    devices.start_virtual(NETWORK)
    engine = bn.BacnetEngine()
    engine.start_virtual(NETWORK, loop_thread=loop, timeout_s=2)
    engine.who_is(wait_s=0.5)
    yield engine, devices
    engine.stop()
    devices.stop()


def test_guasto_bloccato_e_fuori_servizio(net):
    engine, devices = net
    # guasto di un ingresso con allarme: reliability, status-flags e event-state FAULT
    assert devices.set_object_fault(1001, "analog-input,3", "fault", True) == "AI 3"
    assert bn.format_value(engine.read(1001, "analog-input,3", "reliability")) == "open-loop"
    assert "fault" in bn.format_value(engine.read(1001, "analog-input,3", "status-flags"))
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and bn.format_value(engine.read(1001, "analog-input,3", "event-state")) != "fault":
        time.sleep(0.1)
    assert bn.format_value(engine.read(1001, "analog-input,3", "event-state")) == "fault"
    rows = {r["object"]: r for r in devices.snapshot() if r["device"] == 1001}
    assert rows["AI 3"]["fault"] == "guasto" and rows["AI 3"]["faults"] == ["fault"] and rows["AI 3"]["io"]
    devices.set_object_fault(1001, "analog-input,3", "fault", False)
    assert "fault" not in bn.format_value(engine.read(1001, "analog-input,3", "status-flags"))
    # bloccato: il simulatore non lo muove piu' (la potenza del contatore cambia ogni secondo)
    devices.set_object_fault(3001, "analog-input,1", "frozen", True)
    first = bn.format_value(engine.read(3001, "analog-input,1", "present-value"))
    time.sleep(2.5)
    assert bn.format_value(engine.read(3001, "analog-input,1", "present-value")) == first
    devices.set_object_fault(3001, "analog-input,1", "frozen", False)
    time.sleep(2.5)
    assert bn.format_value(engine.read(3001, "analog-input,1", "present-value")) != first
    # fuori servizio: lo dice il dispositivo, e un client puo' scriverne il valore
    devices.set_object_fault(1001, "analog-input,1", "oos", True)
    assert bn.format_value(engine.read(1001, "analog-input,1", "out-of-service")) == "sì"
    engine.write(1001, "analog-input,1", "present-value", "15")
    time.sleep(1.5)
    assert bn.format_value(engine.read(1001, "analog-input,1", "present-value")) == "15"
    # non su registri, orari e simili; oggetto sconosciuto
    with pytest.raises(bn.BacnetError, match="solo su ingressi"):
        devices.set_object_fault(1001, "trend-log,1", "fault", True)
    with pytest.raises(bn.BacnetError, match="non trovato"):
        devices.set_object_fault(1001, "analog-input,99", "fault", True)


def test_problemi_del_dispositivo(net):
    engine, devices = net
    # rifiuta le scritture
    devices.set_device_fault("readonly", True)
    with pytest.raises(bn.BacnetError):
        engine.write(1001, "analog-value,1", "present-value", "23", priority=8)
    devices.set_device_fault("readonly", False)
    engine.write(1001, "analog-value,1", "present-value", "23", priority=8)
    # senza COV: l'iscrizione e' rifiutata, il client legge il valore ogni tanto
    devices.set_device_fault("nocov", True)
    events = []
    key = engine.cov_start(1001, "analog-input,1", lambda k, ev, data: events.append((ev, data)), poll_s=1)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and not any(ev == "mode" for ev, _ in events):
        time.sleep(0.1)
    engine.cov_stop(key)
    assert [d for ev, d in events if ev == "mode"][0][0] == "polling"
    devices.set_device_fault("nocov", False)
    # lento: risponde, ma dopo SLOW_S
    devices.set_device_fault("slow", True)
    start = time.monotonic()
    engine.read(1001, "analog-input,1", "present-value")
    assert time.monotonic() - start >= sim.SLOW_S
    devices.set_device_fault("slow", False)
    assert devices.device_faults == set()
    # non risponde: niente letture e niente I-Am
    devices.set_device_fault("offline", True)
    assert devices.device_faults == {"offline"}
    with pytest.raises(bn.BacnetError):
        engine.read(1002, "analog-input,1", "present-value")
    assert not engine.who_is(1002, 1002, wait_s=0.5)
    devices.set_device_fault("offline", False)
    assert [d["instance"] for d in engine.who_is(1002, 1002, wait_s=0.5)] == [1002]
    with pytest.raises(ValueError):
        devices.set_device_fault("boh", True)


# ------------------------------------------------------------------ la pagina Simulatore
@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_impianto")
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


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_pagina_simulatore_guasti_e_problemi(backend):
    b = backend.bacnet
    logs = lambda: [i["message"] for i in backend._log.items]          # noqa: E731
    b.setField("simProfile", "Centrale termica")
    assert "curva climatica" in b.simBehaviour
    b.setField("simInterface", "127.0.0.1/8")
    b.setField("simPort", str(free_udp_port()))
    b.setField("simName", "Centrale prova")
    # prima di avviarlo i problemi non si simulano
    b.simDeviceFault(b.simSelected, "offline", True)
    assert any("prima di simularne un problema" in m for m in logs())
    b.toggleSimulator()
    try:
        assert b.simRunning, b.simError
        assert wait_for(lambda: b.simRows.count > 0)
        rows = b.simRows.items
        row = next(i for i, r in enumerate(rows) if r["object"] == "AI 1")
        assert rows[row]["key"] == "analog-input,1" and rows[row]["io"] and rows[row]["fault"] == ""
        assert not next(r for r in rows if r["object"] == "TL 1")["io"]
        b.simObjectFault(row, "fault", True)
        assert wait_for(lambda: b.simRows.items[row]["fault"] == "guasto" and b.simRows.items[row]["isFault"])
        assert any("AI 1 ora è guasto" in m for m in logs())
        b.simObjectFault(row, "fault", False)
        assert wait_for(lambda: b.simRows.items[row]["fault"] == "" and any("AI 1 non è più guasto" in m for m in logs()))
        # problemi del dispositivo: stato nell'elenco e riga nel log
        b.simDeviceFault(b.simSelected, "nocov", True)
        item = b.simDevices.get(b.simSelected)
        assert item["state"] == "Senza COV" and item["tone"] == "warning" and item["faults"] == ["nocov"]
        assert any("non accetta più le iscrizioni COV" in m for m in logs())
        b.simDeviceFault(b.simSelected, "offline", True)
        item = b.simDevices.get(b.simSelected)
        assert item["state"] == "2 problemi" and item["tone"] == "danger"
        b.simDeviceFault(b.simSelected, "offline", False)
        b.simDeviceFault(b.simSelected, "nocov", False)
        assert b.simDevices.get(b.simSelected)["state"] == "In rete"
    finally:
        b.toggleSimulator()
    assert not b.simRunning
    # il router non ha un impianto da descrivere
    b.addSimDevice("router")
    assert b.simKind == "router" and b.simBehaviour == ""


def test_un_solo_segnale_per_nome(qt_app):
    """Bug dalla 7.13.1 (trovato nella 7.16 guardando le schermate): simChanged dichiarato sia nel
    mixin del Simulatore sia in BacnetBackend. Le proprieta' del mixin avvisavano il primo, il codice
    emetteva il secondo: dopo Avvia la pagina restava su "Avvia" e i pulsanti non si aggiornavano."""
    from frontend.backend import Backend
    from frontend.bacnet_backend import BacnetBackend
    from frontend.layout_prefs import LayoutPrefs
    for klass in (Backend, BacnetBackend, LayoutPrefs):
        meta = klass.staticMetaObject
        signals = [bytes(meta.method(i).methodSignature()).decode() for i in range(meta.methodCount())
                   if meta.method(i).methodType().name == "Signal"]
        doubles = sorted({name for name in signals if signals.count(name) > 1})
        assert not doubles, f"{klass.__name__}: segnali dichiarati due volte: {doubles}"
    meta = BacnetBackend.staticMetaObject
    running = meta.property(meta.indexOfProperty("simRunning"))
    assert running.notifySignal().methodSignature() == b"simChanged()"


def test_valori_con_le_cifre_di_un_sensore():
    """7.17: niente 1.805903 bar: le cifre dell'incremento COV, almeno una e al massimo tre."""
    from types import SimpleNamespace
    from core.bacnet_plant import rounded
    cases = [(0.02, 1.805903, 1.81), (0.1, 21.4567, 21.5), (0.5, 21.4567, 21.5), (1.0, 57.971, 58.0),
             (0.001, 3.14159, 3.142), (None, 2.345678, 2.3)]
    for cov, value, expected in cases:
        assert rounded(SimpleNamespace(covIncrement=cov), value) == expected, (cov, value)
    assert rounded(object(), 7.77) == 7.8          # oggetto senza covIncrement
