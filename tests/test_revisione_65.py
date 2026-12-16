"""Correzioni della 6.5-beta2, dalla revisione del codice della 6.5-beta1: un
test per ogni difetto riprodotto. Slave occupato dato per assente, "Linea in
ordine" con uno slave muto, risposte corte accettate, CSV con il punto e
virgola, Ferma e Disconnetti che perdevano i risultati, buchi dei bit nel
clone, file clone malformati, float spostato di un registro, memoria della
deduzione, valori fuori scala nel server, profili ed elenchi importati.
"""
import json
import logging
import os
import socket
import time
import tracemalloc

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

from core import automap, clone as clones, decoding as dec  # noqa: E402
from core.modbus import (  # noqa: E402
    ModbusEngine, ModbusError, ModbusServerEngine, float32_to_registers, registers_to_float32,
)
from fakeline import FakeLine  # noqa: E402


def plain(values):
    return {"holding": {a: v for a, v in enumerate(values)}}


def connected_engine(fake):
    engine = ModbusEngine()
    assert engine.connect_tcp("127.0.0.1", fake.port, timeout=0.5)
    return engine


# ------------------------------------------------------------------ slave occupato
def test_esplorazione_slave_occupato_si_riprova(monkeypatch):
    """Eccezione 06 alle prime due domande: si riprova e si trova tutto."""
    monkeypatch.setattr(automap, "EXPLORE_BUSY_PAUSE_S", 0)
    fake = FakeLine({1: plain(range(1, 11))}, behavior={1: {"busy": 2}})
    engine = connected_engine(fake)
    try:
        result = automap.explore_table(lambda r, a, n: engine.read_table_once(r, 1, a, n),
                                       "Holding Registers", [(0, 9)])
    finally:
        engine.disconnect()
        fake.close()
    assert result.found == 10 and result.absent == [] and result.busy == []


def test_esplorazione_slave_sempre_occupato_non_e_assente(monkeypatch):
    """Sempre occupato: gli indirizzi restano "non verificati", mai "assenti",
    e dopo tre blocchi di fila ci si ferma."""
    monkeypatch.setattr(automap, "EXPLORE_BUSY_PAUSE_S", 0)
    fake = FakeLine({1: plain(range(1, 11))}, behavior={1: {"busy": None}})
    engine = connected_engine(fake)
    try:
        result = automap.explore_table(lambda r, a, n: engine.read_table_once(r, 1, a, n),
                                       "Holding Registers", [(0, 399)])
    finally:
        engine.disconnect()
        fake.close()
    assert result.found == 0 and result.absent == []
    assert result.busy == list(range(300))
    assert "3 blocchi di fila con il dispositivo occupato" in result.stopped


def test_scansione_registri_occupato_o_gateway_non_e_assente():
    fake = FakeLine({1: plain(range(1, 11))}, behavior={1: {"busy": None}})
    engine = connected_engine(fake)
    try:
        states = {r["state"] for r in engine.scan_registers(1, "holding", 0, 9)}
    finally:
        engine.disconnect()
        fake.close()
    assert states == {"error"}


# ------------------------------------------------------------------ risposta corta
def test_una_risposta_con_meno_registri_non_e_una_lettura_riuscita():
    fake = FakeLine({1: plain([123, 124, 125])}, behavior={1: {"short": True}})
    engine = connected_engine(fake)
    try:
        with pytest.raises(ModbusError) as exc:
            engine.read_table_once("Holding Registers", 1, 0, 3)
        assert engine.read_table_once("Holding Registers", 1, 0, 1) == [123]    # uno solo: completa
    finally:
        engine.disconnect()
        fake.close()
    assert exc.value.category == "crc"
    assert "risposta incompleta: 2 registri invece di 3" in exc.value.message
    stats = engine.all_stats()[1]
    assert stats["crc"] == 1 and stats["ok"] == 1


