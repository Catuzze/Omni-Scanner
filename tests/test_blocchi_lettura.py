"""Lettura registri, blocco precedente e successivo (7.18.1): le frecce accanto a Quantita' e
Pag Su / Pag Giu' leggono i registri prima o dopo della stessa quantita' (0-9 -> 10-19), nella
notazione scelta, senza uscire da 0-65535; con la lettura continua il ciclo dopo legge gia' il
blocco nuovo.
"""
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_blocchi_lettura")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def backend(qt_app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.stopReader()
    b.shutdown()
    QCoreApplication.processEvents()


def demo(b):
    b._demo_engine.error_rate = 0     # la Demo simula l'1% di timeout: qui servono letture sicure
    b.toggleConnection({"mode": "TCP", "host": "192.168.1.10", "port": "502", "timeout": "1", "demo": True})
    assert until(lambda: b.connected)


def fields(b, **values):
    defaults = {"slave": "1", "regtype": "Holding Registers", "addrStyle": "0-based", "address": "0", "count": "10"}
    for key, value in {**defaults, **values}.items():
        b.setReaderField(key, str(value))


def read_at(b):
    """L'offset della prima riga della tabella, dopo la lettura."""
    return b._last_spec["address"] if b._last_spec else None


def messages(b):
    return [i["message"] for i in b._log.items]


@pytest.mark.parametrize("style, first, second", [("0-based", "0", "10"), ("1-based", "1", "11"),
                                                   ("PLC", "40001", "40011")])
def test_blocco_successivo_e_precedente(backend, style, first, second):
    b = backend
    demo(b)
    fields(b, addrStyle=style, address=first)
    assert not b.readerHasPrevBlock and b.readerHasNextBlock
    b.stepReaderBlock(1)
    assert b.readerFields["address"] == second
    assert until(lambda: read_at(b) == 10), messages(b)[-3:]
    assert b.registers.count == 10 and b.registers.get(0)["offset"] == 10
    assert b.readerHasPrevBlock
    b.stepReaderBlock(-1)
    assert b.readerFields["address"] == first
    assert until(lambda: read_at(b) == 0), messages(b)[-5:]   # col log, se una lettura scade


def test_ai_bordi_si_ferma(backend):
    b = backend
    fields(b, address="3", count="10")
    b.stepReaderBlock(-1)                           # da 3 si torna a 0, non a -7
    assert b.readerFields["address"] == "0"
    b.stepReaderBlock(-1)
    assert b.readerFields["address"] == "0" and not b.readerHasPrevBlock
    fields(b, address="65520", count="10")
    b.stepReaderBlock(1)                            # l'ultimo blocco intero: 65526-65535
    assert b.readerFields["address"] == "65526" and not b.readerHasNextBlock
    b.stepReaderBlock(1)
    assert b.readerFields["address"] == "65526"
    fields(b, address="65530", count="10")          # gia' oltre: avanti non torna indietro
    assert b.readerError                            # il blocco supera 65535
    b.stepReaderBlock(1)
    assert b.readerFields["address"] == "65530"
    # campi sbagliati: niente cambia
    fields(b, address="abc")
    b.stepReaderBlock(1)
    assert b.readerFields["address"] == "abc" and b.readerError
    assert not b.readerHasNextBlock and not b.readerHasPrevBlock


def test_senza_connessione_cambia_solo_l_indirizzo(backend):
    b = backend
    fields(b, address="20", count="5")
    b.stepReaderBlock(1)
    assert b.readerFields["address"] == "25"
    assert not any("Lettura non eseguita" in m for m in messages(b))


def test_con_la_lettura_continua_il_ciclo_dopo_legge_il_blocco_nuovo(backend):
    b = backend
    demo(b)
    fields(b, address="0", count="4")
    b.setReaderField("interval", "100")
    b.startReader()
    assert until(lambda: read_at(b) == 0)
    count = len(messages(b))
    b.stepReaderBlock(1)
    assert until(lambda: read_at(b) == 4)
    assert b.readerRunning
    # niente lettura singola in piu': la fa il ciclo
    assert not any(m.startswith("Lettura riuscita") for m in messages(b)[count:])
    b.stopReader()


def test_in_pausa_le_frecce_spostano_solo_l_indirizzo(backend):
    """In pausa le frecce e Pag Su/Pag Giu' cambiano solo l'indirizzo: niente lettura, la pausa
    resta e a video restano i valori acquisiti, con un avviso la prima volta. Prima leggevano con
    readOnce, che toglieva la pausa senza dirlo (7.18.1, correzione)."""
    b = backend
    demo(b)
    fields(b, address="0", count="4")
    b.setReaderField("interval", "100")
    toasts = []
    b.toast.connect(lambda text, tone: toasts.append(text))
    b.startReader()
    assert until(lambda: read_at(b) == 0)
    b.pauseReader()
    assert b.readerPaused and not b.readerRunning
    spin(0.2)                           # una lettura del ciclo in volo arriva e viene scartata
    shown, count = b._last_values, len(messages(b))
    b.stepReaderBlock(1)
    b.stepReaderBlock(1)
    assert b.readerFields["address"] == "8"
    spin(0.4)
    assert b.readerPaused and not b.readerRunning
    assert read_at(b) == 0 and b.registers.get(0)["offset"] == 0 and b._last_values is shown
    assert not any(m.startswith("Lettura") for m in messages(b)[count:]), messages(b)[count:]
    assert len(toasts) == 1 and "Riprendi" in toasts[0], toasts
    b.stepReaderBlock(-1)
    assert b.readerFields["address"] == "4" and len(toasts) == 1       # l'avviso una volta per pausa
    # Riprendi legge il blocco nuovo
    b.startReader()
    assert until(lambda: read_at(b) == 4)
    b.pauseReader()
    b.stepReaderBlock(1)
    assert len(toasts) == 2                                            # pausa nuova, avviso nuovo
    assert b.readerPaused


