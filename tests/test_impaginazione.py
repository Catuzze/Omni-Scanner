"""Barre in alto e pagina Strumenti a tutte le larghezze della finestra (7.6.2).

Nella 7.6 "Condividi porta" ha allargato la barra BACnet: sotto i ~1500 px di
finestra "Avvia" usciva a destra (a 1366 quasi tutto), perche' la barra passava
alla forma stretta solo sotto una soglia fissa. E nella pagina Strumenti le due
colonne finivano a altezze diverse secondo la larghezza.

Main.qml vero con theme e backend veri, piattaforma offscreen, il font dell'app;
le impostazioni (QSettings) in una cartella temporanea.
"""
import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# dalla larghezza minima della finestra (Main.qml) a uno schermo Full HD
WIDTHS = list(range(1180, 1921, 20))


def spin(ms=0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + ms / 1000
    QCoreApplication.processEvents()
    while time.monotonic() < end:
        time.sleep(0.005)
        QCoreApplication.processEvents()


@pytest.fixture(scope="module")
def ui(tmp_path_factory):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from types import SimpleNamespace
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QUrl
    from PySide6.QtGui import QFont, QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_impaginazione")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    app = QGuiApplication.instance() or QGuiApplication([])
    import main_qt
    from frontend.backend import Backend
    from frontend.theme import Theme
    QSettings().clear()
    QSettings().setValue("app/section", "network")
    main_qt._load_fonts()
    font = QFont("Poppins")                  # come main_qt.main: le larghezze dei testi contano
    font.setPixelSize(13)
    font.setHintingPreference(QFont.PreferNoHinting)
    old_font = app.font()
    app.setFont(font)
    ctx = SimpleNamespace(theme=Theme(), backend=Backend(), engine=QQmlApplicationEngine())
    ctx.engine.rootContext().setContextProperty("theme", ctx.theme)
    ctx.engine.rootContext().setContextProperty("backend", ctx.backend)
    ctx.engine.rootContext().setContextProperty("bacnet", ctx.backend.bacnet)
    ctx.backend.i18n.attach(ctx.engine)
    ctx.engine.load(QUrl.fromLocalFile(str(ROOT / "frontend" / "qml" / "Main.qml")))
    ctx.win = ctx.engine.rootObjects()[0]
    ctx.win.setProperty("height", 900)
    spin(200)
    yield ctx
    ctx.backend.i18n.setLanguage("it")
    for obj in [*ctx.engine.rootObjects(), ctx.engine]:
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.backend.shutdown()
    spin(100)
    app.setFont(old_font)


def go(ui, page):
    from PySide6.QtCore import QMetaObject, Q_ARG
    QMetaObject.invokeMethod(ui.win, "go", Q_ARG("QVariant", ui.win.property(page) if isinstance(page, str) else page))
    spin(100)


def one(ui, class_prefix):
    from PySide6.QtQuick import QQuickItem
    found = [o for o in ui.win.findChildren(QQuickItem) if o.metaObject().className().startswith(class_prefix)]
    assert found, class_prefix
    return found[0]


def overlaps(bar):
    """Cosa esce dalla barra o finisce sopra l'elemento accanto, nella RowLayout della barra."""
    from PySide6.QtCore import QPointF
    row = next(c for c in bar.childItems() if c.metaObject().className() == "QQuickRowLayout")
    shown = sorted((c for c in row.childItems() if c.isVisible()), key=lambda c: c.x())
    problems = []
    for a, b in zip(shown, shown[1:]):
        if a.x() + a.width() > b.x() + 0.5:
            problems.append(f"{a.metaObject().className()} sopra {b.metaObject().className()}")
    last = shown[-1]
    right = last.mapToItem(bar, QPointF(last.width(), 0)).x()
    if right > bar.width() - 10:
        problems.append(f"{last.metaObject().className()} fuori dalla barra ({right:.0f} su {bar.width():.0f} px)")
    return problems


def check_widths(ui, bar):
    problems = {}
    for width in WIDTHS:
        ui.win.setProperty("width", width)
        spin()
        if found := overlaps(bar):
            problems[width] = found
    return problems



def test_panoramica_iniziale_anche_con_sezione_salvata(ui):
    assert ui.win.property("page") == 0
    assert ui.win.property("section") == "network"
    assert not one(ui, "ConnectionBar").isVisible()
    assert not one(ui, "BacnetBar").isVisible()


def test_panoramica_non_perde_ultima_pagina_per_sezione(ui):
    from PySide6.QtCore import QMetaObject, Q_ARG
    for page in (3, 10, 15):
        go(ui, page)
    for section, expected in (("modbus", 3), ("bacnet", 10), ("network", 15)):
        go(ui, 0)
        sidebar = one(ui, "Sidebar")
        assert sidebar.property("current") == -1
        assert sidebar.property("overviewActive")
        QMetaObject.invokeMethod(ui.win, "switchSection", Q_ARG("QVariant", section))
        spin()
        assert ui.win.property("page") == expected
        # Also reopens the current section from its global overview.
        go(ui, 0)
        QMetaObject.invokeMethod(ui.win, "switchSection", Q_ARG("QVariant", section))
        assert ui.win.property("page") == expected
    go(ui, 0)



def test_panoramica_collegamenti_e_indici_modbus(ui):
    from PySide6.QtCore import QMetaObject, Q_ARG, QObject
    pages = plain(ui.win.property("modbusPages"))
    assert [p["key"] for p in pages][5] == "sniffer"
    for index, page in enumerate(pages):
        QMetaObject.invokeMethod(ui.win, "switchSection", Q_ARG("QVariant", "modbus"))
        QMetaObject.invokeMethod(ui.win, "goLocal", Q_ARG("QVariant", index))
        assert ui.win.property("page") == page["page"]
    for section, page in (("Modbus", 7), ("Bacnet", 12), ("Network", 15)):
        go(ui, page)
        go(ui, 0)
        QMetaObject.invokeMethod(ui.win.findChild(QObject, "overview" + section), "openSection")
        assert ui.win.property("page") == page
    go(ui, 0)
    QMetaObject.invokeMethod(ui.win.findChild(QObject, "overviewBacnet"), "secondaryClicked")
    assert ui.win.property("page") == ui.win.property("pageBacnetTools")
    QMetaObject.invokeMethod(one(ui, "Sidebar"), "openOverview")
    assert ui.win.property("page") == 0


def plain(value):
    return value.toVariant() if hasattr(value, "toVariant") else value


def test_panoramica_azioni_rapide_e_verifiche_vanno_alla_pagina_giusta(ui):
    """7.18-beta1: con l'Assistente (pagina 8, tolto nella 7.25) le pagine BACnet e Rete erano scalate
    di uno, ma la Panoramica aveva i numeri vecchi: Ricerca BACnet apriva l'Assistente, Strumenti BBMD gli
    Allarmi, Cattura pacchetti lo Scanner IP, "Scanner IP" il Simulatore. Ora le pagine gliele
    passa Main.qml; qui si controllano per nome, non per numero."""
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    w = ui.win
    where = {}
    for pages, offset in (("modbusPages", 1), ("bacnetPages", w.property("bacnetOffset")),
                          ("networkPages", w.property("networkOffset"))):
        for i, page in enumerate(plain(w.property(pages))):
            where[page["key"]] = page.get("page", offset + i)
    go(ui, 0)
    overview = w.findChild(QObject, "overviewPage")
    assert [a["page"] for a in plain(overview.property("quickActions"))] == [
        where["scan"], where["bnexplore"], where["capture"], where["tools"]]
    for name, key in (("pageBacnetExplore", "bnexplore"), ("pageAlarms", "alarms"), ("pageTools", "tools"),
                      ("pageScanner", "scanner"), ("pageCapture", "capture"), ("pageActivity", "activity")):
        assert overview.property(name) == where[key], name
    # e un clic vero sulla scheda "Ricerca BACnet"
    todo, card = [w.contentItem()], None
    while todo and card is None:
        node = todo.pop()
        card = node if node.objectName() == "overviewQuick_1" else None
        todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
    assert card is not None
    pos = card.mapToScene(QPointF(card.width() / 2, card.height() / 2))
    for event, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
        QCoreApplication.sendEvent(w, QMouseEvent(event, pos, pos, Qt.LeftButton, buttons, Qt.NoModifier))
    spin(100)
    assert w.property("page") == where["bnexplore"]
    go(ui, 0)


def test_panoramica_dispositivi_aggiornati_e_indipendenti_dai_filtri(ui):
    from PySide6.QtCore import QObject
    b, n = ui.backend, ui.backend.network
    original_modbus, original_bacnet = list(b.devices.items), list(b.bacnet.devices.items)
    original_hosts = dict(n._all_rows)
    try:
        b.devices.replace([{"slave": i, "status": "OK", "response": "2 ms"} for i in range(1, 6)])
        b.bacnet.devices.replace([{"instance": 100, "name": "Regolatore", "address": "192.168.75.30"}])
        n._all_rows = {"192.168.76.2": {"evidence": "TCP"}, "192.168.76.10": {"evidence": "ICMP"}}
        n._render_hosts()
        n.filterHosts("192.168.76.10")
        go(ui, 0)
        rows = b.overviewDevices
        assert len(rows) == 6
        assert [r["key"] for r in rows if r["section"] == "modbus"] == ["1", "2", "3"]
        assert [r["key"] for r in rows if r["section"] == "network"] == ["192.168.76.2", "192.168.76.10"]
        assert n.hosts.count == 1
        b.bacnet.devices.update(0, {"name": "Nome aggiornato"})
        spin()
        assert next(r for r in b.overviewDevices if r["section"] == "bacnet")["name"] == "Nome aggiornato"
        assert not ui.win.findChild(QObject, "overviewGettingStarted").property("visible")
    finally:
        b.devices.replace(original_modbus)
        b.bacnet.devices.replace(original_bacnet)
        n._all_rows = original_hosts
        n.filterHosts("")
        spin()


def test_panoramica_attivita_recenti_pausa_filtro_e_svuota(ui):
    n = ui.backend.network
    original, recording = list(n._events), n.recording
    try:
        n._events.clear()
        n._recording = True
        for i in range(8):
            n.record("BACNET", "192.168.75.30", "info", str(i))
        n._render_activity()
        n.filterActivity("non-presente")
        assert n.activity.count == 0
        assert [r["detail"] for r in n.recentActivity] == ["7", "6", "5", "4", "3"]
        n.toggleRecording()
        n.record("BACNET", "", "error", "non registrata")
        assert n.recentActivity[0]["detail"] == "7"
        n.clearActivity()
        assert n.recentActivity == []
    finally:
        n._events.extend(original)
        n._recording = recording
        n.filterActivity("")
        n.changed.emit()


def test_panoramica_apre_dispositivo_modbus_e_host_rete(ui):
    from PySide6.QtCore import QObject, QMetaObject, Q_ARG
    go(ui, 0)
    overview = ui.win.findChild(QObject, "overviewPage")
    QMetaObject.invokeMethod(overview, "openDevice", Q_ARG(str, "modbus"), Q_ARG(str, "12"))
    assert ui.win.property("page") == 2
    assert ui.backend.readerFields["slave"] == "12"
    go(ui, 0)
    QMetaObject.invokeMethod(overview, "openDevice", Q_ARG(str, "network"), Q_ARG(str, "192.168.76.10"))
    assert ui.win.property("page") == ui.win.property("networkOffset")      # Scanner IP (15 dalla 7.18)
    assert ui.backend.network._filter == "192.168.76.10"
    ui.backend.network.filterHosts("")
    go(ui, 0)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_panoramica_stato_bbmd_dal_backend(ui, lang):
    from PySide6.QtCore import QObject
    ui.backend.i18n.setLanguage(lang)
    go(ui, 0)
    card = ui.win.findChild(QObject, "overviewBacnet")
    b = ui.backend.bacnet
    try:
        b._state, b.engine.bbmd = "running", "192.168.75.30:47808"
        for code, tone in ((None, "neutral"), (0, "success"), (-1, "warning"), (5, "danger")):
            b._fd_code = code
            b.stateChanged.emit()
            spin()
            assert card.property("secondaryStatus") == b.foreignStatus
            assert card.property("secondaryTone") == tone
        b.engine.bbmd = ""
        b.stateChanged.emit()
        spin()
        assert card.property("secondaryTone") == "neutral"
        assert card.property("secondaryStatus") in ("Non in uso", "Not in use")
    finally:
        b._state, b.engine.bbmd, b._fd_code = "stopped", "", None
        b.stateChanged.emit()


@pytest.mark.parametrize("lang", ["it", "en"])
def test_panoramica_card_intere_a_tutte_le_larghezze(ui, lang):
    from PySide6.QtCore import QObject, QPointF
    ui.backend.i18n.setLanguage(lang)
    go(ui, 0)
    overview = ui.win.findChild(QObject, "overviewPage")
    cards = [ui.win.findChild(QObject, n) for n in ("overviewModbus", "overviewBacnet", "overviewNetwork")]
    for width in (1180, 1366, 1440, 1920):
        ui.win.setProperty("width", width)
        ui.win.setProperty("height", 600)
        spin()
        for card in cards:
            p = card.mapToItem(overview, QPointF(0, 0))
            assert p.x() >= 0 and p.x() + card.width() <= overview.width() + 1
            for child in card.findChildren(QObject):
                if child.metaObject().className().startswith("AppButton"):
                    p = child.mapToItem(card, QPointF(0, 0))
                    assert p.y() + child.height() <= card.height() + 1
    ui.win.setProperty("height", 900)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_barra_bacnet_sempre_intera(ui, lang):
    ui.backend.i18n.setLanguage(lang)
    go(ui, "pageBacnetExplore")
    bar = one(ui, "BacnetBar")
    assert check_widths(ui, bar) == {}
    # con la finestra di partenza (1440) e a 1366 c'e' ancora l'indirizzo sotto lo stato
    for width in (1366, 1440):
        ui.win.setProperty("width", width)
        spin()
        assert not bar.property("narrow"), width
    ui.win.setProperty("width", 1920)
    spin()
    assert bar.property("showProtocol")


@pytest.mark.parametrize("lang", ["it", "en"])
def test_barra_bacnet_con_lo_stato_lungo_del_bbmd(ui, lang):
    """'BBMD: iscrizione rifiutata' e' la scritta piu' lunga dello stato."""
    ui.backend.i18n.setLanguage(lang)
    go(ui, "pageBacnetExplore")
    b = ui.backend.bacnet
    b._state, b.engine.bbmd, b._fd_code = "running", "10.0.0.1:47808", 5
    b.stateChanged.emit()
    try:
        assert "BBMD" in b.foreignStatus
        assert check_widths(ui, one(ui, "BacnetBar")) == {}
    finally:
        b._state, b.engine.bbmd, b._fd_code = "stopped", "", None
        b.stateChanged.emit()


@pytest.mark.parametrize("lang", ["it", "en"])
@pytest.mark.parametrize("mode", ["TCP", "RTU"])
def test_barra_modbus_sempre_intera(ui, lang, mode):
    from PySide6.QtCore import QObject
    ui.backend.i18n.setLanguage(lang)
    go(ui, 2)
    ui.win.findChild(QObject, "modeSeg").setProperty("current", mode)
    try:
        assert check_widths(ui, one(ui, "ConnectionBar")) == {}
    finally:
        ui.win.findChild(QObject, "modeSeg").setProperty("current", "TCP")


def status_pill(bar):
    from PySide6.QtQuick import QQuickItem
    return next(o for o in bar.findChildren(QQuickItem) if o.metaObject().className().startswith("Pill"))


def until(condition, timeout=3.0):
    """Aspetta la condizione invece di un tempo fisso: su Windows la finestra ridimensionata si
    impagina un passo dopo (build dell'etichetta v7.14.2: stato misurato a 67 px su 140)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        spin(20)
        if condition():
            return True
    return condition()


@pytest.mark.parametrize("lang", ["it", "en"])
@pytest.mark.parametrize("mode", ["TCP", "RTU"])
def test_barra_modbus_intera_anche_in_personalizza(ui, lang, mode):
    """7.14.2: con Personalizza la barra laterale e' piu' larga (300 px): alla finestra minima
    "Connesso" diventava "Conness…" e in RTU il pulsante finiva fuori dalla finestra."""
    from PySide6.QtCore import QObject
    ui.backend.i18n.setLanguage(lang)
    go(ui, 2)
    ui.win.findChild(QObject, "modeSeg").setProperty("current", mode)
    bar = one(ui, "ConnectionBar")
    try:
        for editing in (False, True):
            ui.backend.layout.setEditing(editing)
            for width in (1180, 1280, 1366):
                ui.win.setProperty("width", width)
                pill = status_pill(bar)
                # lo stato si legge intero, o non c'e' (solo con Personalizza alla finestra minima)
                whole = lambda: overlaps(bar) == [] and (pill.width() >= pill.property("fullWidth") - 0.5
                                                         if pill.isVisible() else editing and width == 1180)
                assert until(whole), (editing, width, overlaps(bar), pill.isVisible(), pill.width())
    finally:
        ui.backend.layout.setEditing(False)
        ui.win.findChild(QObject, "modeSeg").setProperty("current", "TCP")
        ui.win.setProperty("width", 1440)


@pytest.mark.parametrize("state", ["ferma", "continua", "pausa"])
@pytest.mark.parametrize("lang", ["it", "en"])
def test_parametri_della_lettura_interi(ui, lang, state):
    """7.18.1: con le frecce dei blocchi la riga dei parametri della Lettura usciva dalla scheda
    a 1180 px; con Personalizza aperto (barra laterale di 300 px) "Lettura continua" usciva gia'
    prima. Ogni elemento deve stare nella scheda, senza sovrapporsi, a tutte le larghezze.
    Correzione della 7.18.1: con la lettura continua attiva compaiono "Pausa" e "Ferma" (e in
    pausa "Riprendi lettura"): a 1180 px la riga usciva di 9 px, con Personalizza di 15. Si prova
    anche cosi', con la Demo collegata."""
    from PySide6.QtCore import QObject, QPointF
    ui.backend.i18n.setLanguage(lang)
    go(ui, 2)
    b = ui.backend
    row = ui.win.findChild(QObject, "readerParams")
    card = row.parentItem()
    while not card.metaObject().className().startswith("Card"):
        card = card.parentItem()

    def problems():
        shown = sorted((c for c in row.childItems() if c.isVisible() and c.width() > 0), key=lambda c: c.x())
        found = [f"{a.metaObject().className()} sopra {b.metaObject().className()}"
                 for a, b in zip(shown, shown[1:]) if a.x() + a.width() > b.x() + 0.5]
        right = row.mapToItem(card, QPointF(shown[-1].x() + shown[-1].width(), 0)).x()
        if right > card.width() - 8:
            found.append(f"fuori dalla scheda ({right:.0f} su {card.width():.0f} px)")
        return found

    try:
        if state != "ferma":
            b._demo_engine.error_rate = 0     # la Demo simula l'1% di timeout: qui servono letture sicure
            b.toggleConnection({"mode": "TCP", "host": "192.168.1.10", "port": "502", "timeout": "1", "demo": True})
            assert until(lambda: b.connected)
            for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("address", "0"), ("count", "10"),
                               ("interval", "500")):
                b.setReaderField(key, value)
            b.startReader()
            assert until(lambda: b.readerRunning)
            if state == "pausa":
                b.pauseReader()
                assert until(lambda: b.readerPaused and not b.readerRunning)
        for editing in (False, True):
            ui.backend.layout.setEditing(editing)
            for width in (1180, 1280, 1366, 1440):
                ui.win.setProperty("width", width)
                assert until(lambda: problems() == []), (lang, state, editing, width, problems())
    finally:
        ui.backend.layout.setEditing(False)
        b.stopReader()
        b._reader_paused = False
        if b.connected:
            b.toggleConnection({})
            assert until(lambda: b.connectionState == "disconnected")
        ui.win.setProperty("width", 1440)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_intestazione_registri_con_il_pannello_al_massimo(ui, lang):
    """7.18.1, correzione: con il pannello Valore/Mappa allargato al massimo salvato (700 px) la
    scheda Registri scendeva a 320 px e "Scrivi FC06…", Copia ed Esporta CSV finivano sotto la
    maniglia e il pannello a 1180-1280 px. La scheda tiene lo spazio del titolo e dei pulsanti."""
    from PySide6.QtCore import QObject, QPointF
    ui.backend.i18n.setLanguage(lang)
    go(ui, 2)
    b = ui.backend
    old = b.readerPaneWidth
    button = ui.win.findChild(QObject, "directWriteButton")
    actions = button.parentItem()
    card = actions.parentItem()
    while not card.metaObject().className().startswith("Card"):
        card = card.parentItem()

    def problems():
        found = []
        right = actions.mapToItem(card, QPointF(actions.width(), 0)).x()
        if right > card.width() - 8:
            found.append(f"pulsanti fuori dalla scheda ({right:.0f} su {card.width():.0f} px)")
        left = actions.mapToItem(card, QPointF(0, 0)).x()
        top = actions.mapToItem(card, QPointF(0, 0)).y()
        # il titolo nella riga dei pulsanti (con Personalizza il nome sta nella riga sopra)
        texts = [t for t in card.findChildren(QObject) if t.metaObject().className() == "QQuickText"
                 and t.isVisible() and t.property("text") == card.property("title")
                 and abs(t.mapToItem(card, QPointF(0, t.height() / 2)).y() - (top + actions.height() / 2)) < 12]
        if not texts and not ui.backend.layout.editing:
            found.append("titolo nascosto")
        for t in texts:
            if t.property("truncated"):
                found.append("titolo tagliato")
            if t.mapToItem(card, QPointF(t.width(), 0)).x() > left + 0.5:
                found.append("titolo sotto i pulsanti")
        return found

    try:
        b.setReaderPaneWidth(700)
        for editing in (False, True):
            ui.backend.layout.setEditing(editing)
            for width in (1180, 1220, 1280, 1366, 1440):
                ui.win.setProperty("width", width)
                assert until(lambda: problems() == []), (lang, editing, width, card.width(), problems())
    finally:
        ui.backend.layout.setEditing(False)
        b.setReaderPaneWidth(old)
        ui.win.setProperty("width", 1440)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_barra_bacnet_stato_intero_alla_finestra_minima(ui, lang):
    """7.14.2: "Demo attiva" diventava "Demo atti…" a 1180 px; uno stato lungo (BBMD) si accorcia
    solo oltre 140 px, con il testo intero al passaggio del mouse."""
    ui.backend.i18n.setLanguage(lang)
    go(ui, "pageBacnetExplore")
    bar = one(ui, "BacnetBar")
    b = ui.backend.bacnet
    try:
        for state, bbmd, code in (("running", "", None), ("running", "10.0.0.1:47808", 5)):
            b._state, b.engine.bbmd, b._fd_code = state, bbmd, code
            b.stateChanged.emit()
            for editing in (False, True):
                ui.backend.layout.setEditing(editing)
                ui.win.setProperty("width", 1180)
                pill = status_pill(bar)
                # con Personalizza a 1180 lo stato lungo (BBMD) puo' accorciarsi
                least = (min(pill.property("fullWidth"), 140) if not editing
                         else 0 if bbmd else pill.property("fullWidth"))
                whole = lambda: overlaps(bar) == [] and pill.width() >= least - 0.5
                assert until(whole), (bbmd, editing, overlaps(bar), pill.property("text"), pill.width())
    finally:
        ui.backend.layout.setEditing(False)
        b._state, b.engine.bbmd, b._fd_code = "stopped", "", None
        b.stateChanged.emit()
        ui.win.setProperty("width", 1440)


