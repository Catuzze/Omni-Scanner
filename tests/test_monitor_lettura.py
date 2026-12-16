"""7.18.2 (BS-06 del controllo della 7.18.1): "Apri in Lettura registri" da una riga del
Monitor portava solo lo slave; tabella, indirizzo, quantita' e tipo restavano quelli di prima
(Coil 3 dello slave 5 diventava holding 8, quantita' 2, Raw). Ora passa tutto il segnale, nella
notazione degli indirizzi della Lettura, senza leggere da solo e senza toccare il Monitor.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_backend_e2e import app, backend, wait_for  # noqa: E402,F401


def add(b, **fields):
    base = {"slave": "1", "regtype": "Holding Registers", "addrStyle": "0-based", "address": "0", "type": "UINT16",
            "order": "ABCD", "scale": "1", "offset": "0", "label": ""}
    base.update(fields)
    for key, value in base.items():
        b.setMonitorField(key, value)
    b.addMonitorRow()
    return b.monitorRows.get(b.monitorRows.count - 1)["key"]


def reader(b):
    f = b.readerFields
    return f["slave"], f["regtype"], f["address"], f["count"], f["kind"], f["order"]


def test_bobina_dal_monitor(backend):
    """Il caso del controllo: Lettura su holding 8 (2 registri), riga del Monitor slave 5, coil 3."""
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"),
                       ("address", "8"), ("count", "2"), ("kind", "Raw")):
        backend.setReaderField(key, value)
    key = add(backend, slave="5", regtype="Coils", address="3", type="BIT", label="Uscita pompa test")
    rows_before = [dict(r) for r in backend.monitorRows.items]
    text = backend.monitorRowToReader(key)
    assert reader(backend)[:4] == ("5", "Coils", "3", "1")
    assert "Uscita pompa test" in text and "coil 3" in text and "premi Leggi" in text
    assert [dict(r) for r in backend.monitorRows.items] == rows_before          # Monitor intatto


def test_holding_10_e_float_nella_notazione_della_lettura(backend):
    key = add(backend, slave="2", address="10")
    backend.monitorRowToReader(key)
    assert reader(backend)[:5] == ("2", "Holding Registers", "10", "1", "Raw")
    # Lettura in notazione PLC: l'indirizzo arriva in quella notazione
    backend.setReaderField("addrStyle", "PLC")
    key = add(backend, slave="3", regtype="Input Registers", address="100", type="FLOAT32", order="CDAB",
              scale="0.1", label="Potenza")
    text = backend.monitorRowToReader(key)
    assert reader(backend) == ("3", "Input Registers", "30101", "2", "FLOAT32", "CDAB")
    assert "scala e offset restano nel Monitor" in text
    spec = backend._reader_spec_or_none()
    assert (spec["regtype"], spec["address"], spec["count"]) == ("Input Registers", 100, 2)


def test_lettura_continua_si_ferma_e_lo_dice(backend):
    backend._demo_engine.error_rate = 0
    backend.toggleConnection({"mode": "TCP", "host": "x", "port": "502", "timeout": "1", "demo": True})
    assert wait_for(lambda: backend.connected)
    for k, v in (("slave", "1"), ("address", "0"), ("count", "2"), ("interval", "200")):
        backend.setReaderField(k, v)
    backend.startReader()
    assert backend.readerRunning
    key = add(backend, slave="1", address="4", type="INT32")
    text = backend.monitorRowToReader(key)
    assert not backend.readerRunning and "lettura continua fermata" in text
    assert reader(backend)[:5] == ("1", "Holding Registers", "4", "2", "INT32")


def test_andata_e_ritorno_lettura_monitor(backend):
    """Dalla Lettura al Monitor (Aggiungi al Monitor) e di nuovo alla Lettura: stesso segnale."""
    for key, value in (("slave", "7"), ("regtype", "Holding Registers"), ("addrStyle", "1-based"),
                       ("address", "21"), ("count", "2"), ("kind", "FLOAT32"), ("order", "BADC")):
        backend.setReaderField(key, value)
    backend.addMonitorFromReader(7, 20, "Holding Registers")
    conf = list(backend._monitor_conf.values())[-1]
    assert (conf["slave"], conf["address"], conf["type"], conf["order"]) == (7, 20, "FLOAT32", "BADC")
    for key, value in (("slave", "1"), ("address", "1"), ("count", "9"), ("kind", "Raw")):
        backend.setReaderField(key, value)
    backend.monitorRowToReader(backend.monitorRows.get(0)["key"])
    assert reader(backend) == ("7", "Holding Registers", "21", "2", "FLOAT32", "BADC")


# ------------------------------------------------------------- sulla finestra vera
@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    yield ctx
    close_window(ctx)


def test_finestra_menu_della_riga(ui, tmp_path):
    from PySide6.QtCore import Qt
    from tests.finestra import click, go, own_errors, shot, texts, texts_containing, until
    b = ui.backend
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("address", "8"), ("count", "2")):
        b.setReaderField(key, value)
    go(ui, 3)
    add(b, slave="5", regtype="Coils", address="3", type="BIT", label="Uscita pompa test")
    assert until(lambda: texts(ui, "Uscita pompa test", "QQuickListView"))
    click(ui, texts(ui, "Uscita pompa test", "QQuickListView")[0], Qt.RightButton)
    assert until(lambda: texts(ui, "Apri in Lettura registri"))
    click(ui, texts(ui, "Apri in Lettura registri")[0])
    assert until(lambda: ui.win.property("page") == 2)
    assert reader(b)[:4] == ("5", "Coils", "3", "1")
    assert until(lambda: texts_containing(ui, "In Lettura registri: \"Uscita pompa test\""))
    shot(ui, tmp_path / "bs06_lettura.png")
    assert not own_errors(ui), own_errors(ui)


# ------------------------------------------------------------- P5: Modifica riga
def test_modifica_nome_e_soglie_conserva_lo_storico(backend):
    key = add(backend, slave="1", address="10", label="Mandata", scale="0.1")
    with backend._monitor_lock:
        backend._monitor_history[key].extend([("10:00:00", "1234", 123.4), ("10:00:01", "1240", 124.0)])
    row = backend._monitor_index[key]
    backend._monitor_rows.update(row, {"valueText": "124", "state": "ok", "sampleAt": "10:00:01", "rawText": "1240"})
    backend.editMonitorRow(key)
    f = backend.monitorFields
    assert (f["slave"], f["address"], f["label"], f["scale"]) == ("1", "10", "Mandata", "0.1")
    assert backend.monitorEditing == key
    backend.setMonitorField("label", "Mandata caldaia")
    backend.setMonitorField("high", "120")
    backend.addMonitorRow()
    assert backend.monitorEditing == "" and backend.monitorRows.count == 1
    item = backend.monitorRows.get(0)
    assert item["name"] == "Mandata caldaia" and item["state"] == "alarm" and item["sampleAt"] == "10:00:01"
    assert len(backend._monitor_history[key]) == 2           # storico conservato
    assert backend._monitor_conf[key]["high"] == 120


def test_modifica_indirizzo_o_scala_azzera_lo_storico(backend):
    key = add(backend, slave="1", address="10", label="Mandata")
    with backend._monitor_lock:
        backend._monitor_history[key].append(("10:00:00", "5", 5))
    resets = []
    backend.monitorHistoryReset.connect(resets.append)
    backend.editMonitorRow(key)
    backend.setMonitorField("address", "11")
    backend.addMonitorRow()
    assert resets == [key] and len(backend._monitor_history[key]) == 0
    assert backend._monitor_specs[key][2] == 11 and backend.monitorRows.get(0)["addressText"] == "HR 11"
    with backend._monitor_lock:
        backend._monitor_history[key].append(("10:00:00", "5", 5))
    backend.editMonitorRow(key)
    backend.setMonitorField("scale", "2")
    backend.addMonitorRow()
    assert resets == [key, key] and len(backend._monitor_history[key]) == 0


def test_modifica_non_crea_doppioni_ne_piu_slave(backend):
    a = add(backend, slave="1", address="10")
    add(backend, slave="1", address="11")
    backend.editMonitorRow(a)
    backend.setMonitorField("address", "11")
    backend.addMonitorRow()
    assert "già nell'elenco" in backend.monitorError and backend.monitorEditing == a
    backend.setMonitorField("address", "12")
    backend.setMonitorField("slave", "1-3")
    backend.addMonitorRow()
    assert "un solo slave" in backend.monitorError
    backend.cancelMonitorEdit()
    assert backend.monitorEditing == "" and backend.monitorRows.count == 2
    assert backend._monitor_specs[a][2] == 10


def test_finestra_modifica_dal_menu(ui, tmp_path):
    from PySide6.QtCore import Qt
    from tests.finestra import click, go, named, own_errors, shot, texts, until
    b = ui.backend
    go(ui, 3)
    add(b, slave="2", address="5", label="Ritorno", scale="0.1", unit="°C")
    assert until(lambda: texts(ui, "Ritorno", "QQuickListView"))
    click(ui, texts(ui, "Ritorno", "QQuickListView")[0], Qt.RightButton)
    assert until(lambda: texts(ui, "Modifica…"))
    click(ui, texts(ui, "Modifica…")[0])
    assert until(lambda: b.monitorEditing != "")
    confirm = named(ui, "monitorAddConfirm")
    assert confirm.property("text") == "Salva modifiche"
    # la conversione e' chiusa ma il riepilogo la dice
    summary = named(ui, "monitorConversionSummary")
    assert "×0.1" in summary.property("text") and "°C" in summary.property("text")
    shot(ui, tmp_path / "p5_modifica.png")
    b.setMonitorField("label", "Ritorno impianto")
    click(ui, confirm)
    assert until(lambda: b.monitorEditing == "" and b.monitorRows.get(0)["name"] == "Ritorno impianto")
    assert until(lambda: not named(ui, "monitorAddRow").property("opened"))
    assert not own_errors(ui), own_errors(ui)
