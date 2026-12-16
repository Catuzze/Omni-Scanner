"""7.13.3: rinominare un dispositivo BACnet dall'esterno (object-name dell'oggetto Device).

- BacnetBackend.renameDevice: scrive il nome, lo rilegge (come l'ha preso il dispositivo) e
  aggiorna elenco, albero di Esplora e titolo; il nome va unico in tutta la rete BACnet;
- un dispositivo che non lo permette (write-access-denied) lo dice in parole semplici;
- le altre proprieta' del Device (luogo, descrizione) dalla scheda Dispositivo, anche nell'elenco;
- il dialogo "Rinomina" in Esplora (BacnetDeviceView.qml);
- 7.13.4: il Device ID (object-identifier del Device), con i controlli prima (numero valido e
  libero in tutta la rete) e dopo (il dispositivo risponde con il numero nuovo).
Tutto contro la rete virtuale della Demo.
"""
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.bacnet_sim import DEMO_ALL  # noqa: E402

QML = Path(__file__).resolve().parents[1] / "frontend" / "qml"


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


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_rinomina")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def start_demo(backend):
    b = backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    assert wait_for(lambda: all(d["name"] for d in b.devices.items))         # i nomi letti
    return b


@pytest.fixture
def demo(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    b = start_demo(backend)
    yield backend, b
    backend.shutdown()
    QCoreApplication.processEvents()


def name_of(b, instance):
    return next(d["name"] for d in b.devices.items if d["instance"] == instance)


def tree_label(b, instance):
    return next(r["label"] for r in b.explorer.items if r["id"] == f"dev:{instance}")


def finished(b):
    done = []
    b.renameFinished.connect(lambda instance, ok, text: done.append((instance, ok, text)))
    return done


def test_rinomina_il_dispositivo(demo):
    backend, b = demo
    b.selectNode("dev:1001")
    assert wait_for(lambda: b.device == 1001)
    old = name_of(b, 1001)
    done = finished(b)
    assert b.renameDevice(1001, "  Regolatore sala server  ") == ""          # gli spazi ai lati no
    assert wait_for(lambda: done)
    assert done[0][:2] == (1001, True) and old in done[0][2] and "Regolatore sala server" in done[0][2]
    assert name_of(b, 1001) == "Regolatore sala server"
    assert wait_for(lambda: tree_label(b, 1001) == "Regolatore sala server")
    assert "Regolatore sala server" in b.deviceTitle
    assert str(b.engine.read(1001, "device,1001", "object-name")) == "Regolatore sala server"
    assert any("rinominato" in r["message"] and "device,1001" in r["message"] for r in backend._log.items)


def test_nome_vuoto_uguale_o_gia_usato(demo):
    backend, b = demo
    other = name_of(b, 1002)
    assert b.renameDevice(1001, "   ") == "Scrivi il nome nuovo"
    assert b.renameDevice(1001, name_of(b, 1001)) == "È già il nome del dispositivo"
    refused = b.renameDevice(1001, other.upper())                              # anche con altre maiuscole
    assert "device,1002" in refused and "diverso" in refused
    assert str(b.engine.read(1001, "device,1001", "object-name")) != other.upper()


def test_il_dispositivo_non_lo_permette(demo, monkeypatch):
    from core import bacnet as bn
    backend, b = demo
    old = name_of(b, 1001)

    def denied(*args, **kwargs):
        raise bn.BacnetError("error", "scrittura non permessa (property: write-access-denied)", "write-access-denied")
    monkeypatch.setattr(b.engine, "write", denied)
    done = finished(b)
    assert b.renameDevice(1001, "Nome nuovo") == ""
    assert wait_for(lambda: done)
    instance, ok, text = done[0]
    assert (instance, ok) == (1001, False)
    assert "non permette di cambiare il nome dall'esterno" in text and "programma di configurazione" in text
    assert name_of(b, 1001) == old


def test_luogo_del_dispositivo_anche_nell_elenco(demo):
    backend, b = demo
    b.selectNode("dev:1001")
    assert wait_for(lambda: b.device == 1001)
    b.writeIndexed("device,1001", "location", "Piano 3, sala server", "", "")
    assert wait_for(lambda: next(d["location"] for d in b.devices.items if d["instance"] == 1001)
                    == "Piano 3, sala server")
    assert b.deviceInfo["location"] == "Piano 3, sala server"


# ------------------------------------------------------------------ il dialogo in Esplora
def test_il_dialogo_rinomina(app):
    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QSettings, QUrl, Q_ARG
    from PySide6.QtQml import QQmlApplicationEngine
    from frontend.backend import Backend
    from frontend.theme import Theme
    QSettings().clear()
    theme, backend, engine = Theme(), Backend(), QQmlApplicationEngine()
    theme.intro = False
    errors = []
    engine.warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
    for name, obj in (("theme", theme), ("backend", backend), ("bacnet", backend.bacnet)):
        engine.rootContext().setContextProperty(name, obj)
    try:
        engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
        win = engine.rootObjects()[0]
        b = start_demo(backend)
        QMetaObject.invokeMethod(win, "go", Q_ARG("QVariant", win.property("pageBacnetExplore")))
        b.selectNode("dev:1002")
        assert wait_for(lambda: win.findChild(QObject, "renameDeviceDialog") is not None and b.device == 1002)
        dialog = win.findChild(QObject, "renameDeviceDialog")
        field = win.findChild(QObject, "renameDeviceField")
        QMetaObject.invokeMethod(dialog, "openFor", Q_ARG("QVariant", ""))
        assert wait_for(lambda: dialog.property("opened"))
        assert field.property("text") == name_of(b, 1002)                     # parte dal nome di adesso
        field.setProperty("text", name_of(b, 1001))                            # gia' usato: resta aperto
        QMetaObject.invokeMethod(dialog, "confirm")
        assert "device,1001" in dialog.property("error") and dialog.property("opened")
        field.setProperty("text", "Sala riunioni piano 2")
        QMetaObject.invokeMethod(dialog, "confirm")
        assert wait_for(lambda: not dialog.property("opened"))
        assert name_of(b, 1002) == "Sala riunioni piano 2"
        assert wait_for(lambda: tree_label(b, 1002) == "Sala riunioni piano 2")
        assert not [e for e in errors if "BacnetDeviceView.qml" in e], errors
    finally:
        for obj in [*engine.rootObjects(), engine]:
            obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        backend.shutdown()
        QCoreApplication.processEvents()


# ------------------------------------------------------------------ 7.13.4: Device ID
def tool_done(b, name="devid"):
    return wait_for(lambda: name not in b.toolBusy, timeout=20)


def test_cambia_il_device_id(demo):
    backend, b = demo
    b.selectNode("dev:1001")
    assert wait_for(lambda: b.device == 1001)
    name = name_of(b, 1001)
    b.changeDeviceId("1001", " 1050 ")
    assert tool_done(b)
    text = b.toolText["devid"]
    assert "device,1001 → device,1050" in text and name in text, text
    instances = [d["instance"] for d in b.devices.items]
    assert 1050 in instances and 1001 not in instances
    assert name_of(b, 1050) == name                            # nome e dati riletti
    ids = [r["id"] for r in b.explorer.items]
    assert "dev:1050" in ids and "dev:1001" not in ids         # nell'albero il numero nuovo
    assert wait_for(lambda: b.device == 1050)                  # e si apre da solo
    assert str(b.engine.read(1050, "device,1050", "object-name")) == name


def test_device_id_non_valido_o_gia_usato(demo):
    backend, b = demo
    for value, words in (("abc", "da 0 a 4194302"), ("4194303", "da 0 a 4194302"), ("-1", "da 0 a 4194302"),
                         ("1001", "ha già questo numero"), ("1002", "già un dispositivo trovato")):
        b.changeDeviceId("1001", value)
        assert "devid" not in b.toolBusy                       # si ferma prima di scrivere
        assert b.toolText["devid"].startswith("Non riuscito") and words in b.toolText["devid"], (value, b.toolText)
    # un dispositivo che risponde con quel numero ma non e' nell'elenco: il Who-Is lo trova
    b.forgetDevice(1002)
    b.changeDeviceId("1001", "1002")
    assert tool_done(b)
    assert "risponde già un dispositivo come device,1002" in b.toolText["devid"]
    assert str(b.engine.read(1001, "device,1001", "object-name")) == name_of(b, 1001)   # non toccato


def test_device_id_rifiutato_o_non_applicato(demo, monkeypatch):
    from core import bacnet as bn
    backend, b = demo

    def denied(*args, **kwargs):
        raise bn.BacnetError("error", "scrittura non permessa (property: write-access-denied)", "write-access-denied")
    monkeypatch.setattr(b.engine, "write", denied)
    b.changeDeviceId("1001", "1060")
    assert tool_done(b)
    assert "non permette di cambiare il Device ID dall'esterno" in b.toolText["devid"]
    # accetta la scrittura ma continua a rispondere con il numero vecchio (serve un riavvio)
    monkeypatch.setattr(b.engine, "write", lambda *args, **kwargs: None)
    b.changeDeviceId("1001", "1060")
    assert tool_done(b)
    assert "risponde ancora con il numero vecchio" in b.toolText["devid"]
    assert 1001 in [d["instance"] for d in b.devices.items]

