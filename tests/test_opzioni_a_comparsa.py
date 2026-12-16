"""7.18-beta1 (grafica): la configurazione a comparsa (frontend/qml/OptionsButton.qml) in Lettura
registri e Monitor, e poi (grafica 3) nel Server simulato e nel Simulatore BACnet, sulla finestra vera
(Main.qml) con la Demo.

- il pannello si apre e si chiude con il clic vero sul pulsante (non si richiude e riapre da solo),
  e con Esc;
- un menu dentro il pannello (Interpreta come) si usa senza che il pannello si chiuda;
- il pallino dice quando qualcosa e' diverso dal solito;
- il modulo della riga nuova del Monitor resta aperto dopo Aggiungi, per aggiungerne altre;
- Dalla mappa sta nello stesso pannello: l'errore si legge li', se va bene il pannello si chiude.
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
    QCoreApplication.setApplicationName("test_opzioni_a_comparsa")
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
    b.toggleConnection({"mode": "TCP", "host": "192.168.1.10", "port": "502", "timeout": "1", "demo": True})
    assert until(lambda: b.connected)
    yield ctx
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


def named(ctx, name):
    assert until(lambda: [n for n in items(ctx, lambda n: n.objectName() == name) if n.isVisible()]), name
    return [n for n in items(ctx, lambda n: n.objectName() == name) if n.isVisible()][0]


def click(ctx, node):
    """Clic vero al centro, misurato a impaginazione ferma."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    pos, last = None, object()
    for _ in range(60):
        pos = node.mapToScene(QPointF(node.width() / 2, node.height() / 2))
        if pos == last:
            break
        last = pos
        spin(0.05)
    for event, button, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton, Qt.LeftButton),
                                   (QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)):
        QCoreApplication.sendEvent(ctx.win, QMouseEvent(event, pos, pos, button, buttons, Qt.NoModifier))
    spin(0.1)


def double_click(ctx, node):
    """Doppio clic vero: press, release, press, DblClick, release (trappola di CLAUDE.md)."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    pos = node.mapToScene(QPointF(node.width() / 2, node.height() / 2))
    for event, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton),
                           (QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonDblClick, Qt.LeftButton),
                           (QEvent.MouseButtonRelease, Qt.NoButton)):
        QCoreApplication.sendEvent(ctx.win, QMouseEvent(event, pos, pos, Qt.LeftButton, buttons, Qt.NoModifier))
    spin(0.1)


def escape(ctx):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    for kind in (QEvent.KeyPress, QEvent.KeyRelease):
        QCoreApplication.sendEvent(ctx.win, QKeyEvent(kind, Qt.Key_Escape, Qt.NoModifier))
    spin(0.1)


def own_errors(ctx):
    return [e for e in ctx.errors if ".qml" in e]


@pytest.mark.parametrize("language", ["it", "en"])
def test_scrittura_fc06_senza_una_lettura(win, language, tmp_path):
    """Dalla finestra minima si scrive senza leggere: ne' prima ne' dopo il clic."""
    b = win.backend
    b.i18n.attach(win.engine)
    b.i18n.setLanguage(language)
    win.win.setProperty("width", 1180)
    win.win.setProperty("height", 600)
    go(win, 2)
    assert b.registers.count == 0 and b._last_spec is None
    click(win, named(win, "directWriteButton"))
    from PySide6.QtCore import QObject, QPointF
    dlg = win.win.findChild(QObject, "directWriteDialog")
    assert until(lambda: dlg.property("visible"))
    named(win, "directWriteValue").setProperty("text", "0x1234")
    # Il parametro del lettore non limita l'indirizzo della scrittura diretta.
    named(win, "directWriteAddress").setProperty("text", "4")
    button = named(win, "directWriteSubmit")
    pos = button.mapToScene(QPointF(0, 0))
    assert 0 <= pos.x() and pos.x() + button.width() <= 1180
    assert 0 <= pos.y() and pos.y() + button.height() <= 600
    click(win, button)
    assert until(lambda: not dlg.property("visible"))
    assert b.engine._holding[1][4] == 0x1234
    assert b.engine.get_slave_stats(1)["requests"] == 1
    assert b.registers.count == 0 and b._last_spec is None
    assert not own_errors(win), own_errors(win)
    b.i18n.setLanguage("it")


def test_opzioni_della_lettura(win):
    b = win.backend
    go(win, 2)
    button = named(win, "readerOptions")
    assert not button.property("opened") and not button.property("changed")
    click(win, button)
    assert until(lambda: button.property("opened"))
    click(win, button)                                       # lo stesso pulsante lo richiude
    assert until(lambda: not button.property("opened"))
    click(win, button)
    assert until(lambda: button.property("opened"))
    # il menu Interpreta come dentro il pannello: si sceglie una voce e il pannello resta aperto
    kind = named(win, "readerKind")
    assert kind.property("currentText") == b.readerFields["kind"] != "INT32"
    # il ComboBox dentro AppCombo e' un tipo QML derivato: PySide non lo converte da property("combo")
    combo = [n for n in kind.childItems() if n.inherits("QQuickComboBox")][0]
    click(win, combo)
    def voce():
        """La voce INT32 dell'elenco aperto (un delegate dentro il popup del menu)."""
        def in_delegate(node):
            node = node.parentItem()
            while node is not None:
                if node.inherits("QQuickItemDelegate"):
                    return True
                node = node.parentItem()
            return False
        return [t for t in items(win, lambda n: n.property("text") == "INT32" and n.isVisible()
                                 and n.inherits("QQuickText")) if in_delegate(t)]
    assert until(voce), "voce INT32 del menu"
    assert button.property("opened")                        # aprire il menu non chiude il pannello
    click(win, voce()[0])
    assert until(lambda: b.readerFields["kind"] == "INT32")
    assert button.property("opened")                        # il pannello non si e' chiuso
    escape(win)
    assert until(lambda: not button.property("opened"))
    # il pallino: ordine dei byte o notazione diversi dal solito
    b.setReaderField("order", "CDAB")
    assert until(lambda: button.property("changed") and named(win, "optionsChanged").isVisible())
    b.setReaderField("order", "ABCD")
    assert until(lambda: not button.property("changed"))
    assert "INT32 ABCD" in named(win, "readerSummary").property("text")
    assert not own_errors(win), own_errors(win)


