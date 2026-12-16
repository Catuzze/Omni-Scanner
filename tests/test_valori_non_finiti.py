"""Ricontrollo della 7.18.2, RI-02: scala, offset e soglie non finiti, e campioni NaN/infinito.

Il caso del ricontrollo: Monitor, holding 10 UINT16 = 1234, Scala x = "nan", soglia max 1: la
riga era accettata, valore NaN, stato "ok" e nessuna spiegazione (NaN non e' ne' sopra ne' sotto
una soglia). Anche un elenco JSON con "scale": "nan" era valido. Non e' dimostrato che sia nato
con la 7.18.2: e' emerso nel ricontrollo.

Ora: NaN e infinito (anche "1e400", che diventa infinito) sono rifiutati nel modulo, in Modifica,
nei file del Monitor e nella mappa di decodifica; i campi vuoti restano validi (soglia spenta,
scala 1, offset 0). Un campione che dal dispositivo arriva NaN o infinito (FLOAT32 0x7FC00000, o
una conversione che va fuori scala) non e' un valore "ok" e non e' 0: la riga dice "valore non
valutabile" con il motivo, le soglie non sono controllate e il grafico non disegna il punto.
"""
import json
import math
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl  # noqa: E402

from core.modbus import ModbusServerEngine  # noqa: E402
from frontend.backend import MONITOR_FORMAT  # noqa: E402
from tests.test_backend_e2e import app, backend, free_port, messages, wait_for  # noqa: E402,F401


@pytest.fixture
def server():
    srv = ModbusServerEngine(device_id=1)
    port = free_port()
    srv.start_tcp("127.0.0.1", port)
    srv.write_holding(10, [1234])
    yield srv, port
    srv.shutdown()


def connect(b, port):
    b.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port), "timeout": "1", "demo": False})
    assert wait_for(lambda: b.connected)


def fields(b, **values):
    base = {"slave": "1", "regtype": "Holding Registers", "addrStyle": "0-based", "address": "10",
            "type": "UINT16", "order": "ABCD", "scale": "1", "offset": "0", "low": "", "high": "",
            "label": "Prova", "unit": "", "interval": "150"}
    base.update(values)
    for key, value in base.items():
        b.setMonitorField(key, value)


@pytest.mark.parametrize("field,text", [
    ("scale", "nan"), ("scale", "NaN"), ("scale", "inf"), ("scale", "-inf"), ("scale", "1e400"),
    ("offset", "nan"), ("offset", "-Infinity"), ("low", "nan"), ("high", "inf"), ("high", "1e999"),
])
def test_modulo_rifiuta_nan_e_infinito(backend, field, text):
    fields(backend, **{"high": "1", **{field: text}})
    backend.addMonitorRow()
    assert backend.monitorRows.count == 0
    assert "NaN" in backend.monitorError or "infinit" in backend.monitorError, backend.monitorError


def test_campi_vuoti_e_numeri_finiti_restano_validi(backend):
    fields(backend, scale="", offset="", low="", high="")
    backend.addMonitorRow()
    assert backend.monitorRows.count == 1 and backend.monitorError == ""
    fields(backend, address="11", scale="0,1", offset="-3", low="-1e30", high="1e30")
    backend.addMonitorRow()
    assert backend.monitorRows.count == 2 and backend.monitorError == ""


def test_modifica_con_nan_rifiutata_storico_tenuto(server, backend):
    srv, port = server
    connect(backend, port)
    fields(backend, scale="0.1", high="200")
    backend.addMonitorRow()
    backend.startMonitor()
    assert wait_for(lambda: backend.monitorRows.get(0)["valueText"] == "123.4")
    key = backend.monitorRows.get(0)["key"]
    backend.editMonitorRow(key)
    backend.setMonitorField("scale", "nan")
    backend.addMonitorRow()
    assert "NaN" in backend.monitorError
    assert backend.monitorEditing                       # la modifica resta aperta per correggere
    assert backend._monitor_conf[key]["scale"] == 0.1
    assert wait_for(lambda: len(backend._monitor_history[key]) >= 2)
    backend.cancelMonitorEdit()
    backend.stopMonitor()


@pytest.mark.parametrize("bad", [{"scale": "nan"}, {"scale": float("nan")}, {"offset": float("inf")},
                                 {"high": "inf"}, {"low": float("-inf")}, {"scale": "1e400"}])
def test_file_con_valori_non_finiti_rifiutato_elenco_tenuto(server, backend, tmp_path, bad):
    """Il file e' rifiutato prima di toccare l'elenco aperto: righe, chiave, storico e polling."""
    srv, port = server
    connect(backend, port)
    fields(backend)
    backend.addMonitorRow()
    backend.startMonitor()
    key = backend.monitorRows.get(0)["key"]
    assert wait_for(lambda: len(backend._monitor_history[key]) >= 1)
    row = {"slave": 1, "table": "Holding Registers", "address": 10, "type": "UINT16", "label": "Da file"}
    row.update(bad)
    path = tmp_path / "nan.json"
    path.write_text(json.dumps({"format": MONITOR_FORMAT, "rows": [row]}), encoding="utf-8")
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(path)))
    assert backend.monitorRows.count == 1 and backend.monitorRows.get(0)["key"] == key
    assert backend.monitorRunning
    before = len(backend._monitor_history[key])
    assert wait_for(lambda: len(backend._monitor_history[key]) > before)
    assert any("Elenco del monitor non aperto" in m for m in messages(backend, "error"))
    backend.stopMonitor()


