"""Monitor multislave (6.4): lo stesso valore su piu' slave, tutti i tipi e le
quattro tabelle, letture a blocchi che non spezzano i valori, slave offline
che non rallentano gli altri, aggiunta dalla mappa o da un profilo, elenco
salvato in .json e CSV.

Dall'altra parte c'e' una finta linea Modbus TCP su 127.0.0.1 (byte veri su
un socket, come un gateway con piu' slave dietro): si vede quali domande
arrivano davvero e si puo' spegnere o riaccendere uno slave durante il test.
"""
from datetime import datetime
import csv
import json
import logging
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

from core.edizione import CURRENT as EDITION  # noqa: E402
from core.modbus import float32_to_registers, float64_to_registers, uint32_to_registers  # noqa: E402
from fakeline import FakeLine  # noqa: E402


def registers(start, values):
    return dict(zip(range(start, start + len(values)), values))


def meter(volts, amps, energy):
    """Un analizzatore di rete: FLOAT32 a 0 e 2, UINT32 a 4, FLOAT64 a 10."""
    return {"holding": {**registers(0, float32_to_registers(volts, "ABCD")),
                        **registers(2, float32_to_registers(amps, "CDAB")),
                        **registers(4, uint32_to_registers(energy, "ABCD")),
                        **registers(6, [0xFFF6, 0x0009, 0, 0]),   # INT16 -10, bit 0 e 3
                        **registers(10, float64_to_registers(49.95, "ABCD")),
                        **registers(200, [7])},
            "input": registers(0, [1234]),
            "coils": {0: 1, 1: 0, 2: 1, 3: 1},
            "discrete": {0: 0, 1: 1}}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_monitor_multislave")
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


@pytest.fixture
def line():
    lines = []

    def make(devices):
        lines.append(FakeLine(devices))
        return lines[-1]
    yield make
    for fake in lines:
        fake.close()


def connect(backend, fake, timeout="0.2"):
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(fake.port), "timeout": timeout,
                              "demo": False})
    assert wait_for(lambda: backend.connected)


def messages(backend, level=None):
    return [i["message"] for i in backend._log.items if level is None or i["level"] == level]


def logged(backend, text, level=None):
    return any(text in m for m in messages(backend, level))


def add(backend, **fields):
    defaults = {"regtype": "Holding Registers", "addrStyle": "0-based", "type": "UINT16", "order": "ABCD",
                "label": "", "scale": "1", "offset": "0", "unit": "", "low": "", "high": ""}
    for key, value in {**defaults, **fields}.items():
        backend.setMonitorField(key, str(value))
    backend.addMonitorRow()


def rows(backend):
    return backend.monitorRows.items


def values(backend):
    return {(r["slave"], r["name"] or r["addressText"]): r["valueText"] for r in rows(backend)}


def run(backend, until, interval="80", timeout=8.0):
    backend.setMonitorField("interval", interval)
    backend.startMonitor()
    try:
        assert wait_for(until, timeout), messages(backend)[-10:]
    finally:
        backend.stopMonitor()


# ------------------------------------------------------------------ piu' slave
def test_lo_stesso_valore_su_un_elenco_di_slave(backend, line):
    fake = line({1: meter(230.5, 1, 0), 2: meter(231.5, 1, 0), 3: meter(229.0, 1, 0)})
    connect(backend, fake)
    add(backend, slave="1-3", address="0", type="FLOAT32", label="Tensione L1", unit="V")
    assert [r["slave"] for r in rows(backend)] == [1, 2, 3]
    assert logged(backend, "Monitor: aggiunte 3 righe sugli slave 1-3")
    assert backend.monitorTransactions == 3
    assert backend.monitorFields["label"] == ""          # il nome si svuota, pronto per il valore dopo
    run(backend, lambda: all(r["valueText"] != "—" for r in rows(backend)))
    assert values(backend) == {(1, "Tensione L1"): "230.5", (2, "Tensione L1"): "231.5", (3, "Tensione L1"): "229"}
    assert [r["title"] for r in rows(backend)][0] == "Slave 1 · Tensione L1"
    assert {(s, fc, start, n) for s, fc, start, n in fake.asked()} == {(1, 3, 0, 2), (2, 3, 0, 2), (3, 3, 0, 2)}
    assert logged(backend, "Monitor avviato: 3 valori di 3 slave (1-3) con 3 letture per ciclo")


