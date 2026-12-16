"""Zoom dell'interfaccia (7.18.1) sulla finestra vera (Main.qml) con la Demo collegata.

Ctrl+ e Ctrl- ingrandiscono o rimpiccioliscono tutto per gradini (0.9 ... 1.5): il contenuto e
l'Overlay dei popup si disegnano in scala e si impaginano come in una finestra di
(larghezza / zoom) punti, quindi la finestra minima cresce con lo zoom. Lo zoom resta salvato,
limitato a quello che lo schermo permette (lo schermo offscreen e' piccolo: i test alzano
`maxZoom` come su uno schermo Full HD). Le maniglie delle schede e del log seguono il mouse
anche ingrandite.
"""
import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "frontend" / "qml"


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
    from PySide6.QtGui import QFont, QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_zoom")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    app = QGuiApplication.instance() or QGuiApplication([])
    import main_qt
    main_qt._load_fonts()
    font = QFont("Poppins")                  # come main_qt.main: le larghezze dei testi contano
    font.setPixelSize(13)
    font.setHintingPreference(QFont.PreferNoHinting)
    old_font = app.font()
    app.setFont(font)
    yield app
    app.setFont(old_font)


def open_window(qt_app, tmp_path, monkeypatch, saved_zoom=None):
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401 - la finestra torna come QQuickWindow
    from frontend.backend import Backend
    from frontend.theme import Theme
    QSettings().clear()
    if saved_zoom is not None:
        QSettings().setValue("ui/zoom", saved_zoom)
        QSettings().sync()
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
    return ctx


def close_window(ctx):
    from PySide6.QtCore import QCoreApplication, QEvent
    ctx.backend.stopMonitor()
    ctx.backend.shutdown()
    for obj in [*ctx.engine.rootObjects(), ctx.engine]:
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    spin(0.1)


@pytest.fixture
def win(qt_app, tmp_path, monkeypatch):
    ctx = open_window(qt_app, tmp_path, monkeypatch)
    ctx.win.setProperty("maxZoom", 1.5)          # come su uno schermo Full HD
    b = ctx.backend
    b._demo_engine.error_rate = 0     # la Demo simula l'1% di timeout: qui servono letture sicure
    b.toggleConnection({"mode": "TCP", "host": "192.168.1.10", "port": "502", "timeout": "1", "demo": True})
    assert until(lambda: b.connected)
    yield ctx
    close_window(ctx)


def zoom(ctx):
    return ctx.win.property("zoom")


def set_zoom(ctx, value):
    from PySide6.QtCore import QMetaObject, Q_ARG
    QMetaObject.invokeMethod(ctx.win, "setZoom", Q_ARG("QVariant", value))
    assert until(lambda: zoom(ctx) == pytest.approx(value))


