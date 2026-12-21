"""7.17.1: la barra laterale a comparsa (richiesta dell'utente).

- in origine e' fissa come prima (224 px); la puntina in alto, o la palette, la mette a comparsa e
  la scelta resta salvata (backend.layout, chiave layout/v1); "Ripristina tutto" la rimette fissa;
- a comparsa a riposo resta la striscia delle icone (64 px) e la pagina si allarga;
- passandoci sopra si apre dopo un attimo, sopra la pagina, che non si sposta; uscendo si richiude;
- in Personalizza resta aperta (servono le frecce e l'occhio delle pagine).
Main.qml vero alla finestra minima, impostazioni in una cartella temporanea.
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


def until(condition, timeout=5.0):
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
    QCoreApplication.setApplicationName("test_barra_a_comparsa")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def test_preferenza_salvata_e_ripristino(qt_app):
    from PySide6.QtCore import QSettings
    from frontend.layout_prefs import LayoutPrefs
    QSettings().clear()
    prefs = LayoutPrefs(QSettings())
    assert not prefs.sidebarAuto and not prefs.customized          # in origine fissa
    prefs.setSidebarAuto(True)
    assert prefs.sidebarAuto and prefs.customized
    assert LayoutPrefs(QSettings()).sidebarAuto                      # resta alla riapertura
    prefs.resetAll()
    assert not prefs.sidebarAuto
    assert not LayoutPrefs(QSettings()).sidebarAuto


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
    ctx.win.setProperty("width", 1180)          # la finestra minima
    ctx.win.setProperty("height", 600)
    spin(0.3)
    yield ctx
    for obj in [*ctx.engine.rootObjects(), ctx.engine]:
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.backend.shutdown()
    spin(0.1)


def item(ctx, name):
    found, todo = [], [ctx.win.contentItem()]
    while todo:
        node = todo.pop()
        if node.objectName() == name:
            found.append(node)
        todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
    assert found, name
    return found[0]


def mouse(ctx, kind, x, y):
    """Movimento o clic veri (sendEvent: QTest su una finestra offscreen resta fermo)."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    pos = QPointF(x, y)
    if kind == "move":
        events = [(QEvent.MouseMove, Qt.NoButton, Qt.NoButton)]
    else:
        events = [(QEvent.MouseButtonPress, Qt.LeftButton, Qt.LeftButton),
                  (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)]
    for event, button, buttons in events:
        QCoreApplication.sendEvent(ctx.win, QMouseEvent(event, pos, pos, button, buttons, Qt.NoModifier))
    spin()


def centre(node):
    from PySide6.QtCore import QPointF
    point = node.mapToScene(QPointF(node.width() / 2, node.height() / 2))
    return point.x(), point.y()


def test_puntina_comparsa_e_ritorno(win):
    sidebar, slot = item(win, "sidebar"), item(win, "sideSlot")
    # in origine: fissa e aperta, come prima della 7.17.1
    assert until(lambda: sidebar.width() == 224 and slot.width() == 224)
    assert sidebar.property("docked") and not sidebar.property("compact")
    pin = item(win, "sidebarPin")
    assert pin.isVisible()

    # la puntina: a comparsa, resta la striscia delle icone e la pagina si allarga
    mouse(win, "click", *centre(pin))
    assert win.backend.layout.sidebarAuto
    mouse(win, "move", 700, 300)                          # fuori dalla barra: si richiude
    assert until(lambda: sidebar.property("compact") and sidebar.width() == 64 and slot.width() == 64)
    assert not item(win, "sidebarPin").isVisible()

    # passandoci sopra si apre dopo un attimo, sopra la pagina: il posto resta di 64 px
    mouse(win, "move", 30, 300)
    assert sidebar.width() == 64                         # non subito
    assert until(lambda: sidebar.width() == 224 and sidebar.property("overlay"))
    assert slot.width() == 64
    # uscendo si richiude
    mouse(win, "move", 700, 300)
    assert until(lambda: sidebar.width() == 64 and not sidebar.property("overlay"))

    # di nuovo fissa dalla puntina (si vede con la barra aperta)
    mouse(win, "move", 30, 300)
    assert until(lambda: sidebar.property("overlay") and item(win, "sidebarPin").isVisible())
    spin(0.25)                                            # fine dell'animazione della larghezza
    mouse(win, "click", *centre(item(win, "sidebarPin")))
    assert not win.backend.layout.sidebarAuto
    assert until(lambda: sidebar.width() == 224 and slot.width() == 224)
    assert not [e for e in win.errors if "Sidebar.qml" in e or "Main.qml" in e], win.errors


def test_personalizza_la_tiene_aperta(win):
    sidebar, slot = item(win, "sidebar"), item(win, "sideSlot")
    mouse(win, "move", 700, 300)                          # il mouse sulla pagina, non sulla barra
    win.backend.layout.setSidebarAuto(True)
    assert until(lambda: slot.width() == 64)
    win.backend.layout.setEditing(True)
    assert until(lambda: sidebar.width() == 300 and slot.width() == 300 and not sidebar.property("compact"))
    win.backend.layout.setEditing(False)
    assert until(lambda: sidebar.width() == 64 and slot.width() == 64)


def test_sfondo_segue_barre_e_zoom(win):
    from tests.finestra import go
    pane = item(win, "workspaceBackground")
    slot = item(win, "sideSlot")
    for page, auto, zoom in [(2, False, 1), (9, True, 1.25), (15, True, 1), (0, False, 1)]:
        win.backend.layout.setSidebarAuto(auto)
        win.win.setProperty("zoom", zoom)
        go(win, page)
        assert until(lambda: pane.x() == slot.width() * zoom and slot.width() > 0)
        assert pane.property("radius") == 26 * zoom
        if page in (2, 9, 15):          # 7.33: anche la sezione Rete ha la sua barra in alto
            assert until(lambda: pane.y() > 0)
        else:
            assert until(lambda: pane.y() == 0)
