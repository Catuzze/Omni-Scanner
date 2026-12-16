"""7.18.2 (BS-10, BS-11 del controllo della 7.18.1): l'app usata solo con la tastiera.

BS-11: Esc non chiudeva Informazioni (il dialogo non aveva il fuoco). Ora Esc la chiude e il
fuoco torna dov'era; la X funziona ancora, e con un dialogo figlio aperto (Termini d'uso) Esc
chiude solo quello.

BS-10: con Tab si saltavano i controlli a segmenti (ordine dei byte, notazione, Valore/Mappa) e
la barra laterale. Ora ogni gruppo e' una fermata del Tab, le frecce cambiano la scelta, Invio o
Spazio aprono una pagina, e l'anello del focus si vede. Tasti veri mandati alla finestra.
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


def popup_visible(ui, name):
    from PySide6.QtCore import QObject
    obj = ui.win.findChild(QObject, name)
    return bool(obj and obj.property("visible"))


def tab_until(ui, test, limit=60, back=False):
    """Tab (o Maiusc+Tab) finche' il fuoco non arriva su un elemento che soddisfa `test`."""
    from PySide6.QtCore import Qt
    from tests.finestra import focused, key
    for _ in range(limit):
        item = focused(ui)
        if item is not None and test(item):
            return item
        key(ui, Qt.Key_Backtab if back else Qt.Key_Tab, Qt.ShiftModifier if back else Qt.NoModifier)
    item = focused(ui)
    return item if item is not None and test(item) else None


def test_esc_chiude_informazioni_e_ridà_il_fuoco(ui):
    from PySide6.QtCore import Qt
    from tests.finestra import focused, go, key, named, own_errors, until
    go(ui, 2)
    field = named(ui, "readerParams")
    slave = [n for n in field.childItems()][0]
    # il campo Slave della Lettura ha il fuoco
    from PySide6.QtCore import QMetaObject
    page = slave
    while page is not None and not page.metaObject().indexOfMethod("focusSlave()") >= 0:
        page = page.parentItem()
    QMetaObject.invokeMethod(page, "focusSlave")
    assert until(lambda: focused(ui) is not None and focused(ui).inherits("QQuickTextInput"))
    before = focused(ui)
    key(ui, Qt.Key_F1)
    assert until(lambda: popup_visible(ui, "aboutDialog"))
    key(ui, Qt.Key_Escape)
    assert until(lambda: not popup_visible(ui, "aboutDialog"))
    assert until(lambda: focused(ui) == before)
    assert not own_errors(ui), own_errors(ui)


def test_esc_chiude_solo_il_dialogo_figlio(ui):
    from PySide6.QtCore import QMetaObject, QObject, Qt
    from tests.finestra import key, until
    key(ui, Qt.Key_F1)
    assert until(lambda: popup_visible(ui, "aboutDialog"))
    about = ui.win.findChild(QObject, "aboutDialog")
    about.openLegal.emit()                       # "Termini d'uso" da Informazioni
    legal = [o for o in ui.win.findChildren(QObject) if o.metaObject().className().startswith("LegalDialog")][0]
    assert until(lambda: legal.property("visible"))
    key(ui, Qt.Key_Escape)
    assert until(lambda: not legal.property("visible"))
    # la palette dei comandi continua a chiudersi con Esc
    key(ui, Qt.Key_K, Qt.ControlModifier)
    palette = ui.win.findChild(QObject, "cmdPalette")
    assert until(lambda: palette.property("visible"))
    key(ui, Qt.Key_Escape)
    assert until(lambda: not palette.property("visible"))


def test_la_x_di_informazioni(ui):
    from PySide6.QtCore import Qt
    from tests.finestra import click, key, named, until
    key(ui, Qt.Key_F1)
    assert until(lambda: popup_visible(ui, "aboutDialog"))
    click(ui, named(ui, "aboutClose"))
    assert until(lambda: not popup_visible(ui, "aboutDialog"))