def named_in(item, name):
    from PySide6.QtQuick import QQuickItem
    return next(o for o in item.findChildren(QQuickItem) if o.objectName() == name)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_barra_modbus_da_connessi_riepilogo(ui, lang):
    """7.18-beta1 (grafica 3): da connessi i campi spenti lasciano il posto a una riga di riepilogo
    (dal backend: Demo, TCP o RTU, con il timeout); niente sovrapposizioni da 1180 a 1920 px e lo
    stato intero anche con Personalizza alla finestra minima (prima, stretta, spariva)."""
    from PySide6.QtCore import QObject
    ui.backend.i18n.setLanguage(lang)
    go(ui, 2)
    b = ui.backend
    bar = one(ui, "ConnectionBar")
    summary = named_in(bar, "connectionSummary")
    assert not summary.isVisible() and ui.win.findChild(QObject, "modeSeg").isVisible()
    b._demo_engine.error_rate = 0     # la Demo simula l'1% di timeout: qui servono letture sicure
    b.toggleConnection({"mode": "TCP", "host": "192.168.1.10", "port": "502", "timeout": "1", "demo": True})
    try:
        assert until(lambda: b.connected and summary.isVisible())
        assert not ui.win.findChild(QObject, "modeSeg").isVisible()
        line = [c for c in summary.childItems() if c.property("text")][-1].property("text")
        assert line.startswith(b.endpoint) and line.endswith("timeout 1 s"), line
        assert check_widths(ui, bar) == {}
        pill = status_pill(bar)
        for editing in (False, True):
            ui.backend.layout.setEditing(editing)
            ui.win.setProperty("width", 1180)
            whole = lambda: overlaps(bar) == [] and pill.isVisible() and pill.width() >= pill.property("fullWidth") - 0.5
            assert until(whole), (editing, overlaps(bar), pill.isVisible(), pill.width())
    finally:
        ui.backend.layout.setEditing(False)
        b.toggleConnection({})
        assert until(lambda: b.connectionState == "disconnected")
        ui.win.setProperty("width", 1440)
    assert until(lambda: not summary.isVisible())


