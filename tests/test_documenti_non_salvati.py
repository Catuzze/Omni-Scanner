"""7.18.2 (BS-02, BS-03 del controllo della 7.18.1): il lavoro non salvato non si perde.

BS-03: aprire un elenco del Monitor che non va (oltre 1000 righe, vuoto, illeggibile, di un
altro formato, tutte righe non valide) lasciava l'elenco di prima vuoto: si fermava e svuotava
prima di controllare. Ora si controlla tutto prima e l'elenco di prima resta com'era (righe,
modifiche non salvate, storico, intervallo).

BS-02: chiudendo la finestra con l'elenco del Monitor o la mappa di decodifica non salvati si
perdeva tutto senza domande. Ora la finestra chiede: Salva, Chiudi senza salvare o Annulla.
"""
import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl  # noqa: E402

from tests.test_backend_e2e import app, backend, messages  # noqa: E402,F401


def add_row(b, address="10", label="Da conservare"):
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"),
                       ("address", address), ("type", "UINT16"), ("label", label)):
        b.setMonitorField(key, value)
    b.addMonitorRow()


def state(b):
    return ([(r["slave"], r["addressText"], r["name"]) for r in b.monitorRows.items], b.monitorDirty,
            b.monitorFields["interval"])


def monitor_file(tmp_path, rows, name="elenco.json", **extra):
    from frontend.backend import MONITOR_FORMAT
    data = {"format": MONITOR_FORMAT, "version": 1, "interval": 2500, "rows": rows, **extra}
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return QUrl.fromLocalFile(str(path))


def valid_rows(n):
    return [{"slave": 1, "table": "Holding Registers", "address": i, "type": "UINT16"} for i in range(n)]


@pytest.fixture
def kept(backend):
    add_row(backend)
    backend.setMonitorField("interval", "700")
    before = state(backend)
    assert before[1] and before[0] == [(1, "HR 10", "Da conservare")]
    return before


def test_oltre_il_limite_non_tocca_l_elenco(backend, kept, tmp_path):
    from frontend.backend import MONITOR_MAX_ROWS
    backend.loadMonitorConfig(monitor_file(tmp_path, valid_rows(MONITOR_MAX_ROWS + 1)))
    assert state(backend) == kept
    assert any(f"al massimo {MONITOR_MAX_ROWS}" in m for m in messages(backend, "error"))
    # 1000 righe esatte si aprono (e sostituiscono l'elenco: e' quello che si e' chiesto)
    backend.loadMonitorConfig(monitor_file(tmp_path, valid_rows(MONITOR_MAX_ROWS)))
    assert backend.monitorRows.count == MONITOR_MAX_ROWS and not backend.monitorDirty


@pytest.mark.parametrize("content", ["", "{non e' json", json.dumps({"format": "altro", "rows": []}),
                                     json.dumps([1, 2, 3])])
def test_file_illeggibile_o_di_altro_formato(backend, kept, tmp_path, content):
    path = tmp_path / "rotto.json"
    path.write_text(content, encoding="utf-8")
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(path)))
    assert state(backend) == kept


def test_file_che_non_c_e(backend, kept, tmp_path):
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "manca.json")))
    assert state(backend) == kept


def test_elenco_vuoto_o_senza_righe_valide(backend, kept, tmp_path):
    backend.loadMonitorConfig(monitor_file(tmp_path, []))
    assert state(backend) == kept
    assert any("nessuna riga" in m for m in messages(backend, "error"))
    backend.loadMonitorConfig(monitor_file(tmp_path, [{"slave": 999, "table": "Holding Registers", "address": 1},
                                                      {"table": "Boh"}]))
    assert state(backend) == kept


def test_elenco_in_parte_valido_dice_cosa_ha_aperto(backend, kept, tmp_path):
    """Un file con righe buone e righe da scartare si apre (le buone) e lo dice: avviso nel
    log con il numero delle scartate, e l'elenco resta "da salvare" (non e' quello del file)."""
    rows = valid_rows(2) + [{"slave": 0, "table": "Holding Registers", "address": 5}]
    backend.loadMonitorConfig(monitor_file(tmp_path, rows))
    assert backend.monitorRows.count == 2 and backend.monitorDirty
    assert any("1 scartate" in m for m in messages(backend, "warning"))