# ------------------------------------------------------------------ deduzione
def test_uno_zero_accanto_a_un_float_non_lo_sposta():
    """0 seguito da un FLOAT32 ABCD che varia: il float vero parte da 1."""
    series = {0: [], 1: [], 2: []}
    for k in range(10):
        hi, lo = float32_to_registers(44.24 + 0.37 * k, "ABCD")
        for address, value in zip((0, 1, 2), (0, hi, lo)):
            series[address].append(value)
    chosen = {p.address: p for p in automap.infer_registers(series)}
    assert (chosen[1].type, chosen[1].order) == ("FLOAT32", "ABCD")


def test_float_ambiguo_non_resta_ad_affidabilita_alta():
    """Il caso della revisione: 0, 16944, 62922 costanti. CDAB da 0 da' 44 tondo,
    ABCD da 1 da' 44.24: non si puo' decidere, e allora non e' "alta"."""
    series = {0: [0] * 5, 1: [16944] * 5, 2: [62922] * 5}
    assert round(registers_to_float32([16944, 62922], "ABCD"), 2) == 44.24
    for p in automap.infer_registers(series):
        if p.type == "FLOAT32":
            assert p.level != "alta"
            assert "oppure FLOAT32" in p.reason


def test_la_deduzione_non_cresce_in_modo_quadratico():
    series = {a: [a % 7] * 3 for a in range(3000)}
    tracemalloc.start()
    try:
        automap.infer_registers(series)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 10_000_000            # prima: ~36 MB su 3000 registri, 224 MB su 8000


# ------------------------------------------------------------------ clone
def test_clone_malformati_danno_un_errore_leggibile():
    good = clones.build_clone(3, {"Holding Registers": {0: [1, 2]}}, [0.0, 1.0], 1.0)
    changes = [
        lambda d: d.update(source=[1]),
        lambda d: d["source"].update(identity=["Vendor"]),
        lambda d: d.update(interval_s="spesso"),
        lambda d: d["tables"].update(holding=[1]),
        lambda d: d["tables"].update(holding={"addresses": [], "samples": [[]]}),
        lambda d: d["tables"]["holding"].update(samples=[[70000], [1]]),
        lambda d: d["tables"].update(coil={"addresses": [0], "samples": [[2]]}),
        lambda d: d["tables"]["holding"].update(samples=[["uno"], [1]]),
    ]
    for change in changes:
        data = json.loads(json.dumps(good))
        change(data)
        with pytest.raises(ValueError):
            clones.validate(data)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_il_clone_rifiuta_i_buchi_di_coil_e_ingressi():
    """Coil e ingressi agli indirizzi 0 e 2: l'1 non esiste, come sul dispositivo."""
    engine = ModbusServerEngine(device_id=1, layout={"coil": [(0, [1]), (2, [1])],
                                                     "discrete": [(0, [1, 0]), (5, [1])],
                                                     "holding": [(0, [5])]})
    port = free_port()
    engine.start_tcp("127.0.0.1", port)
    client = ModbusEngine()
    try:
        deadline = time.monotonic() + 5
        while not client.connect_tcp("127.0.0.1", port, timeout=1) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert client.read_table_once("Coils", 1, 0, 1) == [True]
        assert client.read_table_once("Coils", 1, 2, 1) == [True]
        assert client.read_table_once("Discrete Inputs", 1, 0, 2) == [True, False]
        for regtype, address, count in (("Coils", 1, 1), ("Coils", 0, 3), ("Coils", 3, 1),
                                        ("Discrete Inputs", 2, 1), ("Discrete Inputs", 4, 2)):
            with pytest.raises(ModbusError) as exc:
                client.read_table_once(regtype, 1, address, count)
            assert exc.value.code == 2, (regtype, address, count)
        with pytest.raises(ModbusError) as exc:
            client.write_coil(1, 1, True)
        assert exc.value.code == 2
    finally:
        client.disconnect()
        engine.stop_all()


