"""7.18.2 (BS-01, BS-09 del controllo della 7.18.1): i valori a video in Lettura registri
ricordano da quale connessione vengono, e una scrittura nata da una riga letta va solo sul
dispositivo da cui la riga e' stata letta.

Il caso del controllo: due server, stesso slave 1 e holding 0, A = 100 e B = 200. Si legge A,
si passa a B senza leggere e si conferma "Scrivi valore..." sulla riga rimasta a video: prima
B passava da 200 a 100. Ora la scrittura e' rifiutata (e il server B non riceve niente) finche'
non si legge B; la scrittura diretta FC06, con il destinatario scritto dal tecnico, resta
com'era: nessuna lettura prima o dopo.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from core.modbus import ModbusServerEngine  # noqa: E402
from tests.test_backend_e2e import app, backend, free_port, messages, wait_for  # noqa: E402,F401


@pytest.fixture
def two_servers():
    servers = []
    for value in (100, 200):
        srv = ModbusServerEngine(device_id=1)
        port = free_port()
        srv.start_tcp("127.0.0.1", port)
        srv.write_holding(0, [value])
        servers.append((srv, port))
    yield servers
    for srv, _ in servers:
        srv.shutdown()


def connect(b, port, demo=False):
    b.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port), "timeout": "1", "demo": demo})
    assert wait_for(lambda: b.connected), messages(b)


def disconnect(b):
    b.disconnectDevice()
    assert wait_for(lambda: b.connectionState == "disconnected")


def read(b, address="0", count="1", regtype="Holding Registers"):
    for key, value in (("slave", "1"), ("regtype", regtype), ("addrStyle", "0-based"),
                       ("address", address), ("count", count), ("kind", "Raw")):
        b.setReaderField(key, value)
    before = b.lastReadAt, len(messages(b))
    b.readOnce()
    assert wait_for(lambda: not b._reader_once_busy and len(messages(b)) > before[1])


def write_result(b, call):
    results = []
    b.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    call()
    assert wait_for(lambda: results, 5)
    QCoreApplication.processEvents()
    return results[0]


def test_scrittura_dalla_riga_di_un_altro_dispositivo_rifiutata(two_servers, backend):
    (a, port_a), (b_srv, port_b) = two_servers
    connect(backend, port_a)
    read(backend)
    assert backend.registers.get(0)["decimal"] == "100"
    assert backend.readerSnapshotState == "live"
    assert f"TCP 127.0.0.1:{port_a}" in backend.readerOrigin
    target_a = backend.writeTarget(0)
    assert target_a["ok"] and target_a["endpoint"] == f"TCP 127.0.0.1:{port_a}"

    disconnect(backend)
    # i valori restano a video per confronto, ma sono di una connessione chiusa
    assert backend.registers.get(0)["decimal"] == "100"
    assert backend.readerSnapshotState == "offline"
    connect(backend, port_b)
    assert backend.readerSnapshotState == "session"
    assert f"127.0.0.1:{port_a}" in backend.readerSnapshotNote
    assert not backend.writeTarget(0)["ok"]

    # la riga a video (di A) non si scrive su B: ne' da un dialogo aperto adesso...
    ok, message = write_result(backend, lambda: backend.writeValue(0, "100", "Raw"))
    assert not ok and f"127.0.0.1:{port_a}" in message
    # ...ne' da un dialogo aperto prima del cambio di connessione
    ok, _ = write_result(backend, lambda: backend.writeValueTo(target_a, "100", "Raw"))
    assert not ok
    assert b_srv.read_holding(0, 1) == [200]
    assert a.read_holding(0, 1) == [100]
    assert any("Scrittura non eseguita" in m for m in messages(backend))

    # dopo una lettura di B la scrittura va, e il dialogo conosce il destinatario
    read(backend)
    assert backend.registers.get(0)["decimal"] == "200"
    assert backend.readerSnapshotState == "live"
    target_b = backend.writeTarget(0)
    assert target_b["ok"] and target_b["endpoint"] == f"TCP 127.0.0.1:{port_b}"
    ok, _ = write_result(backend, lambda: backend.writeValueTo(target_b, "201", "Raw"))
    assert ok
    assert wait_for(lambda: b_srv.read_holding(0, 1) == [201])
    assert a.read_holding(0, 1) == [100]


def test_nuova_connessione_allo_stesso_indirizzo_chiede_una_lettura(two_servers, backend):
    """Dietro lo stesso IP e porta puo' esserci un altro dispositivo (gateway, sostituzione):
    una connessione nuova chiede una lettura prima di scrivere da una riga."""
    (a, port_a), _ = two_servers
    connect(backend, port_a)
    read(backend)
    target = backend.writeTarget(0)
    disconnect(backend)
    connect(backend, port_a)
    assert backend.readerSnapshotState == "session"
    ok, _ = write_result(backend, lambda: backend.writeValueTo(target, "5", "Raw"))
    assert not ok and a.read_holding(0, 1) == [100]


def test_dialogo_aperto_prima_di_un_cambio_di_blocco(two_servers, backend):
    """Il dialogo ricorda indirizzo e tabella della riga: se intanto la tabella mostra un altro
    blocco, la stessa riga non e' piu' lo stesso registro e la scrittura e' rifiutata."""
    (a, port_a), _ = two_servers
    a.write_holding(10, [7])
    connect(backend, port_a)
    read(backend, address="0", count="1")
    target = backend.writeTarget(0)
    read(backend, address="10", count="1")
    assert backend.registers.get(0)["decimal"] == "7"
    ok, message = write_result(backend, lambda: backend.writeValueTo(target, "55", "Raw"))
    assert not ok
    assert a.read_holding(0, 1) == [100] and a.read_holding(10, 1) == [7]


