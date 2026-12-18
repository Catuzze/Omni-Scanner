"""Server Modbus TCP del Lab: client pymodbus vero su loopback contro un banco finto (contratto, sez. 7)."""
import socket
import struct
import threading
from pathlib import Path

import pytest
from pymodbus.client import ModbusTcpClient
from pymodbus.exceptions import ModbusIOException

from omni_lab.errors import LabError
from omni_lab.modbus_tcp import ModbusStartError, ModbusTcpAdapter

# (tabella) -> offset -> (accesso, min, max)
MAP = {"coil": {0: "rw", 1: "rw", 2: "rw", 3: "rw"}, "discrete": {0: "r"},
       "holding": {0: "rw", 1: "rw", 2: "rw"}, "input": {0: "r", 1: "r"}}
LIMITS = {("holding", 0): (0, 1000)}


class FakeBench:
    """Implementa read/write/is_online come il Bench vero; un dispositivo = quattro tabelle indipendenti."""

    def __init__(self, units=(1, 2)):
        self.lock = threading.RLock()
        self.data = {u: {t: {o: 0 for o in offs} for t, offs in MAP.items()} for u in units}
        self.data[1]["input"][0] = 111
        self.data[2]["input"][0] = 222
        self.offline = set()

    def is_online(self, uid):
        return uid in self.data and uid not in self.offline

    def _dev(self, uid):
        if uid not in self.data:
            raise LabError("unknown_device")
        if uid in self.offline:
            raise LabError("offline")
        return self.data[uid]

    def read(self, uid, table, offset, count):
        with self.lock:
            tab = self._dev(uid)[table]
            if any(offset + i not in tab for i in range(count)):
                raise LabError("illegal_address")
            return [tab[offset + i] for i in range(count)]

    def write(self, uid, table, offset, values, source="client"):
        with self.lock:
            tab = self._dev(uid)[table]
            if any(offset + i not in tab for i in range(len(values))):
                raise LabError("illegal_address")
            if any(MAP[table][offset + i] == "r" for i in range(len(values))):
                raise LabError("read_only")
            for i, v in enumerate(values):
                lo, hi = LIMITS.get((table, offset + i), (0, 65535))
                if not lo <= v <= hi:
                    raise LabError("illegal_value")
            for i, v in enumerate(values):      # tutto-o-niente: scrive solo dopo aver controllato
                tab[offset + i] = v


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def lab():
    bench = FakeBench()
    adapter = ModbusTcpAdapter(bench, "127.0.0.1", free_port())
    adapter.start()
    yield bench, adapter
    adapter.stop()


def client(adapter, timeout=0.5):
    c = ModbusTcpClient("127.0.0.1", port=adapter.port, timeout=timeout, retries=0)
    assert c.connect()
    return c


def is_exc(resp, code):
    return resp.isError() and getattr(resp, "exception_code", None) == code


def test_due_slave_dati_distinti(lab):
    bench, adapter = lab
    c = client(adapter)
    try:
        assert c.write_register(1, 700, device_id=1).isError() is False
        assert c.read_holding_registers(1, count=1, device_id=1).registers == [700]
        assert c.read_holding_registers(1, count=1, device_id=2).registers == [0]
        assert c.read_input_registers(0, count=1, device_id=1).registers == [111]
        assert c.read_input_registers(0, count=1, device_id=2).registers == [222]
        assert c.write_coil(2, True, device_id=2).isError() is False
        assert c.read_coils(2, count=1, device_id=1).bits[0] is False
        assert c.read_coils(2, count=1, device_id=2).bits[0] is True
        assert c.read_discrete_inputs(0, count=1, device_id=1).bits[0] is False
    finally:
        c.close()


def test_scritture_multiple_fc15_fc16(lab):
    bench, adapter = lab
    c = client(adapter)
    try:
        assert not c.write_coils(0, [True, False, True, True], device_id=1).isError()
        assert c.read_coils(0, count=4, device_id=1).bits[:4] == [True, False, True, True]
        assert bench.data[2]["coil"][0] == 0
        assert not c.write_registers(0, [500, 7, 9], device_id=2).isError()
        assert c.read_holding_registers(0, count=3, device_id=2).registers == [500, 7, 9]
        assert c.read_holding_registers(0, count=3, device_id=1).registers == [0, 0, 0]
    finally:
        c.close()


def test_valore_fuori_limite_eccezione_03_stato_invariato(lab):
    bench, adapter = lab
    c = client(adapter)
    try:
        assert not c.write_register(0, 300, device_id=1).isError()
        assert is_exc(c.write_register(0, 1001, device_id=1), 3)
        assert c.read_holding_registers(0, count=1, device_id=1).registers == [300]
        # FC16 tutto-o-niente: il secondo valore e' buono, il primo no
        assert is_exc(c.write_registers(0, [2000, 5], device_id=1), 3)
        assert c.read_holding_registers(0, count=2, device_id=1).registers == [300, 0]
    finally:
        c.close()