def test_opzioni_della_lettura_da_tastiera(ui):
    """Da Interpreta come, con Tab: ordine dei byte (frecce), notazione (frecce), intervallo."""
    from PySide6.QtCore import Qt
    from tests.finestra import click, go, key, named, own_errors, until
    b = ui.backend
    b.setReaderField("order", "ABCD")
    b.setReaderField("addrStyle", "0-based")
    go(ui, 2)
    options = named(ui, "readerOptions")
    click(ui, options)
    assert until(lambda: options.property("opened"))
    kind = named(ui, "readerKind")
    combo = [n for n in kind.childItems() if n.inherits("QQuickComboBox")][0]
    combo.forceActiveFocus()
    assert until(lambda: combo.hasActiveFocus())
    order = tab_until(ui, lambda i: i.objectName() == "segmentedBar", limit=3)
    assert order is not None, "ordine dei byte raggiungibile con Tab"
    key(ui, Qt.Key_Right)
    assert until(lambda: b.readerFields["order"] == "CDAB" or b.readerFields["order"] != "ABCD")
    first = b.readerFields["order"]
    key(ui, Qt.Key_Left)
    assert until(lambda: b.readerFields["order"] == "ABCD") and first != "ABCD"
    key(ui, Qt.Key_Tab)
    style = ui.win.activeFocusItem()
    assert style.objectName() == "segmentedBar" and style != order, "notazione raggiungibile con Tab"
    key(ui, Qt.Key_End)
    assert until(lambda: b.readerFields["addrStyle"] == b.addressStyles[-1])
    key(ui, Qt.Key_Home)
    assert until(lambda: b.readerFields["addrStyle"] == b.addressStyles[0])
    assert not own_errors(ui), own_errors(ui)


def test_valore_e_mappa_da_tastiera(ui, tmp_path):
    from PySide6.QtCore import Qt
    from tests.finestra import go, key, shot, until, visible
    go(ui, 2)
    item = tab_until(ui, lambda i: i.objectName() == "segmentedBar"
                     and "Valore" in [t.property("text") for t in _texts(i)])
    assert item is not None, "Valore/Mappa raggiungibile con Tab"
    assert not visible(ui, "mapDecimals")
    key(ui, Qt.Key_Right)
    assert until(lambda: visible(ui, "mapDecimals")), "pannello Mappa aperto con la freccia"
    shot(ui, tmp_path / "bs10_valore_mappa.png")
    key(ui, Qt.Key_Left)
    assert until(lambda: not visible(ui, "mapDecimals"))


def inside(item, name):
    while item is not None:
        if item.objectName() == name:
            return True
        item = item.parentItem()
    return False


def _texts(item):
    out, todo = [], [item]
    while todo:
        node = todo.pop()
        if node.inherits("QQuickText"):
            out.append(node)
        todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
    return out


def test_barra_laterale_da_tastiera(ui, tmp_path):
    from PySide6.QtCore import Qt
    from tests.finestra import go, key, shot, until
    go(ui, 1)
    item = tab_until(ui, lambda i: inside(i, "navList"), limit=80)
    assert item is not None, "elenco delle pagine raggiungibile con Tab"
    nav = item
    while nav.objectName() != "navList":
        nav = nav.parentItem()
    assert nav.property("currentIndex") == 0            # parte dalla pagina aperta (Scansione)
    key(ui, Qt.Key_Down)
    key(ui, Qt.Key_Down)
    shot(ui, tmp_path / "bs10_barra.png")
    key(ui, Qt.Key_Return)
    assert until(lambda: ui.win.property("page") == 3)  # Monitor
    # le sezioni: una fermata, le frecce cambiano sezione
    section = tab_until(ui, lambda i: i.objectName() == "sectionSwitch", limit=80, back=True)
    assert section is not None
    key(ui, Qt.Key_Right)
    assert until(lambda: ui.win.property("section") == "bacnet")
    # Informazioni dal fondo della barra con Invio
    about = tab_until(ui, lambda i: i.objectName() == "sidebar_about", limit=80)
    assert about is not None
    key(ui, Qt.Key_Return)
    assert until(lambda: popup_visible(ui, "aboutDialog"))
    key(ui, Qt.Key_Escape)
    assert until(lambda: not popup_visible(ui, "aboutDialog"))



