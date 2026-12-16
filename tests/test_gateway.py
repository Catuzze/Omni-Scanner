"""Scansione attraverso un gateway Modbus TCP -> RS-485.

Un finto gateway su 127.0.0.1 (byte veri su un socket): dietro ci sono lo
slave 5, che risponde con dati, e lo slave 7, che al registro 0 risponde con
l'eccezione 02 (vivo, ma quel registro non lo ha). Per gli ID assenti il
gateway si comporta come quelli veri, ognuno a modo suo: eccezione 0x0B
(standard), 0x04 o 0x06, silenzio, oppure risponde lui con dei dati.

Fino alla 6.3.1 con i gateway "04" e "06" la scansione trovava tutti gli ID.
Ora prima di scansionare si interroga l'ID riservato 250, che nessuno slave
puo' avere: chi risponde come lui non conta.
"""
import logging
import os
import socket
import struct
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

DEVICES = {5: ("data", 1005), 7: ("exception", 2)}


class FakeGateway:
    """absent: come risponde per gli ID senza slave ("exc11", "exc04", "exc06",
    "mute", "data"); probe: se diverso, come risponde per gli ID riservati
    248-255 (alcuni gateway li rifiutano subito con 0x0A)."""

    def __init__(self, absent, probe=None, busy=None):
        """busy: {slave: volte} uno slave vero che risponde "occupato" (06) alle
        prime `volte` domande (None: sempre), poi con i dati."""
        self.absent, self.probe = absent, probe or absent
        self.busy = dict(busy or {})
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self.sock.close()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _answer(self, unit, fc):
        if unit in self.busy:
            if self.busy[unit] is None or self.busy[unit] > 0:
                if self.busy[unit] is not None:
                    self.busy[unit] -= 1
                return bytes([fc | 0x80, 6])
            return bytes([fc, 2]) + struct.pack(">H", 99)
        if unit in DEVICES:
            kind, value = DEVICES[unit]
            return bytes([fc, 2]) + struct.pack(">H", value) if kind == "data" else bytes([fc | 0x80, value])
        mode = self.probe if unit >= 248 else self.absent
        if mode == "mute":
            return None
        if mode == "data":
            return bytes([fc, 2]) + struct.pack(">H", 4242)
        return bytes([fc | 0x80, {"exc11": 11, "exc10": 10, "exc04": 4, "exc06": 6}[mode]])

    def _client(self, conn):
        with conn:
            while True:
                head = conn.recv(7)
                if len(head) < 7:
                    return
                tid, _, length, unit = struct.unpack(">HHHB", head)
                pdu = conn.recv(length - 1)
                body = self._answer(unit, pdu[0])
                if body is not None:
                    conn.sendall(struct.pack(">HHHB", tid, 0, len(body) + 1, unit) + body)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_gateway")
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
        time.sleep(0.01)
    return False


@pytest.fixture
def backend(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def scan(backend, mode, probe=None, last=12, busy=None, first=1):
    gw = FakeGateway(mode, probe, busy)
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(gw.port), "timeout": "0.2",
                              "demo": False})
    assert wait_for(lambda: backend.connected)
    backend.toggleScan(str(first), str(last))
    assert wait_for(lambda: not backend.scanning, timeout=30)
    gw.close()
    found = [row["slave"] for row in backend.devices.items]
    log = [backend._log.get(i)["message"] for i in range(backend._log.count)]
    return found, log, {row["slave"]: row for row in backend.devices.items}


@pytest.mark.parametrize("mode", ["exc04", "exc06"])
def test_gateway_che_risponde_con_un_eccezione_per_gli_assenti(backend, mode):
    """Il caso segnalato: attraverso il gateway ogni ID risultava presente."""
    found, log, rows = scan(backend, mode)
    assert found == [5, 7]
    code = mode[-2:]
    assert any(f"l'ID 250, che nessuno slave può avere, riceve l'eccezione {code}" in m for m in log)
    if mode == "exc04":
        assert any(f"10 ID hanno ricevuto dal gateway l'eccezione {code}, la stessa dell'ID 250" in m for m in log)
    else:       # "occupato": si riprova, e chi risponde ancora cosi' resta incerto
        assert any("10 ID incerti (1-4, 6, 8-12): «occupato» (eccezione 06) anche alla seconda prova" in m
                   for m in log)
    assert any("Scansione completata" in m and "2 dispositivi trovati su 12 ID (slave 5, 7)" in m for m in log)