def test_fuori_mappa_eccezione_02(lab):
    bench, adapter = lab
    c = client(adapter)
    try:
        assert is_exc(c.read_holding_registers(100, count=1, device_id=1), 2)
        assert is_exc(c.read_holding_registers(2, count=2, device_id=1), 2)       # in parte fuori
        assert is_exc(c.write_register(100, 1, device_id=1), 2)
        assert is_exc(c.read_coils(0, count=10, device_id=1), 2)
        assert is_exc(c.read_input_registers(0xFFFF, count=2, device_id=1), 2)    # oltre 65535
    finally:
        c.close()


def test_scrittura_su_punto_in_sola_lettura_eccezione_02(lab):
    bench, adapter = lab
    c = client(adapter)
    try:
        # FC06 verso una tabella holding in sola lettura non esiste nel finto; si prova il percorso read_only
        bench.write = _raise_read_only
        assert is_exc(c.write_register(0, 1, device_id=1), 2)
    finally:
        c.close()


def _raise_read_only(*a, **k):
    raise LabError("read_only")


def read_or_timeout(adapter, uid, timeout=0.4):
    """Risposta del client, oppure "timeout" (il client sincrono solleva ModbusIOException)."""
    c = client(adapter, timeout)
    try:
        return c.read_holding_registers(0, count=1, device_id=uid)
    except ModbusIOException:
        return "timeout"
    finally:
        c.close()


def test_id_sconosciuto_e_scollegato_timeout(lab):
    bench, adapter = lab
    for uid in (9, 0, 247):
        assert read_or_timeout(adapter, uid) == "timeout"
    bench.offline.add(2)
    assert read_or_timeout(adapter, 2) == "timeout"
    assert read_or_timeout(adapter, 1).registers == [0]          # lo slave 1 risponde ancora
    bench.offline.discard(2)
    assert read_or_timeout(adapter, 2).registers == [0]          # ricollegato: risponde


def test_timeout_vero_senza_risposta(lab):
    """Sul socket grezzo: per un ID sconosciuto non arriva nemmeno un byte."""
    bench, adapter = lab
    with socket.create_connection(("127.0.0.1", adapter.port), timeout=0.5) as s:
        s.sendall(struct.pack(">HHHBBHH", 1, 0, 6, 9, 3, 0, 1))
        with pytest.raises(socket.timeout):
            s.recv(16)


def test_limiti_di_lunghezza(lab):
    """Il client pymodbus rifiuta da solo i conteggi fuori limite: si usano frame grezzi."""
    bench, adapter = lab

    def code(pdu):
        r = raw(adapter, struct.pack(">HHHB", 1, 0, len(pdu) + 1, 1) + pdu)
        return r[7], r[8]

    assert code(struct.pack(">BHH", 3, 0, 126)) == (0x83, 3)
    assert code(struct.pack(">BHH", 4, 0, 0)) == (0x84, 3)
    assert code(struct.pack(">BHH", 1, 0, 2001)) == (0x81, 3)
    # FC16 con 124 registri: il frame supera i 260 byte del Modbus TCP, la connessione viene chiusa senza risposta
    big = struct.pack(">BHHB", 16, 0, 124, 248) + bytes(248)
    assert raw(adapter, struct.pack(">HHHB", 1, 0, len(big) + 1, 1) + big) == b""
    assert code(struct.pack(">BHHB", 16, 0, 123, 246) + bytes(246)) == (0x90, 2)      # 123 ok per il frame, fuori mappa
    assert code(struct.pack(">BHHB", 15, 0, 1969, 247) + bytes(247)) == (0x8F, 3)
    assert code(struct.pack(">BHH", 5, 0, 0x1234)) == (0x85, 3)                 # valore bobina non ammesso
    assert code(struct.pack(">BHH", 3, 0, 125))[0] == 0x83                      # 125 ok per il frame, ma fuori mappa (02)


def raw(adapter, payload, expect=True):
    with socket.create_connection(("127.0.0.1", adapter.port), timeout=0.5) as s:
        s.sendall(payload)
        if not expect:
            return s.recv(16)
        return s.recv(64)


