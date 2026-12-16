"""7.22: pagine in una finestra a parte (richiesta dell'utente: "dare la possibilita' di sganciare
le varie schede dell'app, cosi' da tenere per esempio traffico di rete e BACnet assieme";
"creati una suite e falla per tutte").

Ogni pagina (Panoramica compresa) si apre in una finestra sua (DetachedWindow.qml): la pagina si
sposta, non si duplica, e chiudendo la finestra torna al suo posto. Le prove, sulla finestra vera:
- tutte le pagine si staccano e tornano, sono le stesse (non ricostruite) e senza errori QML;
- alla misura minima della finestra staccata i pulsanti di ogni pagina stanno nella finestra, e
  la pagina e' larga almeno quanto nella finestra principale a 1180 px con Personalizza aperto;
- nella finestra principale resta il posto con "Mostra la finestra" e "Riporta qui"; aprire una
  pagina staccata (barra, palette, collegamenti delle pagine) porta davanti la sua finestra;
- la X della finestra la riporta; chiudendo l'app le finestre si chiudono e restano ricordate,
  con la posizione, e si riaprono all'avvio (fuori da ogni schermo: accanto alla principale);
- messaggi, popup, zoom, Personalizza e stato della sezione nella finestra della pagina;
- barra laterale (pulsante e menu del tasto destro), scorciatoie, palette, inglese.
"""
import json
import os

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtQuick import QQuickItem

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_backend_e2e import app  # noqa: E402,F401

# tutte le pagine dell'app: indice (Main.qml), chiave della voce, titolo
PAGES = [
    (0, "overview", "Panoramica"), (1, "scan", "Scansione"), (2, "reader", "Lettura registri"),
    (3, "monitor", "Monitor"), (4, "server", "Server"), (5, "bus", "Traffico bus"),
    (6, "mbexplore", "Esplora dispositivo"), (7, "diagnosis", "Diagnosi linea"),
    (9, "bnexplore", "Esplora"), (10, "cov", "Monitor COV"), (11, "alarms", "Allarmi"),
    (12, "tools", "Strumenti"), (13, "traffic", "Traffico"), (14, "sim", "Simulatore"),
    (15, "scanner", "Scanner IP"), (16, "capture", "Cattura"), (17, "activity", "Attività"),
    (18, "sniffer", "Ascolto bus"),
]


# ------------------------------------------------------------------ strumenti
RETURNS = {"sectionOf", "sectionPages", "arranged"}


def call(ctx, name, *args):
    """Una funzione di Main.qml (le funzioni QML vogliono tutti gli argomenti). Il risultato solo
    per quelle che danno testi o elenchi: una finestra restituita a Python PySide se la prende e,
    buttato via il risultato, la distrugge (sotto i piedi della pagina)."""
    from PySide6.QtCore import QMetaObject, Q_ARG, Q_RETURN_ARG
    arity = {"detach": 2, "attach": 2}.get(name, len(args))
    args = [Q_ARG("QVariant", a) for a in list(args) + [None] * (arity - len(args))]
    if name in RETURNS:
        return QMetaObject.invokeMethod(ctx.win, name, Q_RETURN_ARG("QVariant"), *args)
    QMetaObject.invokeMethod(ctx.win, name, *args)


def flush():
    from PySide6.QtCore import QCoreApplication, QEvent
    from tests.finestra import spin
    spin(0.05)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    spin(0.05)


def windows(ctx):
    """Le finestre staccate aperte, per indice di pagina."""
    # topLevelWindows e non findChildren(QQuickWindow): in PySide quello passa da Python per ogni
    # oggetto dell'app (quasi 3 s a chiamata)
    from PySide6.QtGui import QGuiApplication
    return {w.property("pageIndex"): w for w in QGuiApplication.topLevelWindows()
            if w.objectName() == "detachedWindow" and w.isVisible()}


def detached(ctx):
    value = ctx.win.property("detachedPages")
    return sorted(int(i) for i in (value.toVariant() if hasattr(value, "toVariant") else value))


def tree(root):
    found, todo = [], [root]
    while todo:
        node = todo.pop()
        found.append(node)
        todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
    return found


