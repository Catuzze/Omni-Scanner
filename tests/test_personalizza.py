"""7.13 Personalizza: pagine della barra laterale e schede delle pagine come le vuole l'utente.

- frontend/layout_prefs.py (backend.layout): cosa resta salvato, e il ripristino;
- la barra laterale: pagine nascoste e riordinate, Alt+N secondo l'ordine che si vede,
  almeno una pagina per sezione;
- le schede (Card con cardKey): nascoste (in modifica si vedono, sbiadite), compresse,
  spostate fra le sorelle; l'ordine torna alla riapertura e "Ripristina" lo rimette com'era;
- 7.13.1: le schede allungate trascinando il bordo in basso (la pagina scorre di altrettanto) e
  il Log aperto, alzato trascinando il bordo in alto.
Le impostazioni (QSettings) finiscono in una cartella temporanea.
"""
import os
import time
from pathlib import Path

import pytest

QML = Path(__file__).resolve().parents[1] / "frontend" / "qml"


@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_personalizza")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def settings(qt_app):
    from PySide6.QtCore import QSettings
    QSettings().clear()
    return QSettings()


def until(condition, timeout=5.0):
    """Aspetta che la condizione sia vera (il ridisegno arriva quando arriva: sul runner Windows
    un tempo fisso a volte non basta). True se lo diventa entro timeout."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        spin(0.05)
    return bool(condition())


def spin(seconds=0.2):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


@pytest.fixture
def qml(settings):
    from types import SimpleNamespace
    from PySide6.QtQml import QQmlApplicationEngine
    from frontend.backend import Backend
    from frontend.theme import Theme
    ctx = SimpleNamespace(theme=Theme(), backend=Backend(), engine=QQmlApplicationEngine(), errors=[])
    ctx.theme.intro = False
    ctx.engine.warnings.connect(lambda ws: ctx.errors.extend(w.toString() for w in ws))
    ctx.engine.rootContext().setContextProperty("theme", ctx.theme)
    ctx.engine.rootContext().setContextProperty("backend", ctx.backend)
    ctx.engine.rootContext().setContextProperty("bacnet", ctx.backend.bacnet)
    yield ctx
    from PySide6.QtCore import QCoreApplication, QEvent
    for obj in [*ctx.engine.rootObjects(), ctx.engine]:
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.backend.shutdown()
    spin(0.1)


def load(ctx):
    from PySide6.QtCore import QUrl
    ctx.engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    assert ctx.engine.rootObjects(), ctx.errors
    win = ctx.engine.rootObjects()[-1]
    # 7.13.1: le pagine si costruiscono in sottofondo dopo il primo fotogramma; quella che si
    # apre con go() si finisce subito: i test aprono le pagine che guardano
    spin(0.3)
    return win


def value(v):
    return v.toVariant() if hasattr(v, "toVariant") else v


def call(obj, name, *args):
    from PySide6.QtCore import Q_ARG, QMetaObject
    QMetaObject.invokeMethod(obj, name, *[Q_ARG("QVariant", a) for a in args])
    spin(0.15)


def card(win, key):
    from PySide6.QtQuick import QQuickItem
    found = [i for i in win.findChildren(QQuickItem) if i.property("cardKey") == key]
    assert found, key
    return found[0]


def child_index(item):
    return item.parentItem().childItems().index(item)


def own_errors(ctx):
    return [e for e in ctx.errors if any(n in e for n in ("Card.qml", "arrange.js", "Main.qml", "Sidebar.qml"))]


# ------------------------------------------------------------------ preferenze
def test_le_preferenze_restano_e_si_ripristinano(settings):
    from frontend.layout_prefs import LayoutPrefs
    a = LayoutPrefs()
    assert not a.customized
    start = a.revision
    a.setCardHidden("tools/timesync", True)
    a.setCardCollapsed("reader/params", True)
    a.setGroupOrder("tools/routers|tools/timesync", ["tools/timesync", "tools/routers"])
    a.setPageHidden("modbus", "monitor", True)
    a.setPageOrder("modbus", ["bus", "scan"])
    assert a.revision == start + 5
    b = LayoutPrefs()                                          # come alla riapertura
    assert b.customized and b.cardHidden("tools/timesync") and b.cardCollapsed("reader/params")
    assert b.groupOrder("tools/routers|tools/timesync") == ["tools/timesync", "tools/routers"]
    assert b.hiddenPages("modbus") == ["monitor"] and b.pageOrder("modbus") == ["bus", "scan"]
    b.setCardCollapsed("reader/params", False)
    assert not b.cardCollapsed("reader/params")
    b.resetPage("tools")                                       # solo le schede di Strumenti
    assert not b.cardHidden("tools/timesync") and b.groupOrder("tools/routers|tools/timesync") == []
    assert b.hiddenPages("modbus") == ["monitor"]
    b.resetSection("modbus")
    assert b.hiddenPages("modbus") == [] and not b.customized
    b.setCardHidden("scan/devices", True)
    b.resetAll()
    assert not b.customized and not LayoutPrefs().cardHidden("scan/devices")


# ------------------------------------------------------------------ barra laterale
def test_pagine_nascoste_e_riordinate(qml):
    win = load(qml)
    lay = qml.backend.layout
    keys = lambda: [p["key"] for p in value(win.property("visiblePages"))]
    assert keys() == ["scan", "reader", "monitor", "server", "bus", "sniffer", "mbexplore", "diagnosis"]
    lay.setPageHidden("modbus", "monitor", True)
    spin()
    assert "monitor" not in keys()
    call(win, "goLocal", 2)                                    # Alt+3: la terza che si vede
    assert win.property("page") == 4                           # Server
    lay.setPageOrder("modbus", ["diagnosis", "scan"])
    spin()
    assert keys()[:2] == ["diagnosis", "scan"]
    call(win, "goLocal", 0)
    assert win.property("page") == 7                           # Diagnosi linea
    lay.setEditing(True)
    spin()
    assert len(value(win.property("sidebarPages"))) == 8      # in modifica anche le nascoste
    call(win, "movePage", 0, 1)                                # su e giu' fra tutte
    assert [p["key"] for p in value(win.property("arrangedPages"))][:2] == ["scan", "diagnosis"]
    for key in ("scan", "reader", "server", "bus", "sniffer", "mbexplore"):
        lay.setPageHidden("modbus", key, True)
    spin()
    assert keys() == ["diagnosis"]
    index = [p["key"] for p in value(win.property("arrangedPages"))].index("diagnosis")
    call(win, "togglePage", index)                             # l'ultima resta
    assert keys() == ["diagnosis"]
    lay.setEditing(False)
    assert not own_errors(qml), own_errors(qml)


# ------------------------------------------------------------------ schede
def test_schede_nascoste_compresse_e_spostate(qml):
    win = load(qml)
    lay = qml.backend.layout
    call(win, "go", win.property("pageBacnetTools"))
    routers, timesync = card(win, "tools/routers"), card(win, "tools/timesync")
    assert routers.parentItem() == timesync.parentItem()
    assert child_index(routers) < child_index(timesync)

    lay.setCardHidden("tools/timesync", True)
    assert until(lambda: not timesync.isVisible())
    lay.setEditing(True)
    assert until(lambda: timesync.isVisible() and timesync.property("opacity") == pytest.approx(0.5))
    lay.setCardHidden("tools/timesync", False)

    assert until(lambda: routers.property("siblings") == 2 and routers.property("place") == 0)
    call(routers, "move", 1)                                   # giu' di un posto
    assert until(lambda: child_index(timesync) < child_index(routers))
    assert lay.groupOrder("tools/routers|tools/timesync") == ["tools/timesync", "tools/routers"]
    lay.setEditing(False)

    call(win, "go", 2)                                         # Lettura registri
    params = card(win, "reader/params")
    full = params.height()
    lay.setCardCollapsed("reader/params", True)
    assert until(lambda: params.property("collapsed") and params.height() < min(90, full))   # resta il nome
    lay.setCardCollapsed("reader/params", False)
    assert until(lambda: not params.property("collapsed") and params.height() == pytest.approx(full, abs=2))

    # alla riapertura l'ordine resta; Ripristina la pagina lo rimette com'era
    win2 = load(qml)
    call(win2, "go", win2.property("pageBacnetTools"))
    spin(0.3)
    r2, t2 = card(win2, "tools/routers"), card(win2, "tools/timesync")
    assert until(lambda: child_index(t2) < child_index(r2))
    call(win2, "resetCurrentPage")
    assert until(lambda: child_index(r2) < child_index(t2) and child_index(routers) < child_index(timesync))
    assert not lay.customized
    assert not own_errors(qml), own_errors(qml)


# ------------------------------------------------------------------ 7.13.1: altezze
def test_le_altezze_restano_e_si_ripristinano(settings):
    from frontend.layout_prefs import LayoutPrefs
    a = LayoutPrefs()
    a.previewCardHeight("reader/table", 600, 420, "")           # mentre si trascina: non si salva
    assert a.cardHeight("reader/table") == 600 and LayoutPrefs().cardHeight("reader/table") == 0
    a.setCardHeight("reader/table", 600, 420, "reader/detail|reader/table")
    a.setCardHidden("reader/table", True)                       # le altre scelte della scheda restano
    a.setPanelHeight("log", 340)
    b = LayoutPrefs()
    assert (b.cardHeight("reader/table"), b.cardBase("reader/table")) == (600, 420)
    assert b.cardRow("reader/table") == "reader/detail|reader/table" and b.cardHidden("reader/table")
    assert b.panelHeight("log") == 340 and b.customized
    b.setCardHeight("reader/table", 400, 420, "")               # piu' bassa di prima: com'era
    assert b.cardHeight("reader/table") == 0 and b.cardRow("reader/table") == "" and b.cardHidden("reader/table")
    b.setCardHeight("scan/devices", 700, 500, "")
    b.resetPage("scan")
    assert b.cardHeight("scan/devices") == 0 and b.panelHeight("log") == 340
    b.resetAll()
    assert LayoutPrefs().panelHeight("log") == 0 and not LayoutPrefs().customized


def mouse(win, kind, point):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    point = QPointF(point)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    QCoreApplication.sendEvent(win, QMouseEvent(kind, point, win.mapToGlobal(point), button, held, Qt.NoModifier))
    spin(0.03)


def drag(win, item, dy):
    """Preme a meta' della maniglia, scende (o sale) di dy pixel a passi e rilascia."""
    from PySide6.QtCore import QEvent, QPointF
    start = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    mouse(win, QEvent.MouseButtonPress, start)
    steps = 8
    for i in range(1, steps + 1):
        mouse(win, QEvent.MouseMove, start + QPointF(0, dy * i / steps))
    mouse(win, QEvent.MouseButtonRelease, start + QPointF(0, dy))
    spin(0.2)