def test_le_righe_gia_presenti_non_si_ripetono(backend):
    add(backend, slave="1-3", address="0")
    add(backend, slave="2-4", address="0")
    assert [r["slave"] for r in rows(backend)] == [1, 2, 3, 4]
    assert logged(backend, "Monitor: aggiunto slave 4, holding register 0 (UINT16), 2 righe già presenti saltate")
    add(backend, slave="1", address="0")
    assert logged(backend, "Monitor: 1 riga era già nell'elenco", "warning")


@pytest.mark.parametrize("text, error", [
    ("", "Slave: scrivi un ID o un elenco"),
    ("0-3", "Slave: ID ammessi 1–247 (\"0-3\")"),
    ("1-x", "Slave: \"1-x\" non è un ID né un intervallo"),
])
def test_elenco_di_slave_sbagliato(backend, text, error):
    add(backend, slave=text, address="0")
    assert not rows(backend)
    assert backend.monitorError.startswith(error)


# ------------------------------------------------------------- tipi e tabelle
def test_tutti_i_tipi_in_una_lettura_sola(backend, line):
    """Valori da 1, 2 e 4 registri vicini: una domanda sola, e nessun valore
    spezzato; il 200 e' lontano e va in una seconda lettura."""
    fake = line({1: meter(230.25, 12.5, 1_254_300)})
    connect(backend, fake)
    add(backend, slave="1", address="0", type="FLOAT32", label="Tensione", unit="V")
    add(backend, slave="1", address="2", type="FLOAT32", order="CDAB", label="Corrente", unit="A")
    add(backend, slave="1", address="4", type="UINT32", label="Energia", scale="0.001", unit="kWh")
    add(backend, slave="1", address="6", type="INT16", label="Temperatura")
    add(backend, slave="1", address="7", type="BITFIELD", label="Stato | 0=Run, 3=Guasto")
    add(backend, slave="1", address="10", type="FLOAT64", label="Frequenza", unit="Hz")
    add(backend, slave="1", address="200", type="UINT16", label="Lontano")
    assert backend.monitorTransactions == 2
    run(backend, lambda: all(r["valueText"] != "—" for r in rows(backend)))
    assert values(backend) == {
        (1, "Tensione"): "230.25", (1, "Corrente"): "12.5", (1, "Energia"): "1254.3", (1, "Temperatura"): "-10",
        (1, "Stato"): "Run, Guasto  (0x0009)", (1, "Frequenza"): "49.95", (1, "Lontano"): "7",
    }
    assert {r[1:] for r in fake.asked()} == {(3, 0, 14), (3, 200, 1)}
    assert not logged(backend, "rifiutata in blocco")
    by_name = {r["name"]: r for r in rows(backend)}
    assert by_name["Corrente"]["typeText"] == "FLOAT32 · CDAB"
    assert by_name["Temperatura"]["typeText"] == "INT16"
    assert by_name["Tensione"]["rawText"] == " ".join(f"0x{v:04X}" for v in float32_to_registers(230.25, "ABCD"))
    assert by_name["Energia"]["unit"] == "kWh"


