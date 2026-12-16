"""Radar di caricamento all'avvio (frontend/qml/Splash.qml, aperto da main_qt.py).

main_qt apre il radar prima di importare il backend e di caricare Main.qml e
lo chiude quando la finestra dell'app e' a schermo. Dalla palette comandi si
spegne per i prossimi avvii o si rivede. Le impostazioni (QSettings) finiscono
in una cartella temporanea.
"""
import os
import re
import sys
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
    QCoreApplication.setApplicationName("test_animazione_apertura")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def settings(qt_app):
    from PySide6.QtCore import QSettings
    QSettings().clear()
    return QSettings()


def wait_for(condition, timeout=5.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def qml(settings):
    """Motore QML con theme e backend veri, come in main_qt.py."""
    from types import SimpleNamespace
    from PySide6.QtQml import QQmlApplicationEngine
    from frontend.backend import Backend
    from frontend.theme import Theme
    ctx = SimpleNamespace(theme=Theme(), backend=Backend(), engine=QQmlApplicationEngine(), errors=[], items=[])
    ctx.engine.warnings.connect(lambda ws: ctx.errors.extend(w.toString() for w in ws))
    ctx.engine.rootContext().setContextProperty("theme", ctx.theme)
    ctx.engine.rootContext().setContextProperty("backend", ctx.backend)
    ctx.engine.rootContext().setContextProperty("bacnet", ctx.backend.bacnet)
    yield ctx
    # prima gli oggetti QML e il motore, poi theme e backend: al contrario le
    # espressioni ancora vive leggerebbero theme e backend gia' distrutti
    import main_qt
    from PySide6.QtCore import QCoreApplication, QEvent
    main_qt._close_splash()
    for obj in [*ctx.items, *ctx.engine.rootObjects(), ctx.engine]:
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.backend.shutdown()
    wait_for(lambda: False, timeout=0.1)


def test_preferenza_ricordata(settings):
    from frontend.theme import Theme
    theme = Theme()
    assert theme.intro is True                      # acceso la prima volta
    theme.intro = False
    assert settings.value("ui/intro", type=bool) is False
    assert Theme().intro is False                   # spento anche al prossimo avvio


def test_solo_animator_che_girano_da_soli():
    """Mentre main_qt carica, il thread principale e' bloccato: girano solo gli
    Animator singoli, nel thread di disegno. Un gruppo, una pausa o un
    NumberAnimation resterebbero fermi fino alla fine del caricamento."""
    code = "\n".join(line for line in (QML / "Splash.qml").read_text(encoding="utf-8").splitlines()
                     if not line.strip().startswith("//"))
    # l'unico gruppo e' l'uscita, che parte a caricamento finito
    leaving = re.search(r"SequentialAnimation \{\s+id: leaving.*?\n    \}\n", code, re.S)
    assert leaving
    rest = code.replace(leaving.group(0), "")
    assert "PauseAnimation" not in rest and "Behavior" not in rest
    assert "NumberAnimation" not in rest and "SequentialAnimation" not in rest and "ParallelAnimation" not in rest
    assert len(re.findall(r"(Opacity|Scale|Rotation)Animator \{", rest)) >= 10
    # e l'uscita al contrario usa animazioni normali: gli Animator in un gruppo
    # finiscono subito e il radar sparirebbe di colpo
    assert "Animator" not in leaving.group(0)


def test_l_uscita_del_radar_dura_davvero(qml, qt_app):
    """0,42 s di uscita, non un taglio. (Con gli Animator nel gruppo finiva in
    0,09 s, ma solo con il render loop a thread di Windows: nei test Qt usa
    quello semplice, e a quel caso pensa test_solo_animator_che_girano_da_soli.)"""
    from PySide6.QtCore import QMetaObject, QUrl
    from PySide6.QtQml import QQmlComponent
    component = QQmlComponent(qml.engine, QUrl.fromLocalFile(str(QML / "Splash.qml")))
    splash = component.createWithInitialProperties({"minShow": 0})
    assert splash is not None, component.errorString()
    qml.items += [splash, component]
    splash.show()
    wait_for(lambda: False, timeout=0.3)
    done = []
    splash.done.connect(lambda: done.append(time.monotonic()))
    start = time.monotonic()
    QMetaObject.invokeMethod(splash, "finish")
    assert wait_for(lambda: done, timeout=3)
    assert done[0] - start >= 0.35


def test_prima_il_radar_esce_poi_compare_l_app(qml, qt_app):
    """La finestra dell'app si disegna nascosta (velo a 1) mentre il radar gira;
    il radar esce solo dopo il primo fotogramma dell'app, e l'app compare
    (reveal) solo alla fine dell'uscita del radar: mai tutti e due insieme."""
    import main_qt
    from PySide6.QtCore import QObject, QUrl
    splash = main_qt._show_splash(qt_app, qml.engine)
    assert splash is not None, qml.errors
    assert splash.isVisible()
    assert splash.property("version") == main_qt.VERSION
    splash.setProperty("minShow", 100)

    qml.engine.setInitialProperties({"visible": False})
    qml.engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    win = qml.engine.rootObjects()[0]
    assert not win.isVisible()                       # nasce nascosta, come in main_qt
    shown = []
    events = []
    splash.done.connect(lambda: events.append(("radar finito", win.property("curtain"))))
    main_qt._open_behind_splash(win, splash, lambda at, drawn: shown.append((at, drawn)))
    assert win.property("curtain") == 1.0            # coperta dal velo del colore di fondo
    assert wait_for(lambda: shown, timeout=5), "l'app non compare"
    assert events == [("radar finito", 1.0)]         # a fine radar il velo copriva ancora tutto
    assert shown[0][0] is not None                   # il primo fotogramma e' arrivato prima
    assert wait_for(lambda: not main_qt._splash, timeout=2), "il radar non si chiude"
    assert wait_for(lambda: win.property("curtain") == 0, timeout=2), "il contenuto non compare"
    assert not win.findChild(QObject, "curtain").property("visible")
    assert not qml.errors, qml.errors


def test_senza_radar_nessun_velo(qml):
    """Con l'animazione spenta (o negli strumenti) Main.qml si apre come sempre."""
    from PySide6.QtCore import QUrl
    qml.engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    win = qml.engine.rootObjects()[0]
    assert win.isVisible() and win.property("curtain") == 0


def test_un_errore_all_avvio_chiude_il_radar(qml, qt_app, monkeypatch, tmp_path):
    """Il radar e' sempre in primo piano: coprirebbe il messaggio d'errore."""
    import main_qt
    from core.logfiles import DailyLog
    monkeypatch.setattr(main_qt, "FILE_LOG", DailyLog(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")       # niente MessageBox
    assert main_qt._show_splash(qt_app, qml.engine) is not None
    main_qt._alert("Impossibile caricare l'interfaccia QML.")
    assert not main_qt._splash


def test_si_rivede_dalla_palette(qml):
    from PySide6.QtCore import QMetaObject, QObject, QUrl
    qml.engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    assert qml.engine.rootObjects(), qml.errors
    win = qml.engine.rootObjects()[0]
    assert win.findChild(QObject, "splash") is None     # all'avvio lo apre main_qt, non Main.qml
    QMetaObject.invokeMethod(win, "replaySplash")
    splash = win.findChild(QObject, "splash")
    assert splash is not None and splash.property("visible")
    assert wait_for(lambda: win.findChild(QObject, "splash") is None, timeout=8), "il radar non si chiude"
    assert not qml.errors, qml.errors


def test_tempo_dall_avvio():
    import main_qt
    assert 0 < main_qt._seconds_since_launch() < 3600
