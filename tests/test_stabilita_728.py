"""7.25.2. Prove di regressione del Monitor, dei documenti e degli orari BACnet."""
import json
import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.modbus import uint64_to_registers
from tests.finestra import click, go, items, key, named, spin, texts, until
from tests.test_backend_e2e import app, backend, messages
from tests.test_bacnet_albero_unita import ui
from tests.test_documenti_non_salvati import add_row, monitor_file, valid_rows
from tests.test_valori_non_finiti import fields


def test_importazione_con_doppione_preserva_il_lavoro(backend, tmp_path):
    add_row(backend)
    rows = valid_rows(1000)
    backend.loadMonitorConfig(monitor_file(tmp_path, rows + [rows[0]]))
    assert backend.monitorRows.count == 1000
    assert "1 riga già presente saltata" in messages(backend, "warning")[-1]
    assert backend.monitorDirty


def test_soglia_uint64_esatta_anche_dopo_riapertura(backend, tmp_path):
    massimo = 2 ** 64 - 2
    fields(backend, type="UINT64", high=str(massimo))
    backend.addMonitorRow()
    path = str(tmp_path / "limiti.json")
    backend.saveMonitorConfig(path)
    backend.loadMonitorConfig(path)
    row = backend.monitorRows.get(0)["key"]
    conf = backend._monitor_conf[row]
    assert conf["high"] == massimo
    for value, expected in [(massimo, "ok"), (massimo + 1, "alarm")]:
        backend._apply_monitor_sample(row, uint64_to_registers(value), conf)
        assert backend.monitorRows.get(0)["state"] == expected
    assert str(massimo) in messages(backend, "warning")[-1]


def test_superamento_di_una_unita_su_contatore(backend):
    fields(backend, type="UINT64", high="10000000000")
    backend.addMonitorRow()
    key = backend.monitorRows.get(0)["key"]
    backend._apply_monitor_sample(key, uint64_to_registers(10000000001), backend._monitor_conf[key])
    row = backend.monitorRows.get(0)
    assert row["fullText"] == "10000000001"
    assert row["state"] == "alarm", (row["fullText"], row["state"])


def test_rinomina_conserva_scala_soglia_e_campioni(backend):
    fields(backend, scale="0.123456789", high="23.456789")
    backend.addMonitorRow()
    key = backend.monitorRows.get(0)["key"]
    backend._apply_monitor_sample(key, [10], backend._monitor_conf[key])
    assert len(backend._monitor_history[key]) == 1
    backend.editMonitorRow(key)
    backend.setMonitorField("label", "Nuovo nome")
    backend.addMonitorRow()
    conf = backend._monitor_conf[key]
    assert (conf["scale"], conf["high"], len(backend._monitor_history[key])) == (0.123456789, 23.456789, 1)


def test_soglie_invertite_rifiutate_anche_da_file(backend, tmp_path):
    add_row(backend)
    row = dict(valid_rows(1)[0], low=30, high=20, label="Soglie invertite")
    backend.loadMonitorConfig(monitor_file(tmp_path, [row]))
    assert backend.monitorRows.get(0)["name"] == "Da conservare"


def test_nessuna_scrittura_di_dati_precedenti_durante_il_caricamento(backend, monkeypatch):
    b = backend.bacnet
    coda, richieste = [], []
    monkeypatch.setattr(b, "_thread", coda.append)
    monkeypatch.setattr(b, "_state", "running")
    monkeypatch.setattr(b, "_device", 1)
    monkeypatch.setattr(b.engine, "schedule_read", lambda i, k: {
        "weekly": [[{"time": "07:00", "value": "1"}]] + [[] for _ in range(6)],
        "kind": "unsigned", "default": "2", "kindText": "unsigned", "present": "1"
    })
    monkeypatch.setattr(b.engine, "schedule_write_weekly",
                        lambda i, k, days, kind: richieste.append((k, days[0])))
    b.openSchedule("schedule,1")
    coda.pop(0)()
    assert b.scheduleData["key"] == "schedule,1"
    bozza = [[dict(fascia) for fascia in giorno] for giorno in b.scheduleData["weekly"]]
    bozza[0][0]["time"] = "08:00"
    b.openSchedule("schedule,2")
    assert b.scheduleLoading and b.scheduleKey == "schedule,2"
    b.saveWeekly(bozza)
    # La seconda lettura è ancora in coda, eseguiamo solo l'eventuale salvataggio.
    if len(coda) > 1:
        coda.pop(1)()
    assert not richieste, richieste