def test_blocco_rifiutato_si_legge_valore_per_valore(backend, line):
    """Molti dispositivi rifiutano (eccezione 02) una lettura che comprende
    registri che non hanno, anche se in mezzo a due valori veri: allora quello
    slave si legge un valore per domanda, e gli altri restano a blocchi."""
    holes = meter(230.25, 12.5, 1_254_300)
    del holes["holding"][8], holes["holding"][9]
    fake = line({1: holes, 2: meter(231, 1, 0)})
    connect(backend, fake)
    add(backend, slave="1-2", address="0", type="FLOAT32", label="Tensione")
    add(backend, slave="1-2", address="10", type="FLOAT64", label="Frequenza")
    assert backend.monitorTransactions == 2
    run(backend, lambda: all(r["valueText"] != "—" for r in rows(backend)) and len(fake.asked(1)) >= 5)
    assert values(backend) == {(s, name): v for s in (1, 2) for name, v in (("Tensione", "230.25" if s == 1 else "231"),
                                                                            ("Frequenza", "49.95"))}
    assert all(r["state"] == "ok" for r in rows(backend))
    assert logged(backend, "Monitor: slave 1, holding register da 0 a 13 (14 registri) rifiutata in blocco "
                           "(indirizzo non presente nel dispositivo (eccezione 02 ILLEGAL DATA ADDRESS)): "
                           "per lo slave 1 leggo i valori uno per uno", "warning")
    assert not messages(backend, "error")                 # nessuna riga in errore, neanche per un ciclo
    assert fake.asked(1)[:3] == [(1, 3, 0, 14), (1, 3, 0, 2), (1, 3, 10, 4)]
    assert set(fake.asked(1)[3:]) == {(1, 3, 0, 2), (1, 3, 10, 4)}
    assert set(fake.asked(2)) == {(2, 3, 0, 14)}
    assert backend.monitorTransactions == 3


def test_eccezioni_del_gateway_contano_come_silenzio(backend, line):
    """0B dal gateway: lo slave dietro non risponde, quindi va offline come per un timeout."""
    fake = line({1: meter(230, 1, 0)})
    connect(backend, fake)
    fake.devices[1] = {"holding": {}}
    original = fake._answer
    fake._answer = lambda unit, pdu: (original(unit, pdu), bytes([pdu[0] | 0x80, 11]))[1]
    add(backend, slave="1", address="0")
    run(backend, lambda: logged(backend, "slave 1 non risponde (3 letture di fila senza risposta)"), interval="30")
    assert [r["state"] for r in backend.monitorSlaves.items] == ["idle"]      # fermo: la striscia si azzera


def test_coil_ingressi_e_input_register(backend, line):
    fake = line({5: meter(0, 0, 0)})
    connect(backend, fake)
    add(backend, slave="5", regtype="Coils", address="0", label="Uscita 1")
    add(backend, slave="5", regtype="Coils", address="3", label="Uscita 4")
    add(backend, slave="5", regtype="Discrete Inputs", address="1", label="Ingresso 2")
    add(backend, slave="5", regtype="Input Registers", address="0", label="Misura")
    assert [r["typeText"] for r in rows(backend)] == ["BIT", "BIT", "BIT", "UINT16"]
    assert [r["addressText"] for r in rows(backend)] == ["Coil 0", "Coil 3", "DI 1", "IR 0"]
    assert backend.monitorTransactions == 3              # i due coil in una lettura
    run(backend, lambda: all(r["valueText"] != "—" for r in rows(backend)))
    assert values(backend) == {(5, "Uscita 1"): "ON", (5, "Uscita 4"): "ON", (5, "Ingresso 2"): "ON",
                               (5, "Misura"): "1234"}
    assert {r[1:] for r in fake.asked()} == {(1, 0, 4), (2, 1, 1), (4, 0, 1)}


def test_indirizzo_nella_notazione_scelta(backend):
    backend.setMonitorField("regtype", "Holding Registers")
    backend.setMonitorField("addrStyle", "0-based")
    backend.setMonitorField("address", "9")
    backend.setMonitorField("type", "FLOAT32")
    backend.setMonitorField("addrStyle", "PLC")
    assert backend.monitorFields["address"] == "40010"        # stesso registro, altra notazione
    assert "PLC 40010–40011" in backend.monitorAddressHint and "FLOAT32 = 2 registri" in backend.monitorAddressHint
    backend.setMonitorField("regtype", "Input Registers")
    assert backend.monitorFields["address"] == "30010"
    add(backend, slave="1", regtype="Input Registers", addrStyle="PLC", address="30010", type="FLOAT32")
    conf = next(iter(backend._monitor_conf.values()))
    assert conf["address"] == 9
    assert rows(backend)[0]["addressText"] == "30010"
    backend.setMonitorField("addrStyle", "1-based")
    assert rows(backend)[0]["addressText"] == "IR 10"         # le righe seguono la notazione


