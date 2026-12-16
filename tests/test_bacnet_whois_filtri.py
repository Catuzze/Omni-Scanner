"""7.13.5: i filtri del Who-Is non restano attaccati.

Segnalazione dall'impianto: dopo l'aggiornamento, su 160 dispositivi al Who-Is ne rispondeva uno
solo (un altro client li trovava tutti). Causa: il clic destro "Chiedi di nuovo solo a lui (Who-Is)"
scriveva l'istanza del dispositivo nelle opzioni del Who-Is, che restavano salvate: da li' in
poi ogni "Cerca dispositivi", anche dopo un riavvio, chiedeva solo a quell'istanza.
- "solo a lui" (bacnet.discoverDevice) fa una ricerca singola senza toccare le opzioni;
- le opzioni (da istanza, a istanza, indirizzo) valgono finche' l'app e' aperta: alla
  riapertura il Who-Is torna a tutta la rete, e quelle salvate dalle versioni prima si tolgono.
Contro la rete virtuale della Demo.
"""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.bacnet_sim import DEMO_ALL  # noqa: E402

FILTERS = ("whoLow", "whoHigh", "whoAddress")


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
    QCoreApplication.setApplicationName("test_bacnet_whois_filtri")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def clean(app):
    from PySide6.QtCore import QSettings
    QSettings().clear()
    yield
    QSettings().clear()


def start(backend):
    b = backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    return b


def search(b):
    b.discover()
    assert wait_for(lambda: not b.discovering, timeout=15)
    return sorted(d["instance"] for d in b.devices.items)


def test_solo_a_lui_non_cambia_le_opzioni(clean):
    from PySide6.QtCore import QCoreApplication
    from frontend.backend import Backend
    backend = Backend()
    try:
        b = start(backend)
        assert len(search(b)) == len(DEMO_ALL)
        b.discoverDevice(2001)                                 # clic destro "Chiedi di nuovo solo a lui"
        assert wait_for(lambda: not b.discovering, timeout=15)
        assert any("istanze 2001–2001" in r["message"] for r in backend._log.items)
        assert [b.fields[k] for k in FILTERS] == ["", "", ""]   # le opzioni restano com'erano
        assert len(b.devices.items) == len(DEMO_ALL)           # gli altri restano nell'elenco
        b.clearDevices()
        assert len(search(b)) == len(DEMO_ALL)                 # e la ricerca dopo li trova tutti
    finally:
        backend.shutdown()
        QCoreApplication.processEvents()


def test_le_opzioni_non_restano_alla_riapertura(clean):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().setValue("bacnet/whoLow", "2001")              # rimaste da una versione di prima
    QSettings().setValue("bacnet/whoHigh", "2001")
    QSettings().setValue("bacnet/whoAddress", "192.168.1.20")
    first = Backend()
    try:
        assert [first.bacnet.fields[k] for k in FILTERS] == ["", "", ""]
        assert not any(QSettings().contains(f"bacnet/{k}") for k in FILTERS)   # tolte
        first.bacnet.setField("whoLow", "100")                 # mentre l'app e' aperta valgono
        first.bacnet.setField("whoAddress", "10.0.0.5")
        assert first.bacnet.fields["whoLow"] == "100" and first.bacnet.fields["whoAddress"] == "10.0.0.5"
    finally:
        first.shutdown()
        QCoreApplication.processEvents()
    again = Backend()                                          # alla riapertura: tutta la rete
    try:
        assert [again.bacnet.fields[k] for k in FILTERS] == ["", "", ""]
        assert again.bacnet.fields["whoWait"] == "3"           # le altre impostazioni restano salvate
    finally:
        again.shutdown()
        QCoreApplication.processEvents()