def test_il_monitor_in_corso_non_si_ferma_per_un_file_sbagliato(backend, kept, tmp_path):
    backend._demo_engine.error_rate = 0
    backend.toggleConnection({"mode": "TCP", "host": "x", "port": "502", "timeout": "1", "demo": True})
    from tests.test_backend_e2e import wait_for
    assert wait_for(lambda: backend.connected)
    backend.startMonitor()
    assert wait_for(lambda: backend.monitorRows.get(0)["valueText"] not in ("—", ""))
    history = len(backend._monitor_history[backend.monitorRows.get(0)["key"]])
    backend.loadMonitorConfig(monitor_file(tmp_path, valid_rows(1001)))
    assert backend.monitorRunning
    assert len(backend._monitor_history[backend.monitorRows.get(0)["key"]]) >= history
    backend.stopMonitor()


def test_documenti_non_salvati(backend, tmp_path):
    """L'elenco di cio' che si perderebbe chiudendo: Monitor e mappa, solo se non vuoti."""
    assert backend.unsavedDocuments == []
    add_row(backend)
    docs = backend.unsavedDocuments
    assert [d["id"] for d in docs] == ["monitor"] and "1 riga" in docs[0]["detail"]
    backend._last_values, backend._last_spec = [1, 2], {"regtype": "Holding Registers", "address": 0, "count": 2,
                                                        "slave": 1}
    backend.setDecodeField("address", "0")
    backend.setDecodeField("label", "Temperatura")
    backend.addDecodeEntry()
    assert [d["id"] for d in backend.unsavedDocuments] == ["monitor", "map"]
    backend.saveMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "m.json")))
    assert [d["id"] for d in backend.unsavedDocuments] == ["map"]
    backend.saveDecodeProfile(QUrl.fromLocalFile(str(tmp_path / "p.json")))
    assert backend.unsavedDocuments == []
    # un elenco svuotato non e' lavoro da salvare
    backend.clearMonitorRows()
    assert backend.unsavedDocuments == []


def test_profilo_della_mappa_vuoto_non_cancella_la_mappa(backend, tmp_path):
    backend._last_values, backend._last_spec = [1], {"regtype": "Holding Registers", "address": 0, "count": 1, "slave": 1}
    backend.setDecodeField("address", "0")
    backend.setDecodeField("label", "Da conservare")
    backend.addDecodeEntry()
    for content in ({"entries": []}, {"entries": [{"type": "BOH", "address": 1}]}):
        (tmp_path / "p.json").write_text(json.dumps(content), encoding="utf-8")
        backend.loadDecodeProfile(QUrl.fromLocalFile(str(tmp_path / "p.json")))
        assert [e["label"] for e in backend._decode_map] == ["Da conservare"] and backend.decodeDirty


# ------------------------------------------------------------- sulla finestra vera
@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    yield ctx
    close_window(ctx)


def add_row_with_mouse(ui):
    """Aggiungi riga dal modulo del Monitor, con i clic veri."""
    from tests.finestra import click, go, named, until
    b = ui.backend
    go(ui, 3)
    add = named(ui, "monitorAddRow")
    click(ui, add)
    assert until(lambda: add.property("opened"))
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("address", "10"), ("type", "UINT16"),
                       ("label", "Da non perdere")):
        b.setMonitorField(key, value)
    click(ui, named(ui, "monitorAddConfirm"))
    assert until(lambda: b.monitorRows.count == 1 and b.monitorDirty)


def test_chiusura_chiede_annulla_lascia_tutto(ui, tmp_path):
    from tests.finestra import click, named, own_errors, shot, spin, until
    add_row_with_mouse(ui)
    ui.win.close()                       # come la X della finestra: un QCloseEvent
    spin(0.2)
    assert ui.win.isVisible()
    dialog = named(ui, "unsavedSave_monitor")
    shot(ui, tmp_path / "bs02_domanda.png")
    click(ui, named(ui, "unsavedCancel"))
    assert until(lambda: not visible_dialog(ui))
    assert ui.win.isVisible() and ui.backend.monitorRows.count == 1 and ui.backend.monitorDirty
    assert dialog is not None and not own_errors(ui), own_errors(ui)


def visible_dialog(ui):
    from tests.finestra import visible
    return visible(ui, "unsavedCancel")