def test_il_vecchio_campo_sign_resta_valido(backend, app):
    """La 6.3 salvava monitor/sign: all'avvio diventa il tipo, e setMonitorField("sign") funziona ancora."""
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    backend.setMonitorField("sign", "INT16")
    assert backend.monitorFields["type"] == "INT16"
    settings = QSettings()
    settings.remove("monitor/type")
    settings.setValue("monitor/sign", "INT16")
    other = Backend()
    try:
        assert other.monitorFields["type"] == "INT16"
    finally:
        other.shutdown()


def test_soglia_uguale_al_valore_non_scatta(backend, line):
    """222 x 0.1 fa 22.200000000000003: a video e' 22.2 e non supera il massimo 22.2."""
    fake = line({2: {"holding": {0: 222}}})
    connect(backend, fake)
    add(backend, slave="2", address="0", scale="0.1", unit="°C", low="20", high="22.2")
    run(backend, lambda: rows(backend)[0]["valueText"] != "—")
    assert rows(backend)[0]["valueText"] == "22.2" and rows(backend)[0]["state"] == "ok"
    assert not logged(backend, "sopra il massimo")


# ------------------------------------------------------ slave offline e stato
def test_uno_slave_spento_non_ferma_gli_altri(backend, line, monkeypatch):
    import frontend.monitor_backend as module
    monkeypatch.setattr(module, "MONITOR_RETRY_S", 1.0)
    fake = line({1: meter(230, 1, 0), 2: meter(231, 1, 0), 3: meter(232, 1, 0)})
    fake.mute.add(3)
    connect(backend, fake)
    add(backend, slave="1-3", address="0", type="FLOAT32", label="Tensione")
    add(backend, slave="1-3", address="200", label="Stato")
    backend.setMonitorField("interval", "50")
    backend.startMonitor()
    try:
        assert wait_for(lambda: logged(backend, "Monitor: slave 3 non risponde (3 letture di fila senza risposta): "
                                                "lo riprovo ogni 1.0 s, gli altri continuano", "warning"))
        assert wait_for(lambda: {r["slave"]: r["state"] for r in backend.monitorSlaves.items}
                        == {1: "ok", 2: "ok", 3: "offline"})
        assert all(r["state"] == "offline" and r["rawText"] == "offline" for r in rows(backend) if r["slave"] == 3)
        assert backend.monitorSlavesText == "3 slave · 2 in linea · offline 3"
        # offline: gli altri continuano a ogni ciclo, lo slave 3 solo ogni MONITOR_RETRY_S
        before = len(fake.asked(3)), len(fake.asked(1))
        wait_for(lambda: False, timeout=0.6)
        assert len(fake.asked(3)) - before[0] <= 1
        assert len(fake.asked(1)) - before[1] >= 6
        # si riaccende: al tentativo successivo torna nel ciclo
        fake.mute.discard(3)
        assert wait_for(lambda: logged(backend, "Monitor: slave 3 risponde di nuovo, torna nel ciclo", "success"))
        assert wait_for(lambda: all(r["state"] == "ok" for r in rows(backend)))
    finally:
        backend.stopMonitor()


def test_lo_slave_offline_costa_una_domanda_non_quattro(backend, line):
    """Una sola domanda per timeout (pymodbus di suo ne farebbe 4)."""
    fake = line({1: meter(230, 1, 0)})
    fake.mute.add(1)
    connect(backend, fake, timeout="0.1")
    add(backend, slave="1", address="0")
    run(backend, lambda: logged(backend, "slave 1 non risponde (3 letture di fila"))
    assert len(fake.asked(1)) == 3


