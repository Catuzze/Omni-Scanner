"""7.18.2 (BS-07, BS-08 del controllo della 7.18.1): BACnet fermato e riavviato.

BS-07: dopo il riavvio, aggiungere di nuovo al monitor COV lo stesso oggetto faceva una seconda
riga (23.75 "fermo" e 21 "COV"), con il conteggio "1 oggetto" e il grafico ancora sulla riga
vecchia. Ora lo stesso oggetto riprende la sua riga (storico conservato), le righe ferme si
contano a parte e si riprendono con Riprendi; dopo Ferma non riparte niente da solo.

BS-08: dopo il riavvio senza cercare i dispositivi, "Leggi gli allarmi" diceva "0 allarmi ... su
8 dispositivi" (log OK) mentre nessuno aveva risposto. Ora: esito sconosciuto, 0/8 letti, log di
errore e la lista di prima tenuta come non aggiornata; letture parziali dette come tali.

Contro la rete virtuale della Demo (non una rete BACnet/IP vera).
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.bacnet_sim import DEMO_ALL  # noqa: E402
from tests.test_bacnet_esplora import app, wait_for  # noqa: E402,F401


def messages(backend, level=None):
    return [i["message"] for i in backend._log.items if level is None or i["level"] == level]


@pytest.fixture
def demo(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    b = backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.setField("covPoll", "1")
    start(b)
    yield backend, b
    backend.shutdown()
    QCoreApplication.processEvents()


def start(b):
    b.start()
    assert wait_for(lambda: b.running)
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))


def restart(b):
    b.stop()
    assert wait_for(lambda: b.state == "stopped")
    b.start()
    assert wait_for(lambda: b.running)


def open_device(b, instance):
    b.openDevice(instance)
    assert wait_for(lambda: not b.objectsLoading and b.objects.count > 0)


def test_cov_ripreso_sulla_stessa_riga(demo):
    backend, b = demo
    focus = []
    b.covFocus.connect(focus.append)
    open_device(b, 1001)
    b.watchMany(["analog-value,1"])
    assert b.cov.count == 1 and b.covActive == 1 and focus == [0]
    assert wait_for(lambda: b.cov.get(0)["count"] >= 1, 8)
    key_before = b.cov.get(0)["covKey"]
    assert wait_for(lambda: len(b.covHistory(key_before)) >= 1)
    history = len(b.covHistory(key_before))
    restart(b)
    # dopo il riavvio niente riparte da solo: la riga e' ferma, contata a parte
    assert b.covActive == 0 and b.covStopped == 1 and b.cov.get(0)["mode"] == "fermo"
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    open_device(b, 1001)
    b.watchMany(["analog-value,1"])               # di nuovo "Al monitor" da Esplora
    assert b.cov.count == 1, [dict(r) for r in b.cov.items]     # niente seconda riga
    assert b.covActive == 1 and b.covStopped == 0 and focus[-1] == 0
    key_after = b.cov.get(0)["covKey"]
    assert key_after != key_before
    assert len(b.covHistory(key_after)) >= history            # lo storico e' rimasto
    assert wait_for(lambda: b.cov.get(0)["mode"] == "COV", 8)
    assert any("storico conservato" in m for m in messages(backend))


def test_riprendi_tutte_e_dispositivo_sconosciuto(demo):
    backend, b = demo
    open_device(b, 1001)
    b.watchMany(["analog-value,1", "analog-input,1"])
    assert b.covActive == 2
    restart(b)
    assert b.covStopped == 2
    # senza cercare i dispositivi la ripresa non riesce, e lo dice (righe ancora ferme)
    b.resumeAllCov()
    assert b.covStopped == 2 and all(r["error"].startswith("non ripreso") for r in b.cov.items)
    assert any("non ripresi" in m for m in messages(backend, "warning"))
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    b.resumeAllCov()
    assert b.covStopped == 0 and b.covActive == 2 and b.cov.count == 2
    assert wait_for(lambda: all(r["mode"] == "COV" for r in b.cov.items), 8)


def test_allarmi_dopo_il_riavvio_senza_ricerca(demo):
    backend, b = demo
    b.refreshAlarms()
    assert wait_for(lambda: not b.alarmsLoading, 15)
    assert b.alarmsStatus == "ok" and b.alarmsCoverage == f"{len(DEMO_ALL)}/{len(DEMO_ALL)} letti"
    before = b.alarms.count
    assert before > 0                                   # la Demo ha allarmi di partenza
    restart(b)
    b.refreshAlarms()
    assert wait_for(lambda: not b.alarmsLoading, 15)
    assert b.alarmsStatus == "failed"
    assert b.alarmsCoverage == f"0/{len(DEMO_ALL)} letti"
    assert "esito sconosciuto" in b.alarmsPhase and "0 allarmi" not in b.alarmsPhase
    assert any("esito sconosciuto" in m for m in messages(backend, "error"))
    # la lista di prima non sparisce: resta, segnata come non aggiornata
    assert b.alarms.count == before and all(r["stale"] for r in b.alarms.items)
    # cercati i dispositivi, la lettura torna completa e gli allarmi sono di nuovo aggiornati
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    b.refreshAlarms()
    assert wait_for(lambda: not b.alarmsLoading, 15)
    assert b.alarmsStatus == "ok" and not any(r["stale"] for r in b.alarms.items)
    assert b.unackedCount > 0
    b.acknowledgeAll()
    assert wait_for(lambda: b.unackedCount == 0, 10)


def test_allarmi_lettura_parziale(demo):
    """Un dispositivo che non risponde: lettura incompleta, gli altri letti."""
    backend, b = demo
    real = b.engine.events
    from core import bacnet as bn

    def events(instance):
        if instance == 1001:
            raise bn.BacnetError("timeout", "nessuna risposta")
        return real(instance)
    b.engine.events = events
    b.refreshAlarms()
    assert wait_for(lambda: not b.alarmsLoading, 15)
    assert b.alarmsStatus == "partial"
    assert b.alarmsCoverage == f"{len(DEMO_ALL) - 1}/{len(DEMO_ALL)} letti"
    assert "Lettura incompleta" in b.alarmsPhase and "device,1001" in b.alarmsPhase
    assert any("Lettura incompleta" in m for m in messages(backend, "warning"))


# ------------------------------------------------------------- sulla finestra vera
@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    b = ctx.backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.setField("covPoll", "1")
    yield ctx
    close_window(ctx)


def test_finestra_allarmi_esito_sconosciuto_e_cov_fermo(ui, tmp_path):
    from tests.finestra import click, go, named, own_errors, shot, texts, until
    b = ui.backend.bacnet
    start(b)
    open_device(b, 1001)
    b.watchMany(["analog-value,1"])
    assert wait_for(lambda: b.cov.get(0)["count"] >= 1, 8)
    restart(b)
    go(ui, ui.win.property("pageBacnetAlarms"))
    assert until(lambda: texts(ui, "Leggi gli allarmi"))
    click(ui, texts(ui, "Leggi gli allarmi")[0])
    assert until(lambda: b.alarmsStatus == "failed", 15)
    assert until(lambda: named(ui, "alarmsCoverage").property("text").startswith("Esito sconosciuto"))
    assert named(ui, "alarmsDiscover").isVisible()
    shot(ui, tmp_path / "bs08_allarmi.png")
    go(ui, ui.win.property("pageBacnetCov"))
    assert until(lambda: named(ui, "covStopped").property("text") == "1 fermo")
    shot(ui, tmp_path / "bs07_cov_fermo.png")
    # Cerca i dispositivi dalla pagina Allarmi, poi Riprendi nel Monitor COV
    go(ui, ui.win.property("pageBacnetAlarms"))
    click(ui, named(ui, "alarmsDiscover"))
    assert until(lambda: not b.discovering and b.devices.count == len(DEMO_ALL), 10)
    go(ui, ui.win.property("pageBacnetCov"))
    click(ui, named(ui, "covResumeAll"))
    assert until(lambda: b.covStopped == 0 and b.covActive == 1)
    assert until(lambda: b.cov.get(0)["mode"] == "COV", 8)
    shot(ui, tmp_path / "bs07_cov_ripreso.png")
    assert not own_errors(ui), own_errors(ui)