def host(ctx, index):
    """Il contenitore della pagina, ovunque sia: resta figlio (QObject) del suo posto nella
    finestra principale anche quando si disegna nella finestra staccata."""
    from PySide6.QtQuick import QQuickItem
    for node in ctx.win.findChildren(QQuickItem, "pageHost"):
        if node.property("pageIndex") == index:
            return node
    raise AssertionError(f"pagina {index} non trovata")


def page_object(ctx, index):
    """La pagina vera (l'elemento costruito dal Loader; la Panoramica e' gia' lei)."""
    from tests.finestra import until
    h = host(ctx, index)
    if index == 0:
        return h.childItems()[0]
    loader = []

    def find():
        # host -> ScrollPage -> contenuto -> holder -> Loader: pochi livelli, senza scendere
        # dentro la pagina (l'albero intero e' grande e lento da Python)
        level, loader[:] = [h], []
        for _ in range(5):
            level = [c for n in level for c in n.childItems()]
            loader.extend(n for n in level if n.inherits("QQuickLoader") and n.property("pageIndex") == index)
        return loader and loader[0].property("item") is not None
    assert until(find), f"pagina {index} non costruita"
    return loader[0].property("item")


def in_window(node, window):
    """L'elemento sta in quella finestra. Non con node.window(): PySide si prende la finestra
    restituita e, buttato via il risultato, la distrugge (la finestra principale spariva). Per lo
    stesso motivo la finestra di cui si guarda il contenuto (w.contentItem()) resta in una
    variabile finche' serve: un `windows(ctx)[i].contentItem()` da solo invalida il contenuto."""
    while node.parentItem() is not None:
        node = node.parentItem()
    return node == window.contentItem()


def named_in(root, name):
    return [n for n in tree(root) if n.objectName() == name and n.isVisible()]


def send_click(window, node, button=None):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from tests.finestra import spin
    button = button or Qt.LeftButton
    spin(0.1)
    pos = node.mapToScene(QPointF(node.width() / 2, node.height() / 2))
    for event, buttons in ((QEvent.MouseButtonPress, button), (QEvent.MouseButtonRelease, Qt.NoButton)):
        QCoreApplication.sendEvent(window, QMouseEvent(event, pos, pos, button, buttons, Qt.NoModifier))
    spin(0.1)


def hover(window, node):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from tests.finestra import spin
    pos = node.mapToScene(QPointF(node.width() / 2, node.height() / 2))
    for p in (QPointF(pos.x() - 3, pos.y()), pos):
        QCoreApplication.sendEvent(window, QMouseEvent(QEvent.MouseMove, p, p, Qt.NoButton, Qt.NoButton, Qt.NoModifier))
        spin(0.05)


def send_key(window, code, modifiers=None):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from tests.finestra import spin
    modifiers = modifiers or Qt.NoModifier
    for event in (QEvent.KeyPress, QEvent.KeyRelease):
        QCoreApplication.sendEvent(window, QKeyEvent(event, code, modifiers, ""))
    spin(0.1)


def activate(window):
    """Le scorciatoie valgono nella finestra attiva (dopo uno stacco e' attiva quella nuova)."""
    from tests.finestra import until
    window.requestActivate()
    assert until(lambda: window.isActive())


def saved(ctx):
    return json.loads(ctx.backend.setting("ui/detachedPages") or "[]")


def started(ctx):
    from tests.finestra import until
    assert until(lambda: ctx.win.property("pagesStarted"))
    assert until(lambda: ctx.win.property("detachedRestored"))


@pytest.fixture(scope="module")
def shared(app, tmp_path_factory):
    """Una finestra per le prove che lasciano tutto com'era (piu' veloce: le pagine sono 22)."""
    from tests.finestra import close_window, open_window
    mp = pytest.MonkeyPatch()
    ctx = open_window(tmp_path_factory.mktemp("staccate"), mp)
    started(ctx)
    yield ctx
    call(ctx, "attachAll")
    close_window(ctx)
    mp.undo()


