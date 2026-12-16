"""Prove di funzionamento su RTU senza hardware: un cavo null-modem virtuale
(due pseudo-terminali collegati da un thread) fra il server simulato e il
client dell'app. I frame RTU con CRC passano davvero da una porta seriale.

Limiti del cavo virtuale, da sapere leggendo i risultati:
  * un pseudo-terminale ignora il baud rate: velocità diverse "funzionano"
    lo stesso, quindi qui non si prova la scelta del baud;
  * Linux rifiuta la parità E/O sui pseudo-terminali: si usa 8N1.
Gira solo dove esistono i pseudo-terminali (Linux, macOS): su Windows il
modulo viene saltato e restano valide le prove TCP.
"""
import logging
import os
import sys
import threading
import time

import pytest

if sys.platform == "win32":
    pytest.skip("cavo seriale virtuale non disponibile su Windows", allow_module_level=True)

import pty  # noqa: E402
import select  # noqa: E402
import tty  # noqa: E402

from core.modbus import (  # noqa: E402
    ModbusEngine, ModbusError, ModbusServerEngine, autodetect_rtu, autodetect_rtu_full,
)

logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

SLAVE = 7


class NullModem:
    """Due pseudo-terminali: quello che si scrive su uno si legge sull'altro."""

    def __init__(self):
        self._m1, s1 = pty.openpty()
        self._m2, s2 = pty.openpty()
        for fd in (s1, s2):
            tty.setraw(fd)
        self.port_a, self.port_b = os.ttyname(s1), os.ttyname(s2)
        self._fds = (self._m1, self._m2, s1, s2)
        self._stop = False
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    def _pump(self):
        peer = {self._m1: self._m2, self._m2: self._m1}
        while not self._stop:
            ready, _, _ = select.select(list(peer), [], [], 0.05)
            for fd in ready:
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    continue
                if data:
                    os.write(peer[fd], data)

    def close(self):
        self._stop = True
        self._thread.join(1)
        for fd in self._fds:
            try:
                os.close(fd)
            except OSError:
                pass


@pytest.fixture(scope="module")
def link():
    cable = NullModem()
    srv = ModbusServerEngine(device_id=SLAVE)
    srv.start_rtu(cable.port_a, baudrate=19200, parity="N", stopbits=1)
    srv.write_holding(1, [0x4148, 0x0000])
    yield srv, cable
    srv.shutdown()
    cable.close()


@pytest.fixture
def client(link):
    _, cable = link
    engine = ModbusEngine()
    assert engine.connect_rtu(cable.port_b, 19200, "N", 1, 8, 0.3), engine.last_error
    yield engine
    engine.disconnect()


def test_lettura_e_scrittura_su_rtu(link, client):
    srv, _ = link
    assert client.read_holding(SLAVE, 1, 2) == [0x4148, 0x0000]
    assert client.write_registers(SLAVE, 3, [9, 8])
    assert list(srv.read_holding(3, 2)) == [9, 8]
    assert client.write_coil(SLAVE, 5, True)
    assert bool(client.read_coils(SLAVE, 5, 1)[0]) is True


def test_eccezione_su_rtu(client):
    with pytest.raises(ModbusError) as err:
        client.read_holding(SLAVE, 500, 1)
    assert (err.value.category, err.value.code) == ("modbus", 2)


def test_broadcast_rifiutato_in_rtu(client):
    """ID 0 in RTU è il broadcast: nessuno risponde, la lettura non ha senso."""
    with pytest.raises(ModbusError) as err:
        client.read_holding(0, 1, 1)
    assert err.value.category == "value"


def test_ricerca_salta_i_formati_che_la_porta_rifiuta(link):
    """Un adattatore che non accetta un formato non deve fermare la ricerca:
    quel formato si segna come non supportato e si passa al successivo."""
    _, cable = link
    events = list(autodetect_rtu(cable.port_b, slaves=(99,), bauds=[9600],
                                 framings=[("E", 1), ("N", 2)], confirmations=1))
    tried = {(e["parity"], e["stopbits"]): e["state"] for e in events}
    assert tried[("E", 1)] == "unsupported"
    assert ("N", 2) in tried           # dopo il formato rifiutato la ricerca prosegue


# Su un bus RS-485 condiviso il server simulato deve tacere quando la domanda
# è per un altro slave: se risponde, il suo frame si sovrappone a quello del
# dispositivo vero (e prima lo faceva, con l'eccezione 04).

def test_server_rtu_tace_per_gli_altri_slave(client):
    with pytest.raises(ModbusError) as err:
        client.read_holding(SLAVE + 1, 1, 1)
    assert err.value.category == "timeout"
    # pymodbus riprova 3 volte: il messaggio dice l'attesa vera
    assert err.value.message == "il dispositivo non ha risposto (4 tentativi da 0.3 s)"


def test_scansione_di_un_id_assente_costa_un_solo_timeout(client):
    """Prima pymodbus riprovava 3 volte anche in scansione: 4 timeout per ID."""
    started = time.monotonic()
    assert client.scan_slave(SLAVE + 1) is False
    assert time.monotonic() - started < 0.6          # timeout 0.3 s, prima 1.2 s
    assert client.get_slave_stats(SLAVE + 1)["timeouts"] == 1
    assert client.read_holding(SLAVE, 1, 2) == [0x4148, 0x0000]   # i tentativi tornano quelli di prima
    assert client.client.transaction.retries == 3


def test_adattatore_scollegato_spiegato_in_italiano():
    cable = NullModem()
    srv = ModbusServerEngine(device_id=SLAVE)
    srv.start_rtu(cable.port_a, baudrate=19200)
    engine = ModbusEngine()
    try:
        assert engine.connect_rtu(cable.port_b, 19200, "N", 1, 8, 0.3)
        assert engine.read_holding(SLAVE, 0, 1) == [0]
        cable.close()                                    # "si stacca l'adattatore"
        with pytest.raises(ModbusError) as err:
            engine.read_holding(SLAVE, 0, 1)
        assert err.value.category == "connection"
        assert err.value.message == "connessione persa (la porta seriale non risponde più, adattatore scollegato?)"
    finally:
        engine.disconnect()
        srv.shutdown()


def test_ricerca_automatica_trova_l_id_del_server(link):
    """Prima trovava lo slave 1, perché il server rispondeva a tutti gli ID."""
    _, cable = link
    for event in autodetect_rtu_full(cable.port_b, confirmations=3, sweep_bus=False):
        if event.get("kind") == "device":
            assert event["slave"] == SLAVE
            return
    pytest.fail("nessun dispositivo trovato")
