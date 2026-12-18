"""Ascolto bus: ciclo vero del backend, porta esclusiva e pagina QML con la Demo."""
import threading
from pathlib import Path

import pytest

from tests import finestra as ui


@pytest.fixture(scope="module", autouse=True)
def app(tmp_path_factory):
    return ui.make_app(tmp_path_factory, "test_ascolto_bus")


@pytest.fixture
def model(tmp_path):
    from PySide6.QtCore import QSettings
    from frontend.sniffer_backend import SnifferModel
    messages = []
    model = SnifferModel(QSettings(str(tmp_path / "ascolto.ini"), QSettings.IniFormat),
                         lambda text, level: messages.append((text, level)), lambda: True)
    model.demo_detect_delay_s = 0
    model.messages = messages
    yield model
    model.shutdown()


def test_rilevamento_demo_ascolto_pausa_filtro_csv(model, tmp_path):
    from PySide6.QtCore import QUrl
    model.detect()
    assert ui.until(lambda: not model.detecting)
    assert model.detectFound["baud"] == "19200"
    assert model.detectFound["certain"] is False
    model.start()
    assert ui.until(lambda: model.frames.count > 8 and model.registers.count > 0)
    model.setPaused(True)
    old_rows, old_total = model.frames.count, model.totalFrames
    assert ui.until(lambda: model.totalFrames > old_total + 5)
    assert model.frames.count == old_rows
    model.setPaused(False)
    assert model.frames.count > old_rows
    model.stop()
    assert ui.until(lambda: not model.running)
    model.setFilter("master")
    assert model.frames.count > 0
    for name, export in (("frame", model.exportFrames), ("registri", model.exportRegisters)):
        path = tmp_path / f"{name}.csv"
        export(QUrl.fromLocalFile(str(path)))
        assert ui.until(path.exists)
        assert not path.with_suffix(".csv.part").exists()
        assert len(path.read_text(encoding="utf-8-sig").splitlines()) > 1
    model.clear()
    assert model.frames.count == model.registers.count == model.totalFrames == 0


def test_demo_mstp_riconosce_anello(model):
    model.setField("protocol", "mstp")
    model.detect()
    assert ui.until(lambda: not model.detecting)
    assert model.fields["baud"] == "38400"
    model.start()
    assert ui.until(lambda: model.stations.count >= 3 and model.mstpSeen)
    assert model.ringText
    model.stop()
    assert ui.until(lambda: not model.running)


def test_ferma_ricerca_tiene_la_porta_fino_alla_chiusura(model, monkeypatch):
    """Una lettura seriale in corso deve finire prima di poter riaprire la porta."""
    from frontend import sniffer_backend
    entered, release = threading.Event(), threading.Event()
    model._demo_fn = lambda: False

    def held_detection(*args, **kwargs):
        entered.set()
        release.wait(5)
        return {"result": "stopped", "text": ""}

    monkeypatch.setattr(sniffer_backend.sn, "detect_line", held_detection)
    model.detect()
    assert entered.wait(2)
    try:
        model.stopDetect()
        assert model.detecting
        assert model.port_in_use(sniffer_backend.SAVED["port"].lower())
        model.start()
        assert not model.running
    finally:
        release.set()
        assert ui.until(lambda: not model.detecting)
    assert not model.port_in_use(sniffer_backend.SAVED["port"])


def test_ricerca_rtu_fermata_tiene_la_porta_fino_alla_chiusura(monkeypatch):
    """Ferma sulla ricerca RTU della barra in alto: il lavoro trasmette ancora sonde finche' il
    generatore non chiude la porta. Fino ad allora l'ascolto non deve poterla aprire."""
    from frontend import backend as backend_module
    entered, release = threading.Event(), threading.Event()

    def held(port, **kwargs):
        entered.set()
        release.wait(5)
        yield {"kind": "progress", "detail": ""}

    monkeypatch.setattr(backend_module, "autodetect_rtu_full", held)
    b = backend_module.Backend()
    try:
        b.detectRtu("COM9", "")
        assert entered.wait(2)
        b.stopRtuDetect()
        assert not b.rtuDetecting
        assert "ricerca dei parametri RTU" in b._serial_port_user("com9")
        release.set()
        assert ui.until(lambda: b._serial_port_user("COM9") == "")
    finally:
        release.set()
        b.shutdown()