@pytest.mark.parametrize("secondo", ["obj:1001:schedule,2", "obj:1002:schedule,1"])
def test_scrittura_dopo_cambio_orario_in_demo(ui, monkeypatch, secondo):
    """Due orari virtuali sullo stesso regolatore o su due diversi.
    La prova ritarda la seconda lettura e intercetta le scritture in memoria.
    """
    b = ui.backend.bacnet
    richieste = []
    attesa = threading.Event()
    avviata = threading.Event()
    leggi = b.engine.schedule_read

    def leggi_con_ritardo(i, k):
        if i == 1002 or k == "schedule,2":
            avviata.set()
            attesa.wait(8)
        return leggi(i, "schedule,1")

    monkeypatch.setattr(b.engine, "schedule_read", leggi_con_ritardo)
    monkeypatch.setattr(b.engine, "schedule_write_weekly",
                        lambda i, k, days, kind: richieste.append((i, k, days[0])))
    go(ui, ui.win.property("pageBacnetExplore"))
    for i in [1002, 1001]:
        b.selectNode(f"dev:{i}")
        assert until(lambda: not b.objectsLoading and b.objects.count > 0)

    # La Demo ha un solo orario per regolatore. Aggiungiamo un secondo oggetto fittizio.
    riga = b._cache_row(1001, "schedule,1")
    b._object_cache[1001].append(dict(riga, key="schedule,2", name="Secondo orario", short="SCH 2"))
    b._render_explorer()

    def pulsanti(testo):
        return items(ui, lambda n: n.isVisible() and n.inherits("QQuickAbstractButton")
                     and n.property("text") == testo)

    b.selectNode("obj:1001:schedule,1")
    assert until(lambda: not b.scheduleLoading and b.scheduleData.get("weekly") and pulsanti("Su tutti"))
    spin(0.3)
    click(ui, pulsanti("Su tutti")[0])
    assert pulsanti("Scrivi la settimana")[0].isEnabled()
    try:
        b.selectNode(secondo)
        assert until(lambda: avviata.is_set() and b.scheduleLoading)
        spin(0.2)
        buttons = pulsanti("Scrivi la settimana")
        if buttons and buttons[0].isEnabled():
            click(ui, buttons[0])
            until(lambda: richieste, timeout=1)
        assert not richieste, richieste
    finally:
        attesa.set()
        until(lambda: not b.scheduleLoading)
        spin(0.2)


@pytest.mark.parametrize("documento", ["monitor", "mappa"])
def test_salvataggio_interrotto_conserva_file_precedente(backend, tmp_path, monkeypatch, documento):
    file = tmp_path / "prova.json"
    if documento == "monitor":
        add_row(backend)
        salva = backend.saveMonitorConfig
    else:
        backend._last_values = [1, 2]
        backend._last_spec = {"regtype": "Holding Registers", "address": 0, "count": 2, "slave": 1}
        backend.setDecodeField("address", "0")
        backend.setDecodeField("label", "Temperatura")
        backend.addDecodeEntry()
        salva = backend.saveDecodeProfile

    salva(str(file))
    prima = file.read_bytes()
    assert json.loads(prima)

    def interrompi(dati, stream, **opzioni):
        stream.write("{")
        raise OSError("Errore di scrittura simulato")

    with monkeypatch.context() as m:
        m.setattr(json, "dump", interrompi)
        salva(str(file))
    assert any("Errore di scrittura simulato" in m for m in messages(backend, "error"))
    assert file.read_bytes() == prima, (len(prima), file.stat().st_size)
    assert not list(tmp_path.glob(".scanner-*.tmp"))


def test_pulsante_fuori_soglia_e_rientro(ui):
    b = ui.backend
    go(ui, 3)
    for i in range(3):
        fields(b, address=str(i), high="100")
        b.addMonitorRow()
    b._monitor_running = True
    b.monitorChanged.emit()
    for i, value in enumerate([99, 101, 102]):
        row = b.monitorRows.get(i)["key"]
        b._apply_monitor_sample(row, [value], b._monitor_conf[row])
    assert b.monitorAlertCount == 2
    table = named(ui, "monitorTable")
    table.setProperty("currentRow", 0)
    for dest in [1, 2, 1]:
        click(ui, named(ui, "monitorNextAlert"))
        assert table.property("currentRow") == dest
    b._apply_monitor_error(row, "offline")
    assert b.monitorAlertCount == 1
    b.stopMonitor()
    assert b.monitorAlertCount == 0


def test_conferma_prima_di_lasciare_la_bozza(ui):
    from PySide6.QtCore import Qt
    b = ui.backend.bacnet
    go(ui, ui.win.property("pageBacnetExplore"))
    b.selectNode("dev:1001")
    assert until(lambda: not b.objectsLoading and b.objects.count)
    schedule = "obj:1001:schedule,1"
    b.selectNode(schedule)
    assert until(lambda: b.scheduleReady and texts(ui, "Su tutti"))
    spin(0.35)
    click(ui, texts(ui, "Su tutti")[0])
    tree = named(ui, "explorerTree")
    tree.forceActiveFocus()
    key(ui, Qt.Key_Up)
    assert until(lambda: texts(ui, "Scarta modifiche"))
    key(ui, Qt.Key_Escape)
    assert b.selectedNode == schedule
    assert texts(ui, "Scrivi la settimana")[0].parentItem().isEnabled()
    click(ui, texts(ui, "Proprietà")[0])
    assert until(lambda: texts(ui, "Scarta modifiche"))
    click(ui, named(ui, "confirmButton"))
    assert until(lambda: not texts(ui, "Su tutti"))
    assert not ui.errors


def test_rinomina_offline_non_ripristina_valore_precedente(backend):
    fields(backend, high="80")
    backend.addMonitorRow()
    row = backend.monitorRows.get(0)["key"]
    backend._apply_monitor_sample(row, [90], backend._monitor_conf[row])
    backend._apply_monitor_error(row, "offline")
    backend.editMonitorRow(row)
    backend.setMonitorField("label", "Sonda")
    backend.addMonitorRow()
    item = backend.monitorRows.get(0)
    assert (item["state"], item["valueText"], item["errorDetail"]) == ("offline", "—", "Nessuna risposta")
    assert len(backend._monitor_history[row]) == 1
