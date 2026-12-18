"""Decimali a video (7.18.1) sulla finestra vera (Main.qml) con la Demo: il campo Decimali
nel modulo della riga nuova del Monitor e nella mappa, il menu Decimali della riga (clic destro),
il grafico che mostra il campione con le stesse cifre, e la finestra Scrivi della Lettura che
parte dal valore pieno (231.89015, non 231.89: confermando non si scrive un valore diverso).
"""
import os
import time
from pathlib import Path

import pytest

QML = Path(__file__).resolve().parents[1] / "frontend" / "qml"


def spin(seconds=0.05):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + seconds
    QCoreApplication.processEvents()
    while time.monotonic() < end:
        time.sleep(0.005)
        QCoreApplication.processEvents()


def until(condition, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        spin(0.03)
    return bool(condition())


@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_decimali_interfaccia")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def win(qt_app, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401 - la finestra torna come QQuickWindow
    from frontend.backend import Backend
    from frontend.theme import Theme
    QSettings().clear()
    ctx = SimpleNamespace(theme=Theme(), backend=Backend(), engine=QQmlApplicationEngine(), errors=[])
    ctx.theme.intro = False
    ctx.engine.warnings.connect(lambda ws: ctx.errors.extend(w.toString() for w in ws))
    for name, obj in (("theme", ctx.theme), ("backend", ctx.backend), ("bacnet", ctx.backend.bacnet)):
        ctx.engine.rootContext().setContextProperty(name, obj)
    ctx.engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    ctx.win = ctx.engine.rootObjects()[0]
    ctx.win.setProperty("width", 1440)
    ctx.win.setProperty("height", 900)
    spin(0.3)
    b = ctx.backend
    b._demo_engine.error_rate = 0     # la Demo simula l'1% di timeout: qui servono letture sicure
    b.toggleConnection({"mode": "TCP", "host": "192.168.1.10", "port": "502", "timeout": "1", "demo": True})
    assert until(lambda: b.connected)
    yield ctx
    ctx.backend.stopMonitor()
    ctx.backend.shutdown()
    for obj in [*ctx.engine.rootObjects(), ctx.engine]:
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    spin(0.1)


def go(ctx, page):
    from PySide6.QtCore import QMetaObject, Q_ARG
    QMetaObject.invokeMethod(ctx.win, "go", Q_ARG("QVariant", page))
    assert until(lambda: ctx.win.property("page") == page)


def items(ctx, test):
    found, todo = [], [ctx.win.contentItem()]
    while todo:
        node = todo.pop()
        if test(node):
            found.append(node)
        todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
    return found


def visible(ctx, name):
    return [n for n in items(ctx, lambda n: n.objectName() == name) if n.isVisible()]


def named(ctx, name):
    assert until(lambda: visible(ctx, name)), name
    return visible(ctx, name)[0]


def texts(ctx, text, inside=None):
    """I Text visibili con quel testo; con `inside` solo quelli dentro un elemento di quel tipo."""
    def within(node):
        node = node.parentItem()
        while node is not None:
            if node.inherits(inside):
                return True
            node = node.parentItem()
        return False
    return [t for t in items(ctx, lambda n: n.inherits("QQuickText") and n.isVisible() and n.property("text") == text)
            if inside is None or within(t)]


def click(ctx, node, button=None):
    """Clic vero al centro, misurato a impaginazione ferma."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    button = button or Qt.LeftButton
    pos, last = None, object()
    for _ in range(60):
        pos = node.mapToScene(QPointF(node.width() / 2, node.height() / 2))
        if pos == last:
            break
        last = pos
        spin(0.05)
    for event, buttons in ((QEvent.MouseButtonPress, button), (QEvent.MouseButtonRelease, Qt.NoButton)):
        QCoreApplication.sendEvent(ctx.win, QMouseEvent(event, pos, pos, button, buttons, Qt.NoModifier))
    spin(0.1)


def hover(ctx, node):
    """Il mouse fermo sopra il grafico, a destra (sugli ultimi campioni)."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    for x in (0.5, 0.8, 0.85):
        pos = node.mapToScene(QPointF(node.width() * x, node.height() * 0.6))
        QCoreApplication.sendEvent(ctx.win, QMouseEvent(QEvent.MouseMove, pos, pos, Qt.NoButton, Qt.NoButton,
                                                        Qt.NoModifier))
        spin(0.05)


def own_errors(ctx):
    return [e for e in ctx.errors if ".qml" in e]


def test_decimali_nel_modulo_e_nel_menu_della_riga(win):
    from PySide6.QtCore import QMetaObject, Qt
    b = win.backend
    go(win, 3)
    add = named(win, "monitorAddRow")
    click(win, add)
    assert until(lambda: add.property("opened"))
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("address", "0"), ("type", "FLOAT32"),
                       ("label", "Tensione L1"), ("unit", "V")):
        b.setMonitorField(key, value)
    # 7.18.2 (P7): Decimali sta in "Conversione e soglie", che parte chiusa: la si apre
    click(win, named(win, "monitorConversionToggle"))
    assert until(lambda: b.monitorFormExpanded)
    # il campo Decimali: si apre l'elenco, accanto a ogni scelta un esempio, e si sceglie 2
    decimals = named(win, "monitorDecimals")
    assert decimals.isEnabled() and decimals.property("currentText") == "auto"
    combo = [n for n in decimals.childItems() if n.inherits("QQuickComboBox")][0]
    click(win, combo)
    assert until(lambda: texts(win, "231.89", "QQuickItemDelegate")), "esempio della scelta 2"
    click(win, texts(win, "2", "QQuickItemDelegate")[0])
    assert until(lambda: b.monitorFields["decimals"] == "2")
    click(win, named(win, "monitorAddConfirm"))
    assert until(lambda: b.monitorRows.count == 1)
    assert b.monitorRows.get(0)["decimals"] == "2"
    # una bobina non ha decimali: il campo e' spento
    b.setMonitorField("regtype", "Coils")
    assert until(lambda: not named(win, "monitorDecimals").isEnabled())
    b.setMonitorField("regtype", "Holding Registers")
    QMetaObject.invokeMethod(add, "close")
    assert until(lambda: not add.property("opened"))
    # i valori con due decimali fissi
    b.setMonitorField("interval", "100")
    b.startMonitor()
    assert until(lambda: b.monitorRows.get(0)["valueText"] not in ("—", ""))
    shown, full = b.monitorRows.get(0)["valueText"], b.monitorRows.get(0)["fullText"]
    # con il riporto 231.69856 diventa 231.70: si confrontano i numeri, non l'inizio del testo
    assert len(shown.split(".")[1]) == 2 and abs(float(shown) - float(full)) <= 0.005 + 1e-9
    # clic destro sulla riga -> Decimali... -> 1 decimale
    cell = texts(win, "Tensione L1")[0]
    click(win, cell, Qt.RightButton)
    assert until(lambda: texts(win, "Decimali…")), "voce Decimali del menu"
    click(win, texts(win, "Decimali…")[0])
    assert until(lambda: texts(win, "1 decimale")), "menu dei decimali"
    click(win, texts(win, "1 decimale")[0])
    assert until(lambda: b.monitorRows.get(0)["decimals"] == "1")
    assert until(lambda: len(b.monitorRows.get(0)["valueText"].split(".")[1]) == 1)
    # il grafico: il campione sotto il mouse con le cifre della riga
    tip = [n for n in items(win, lambda n: n.objectName() == "chartTipValue")][0]
    # In modalità compatta il lato destro è il valore, il grafico sta al centro.
    plot = items(win, lambda n: n.objectName() == "chartPlot")[0]
    hover(win, plot)
    assert until(lambda: tip.isVisible() and tip.property("text").endswith(" V")), tip.property("text")
    assert len(tip.property("text")[:-2].split(".")[1]) == 1, tip.property("text")
    b.stopMonitor()
    assert not own_errors(win), own_errors(win)


