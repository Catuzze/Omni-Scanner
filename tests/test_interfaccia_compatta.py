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


def test_monitor_otto_grafici_e_storico(window):
    b = window.backend
    ui.go(window, 3)
    for i in range(8):
        fields(b, label=f"Pompa {i}", address=str(i), high="60")
        b.addMonitorRow()
    key = b.monitorRows.get(0)["key"]
    for value in range(65):
        b._apply_monitor_sample(key, [value], b._monitor_conf[key])
    assert ui.until(lambda: len(ui.visible(window, "monitorCompactChart")) == 8)
    charts = sorted(ui.visible(window, "monitorCompactChart"), key=lambda item: item.y())
    assert charts[-1].y() + charts[-1].height() <= charts[0].parentItem().parentItem().height()
    assert charts[0].property("pointCount") == 60
    assert charts[0].property("inAlarm")
    assert len(b.monitorSeries(key)) == 65
    b.setMonitorChartMode("Riga scelta")
    detail = ui.named(window, "monitorSelectedLiveChart")
    assert not detail.property("compact")
    assert ui.until(lambda: detail.property("pointCount") == 65)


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