def double_click(win, item):
    from PySide6.QtCore import QEvent, QPointF
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonPress,
                 QEvent.MouseButtonDblClick, QEvent.MouseButtonRelease):
        mouse(win, kind, point)
    spin(0.2)


def named(win, name):
    from PySide6.QtQuick import QQuickItem
    found = [i for i in win.findChildren(QQuickItem) if i.objectName() == name]
    assert found, name
    return found[0]


def page_of(item):
    while item is not None and item.property("growthHost") is not True:
        item = item.parentItem()
    return item


def test_schede_allungate_trascinando(qml):
    win = load(qml)
    win.setProperty("width", 1400)
    win.setProperty("height", 900)
    lay = qml.backend.layout
    call(win, "go", 2)                                         # Lettura registri
    spin(0.3)
    params, table, detail = card(win, "reader/params"), card(win, "reader/table"), card(win, "reader/detail")
    page = page_of(table)
    p0, t0, view = params.height(), table.height(), page.height()
    assert page.property("contentHeight") == pytest.approx(view, abs=1)        # niente da scorrere

    drag(win, named(win, "cardGrip_reader/params"), 150)       # i parametri si allungano di 150
    assert until(lambda: params.height() == pytest.approx(p0 + 150, abs=2)), params.height()
    assert table.height() == pytest.approx(t0, abs=2)          # le altre schede non cambiano
    assert page.property("contentHeight") == pytest.approx(view + 150, abs=2)  # e la pagina scorre
    assert page.property("contentY") == 0                      # lontano dal fondo: non scorre da sola
    assert lay.cardHeight("reader/params") == pytest.approx(p0 + 150, abs=2)
    assert lay.cardBase("reader/params") == pytest.approx(p0, abs=1)
    assert lay.cardRow("reader/params") == ""

    call(win, "go", 3)                                         # su un'altra pagina non conta
    assert page.property("extraHeight") == 0
    call(win, "go", 2)
    assert until(lambda: page.property("extraHeight") == pytest.approx(150, abs=2))

    double_click(win, named(win, "cardGrip_reader/params"))    # doppio clic: com'era
    assert lay.cardHeight("reader/params") == 0
    assert until(lambda: params.height() == pytest.approx(p0, abs=2) and page.property("extraHeight") == 0)

    # affiancate: la riga e' alta quanto la piu' alta, la pagina si allunga di quella
    row = "reader/detail|reader/table"
    lay.setCardHeight("reader/table", int(t0) + 100, int(t0), row)
    lay.setCardHeight("reader/detail", int(t0) + 60, int(t0), row)
    assert until(lambda: table.height() == pytest.approx(t0 + 100, abs=2)
                 and detail.height() == pytest.approx(t0 + 100, abs=2)), (table.height(), detail.height())
    assert page.property("extraHeight") == pytest.approx(100, abs=1)
    assert own_errors(qml) == [], own_errors(qml)