def key(ctx, k, modifiers=None):
    """Tasto vero alla finestra (passa per le scorciatoie come dalla tastiera)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    ctx.win.requestActivate()
    QTest.keyClick(ctx.win, k, modifiers if modifiers is not None else Qt.ControlModifier)
    spin(0.05)


def overlay(ctx):
    return [c for c in ctx.win.contentItem().childItems() if c.metaObject().className() == "QQuickOverlay"][0]


def resize(ctx, width, height):
    """Ridimensiona e aspetta che contenuto e Overlay abbiano preso la misura (arriva dopo)."""
    ctx.win.setProperty("width", width)
    ctx.win.setProperty("height", height)
    z = zoom(ctx)
    assert until(lambda: ctx.win.contentItem().width() == ctx.win.width()
                 and ctx.win.contentItem().height() == ctx.win.height()
                 and overlay(ctx).width() == pytest.approx(ctx.win.width() / z)
                 and overlay(ctx).height() == pytest.approx(ctx.win.height() / z)), \
        (ctx.win.width(), ctx.win.contentItem().width(), overlay(ctx).width())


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


def named(ctx, name):
    shown = lambda: [n for n in items(ctx, lambda n: n.objectName() == name) if n.isVisible()]  # noqa: E731
    assert until(shown), name
    return shown()[0]


def scene_rect(item):
    from PySide6.QtCore import QPointF
    a = item.mapToScene(QPointF(0, 0))
    b = item.mapToScene(QPointF(item.width(), item.height()))
    return a.x(), a.y(), b.x(), b.y()


def scene_scale(item):
    from PySide6.QtCore import QPointF
    return item.mapToScene(QPointF(0, 1)).y() - item.mapToScene(QPointF(0, 0)).y()


def inside_window(ctx, item):
    x0, y0, x1, y1 = scene_rect(item)
    return x0 >= -0.5 and y0 >= -0.5 and x1 <= ctx.win.width() + 0.5 and y1 <= ctx.win.height() + 0.5


def toast_text(ctx):
    return [t.property("text") for t in items(ctx, lambda n: n.inherits("QQuickText")) if t.objectName() == ""
            and t.parentItem() and t.parentItem().parentItem() is not None
            and t.parentItem().parentItem().property("tone") is not None and t.isVisible()]


def own_errors(ctx):
    return [e for e in ctx.errors if ".qml" in e]


# ---------------------------------------------------------------- tasti, gradini, limiti

def test_ctrl_piu_e_meno_cambiano_lo_zoom_per_gradini_e_lo_salvano(win):
    from PySide6.QtCore import QSettings, Qt
    assert zoom(win) == 1
    key(win, Qt.Key_Plus)
    assert until(lambda: zoom(win) == pytest.approx(1.1))
    assert float(QSettings().value("ui/zoom")) == pytest.approx(1.1)
    assert until(lambda: "Zoom 110%" in toast_text(win)), toast_text(win)
    key(win, Qt.Key_Equal)                       # Ctrl+= : il tasto + senza Maiusc (tastiera USA)
    assert until(lambda: zoom(win) == pytest.approx(1.25))
    key(win, Qt.Key_Minus)
    assert until(lambda: zoom(win) == pytest.approx(1.1))
    key(win, Qt.Key_Minus)
    key(win, Qt.Key_Minus)
    assert until(lambda: zoom(win) == pytest.approx(0.9))
    assert float(QSettings().value("ui/zoom")) == pytest.approx(0.9)
    # Ctrl+0 resta la Panoramica, non rimette lo zoom
    go(win, 2)
    key(win, Qt.Key_0)
    assert until(lambda: win.win.property("page") == 0)
    assert zoom(win) == pytest.approx(0.9)
    assert not own_errors(win), own_errors(win)


def test_i_limiti(win):
    from PySide6.QtCore import Qt
    set_zoom(win, 0.9)
    key(win, Qt.Key_Minus)                       # gia' al minimo: resta e lo dice
    assert zoom(win) == pytest.approx(0.9)
    assert until(lambda: "Zoom minimo: 90%" in toast_text(win)), toast_text(win)
    set_zoom(win, 1.5)
    key(win, Qt.Key_Plus)
    assert zoom(win) == pytest.approx(1.5)
    assert until(lambda: "Zoom massimo: 150%" in toast_text(win)), toast_text(win)
    # uno schermo piu' piccolo: oltre 1.25 la finestra minima non ci starebbe
    win.win.setProperty("maxZoom", 1.3)
    assert until(lambda: zoom(win) == pytest.approx(1.25))
    key(win, Qt.Key_Plus)
    assert zoom(win) == pytest.approx(1.25)
    assert until(lambda: "Zoom massimo per questo schermo: 125%" in toast_text(win)), toast_text(win)
    # di nuovo sullo schermo grande: torna lo zoom scelto
    win.win.setProperty("maxZoom", 1.5)
    assert until(lambda: zoom(win) == pytest.approx(1.5))
    set_zoom(win, 1)


def test_la_finestra_minima_segue_lo_zoom(win):
    for value, size in ((1, (1180, 600)), (1.25, (1475, 750)), (0.9, (1062, 540)), (1.5, (1770, 900))):
        set_zoom(win, value)
        assert (win.win.property("minimumWidth"), win.win.property("minimumHeight")) == size
    set_zoom(win, 1)


@pytest.mark.parametrize("saved, expected", [("1.25", 1.25), ("1.3", 1.25), ("0.5", 0.9), ("niente", 1.0),
                                             (None, 1.0)])
def test_zoom_salvato_riletto_all_avvio(qt_app, tmp_path, monkeypatch, saved, expected):
    ctx = open_window(qt_app, tmp_path, monkeypatch, saved_zoom=saved)
    try:
        # su uno schermo piccolo resta al 100% (o meno), ma lo zoom scelto torna sullo schermo grande
        ctx.win.setProperty("maxZoom", 1.0)
        assert until(lambda: zoom(ctx) == pytest.approx(min(expected, 1.0)))
        ctx.win.setProperty("maxZoom", 1.5)
        assert until(lambda: zoom(ctx) == pytest.approx(expected)), zoom(ctx)
        content = named(ctx, "zoomRoot")
        assert scene_scale(content) == pytest.approx(expected)
        assert until(lambda: content.width() * expected == pytest.approx(ctx.win.width(), abs=1)), \
            (content.width(), ctx.win.width())
        assert not own_errors(ctx), own_errors(ctx)
    finally:
        close_window(ctx)


# ---------------------------------------------------------------- impaginazione e popup

def test_lettura_e_barra_intere_a_zoom_125(win):
    from PySide6.QtCore import QObject, QPointF
    set_zoom(win, 1.25)
    resize(win, 1475, 750)
    go(win, 2)
    content = named(win, "zoomRoot")
    assert until(lambda: content.width() == pytest.approx(1180, abs=1) and content.height() == pytest.approx(600, abs=1))
    row = named(win, "readerParams")
    card = row.parentItem()
    while not card.metaObject().className().startswith("Card"):
        card = card.parentItem()

    def problems_row():
        shown = sorted((c for c in row.childItems() if c.isVisible() and c.width() > 0), key=lambda c: c.x())
        found = [f"{a.metaObject().className()} sopra {b.metaObject().className()}"
                 for a, b in zip(shown, shown[1:]) if a.x() + a.width() > b.x() + 0.5]
        right = row.mapToItem(card, QPointF(shown[-1].x() + shown[-1].width(), 0)).x()
        if right > card.width() - 8:
            found.append(f"fuori dalla scheda ({right:.0f} su {card.width():.0f} px)")
        return found

    bar = [n for n in items(win, lambda n: n.metaObject().className().startswith("ConnectionBar"))][0]

    def problems_bar():
        layout = next(c for c in bar.childItems() if c.metaObject().className() == "QQuickRowLayout")
        shown = sorted((c for c in layout.childItems() if c.isVisible()), key=lambda c: c.x())
        found = [f"{a.metaObject().className()} sopra {b.metaObject().className()}"
                 for a, b in zip(shown, shown[1:]) if a.x() + a.width() > b.x() + 0.5]
        if shown[-1].mapToItem(bar, QPointF(shown[-1].width(), 0)).x() > bar.width() - 10:
            found.append("fuori dalla barra")
        return found

    assert until(lambda: problems_row() == []), problems_row()
    assert until(lambda: problems_bar() == []), problems_bar()
    # la scheda e la barra dentro la finestra, ingrandite
    assert scene_scale(card) == pytest.approx(1.25)
    assert inside_window(win, bar)
    assert scene_rect(card)[2] <= win.win.width()
    set_zoom(win, 1)
    resize(win, 1440, 900)


def popup_background(popup):
    bg = popup.property("background")
    assert bg is not None
    return bg


def test_popup_ingranditi_e_dentro_la_finestra(win):
    from PySide6.QtCore import QMetaObject, QObject, Q_ARG
    set_zoom(win, 1.25)
    resize(win, 1475, 750)
    go(win, 2)
    # il pannello Opzioni della Lettura, sotto il suo pulsante
    button = named(win, "readerOptions")
    QMetaObject.invokeMethod(button, "open")
    assert until(lambda: button.property("opened"))
    panel = [p for p in win.win.findChildren(QObject) if p.objectName() == "optionsPanel" and p.property("visible")][0]
    bg = popup_background(panel)
    assert until(lambda: scene_scale(bg) == pytest.approx(1.25))
    assert inside_window(win, bg), scene_rect(bg)
    assert scene_rect(bg)[1] >= scene_rect(button)[3] - 0.5          # sotto il pulsante
    assert scene_rect(bg)[2] == pytest.approx(scene_rect(button)[2], abs=1)   # allineato a destra
    QMetaObject.invokeMethod(button, "close")
    assert until(lambda: not button.property("opened"))
    # la palette comandi, al centro, con i comandi dello zoom
    palette = win.win.findChild(QObject, "cmdPalette")
    QMetaObject.invokeMethod(palette, "open")
    assert until(lambda: palette.property("opened"))
    bg = popup_background(palette)
    assert until(lambda: scene_scale(bg) == pytest.approx(1.25))
    assert inside_window(win, bg), scene_rect(bg)
    x0, _, x1, _ = scene_rect(bg)
    assert (x0 + x1) / 2 == pytest.approx(win.win.width() / 2, abs=2)
    commands = palette.property("commands")
    titles = [c["title"] for c in (commands.toVariant() if hasattr(commands, "toVariant") else commands)]
    assert {"Ingrandisci l'interfaccia", "Riduci l'interfaccia", "Zoom al 100%"} <= set(titles)
    # dalla palette: Riduci l'interfaccia (la ricerca e' vuota: l'elenco e' quello dei comandi)
    QMetaObject.invokeMethod(palette, "run", Q_ARG("QVariant", titles.index("Riduci l'interfaccia")))
    assert until(lambda: not palette.property("opened") and zoom(win) == pytest.approx(1.1))
    set_zoom(win, 1.25)
    resize(win, 1475, 750)
    # l'Overlay resta in scala anche dopo un ridimensionamento della finestra
    resize(win, 1600, 800)
    assert overlay(win).width() == pytest.approx(1600 / 1.25) and overlay(win).scale() == pytest.approx(1.25)
    # e a zoom 1 com'era
    set_zoom(win, 1)
    assert until(lambda: overlay(win).width() == pytest.approx(1600) and overlay(win).scale() == 1)
    resize(win, 1440, 900)
    assert not own_errors(win), own_errors(win)


# ---------------------------------------------------------------- maniglie

def mouse(win, kind, point):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    point = QPointF(point)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    QCoreApplication.sendEvent(win, QMouseEvent(kind, point, win.mapToGlobal(point), button, held, Qt.NoModifier))
    spin(0.03)


def drag(win, item, dy):
    from PySide6.QtCore import QEvent, QPointF
    start = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    mouse(win, QEvent.MouseButtonPress, start)
    for i in range(1, 9):
        mouse(win, QEvent.MouseMove, start + QPointF(0, dy * i / 8))
    mouse(win, QEvent.MouseButtonRelease, start + QPointF(0, dy))
    spin(0.2)


def card(ctx, key):
    found = items(ctx, lambda n: n.property("cardKey") == key)
    assert found, key
    return found[0]


@pytest.mark.parametrize("value", [1, 1.25])
def test_il_bordo_della_scheda_segue_il_mouse(win, value):
    set_zoom(win, value)
    resize(win, 1750, 1100)
    go(win, 2)
    params = card(win, "reader/params")
    grip = named(win, "cardGrip_reader/params")
    # niente tempo fisso: si misura quando altezza e bordo non cambiano piu' fra due letture
    # (sul runner Windows il ridisegno a volte arriva dopo 0.3 s)
    last = []

    def steady():
        now = (params.height(), scene_rect(params)[3])
        stable = now[0] > 0 and last[-1:] == [now]
        last.append(now)
        return stable
    assert until(steady), last[-3:]
    h0, edge0 = last[-1]
    drag(win.win, grip, 150)                                   # 150 pixel della finestra
    assert until(lambda: params.height() == pytest.approx(h0 + 150 / value, abs=2)), (params.height(), h0)
    assert scene_rect(params)[3] == pytest.approx(edge0 + 150, abs=3)      # il bordo sotto il mouse
    assert win.backend.layout.cardHeight("reader/params") == pytest.approx(h0 + 150 / value, abs=2)
    win.backend.layout.setCardHeight("reader/params", 0, 0, "")
    set_zoom(win, 1)
    resize(win, 1440, 900)


def test_il_log_si_alza_seguendo_il_mouse_a_zoom_125(win):
    set_zoom(win, 1.25)
    resize(win, 1750, 1100)
    panel = [n for n in items(win, lambda n: n.property("savedHeight") is not None)][0]
    panel.setProperty("expanded", True)
    assert until(lambda: panel.height() == pytest.approx(220, abs=1))
    h0 = panel.height()
    drag(win.win, named(win, "logGrip"), -120)
    assert until(lambda: panel.height() == pytest.approx(h0 + 120 / 1.25, abs=2)), panel.height()
    win.backend.layout.setPanelHeight("log", 0)
    panel.setProperty("expanded", False)
    set_zoom(win, 1)