def test_scrivi_parte_dal_valore_pieno(win):
    from PySide6.QtCore import QMetaObject, QObject, Q_ARG
    b = win.backend
    go(win, 2)
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"), ("address", "0"),
                       ("count", "4"), ("kind", "FLOAT32"), ("order", "ABCD")):
        b.setReaderField(key, value)
    b.readOnce()
    assert until(lambda: b.registers.count == 4)
    row = b.registers.get(0)
    assert row["interpreted"] != row["interpretedFull"], row      # la Demo ha piu' di due decimali
    dialog = win.win.findChild(QObject, "writeDialog")
    QMetaObject.invokeMethod(dialog, "openFor", Q_ARG("QVariant", 0))
    field = named(win, "writeValue")
    assert field.property("text") == row["interpretedFull"]
    QMetaObject.invokeMethod(dialog, "close")
    assert not own_errors(win), own_errors(win)


def test_decimali_nella_mappa(win):
    b = win.backend
    go(win, 2)
    assert until(lambda: texts(win, "Mappa")), "scheda Mappa del pannello"
    click(win, texts(win, "Mappa")[0])
    decimals = named(win, "mapDecimals")
    assert decimals.property("currentText") == "auto"
    b.setDecodeField("type", "BITFIELD")
    assert until(lambda: not named(win, "mapDecimals").isEnabled())
    b.setDecodeField("type", "FLOAT32")
    assert until(lambda: named(win, "mapDecimals").isEnabled())
    b.setDecodeField("decimals", "3")
    assert until(lambda: named(win, "mapDecimals").property("currentText") == "3")
    assert not own_errors(win), own_errors(win)
