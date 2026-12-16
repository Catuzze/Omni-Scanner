"""Ricontrollo della 7.18.2, RI-01 (variante di BS-01): una scrittura confermata su A il cui
invio parte tardi non deve mai arrivare al dispositivo collegato dopo.

Il caso del ricontrollo: due server, slave 1 e holding 0, A = 100 e B = 200. Si legge A, si
conferma "Scrivi valore..." (destinatario A, valido), ma il lavoro in sottofondo che manda il
comando parte solo dopo che il tecnico si e' scollegato da A e collegato a B: nella 7.18.2 B
passava da 200 a 100. La prova trattiene solo la partenza del lavoro (come il banco del
ricontrollo: schedulazione controllata, non una misura di quanto spesso capiti da solo); il
comando Modbus e i due server sono veri.

Regola dopo la correzione: il motore cambia dispositivo (connessione, disconnessione) solo
tenendo `_link_io`, e il lavoro di scrittura controlla la connessione tenendo lo stesso lucchetto
fino alla fine dell'invio. Quindi: comando non ancora partito e connessione cambiata -> non
inviato, con il motivo; comando gia' sul filo -> arriva ad A, e la disconnessione aspetta che
finisca; l'esito resta di A (nessuna rilettura sul dispositivo nuovo).
"""
import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from tests.test_backend_e2e import app, backend, messages, wait_for  # noqa: E402,F401
from tests.test_destinatario_lettura import connect, disconnect, read, two_servers  # noqa: E402,F401


class Held:
    """Trattiene la partenza dei lavori di scrittura (writeValueTo / writeRegisterDirect)."""

    def __init__(self, b, monkeypatch):
        self.works = []
        original = b._thread

        def thread(target, *args):
            name = getattr(target, "__qualname__", "")
            if "writeValueTo" in name or "writeRegisterDirect" in name:
                self.works.append((target, args))
                return
            original(target, *args)

        monkeypatch.setattr(b, "_thread", thread)

    def release(self):
        for target, args in self.works:
            threading.Thread(target=target, args=args, daemon=True).start()
        self.works = []


def results_of(b):
    results = []
    b.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    return results


def test_scrittura_confermata_su_a_non_parte_verso_b(two_servers, backend, monkeypatch):
    (a, port_a), (b_srv, port_b) = two_servers
    connect(backend, port_a)
    read(backend)
    target = backend.writeTarget(0)
    assert target["ok"]
    held = Held(backend, monkeypatch)
    results = results_of(backend)
    backend.writeValueTo(target, "100", "Raw")         # confermata con A valido
    assert len(held.works) == 1 and not results
    disconnect(backend)
    connect(backend, port_b)
    held.release()                                      # il lavoro parte adesso, con B collegato
    assert wait_for(lambda: results, 5)
    QCoreApplication.processEvents()
    ok, message = results[0]
    assert not ok
    assert f"127.0.0.1:{port_a}" in message
    assert b_srv.read_holding(0, 1) == [200]            # B non ha ricevuto niente
    assert a.read_holding(0, 1) == [100]
    assert any("Scrittura non eseguita" in m and f"127.0.0.1:{port_a}" in m for m in messages(backend))
    assert not any(m.startswith("Scrittura riuscita") for m in messages(backend))


def test_scrittura_diretta_fc06_confermata_su_a_non_parte_verso_b(two_servers, backend, monkeypatch):
    """FC06 diretto: il destinatario e' la connessione aperta quando si conferma."""
    (a, port_a), (b_srv, port_b) = two_servers
    connect(backend, port_a)
    held = Held(backend, monkeypatch)
    results = []
    backend.directWriteFinished.connect(lambda ok, message: results.append((ok, message)))
    backend.writeRegisterDirect("1", "0", "55", "0-based")
    assert len(held.works) == 1 and backend.directWriteBusy
    disconnect(backend)
    connect(backend, port_b)
    held.release()
    assert wait_for(lambda: results, 5)
    QCoreApplication.processEvents()
    assert not results[0][0]
    assert f"127.0.0.1:{port_a}" in results[0][1]
    assert not backend.directWriteBusy
    assert b_srv.read_holding(0, 1) == [200] and a.read_holding(0, 1) == [100]


