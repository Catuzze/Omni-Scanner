"""7.17: manuale, termini d'uso, licenze di terze parti, Segnala un problema.

- la segnalazione (core/segnalazione.py): descrizione, diagnostica e solo i log recenti;
- in Main.qml: Informazioni -> Termini e licenze, Segnala un problema crea lo zip (cartella
  temporanea) e apre la cartella, alla finestra minima.
"""
import os
import re
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import legale, segnalazione, updates  # noqa: E402
from core.edizione import EXE, available, load  # noqa: E402
from core.version import VERSION  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "frontend" / "qml"
EDITIONS = [load(ident) for ident in available()]


# ------------------------------------------------------------------ manuale
def test_link_del_manuale():
    url = updates.manual_url("Catuzze/Prova-releases", "Manuale Prova.pdf", "7.17")
    assert url == "https://github.com/Catuzze/Prova-releases/releases/download/v7.17/Manuale%20Prova.pdf"
    assert updates.manual_url("", "Manuale.pdf") == ""
    assert updates.manual_url("Catuzze/Prova-releases", "") == ""


@pytest.mark.parametrize("lang", ["it", "en"])
def test_termini_riempiti_con_l_edizione(lang):
    for edition in EDITIONS:
        text = legale.terms(edition, lang)
        flat = " ".join(text.split())
        assert edition.name in text and edition.author in text
        assert "GPL-3.0-only" in flat