def test_lettura_continua_lenta_legge_subito_il_blocco_nuovo(backend):
    """Con un intervallo lungo il blocco nuovo arrivava solo al giro dopo (fino a 3 s): ora
    Pag Giu' sveglia il ciclo (7.18.1, correzione)."""
    b = backend
    demo(b)
    fields(b, address="0", count="4")
    b.setReaderField("interval", "3000")
    b.startReader()
    assert until(lambda: read_at(b) == 0)
    spin(0.2)                           # il ciclo e' nell'attesa dei 3 s
    start = time.monotonic()
    b.stepReaderBlock(1)
    assert until(lambda: read_at(b) == 4, timeout=4)
    elapsed = time.monotonic() - start
    assert elapsed < 0.5, elapsed
    assert b.readerRunning
    b.stopReader()


def test_errore_di_un_blocco_superato_scartato(backend):
    """Un errore del ciclo sul blocco di prima, arrivato dopo Pag Giu', non va nella tabella del
    blocco nuovo (come gia' i valori in _reader_result)."""
    b = backend
    demo(b)
    fields(b, address="0", count="4")
    b.setReaderField("interval", "3000")
    b.startReader()
    assert until(lambda: read_at(b) == 0)
    old = dict(b._reader_spec)
    b.stepReaderBlock(1)
    b._reader_failed_now(old, "Slave 1: nessuna risposta", b._reader_generation)
    assert b.readerFailure == ""
    current = dict(b._reader_spec)
    b._reader_failed_now(current, "Slave 1: nessuna risposta", b._reader_generation)
    assert b.readerFailure == "Slave 1: nessuna risposta"
    b.stopReader()


def slow_reads(b, monkeypatch, delays):
    """_read_block rallentato: `delays(offset)` secondi prima della risposta. Conta le letture
    finite e quante erano in volo insieme."""
    import threading
    real = b._read_block
    state = {"done": [], "busy": 0, "most": 0}
    lock = threading.Lock()

    def read(spec):
        with lock:
            state["busy"] += 1
            state["most"] = max(state["most"], state["busy"])
        try:
            time.sleep(delays(spec["address"]))
            return real(spec)
        finally:
            with lock:
                state["busy"] -= 1
                state["done"].append(spec["address"])
    monkeypatch.setattr(b, "_read_block", read)
    return state


def test_vince_il_blocco_chiesto_per_ultimo(backend, monkeypatch):
    """Pag Giu' due volte di fila: la lettura di 10-19 arriva dopo quella di 20-29. Prima la
    tabella restava su 10-19 con il campo a 20 (7.18.1, correzione)."""
    b = backend
    demo(b)
    fields(b, address="0", count="10")
    state = slow_reads(b, monkeypatch, lambda offset: 0.6 if offset == 10 else 0.0)
    b.stepReaderBlock(1)
    b.stepReaderBlock(1)
    assert b.readerFields["address"] == "20"
    assert until(lambda: 10 in state["done"] and 20 in state["done"] and state["busy"] == 0)
    assert until(lambda: read_at(b) == 20)
    spin(0.1)                           # gli ultimi risultati in coda sono arrivati
    assert read_at(b) == 20 and b.registers.get(0)["offset"] == 20


def test_tasto_tenuto_premuto_non_accoda_letture(backend, monkeypatch):
    """30 Pag Giu' mentre una lettura e' in volo: al massimo una in volo e poi l'ultima."""
    b = backend
    demo(b)
    fields(b, address="0", count="1")                # la Demo ha i registri fino a 40 circa
    state = slow_reads(b, monkeypatch, lambda offset: 0.3)
    for _ in range(30):
        b.stepReaderBlock(1)
    assert b.readerFields["address"] == "30"
    assert until(lambda: read_at(b) == 30 and state["busy"] == 0), (state, messages(b)[-3:])
    assert state["most"] == 1
    assert len(state["done"]) <= 2, state["done"]
    assert state["done"][-1] == 30