def test_frame_malformati_non_fanno_cadere_il_server(lab):
    bench, adapter = lab
    # protocol id sbagliato, lunghezza assurda, spazzatura, funzione sconosciuta, PDU corto, FC15 con byte count falso
    for bad in (struct.pack(">HHHBBHH", 1, 7, 6, 1, 3, 0, 1),
                struct.pack(">HHHB", 1, 0, 0xFFFF, 1) + b"x" * 8,
                b"\x00\x01",
                b"\xff" * 40):
        try:
            raw(adapter, bad, expect=False)
        except (socket.timeout, ConnectionError):
            pass
    r = raw(adapter, struct.pack(">HHHBB", 5, 0, 2, 1, 0x2B))             # funzione non supportata
    assert r[7:9] == bytes([0xAB, 1])
    r = raw(adapter, struct.pack(">HHHBBH", 6, 0, 4, 1, 3, 0))            # PDU troppo corto
    assert r[7:9] == bytes([0x83, 3])
    r = raw(adapter, struct.pack(">HHHBBHHBH", 7, 0, 9, 1, 16, 0, 1, 3, 5))   # byte count sbagliato
    assert r[7:9] == bytes([0x90, 3])
    c = client(adapter)
    try:
        assert c.read_holding_registers(0, count=1, device_id=1).registers == [0]
    finally:
        c.close()


def test_piu_client_contemporanei(lab):
    bench, adapter = lab
    errors = []

    def work(n):
        try:
            c = client(adapter, timeout=2)
            uid = 1 + n % 2
            for i in range(30):
                assert not c.write_register(1, n * 100 + i, device_id=uid).isError()
                assert not c.read_holding_registers(1, count=1, device_id=uid).isError()
            c.close()
        except Exception as exc:          # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert not errors


def test_stop_libera_la_porta_e_riavvio():
    bench = FakeBench()
    port = free_port()
    adapter = ModbusTcpAdapter(bench, "127.0.0.1", port)
    adapter.start()
    c = client(adapter)               # un client connesso durante lo stop
    adapter.stop()
    adapter.stop()                    # idempotente
    assert not adapter.running
    c.close()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=0.3)
    again = ModbusTcpAdapter(bench, "127.0.0.1", port)
    again.start()
    try:
        c = client(again)
        assert c.read_holding_registers(0, count=1, device_id=1).registers == [0]
        c.close()
    finally:
        again.stop()
    assert not any(t.name == "omni-lab-modbus" and t.is_alive() for t in threading.enumerate())


def test_porta_occupata_errore_chiaro():
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        adapter = ModbusTcpAdapter(FakeBench(), "127.0.0.1", busy.getsockname()[1])
        with pytest.raises(ModbusStartError) as info:
            adapter.start()
        assert info.value.kind == "busy" and "gia' usata" in info.value.message
        assert not adapter.running
        adapter.stop()               # sicuro anche dopo un avvio fallito


def test_indirizzo_non_valido_errore_chiaro():
    adapter = ModbusTcpAdapter(FakeBench(), "203.0.113.77", 5020)   # non e' di questo PC
    with pytest.raises(ModbusStartError):
        adapter.start()


# ------------------------------------------------------------------ banco vero (se c'e' il modello)
def test_con_il_bench_vero():
    root = Path(__file__).resolve().parent.parent / "omni_lab"
    if not (root / "model.py").exists() or not (root / "benches" / "pompe.json").exists():
        pytest.skip("modello non ancora presente")
    from omni_lab.clock import FakeClock
    from omni_lab.model import Bench
    from omni_lab.profile import load_bench, load_profiles
    profiles = load_profiles()
    clock = FakeClock()
    bench = Bench(load_bench(root / "benches" / "pompe.json", profiles), profiles, clock)
    adapter = ModbusTcpAdapter(bench, "127.0.0.1", free_port())
    adapter.start()
    try:
        c = client(adapter)
        assert not c.write_register(0, 750, device_id=1).isError()
        assert c.read_holding_registers(0, count=1, device_id=1).registers == [750]
        assert c.read_holding_registers(0, count=1, device_id=2).registers != [750]
        assert is_exc(c.write_register(0, 1001, device_id=1), 3)
        assert c.read_holding_registers(0, count=1, device_id=1).registers == [750]
        assert is_exc(c.read_holding_registers(50, count=1, device_id=1), 2)
        # comando marcia: il feedback segue dopo il ritardo (orologio finto)
        assert not c.write_coil(0, True, device_id=1).isError()
        assert c.read_discrete_inputs(0, count=1, device_id=1).bits[0] is False
        clock.advance(2.5)
        assert c.read_discrete_inputs(0, count=1, device_id=1).bits[0] is True
        assert c.read_discrete_inputs(0, count=1, device_id=2).bits[0] is False
        bench.set_online(2, False)
        assert read_or_timeout(adapter, 2) == "timeout"
        c.close()
    finally:
        adapter.stop()