@pytest.fixture
def ui(shared):
    """La finestra comune, rimessa a posto dopo ogni prova."""
    from tests.finestra import own_errors
    shared.errors.clear()
    yield shared
    call(shared, "attachAll")
    shared.win.setProperty("zoom", 1.0)
    flush()
    assert not detached(shared)
    assert not own_errors(shared), own_errors(shared)


@pytest.fixture
def fresh(app, tmp_path, monkeypatch):
    """Una finestra sua, per le prove che la chiudono o la riaprono."""
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    started(ctx)
    yield ctx
    close_window(ctx)


# ------------------------------------------------------------------ ogni pagina
@pytest.mark.parametrize("index,key,title", PAGES, ids=[p[1] for p in PAGES])
def test_ogni_pagina_si_stacca_e_torna(ui, index, key, title):
    from tests.finestra import go, until
    go(ui, 1 if index != 1 else 2)
    main_page = ui.win.property("page")
    before = page_object(ui, index)
    call(ui, "detach", index)
    assert until(lambda: index in windows(ui))
    w = windows(ui)[index]
    assert detached(ui) == [index]
    # la stessa pagina (non una copia ricostruita), dentro la finestra nuova e larga quanto lei
    h = host(ui, index)
    assert in_window(h, w)
    assert page_object(ui, index) is before
    assert until(lambda: h.width() > 600 and h.height() > 300)
    assert w.property("title").startswith(title + " - ")
    assert w.property("pageKey") == key
    assert ui.win.property("page") == main_page            # la principale resta dov'era
    # aprire la pagina (barra, palette, collegamenti) porta davanti la sua finestra
    call(ui, "go", index)
    assert ui.win.property("page") == main_page
    # la riga della barra laterale lo sa
    section = call(ui, "sectionOf", index)
    if section:
        rows = call(ui, "arranged", section, call(ui, "sectionPages", section))
        rows = rows.toVariant() if hasattr(rows, "toVariant") else rows
        assert [r["key"] for r in rows if r["detached"]] == [key]
    # e torna
    call(ui, "attach", index)
    flush()
    assert index not in windows(ui) and not detached(ui)
    assert in_window(host(ui, index), ui.win)
    assert page_object(ui, index) is before
    assert saved(ui) == []


@pytest.mark.parametrize("index,key,title", PAGES, ids=[p[1] for p in PAGES])
def test_alla_misura_minima_la_pagina_sta_nella_finestra(ui, index, key, title):
    """Finestra staccata alla misura minima (880x480): la pagina e' larga almeno come nella
    principale a 1180 px con Personalizza aperto (la misura per cui sono impaginate tutte) e
    nessun pulsante esce dal bordo della finestra."""
    from PySide6.QtCore import QPointF
    from tests.finestra import go, spin, until
    # la larghezza della pagina nella principale alla misura minima con Personalizza aperto
    ui.win.setProperty("width", 1180)
    ui.win.setProperty("height", 600)
    ui.backend.layout.setEditing(True)
    try:
        go(ui, index)
        main_width = []
        assert until(lambda: main_width.__setitem__(slice(None), [host(ui, index).width()]) or
                     main_width[0] < 1180 - 300 - 40)
        spin(0.2)
        main_width = host(ui, index).width()
    finally:
        ui.backend.layout.setEditing(False)
        ui.win.setProperty("width", 1440)
        ui.win.setProperty("height", 900)
    go(ui, 1 if index != 1 else 2)
    call(ui, "detach", index)
    assert until(lambda: index in windows(ui))
    w = windows(ui)[index]
    assert (w.property("minimumWidth"), w.property("minimumHeight")) == (880, 480)
    w.setProperty("width", 880)
    w.setProperty("height", 480)
    h = host(ui, index)
    assert until(lambda: abs(h.width() - (880 - 48)) < 1), h.width()
    assert h.width() >= main_width - 0.5, (h.width(), main_width)

    def outside():
        out = []
        for node in tree(h):
            if not (node.inherits("QQuickAbstractButton") and node.isVisible() and node.width() > 0):
                continue
            if any(a.inherits("QQuickFlickable") and a.property("contentWidth") > a.width() + 1
                   for a in ancestors(node)):
                continue                                  # dentro qualcosa che scorre di lato
            left = node.mapToScene(QPointF(0, 0)).x()
            right = node.mapToScene(QPointF(node.width(), 0)).x()
            if left < -0.5 or right > 880 + 0.5:
                out.append((node.property("text") or node.objectName(), round(left), round(right)))
        return out
    # si aspetta la condizione, non un tempo fisso (sul runner Windows l'impaginazione arriva tardi)
    until(lambda: not outside(), 8)
    assert not outside(), (outside(), safe_diagnosis(w, h))


