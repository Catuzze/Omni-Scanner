"""Simulatore BACnet 7.24: il dispositivo "Carico COV" e il BBMD.

Carico COV (core/bacnet_sim.py): un dispositivo con N punti che il simulatore cambia al
ritmo scelto, per mettere un supervisore sotto carico. Le prove usano un finto
supervisore (tests/finto_supervisore.py) che si iscrive davvero, su 127.0.0.x:
  - le notifiche arrivano al ritmo scelto, confermate o no come chiede il supervisore;
  - il ritmo e il modo si cambiano con il dispositivo in rete;
  - con un supervisore che non risponde le confermate in attesa si fermano a 250
    (oltre, l'invoke ID di un byte non basta) e il dispositivo continua a rispondere;
  - i contatori che la pagina mostra (inviate, risposte, tempi, iscrizioni).
BBMD: BDT letta dalla rete, Write-BDT rifiutata, Foreign Device iscritto e Who-Is
inoltrato. Poi la pagina Simulatore del view-model, per tutte e due.
"""
import os
import socket
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import bacnet as bn  # noqa: E402
from core import bacnet_bvll as bvll  # noqa: E402
from core.bacnet_sim import (  # noqa: E402
    COV_LOAD_PROFILE, COV_PENDING_MAX, SimulatedDevices, cov_load_settings,
)
from finto_supervisore import FakeSupervisor  # noqa: E402