def test_lettura_singola_poi_continua_e_pausa(backend, monkeypatch):
    """Una lettura singola lenta non sovrascrive la lettura continua partita dopo, e una
    risposta arrivata in pausa non cambia la tabella."""
    b = backend
    demo(b)
    fields(b, address="0", count="4")
    b.setReaderField("interval", "100")
    state = slow_reads(b, monkeypatch, lambda offset: 0.5 if offset == 0 else 0.0)
    b.readOnce()
    b.stepReaderBlock(1)                # 4-7, accodata dopo quella in volo
    b.startReader()                     # la continua legge 4-7
    assert until(lambda: read_at(b) == 4)
    assert until(lambda: 0 in state["done"])
    spin(0.3)
    assert read_at(b) == 4
    b.pauseReader()
    assert b.readerPaused
    at = b.lastReadAt
    spin(0.3)
    assert b.lastReadAt == at and read_at(b) == 4
    b.startReader()
    assert until(lambda: b.readerRunning and not b.readerPaused)
    b.stopReader()


# --------------------------------------------------------- finestra vera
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
    demo(ctx.backend)
    yield ctx
    ctx.backend.stopReader()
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
    shown = lambda: [n for n in items(ctx, lambda n: n.objectName() == name) if n.isVisible()]  # noqa: E731
    assert until(shown), name
    return shown()[0]


def click(ctx, node):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    pos, last = None, object()
    for _ in range(60):
        pos = node.mapToScene(QPointF(node.width() / 2, node.height() / 2))
        if pos == last:
            break
        last = pos
        spin(0.05)
    for event, buttons in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
        QCoreApplication.sendEvent(ctx.win, QMouseEvent(event, pos, pos, Qt.LeftButton, buttons, Qt.NoModifier))
    spin(0.1)


def key(ctx, code):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    for kind in (QEvent.KeyPress, QEvent.KeyRelease):
        QCoreApplication.sendEvent(ctx.win, QKeyEvent(kind, code, Qt.NoModifier))
    spin(0.1)


def state(b):
    """Per capire un fallimento: campo, lettura in volo e ultime righe del log."""
    return (b.readerFields["address"], read_at(b), b._reader_once_busy, b._reader_once_again, messages(b)[-6:])


def test_frecce_e_tasti_nella_pagina(win):
    from PySide6.QtCore import Qt
    b = win.backend
    go(win, 2)
    fields(b, address="0", count="10")
    prev, after = named(win, "readerPrevBlock"), named(win, "readerNextBlock")
    assert not prev.isEnabled() and after.isEnabled()
    click(win, after)
    assert until(lambda: read_at(b) == 10), state(b)
    assert until(lambda: prev.isEnabled())
    key(win, Qt.Key_PageDown)
    assert until(lambda: read_at(b) == 20), state(b)
    key(win, Qt.Key_PageUp)
    assert until(lambda: read_at(b) == 10), state(b)
    click(win, prev)
    assert until(lambda: read_at(b) == 0), state(b)
    assert until(lambda: not prev.isEnabled())
    # in un'altra pagina Pag Giu' non tocca la Lettura
    go(win, 3)
    key(win, Qt.Key_PageDown)
    spin(0.3)
    assert b.readerFields["address"] == "0"
    assert not [e for e in win.errors if ".qml" in e], win.errors


def tooltip(node):
    """Il testo del suggerimento (ToolTip.text) di un elemento: l'oggetto attaccato e' suo figlio."""
    from PySide6.QtCore import QObject
    for child in node.findChildren(QObject):
        if "ToolTipAttached" in child.metaObject().className():
            return child.property("text")
    return None


@pytest.mark.parametrize("width, narrow", [(1180, True), (1440, False)])
def test_suggerimenti_di_pausa_e_riprendi(win, width, narrow):
    """In pausa il pulsante dice "Riprendi" (stretto) o "Riprendi lettura": il suggerimento deve
    dire la stessa cosa (diceva "Lettura continua ogni 500 ms"), e quello di Pausa deve nominare
    il pulsante come si vede (7.18.1, correzione)."""
    b = win.backend
    go(win, 2)
    win.win.setProperty("width", width)
    fields(b, address="0", count="10")
    b.setReaderField("interval", "500")
    toggle = named(win, "readerToggle")
    page = toggle.parentItem()
    while page.property("narrowBar") is None:
        page = page.parentItem()
    assert until(lambda: page.property("narrowBar") == narrow)
    b.startReader()
    assert until(lambda: b.readerRunning)
    pause = named(win, "readerPause")           # c'e' solo con la lettura continua attiva
    b.pauseReader()
    assert until(lambda: b.readerPaused and toggle.property("text") != "Ferma")
    resume = toggle.property("text")
    assert resume == ("Riprendi" if narrow else "Riprendi lettura")
    if narrow:                          # largo il suggerimento del pulsante non si vede
        assert tooltip(toggle) == "Riprendi la lettura continua, ogni 500 ms"
    assert f": {resume} la fa ripartire" in tooltip(pause), tooltip(pause)
    b.startReader()
    assert until(lambda: b.readerRunning)
    b.stopReader()
    assert until(lambda: not b.readerPaused and toggle.property("text") != "Ferma")
    if narrow:
        assert tooltip(toggle) == "Lettura continua ogni 500 ms"
    win.win.setProperty("width", 1440)
