"""Simulatore BACnet: COV dei multistato e scritture sugli ingressi, visti da un client in rete virtuale.

- multi-state input, output e value accettano l'iscrizione COV e notificano ogni cambio;
- present-value di un ingresso in servizio risponde write-access-denied; con out-of-service attivo si
  scrive; anche gli ingressi con allarme;
- fuori servizio, guasto e scritture dalla rete arrivano a chi e' iscritto, una volta sola;
- le altre proprieta' degli ingressi e le uscite si scrivono come prima.
"""
import os
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bacpypes3.primitivedata import ObjectIdentifier  # noqa: E402

from core import bacnet as bn  # noqa: E402
from core import bacnet_sim as sim  # noqa: E402

DEVICE = 7001
STATES = "Spento, Bassa, Alta"
POINTS = [
    {"type": "multi-state-input", "instance": 1, "name": "Stato", "states": STATES, "value": 1},
    {"type": "multi-state-output", "instance": 1, "name": "Velocita", "states": STATES, "value": 1},
    {"type": "multi-state-value", "instance": 1, "name": "Modo", "states": STATES, "value": 1},
    {"type": "analog-input", "instance": 1, "name": "Temperatura", "units": "degrees-celsius", "value": 20},
    {"type": "binary-input", "instance": 1, "name": "Finestra", "value": "inactive"},
    {"type": "analog-value", "instance": 1, "name": "Setpoint", "units": "degrees-celsius", "value": 21},
]


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def net():
    port = free_udp_port()
    devices = sim.SimulatedDevices(quick=True)
    devices.start_ip("127.0.0.51/8", port, DEVICE, "Prova", sim.CUSTOM_PROFILE, POINTS)
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", free_udp_port(), timeout_s=2)
    engine.who_is(address=f"127.0.0.51:{port}", wait_s=0.5)
    yield engine, devices
    engine.stop()
    devices.stop()


def until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not condition():
        time.sleep(0.05)
    return condition()


@pytest.mark.parametrize("oid", ["multi-state-input,1", "multi-state-output,1", "multi-state-value,1"])
def test_cov_dei_multistato(net, oid):
    engine, devices = net
    seen = []
    key = engine.cov_start(DEVICE, oid, lambda _key, event, data: seen.append((event, data)))
    try:
        # si guarda il cambio, non la notifica iniziale: client e simulatore stanno nello stesso processo
        assert until(lambda: any(e == "mode" for e, _ in seen)), seen
        assert [data[0] for event, data in seen if event == "mode"] == ["cov"], seen
        assert until(lambda: devices.cov_status()["subscriptions"] == 1)
        if oid.startswith("multi-state-input"):
            async def change():                               # il campo cambia lo stato
                devices.apps[0][0].get_object_id(ObjectIdentifier(oid)).presentValue = 3
            devices.loop_thread.call(change(), 5)
        else:
            engine.write(DEVICE, oid, "present-value", "3")
        assert until(lambda: any(e == "value" and d[0] == "present-value" and int(d[1]) == 3 for e, d in seen)), seen
    finally:
        engine.cov_stop(key)


@pytest.mark.parametrize("oid,value", [("analog-input,1", "15"), ("binary-input,1", "active"), ("multi-state-input,1", "2")])
def test_ingresso_si_scrive_solo_fuori_servizio(net, oid, value):
    engine, devices = net
    before = bn.format_value(engine.read(DEVICE, oid, "present-value"))
    with pytest.raises(bn.BacnetError, match="write-access-denied"):
        engine.write(DEVICE, oid, "present-value", value)
    assert bn.format_value(engine.read(DEVICE, oid, "present-value")) == before
    engine.write(DEVICE, oid, "description", "nota")          # le altre proprieta' restano scrivibili
    devices.set_object_fault(DEVICE, oid, "oos", True)
    engine.write(DEVICE, oid, "present-value", value)
    assert bn.format_value(engine.read(DEVICE, oid, "present-value")) != before
    devices.set_object_fault(DEVICE, oid, "oos", False)
    with pytest.raises(bn.BacnetError, match="write-access-denied"):
        engine.write(DEVICE, oid, "present-value", value)


def test_scrittura_multipla_su_un_ingresso_risponde_il_rifiuto(net):
    engine, _ = net
    with pytest.raises(bn.BacnetError, match="write-access-denied"):      # prima: nessuna risposta
        engine.write_multiple(DEVICE, [("analog-input,1", "present-value", "15", None, None)])


def received(seen, prop):
    return [bn.format_value(data[1]) for event, data in seen if event == "value" and data[0] == prop]


@pytest.mark.parametrize("oid", ["analog-input,1", "binary-input,1", "multi-state-input,1", "analog-value,1",
                                 "multi-state-output,1", "multi-state-value,1"])
def test_fuori_servizio_e_guasto_arrivano_col_cov(net, oid):
    engine, devices = net
    seen = []
    key = engine.cov_start(DEVICE, oid, lambda _key, event, data: seen.append((event, data)))
    try:
        assert until(lambda: devices.cov_status()["subscriptions"] == 1)
        for fault, text in (("oos", "out-of-service"), ("fault", "fault")):
            devices.set_object_fault(DEVICE, oid, fault, True)
            assert until(lambda: text in "".join(received(seen, "status-flags")[-1:])), seen
            devices.set_object_fault(DEVICE, oid, fault, False)
            assert until(lambda: text not in "".join(received(seen, "status-flags")[-1:])), seen
    finally:
        engine.cov_stop(key)


@pytest.mark.parametrize("oid,value", [("analog-input,1", "15"), ("binary-input,1", "active"), ("multi-state-input,1", "3")])
def test_scrittura_dalla_rete_su_un_ingresso_arriva_col_cov(net, oid, value):
    engine, devices = net
    seen = []
    key = engine.cov_start(DEVICE, oid, lambda _key, event, data: seen.append((event, data)))
    try:
        assert until(lambda: devices.cov_status()["subscriptions"] == 1)
        engine.write(DEVICE, oid, "out-of-service", "true")            # anche questa dalla rete
        assert until(lambda: "out-of-service" in "".join(received(seen, "status-flags")[-1:])), seen
        engine.write(DEVICE, oid, "present-value", value)
        expected = bn.format_value(engine.read(DEVICE, oid, "present-value"))
        assert until(lambda: received(seen, "present-value")[-1:] == [expected]), seen
    finally:
        engine.cov_stop(key)


def test_uscita_comandata_una_sola_notifica(net):
    engine, devices = net
    key = engine.cov_start(DEVICE, "analog-value,1", lambda *_: None)
    try:
        assert until(lambda: devices.cov_status()["subscriptions"] == 1)
        time.sleep(0.3)
        before = devices.cov_status()["sent"]
        engine.write(DEVICE, "analog-value,1", "present-value", "30", priority=8)
        time.sleep(0.5)
        assert devices.cov_status()["sent"] == before + 1
    finally:
        engine.cov_stop(key)


def test_uscite_e_valori_si_scrivono_come_prima(net):
    engine, _ = net
    engine.write(DEVICE, "analog-value,1", "present-value", "23", priority=8)
    assert bn.format_value(engine.read(DEVICE, "analog-value,1", "present-value")) == "23"


def test_ingressi_con_allarme():
    assert issubclass(sim.SimAnalogInputIR, sim._InputWrites) and issubclass(sim.SimBinaryInputIR, sim._InputWrites)
