"""7.18.2 (BS-04 del controllo della 7.18.1): con il collegamento caduto la barra diceva
"Connesso" in verde e il Monitor "1 in linea", accanto all'errore "il dispositivo ha chiuso la
connessione". Ora si distinguono tre casi:

- collegamento caduto (socket chiuso o reimpostato): barra "Collegamento perso" in rosso, con
  Riconnetti; nel Monitor lo slave e' "collegamento perso", non "in linea";
- slave che tace su un TCP aperto (timeout): la barra resta "Connesso", lo slave "nessuna risposta";
- eccezione Modbus da un dispositivo vivo: tutto in linea, l'errore e' del blocco.

La prima risposta riuscita toglie lo stato di errore.
"""
import os
import socket
import struct
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_backend_e2e import app, backend, messages, wait_for  # noqa: E402,F401


class LineServer:
    """Server Modbus TCP minimo: FC03 risponde 7 a ogni registro; `mode` "drop" chiude il socket
    alla richiesta, "mute" non risponde (socket aperto), "exception" risponde con l'eccezione 02."""

    def __init__(self):
        self.mode = "ok"
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.clients = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.clients.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        while True:
            try:
                head = conn.recv(12)
            except OSError:
                return
            if len(head) < 12:
                return
            if self.mode == "drop":
                conn.close()
                return
            if self.mode == "mute":
                continue
            tid, _, _, uid, fc, _, count = struct.unpack(">HHHBBHH", head)
            if self.mode == "exception":
                body = bytes([fc | 0x80, 2])
            else:
                body = bytes([fc, 2 * count]) + b"".join(struct.pack(">H", 7) for _ in range(count))
            try:
                conn.sendall(struct.pack(">HHHB", tid, 0, len(body) + 1, uid) + body)
            except OSError:
                return

    def close(self):
        self.sock.close()
        for conn in self.clients:
            try:
                conn.close()
            except OSError:
                pass


@pytest.fixture
def line():
    srv = LineServer()
    yield srv
    srv.close()


def connect(b, port, timeout="0.3"):
    b.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port), "timeout": timeout, "demo": False})
    assert wait_for(lambda: b.connected), messages(b)


def read_once(b):
    count = len(messages(b))
    b.readOnce()
    assert wait_for(lambda: not b._reader_once_busy and len(messages(b)) > count, 10)


def setup_reader(b):
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("address", "0"), ("count", "1")):
        b.setReaderField(key, value)


def test_socket_chiuso_dal_dispositivo(line, backend):
    connect(backend, line.port)
    setup_reader(backend)
    read_once(backend)
    assert not backend.linkLost and backend.readerFailure == ""
    line.mode = "drop"
    read_once(backend)
    assert "chiuso la connessione" in backend.readerFailure
    # la barra non e' piu' "Connesso" in verde: collegamento perso, con il motivo
    assert backend.connected and backend.linkLost
    assert "chiuso la connessione" in backend.linkError
    # la prossima risposta lo toglie (pymodbus riapre il socket da solo)
    line.mode = "ok"
    read_once(backend)
    assert backend.readerFailure == "" and not backend.linkLost
    assert any("Collegamento di nuovo attivo" in m for m in messages(backend, "success"))


def test_riconnetti_dalla_barra(line, backend):
    connect(backend, line.port)
    setup_reader(backend)
    line.mode = "drop"
    read_once(backend)
    assert backend.linkLost
    line.mode = "ok"
    backend.reconnectNow()
    assert wait_for(lambda: not backend.reconnecting and not backend.linkLost, 10)
    assert any("Riconnesso a" in m for m in messages(backend, "success"))


def test_slave_che_tace_non_e_un_collegamento_perso(line, backend):
    connect(backend, line.port)
    setup_reader(backend)
    line.mode = "mute"
    read_once(backend)
    assert backend.readerFailure and "non ha risposto" in backend.readerFailure
    assert backend.connected and not backend.linkLost