def test_un_clic_sulla_maniglia_non_cambia_niente(qml):
    win = load(qml)
    lay = qml.backend.layout
    call(win, "go", 2)
    spin(0.3)
    drag(win, named(win, "cardGrip_reader/params"), 1)         # meno di 3 pixel: un clic
    assert lay.cardHeight("reader/params") == 0 and not lay.customized


def test_il_log_si_alza_trascinando(qml):
    win = load(qml)
    win.setProperty("height", 900)
    lay = qml.backend.layout
    from PySide6.QtQuick import QQuickItem
    panel = [i for i in win.findChildren(QQuickItem) if i.property("savedHeight") is not None][0]
    panel.setProperty("expanded", True)
    assert until(lambda: panel.height() == pytest.approx(220, abs=1))       # dopo l'animazione
    h0 = panel.height()
    drag(win, named(win, "logGrip"), -120)                    # il bordo in alto sale di 120
    assert until(lambda: panel.height() == pytest.approx(h0 + 120, abs=2))
    assert lay.panelHeight("log") == pytest.approx(h0 + 120, abs=2)
    drag(win, named(win, "logGrip"), -5000)                   # al massimo il 70% dello spazio
    assert panel.height() <= panel.property("maxHeight") + 1
    double_click(win, named(win, "logGrip"))
    assert until(lambda: lay.panelHeight("log") == 0 and panel.height() == pytest.approx(220, abs=1))
    assert [e for e in qml.errors if "LogPanel.qml" in e] == []