def test_file_in_parte_valido_salta_le_righe_non_finite(backend, tmp_path):
    rows = [{"slave": 1, "table": "Holding Registers", "address": 10, "type": "UINT16", "scale": "nan"},
            {"slave": 1, "table": "Holding Registers", "address": 11, "type": "UINT16", "scale": 2}]
    path = tmp_path / "misto.json"
    path.write_text(json.dumps({"format": MONITOR_FORMAT, "rows": rows}), encoding="utf-8")
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(path)))
    assert backend.monitorRows.count == 1
    assert backend._monitor_conf[backend.monitorRows.get(0)["key"]]["scale"] == 2.0


def float32_words(value):
    import struct
    hi, lo = struct.unpack(">HH", struct.pack(">f", value))
    return [hi, lo]


def test_campione_nan_dal_dispositivo_non_valutabile(server, backend):
    srv, port = server
    srv.write_holding(20, float32_words(float("nan")))
    connect(backend, port)
    fields(backend, address="20", type="FLOAT32", high="1", low="-1")
    backend.addMonitorRow()
    alarms = []
    backend.monitorSample.connect(lambda key, value, alarm: alarms.append((value, alarm)))
    backend.startMonitor()
    assert wait_for(lambda: backend.monitorRows.get(0)["state"] == "error")
    row = backend.monitorRows.get(0)
    assert row["valueText"] == "NaN" and "non valutabil" in row["errorDetail"] and "NaN" in row["errorDetail"]
    assert row["sampleAt"]
    key = row["key"]
    assert len(backend._monitor_history[key]) == 0     # niente punto NaN nel grafico o nel CSV
    assert not alarms                                  # nessun campione disegnato, nessuna soglia "verificata"
    # una volta sola nel log, come avviso
    assert wait_for(lambda: any("non valutabil" in m for m in messages(backend, "warning")))
    # torna un numero vero: stato normale, di nuovo nel grafico
    srv.write_holding(20, float32_words(0.5))
    assert wait_for(lambda: backend.monitorRows.get(0)["state"] == "ok")
    assert backend.monitorRows.get(0)["errorDetail"] == ""
    assert wait_for(lambda: alarms and alarms[-1] == (0.5, False))
    # infinito
    srv.write_holding(20, float32_words(float("inf")))
    assert wait_for(lambda: backend.monitorRows.get(0)["state"] == "error")
    assert "infinit" in backend.monitorRows.get(0)["errorDetail"]
    backend.stopMonitor()
    assert len([m for m in messages(backend, "warning") if "non valutabil" in m]) == 2


def test_conversione_fuori_scala_non_valutabile(server, backend):
    """Scala finita ma enorme: 1234 x 1e308 va oltre il massimo di un double."""
    srv, port = server
    connect(backend, port)
    fields(backend, scale="1e308", high="1")
    backend.addMonitorRow()
    assert backend.monitorRows.count == 1
    backend.startMonitor()
    assert wait_for(lambda: backend.monitorRows.get(0)["state"] == "error")
    assert "infinit" in backend.monitorRows.get(0)["errorDetail"]
    backend.stopMonitor()


def test_mappa_di_decodifica_rifiuta_nan(backend, tmp_path):
    for key, value in (("address", "0"), ("type", "UINT16"), ("scale", "nan"), ("offset", "0"), ("label", "x")):
        backend.setDecodeField(key, value)
    backend.addDecodeEntry()
    assert backend.decodeMap.count == 0 and backend.decodeError
    backend.setDecodeField("scale", "2")
    backend.setDecodeField("offset", "inf")
    backend.addDecodeEntry()
    assert backend.decodeMap.count == 0 and backend.decodeError
    backend.setDecodeField("offset", "1")
    backend.addDecodeEntry()
    assert backend.decodeMap.count == 1
    # profilo da file: la voce non finita e' saltata, quella buona resta
    path = tmp_path / "profilo.json"
    path.write_text(json.dumps({"entries": [{"address": 1, "type": "UINT16", "scale": "nan"},
                                            {"address": 2, "type": "UINT16", "scale": 3}]}), encoding="utf-8")
    backend.loadDecodeProfile(QUrl.fromLocalFile(str(path)))
    entries = [backend.decodeMap.get(i) for i in range(backend.decodeMap.count)]
    assert all(math.isfinite(float(e["scale"])) for e in entries if "scale" in e)