def test_scrittura_gia_sul_filo_arriva_ad_a_e_resta_di_a(two_servers, backend, monkeypatch):
    """Il comando e' gia' partito quando il tecnico si scollega: arriva ad A (il destinatario
    confermato), la disconnessione aspetta la fine dell'invio, e l'esito non diventa una
    scrittura riuscita sul dispositivo nuovo (niente rilettura su B)."""
    (a, port_a), (b_srv, port_b) = two_servers
    connect(backend, port_a)
    read(backend)
    target = backend.writeTarget(0)
    engine = backend.engine
    on_wire, go = threading.Event(), threading.Event()
    real_write = engine.write_register

    def slow_write(*args, **kwargs):
        on_wire.set()
        assert go.wait(5)
        return real_write(*args, **kwargs)

    monkeypatch.setattr(engine, "write_register", slow_write)
    results = results_of(backend)
    backend.writeValueTo(target, "123", "Raw")
    assert on_wire.wait(5)
    backend.disconnectDevice()
    # la disconnessione e' chiesta ma aspetta: il motore resta su A finche' l'invio non finisce
    for _ in range(20):
        QCoreApplication.processEvents()
    assert backend.connectionState == "disconnecting"
    go.set()
    assert wait_for(lambda: backend.connectionState == "disconnected")
    assert wait_for(lambda: results, 5)
    assert results[0][0]
    assert a.read_holding(0, 1) == [123]
    connect(backend, port_b)
    QCoreApplication.processEvents()
    assert b_srv.read_holding(0, 1) == [200]
    # nessuna rilettura partita da quell'esito: la tabella resta quella di A, di una connessione chiusa
    assert backend.registers.get(0)["decimal"] == "100"
    assert backend.readerSnapshotState == "session"
    assert any("Scrittura riuscita" in m for m in messages(backend))
    assert any(f"127.0.0.1:{port_a}" in m and "cambio di connessione" in m for m in messages(backend))


def test_scrittura_durante_la_riconnessione_resta_sullo_stesso_dispositivo(two_servers, backend, monkeypatch):
    """Collegamento perso e ripreso (stessa connessione, stesso dispositivo): la scrittura
    confermata parte e arriva ad A; B non riceve niente."""
    (a, port_a), (b_srv, _) = two_servers
    connect(backend, port_a)
    read(backend)
    target = backend.writeTarget(0)
    backend.engine.disconnect()                         # il socket cade (non e' il tecnico)
    held = Held(backend, monkeypatch)
    results = results_of(backend)
    backend.writeValueTo(target, "77", "Raw")
    assert backend.engine.reconnect(retries=1, backoff=0)
    held.release()
    assert wait_for(lambda: results, 5)
    assert results[0][0], results
    assert a.read_holding(0, 1) == [77] and b_srv.read_holding(0, 1) == [200]


def test_il_dialogo_non_si_chiude_mentre_scrive(two_servers, backend, monkeypatch):
    """Il dialogo occupato resta aperto fino all'esito (Esc e Annulla no), cosi' l'esito non
    finisce in un dialogo riaperto per un'altra riga."""
    from PySide6.QtQuick import QQuickWindow  # noqa: F401
    from PySide6.QtCore import QObject, Qt
    from tests.finestra import close_window, go, key, open_window, until
    import tempfile
    from pathlib import Path
    ctx = open_window(Path(tempfile.mkdtemp()), monkeypatch, backend=backend)
    try:
        (a, port_a), _ = two_servers
        connect(backend, port_a)
        read(backend)
        go(ctx, 2)
        page = ctx.win.findChild(QObject, "writeDialog")
        assert until(lambda: page is not None)
        held = Held(backend, monkeypatch)
        page.openFor(0)
        assert until(lambda: page.property("visible"))
        page.submit()
        assert page.property("busy") and len(held.works) == 1
        key(ctx, Qt.Key_Escape)
        for _ in range(10):
            QCoreApplication.processEvents()
        assert page.property("visible"), "il dialogo occupato non si chiude con Esc"
        held.release()
        assert until(lambda: not page.property("visible"))
        assert a.read_holding(0, 1) == [100]
    finally:
        close_window(ctx)