def diagnosis(w, h):
    """Per capire un errore che si vede solo sul runner Windows: lo stato della finestra e la
    catena dei genitori del primo pulsante fuori, con le larghezze."""
    from PySide6.QtCore import QPointF
    info = {"exposed": w.isExposed(), "visible": w.isVisible(), "size": (w.width(), w.height()),
            "api": str(w.rendererInterface().graphicsApi()) if w.rendererInterface() else None,
            "grab_null": w.grabWindow().isNull()}
    from PySide6.QtGui import QFontInfo, QGuiApplication
    info["font"] = QFontInfo(QGuiApplication.font()).family()
    for node in tree(h):
        if not (node.inherits("QQuickAbstractButton") and node.isVisible() and node.width() > 0):
            continue
        if node.mapToScene(QPointF(node.width(), 0)).x() <= 880.5:
            continue
        chain = []
        for a in [node, *ancestors(node)]:
            chain.append((a.metaObject().className()[:28], a.objectName(), round(a.x()), round(a.width()),
                          round(a.implicitWidth())))
            if a is h:
                break
        info["chain"] = chain
        break
    return info


def safe_diagnosis(w, h):
    try:
        return json.dumps(diagnosis(w, h), default=str)      # testo: pytest non lo accorcia
    except Exception as exc:                              # la diagnosi non deve nascondere l'errore
        return repr(exc)


def ancestors(node):
    node = node.parentItem()
    while node is not None:
        yield node
        node = node.parentItem()


# ------------------------------------------------------------------ comportamento
def test_posto_vuoto_nella_principale(ui):
    """Staccata la pagina aperta, al suo posto una riga e due pulsanti: Mostra e Riporta qui."""
    from tests.finestra import go, named, until
    go(ui, 3)
    call(ui, "detach", 3)
    assert until(lambda: 3 in windows(ui))
    assert ui.win.property("page") == 3
    texts = [n.property("text") for n in tree(named(ui, "detachedPlaceholder")) if n.inherits("QQuickText")]
    assert "Monitor è in un'altra finestra" in texts
    send_click(ui.win, named(ui, "placeholderShow"))
    assert 3 in windows(ui)
    send_click(ui.win, named(ui, "placeholderReturn"))
    flush()
    assert not detached(ui) and in_window(host(ui, 3), ui.win)
    assert until(lambda: host(ui, 3).isVisible())


def test_sezione_con_l_ultima_pagina_fuori(ui):
    """Ctrl+2 con l'ultima pagina BACnet staccata apre nella principale la prima rimasta."""
    from tests.finestra import go
    go(ui, 13)
    go(ui, 1)
    call(ui, "detach", 13)
    call(ui, "switchSection", "bacnet")
    assert ui.win.property("section") == "bacnet"
    assert ui.win.property("page") == 9
    # tutte fuori: la sezione si apre sul posto vuoto della sua ultima pagina
    go(ui, 15)
    go(ui, 1)
    for i in (15, 16, 17):
        call(ui, "detach", i)
    call(ui, "switchSection", "network")
    assert ui.win.property("section") == "network" and ui.win.property("page") == 15


def test_la_x_riporta_la_pagina(ui):
    from tests.finestra import until
    call(ui, "detach", 13)
    assert until(lambda: 13 in windows(ui))
    assert [d["key"] for d in saved(ui)] == ["traffic"]
    windows(ui)[13].close()
    flush()
    assert not detached(ui) and 13 not in windows(ui)
    assert in_window(host(ui, 13), ui.win)
    assert saved(ui) == []


