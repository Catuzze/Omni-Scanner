"""Esplora dispositivo (6.5, versione di prova): mappa automatica di un
dispositivo sconosciuto e clone per il server simulato.

Prima la logica pura (core/automap.py, core/clone.py) con dati costruiti a
mano, poi il percorso completo: esplorazione di una finta linea Modbus TCP,
proposte nella mappa e nel Monitor, clone salvato, server simulato che
risponde come il dispositivo vero (stessi buchi, stessa identificazione).
"""
import json
import logging
import math
import os
import random
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

from core import automap, clone as clones  # noqa: E402
from core.edizione import DEMO_BRAND, NAME  # noqa: E402
from core.modbus import (  # noqa: E402
    ModbusEngine, ModbusError, ascii_to_registers, float32_to_registers, float64_to_registers, uint32_to_registers,
)
from fakeline import FakeLine  # noqa: E402

N = 10


def meter_series():
    """Un analizzatore di rete come lo leggerebbe il campionamento: 10 letture."""
    series = {}

    def put(address, rows):
        for i in range(len(rows[0])):
            series[address + i] = [row[i] for row in rows]

    put(0, [float32_to_registers(230.1 + 0.3 * math.sin(k), "ABCD") for k in range(N)])
    put(2, [float32_to_registers(229.8, "ABCD") for k in range(N)])
    put(4, [float32_to_registers(12.5 + k * 0.01, "ABCD") for k in range(N)])
    put(6, [float32_to_registers(49.98 + 0.01 * math.sin(k), "ABCD") for k in range(N)])
    put(8, [uint32_to_registers(1_254_300 + 3 * k, "ABCD") for k in range(N)])
    put(20, [ascii_to_registers("EM24DINAV93") for k in range(N)])
    put(30, [[65536 - 12] for k in range(N)])
    put(31, [[0, 0, 0] for k in range(N)])
    put(40, [float64_to_registers(1234.5678, "CDAB") for k in range(N)])
    put(50, [[[0x0001, 0x0009, 0x0001, 0x0008][k % 4]] for k in range(N)])
    put(60, [[2301 + k % 3, 7] for k in range(N)])
    put(70, [uint32_to_registers(512 + k, "CDAB") for k in range(N)])
    put(100, [[0x4B00, 1, 9600, 2] for k in range(N)])
    return series


def by_address(proposals):
    return {p.address: p for p in proposals}


# ------------------------------------------------------------------ deduzione
def test_la_mappa_di_un_analizzatore_di_rete():
    found = by_address(automap.infer_registers(meter_series()))
    expect = {0: ("FLOAT32", "ABCD", 2), 2: ("FLOAT32", "ABCD", 2), 4: ("FLOAT32", "ABCD", 2),
              6: ("FLOAT32", "ABCD", 2), 8: ("UINT32", "ABCD", 2), 20: ("ASCII", "ABCD", 6),
              30: ("INT16", "ABCD", 1), 40: ("FLOAT64", "CDAB", 4), 50: ("BITFIELD", "ABCD", 1),
              60: ("UINT16", "ABCD", 1), 70: ("UINT32", "CDAB", 2)}
    assert {a: (found[a].type, found[a].order, found[a].width) for a in expect} == expect
    assert found[6].name == "Frequenza?" and found[6].unit == "Hz" and found[6].level == "alta"
    assert found[0].name == "Tensione fase-neutro?"
    assert found[8].name == "Contatore?" and found[8].level == "alta"
    assert found[20].value == "EM24DINAV93"
    assert found[30].value == "-12"
    assert found[40].value == "1234.57"
    assert found[50].trend == "cambiano i bit b0, b3"
    assert found[60].name == "Tensione?" and found[60].scale == 0.1
    assert found[31].reason.startswith("vale sempre 0")


def test_i_registri_di_configurazione_non_diventano_float():
    """19200 (0x4B00) e 1 letti come float danno 8388609.0: non e' una misura."""
    found = by_address(automap.infer_registers(meter_series()))
    assert [(found[a].type, found[a].value) for a in (100, 101, 102, 103)] == [
        ("UINT16", "19200"), ("UINT16", "1"), ("UINT16", "9600"), ("UINT16", "2")]


def test_su_dati_casuali_nessuna_proposta_sicura():
    """Interi a caso, fermi o che oscillano: qualcuno puo' sembrare un float,
    ma mai con affidabilita' alta."""
    random.seed(7)
    series = {}
    for address in range(400):
        base = random.randint(0, 65535) if address % 2 else random.randint(0, 3000)
        series[address] = [base if address % 3 else (base + random.randint(-3, 3)) % 65536 for _ in range(N)]
    assert not [p for p in automap.infer_registers(series) if p.level == "alta"]