def test_terze_parti_cita_ogni_pacchetto():
    text = legale.third_party()
    header = text[:text.index("=" * 20)]
    names = {"python"}
    for line in (ROOT / "requirements-frontend.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            names.add(re.split(r"[<>=!~ ]", line)[0])
    for name in sorted(names):
        base = "PySide6" if name.lower().startswith("pyside6") else name
        assert base.lower() in header.lower(), base
    for words in ("GNU LESSER GENERAL PUBLIC LICENSE", "GNU GENERAL PUBLIC LICENSE",
                  "PYTHON SOFTWARE FOUNDATION LICENSE", "SIL OPEN FONT LICENSE", "Apache License"):
        assert words.lower() in text.lower(), words
    # e finisce nell'exe: frontend/assets e' nei dati di Scanner.spec
    assert '("frontend/assets", "frontend/assets")' in (ROOT / "Scanner.spec").read_text(encoding="utf-8")


def test_i_testi_legali_non_nominano_un_prodotto():
    words = set()
    for edition in EDITIONS:
        words |= {edition.name, edition.exe, edition.publisher, edition.organization}
    for path in sorted((ROOT / "frontend" / "assets" / "licenze").glob("termini*.txt")):
        text = path.read_text(encoding="utf-8")
        assert not [w for w in words if w.lower() in text.lower()], path.name


# ------------------------------------------------------------------ segnalazione
def test_segnalazione_con_i_log_recenti(tmp_path):
    logs = tmp_path / "log"
    logs.mkdir()
    now = datetime(2026, 10, 6, 15, 42)
    for back in range(5):
        day = now.date() - timedelta(days=back)
        (logs / f"{EXE}-{day:%Y-%m-%d}.log").write_text(f"riga del {day}\n", encoding="utf-8")
    (logs / "altro.txt").write_text("non c'entra", encoding="utf-8")
    path = segnalazione.create(tmp_path / "desktop", "  La tabella resta vuota  ", "Diagnostica: ok", logs, now)
    assert path.name == f"Segnalazione-{EXE}-2026-10-06-1542.zip"
    with zipfile.ZipFile(path) as archive:
        names = sorted(archive.namelist())
        description = archive.read("descrizione.txt").decode("utf-8")
        assert archive.read("diagnostica.txt").decode("utf-8").strip() == "Diagnostica: ok"
    assert names == ["descrizione.txt", "diagnostica.txt"] + sorted(
        f"log/{EXE}-{now.date() - timedelta(days=b):%Y-%m-%d}.log" for b in range(3))
    assert VERSION in description and description.rstrip().endswith("La tabella resta vuota")
    assert not list((tmp_path / "desktop").glob("*.tmp"))


def test_segnalazione_senza_log_e_senza_descrizione(tmp_path):
    path = segnalazione.create(tmp_path, "", "diag", tmp_path / "manca", datetime(2026, 1, 2, 3, 4))
    with zipfile.ZipFile(path) as archive:
        assert sorted(archive.namelist()) == ["descrizione.txt", "diagnostica.txt"]
        assert "(nessuna descrizione)" in archive.read("descrizione.txt").decode("utf-8")


# ------------------------------------------------------------------ nell'app
@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_aiuto")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=10.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


def click(win, name):
    """Clic vero al centro dell'elemento (sendEvent: QTest su una finestra offscreen resta fermo)."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    # le finestre (Popup) stanno nell'albero visivo, sotto l'Overlay: non sono figli QObject
    found, todo = [], [win.contentItem()]
    while todo:
        node = todo.pop()
        if node.objectName() == name:
            found.append(node)
        todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
    assert found, name
    item = found[0]
    assert wait_for(lambda: item.property("visible") and item.property("width") > 0)
    # 7.25: in un dialogo che scorre (Informazioni a 1180x600 con i caratteri dell'app) l'elemento
    # puo' stare sotto il bordo: si scorre fino a lui, come farebbe chi usa l'app
    node = item.parentItem()
    while node is not None:
        if node.inherits("QQuickFlickable"):
            y = item.mapToItem(node, QPointF(0, 0)).y()         # dentro la parte che si vede
            if y < 0 or y + item.property("height") > node.property("height"):
                most = max(0.0, node.property("contentHeight") - node.property("height"))
                node.setProperty("contentY", max(0.0, min(node.property("contentY") + y, most)))
                QCoreApplication.processEvents()
            break
        node = node.parentItem()
    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    assert 0 <= centre.x() < win.width() and 0 <= centre.y() < win.height(), (name, centre)
    for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
        QCoreApplication.sendEvent(win, QMouseEvent(kind, centre, centre, Qt.LeftButton,
                                                    Qt.LeftButton if kind == QEvent.MouseButtonPress else Qt.NoButton,
                                                    Qt.NoModifier))
    QCoreApplication.processEvents()


def test_informazioni_termini_e_segnalazione(qt_app, tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401 - la finestra torna come QQuickWindow
    from frontend.backend import Backend
    from frontend.theme import Theme
    theme, backend, engine = Theme(), Backend(), QQmlApplicationEngine()
    theme.intro = False
    opened = []
    backend._open_url = opened.append
    backend.aiuto.report_folder = tmp_path / "desktop"
    warnings = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    for name, obj in (("theme", theme), ("backend", backend), ("bacnet", backend.bacnet)):
        engine.rootContext().setContextProperty(name, obj)
    try:
        engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
        win = engine.rootObjects()[0]
        win.setProperty("width", 1180)          # la finestra minima
        win.setProperty("height", 600)
        about = win.findChild(QObject, "aboutDialog")
        QMetaObject.invokeMethod(about, "open")
        assert wait_for(lambda: about.property("opened"))

        # 7.25.1: il copyright e' dell'autore, anche quando l'editore e' un altro
        copyright_ = win.findChild(QObject, "aboutCopyright")
        assert copyright_.property("visible")
        assert f"© 2026 {theme.edition['author']} · GNU GPL v3 (GPL-3.0-only)" in copyright_.property("text")

        support = win.findChild(QObject, "aboutKoFi")
        assert support.property("text") == "Offrimi un caffè"
        backend.i18n.setLanguage("en")
        engine.retranslate()
        assert support.property("text") == "Buy me a coffee"
        assert not opened
        click(win, "aboutKoFi")
        assert opened == ["https://ko-fi.com/catalindodu"]
        backend.i18n.setLanguage("it")
        engine.retranslate()

        manual = win.findChild(QObject, "aboutManual")
        assert manual.property("visible") == backend.aiuto.manualAvailable
        if manual.property("visible"):
            click(win, "aboutManual")
            assert wait_for(lambda: opened) and opened[-1] == updates.manual_url()
            assert f"/releases/download/v{VERSION}/" in opened[-1]

        # Termini e licenze: si chiude Informazioni, si apre la finestra con i testi
        click(win, "aboutLegal")
        legal = win.findChild(QObject, "legalDialog")
        assert wait_for(lambda: legal.property("opened") and not about.property("opened"))
        text = win.findChild(QObject, "legalText")
        assert wait_for(lambda: theme.edition["name"] in text.property("text"))
        assert legal.property("height") <= 600 - 40
        legal.setProperty("page", "licenses")
        assert wait_for(lambda: "GNU LESSER GENERAL PUBLIC LICENSE" in text.property("text"))
        legal.close()
        assert wait_for(lambda: not legal.property("visible"))

        # Segnala un problema: lo zip nella cartella e la cartella aperta
        QMetaObject.invokeMethod(about, "open")
        assert wait_for(lambda: about.property("opened"))
        # Il testo GPL può entrare per intero a 600 px.
        scroll = win.findChild(QObject, "aboutScroll")
        if scroll.property("scrolls"):
            scroll.setProperty("contentY", scroll.property("contentHeight") - scroll.property("height"))
        click(win, "aboutReport")
        report = win.findChild(QObject, "reportDialog")
        assert wait_for(lambda: report.property("opened"))
        win.findChild(QObject, "reportDescription").setProperty("text", "La tabella resta vuota")
        click(win, "reportCreate")
        assert wait_for(lambda: backend.aiuto.reportState == "done"), backend.aiuto.reportMessage
        made = list((tmp_path / "desktop").glob("*.zip"))
        assert len(made) == 1 and made[0] == Path(backend.aiuto.reportPath)
        with zipfile.ZipFile(made[0]) as archive:
            assert "La tabella resta vuota" in archive.read("descrizione.txt").decode("utf-8")
            assert VERSION in archive.read("diagnostica.txt").decode("utf-8")
        # come Path: su Windows Qt da' C:/... e Python C:\... (rossa solo sul runner, 7.17)
        assert Path(QUrl(opened[-1]).toLocalFile()) == tmp_path / "desktop"
        assert made[0].name in win.findChild(QObject, "reportMessage").property("text")
        assert report.property("height") <= 600 - 40
        assert not [w for w in warnings if any(n in w for n in ("AboutDialog", "LegalDialog", "ReportDialog", "Main.qml"))], warnings
    finally:
        for obj in [*engine.rootObjects(), engine]:
            obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        backend.shutdown()
        QCoreApplication.processEvents()


def test_informazioni_chiudi_nell_angolo(qt_app, tmp_path, monkeypatch):
    """7.17.1 (richiesta dell'utente): la X di Informazioni sta nell'angolo in alto a destra della
    finestra, non a meta' altezza del logo e 43 px dentro dal bordo; resta li' anche quando
    Informazioni scorre (finestra minima) e chiude."""
    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPointF, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401 - la finestra torna come QQuickWindow
    from frontend.backend import Backend
    from frontend.theme import Theme
    theme, backend, engine = Theme(), Backend(), QQmlApplicationEngine()
    theme.intro = False
    for name, obj in (("theme", theme), ("backend", backend), ("bacnet", backend.bacnet)):
        engine.rootContext().setContextProperty(name, obj)
    try:
        engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
        win = engine.rootObjects()[0]
        win.setProperty("width", 1180)
        win.setProperty("height", 600)
        about = win.findChild(QObject, "aboutDialog")
        QMetaObject.invokeMethod(about, "open")
        assert wait_for(lambda: about.property("opened"))
        box = about.property("background")            # il riquadro della finestra
        todo, close = [win.contentItem()], None
        while todo:
            node = todo.pop()
            if node.objectName() == "aboutClose":
                close = node
            todo.extend(c for c in node.childItems() if hasattr(c, "childItems"))
        assert close is not None

        def gaps():
            corner = box.mapToScene(QPointF(box.width(), 0))
            top_right = close.mapToScene(QPointF(close.width(), 0))
            return corner.x() - top_right.x(), top_right.y() - corner.y()

        # 7.29: QQmlProperty.write toglie il binding dell'altezza; con setProperty il binding restava e,
        # al primo cambio dell'Overlay, Informazioni tornava alta quanto il contenuto (non scorreva piu')
        from PySide6.QtQml import QQmlProperty
        QQmlProperty.write(about, "height", 360)
        assert wait_for(lambda: all(0 <= g <= 16 for g in gaps())), gaps()
        before = close.mapToScene(QPointF(0, 0))
        scroll = win.findChild(QObject, "aboutScroll")
        assert wait_for(lambda: scroll.property("scrolls"))
        scroll.setProperty("contentY", scroll.property("contentHeight") - scroll.property("height"))
        QCoreApplication.processEvents()
        assert close.mapToScene(QPointF(0, 0)) == before        # non scorre con il contenuto
        click(win, "aboutClose")
        assert wait_for(lambda: not about.property("visible"))
    finally:
        for obj in [*engine.rootObjects(), engine]:
            obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        backend.shutdown()
        QCoreApplication.processEvents()


@pytest.mark.parametrize("lang", ["it", "en"])
def test_manual_language(lang, monkeypatch):
    from frontend import aiuto
    opened = []
    monkeypatch.setattr(aiuto, "language", lambda: lang)
    model = aiuto.HelpModel(lambda *args: None, None, None, opened.append, lambda: updates.RELEASES_REPO)
    assert model.manualAvailable
    model.openManual()
    assert opened == [updates.manual_url(name=f"Omni-Scanner-{lang.upper()}.pdf")]