def test_uno_slave_che_risponde_con_un_eccezione_resta_in_linea(backend, line):
    fake = line({4: {"holding": {0: 5}}})
    connect(backend, fake)
    add(backend, slave="4", address="0", label="Presente")
    add(backend, slave="4", address="300", label="Assente")
    backend.setMonitorField("interval", "30")
    backend.startMonitor()
    try:
        assert wait_for(lambda: len(fake.asked(4)) >= 12)
        # i risultati arrivano all'interfaccia con la coda degli eventi: su una
        # macchina lenta (la CI su Windows) qualche istante dopo le domande
        assert wait_for(lambda: {r["name"]: r["state"] for r in rows(backend)}
                        == {"Presente": "ok", "Assente": "error"}), [(r["name"], r["state"]) for r in rows(backend)]
        assert wait_for(lambda: [r["state"] for r in backend.monitorSlaves.items] == ["warn"])
        assert not logged(backend, "non risponde (3 letture")
        errors = [m for m in messages(backend, "error") if "holding register 300" in m]
        assert len(errors) == 1 and "eccezione 02 ILLEGAL DATA ADDRESS" in errors[0]   # una volta sola
    finally:
        backend.stopMonitor()


def test_pausa_fra_le_letture(backend, line):
    """Per gateway e dispositivi lenti: fra una domanda e l'altra almeno la pausa."""
    fake = line({s: meter(230, 1, 0) for s in (1, 2, 3)})
    connect(backend, fake)
    add(backend, slave="1-3", address="0")
    backend.setMonitorField("pause", "120")
    run(backend, lambda: len(fake.requests) >= 5, interval="50")
    times = [r[0] for r in fake.requests[:5]]
    assert min(b - a for a, b in zip(times, times[1:])) >= 0.11
    assert logged(backend, "pausa 120 ms fra le letture")


# --------------------------------------------------- dalla mappa e dal profilo
def test_le_voci_della_mappa_su_ogni_slave(backend):
    for address, kind, label, unit in (("0", "FLOAT32", "Tensione", "V"), ("10", "FLOAT64", "Frequenza", "Hz")):
        for key, value in (("address", address), ("type", kind), ("order", "ABCD"), ("scale", "1"),
                           ("offset", "0"), ("unit", unit), ("label", label)):
            backend.setDecodeField(key, value)
        backend.addDecodeEntry()
    backend.setMonitorField("slave", "1-4")
    backend.addMonitorFromMap()
    assert len(rows(backend)) == 8
    assert {(r["slave"], r["name"], r["typeText"]) for r in rows(backend)} == {
        (s, name, kind) for s in range(1, 5) for name, kind in (("Tensione", "FLOAT32 · ABCD"),
                                                                ("Frequenza", "FLOAT64 · ABCD"))}
    assert logged(backend, "Monitor: aggiunte 8 righe dalla mappa (2 voci) sugli slave 1-4")
    assert backend.monitorTransactions == 4               # 0-13 in una lettura per slave


def test_mappa_vuota(backend):
    backend.addMonitorFromMap()
    assert "mappa di decodifica è vuota" in backend.monitorError


def test_le_voci_di_un_profilo_su_ogni_slave(backend, tmp_path):
    from PySide6.QtCore import QUrl
    profile = tmp_path / "analizzatore.json"
    profile.write_text(json.dumps({"entries": [
        {"address": 0, "type": "FLOAT32", "order": "CDAB", "label": "Tensione", "scale": 1, "unit": "V"},
        {"address": 4, "type": "UINT32", "label": "Energia", "scale": 0.001, "unit": "kWh"},
        {"address": 9, "type": "NON ESISTE"},
    ]}), encoding="utf-8")
    backend.setMonitorField("slave", "10, 12")
    backend.addMonitorFromProfile(QUrl.fromLocalFile(str(profile)))
    assert [(r["slave"], r["name"]) for r in rows(backend)] == [
        (10, "Tensione"), (10, "Energia"), (12, "Tensione"), (12, "Energia")]
    assert logged(backend, "1 voce scartata dal profilo perché non valide", "warning")
    assert logged(backend, "aggiunte 4 righe dal profilo analizzatore.json (2 voci) sugli slave 10, 12")
    backend.addMonitorFromProfile(QUrl.fromLocalFile(str(tmp_path / "manca.json")))
    assert backend.monitorError.startswith("profilo non caricato:")