def test_finestra_propria(ui):
    """Non legata alla principale: ha il suo posto nella barra delle applicazioni e non si
    riduce a icona con lei (si mette su un altro schermo)."""
    from tests.finestra import until
    call(ui, "detach", 16)
    assert until(lambda: 16 in windows(ui))
    assert windows(ui)[16].transientParent() is None


def test_due_pagine_insieme(ui):
    """Il caso dell'utente: Traffico BACnet e Cattura fuori, Esplora BACnet nella principale."""
    from tests.finestra import go, until
    go(ui, 9)
    call(ui, "detach", 13)
    call(ui, "detach", 16)
    assert until(lambda: set(windows(ui)) == {13, 16})
    assert detached(ui) == [13, 16]
    assert in_window(host(ui, 9), ui.win) and host(ui, 9).isVisible()
    assert windows(ui)[13] is not windows(ui)[16]
    assert [d["key"] for d in saved(ui)] == ["traffic", "capture"]
    # un collegamento di un'altra pagina (Scanner IP -> pacchetti di un dispositivo) va nella
    # finestra della Cattura e la principale resta su Esplora
    call(ui, "showPackets", "10.0.0.5")
    assert ui.win.property("page") == 9


def page_toast(page):
    """Il nome del Toast che la pagina usa (il Toast non passa da QML a Python)."""
    from PySide6.QtQml import QQmlExpression, qmlContext
    value, error = QQmlExpression(qmlContext(page), page, "toast ? toast.objectName : ''").evaluate()
    assert not error
    return value


def test_messaggi_nella_finestra_della_pagina(ui):
    from tests.finestra import until
    reader = page_object(ui, 2)
    assert page_toast(reader) == "mainToast"
    call(ui, "detach", 2)
    assert until(lambda: 2 in windows(ui))
    w = windows(ui)[2]
    assert until(lambda: page_toast(reader) == "detachedToast")
    # i messaggi dell'app vanno nella finestra attiva
    activate(w)
    ui.backend.toast.emit("Prova", "success")
    toast = w.findChild(QQuickItem, "detachedToast")
    assert until(lambda: toast.property("opacity") > 0)
    call(ui, "attach", 2)
    flush()
    assert page_toast(reader) == "mainToast"


def test_popup_della_pagina_nella_sua_finestra(ui):
    """Il pannello Opzioni della Lettura si apre nella finestra staccata, non nella principale."""
    from tests.finestra import until
    call(ui, "detach", 2)
    assert until(lambda: 2 in windows(ui))
    w = windows(ui)[2]
    reader = page_object(ui, 2)
    from PySide6.QtCore import QObject
    panel = reader.findChild(QObject, "optionsPanel")
    assert panel is not None
    panel.setProperty("visible", True)
    try:
        assert until(lambda: panel.property("opened"))
        assert in_window(panel.property("contentItem"), w)
    finally:
        panel.setProperty("visible", False)


def test_zoom_anche_nella_finestra_staccata(ui):
    from tests.finestra import until
    call(ui, "detach", 5)
    assert until(lambda: 5 in windows(ui))
    w = windows(ui)[5]
    ui.win.setProperty("zoom", 1.25)       # (setZoom si ferma a quello che lo schermo finto permette)
    try:
        assert until(lambda: w.property("zoom") == 1.25)
        assert w.property("minimumWidth") == 1100 and w.property("minimumHeight") == 600
        root = named_in(w.contentItem(), "detachedZoomRoot")[0]
        assert root.property("scale") == 1.25
        # i popup in scala anche qui
        assert until(lambda: abs(w.property("popupLayer").property("scale") - 1.25) < 0.001)
    finally:
        ui.win.setProperty("zoom", 1.0)


def test_stato_della_sezione_nella_finestra(ui):
    from tests.finestra import until
    for index, expected in ((2, "Non connesso"), (13, "Fermo")):
        call(ui, "detach", index)
        assert until(lambda: index in windows(ui))
        w = windows(ui)[index]                   # tenuta: senza, PySide butta anche il contenuto
        pill = named_in(w.contentItem(), "detachedStatus")
        assert pill and pill[0].property("text") == expected
    call(ui, "detach", 16)                         # Rete: senza collegamento, niente pillola
    assert until(lambda: 16 in windows(ui))
    w = windows(ui)[16]
    assert not named_in(w.contentItem(), "detachedStatus")