def test_una_lettura_fallita_non_rompe_la_deduzione():
    series = meter_series()
    series[4][3] = None
    series[5][3] = None
    found = by_address(automap.infer_registers(series))
    assert found[4].type == "FLOAT32"


def test_bit_e_voci_della_mappa():
    bits = automap.infer_bits({0: [1, 1, 1], 1: [0, 1, 0]})
    assert [(p.value, p.trend) for p in bits] == [("ON", "costante"), ("OFF", "cambia")]
    proposals = automap.infer_registers(meter_series())
    entries = automap.to_map_entries(proposals, minimum="media")
    assert {e["type"] for e in entries} <= {"FLOAT32", "FLOAT64", "UINT32", "INT16", "BITFIELD", "UINT16"}
    assert not any(e["address"] == 20 for e in entries)                 # i testi restano fuori
    assert {"address": 6, "type": "FLOAT32", "order": "ABCD", "label": "Frequenza?", "scale": 1.0,
            "offset": 0.0, "unit": "Hz"} in entries
    assert automap.summary(proposals).startswith(f"{len(proposals)} valori:")


@pytest.mark.parametrize("text, expected", [
    ("0-1999", [(0, 1999)]),
    ("0-99, 3000-3100 40000", [(0, 99), (3000, 3100), (40000, 40000)]),
    ("10-5; 0-7", [(0, 10)]),
])
def test_intervalli(text, expected):
    assert automap.parse_ranges(text) == expected


@pytest.mark.parametrize("text", ["", "a-5", "0-70000"])
def test_intervalli_sbagliati(text):
    with pytest.raises(ValueError):
        automap.parse_ranges(text)


# ------------------------------------------------------------------ esplorazione
def fake_device(valid, silent=(), unsupported=False):
    """read() di un dispositivo che ha solo gli indirizzi in `valid`."""
    calls = []

    def read(regtype, address, count):
        calls.append((address, count))
        if unsupported:
            raise ModbusError("modbus", "funzione non supportata (eccezione 01 ILLEGAL FUNCTION)", code=1)
        if any(a in silent for a in range(address, address + count)):
            raise ModbusError("timeout", "il dispositivo non ha risposto")
        if all(a in valid for a in range(address, address + count)):
            return [a * 10 for a in range(address, address + count)]
        raise ModbusError("modbus", "indirizzo non presente nel dispositivo (eccezione 02 ILLEGAL DATA ADDRESS)",
                          code=2)
    return read, calls


def test_esplorazione_a_meta_trova_i_confini():
    valid = set(range(0, 10)) | set(range(50, 60)) | set(range(1000, 1005)) | {1500}
    read, calls = fake_device(valid)
    result = automap.explore_table(read, "Holding Registers", [(0, 1999)])
    assert sorted(result.values) == sorted(valid)
    assert result.values[1003] == 10030
    assert len(result.absent) == 2000 - len(valid)
    assert result.requests == len(calls)
    # zona quasi vuota: una domanda per indirizzo e poco piu' (un registro
    # isolato, il 1500, si trova solo leggendolo da solo)
    assert len(calls) <= 2000 * 1.1


def test_una_mappa_compatta_costa_poche_domande():
    read, calls = fake_device(set(range(0, 300)))
    result = automap.explore_table(read, "Holding Registers", [(0, 299)])
    assert result.found == 300 and len(calls) == 3


def test_un_buco_in_una_zona_piena_si_trova_in_poche_domande():
    read, calls = fake_device(set(range(0, 300)) - {150})
    result = automap.explore_table(read, "Holding Registers", [(0, 299)])
    assert result.found == 299 and result.absent == [150]
    assert len(calls) < 30


def test_un_dispositivo_muto_non_blocca_per_sempre():
    read, calls = fake_device(set(), silent=set(range(0, 2000)))
    result = automap.explore_table(read, "Holding Registers", [(0, 1999)])
    assert result.found == 0 and len(calls) == automap.EXPLORE_MAX_SILENT
    assert "senza risposta" in result.stopped


def test_tabella_non_supportata():
    read, calls = fake_device(set(), unsupported=True)
    result = automap.explore_table(read, "Coils", [(0, 1999)])
    assert result.unsupported.startswith("funzione non supportata") and len(calls) == 1


def test_si_ferma_quando_richiesto():
    read, calls = fake_device(set(range(0, 2000)))
    result = automap.explore_table(read, "Holding Registers", [(0, 1999)], stop=lambda: len(calls) >= 3)
    assert result.stopped == "fermata" and result.found == 300


