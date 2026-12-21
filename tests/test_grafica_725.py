"""7.25: imperfezioni della grafica trovate guardando le schermate di tutte le pagine (scuro
1440x900, chiaro e inglese alla finestra minima 1180x600).

- Campi a tendina modificabili stretti (barra RTU a 1180 px): il testo scorreva sulla fine e si
  leggeva ":OM3" e "600" invece di "COM3" e "9600".
- Traffico bus: la legenda CLI/SRV usciva dal bordo della scheda a 1180 px.
- Monitor COV: la spiegazione in alto andava su quattro righe e toglieva spazio alla tabella.
- Diagnosi linea: le percentuali con la virgola ("0,0%"), anche in inglese.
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


def _combo_text_fits(column):
    """Il testo scritto nel campo di un AppCombo ci sta tutto (non scorre sulla fine)."""
    todo, field = list(column.childItems()), None
    while todo and field is None:
        node = todo.pop()
        if "TextField" in node.metaObject().className():
            field = node
        todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
    room = field.width() - field.property("leftPadding") - field.property("rightPadding")
    return field.property("contentWidth") <= room + 0.5, (field.property("text"), field.property("contentWidth"), room)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_barra_rtu_stretta_testo_dei_campi_intero(ui, lang):
    from PySide6.QtCore import QObject
    from tests.finestra import go, items, spin, until
    ui.backend.i18n.setLanguage(lang)
    seg = ui.win.findChild(QObject, "modeSeg")
    try:
        go(ui, 2)
        seg.setProperty("current", "RTU")
        ui.win.setProperty("width", 1180)
        ui.win.setProperty("height", 600)
        spin(0.2)
        bar = items(ui, lambda n: n.metaObject().className().startswith("ConnectionBar"))[0]
        assert until(lambda: bar.property("narrow"))
        combos = [n for n in items(ui, lambda n: n.metaObject().className().startswith(("AppCombo", "SerialPortCombo")))
                  if n.isVisible() and n.property("editable") and bar.isAncestorOf(n)]
        assert len(combos) >= 2          # porta seriale e baud
        for column in combos:
            if column.objectName() == "comCombo":
                column.setProperty("editText", "COM3")
        spin(0.1)
        for column in combos:
            ok, info = _combo_text_fits(column)
            assert ok, info
    finally:
        seg.setProperty("current", "TCP")
        ui.backend.i18n.setLanguage("it")


def test_traffico_bus_legenda_dentro_la_scheda(ui):
    from PySide6.QtCore import QPointF
    from tests.finestra import go, named, until
    go(ui, 5)
    legend = named(ui, "busLegend")
    row = legend.parentItem()

    def inside():
        right = legend.mapToItem(row, QPointF(legend.width(), 0)).x()
        return right <= row.width() + 0.5 and legend.width() > 0
    try:
        # finestra minima, anche con Personalizza aperto (barra laterale di 300 px)
        ui.win.setProperty("width", 1180)
        ui.win.setProperty("height", 600)
        for editing in (False, True):
            ui.backend.layout.setEditing(editing)
            # a 1180 px non ci sta intera: si accorcia con i puntini, dentro la scheda
            assert until(lambda: inside() and legend.property("truncated")), editing
        ui.win.setProperty("width", 1920)
        ui.backend.layout.setEditing(False)
        assert until(lambda: inside() and not legend.property("truncated"))
    finally:
        ui.backend.layout.setEditing(False)


def test_monitor_cov_spiegazione_su_una_riga(ui):
    from tests.finestra import go, named, until
    go(ui, ui.win.property("pageBacnetCov"))
    ui.win.setProperty("width", 1180)
    ui.win.setProperty("height", 600)
    hint = named(ui, "covHint")
    # una riga di testo da 12 px (prima quattro righe, oltre 60 px)
    assert until(lambda: 0 < hint.height() <= 22), hint.height()


def test_diagnosi_percentuali_col_punto():
    from core import diagnosis
    assert diagnosis._fmt_pct(6.66) == "6.7%"
    assert diagnosis._fmt_pct(0) == "0.0%"
    assert diagnosis._fmt_pct(42.4) == "42%"


def _click_at(ctx, node, x, y):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    pos = node.mapToScene(QPointF(x, y))
    for event, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
        QCoreApplication.sendEvent(ctx.win, QMouseEvent(event, pos, pos, Qt.LeftButton, buttons, Qt.NoModifier))


def _wait_still(node):
    from PySide6.QtCore import QPointF
    from tests.finestra import spin, until
    place = lambda: (node.mapToScene(QPointF(0, 0)).x(), node.width())  # noqa: E731
    last = [None]

    def still():
        now = place()
        same, last[0] = now == last[0], now
        spin(0.05)
        return same
    assert until(still, 3)


def test_clic_sulla_freccia_apre_la_tendina(ui):
    """7.25.1: dopo la 7.25 la freccia dei campi a tendina modificabili (porta seriale, IP della
    scheda BACnet) non apriva piu' l'elenco: il testo copriva anche la freccia."""
    from PySide6.QtQml import QQmlProperty
    from tests.finestra import go, items, spin, until
    seen = 0
    for page in (2, 4, ui.win.property("bacnetOffset"), ui.win.property("networkOffset")):
        go(ui, page)
        assert until(lambda: [n for n in items(ui, lambda n: n.metaObject().className().startswith("ComboBox_"))
                              if n.isVisible()]), page
        for combo in [n for n in items(ui, lambda n: n.metaObject().className().startswith("ComboBox_")) if n.isVisible()]:
            seen += bool(combo.property("editable"))
            # 7.33: la barra BACnet si impagina nei primi fotogrammi dopo il cambio di sezione (la
            # scheda di rete cede spazio al Protocollo): si clicca quando la tendina e' ferma
            _wait_still(combo)
            _click_at(ui, combo, combo.width() - 14, combo.height() / 2)
            assert until(lambda: QQmlProperty.read(combo, "popup.visible"), 3), (page, combo.property("currentText"))
            QQmlProperty.write(combo, "popup.visible", False)
            spin(0.2)
    assert seen >= 2        # porta seriale e IP della scheda BACnet sono modificabili