def test_riga_nuova_del_monitor(win):
    b = win.backend
    go(win, 3)
    add = named(win, "monitorAddRow")
    click(win, add)
    assert until(lambda: add.property("opened"))
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("address", "0"), ("type", "FLOAT32"),
                       ("label", "Tensione L1"), ("unit", "V")):
        b.setMonitorField(key, value)
    rows = b.monitorRows.count
    click(win, named(win, "monitorAddConfirm"))
    assert until(lambda: b.monitorRows.count == rows + 1)
    assert add.property("opened")                           # resta aperto per aggiungerne altre
    b.setMonitorField("address", "8")
    b.setMonitorField("label", "Frequenza")
    click(win, named(win, "monitorAddConfirm"))
    assert until(lambda: b.monitorRows.count == rows + 2)
    escape(win)
    assert until(lambda: not add.property("opened"))
    # Dalla mappa sta nel pannello (usa Slave e Tabella del modulo): con la mappa vuota l'errore
    # si legge li' e il pannello resta aperto; con una voce aggiunge le righe e si chiude
    click(win, add)
    assert until(lambda: add.property("opened"))
    click(win, named(win, "monitorFromMap"))
    assert until(lambda: "mappa di decodifica" in named(win, "monitorAddHint").property("text"))
    assert add.property("opened") and b.monitorRows.count == rows + 2
    for key, value in (("address", "20"), ("type", "UINT16"), ("order", "ABCD"), ("scale", "1"),
                       ("offset", "0"), ("unit", ""), ("label", "Allarmi")):
        b.setDecodeField(key, value)
    b.addDecodeEntry()
    b.setMonitorField("slave", "1, 2")
    click(win, named(win, "monitorFromMap"))
    assert until(lambda: b.monitorRows.count == rows + 4)
    assert until(lambda: not add.property("opened"))
    options = named(win, "monitorOptions")
    assert not options.property("changed")
    b.setMonitorField("pause", "")                          # vuota vale 0: niente pallino
    spin(0.1)
    assert not options.property("changed")
    b.setMonitorField("pause", "50")
    assert until(lambda: options.property("changed"))
    assert not own_errors(win), own_errors(win)