def test_risposta_tardiva_della_connessione_precedente_scartata(two_servers, backend):
    """Una lettura partita su A che risponde dopo il cambio non entra nella tabella di B."""
    (a, port_a), (b_srv, port_b) = two_servers
    connect(backend, port_a)
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("address", "0"), ("count", "1")):
        backend.setReaderField(key, value)
    spec = backend._reader_spec_or_none()
    old_session = backend._session
    disconnect(backend)
    connect(backend, port_b)
    backend._reader_result(spec, [100], 1.0, None, backend._reader_request, session=old_session)
    QCoreApplication.processEvents()
    assert backend.registers.count == 0 and backend.readerSnapshotState == ""


def test_parametri_cambiati_dopo_la_lettura(two_servers, backend):
    """BS-09: cambiando indirizzo o tabella senza leggere, a video resta l'acquisizione con la
    sua provenienza e un avviso che i campi descrivono la prossima lettura."""
    (a, port_a), _ = two_servers
    connect(backend, port_a)
    read(backend)
    backend.setReaderField("addrStyle", "PLC")
    assert "40001" in backend.readerOrigin
    assert backend.readerSnapshotNote == ""
    backend.setReaderField("address", "40003")
    assert backend.readerSnapshotState == "params"
    assert "40003" in backend.readerSnapshotNote
    backend.setReaderField("regtype", "Input Registers")
    assert backend.readerSnapshotState == "params"
    assert "40001" in backend.readerOrigin and "holding" in backend.readerOrigin
    # la riga letta resta scrivibile sul registro letto (stessa connessione, tabella acquisita)
    assert backend.writeTarget(0)["ok"] and backend.writeTarget(0)["regtype"] == "Holding Registers"


def test_scrittura_diretta_fc06_invariata(two_servers, backend):
    """FC06 diretto: destinatario esplicito, nessuna lettura prima o dopo, anche con a video
    i valori di un'altra connessione."""
    (a, port_a), (b_srv, port_b) = two_servers
    connect(backend, port_a)
    read(backend)
    disconnect(backend)
    connect(backend, port_b)
    reads_before = backend.engine.get_slave_stats(1) or {}
    done = []
    backend.directWriteFinished.connect(lambda ok, message: done.append(ok))
    backend.writeRegisterDirect("1", "0", "321", "0-based")
    assert wait_for(lambda: done, 5) and done[0]
    assert wait_for(lambda: b_srv.read_holding(0, 1) == [321])
    assert backend.registers.get(0)["decimal"] == "100"      # nessuna rilettura
    assert backend.readerSnapshotState == "session"
    stats = backend.engine.get_slave_stats(1) or {}
    assert stats.get("requests", 0) - reads_before.get("requests", 0) == 1


# ------------------------------------------------------------- sulla finestra vera
@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    yield ctx
    close_window(ctx)


def test_finestra_scrivi_dalla_riga_di_un_altro_dispositivo(two_servers, ui, tmp_path):
    """Il percorso del controllo con mouse e campi veri: lettura di A, connessione a B, clic
    destro sulla riga -> Scrivi valore... Il dialogo dice su quale dispositivo scriverebbe e
    perche' non si puo'; Scrivi e' spento e Invio non scrive. B resta 200."""
    from PySide6.QtCore import Qt
    from tests.finestra import click, go, key, named, own_errors, shot, texts, texts_containing, until
    (a, port_a), (b_srv, port_b) = two_servers
    b = ui.backend
    go(ui, 2)
    connect(b, port_a)
    read(b)
    assert until(lambda: texts_containing(ui, f"Dati letti da TCP 127.0.0.1:{port_a}"))
    disconnect(b)
    connect(b, port_b)
    note = named(ui, "readerSnapshotNote")
    assert f"127.0.0.1:{port_a}" in note.property("text")
    assert until(lambda: texts_containing(ui, "Lettura precedente"))
    cell = texts(ui, "100", "QQuickListView")[0]        # la cella della tabella, non il pannello Valore
    click(ui, cell, Qt.RightButton)
    assert until(lambda: texts(ui, "Scrivi valore…"))
    click(ui, texts(ui, "Scrivi valore…")[0])
    assert until(lambda: named(ui, "writeTargetEndpoint").property("text") == f"Su TCP 127.0.0.1:{port_a}")
    refusal = named(ui, "writeRefusal")
    assert "connessione precedente" in refusal.property("text")
    confirm = named(ui, "writeConfirm")
    assert not confirm.isEnabled()
    shot(ui, tmp_path / "bs01_dialogo.png")
    click(ui, confirm)
    key(ui, Qt.Key_Return)
    from tests.finestra import spin
    spin(0.5)
    assert b_srv.read_holding(0, 1) == [200] and a.read_holding(0, 1) == [100]
    key(ui, Qt.Key_Escape)
    # dopo Leggi su B la riga e' di B e la scrittura parte
    read(b)
    assert until(lambda: not texts_containing(ui, "Lettura precedente"))
    click(ui, texts(ui, "200", "QQuickListView")[0], Qt.RightButton)
    assert until(lambda: texts(ui, "Scrivi valore…"))
    click(ui, texts(ui, "Scrivi valore…")[0])
    assert until(lambda: named(ui, "writeTargetEndpoint").property("text") == f"Su TCP 127.0.0.1:{port_b}")
    field = named(ui, "writeValue")
    field.setProperty("text", "202")
    confirm = named(ui, "writeConfirm")
    assert until(lambda: confirm.isEnabled())
    click(ui, confirm)
    assert until(lambda: b_srv.read_holding(0, 1) == [202])
    assert a.read_holding(0, 1) == [100]
    assert not own_errors(ui), own_errors(ui)