LINUX_BROADCAST = pytest.mark.skipif(os.name == "nt", reason="broadcast su 127.255.255.255: solo il loopback di Linux")


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def until(condition, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


@pytest.fixture
def load_device():
    made = []

    def make(ip, rate, points=20, mode="steady"):
        port = free_udp_port()
        sim = SimulatedDevices(quick=True)
        sim.start_ip(f"{ip}/8", port, 6100 + len(made), "Carico", COV_LOAD_PROFILE, cov_load=(rate, points, mode))
        bms = FakeSupervisor("127.0.0.90", free_udp_port())
        made.append((sim, bms))
        return sim, bms, f"{ip}:{port}"

    yield make
    for sim, bms in made:
        bms.close()
        sim.stop()


def measured(sim, bms, seconds=3.0):
    """Notifiche ricevute al secondo dal supervisore e cambi al secondo del simulatore."""
    before, status = bms.total(), sim.cov_status()
    start = time.monotonic()
    time.sleep(seconds)
    elapsed = time.monotonic() - start
    after = sim.cov_status()
    return (bms.total() - before) / elapsed, (after["changes"] - status["changes"]) / elapsed


def test_valori_del_carico_controllati():
    assert cov_load_settings("250", "40", "burst") == (250.0, 40, "burst")
    assert cov_load_settings("2,5", 1) == (2.5, 1, "steady")
    for rate, points, mode in (("-1", 10, "steady"), ("1001", 10, "steady"), ("nan", 10, "steady"),
                               ("tanti", 10, "steady"), ("10", 0, "steady"), ("10", 501, "steady"),
                               ("10", "x", "steady"), ("10", 10, "ogni tanto")):
        with pytest.raises(ValueError):
            cov_load_settings(rate, points, mode)
    with pytest.raises(bn.BacnetError):
        SimulatedDevices().start_ip("127.0.0.80/8", free_udp_port(), 6000, "x", COV_LOAD_PROFILE,
                                    cov_load=("10", "0", "steady"))


def test_notifiche_non_confermate_al_ritmo_scelto(load_device):
    sim, bms, address = load_device("127.0.0.81", 200)
    assert len(sim.snapshot()) == 20 and sim.cov_load
    bms.subscribe(address, range(1, 21), confirmed=False)
    status = sim.cov_status()
    assert status["subscriptions"] == 20 and status["confirmed_subscriptions"] == 0 and status["subscribers"] == 1
    time.sleep(0.5)
    received, changes = measured(sim, bms)
    assert 150 <= changes <= 230, changes
    assert 150 <= received <= 230, received
    assert bms.counts["confirmed"] == 0
    status = sim.cov_status()
    assert status["confirmed"] == 0 and status["pending"] == 0 and status["sent"] >= bms.total()


def test_confermate_con_le_risposte_e_ritmo_cambiato_in_rete(load_device):
    sim, bms, address = load_device("127.0.0.82", 50)
    bms.subscribe(address, range(1, 21), confirmed=True)
    time.sleep(0.5)
    received, _ = measured(sim, bms, 2.0)
    assert 35 <= received <= 60, received
    status = sim.cov_status()
    assert status["confirmed"] > 0 and status["acked"] > 0 and status["failed"] == 0
    assert status["confirmed_subscriptions"] == 20
    assert 0 < status["ack_s"] / status["acked"] < 0.5           # il finto supervisore risponde subito
    sim.set_cov_load(300)                                         # in rete: vale subito
    time.sleep(0.5)
    received, changes = measured(sim, bms, 2.0)
    assert 220 <= changes <= 340 and 210 <= received <= 340, (changes, received)
    with pytest.raises(ValueError):
        sim.set_cov_load(5000)
    assert sim.cov_rate == 300


def test_a_raffica_e_al_massimo_un_cambio_per_punto(load_device):
    sim, bms, address = load_device("127.0.0.83", 100, points=30, mode="burst")
    bms.subscribe(address, range(1, 31), confirmed=False)
    time.sleep(1.2)
    _, changes = measured(sim, bms, 3.0)
    assert 20 <= changes <= 40, changes                           # 30 punti: al massimo 30 per raffica
    sim.set_cov_load(10, "steady")
    time.sleep(0.5)
    _, changes = measured(sim, bms, 2.0)
    assert 7 <= changes <= 13, changes


def test_supervisore_che_non_risponde(load_device):
    """Le confermate in attesa non superano COV_PENDING_MAX (BACpypes3 girerebbe per sempre
    sull'invoke ID), quelle senza risposta si contano e il dispositivo resta vivo."""
    sim, bms, address = load_device("127.0.0.84", 200)
    app = sim.apps[0][0]
    app.device_object.apduTimeout = 1500                          # in fretta, per la prova
    app.device_object.numberOfApduRetries = 0
    bms.subscribe(address, range(1, 21), confirmed=True)
    bms.set(silent=True)
    assert until(lambda: sim.cov_status()["skipped"] > 0, 10)
    assert sim.cov_status()["pending"] <= COV_PENDING_MAX
    assert until(lambda: sim.cov_status()["failed"] > 0, 10)
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.91/8", free_udp_port(), timeout_s=2)
    try:
        engine.who_is(address=address, wait_s=1)
        assert bn.format_value(engine.read(6100, "analog-input,1", "object-name")) == "Punto di carico 1"
    finally:
        engine.stop()
    bms.set(silent=False)
    acked = sim.cov_status()["acked"]
    assert until(lambda: sim.cov_status()["acked"] > acked, 10)


def test_senza_iscrizioni_non_parte_niente(load_device):
    sim, bms, _ = load_device("127.0.0.85", 100)
    time.sleep(1.0)
    status = sim.cov_status()
    assert status["changes"] > 50 and status["sent"] == 0 and status["subscriptions"] == 0
    assert bms.total() == 0


# ------------------------------------------------------------------ BBMD
@pytest.fixture
def bbmd():
    made = []

    def make(*kinds):
        sim = SimulatedDevices(quick=True)
        made.append(sim)
        return sim

    yield make
    for sim in reversed(made):
        sim.stop()


def test_bbmd_tabelle_e_controlli(bbmd):
    port = free_udp_port()
    sim = bbmd()
    with pytest.raises(bn.BacnetError):
        sim.start_bbmd("127.0.0.86/8", port, 7100, "BBMD", ["10.0.0.1", "10.0.0.1:47808"])   # due volte
    with pytest.raises(bn.BacnetError):
        sim.start_bbmd("127.0.0.86/8", port, 7100, "BBMD", ["10.0.0"])
    sim.start_bbmd("127.0.0.86/8", port, 7100, "BBMD", [f"127.0.0.86:{port}", "10.0.0.1", "10.0.0.2:47809"])
    assert sim.bbmd_peers == ["10.0.0.1:47808", "10.0.0.2:47809"]          # lui non si ripete
    table = [f"127.0.0.86:{port}", "10.0.0.1:47808", "10.0.0.2:47809"]
    assert sim.bbmd_status() == {"bdt": table, "fdt": []}
    read = bvll.read_bdt(f"127.0.0.86:{port}")
    assert [e["address"] for e in read] == table and {e["mask"] for e in read} == {"255.255.255.255"}
    with pytest.raises(bvll.BvllError) as refused:                          # la BDT si cambia solo dall'app
        bvll.write_bdt(f"127.0.0.86:{port}", [{"address": f"127.0.0.86:{port}"}])
    assert refused.value.code == 0x0010


@LINUX_BROADCAST
def test_bbmd_foreign_device_e_who_is_inoltrato(bbmd):
    port = free_udp_port()
    box, behind = bbmd(), bbmd()
    box.start_bbmd("127.0.0.87/8", port, 7200, "BBMD")
    behind.start_ip("127.0.0.88/8", port, 7201, "Dietro il BBMD", "Regolatore ambiente")
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.89/8", free_udp_port(), bbmd=f"127.0.0.87:{port}", ttl=60, timeout_s=1)
    try:
        assert engine.foreign_registration() == 0
        fdt = box.bbmd_status()["fdt"]
        assert len(fdt) == 1 and fdt[0]["address"].startswith("127.0.0.89:") and fdt[0]["ttl"] == 60
        assert [e["address"] for e in bvll.read_fdt(f"127.0.0.87:{port}")] == [fdt[0]["address"]]
        found = sorted(d["instance"] for d in engine.who_is(wait_s=1.5))
        assert found == [7200, 7201]
    finally:
        engine.stop()


# ------------------------------------------------------------------ view-model
@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    from finestra import make_app
    return make_app(tmp_path_factory, "test_simulatore_carico_bbmd")


@pytest.fixture
def backend(qt_app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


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


def test_pagina_carico_cov(backend):
    b = backend.bacnet
    port = str(free_udp_port())
    assert COV_LOAD_PROFILE in b.profiles
    b.setField("simInterface", "127.0.0.92/8")
    b.setField("simPort", port)
    b.setField("simProfile", COV_LOAD_PROFILE)
    b.setField("simCovPoints", "10")
    b.setField("simCovRate", "40")
    assert b.simDevices.items[0]["profile"] == "Carico COV, 40/s"
    assert not b.simCov["running"]
    b.toggleSimulator()
    assert b.simRunning and len(b._sim.snapshot()) == 10
    bms = FakeSupervisor("127.0.0.93", free_udp_port())
    try:
        bms.subscribe(f"127.0.0.92:{port}", range(1, 11), confirmed=True)
        assert wait_for(lambda: b.simCov.get("measured") and b.simCov["subscriptions"] == 10
                        and b.simCov["sentRate"] > 20)
        cov = b.simCov
        assert cov["load"] and cov["confirmedSubscriptions"] == 10 and cov["subscribers"] == 1
        assert cov["maxRate"] == 500 and not cov["capped"] and cov["ackMs"] >= 0
        assert b.simCovTotal > 20
        b.setField("simCovRate", "200")                     # in rete: vale subito
        assert b._sim.cov_rate == 200 and b.fields["simCovRate"] == "200" and b.simCovError == ""
        assert wait_for(lambda: b.simCov.get("changeRate", 0) > 150)
        b.setField("simCovRate", "99999")                   # rifiutato: resta il ritmo di prima
        assert b._sim.cov_rate == 200 and b.simCovError and b.fields["simCovRate"] == "200"
        b.setField("simCovMode", "burst")
        assert b._sim.cov_mode == "burst" and b.simCovError == ""
        assert wait_for(lambda: b.simCov.get("capped"))     # 10 punti a raffica: al massimo 10 al secondo
        b.setField("simCovPoints", "30")                    # i punti solo da fermo
        assert b.fields["simCovPoints"] == "10"
    finally:
        bms.close()
    b.duplicateSimDevice(0)
    b.selectSimDevice(0)
    b.setField("simCovRate", "120")
    b.applyCovRateToAll()
    assert b._sim_devices[1]["covRate"] == "120" and b._sim_devices[1]["covMode"] == "burst"
    b.toggleSimulator()
    assert wait_for(lambda: not b.simCov["running"])


def test_pagina_bbmd(backend):
    from frontend.bacnet_backend import BacnetBackend
    b = backend.bacnet
    port = str(free_udp_port())
    b.addSimDevice("bbmd")
    assert b.simKind == "bbmd" and b.simDevices.items[1]["kindText"] == "BBMD"
    b.setField("simInterface", "127.0.0.94/8")
    b.setField("simPort", port)
    b.setField("simPeers", "10.0.0.1, 10.0.0.2:47809")
    assert b.simDevices.items[1]["profile"] == "BDT: lui e altri 2"
    b.toggleSimulator()
    assert b.simRunning
    assert wait_for(lambda: b.simBdt.count == 3)
    assert [r["address"] for r in b.simBdt.items] == [f"127.0.0.94:{port}", "10.0.0.1:47808", "10.0.0.2:47809"]
    assert b.simBdt.items[0]["role"] == "questo BBMD"
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.95/8", free_udp_port(), bbmd=f"127.0.0.94:{port}", ttl=120, timeout_s=1)
    try:
        assert engine.foreign_registration() == 0
        assert wait_for(lambda: b.simFdt.count == 1)
        assert b.simFdt.items[0]["ttl"] == "120 s"
    finally:
        engine.stop()
    b.setField("simPeers", "10.9.9.9")                     # in rete non cambia
    assert b.fields["simPeers"] == "10.0.0.1, 10.0.0.2:47809"
    b.selectSimDevice(0)
    assert wait_for(lambda: b.simBdt.count == 0)
    again = BacnetBackend()                                 # resta salvato
    try:
        entry = again._sim_devices[1]
        assert entry["kind"] == "bbmd" and entry["peers"] == "10.0.0.1, 10.0.0.2:47809"
    finally:
        again.shutdown()


def test_voci_salvate_prima_della_7_24(qt_app):
    """Le voci salvate da una versione di prima non hanno i campi nuovi: valgono quelli di partenza."""
    import json
    from PySide6.QtCore import QSettings
    from frontend.bacnet_backend import BacnetBackend
    QSettings().clear()
    QSettings().setValue("bacnet/simDevices", json.dumps([
        {"kind": "ip", "interface": "127.0.0.96/8", "port": "47808", "instance": "5", "name": "Vecchio",
         "profile": "Regolatore ambiente", "network": "100", "points": []}]))
    b = BacnetBackend()
    try:
        entry = b._sim_devices[0]
        assert (entry["covRate"], entry["covPoints"], entry["covMode"], entry["peers"]) == ("10", "50", "steady", "")
    finally:
        b.shutdown()