def test_campioni_allineati_su_piu_tabelle():
    ticks = []

    def read(regtype, address, count):
        ticks.append(regtype)
        if regtype == "Coils":
            return [1] * count
        return [len(ticks)] * count
    series, times = automap.sample_tables(read, {"Holding Registers": [0, 1, 2, 10], "Coils": [0, 1]},
                                          samples=3, interval_s=0.01)
    assert len(times) == 3
    assert list(series["Holding Registers"]) == [0, 1, 2, 10]
    assert all(len(v) == 3 for v in series["Holding Registers"].values())
    assert series["Coils"][1] == [1, 1, 1]


# ------------------------------------------------------------------ clone
def make_clone():
    series = {"Holding Registers": {0: [1, 2, None], 1: [5, 5, 6], 40000: [7, 8, 9]},
              "Coils": {0: [1, 0, 1]}}
    return clones.build_clone(3, series, [0.0, 1.0, 2.0], 1.0, identity={"Vendor": "ACME", "Modello": "EM-1"},
                              connection="TCP 10.0.0.5:502", app="test")


def test_clone_blocchi_e_fotogrammi():
    data = clones.validate(json.loads(json.dumps(make_clone())))
    assert clones.layout(data) == {"holding": [(0, [1, 5]), (40000, [7])], "coil": [(0, [1])]}
    frames = clones.frames(data)
    assert len(frames) == 3
    assert ("holding", 0, [1, 5]) in frames[0] and ("coil", 0, [1]) in frames[0]
    assert frames[2] == [("holding", 0, [2, 6]), ("holding", 40000, [9]), ("coil", 0, [1])]   # None -> 2
    assert clones.describe(data) == "slave 3 · EM-1 · 3 holding (0–1, 40000), 1 coil (0) · 3 campioni ogni 1 s"


@pytest.mark.parametrize("change, message", [
    (lambda d: d.update(format="altro"), "non è un clone"),
    (lambda d: d["source"].update(slave=300), "slave 300"),
    (lambda d: d["tables"]["holding"]["samples"][0].append(1), "un valore per indirizzo"),
    (lambda d: d["tables"].update(tabella={}), "tabella sconosciuta"),
])
def test_clone_non_valido(change, message):
    data = make_clone()
    change(data)
    with pytest.raises(ValueError, match=message):
        clones.validate(data)


# ------------------------------------------------------------------ percorso completo
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_esplora_e_clone")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=20.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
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


def logged(backend, text, level=None):
    return any(text in m for m in messages(backend, level))


def device():
    """Il dispositivo sulla finta linea: slave 4, registri a gruppi con buchi."""
    holding = {}
    holding.update(zip(range(0, 2), float32_to_registers(230.5, "ABCD")))
    holding.update(zip(range(2, 4), float32_to_registers(49.95, "ABCD")))
    holding.update(zip(range(4, 6), uint32_to_registers(1_000_000, "ABCD")))
    holding.update(zip(range(10, 15), ascii_to_registers("PM-3250")))
    holding.update({100: 1, 101: 9600})
    return {4: {"holding": holding, "coils": {i: i % 2 for i in range(8)}}}


def explore(backend, fake, **fields):
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(fake.port), "timeout": "0.3",
                              "demo": False})
    assert wait_for(lambda: backend.connected)
    values = {"slave": "4", "holding": "1", "input": "0", "coil": "1", "discrete": "0", "ranges": "0-299",
              "samples": "3", "interval": "100", "level": "media"}
    values.update(fields)
    for key, value in values.items():
        backend.setExploreField(key, value)
    backend.startExplore()
    assert wait_for(lambda: not backend.exploreRunning), messages(backend)[-5:]


def rows(backend):
    return {(r["table"], r["address"]): r for r in backend.exploreRows.items}


def test_esplora_una_linea_vera(backend):
    fake = FakeLine(device())
    try:
        explore(backend, fake)
    finally:
        fake.close()
    found = rows(backend)
    assert (found[("HR", 0)]["typeText"], found[("HR", 0)]["value"]) == ("FLOAT32 · ABCD", "230.5 V")
    assert found[("HR", 2)]["name"] == "Frequenza?"
    assert found[("HR", 10)]["type"] == "ASCII" and found[("HR", 10)]["value"] == "PM-3250"
    assert found[("HR", 0)]["addressText"] == "0–1  ·  40001"
    assert {a for t, a in found if t == "Coil"} == set(range(8))
    assert backend.exploreHasResult
    assert logged(backend, "Esplora: slave 4, holding register: 12 indirizzi trovati su 300 (0–5, 10–13, 100–101)")
    assert logged(backend, "Esplora: slave 4, coil: 8 indirizzi trovati su 300 (0–7)")
    assert "Slave 4 · 20 indirizzi" in backend.exploreSummary
    # la tabella degli input non era scelta: nessuna domanda FC04
    assert not [r for r in fake.requests if r[2] == 4]