def test_troppe_righe(backend):
    from frontend.backend import MONITOR_MAX_ROWS
    add(backend, slave="1-247", address="0")
    for address in range(1, MONITOR_MAX_ROWS // 247 + 1):
        add(backend, slave="1-247", address=str(address))
    assert len(rows(backend)) <= MONITOR_MAX_ROWS
    assert "al massimo 1000 righe" in backend.monitorError


# ------------------------------------------------------ elenco salvato e CSV
def test_elenco_salvato_e_riaperto(backend, tmp_path):
    from PySide6.QtCore import QUrl
    add(backend, slave="1-2", address="0", type="FLOAT32", order="CDAB", label="Tensione", unit="V",
        low="200", high="250")
    add(backend, slave="5", regtype="Coils", address="3", label="Uscita 4")
    backend.setMonitorField("interval", "750")
    backend.setMonitorField("pause", "40")
    backend._sync_monitor_interval()
    backend._sync_monitor_pause()
    saved = tmp_path / "impianto"
    backend.saveMonitorConfig(QUrl.fromLocalFile(str(saved)))
    data = json.loads((tmp_path / "impianto.json").read_text(encoding="utf-8"))
    assert data["format"] == EDITION.file_format("monitor") and data["interval"] == 750 and data["pause"] == 40
    assert data["rows"][0] == {"slave": 1, "table": "Holding Registers", "address": 0, "type": "FLOAT32",
                               "order": "CDAB", "label": "Tensione", "scale": 1.0, "offset": 0.0, "unit": "V",
                               "low": 200.0, "high": 250.0}
    before = [dict(r, key=None) for r in rows(backend)]
    backend.clearMonitorRows()
    backend.setMonitorField("interval", "100")
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "impianto.json")))
    assert [dict(r, key=None) for r in rows(backend)] == before
    assert backend.monitorFields["interval"] == "750" and backend.monitorFields["pause"] == "40"
    assert logged(backend, "Elenco del monitor aperto: 3 righe (slave 1-2, 5)", "success")
    # un file qualsiasi non svuota l'elenco
    other = tmp_path / "altro.json"
    other.write_text(json.dumps({"entries": []}), encoding="utf-8")
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(other)))
    assert len(rows(backend)) == 3
    assert logged(backend, f"non è un elenco del Monitor di {EDITION.name}", "error")


def test_csv_con_nome_tipo_e_valore(backend, line, tmp_path):
    from PySide6.QtCore import QUrl
    fake = line({1: meter(230.5, 1, 0), 5: meter(0, 0, 0)})
    connect(backend, fake)
    add(backend, slave="1", address="0", type="FLOAT32", label="Tensione", unit="V")
    add(backend, slave="5", regtype="Coils", address="0", label="Uscita 1")
    run(backend, lambda: all(r["valueText"] != "—" for r in rows(backend)))
    backend.exportMonitorCsv(QUrl.fromLocalFile(str(tmp_path / "campioni")))
    assert wait_for(lambda: (tmp_path / "campioni.csv").exists())     # 7.18.4: si scrive nel lavoro
    with open(tmp_path / "campioni.csv", encoding="utf-8-sig", newline="") as stream:
        table = list(csv.reader(stream, delimiter=";"))
    assert table[0] == ["Data e ora", "Slave", "Nome", "Tabella", "Indirizzo", "Tipo", "Grezzo", "Valore", "Unità"]
    first = {row[2]: row for row in table[1:]}
    datetime.strptime(first["Tensione"][0], "%Y-%m-%d %H:%M:%S")       # con la data: si registra anche oltre mezzanotte
    assert first["Tensione"][1:] == ["1", "Tensione", "Holding Registers", "HR 0", "FLOAT32 · ABCD",
                                     " ".join(f"0x{v:04X}" for v in float32_to_registers(230.5, "ABCD")),
                                     "230,5", "V"]
    assert first["Uscita 1"][1:] == ["5", "Uscita 1", "Coils", "Coil 0", "BIT", "1", "1", ""]