@pytest.mark.parametrize("lang", ["it", "en"])
def test_barra_bacnet_avviata_riepilogo(ui, lang):
    """7.18-beta1 (grafica 3): avviato, al posto di scheda, porta, BBMD, timeout e interruttori una
    riga di riepilogo; lo stato resta intero alla finestra minima, anche con Personalizza ("Demo
    atti..." la prima volta)."""
    ui.backend.i18n.setLanguage(lang)
    go(ui, "pageBacnetExplore")
    bar = one(ui, "BacnetBar")
    b = ui.backend.bacnet
    summary = named_in(bar, "bacnetSummary")
    old_demo = b.fields["demo"]
    b.setField("demo", "true")
    try:
        for state, bbmd, code in (("running", "", None), ("running", "10.0.0.1:47808", 5)):
            b._state, b.engine.bbmd, b._fd_code = state, bbmd, code
            b.stateChanged.emit()
            assert until(lambda: summary.isVisible())
            assert check_widths(ui, bar) == {}
            pill = status_pill(bar)
            for editing in (False, True):
                ui.backend.layout.setEditing(editing)
                ui.win.setProperty("width", 1180)
                whole = lambda: overlaps(bar) == [] and pill.width() >= pill.property("fullWidth") - 0.5
                assert until(whole), (bbmd, editing, overlaps(bar), pill.property("text"), pill.width())
    finally:
        ui.backend.layout.setEditing(False)
        b._state, b.engine.bbmd, b._fd_code = "stopped", "", None
        b.stateChanged.emit()
        b.setField("demo", old_demo)
        ui.win.setProperty("width", 1440)
    assert until(lambda: not summary.isVisible())


