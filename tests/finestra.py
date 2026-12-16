"""Strumenti comuni per le prove sulla finestra vera (Main.qml) della 7.18.2: apertura con le
impostazioni in una cartella temporanea, pagine, ricerca degli elementi nell'albero visivo,
clic e tasti veri (eventi mandati alla finestra, come fa Qt con il mouse e la tastiera).

Le prove precedenti hanno ognuna la sua copia di queste funzioni; quelle nuove usano queste.
"""
import os
import time
from pathlib import Path
from types import SimpleNamespace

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


_FONTS_LOADED = False


def app_fonts(app):
    """I font dell'app (Poppins, icone, JetBrains Mono) e il carattere di partenza, come main_qt.main.
    7.23: senza, le prove che girano prima di test_impaginazione (che li caricava per tutto il
    processo) misuravano i pulsanti con il carattere di ripiego del sistema: su Linux simile a
    Poppins, sul runner Windows molto piu' largo (finestre staccate, dialogo EBO e albero di Esplora
    rossi solo li', sempre con gli stessi pixel)."""
    from PySide6.QtGui import QFont
    import main_qt
    global _FONTS_LOADED
    if not _FONTS_LOADED:
        main_qt._load_fonts()
        _FONTS_LOADED = True
    font = QFont("Poppins")
    font.setPixelSize(13)
    font.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(font)
    return app


def make_app(tmp_path_factory, name):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName(name)
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return app_fonts(QGuiApplication.instance() or QGuiApplication([]))


def open_window(tmp_path, monkeypatch, width=1440, height=900, clear=True, backend=None):
    from PySide6.QtCore import QSettings, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401 - la finestra torna come QQuickWindow
    from frontend.backend import Backend
    from frontend.theme import Theme
    if clear:
        QSettings().clear()
    ctx = SimpleNamespace(theme=Theme(), backend=backend or Backend(), engine=QQmlApplicationEngine(), errors=[])
    ctx.theme.intro = False
    ctx.backend._demo_engine.error_rate = 0      # la Demo simula l'1% di timeout: qui servono risposte sicure
    ctx.engine.warnings.connect(lambda ws: ctx.errors.extend(w.toString() for w in ws))
    for name, obj in (("theme", ctx.theme), ("backend", ctx.backend), ("bacnet", ctx.backend.bacnet)):
        ctx.engine.rootContext().setContextProperty(name, obj)
    ctx.engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    ctx.win = ctx.engine.rootObjects()[0]
    ctx.win.setProperty("width", width)
    ctx.win.setProperty("height", height)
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


def go(ctx, page):
    from PySide6.QtCore import QMetaObject, Q_ARG
    QMetaObject.invokeMethod(ctx.win, "go", Q_ARG("QVariant", page))
    assert until(lambda: ctx.win.property("page") == page)


# 7.22: nella suite intera PySide a volte restituisce fra i figli un vecchio involucro Python di
# un altro tipo (un QMetaObject: un indirizzo di memoria liberato e riusato), e la prova cadeva su
# `objectName`. Le visite dell'albero tengono solo gli elementi veri (`hasattr(c, "childItems")`).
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


def texts_containing(ctx, part):
    return [t for t in items(ctx, lambda n: n.inherits("QQuickText") and n.isVisible()
                             and part in str(n.property("text") or ""))]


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


def key(ctx, code, modifiers=None, text=""):
    """Un tasto vero alla finestra (all'elemento che ha il fuoco)."""
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    modifiers = modifiers or Qt.NoModifier
    for event in (QEvent.KeyPress, QEvent.KeyRelease):
        QCoreApplication.sendEvent(ctx.win, QKeyEvent(event, code, modifiers, text))
    spin(0.05)


def focused(ctx):
    return ctx.win.activeFocusItem()


def shot(ctx, path):
    """Schermata della finestra (per guardarla, non per confrontarla)."""
    spin(0.2)
    ctx.win.grabWindow().save(str(path))


def own_errors(ctx):
    return [e for e in ctx.errors if ".qml" in e]