def test_dall_esplorazione_a_mappa_monitor_e_profilo(backend, tmp_path):
    from PySide6.QtCore import QUrl
    fake = FakeLine(device())
    try:
        explore(backend, fake)
    finally:
        fake.close()
    backend.exploreToMonitor()
    monitor = {(r["regtype"], r["addressText"]): r for r in backend.monitorRows.items}
    assert monitor[("Holding Registers", "HR 2")]["typeText"] == "FLOAT32 · ABCD"
    assert monitor[("Holding Registers", "HR 2")]["name"] == "Frequenza"
    assert ("Coils", "Coil 7") in monitor
    backend.exploreToMap()
    assert {(e["address"], e["type"]) for e in backend._decode_map} >= {(0, "FLOAT32"), (2, "FLOAT32")}
    assert backend.readerFields["slave"] == "4"
    backend.saveExploreProfile(QUrl.fromLocalFile(str(tmp_path / "pm3250")))
    profile = json.loads((tmp_path / "pm3250.json").read_text(encoding="utf-8"))
    assert profile["table"] == "Holding Registers" and profile["entries"][0]["address"] == 0


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_il_clone_risponde_come_il_dispositivo(backend, tmp_path):
    """Esplorazione della Demo (che ha l'identificazione FC43), clone salvato,
    clone caricato nel server simulato, e letto da un client vero: stessi
    indirizzi, stessi buchi, stessa identificazione, valori che cambiano."""
    from PySide6.QtCore import QUrl
    backend._demo_engine.error_rate = 0
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": "502", "timeout": "1", "demo": True})
    assert wait_for(lambda: backend.connected)
    for key, value in {"slave": "1", "holding": "1", "input": "1", "coil": "0", "discrete": "0",
                       "ranges": "0-199", "samples": "4", "interval": "300"}.items():
        backend.setExploreField(key, value)
    backend.startExplore()
    assert wait_for(lambda: not backend.exploreRunning, 30)
    assert f"{DEMO_BRAND} Demo Devices Analizzatore di rete" in backend.exploreSummary
    assert ("HR", 20) in rows(backend) and rows(backend)[("HR", 20)]["value"] == "EMD3-400"
    backend.saveClone(QUrl.fromLocalFile(str(tmp_path / "analizzatore")))
    data = json.loads((tmp_path / "analizzatore.json").read_text(encoding="utf-8"))
    assert data["source"]["identity"]["Modello"] == "Analizzatore di rete"
    assert data["tables"]["holding"]["addresses"] == list(range(0, 50)) + list(range(100, 110))
    assert len(data["times"]) == 4

    backend.loadServerClone(QUrl.fromLocalFile(str(tmp_path / "analizzatore.json")))
    assert backend.serverCloneLoaded and backend.serverDeviceId == 1 and backend.serverReplayRunning
    assert "slave 1 · Analizzatore di rete · 60 holding (0–49, 100–109)" in backend.serverCloneText
    port = free_port()
    backend.setServerField("tcpHost", "127.0.0.1")
    backend.setServerField("tcpPort", str(port))
    backend.toggleServerTcp()
    assert wait_for(lambda: backend.serverTcpRunning)
    client = ModbusEngine()
    assert client.connect_tcp("127.0.0.1", port, timeout=1)
    try:
        assert client.read_table_once("Holding Registers", 1, 20, 4) == ascii_to_registers("EMD3-400")
        with pytest.raises(ModbusError) as exc:
            client.read_table_once("Holding Registers", 1, 45, 10)        # 50-54 non esistono
        assert exc.value.code == 2
        assert client.read_table_once("Holding Registers", 1, 100, 3) == [5, 230, 50]
        assert client.read_device_identification(1)["Vendor"] == f"{DEMO_BRAND} Demo Devices"
        voltages = set()
        end = time.monotonic() + 3
        while time.monotonic() < end and len(voltages) < 2:
            voltages.add(tuple(client.read_table_once("Holding Registers", 1, 0, 2)))
            time.sleep(0.1)
        assert len(voltages) >= 2                        # la registrazione si ripete
    finally:
        client.disconnect()
    backend.toggleServerTcp()
    assert wait_for(lambda: not backend.serverTcpRunning)
    backend.unloadServerClone()
    assert not backend.serverCloneLoaded and backend.serverDeviceId == 1
    assert logged(backend, "Server: clone analizzatore.json tolto")


def test_un_file_che_non_e_un_clone(backend, tmp_path):
    from PySide6.QtCore import QUrl
    (tmp_path / "x.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    backend.loadServerClone(QUrl.fromLocalFile(str(tmp_path / "x.json")))
    assert not backend.serverCloneLoaded
    assert logged(backend, f"non è un clone di {NAME}", "error")