@pytest.mark.parametrize("editing", [False, True])
def test_barra_laterale_intera_nella_finestra_bassa(ui, editing):
    """7.14.2: a 1180x600 l'elenco delle pagine scorreva senza barra visibile (Esplora dispositivo
    e Diagnosi linea sparite) e Lingua usciva dal fondo. Tutto deve stare nell'area che scorre,
    con una sola barra di scorrimento alla volta."""
    from PySide6.QtCore import QObject
    scroll = ui.win.findChild(QObject, "sideScroll")
    nav = ui.win.findChild(QObject, "navList")
    column = scroll.property("contentItem").childItems()[0]
    ui.backend.layout.setEditing(editing)
    try:
        for page in (2, "pageBacnetExplore"):
            go(ui, page)
            for width, height in ((1180, 600), (1280, 720), (1440, 900)):
                ui.win.setProperty("width", width)
                ui.win.setProperty("height", height)

                def fits():
                    bottom = max(c.y() + c.height() for c in column.childItems() if c.isVisible())
                    return (bottom <= scroll.property("contentHeight") + 0.5
                            and not (nav.property("interactive") and scroll.property("interactive"))
                            and nav.height() >= min(nav.property("contentHeight"), 3 * 40) - 0.5
                            and (height != 900 or editing or not scroll.property("interactive")))
                assert until(fits), (page, width, height, editing)
    finally:
        ui.backend.layout.setEditing(False)
        ui.win.setProperty("width", 1440)
        ui.win.setProperty("height", 900)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_strumenti_bacnet_colonne_alte_uguali(ui, lang):
    from PySide6.QtCore import QObject, QPointF
    ui.backend.i18n.setLanguage(lang)
    go(ui, "pageBacnetTools")
    tools = ui.win.findChild(QObject, "bacnetTools")
    # 7.33: le colonne sono nella vista "Ricerca e reti"; le schede delle altre viste sono nascoste
    ui.win.setProperty("bacnetToolsTab", "search")
    cards = [c for c in tools.findChildren(QObject) if c.metaObject().className().startswith("Card")
             and c.property("shown")]
    two_columns = 0
    for width in WIDTHS:
        ui.win.setProperty("width", width)
        spin()
        if not tools.property("wide"):
            continue
        two_columns += 1
        boxes = [(c.mapToItem(tools, QPointF(0, 0)), c) for c in cards]
        left = [p.y() + c.height() for p, c in boxes if p.x() < 1 and c.width() < tools.width() / 2]
        right = [p.y() + c.height() for p, c in boxes if p.x() > tools.width() / 3]
        assert len(left) == 1 and len(right) == 2, width
        assert abs(left[0] - max(right)) < 1, (width, left, right)
    assert two_columns > 10


