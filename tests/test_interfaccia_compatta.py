"""Verifiche sulla finestra Qt con dati locali e dispositivi simulati."""
import pytest
from PySide6.QtCore import Qt

from tests import finestra as ui
from tests.test_backend_e2e import app, demo_read  # noqa: F401
from tests.test_valori_non_finiti import fields


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    ctx = ui.open_window(tmp_path, monkeypatch, 1440, 940)
    ctx.backend.i18n.attach(ctx.engine)
    try:
        yield ctx
        assert not ui.own_errors(ctx), ui.own_errors(ctx)
    finally:
        ctx.backend.i18n.setLanguage("it")
        ui.close_window(ctx)


def test_byte_selezione_e_ordini(window):
    b = window.backend
    ui.go(window, 2)
    demo_read(b, "0-based", "0")
    b._reader_result(b._last_spec, [0, 0x4142, 0x4344, 0x4546, 0x4748], 1)
    b.selectRow(1)
    assert b.byteWords == [{"address": "HR 1", "hex": "4142"}, {"address": "HR 2", "hex": "4344"}]
    button = ui.named(window, "byteOrder_CDAB")
    ui.click(window, button)
    assert b.readerFields["order"] == "CDAB"
    assert button == ui.named(window, "byteOrder_CDAB")
    for kind in ("UINT32", "UINT64"):
        b.setReaderField("kind", kind)
        for option in b.orderPreview:
            assert int(option["value"]) == int.from_bytes(option["sequence"].encode("ascii"), "big")
    b.setReaderField("addrStyle", "PLC")
    assert [w["address"] for w in b.byteWords] == ["40002", "40003", "40004", "40005"]
    b.selectRow(2)
    assert not b.byteWords and not ui.visible(window, "bytePreview")
    b.setReaderField("kind", "Raw")
    assert not b.byteWords


def _monitor_acceso(b):
    """Stato deterministico: il Monitor risulta attivo (senza il lavoro di lettura) e i dati non sono fermi."""
    b._monitor_running = True
    b._monitor_generation += 1
    b.monitorChanged.emit()
    b._refresh_monitor_stale()


def _monitor_spento(b):
    """Ripristino: Monitor fermo, nessun avviso rimasto in piedi."""
    b._monitor_running = False
    b._monitor_generation += 1
    b._monitor_alerts.clear()
    b.monitorAlertsChanged.emit()
    b.monitorChanged.emit()
    b._refresh_monitor_stale()


def _otto_pompe(b):
    for i in range(8):
        fields(b, label=f"Pompa {i}", address=str(i), high="60")
        b.addMonitorRow()
    return b.monitorRows.get(0)["key"]


def test_monitor_otto_grafici_e_storico(window):
    b = window.backend
    ui.go(window, 3)
    key = _otto_pompe(b)
    _monitor_acceso(b)          # l'allarme si vede solo con dati attivi (LiveChart.inAlarm)
    try:
        for value in range(65):
            b._apply_monitor_sample(key, [value], b._monitor_conf[key])
        assert ui.until(lambda: len(ui.visible(window, "monitorCompactChart")) == 8)
        charts = sorted(ui.visible(window, "monitorCompactChart"), key=lambda item: item.y())
        assert charts[-1].y() + charts[-1].height() <= charts[0].parentItem().parentItem().height()
        assert ui.until(lambda: charts[0].property("pointCount") == 60)
        assert not charts[0].property("staleAt")
        assert ui.until(lambda: charts[0].property("inAlarm"))
        assert len(b.monitorSeries(key)) == 65
        b.setMonitorChartMode("Riga scelta")
        detail = ui.named(window, "monitorSelectedLiveChart")
        assert not detail.property("compact")
        assert ui.until(lambda: detail.property("pointCount") == 65)
    finally:
        _monitor_spento(b)


def test_monitor_fermo_non_mostra_allarme_sui_grafici(window):
    """Con il Monitor fermo i valori sono dell'ultimo campione: il grafico non dice "in allarme"."""
    b = window.backend
    ui.go(window, 3)
    key = _otto_pompe(b)
    assert not b.monitorRunning
    for value in range(65):
        b._apply_monitor_sample(key, [value], b._monitor_conf[key])
    b._refresh_monitor_stale()
    assert ui.until(lambda: len(ui.visible(window, "monitorCompactChart")) == 8)
    charts = sorted(ui.visible(window, "monitorCompactChart"), key=lambda item: item.y())
    assert ui.until(lambda: bool(charts[0].property("staleAt")))
    assert charts[0].property("rowState") == "alarm"
    assert not charts[0].property("inAlarm")


def test_riepilogo_rete_e_stati_distinti(window):
    ui.go(window, 15)
    net = window.backend.network
    assert net.portCount("80,443,80") == 2 and net.portCount("abc") == 0
    assert ui.named(window, "scanSummary").property("portCount") == 5
    net._total, net._busy = 1, True
    net.changed.emit()
    assert not ui.visible(window, "scanSummary")
    assert ui.texts(window, "Scansione in corso")
    net._done, net._busy = 1, False
    net.changed.emit()
    assert ui.texts(window, "Nessun dispositivo")
    net._all_rows["192.0.2.10"] = {}
    net.changed.emit()
    assert ui.texts(window, "Nessun risultato per il filtro")