def test_server_rtu_in_avvio_tiene_la_porta(monkeypatch):
    """Il server RTU apre la porta nel lavoro: tra il clic e l'apertura l'ascolto non deve
    trovarla libera."""
    from frontend.backend import Backend
    entered, release = threading.Event(), threading.Event()
    b = Backend()
    try:
        engine = b._server()

        def slow_start(port, **kwargs):
            entered.set()
            release.wait(5)
            raise backend_error("porta non aperta")

        from core.modbus import ModbusServerError as backend_error
        monkeypatch.setattr(engine, "start_rtu", slow_start)
        b._server_fields["rtuPort"] = "COM8"
        b.toggleServerRtu()
        assert entered.wait(2)
        assert "server simulato RTU" in b._serial_port_user("com8")
        release.set()
        assert ui.until(lambda: b._serial_port_user("COM8") == "")
    finally:
        release.set()
        b.shutdown()


def test_porta_occupata_e_parametri_copiati(model):
    model._demo_fn = lambda: False
    model._port_busy = lambda port: "Porta occupata dal collegamento Modbus"
    model._connection_locked = lambda: True
    model.start()
    assert not model.running and model.errorAction == "disconnect"
    assert "occupata" in model.error
    params = []
    model.connectionParamsChosen.connect(params.append)
    model.useInConnection()
    assert not params
    model._connection_locked = lambda: False
    model.useInConnection()
    assert params[0]["mode"] == "RTU" and params[0]["com"] == __import__("frontend.sniffer_backend", fromlist=["SAVED"]).SAVED["port"]


@pytest.mark.parametrize("size", [(1440, 900), (1180, 600)])
@pytest.mark.parametrize("language", ["it", "en"])
def test_pagina_demo_navigazione_e_comandi(tmp_path, monkeypatch, size, language):
    from PySide6.QtCore import QPointF, Qt
    ctx = ui.open_window(tmp_path, monkeypatch, *size)
    try:
        ctx.backend.i18n.setLanguage(language)
        ctx.theme.dark = language == "it"
        sn = ctx.backend.sniffer
        ctx.backend.setSetting("conn/demo", "true")
        sn.demo_detect_delay_s = 0
        page = ctx.win.property("pageSniffer")
        ui.go(ctx, page)
        assert ctx.win.property("section") == "modbus"
        assert ctx.win.property("pageKey") == "sniffer"
        ui.named(ctx, "snifferPage")
        if language == "en":
            assert ui.texts(ctx, "Registers")
            assert not ui.texts(ctx, "Trend logs")
        if size[1] == 600:
            assert ui.named(ctx, "snifferScroll").property("interactive")
            assert ui.named(ctx, "snifferScrollBar").property("alwaysShown")
        ui.click(ctx, ui.named(ctx, "snifferDetect"))
        assert ui.until(lambda: not sn.detecting and sn.fields["baud"] == "19200")
        ui.click(ctx, ui.named(ctx, "snifferStart"))
        assert ui.until(lambda: sn.frames.count > 5)
        start = ui.named(ctx, "snifferStart")
        assert ui.until(lambda: start.mapToScene(QPointF(start.width(), 0)).x() <= ctx.win.width())
        ui.click(ctx, start)
        assert ui.until(lambda: not sn.running)
        # Gli indici delle pagine precedenti restano validi, ma Alt+6 apre Ascolto bus.
        ui.go(ctx, ctx.win.property("pageCapture"))
        ui.go(ctx, 5)
        ui.key(ctx, Qt.Key_6, Qt.AltModifier, "6")
        assert ui.until(lambda: ctx.win.property("page") == page)
        assert not ctx.errors
    finally:
        # la lingua e' globale (core/i18n.py): lasciata in inglese, le prove dopo leggono i
        # messaggi in inglese (build 7.19: 209 prove rosse dopo questa)
        ctx.backend.i18n.setLanguage("it")
        ui.close_window(ctx)