class _Schermo:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


@pytest.mark.parametrize("valore,schermi,atteso", [
    ("", ["DISPLAY1", "DISPLAY2"], "DISPLAY1"),            # normale: sempre il principale
    ("secondario", ["DISPLAY1", "DISPLAY2"], "DISPLAY2"),  # prove della build: il secondo
    ("secondario", ["DISPLAY1"], "DISPLAY1"),              # un monitor solo: il principale
])
def test_schermo_di_avvio(monkeypatch, valore, schermi, atteso):
    """7.14.1: gli avvii di prova di check_dist (SCANNER_SCHERMO=secondario) aprono radar e
    finestra sul secondo monitor del PC del runner, non su quello dove l'utente lavora."""
    import main_qt
    fake = [_Schermo(n) for n in schermi]
    monkeypatch.setattr(main_qt.QGuiApplication, "primaryScreen", staticmethod(lambda: fake[0]))
    monkeypatch.setattr(main_qt.QGuiApplication, "screens", staticmethod(lambda: fake))
    monkeypatch.setenv("SCANNER_SCHERMO", valore)
    assert main_qt._start_screen().name() == atteso


def test_il_posto_dell_assistente_tolto_resta_vuoto(ui):
    """7.25: l'Assistente (pagina 8) e' tolto ma il posto resta, cosi' BACnet e Rete hanno gli
    stessi indici; go(8) non apre una pagina vuota e nessuna voce della barra la usa."""
    from PySide6.QtCore import QMetaObject, Q_ARG
    go(ui, 2)
    QMetaObject.invokeMethod(ui.win, "go", Q_ARG("QVariant", 8))
    spin(50)
    assert ui.win.property("page") == 2
    assert ui.win.property("bacnetOffset") == 9 and ui.win.property("networkOffset") == 15
    assert 8 not in [p["page"] for p in plain(ui.win.property("modbusPages"))]


@pytest.mark.parametrize("lang", ["it", "en"])
def test_barra_bacnet_mstp_intera(ui, lang):
    """7.32: con MS/TP la barra mostra porta seriale, velocita', MAC e max master, sempre interi."""
    ui.backend.i18n.setLanguage(lang)
    go(ui, "pageBacnetExplore")
    b = ui.backend.bacnet
    b.setField("link", "mstp")
    try:
        bar = one(ui, "BacnetBar")
        assert bar.property("mstpOn")
        assert check_widths(ui, bar) == {}
    finally:
        b.setField("link", "ip")