def test_errore_di_collegamento_anche_nella_finestra(ui):
    from tests.finestra import until
    call(ui, "detach", 13)
    assert until(lambda: 13 in windows(ui))
    w = windows(ui)[13]
    root = w.contentItem()
    assert not named_in(root, "detachedErrorBar")
    b = ui.backend.bacnet
    b._error = "Porta 47808 occupata"
    b.stateChanged.emit()
    try:
        assert until(lambda: named_in(root, "detachedErrorBar"))
        assert named_in(root, "detachedErrorBar")[0].property("message") == "Porta 47808 occupata"
    finally:
        b._error = ""
        b.stateChanged.emit()
    assert until(lambda: not named_in(root, "detachedErrorBar"))


def test_personalizza_anche_nella_finestra(ui):
    from tests.finestra import until
    call(ui, "detach", 3)
    assert until(lambda: 3 in windows(ui))
    w = windows(ui)[3]
    root = w.contentItem()
    assert not named_in(root, "detachedCustomizeBar")
    ui.backend.layout.setEditing(True)
    try:
        assert until(lambda: named_in(root, "detachedCustomizeBar"))
    finally:
        ui.backend.layout.setEditing(False)


def test_riporta_dalla_finestra(ui):
    from tests.finestra import until
    call(ui, "detach", 10)
    assert until(lambda: 10 in windows(ui))
    w = windows(ui)[10]
    send_click(w, named_in(w.contentItem(), "detachedReturn")[0])
    flush()
    assert not detached(ui) and in_window(host(ui, 10), ui.win)


def test_scorciatoie(ui):
    """Ctrl+Shift+N stacca la pagina aperta; Ctrl+W nella finestra staccata la riporta."""
    from PySide6.QtCore import Qt
    from tests.finestra import go, until
    go(ui, 15)
    activate(ui.win)
    send_key(ui.win, Qt.Key_N, Qt.ControlModifier | Qt.ShiftModifier)
    assert until(lambda: 15 in windows(ui))
    w = windows(ui)[15]
    activate(w)
    send_key(w, Qt.Key_W, Qt.ControlModifier)
    flush()
    assert not detached(ui)


KEEP = []      # riferimenti tenuti: PySide invalida i figli di un oggetto Python buttato via


def nav_row(ctx, key):
    """La voce della barra laterale di una pagina (il delegate che contiene il suo pulsante). Si
    cerca ogni volta: cambiando l'elenco (una pagina staccata) le voci si ricreano."""
    nav = ctx.win.findChild(QQuickItem, "navList")
    content = nav.property("contentItem")
    KEEP[:] = [nav, content]
    for row in content.childItems():
        if any(c.objectName() == "pageWindow_" + key for c in tree(row)):
            return row
    raise AssertionError(key)


def window_button(ctx, key):
    return [n for n in tree(nav_row(ctx, key)) if n.objectName() == "pageWindow_" + key][0]


def test_barra_laterale_pulsante(ui):
    """Il pulsante della voce (al passaggio del mouse) apre la finestra; staccata resta in vista
    e la riporta."""
    from tests.finestra import go, until
    go(ui, 1)
    assert not window_button(ui, "monitor").isVisible()     # senza mouse sopra non c'e'
    hover(ui.win, nav_row(ui, "monitor"))
    assert until(lambda: window_button(ui, "monitor").isVisible())
    send_click(ui.win, window_button(ui, "monitor"))
    assert until(lambda: 3 in windows(ui))
    assert ui.win.property("page") == 1                      # il clic non apre la pagina qui
    hover(ui.win, ui.win.findChild(QQuickItem, "overviewButton"))
    assert until(lambda: window_button(ui, "monitor").isVisible())   # staccata resta in vista
    send_click(ui.win, window_button(ui, "monitor"))
    flush()
    assert not detached(ui)


def menu_items(ctx):
    root = ctx.win.contentItem()
    overlay = [c for c in root.childItems() if c.inherits("QQuickOverlay")][0]
    return [n for n in tree(overlay) if n.inherits("QQuickMenuItem") and n.isVisible()]