def test_fuori_dal_clone_i_bit_restano_come_prima():
    """Senza clone il server ha 200 bit contigui: nessun rifiuto nuovo."""
    engine = ModbusServerEngine(device_id=1)
    port = free_port()
    engine.start_tcp("127.0.0.1", port)
    client = ModbusEngine()
    try:
        deadline = time.monotonic() + 5
        while not client.connect_tcp("127.0.0.1", port, timeout=1) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert client.read_table_once("Coils", 1, 0, 200) == [False] * 200
    finally:
        client.disconnect()
        engine.stop_all()


# ------------------------------------------------------------------ valori fuori scala
def test_float32_fuori_scala():
    with pytest.raises(ValueError, match="fuori scala"):
        dec.encode_server_value("FLOAT32", "ABCD", "1e40")
    with pytest.raises(ValueError, match="fuori scala"):
        dec.encode_server_value("FLOAT64", "ABCD", "1e400")
    assert dec.encode_server_value("FLOAT32", "ABCD", "3.4e38")
    assert dec.encode_server_value("FLOAT32", "ABCD", "nan")          # chiesto per esteso: si scrive
    # la simulazione satura invece di fermarsi
    registers = ModbusServerEngine._sim_registers("FLOAT32", "ABCD", 1e40)
    assert registers_to_float32(registers, "ABCD") == pytest.approx(3.4028235e38)


# ------------------------------------------------------------------ dall'interfaccia
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_revisione_65")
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


def connect(backend, fake):
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(fake.port), "timeout": "0.5",
                              "demo": False})
    assert wait_for(lambda: backend.connected)


def start_explore(backend, samples="30"):
    for key, value in {"slave": "1", "holding": "1", "input": "0", "coil": "0", "discrete": "0",
                       "ranges": "0-199", "samples": samples, "interval": "200", "level": "bassa"}.items():
        backend.setExploreField(key, value)
    backend.startExplore()
    assert wait_for(lambda: "Lettura dei valori" in backend.explorePhase), messages(backend)[-5:]


def test_ferma_esplora_tiene_i_risultati_parziali(backend):
    fake = FakeLine({1: plain(range(1, 201))})
    try:
        connect(backend, fake)
        start_explore(backend)
        backend.stopExplore()
        assert wait_for(lambda: backend.exploreHasResult, 10), messages(backend)[-5:]
    finally:
        fake.close()
    assert not backend.exploreRunning
    assert backend.exploreRows.rowCount() > 0
    assert backend.explorePhase.startswith("Fermata, risultati parziali: ")
    assert any("(fermata): 200 indirizzi" in m for m in messages(backend))


def test_ferma_diagnosi_tiene_le_letture_fatte(backend):
    fake = FakeLine({1: plain([1, 2, 3, 4])}, behavior={1: {"delays": [0.02]}})
    try:
        connect(backend, fake)
        for key, value in {"slaves": "1", "count": "500", "address": "0",
                           "regtype": "Holding Registers"}.items():
            backend.setDiagnosisField(key, value)
        backend.startLineTest()
        assert wait_for(lambda: backend.diagnosisProgress > 0.02)
        backend.stopLineTest()
        assert wait_for(lambda: backend.diagnosisHasTest, 10)
    finally:
        fake.close()
    assert backend.diagnosisSource == "prova"
    assert backend.diagnosisPhase.startswith("Prova fermata alle ")
    assert backend.diagnosisRows.items[0]["slave"] == 1
    assert any(m.startswith("Diagnosi: prova fermata, ") for m in messages(backend))


def test_disconnetti_ferma_esplora_e_diagnosi(backend):
    fake = FakeLine({1: plain(range(1, 201))})
    try:
        connect(backend, fake)
        start_explore(backend)
        backend.disconnectDevice()
        assert wait_for(lambda: not backend.connected and not backend.exploreRunning, 10)
        # quello che si era trovato resta
        assert wait_for(lambda: backend.exploreHasResult, 10), messages(backend)[-6:]
        connect(backend, fake)
        for key, value in {"slaves": "1", "count": "500", "address": "0",
                           "regtype": "Holding Registers"}.items():
            backend.setDiagnosisField(key, value)
        backend.startLineTest()
        assert wait_for(lambda: backend.diagnosisProgress > 0.02)
        backend.disconnectDevice()
        assert wait_for(lambda: not backend.connected and not backend.diagnosisRunning, 10)
    finally:
        fake.close()