def test_chiusura_dopo_il_salvataggio_e_riapertura(ui, tmp_path):
    """Salva dal dialogo (il file scelto lo passa il FileDialog: qui lo stesso comando) e la
    chiusura continua da sola; in un Backend nuovo il file si riapre uguale."""
    from tests.finestra import named, spin, until
    add_row_with_mouse(ui)
    ui.win.close()
    spin(0.2)
    named(ui, "unsavedSave_monitor")
    ui.backend.saveMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "elenco.json")))
    assert until(lambda: not ui.win.isVisible())
    from frontend.backend import Backend
    other = Backend()
    try:
        other.loadMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "elenco.json")))
        assert [(r["slave"], r["addressText"], r["name"], r["valueText"]) for r in other.monitorRows.items] == \
            [(1, "HR 10", "Da non perdere", "—")]          # nessun valore "nuovo" solo perche' aperto
        assert not other.monitorDirty and not other.monitorRunning
    finally:
        other.shutdown()


def test_salvataggio_non_riuscito_non_chiude(ui, tmp_path):
    from tests.finestra import named, spin
    add_row_with_mouse(ui)
    ui.win.close()
    spin(0.2)
    named(ui, "unsavedSave_monitor")
    ui.backend.saveMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "cartella-che-non-c-e" / "elenco.json")))
    spin(0.3)
    assert ui.win.isVisible() and visible_dialog(ui) and ui.backend.monitorDirty


def test_chiudi_senza_salvare(ui):
    from tests.finestra import click, named, spin, until
    add_row_with_mouse(ui)
    ui.win.close()
    spin(0.2)
    click(ui, named(ui, "unsavedDiscard"))
    assert until(lambda: not ui.win.isVisible())


def test_senza_modifiche_si_chiude_subito(ui):
    from tests.finestra import spin, until
    ui.win.close()
    spin(0.2)
    assert until(lambda: not ui.win.isVisible())


def test_aggiorna_senza_salvare_poi_l_app_esce(ui):
    """Qt 6: quit() chiede alle finestre di chiudersi. Dopo "Aggiorna senza salvare" la chiusura e'
    decisa: la domanda non deve tornare (se no l'app non uscirebbe mentre parte l'installer)."""
    from PySide6.QtCore import QMetaObject, Q_ARG
    from tests.finestra import click, named, spin, until
    add_row_with_mouse(ui)
    called = []
    ui.backend.installUpdate = lambda: called.append(True)        # niente download: basta sapere che parte
    QMetaObject.invokeMethod(ui.win, "guardUnsaved", Q_ARG("QVariant", None), Q_ARG("QVariant", "Aggiorna senza salvare"))
    spin(0.2)
    assert named(ui, "unsavedDiscard").property("text") == "Aggiorna senza salvare"
    click(ui, named(ui, "unsavedDiscard"))
    spin(0.2)
    ui.backend.exitDecided.emit()      # installer avviato (_update_downloaded)
    assert until(lambda: ui.win.property("closeConfirmed"))
    ui.win.close()                     # quello che fa quit() dopo l'installer
    assert until(lambda: not ui.win.isVisible())


def test_aggiornamento_che_non_parte_non_toglie_la_domanda(ui):
    """Revisione 7.18.4: dopo "Aggiorna senza salvare" il download falliva (o l'app non era installata)
    ma `closeConfirmed` restava vero, e alla chiusura dopo il lavoro si perdeva senza domanda.
    Qui l'aggiornamento non parte (nessuna versione trovata): nessun `exitDecided`."""
    from PySide6.QtCore import QMetaObject, Q_ARG
    from tests.finestra import click, named, spin, until
    add_row_with_mouse(ui)
    QMetaObject.invokeMethod(ui.win, "guardUnsaved", Q_ARG("QVariant", None), Q_ARG("QVariant", "Aggiorna senza salvare"))
    spin(0.2)
    click(ui, named(ui, "unsavedDiscard"))
    spin(0.3)
    assert not ui.win.property("closeConfirmed")
    ui.win.close()
    spin(0.3)
    assert ui.win.isVisible()          # la domanda torna: la finestra resta aperta
    assert until(lambda: named(ui, "unsavedDiscard").property("visible"))