def test_barra_laterale_menu(ui):
    """Tasto destro su una voce: Apri in una finestra; poi Riporta nella finestra principale."""
    from PySide6.QtCore import Qt
    from tests.finestra import go, until
    go(ui, 9)
    send_click(ui.win, nav_row(ui, "alarms"), Qt.RightButton)
    assert until(lambda: len(menu_items(ui)) == 2)
    items = sorted(menu_items(ui), key=lambda m: m.mapToScene(QPointF(0, 0)).y())
    assert [m.property("text") for m in items] == ["Apri in una finestra", "Riporta nella finestra principale"]
    assert not items[1].property("enabled")
    send_click(ui.win, items[0])
    assert until(lambda: 11 in windows(ui))
    assert ui.win.property("page") == 9
    send_click(ui.win, nav_row(ui, "alarms"), Qt.RightButton)
    assert until(lambda: len(menu_items(ui)) == 2 and menu_items(ui)[0].property("enabled")
                 and menu_items(ui)[1].property("enabled"))
    items = sorted(menu_items(ui), key=lambda m: m.mapToScene(QPointF(0, 0)).y())
    assert [m.property("text") for m in items] == ["Mostra la finestra", "Riporta nella finestra principale"]
    send_click(ui.win, items[1])
    flush()
    assert not detached(ui)
    # anche la Panoramica
    send_click(ui.win, ui.win.findChild(QQuickItem, "overviewButton"), Qt.RightButton)
    assert until(lambda: len(menu_items(ui)) == 2)
    send_click(ui.win, sorted(menu_items(ui), key=lambda m: m.mapToScene(QPointF(0, 0)).y())[0])
    assert until(lambda: 0 in windows(ui))


def palette_titles(ctx):
    from PySide6.QtCore import QObject
    pal = ctx.win.findChild(QObject, "cmdPalette")
    cmds = pal.property("commands")
    cmds = cmds.toVariant() if hasattr(cmds, "toVariant") else cmds
    return [c["title"] for c in cmds]


def test_palette(ui):
    from tests.finestra import go, until
    go(ui, 7)
    assert "Apri questa pagina in una finestra" in palette_titles(ui)
    assert "Riporta tutte le pagine nella finestra principale" in palette_titles(ui)
    call(ui, "detachCurrent")
    assert until(lambda: 7 in windows(ui))
    assert "Mostra la finestra di questa pagina" in palette_titles(ui)
    call(ui, "detach", 6)
    assert until(lambda: set(windows(ui)) == {6, 7})
    call(ui, "attachAll")
    flush()
    assert not detached(ui)


def test_barra_laterale_menu_da_tastiera(ui):
    """Nell'elenco delle pagine (Tab) il tasto Menu apre lo stesso menu della voce scelta."""
    from PySide6.QtCore import Qt
    from tests.finestra import go, until
    go(ui, 15)
    activate(ui.win)
    nav = ui.win.findChild(QQuickItem, "navList")
    nav.forceActiveFocus()
    assert until(lambda: nav.hasActiveFocus())
    send_key(ui.win, Qt.Key_Down)                          # Scanner IP -> Cattura
    send_key(ui.win, Qt.Key_Menu)
    assert until(lambda: len(menu_items(ui)) == 2)
    send_click(ui.win, sorted(menu_items(ui), key=lambda m: m.mapToScene(QPointF(0, 0)).y())[0])
    assert until(lambda: 16 in windows(ui))


def test_titolo_in_inglese(ui):
    from tests.finestra import until
    call(ui, "detach", 13)
    assert until(lambda: 13 in windows(ui))
    w = windows(ui)[13]
    try:
        ui.backend.i18n.setLanguage("en")
        assert until(lambda: w.property("title").startswith("Traffic - "))
    finally:
        ui.backend.i18n.setLanguage("it")
    assert until(lambda: w.property("title").startswith("Traffico - "))