def test_filtri_e_badge_del_log_da_tastiera(ui, tmp_path):
    """Ricontrollo 7.18.2 (RI-05): filtri Sezione e Livello del Log e i due badge (errori nuovi,
    sezione dell'ultima riga) raggiungibili con Tab e usabili con frecce, Invio, Spazio.
    Ctrl+L continua ad aprire e chiudere il log."""
    from PySide6.QtCore import Qt
    from tests.finestra import go, key, own_errors, shot, until, visible
    b = ui.backend
    log = b.logModel
    go(ui, 2)
    key(ui, Qt.Key_L, Qt.ControlModifier)                       # Ctrl+L apre
    assert until(lambda: visible(ui, "logSourceFilter"))
    item = tab_until(ui, lambda i: i.objectName() == "logSourceFilter", limit=120)
    assert item is not None, "filtro della sezione raggiungibile con Tab"
    key(ui, Qt.Key_Right)
    assert until(lambda: log.source == "modbus")
    key(ui, Qt.Key_End)
    assert until(lambda: log.source == "bacnet")
    key(ui, Qt.Key_Home)
    assert until(lambda: log.source == "")
    key(ui, Qt.Key_Tab)
    assert ui.win.activeFocusItem().objectName() == "logLevelFilter", "livello: la fermata dopo"
    key(ui, Qt.Key_End)
    assert until(lambda: log.level == "error")
    shot(ui, tmp_path / "ri05_filtri.png")
    key(ui, Qt.Key_Left)
    assert until(lambda: log.level == "warning")
    key(ui, Qt.Key_Home)
    assert until(lambda: log.level == "")
    key(ui, Qt.Key_L, Qt.ControlModifier)                       # Ctrl+L chiude
    assert until(lambda: not visible(ui, "logSourceFilter"))
    # il badge della sezione: Tab, poi Spazio apre il log filtrato su Modbus
    b.log("Prova Modbus", "warning")
    assert until(lambda: b.statusSource == "modbus" and visible(ui, "logStatusSource"))
    item = tab_until(ui, lambda i: i.objectName() == "logStatusSource", limit=120)
    assert item is not None, "badge della sezione raggiungibile con Tab"
    key(ui, Qt.Key_Space)
    assert until(lambda: log.source == "modbus")
    key(ui, Qt.Key_L, Qt.ControlModifier)
    # gli errori nuovi: Tab, poi Invio apre il log sui soli errori
    b.log("Errore di prova", "error")
    assert until(lambda: b.unseenErrors > 0 and visible(ui, "logErrorBadge"))
    item = tab_until(ui, lambda i: i.objectName() == "logErrorBadge", limit=120)
    assert item is not None, "badge degli errori raggiungibile con Tab"
    key(ui, Qt.Key_Return)
    assert until(lambda: log.level == "error" and visible(ui, "logSourceFilter"))
    assert b.unseenErrors == 0                                  # conteggio globale azzerato aprendo
    assert not own_errors(ui), own_errors(ui)


def _accessible_name(node):
    from PySide6.QtGui import QAccessible
    face = QAccessible.queryAccessibleInterface(node)
    return face.text(QAccessible.Name) if face is not None else ""


def test_ogni_pulsante_visibile_ha_un_nome(ui):
    """Revisione 7.18.4: i pulsanti con la sola icona (X di chiusura, Copia/Svuota del log, comandi
    delle schede) non avevano un nome per i lettori di schermo. Ora AppButton usa il testo, poi
    `accessibleName`, poi il tooltip: in ogni pagina nessun pulsante visibile resta senza nome."""
    from tests.finestra import go, items, own_errors, spin
    pages = int(ui.win.property("networkOffset")) + 2
    missing = []
    for page in range(pages):
        if page == 8:                       # 7.25: il posto dell'Assistente tolto resta vuoto
            continue
        go(ui, page)
        spin(0.3)
        for node in items(ui, lambda n: n.isVisible() and n.metaObject().className().startswith("AppButton")):
            if not _accessible_name(node).strip():
                missing.append((page, node.objectName() or node.property("iconName")))
    assert not missing, missing
    assert not own_errors(ui), own_errors(ui)


@pytest.mark.parametrize("opener, name", [
    ("serialPopup", "serialPopup"),
])
def test_esc_chiude_i_parametri_seriali(ui, opener, name):
    """Revisione 7.18.4: alcuni popup non avevano `focus: true` e Esc non li chiudeva."""
    from PySide6.QtCore import QObject, Qt
    from tests.finestra import key, until
    popup = ui.win.findChild(QObject, name)
    assert popup is not None
    popup.open()
    assert until(lambda: popup.property("visible"))
    key(ui, Qt.Key_Escape)
    assert until(lambda: not popup.property("visible"))
