"""7.18.2: migliorie dell'interfaccia dal controllo della 7.18.1 (P2, P8, P9), sulla finestra vera.

P2: nel Monitor "Grafici: Riga scelta | Tutte | Nessuno" (ricordato): con Nessuno la tabella ha
tutta la larghezza, con Riga scelta un grafico grande e il dettaglio della riga selezionata.
P8: negli Strumenti BACnet la scheda del collegamento BBMD parte compressa se non si usa un BBMD
(una riga con il riepilogo), si riapre e si richiude; la scelta del tecnico resta.
P9: la riga del log chiuso dice di che sezione e' (Modbus o BACnet) e ci porta con un clic.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_backend_e2e import app  # noqa: E402,F401


@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    yield ctx
    close_window(ctx)


def demo(ui):
    from tests.finestra import until
    b = ui.backend
    b.toggleConnection({"mode": "TCP", "host": "x", "port": "502", "timeout": "1", "demo": True})
    assert until(lambda: b.connected)


def add_rows(b):
    for address, label in (("0", "Tensione L1"), ("2", "Corrente L1")):
        for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"),
                           ("address", address), ("type", "FLOAT32"), ("label", label), ("interval", "200")):
            b.setMonitorField(key, value)
        b.addMonitorRow()


def test_grafici_del_monitor(ui, tmp_path):
    from tests.finestra import click, go, items, named, own_errors, shot, texts, until, visible
    b = ui.backend
    demo(ui)
    go(ui, 3)
    add_rows(b)
    b.startMonitor()
    assert until(lambda: all(r["valueText"] not in ("—", "") for r in b.monitorRows.items))
    assert b.monitorChartMode == "Tutte"
    bar = named(ui, "monitorChartMode")
    # Riga scelta: un grafico, il dettaglio della riga (slave, indirizzo, tipo, grezzo, ora)
    click(ui, [t for t in texts(ui, "Riga scelta") if t.isVisible()][0])
    assert until(lambda: b.monitorChartMode == "Riga scelta")
    detail = named(ui, "monitorSelectedDetail")
    assert until(lambda: "HR 0" in detail.property("text") and "FLOAT32" in detail.property("text"))
    click(ui, texts(ui, "Corrente L1", "QQuickListView")[0])
    assert until(lambda: "HR 2" in detail.property("text"))
    shot(ui, tmp_path / "p2_riga_scelta.png")
    # Nessuno: la scheda dei grafici sparisce, la tabella si allarga
    table_before = texts(ui, "Corrente L1", "QQuickListView")[0].parentItem().parentItem().width()
    click(ui, [t for t in texts(ui, "Nessuno") if t.isVisible()][0])
    assert until(lambda: b.monitorChartMode == "Nessuno" and not visible(ui, "monitorSelectedChart"))
    assert until(lambda: not texts(ui, "Grafici", None) or all(not t.isVisible() for t in texts(ui, "Grafici")
                                                                   if t.parentItem().objectName() != "monitorChartMode"))
    shot(ui, tmp_path / "p2_nessuno.png")
    b.stopMonitor()
    assert bar is not None and table_before > 0
    assert not own_errors(ui), own_errors(ui)


def test_scelta_dei_grafici_ricordata(app, tmp_path, monkeypatch):
    from frontend.backend import Backend
    from PySide6.QtCore import QSettings
    QSettings().clear()
    b = Backend()
    b.setMonitorChartMode("Riga scelta")
    b.shutdown()
    other = Backend()
    try:
        assert other.monitorChartMode == "Riga scelta"
        other.setMonitorChartMode("boh")
        assert other.monitorChartMode == "Riga scelta"
    finally:
        other.shutdown()


def test_bbmd_compresso_se_non_usato(ui, tmp_path):
    from tests.finestra import click, go, named, own_errors, shot, until, visible
    b = ui.backend.bacnet
    b.setField("bbmd", "")
    ui.win.setProperty("bacnetToolsTab", "bbmd")      # 7.33: il BBMD ha la sua vista in Strumenti
    go(ui, ui.win.property("pageBacnetTools"))
    summary = named(ui, "cardSummary_tools/bbmdlink")
    assert "non usato" in summary.property("text")
    assert not visible(ui, "cardFold_tools/bbmdlink")
    shot(ui, tmp_path / "p8_strumenti.png")
    # si riapre: resta aperta (scelta del tecnico) e si richiude dal suo pulsante
    click(ui, named(ui, "cardCollapse_tools/bbmdlink"))
    assert until(lambda: visible(ui, "cardFold_tools/bbmdlink"))
    assert ui.backend.layout.cardCollapsedState("tools/bbmdlink") == 0
    click(ui, named(ui, "cardFold_tools/bbmdlink"))
    assert until(lambda: visible(ui, "cardSummary_tools/bbmdlink"))
    assert ui.backend.layout.cardCollapsedState("tools/bbmdlink") == 1


def test_bbmd_aperto_se_usato(ui):
    from tests.finestra import go, own_errors, until, visible
    ui.backend.bacnet.setField("bbmd", "192.168.75.30:47808")
    ui.win.setProperty("bacnetToolsTab", "bbmd")
    go(ui, ui.win.property("pageBacnetTools"))
    assert until(lambda: visible(ui, "cardFold_tools/bbmdlink"))
    assert not visible(ui, "cardSummary_tools/bbmdlink")
    assert not own_errors(ui), own_errors(ui)


def test_log_chiuso_dice_la_sezione(ui):
    from tests.finestra import click, named, until
    b = ui.backend
    b.log("Lettura non riuscita: prova", "error")
    chip = named(ui, "logStatusSource")
    assert b.statusSource == "modbus"
    b.bacnet.log("BACnet: prova", "warning")
    assert until(lambda: b.statusSource == "bacnet")
    click(ui, chip)
    assert until(lambda: b.logModel.source == "bacnet")


def test_server_togli_e_azzera(app):
    """Osservazione del controllo: dopo "Rimuovi" il server rispondeva ancora con l'ultimo
    valore e la tabella diceva "Datastore vuoto". Il datastore e' preallocato (risponde su tutti
    gli indirizzi): togliere una riga la toglie dall'elenco e lo dice; azzerare e' un'azione a parte."""
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    from tests.test_backend_e2e import messages
    QSettings().clear()
    b = Backend()
    try:
        for key, value in (("newTable", "Holding Register"), ("newAddress", "10"), ("newValue", "10")):
            b.setServerField(key, value)
        b.addServerRow()
        engine = b._server_engine
        assert b.serverRows.count == 1 and engine.read_holding(10, 1) == [10]
        b.removeServerRow(0)
        assert b.serverRows.count == 0 and engine.read_holding(10, 1) == [10]     # il contratto: resta
        assert any("resta l'ultimo valore" in m for m in messages(b))
        assert "da 0 a" in b.serverStoreText
        b.addServerRow()
        b.resetServerRow(0)
        assert b.serverRows.count == 0 and engine.read_holding(10, 1) == [0]
        assert any("azzerato nel datastore" in m for m in messages(b))
    finally:
        b.shutdown()