def test_nel_csv_un_uint64_non_perde_cifre(backend, line, tmp_path):
    from PySide6.QtCore import QUrl
    big = 12_345_678_901_234_567
    fake = line({1: {"holding": registers(0, [(big >> s) & 0xFFFF for s in (48, 32, 16, 0)])}})
    connect(backend, fake)
    add(backend, slave="1", address="0", type="UINT64", label="Contatore")
    run(backend, lambda: rows(backend)[0]["valueText"] != "—")
    assert rows(backend)[0]["valueText"] == str(big)
    backend.exportMonitorCsv(QUrl.fromLocalFile(str(tmp_path / "contatore.csv")))
    assert wait_for(lambda: (tmp_path / "contatore.csv").exists())    # 7.18.4: si scrive nel lavoro
    with open(tmp_path / "contatore.csv", encoding="utf-8-sig", newline="") as stream:
        table = list(csv.reader(stream, delimiter=";"))
    assert table[1][7] == str(big)
    assert backend.monitorSeries(rows(backend)[0]["key"])[0] == float(big)


def test_aggiungi_al_monitor_dalla_lettura(backend):
    """Dalla Lettura registri: anche coil e ingressi, e con il tipo interpretato."""
    backend.setReaderField("kind", "FLOAT32")
    backend.setReaderField("order", "CDAB")
    backend.addMonitorFromReader(3, 10, "Holding Registers")
    backend.addMonitorFromReader(3, 2, "Discrete Inputs")
    assert [(r["slave"], r["addressText"], r["typeText"]) for r in rows(backend)] == [
        (3, "HR 10", "FLOAT32 · CDAB"), (3, "DI 2", "BIT")]


# ------------------------------------------------------------ funzioni pure
@pytest.mark.parametrize("spans, kwargs, expected", [
    ([(0, 2), (2, 2), (10, 4), (100, 1)], {}, [(0, 14), (100, 1)]),
    ([(0, 2), (8, 4)], {"max_count": 10}, [(0, 2), (8, 4)]),       # il FLOAT64 non si spezza
    ([(0, 4), (1, 2)], {}, [(0, 4)]),                                # valori sovrapposti
    ([(5, 1), (0, 2)], {"max_gap": 0}, [(0, 2), (5, 1)]),
    ([], {}, []),
])
def test_plan_read_spans(spans, kwargs, expected):
    from core.modbus import plan_read_spans
    assert plan_read_spans(spans, **kwargs) == expected


def test_plan_read_spans_non_supera_il_limite():
    from core.modbus import MAX_REGISTERS_PER_READ, plan_read_spans
    spans = [(a, 4) for a in range(0, 1000, 4)]
    blocks = plan_read_spans(spans)
    assert all(count <= MAX_REGISTERS_PER_READ for _, count in blocks)
    for start, width in spans:                                       # ogni valore sta tutto in un blocco
        assert any(s <= start and start + width <= s + n for s, n in blocks)


@pytest.mark.parametrize("text, expected", [
    ("1-3, 12 5;7", [1, 2, 3, 5, 7, 12]),
    ("10-8", [8, 9, 10]),
    ("247", [247]),
    ("1-3, 2-4", [1, 2, 3, 4]),
])
def test_parse_slaves(text, expected):
    from core.decoding import parse_slaves, slaves_text
    assert parse_slaves(text) == expected
    assert parse_slaves(slaves_text(expected)) == expected


def test_slaves_text():
    from core.decoding import slaves_text
    assert slaves_text([1, 2, 3, 5, 7, 8, 12]) == "1-3, 5, 7-8, 12"
    assert slaves_text([]) == ""