def test_slave_vero_che_rifiuta_il_registro_0_resta_trovato(backend):
    """Lo slave 7 risponde con un'eccezione sua (02): e' vivo, e la tabella lo dice."""
    found, log, rows = scan(backend, "exc04")
    assert rows[7]["status"] == "Online · ecc. 02" and rows[7]["answer"] == "exception"
    assert rows[5]["status"] == "Online" and rows[5]["answer"] == "data"
    assert any(m.startswith("Scansione: trovato slave 7") and "eccezione 02 ILLEGAL DATA ADDRESS" in m for m in log)


@pytest.mark.parametrize("mode", ["exc11", "mute"])
def test_gateway_standard_o_muto_come_prima(backend, mode):
    found, log, _ = scan(backend, mode, last=8)
    assert found == [5, 7]
    assert not any("ID 250" in m for m in log)                         # niente da spiegare


def test_gateway_che_risponde_lui_a_qualsiasi_id(backend):
    found, log, _ = scan(backend, "data", last=8)
    assert len(found) == 8
    assert any("anche l'ID 250" in m and "risponde a qualsiasi ID" in m for m in log)
    assert any("rispondono tutti gli ID" in m and "gateway che risponde lui stesso" in m for m in log)


def test_gateway_che_distingue_gli_id_riservati(backend):
    """Se all'ID 250 risponde 0x0A ma agli assenti 0x04, la prova non basta:
    la rete di sicurezza avvisa che quasi tutti hanno la stessa eccezione."""
    found, log, _ = scan(backend, "exc04", probe="exc10", last=12)
    assert len(found) == 12
    assert any("10 ID su 12 hanno risposto con la stessa eccezione 04" in m for m in log)


def test_la_prova_all_id_250_non_finisce_nei_contatori(backend):
    scan(backend, "exc04", last=6)
    assert backend.engine.get_slave_stats(250) in (None, {})


def test_slave_occupato_dietro_un_gateway_che_dice_occupato_per_gli_assenti(backend):
    """Il gateway risponde 06 per gli assenti, e lo slave 9 (vero) risponde 06
    alla prima domanda perche' occupato: alla seconda prova risponde e c'e'."""
    found, log, rows = scan(backend, "exc06", busy={9: 1})
    assert found == [5, 7, 9]
    assert any("seconda prova su 10 ID" in m for m in log)
    assert any("9 ID incerti (1-4, 6, 8, 10-12)" in m for m in log)


def test_slave_sempre_occupato_resta_incerto_non_assente(backend):
    found, log, _ = scan(backend, "exc06", busy={9: None}, last=10)
    assert found == [5, 7]
    assert any("8 ID incerti (1-4, 6, 8-10)" in m for m in log)


def test_la_qualita_non_si_da_con_una_sola_risposta(backend):
    """La scansione fa una domanda per ID: "0 / 1" non e' una qualita' "Ottima"."""
    found, log, rows = scan(backend, "exc11", last=8)
    assert {rows[s]["quality"] for s in found} == {"Da misurare"}
    assert {rows[s]["level"] for s in found} == {"none"}
    backend.scanToDiagnosis()
    assert backend.diagnosisFields["slaves"] == "5, 7"


@pytest.mark.parametrize("first, last, text", [("300", "400", "300-400"), ("-10", "-5", "-10--5")])
def test_intervallo_di_id_fuori_scala(backend, first, last, text):
    gw = FakeGateway("exc11")
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(gw.port), "timeout": "0.2",
                              "demo": False})
    assert wait_for(lambda: backend.connected)
    backend.toggleScan(first, last)
    gw.close()
    assert not backend.scanning and backend.scanTotal == 0
    log = [backend._log.get(i)["message"] for i in range(backend._log.count)]
    assert f"Scansione non avviata: intervallo di ID fuori da 0–247 ({text})" in log