# ------------------------------------------------------------------ chiusura e riapertura
def test_chiudendo_l_app_restano_ricordate_e_si_riaprono(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window, until
    ctx = open_window(tmp_path, monkeypatch)
    started(ctx)
    try:
        call(ctx, "detach", 13, {"x": 40, "y": 30, "w": 900, "h": 520})
        call(ctx, "detach", 0)
        assert until(lambda: set(windows(ctx)) == {0, 13})
        w13 = windows(ctx)[13]
        assert (w13.x(), w13.y(), w13.width(), w13.height()) == (40, 30, 900, 520)
        # spostata: la posizione nuova si ricorda (dopo un attimo, non a ogni pixel)
        w13.setProperty("width", 960)
        assert until(lambda: [d.get("w") for d in saved(ctx) if d["key"] == "traffic"] == [960])
        others = list(windows(ctx).values())
        ctx.win.close()                                   # nessun lavoro non salvato: si chiude
        assert until(lambda: not ctx.win.isVisible())
        assert until(lambda: not any(w.isVisible() for w in others))
        assert sorted(d["key"] for d in saved(ctx)) == ["overview", "traffic"]
    finally:
        close_window(ctx)
    # riaperta l'app: le due pagine di nuovo fuori, la prima dov'era; la principale non resta sul
    # posto vuoto della Panoramica
    ctx = open_window(tmp_path, monkeypatch, clear=False)
    try:
        started(ctx)
        assert until(lambda: set(windows(ctx)) == {0, 13})
        w13 = windows(ctx)[13]
        assert (w13.x(), w13.y(), w13.width(), w13.height()) == (40, 30, 960, 520)
        assert ctx.win.property("page") != 0
        assert in_window(host(ctx, 13), w13)
        call(ctx, "attachAll")
        flush()
    finally:
        close_window(ctx)


def test_posizione_fuori_dagli_schermi(app, tmp_path, monkeypatch):
    """Ricordata su un monitor che non c'e' piu': si riapre accanto alla principale."""
    from tests.finestra import close_window, open_window, until
    ctx = open_window(tmp_path, monkeypatch)
    try:
        ctx.backend.setSetting("ui/detachedPages", json.dumps([
            {"key": "capture", "x": 5000, "y": 3000, "w": 900, "h": 600},
            {"key": "non-esiste", "x": 0, "y": 0, "w": 900, "h": 600},
            {"key": "bus", "x": 10, "y": 10, "w": 100, "h": 100}]))
        ctx.win.setProperty("detachedRestored", False)
        call(ctx, "restoreDetached")
        assert until(lambda: set(windows(ctx)) == {5, 16})
        w = windows(ctx)[16]
        assert (w.x(), w.y()) == (ctx.win.x() + 60, ctx.win.y() + 60)
        small = windows(ctx)[5]
        assert (small.width(), small.height()) == (880, 480)      # mai sotto la misura minima
        call(ctx, "attachAll")
        flush()
    finally:
        close_window(ctx)


def test_impostazione_rovinata(fresh):
    fresh.backend.setSetting("ui/detachedPages", "{non e' json")
    fresh.win.setProperty("detachedRestored", False)
    call(fresh, "restoreDetached")
    assert not detached(fresh)


def test_lavoro_non_salvato_la_finestra_si_chiude_senza_domande(fresh):
    """Chiudere una finestra staccata non perde niente (la pagina torna): nessuna domanda. La
    domanda resta per la chiusura dell'app, e le finestre staccate aspettano la risposta."""
    from tests.test_documenti_non_salvati import add_row
    from tests.finestra import named, spin, until
    add_row(fresh.backend)
    assert fresh.backend.unsavedDocuments
    call(fresh, "detach", 3)
    assert until(lambda: 3 in windows(fresh))
    windows(fresh)[3].close()
    flush()
    assert not detached(fresh) and not named_in(fresh.win.contentItem(), "unsavedCancel")
    call(fresh, "detach", 3)
    assert until(lambda: 3 in windows(fresh))
    w = windows(fresh)[3]
    fresh.win.close()
    spin(0.2)
    assert fresh.win.isVisible() and w.isVisible()
    send_click(fresh.win, named(fresh, "unsavedCancel"))
    assert fresh.win.isVisible() and w.isVisible() and detached(fresh) == [3]