def test_palette_ricerca_e_invio_sul_risultato(window):
    ui.go(window, 2)
    ui.key(window, Qt.Key_K, Qt.ControlModifier)
    search = ui.named(window, "commandSearch")
    assert ui.until(lambda: search.hasActiveFocus())
    search.setProperty("text", "Ctrl++")
    assert ui.until(lambda: ui.texts(window, "+"))
    search.setProperty("text", "zzzzzzzz")
    assert ui.until(lambda: ui.texts(window, "Nessun comando"))
    search.setProperty("text", "Vai a Monitor")
    assert ui.until(lambda: ui.texts(window, "Alt"))
    ui.key(window, Qt.Key_Return)
    assert ui.until(lambda: window.win.property("page") == 3)


def test_panoramica_e_livelli_log(window):
    ui.go(window, 0)
    cards = [ui.named(window, "overview" + name) for name in ("Modbus", "Bacnet", "Network")]
    assert len({c.property("ink").name() for c in cards}) == 3
    ui.click(window, ui.named(window, "overviewQuick_0"))
    assert window.win.property("page") == 1
    window.backend.clearLog()
    ui.named(window, "logPanel").setProperty("expanded", True)
    for level in ("warning", "error", "info", "success"):
        window.backend.log("Prova", level)

    def labels():
        return {t.property("text") for t in ui.visible(window, "logLevelLabel")}

    assert ui.until(lambda: labels() == {"Avviso", "Errore", "Info", "OK"})
    window.backend.i18n.setLanguage("en")
    assert ui.until(lambda: labels() == {"Warning", "Error", "Info", "OK"})


def test_confronto_registri(window):
    b = window.backend
    ui.go(window, 2)
    demo_read(b, "0-based", "0")
    b._reader_result(b._last_spec, [0x41AC, 0], 1)
    snapshot = b.writeSnapshot(0)
    diff = b.writeComparison(snapshot, "FLOAT32", "23.5", "ABCD")
    assert (diff["before"], diff["after"], diff["delta"]) == ("21.5", "23.5", "+2.0")
    assert diff["rows"] == [{"old": "0x41AC", "new": "0x41BC"}, {"old": "0x0000", "new": "0x0000"}]
    assert b.writeComparison([0], "UINT64", "18446744073709551615", "ABCD")["before"] == "—"
    assert b.writeComparison([0x4142], "ASCII", "CD", "ABCD")["before"] == "AB"
    assert b.writeComparison([0], "Raw", "65536", "ABCD")["error"]
    assert b.writeComparison([65535], "Raw", "-2", "ABCD")["delta"] == "-1"


def test_dettaglio_bus(window):
    from core.sniffer_modbus import add_crc
    b = window.backend
    ui.go(window, 5)
    frame = "00 27 00 00 00 03 05 83 02"
    result = b.frameDetail(frame)
    assert "FC03" in result["title"] and "ILLEGAL DATA ADDRESS" in result["title"]
    assert [f["hex"] for f in result["fields"]] == ["00 27", "00 00", "00 03", "05", "83", "02"]
    assert "RTU" in b.frameDetail(add_crc(bytes.fromhex("05 83 02")).hex())["title"]
    assert "RTU" not in b.frameDetail("05 83 02 00 00")["title"]
    b.busFrames.append(dict(hex=frame, time="11:00:00", src="CLI", dir="RX", bytes=9, info="EXC", tone="exc"))
    assert not ui.visible(window, "busDetails")
    from PySide6.QtCore import QObject
    table = next(obj for obj in window.win.findChildren(QObject) if obj.property("settingsKey") == "Bus/0")
    table.setProperty("currentRow", 0)
    assert ui.until(lambda: ui.visible(window, "busDetails"))
    b.clearBus()
    assert ui.until(lambda: not ui.visible(window, "busDetails"))


def test_mappa_intervallo_parziale(window):
    b = window.backend
    ui.go(window, 1)
    b._scan_start, b._scan_total = 10, 5
    b._add_device(10, 1)
    b._add_device(11, 2, {"kind": "exception", "code": 2})
    b._scan_progress(4, 2, 13)
    assert ui.until(lambda: ui.visible(window, "scanMap"))
    assert b.scanMap["states"] == ["data", "exception", "silent", "other", "pending"]
    b._add_device(13, 1)
    b._scan_progress(5, 3)
    assert b.scanMap["counts"]["data"] == 2 and b.scanMap["counts"]["other"] == 0


def test_priorita_attiva_e_scelta(window):
    b = window.backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert ui.until(lambda: b.running and b.demo)
    b.discover()
    assert ui.until(lambda: not b.discovering and b.devices.count)
    ui.go(window, 9)
    b.revealObject(1001, "analog-value,1")
    assert ui.until(lambda: b.objectDetail.get("active") == 0 and not b.propertiesLoading)
    b.write("analog-value,1", "present-value", "23.5", "8")
    assert ui.until(lambda: b.objectDetail.get("active") == 8 and not b.propertiesLoading)
    b.setField("priority", "16")
    assert ui.until(lambda: ui.visible(window, "priorityWarning"))
    for level in ("8", "5"):
        b.setField("priority", level)
        assert not ui.visible(window, "priorityWarning")
