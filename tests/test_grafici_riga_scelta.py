"""Ricontrollo della 7.18.2, RI-03 e RI-04: i grafici "Riga scelta" seguono la riga.

RI-03 (Monitor Modbus): con la riga scelta prima di Avvia, la tabella passava da 100 a 200 e la
curva anche, ma sopra il grafico restavano "—", "grezzo —" e "nessun campione"; dopo Ferma il
grafico restava a colori; rinominando la riga il titolo restava il vecchio. La pagina copiava la
riga (get) solo quando cambiavano numero di righe o scelta: ora la rilegge a ogni cambio del
modello. Server Modbus vero (holding 10), finestra vera.

RI-04 (Monitor COV BACnet): vedi test_cov_riprendi_dal_menu_sulla_riga_scelta.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.modbus import ModbusServerEngine  # noqa: E402
from tests.test_backend_e2e import app, free_port, wait_for  # noqa: E402,F401


@pytest.fixture
def server():
    srv = ModbusServerEngine(device_id=1)
    port = free_port()
    srv.start_tcp("127.0.0.1", port)
    srv.write_holding(10, [1234])
    yield srv, port
    srv.shutdown()


@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    yield ctx
    close_window(ctx)


def chart(ui):
    from tests.finestra import named
    return named(ui, "monitorSelectedLiveChart")


def detail(ui):
    from tests.finestra import named
    return named(ui, "monitorSelectedDetail").property("text")


def inside(ui, parent_name, object_name):
    from tests.finestra import items
    out = []
    for node in items(ui, lambda n: n.objectName() == object_name and n.isVisible()):
        up = node
        while up is not None and up.objectName() != parent_name:
            up = up.parentItem()
        if up is not None:
            out.append(node)
    return out


def test_riga_scelta_segue_valore_nome_e_fermo(server, ui, tmp_path):
    from tests.finestra import go, own_errors, shot, spin, until
    srv, port = server
    b = ui.backend
    go(ui, 3)
    b.setMonitorChartMode("Riga scelta")
    b.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port), "timeout": "1", "demo": False})
    assert wait_for(lambda: b.connected)
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"), ("address", "10"),
                       ("type", "UINT16"), ("scale", "0.1"), ("offset", "-3"), ("high", "120"),
                       ("label", "Mandata"), ("unit", "°C"), ("interval", "150")):
        b.setMonitorField(key, value)
    b.addMonitorRow()
    assert until(lambda: chart(ui) is not None and chart(ui).isVisible())
    assert "nessun campione" in detail(ui)            # prima di Avvia: vero
    b.startMonitor()
    assert until(lambda: b.monitorRows.get(0)["valueText"] == "120.4")
    # il pannello segue la riga senza cambiare modo o riga
    assert until(lambda: chart(ui).property("valueText") == "120.4")
    assert chart(ui).property("rowState") == "alarm"
    assert until(lambda: "grezzo 1234" in detail(ui) and "ultimo campione" in detail(ui)), detail(ui)
    shot(ui, tmp_path / "ri03_vivo.png")
    srv.write_holding(10, [1000])                      # 100 -> 200 del ricontrollo, qui 120.4 -> 97
    assert until(lambda: chart(ui).property("valueText") == "97")
    assert chart(ui).property("rowState") == "ok"
    assert until(lambda: "grezzo 1000" in detail(ui))
    sample_at = b.monitorRows.get(0)["sampleAt"]
    assert sample_at and sample_at in detail(ui)
    # Ferma: il grafico scelto e' storico come la tabella ("fermo alle ...", grigio)
    b.stopMonitor()
    assert until(lambda: chart(ui).property("staleAt") == b.monitorRows.get(0)["sampleAt"])
    limits = inside(ui, "monitorSelectedLiveChart", "chartLimits")
    assert limits and limits[0].property("text").startswith("fermo alle ")
    assert chart(ui).property("lineColor") == ui.theme.c["textMuted"]
    shot(ui, tmp_path / "ri03_fermo.png")
    # rinomina (Modifica): titolo e dettaglio nuovi, storico tenuto
    key = b.monitorRows.get(0)["key"]
    samples = len(b._monitor_history[key])
    b.editMonitorRow(key)
    b.setMonitorField("label", "Mandata caldaia 1 - circuito pavimento piano terra lato nord")
    b.addMonitorRow()
    assert until(lambda: "Mandata caldaia 1" in chart(ui).property("title"))
    assert "lato nord" in detail(ui)                   # il nome intero si legge nel dettaglio
    assert len(b._monitor_history[key]) == samples
    # Avvia di nuovo: torna vivo, colore della riga
    b.startMonitor()
    assert until(lambda: chart(ui).property("staleAt") == "")
    b.stopMonitor()
    spin(0.2)
    assert not own_errors(ui), own_errors(ui)


def test_riga_scelta_cambio_di_riga_e_conversione(server, ui):
    """Cambio di riga scelta e cambio di scala (storico azzerato): curva e dati della riga nuova."""
    from tests.finestra import go, named, until
    srv, port = server
    srv.write_holding(11, [50])
    b = ui.backend
    go(ui, 3)
    b.setMonitorChartMode("Riga scelta")
    b.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port), "timeout": "1", "demo": False})
    assert wait_for(lambda: b.connected)
    for address, label in (("10", "Prima"), ("11", "Seconda")):
        for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"),
                           ("address", address), ("type", "UINT16"), ("scale", "1"), ("offset", "0"), ("high", ""),
                           ("label", label), ("unit", ""), ("interval", "150")):
            b.setMonitorField(key, value)
        b.addMonitorRow()
    b.startMonitor()
    assert until(lambda: chart(ui).property("valueText") == "1234")
    table = named(ui, "monitorTable")
    table.setProperty("currentRow", 1)
    assert until(lambda: chart(ui).property("title").endswith("Seconda") and chart(ui).property("valueText") == "50")
    assert until(lambda: chart(ui).property("pointCount") >= 1)
    # cambio di scala: lo storico riparte, il valore e' quello convertito
    key = b.monitorRows.get(1)["key"]
    b.editMonitorRow(key)
    b.setMonitorField("scale", "2")
    b.addMonitorRow()
    assert until(lambda: chart(ui).property("valueText") == "100")
    b.stopMonitor()


def test_cov_riprendi_dal_menu_sulla_riga_scelta(ui, tmp_path):
    """RI-04: Ferma/Avvia BACnet, cerca i dispositivi, stessa riga scelta, Riprendi dal menu:
    il grafico mostra subito lo storico (prima "nessun valore" finche' non si cambiava modo);
    da fermo il grafico e' grigio e dice "fermo"."""
    from core.bacnet_sim import DEMO_ALL
    from tests.finestra import go, items, own_errors, shot, spin, until
    b = ui.backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.setField("covPoll", "1")
    b.start()
    assert until(lambda: b.running)
    b.discover()
    assert until(lambda: not b.discovering and b.devices.count == len(DEMO_ALL), 15)
    b.openDevice(1001)
    assert until(lambda: not b.objectsLoading and b.objects.count > 0)
    b.watchMany(["analog-value,1"])
    go(ui, ui.win.property("pageBacnetCov"))

    def chart():
        found = [n for n in items(ui, lambda n: n.objectName() == "covChart") if n.isVisible()]
        return found[0] if found else None

    assert until(lambda: b.cov.get(0)["count"] >= 1, 10)
    assert until(lambda: chart() is not None and len(chart().property("points")) >= 1, 10)
    assert not chart().property("stale")
    history = len(b.covHistory(b.cov.get(0)["covKey"]))
    b.stop()
    assert until(lambda: b.state == "stopped")
    # fermo: titolo e colore lo dicono, a selezione invariata
    assert until(lambda: chart() is not None and chart().property("stale"))
    assert "fermo" in chart().property("title")
    assert chart().property("lineColor") == ui.theme.c["textMuted"]
    b.start()
    assert until(lambda: b.running)
    b.discover()
    assert until(lambda: not b.discovering and b.devices.count == len(DEMO_ALL), 15)
    old_key = b.cov.get(0)["covKey"]
    b.resumeCov(0)                                    # Riprendi dal menu della riga
    assert b.cov.count == 1 and b.cov.get(0)["covKey"] != old_key
    # subito, senza cambiare modo: lo storico c'e' nel grafico e la serie non e' piu' ferma
    assert until(lambda: chart() is not None and len(chart().property("points")) >= history, 3)
    assert not chart().property("stale")
    assert until(lambda: b.cov.get(0)["count"] >= 2, 10)
    assert until(lambda: len(chart().property("points")) > history, 10)
    shot(ui, tmp_path / "ri04_ripreso.png")
    # Ferma resta una scelta: niente riparte da solo
    b.stop()
    assert until(lambda: b.state == "stopped")
    spin(1.5)
    assert b.covActive == 0 and b.covStopped == 1
    assert not own_errors(ui), own_errors(ui)


def test_cov_un_valore_nuovo_non_ricrea_il_grafico(ui):
    """Revisione 7.18.4: il Repeater dei grafici COV aveva per modello le copie delle righe, rifatte
    a ogni valore arrivato, e ogni valore distruggeva e ricreava tutti i grafici (sfarfallio,
    scorrimento in cima). Ora il grafico resta lo stesso oggetto e i punti crescono."""
    from shiboken6 import Shiboken
    from core.bacnet_sim import DEMO_ALL
    from tests.finestra import go, items, own_errors, until
    b = ui.backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.setField("covPoll", "1")
    b.start()
    assert until(lambda: b.running)
    b.discover()
    assert until(lambda: not b.discovering and b.devices.count == len(DEMO_ALL), 15)
    b.openDevice(1001)
    assert until(lambda: not b.objectsLoading and b.objects.count > 0)
    b.watchMany(["analog-input,1"])          # la temperatura si muove
    go(ui, ui.win.property("pageBacnetCov"))

    def chart():
        found = [n for n in items(ui, lambda n: n.objectName() == "covChart") if n.isVisible()]
        return found[0] if found else None

    assert until(lambda: chart() is not None and len(chart().property("points")) >= 1, 10)
    first = Shiboken.getCppPointer(chart())[0]
    count = b.cov.get(0)["count"]
    assert until(lambda: b.cov.get(0)["count"] > count, 20)          # un valore nuovo (dataChanged)
    assert until(lambda: len(chart().property("points")) > 1, 10)
    assert Shiboken.getCppPointer(chart())[0] == first
    b.stop()
    assert until(lambda: b.state == "stopped")
    assert not own_errors(ui), own_errors(ui)