def test_eccezione_modbus_da_un_dispositivo_vivo(line, backend):
    connect(backend, line.port)
    setup_reader(backend)
    line.mode = "drop"
    read_once(backend)
    assert backend.linkLost
    line.mode = "exception"
    read_once(backend)
    assert backend.readerFailure and not backend.linkLost     # ha risposto: il collegamento c'e'


def monitor_row(b, address="0"):
    for key, value in (("slave", "1"), ("regtype", "Holding Registers"), ("addrStyle", "0-based"),
                       ("address", address), ("type", "UINT16"), ("interval", "200")):
        b.setMonitorField(key, value)
    b.addMonitorRow()


def test_monitor_collegamento_perso_non_in_linea(line, backend):
    backend.autoReconnect = False
    connect(backend, line.port)
    monitor_row(backend)
    backend.startMonitor()
    assert wait_for(lambda: "1 in linea" in backend.monitorSlavesText, 10), backend.monitorSlavesText
    line.mode = "drop"
    assert wait_for(lambda: backend.monitorSlaves.count and backend.monitorSlaves.get(0)["state"] == "nolink", 10)
    assert "in linea" not in backend.monitorSlavesText and "collegamento perso" in backend.monitorSlavesText
    assert wait_for(lambda: backend.linkLost, 2)
    line.mode = "ok"
    assert wait_for(lambda: backend.monitorSlaves.get(0)["state"] == "ok" and not backend.linkLost, 10)
    assert "1 in linea" in backend.monitorSlavesText
    backend.stopMonitor()


def test_monitor_slave_che_tace(line, backend):
    connect(backend, line.port)
    monitor_row(backend)
    backend.startMonitor()
    assert wait_for(lambda: "1 in linea" in backend.monitorSlavesText, 10)
    line.mode = "mute"
    assert wait_for(lambda: backend.monitorSlaves.get(0)["state"] in ("silent", "offline"), 10)
    assert "1 in linea" not in backend.monitorSlavesText and not backend.linkLost
    backend.stopMonitor()


def test_monitor_eccezione_resta_in_linea(line, backend):
    connect(backend, line.port)
    monitor_row(backend)
    backend.startMonitor()
    assert wait_for(lambda: "1 in linea" in backend.monitorSlavesText, 10)
    line.mode = "exception"
    assert wait_for(lambda: backend.monitorRows.get(0)["state"] == "error", 10)
    assert backend.monitorSlaves.get(0)["state"] == "warn" and "1 in linea" in backend.monitorSlavesText
    backend.stopMonitor()


def test_monitor_server_fermato_con_riconnessione_automatica(backend):
    """La variante del controllo: il Server TCP si ferma durante il Monitor, riconnessione
    automatica accesa. Mentre le righe sono in errore la striscia non dice "1 in linea" e la
    barra dice che si sta riconnettendo o che il collegamento e' perso, mai "Connesso"."""
    from core.modbus import ModbusServerEngine
    from tests.test_backend_e2e import free_port
    srv = ModbusServerEngine(device_id=1)
    port = free_port()
    srv.start_tcp("127.0.0.1", port)
    try:
        backend.autoReconnect = True
        connect(backend, port)
        monitor_row(backend)
        backend.startMonitor()
        assert wait_for(lambda: "1 in linea" in backend.monitorSlavesText, 10)
        srv.shutdown()
        assert wait_for(lambda: backend.monitorRows.get(0)["state"] in ("error", "offline"), 10)
        seen = []
        for _ in range(40):
            wait_for(lambda: False, 0.1)
            seen.append((backend.monitorRows.get(0)["state"], backend.monitorSlavesText,
                         backend.linkLost or backend.reconnecting))
        bad = [s for s in seen if s[0] in ("error", "offline") and "1 in linea" in s[1]]
        assert not bad, bad[:3]
        assert all(s[2] for s in seen if s[0] in ("error", "offline")), seen[:5]
    finally:
        backend.stopMonitor()
        srv.shutdown()