def test_allungando_in_fondo_la_pagina_scorre_da_sola(qml):
    """7.13.2: con il mouse fermo in fondo alla vista la pagina scorre e la scheda segue."""
    from PySide6.QtCore import QEvent, QPointF
    win = load(qml)
    win.setProperty("width", 1400)
    win.setProperty("height", 900)
    lay = qml.backend.layout
    call(win, "go", 2)
    spin(0.3)
    table = card(win, "reader/table")
    page = page_of(table)
    grip = named(win, "cardGrip_reader/table")
    t0 = table.height()
    start = grip.mapToScene(QPointF(grip.width() / 2, grip.height() / 2))
    bottom = page.mapToScene(QPointF(0, page.height())).y()
    mouse(win, QEvent.MouseButtonPress, start)
    target = QPointF(start.x(), bottom + 20)                    # oltre il fondo della vista
    for i in range(1, 9):
        mouse(win, QEvent.MouseMove, start + (target - start) * (i / 8))
    spin(1.0)                                                   # mouse fermo: scorre da solo
    assert page.property("contentY") > 100, page.property("contentY")
    # si misura a mouse rilasciato: mentre scorre, fra un passo e il ridisegno la scheda e'
    # indietro di un passo (sullo schermo no: altezza e scorrimento vanno nello stesso fotogramma)
    mouse(win, QEvent.MouseButtonRelease, target)
    edge = lambda: grip.mapToScene(QPointF(0, grip.height() / 2)).y()       # noqa: E731
    assert until(lambda: edge() == pytest.approx(target.y(), abs=3)), edge()  # il bordo sotto il mouse
    scrolled = page.property("contentY")
    assert table.height() == pytest.approx(t0 + (target.y() - start.y()) + scrolled, abs=3)
    assert lay.cardHeight("reader/table") == pytest.approx(table.height(), abs=3)
    assert own_errors(qml) == [], own_errors(qml)