def test_lettura_registri_con_una_risposta_corta(backend):
    """Percorso completo server -> client -> backend: il dispositivo manda 2
    registri invece di 3. La tabella non si aggiorna, il log non dice "riuscita"."""
    fake = FakeLine({1: plain([123, 124, 125])}, behavior={1: {"short": True}})
    try:
        connect(backend, fake)
        for key, value in {"slave": "1", "regtype": "Holding Registers", "addrStyle": "0-based",
                           "address": "0", "count": "3", "kind": "Raw"}.items():
            backend.setReaderField(key, value)
        backend.readOnce()
        assert wait_for(lambda: any(m.startswith("Lettura non riuscita") for m in messages(backend)))
    finally:
        fake.close()
    assert backend.registers.count == 0
    assert not any(m.startswith("Lettura riuscita") for m in messages(backend))
    assert any("risposta incompleta: 2 registri invece di 3" in m for m in messages(backend, "error"))


def test_replay_csv_con_il_punto_e_virgola(backend, tmp_path):
    """Il formato che esporta l'app: "ts;v" con la virgola decimale, dalla
    scelta della colonna fino al segnale."""
    from PySide6.QtCore import QUrl
    path = tmp_path / "misure.csv"
    path.write_text("ts;v\n0;1,5\n1;2,5\n2;3,5\n", encoding="utf-8")
    assert backend.loadCsvColumns(QUrl.fromLocalFile(str(path))) == ["ts", "v"]
    assert backend.serverFields["csvColumn"] == "v"
    backend.setServerField("simKind", "CSV")
    signal = backend._build_signal()
    assert signal.value(0) == 1.5


def test_valore_float32_fuori_scala_nel_server(backend):
    backend.setServerField("newTable", "Holding Register")
    backend.setServerField("newFormat", "FLOAT32")
    backend.setServerField("newAddress", "10")
    backend.setServerField("newValue", "1e40")
    backend.addServerRow()
    assert "fuori scala" in backend.serverError


def test_profilo_con_un_ordine_inesistente(backend, tmp_path):
    path = tmp_path / "profilo.json"
    path.write_text(json.dumps({"entries": [
        {"address": 0, "type": "FLOAT32", "order": "XXXX"},
        {"address": 2, "type": "FLOAT32", "order": "cdab"}]}), encoding="utf-8")
    entries, skipped = backend._read_profile_entries(str(path))
    assert skipped == 1 and [(e["address"], e["order"]) for e in entries] == [(2, "CDAB")]


def test_elenco_del_monitor_oltre_l_ultimo_registro(backend, tmp_path):
    from PySide6.QtCore import QUrl
    path = tmp_path / "elenco.json"
    rows = [{"slave": 1, "table": "Holding Registers", "address": 65535, "type": "FLOAT64"},
            {"slave": 1, "table": "Holding Registers", "address": 65532, "type": "FLOAT64"}]
    path.write_text(json.dumps({"format": "bigscanner-monitor", "rows": rows}), encoding="utf-8")
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(path)))
    assert [r["addressText"] for r in backend.monitorRows.items] == ["HR 65532"]
    assert any("1 scartate" in m for m in messages(backend))


def test_un_clone_malformato_non_rompe_l_interfaccia(backend, tmp_path):
    from PySide6.QtCore import QUrl
    path = tmp_path / "rotto.json"
    path.write_text(json.dumps({"format": "bigscanner-clone", "source": [1]}), encoding="utf-8")
    backend.loadServerClone(QUrl.fromLocalFile(str(path)))
    assert not backend.serverCloneLoaded
    assert any("clone non caricato" in m for m in messages(backend, "error"))
