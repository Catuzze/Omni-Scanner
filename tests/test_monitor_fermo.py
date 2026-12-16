"""7.18.2 (BS-05 del controllo della 7.18.1): fermato il Monitor, righe e grafici tengono
l'ultimo campione, e prima sembrava una misura di adesso (stato "ok", valore in evidenza,
grafico rosso "sopra max"). Ora la pagina dice "Monitor fermo" con l'ora e l'eta' dell'ultimo
campione, ogni riga ha l'ora del suo campione, i valori sono in grigio e la soglia superata e'
detta al passato ("era sopra max"). Nessun campione arriva dopo Ferma; Avvia torna ai valori
nuovi.

Il caso del controllo: holding 10 = 1234, scala 0.1, offset -3, soglia massima 120 -> 120.4.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.modbus import ModbusServerEngine  # noqa: E402
from tests.test_backend_e2e import app, free_port, messages, wait_for  # noqa: E402,F401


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


def setup(b, port):
    b.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port), "timeout": "1", "demo": False})
    assert wait_for(lambda: b.connected)
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"), ("address", "10"),
                       ("type", "UINT16"), ("scale", "0.1"), ("offset", "-3"), ("high", "120"),
                       ("label", "Mandata"), ("unit", "°C"), ("interval", "150")):
        b.setMonitorField(key, value)
    b.addMonitorRow()
    assert b.monitorRows.count == 1


def test_fermo_dice_ora_ed_eta(server, ui, tmp_path):
    from tests.finestra import go, items, named, own_errors, shot, spin, until
    srv, port = server
    b = ui.backend
    go(ui, 3)
    setup(b, port)
    b.startMonitor()
    assert until(lambda: b.monitorRows.get(0)["valueText"] == "120.4")
    row = b.monitorRows.get(0)
    assert row["state"] == "alarm" and row["sampleAt"]
    assert b.monitorStaleText == ""
    b.stopMonitor()
    key = row["key"]
    samples = len(b._monitor_history[key])
    assert "Monitor fermo" in b.monitorStaleText and b._monitor_history[key][-1][0] in b.monitorStaleText
    assert named(ui, "monitorStale").isVisible()
    # il grafico: "fermo alle ..." e la soglia al passato
    limits = named(ui, "chartLimits")
    assert limits.property("text").startswith("fermo alle ")
    assert until(lambda: any(n.property("text") == "era sopra max" for n in items(ui, lambda n: n.inherits("QQuickText")
                                                                                     and n.isVisible())))
    shot(ui, tmp_path / "bs05_fermo.png")
    # nessun campione nuovo da fermo, anche se il valore cambia sul dispositivo
    srv.write_holding(10, [1000])
    spin(0.8)
    assert len(b._monitor_history[key]) == samples and b.monitorRows.get(0)["valueText"] == "120.4"
    # l'eta' cresce da sola (il testo si aggiorna)
    assert until(lambda: "secondi fa" in b.monitorStaleText or "1 secondo fa" in b.monitorStaleText, 3)
    # Avvia: valori nuovi, niente piu' avviso
    b.startMonitor()
    assert until(lambda: b.monitorRows.get(0)["valueText"] == "97")
    assert b.monitorStaleText == ""
    assert until(lambda: not [n for n in items(ui, lambda n: n.objectName() == "monitorStale") if n.isVisible()])
    b.stopMonitor()
    assert not own_errors(ui), own_errors(ui)


def test_elenco_aperto_non_sembra_letto(server, tmp_path, app):
    """Un elenco appena aperto non ha campioni: nessun avviso "fermo", nessuna ora."""
    from PySide6.QtCore import QUrl
    from frontend.backend import Backend
    srv, port = server
    b = Backend()
    try:
        setup(b, port)
        b.saveMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "e.json")))
        b.clearMonitorRows()
        b.loadMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "e.json")))
        assert b.monitorRows.get(0)["sampleAt"] == "" and b.monitorRows.get(0)["valueText"] == "—"
        b._refresh_monitor_stale()
        assert b.monitorStaleText == ""
    finally:
        b.shutdown()