# ------------------------------------------------------------------ grafica 3
def test_server_opzioni_modulo_e_segnale(win):
    """Server simulato: host, porta, baud e parita' in Opzioni (riassunti sotto), il modulo del
    registro nuovo e il generatore di segnale a comparsa dalla scheda Datastore."""
    b = win.backend
    go(win, 4)
    assert named(win, "serverSummary").property("text") == "TCP 0.0.0.0:5020   ·   RTU 9600 8N1"
    options = named(win, "serverOptions")
    click(win, options)
    assert until(lambda: options.property("opened"))
    escape(win)
    assert until(lambda: not options.property("opened"))
    # il modulo del registro nuovo resta aperto per aggiungerne altri; l'errore si legge li'
    add = named(win, "serverAddRow")
    click(win, add)
    assert until(lambda: add.property("opened"))
    for key, value in (("newTable", "Holding Register"), ("newAddress", "0"), ("newFormat", "FLOAT32"),
                       ("wordOrder", "ABCD"), ("newValue", "3.14")):
        b.setServerField(key, value)
    click(win, named(win, "serverAddConfirm"))
    assert until(lambda: b.serverRows.count == 1)
    assert add.property("opened")
    b.setServerField("newAddress", "999")                   # fuori dai 200 indirizzi del datastore
    click(win, named(win, "serverAddConfirm"))
    assert until(lambda: b.serverError and named(win, "serverAddHint").property("text") == b.serverError)
    assert b.serverRows.count == 1 and add.property("opened")
    escape(win)
    assert until(lambda: not add.property("opened"))
    # il segnale: dice su quale riga, si attiva e il pannello si chiude
    signal = named(win, "serverSignal")
    click(win, signal)
    assert until(lambda: signal.property("opened"))
    assert named(win, "serverSignalRow").property("text") == "Prima scegli una riga del datastore"
    assert not named(win, "serverSignalApply").property("enabled")
    escape(win)
    named(win, "serverTable").setProperty("currentRow", 0)
    click(win, signal)
    assert until(lambda: signal.property("opened"))
    assert named(win, "serverSignalRow").property("text") == "Sulla riga Holding Register @ 0"
    b.setServerField("simKind", "Sinusoide")
    click(win, named(win, "serverSignalApply"))
    # riuscita: l'errore di prima (l'indirizzo 999) sparisce e il pannello si chiude (restava aperto)
    assert until(lambda: b.serverSimRunning and not signal.property("opened"))
    assert b.serverError == "" and named(win, "serverSummary").property("text").startswith("TCP ")
    click(win, named(win, "serverSimStop"))
    assert until(lambda: not b.serverSimRunning)
    # un errore dell'avvio o dello slave ID prende il posto del riepilogo
    b.setServerField("slaveId", "999")
    b.applyServerSlaveId()
    assert until(lambda: "999" in named(win, "serverSummary").property("text"))
    assert not own_errors(win), own_errors(win)


def test_simulatore_modifica_e_modulo_dei_punti(win):
    """Simulatore BACnet: i campi della voce scelta in Modifica (una voce nuova lo apre da sola), il
    modulo del punto a comparsa: dal pulsante parte vuoto e resta aperto, il doppio clic lo apre sul
    punto e Salva lo chiude."""
    bn = win.backend.bacnet
    go(win, win.win.property("pageBacnetSim"))
    status = named(win, "simStatus")
    assert until(lambda: status.property("text").startswith("Fermo: con Modifica"))
    edit = named(win, "simEdit")
    click(win, edit)
    assert until(lambda: edit.property("opened"))
    escape(win)
    assert until(lambda: not edit.property("opened"))
    # Nuovo › Dispositivo su un IP del PC: la voce nuova si apre in Modifica
    devices = bn.simDevices.count
    click(win, named(win, "simNewButton"))
    entry = lambda: [n for n in items(win, lambda n: n.property("text") == "Dispositivo su un IP del PC"
                                      and n.inherits("QQuickMenuItem") and n.isVisible())]
    assert until(entry)
    click(win, entry()[0])
    assert until(lambda: bn.simDevices.count == devices + 1 and edit.property("opened"))
    escape(win)
    assert until(lambda: not edit.property("opened"))
    # profilo personalizzato: il modulo del punto
    bn.setField("simProfile", bn.customProfile)
    add = named(win, "customPointAdd")
    click(win, add)
    assert until(lambda: add.property("opened") and add.property("panelTitle") == "Punto nuovo")
    points = bn.customPoints.count
    click(win, named(win, "savePointButton"))
    assert until(lambda: bn.customPoints.count == points + 1)
    assert add.property("opened")                           # pronto per il prossimo
    escape(win)
    assert until(lambda: not add.property("opened"))
    # doppio clic sul punto: il modulo si apre su quel punto; Salva il punto lo chiude
    shown_object = bn.customPoints.items[-1]["object"]
    cell = lambda: [n for n in items(win, lambda n: n.property("text") == shown_object and n.inherits("QQuickText")
                                     and n.isVisible())]
    assert until(cell)
    double_click(win, cell()[0])
    assert until(lambda: add.property("opened") and add.property("panelTitle") == "Modifica il punto")
    click(win, named(win, "savePointButton"))
    assert until(lambda: not add.property("opened"))
    assert bn.customPoints.count == points + 1
    assert not own_errors(win), own_errors(win)
