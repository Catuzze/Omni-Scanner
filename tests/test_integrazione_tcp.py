"""Prove di funzionamento vere su TCP: il client dell'app (ModbusEngine) parla
con il server simulato dell'app (ModbusServerEngine) su 127.0.0.1.

Niente finti: i byte passano davvero da un socket, quindi qui si vede se le
function code, le eccezioni, i contatori e la riconnessione funzionano come
li racconta il log. Tutto in locale, pochi secondi in tutto.

Gli indirizzi del server simulato vanno da 0 a 199 e coincidono con l'offset
di protocollo: la riga 0 del server è 40001 in notazione PLC.
"""
import logging
import socket
import struct
import sys
import threading

import pytest

from core import decoding as dec
from core.modbus import BusMonitor, ModbusEngine, ModbusError, ModbusServerEngine

# pymodbus scrive sul logger gli errori che il server gestisce da solo
# (eccezioni restituite al client): qui sono attesi, non servono a video.
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

SLAVE = 7
HOLDING = "Holding Registers"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server():
    srv = ModbusServerEngine(device_id=SLAVE)
    port = free_port()
    srv.start_tcp("127.0.0.1", port)
    yield srv, port
    srv.shutdown()


@pytest.fixture
def client(server):
    _, port = server
    engine = ModbusEngine()
    assert engine.connect_tcp("127.0.0.1", port, 1), engine.last_error
    yield engine
    engine.disconnect()


# ------------------------------------------------------------ le 4 tabelle

def test_holding_scrittura_singola_multipla_e_rilettura(server, client):
    srv, _ = server
    assert client.write_register(SLAVE, 5, 0xBEEF)                       # FC06
    assert client.write_registers(SLAVE, 10, [1, 2, 65535])              # FC16
    assert client.read_holding(SLAVE, 5, 1) == [0xBEEF]                  # FC03
    assert client.read_holding(SLAVE, 10, 3) == [1, 2, 65535]
    # il datastore del server vede le stesse scritture
    assert list(srv.read_holding(5, 1)) == [0xBEEF]
    assert list(srv.read_holding(10, 3)) == [1, 2, 65535]


def test_input_register_impostati_dal_server(server, client):
    srv, _ = server
    srv.write_input(3, [123, 456])
    assert client.read_input(SLAVE, 3, 2) == [123, 456]                  # FC04


def test_coil_scrittura_e_lettura(server, client):
    assert client.write_coil(SLAVE, 20, True)                            # FC05
    assert client.write_coils(SLAVE, 22, [1, 0, 1])                      # FC15
    bits = client.read_coils(SLAVE, 20, 5)                               # FC01
    assert [bool(b) for b in bits] == [True, False, True, False, True]


def test_discrete_input_impostati_dal_server(server, client):
    srv, _ = server
    srv.write_discrete(30, [True])
    srv.write_discrete(32, [True])
    bits = client.read_discrete_inputs(SLAVE, 30, 4)                     # FC02
    assert [bool(b) for b in bits] == [True, False, True, False]


# ----------------------------------------------- valori tipizzati end-to-end
# Il server codifica con il formato della riga, il client decodifica con
# l'interpretazione della Lettura: se i due non si capiscono, il tecnico vede
# un numero sbagliato. Qui passa tutto da un socket vero, in tutti e 4 gli ordini.

TYPED = [
    ("FLOAT32", "12.5", 12.5),
    ("INT32", "-123456", -123456),
    ("UINT32", "4000000000", 4000000000),
    ("INT64", "-1234567890123", -1234567890123),
    ("UINT64", "18446744073709551615", 18446744073709551615),
    ("FLOAT64", "-0.1", -0.1),
]


@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
@pytest.mark.parametrize("fmt, text, expected", TYPED)
def test_valore_del_server_letto_dal_client(server, client, fmt, text, expected, order):
    srv, _ = server
    registers = dec.encode_server_value(fmt, order, text)
    srv.write_holding(100, registers)
    read = client.read_holding(SLAVE, 100, len(registers))
    assert dec.decode(fmt, read, order) == expected


@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
@pytest.mark.parametrize("fmt, text, expected", TYPED)
def test_valore_scritto_dal_client_letto_dal_server(server, client, fmt, text, expected, order):
    srv, _ = server
    values = dec.encode_for_write(fmt, text, order, HOLDING)
    assert client.write_registers(SLAVE, 120, values)
    stored = list(srv.read_holding(120, len(values)))
    assert stored == values
    # il testo esatto del tipo (7.18.1, correzione: prima format_number con 6 decimali)
    assert dec.decode_server_registers(fmt, order, stored) == dec.exact_text(expected, fmt)


def test_stringa_ascii_andata_e_ritorno(server, client):
    srv, _ = server
    values = dec.encode_for_write("ASCII", "BIG-6.0", "ABCD", HOLDING)
    assert client.write_registers(SLAVE, 140, values)
    assert dec.decode("ASCII", client.read_holding(SLAVE, 140, len(values))) == "BIG-6.0"
    assert dec.decode_server_registers(dec.SERVER_ASCII, "ABCD", list(srv.read_holding(140, len(values)))) == '"BIG-6.0"'


# ------------------------------------------------------ errori e contatori

def test_indirizzo_inesistente_da_eccezione_02_leggibile(client):
    with pytest.raises(ModbusError) as err:
        client.read_holding(SLAVE, 500, 1)
    assert err.value.category == "modbus"
    assert err.value.code == 2
    assert err.value.message == "indirizzo non presente nel dispositivo (eccezione 02 ILLEGAL DATA ADDRESS)"
    stats = client.get_slave_stats(SLAVE)
    assert {k: stats[k] for k in ("requests", "ok", "errors", "timeouts")} == \
        {"requests": 1, "ok": 0, "errors": 1, "timeouts": 0}
    # 6.5, per la diagnosi della linea: il codice dell'eccezione e il tempo di risposta
    assert stats["exceptions"] == 1 and stats["codes"] == {2: 1} and stats["crc"] == 0
    assert len(stats["times"]) == 1


@pytest.mark.parametrize("call", [
    lambda c: c.read_holding(256, 0, 1),            # ID oltre 255
    lambda c: c.read_holding(SLAVE, 0, 126),        # FC03 ammette al massimo 125 registri
    lambda c: c.read_coils(SLAVE, 0, 2001),         # FC01 al massimo 2000 bit
    lambda c: c.read_holding(SLAVE, 65535, 2),      # supera l'ultimo indirizzo
    lambda c: c.write_register(SLAVE, 0, 65536),    # non sta in 16 bit
    lambda c: c.write_coils(SLAVE, 0, [2]),         # una coil vale 0 o 1
])
def test_richieste_invalide_rifiutate_prima_della_rete(client, call):
    with pytest.raises(ModbusError) as err:
        call(client)
    assert err.value.category == "value"
    assert client.slave_stats == {}                 # nessuna richiesta partita


def test_il_server_registra_le_scritture_dei_client(server, client):
    srv, _ = server
    srv.pop_log_lines()
    client.write_register(SLAVE, 50, 0x0102)
    client.write_coils(SLAVE, 60, [1, 0])
    lines = srv.pop_log_lines()
    assert "Server: un client ha scritto holding register 50 = 0x0102 [FC06]" in lines
    assert "Server: un client ha scritto coil da 60 a 61 = ON OFF [FC15]" in lines


def test_scansione_trova_il_server(client):
    assert client.scan_slave(SLAVE) is True
    assert client.get_slave_stats(SLAVE)["ok"] == 1


def test_offset_zero_e_ultimo_indirizzo_del_server(server, client):
    """Il datastore va da 0 a 199: 40001 (offset 0) è la prima lettura di
    qualunque tecnico e deve rispondere; 200 è già fuori."""
    srv, _ = server
    srv.write_holding(0, [11])
    srv.write_holding(199, [22])
    assert client.read_holding(SLAVE, 0, 1) == [11]
    assert client.read_holding(SLAVE, 199, 1) == [22]
    assert client.write_register(SLAVE, 0, 33)
    assert list(srv.read_holding(0, 1)) == [33]
    srv.write_coils(0, [True])
    assert bool(client.read_coils(SLAVE, 0, 1)[0]) is True
    with pytest.raises(ModbusError) as err:
        client.read_holding(SLAVE, 200, 1)
    assert err.value.code == 2


def test_il_server_non_risponde_per_altri_slave(client):
    """Una richiesta per un altro ID riceve l'eccezione 0x0B del gateway ("il
    dispositivo non risponde"): la scansione trova solo il server."""
    assert client.scan_slave(SLAVE + 1) is False
    with pytest.raises(ModbusError) as err:
        client.read_holding(SLAVE + 1, 0, 1)
    assert err.value.code == 11


@pytest.mark.parametrize("unit_id", [0, 255])
def test_id_0_e_255_indicano_il_server_su_tcp(server, client, unit_id):
    """Su Modbus TCP gli ID 0 e 255 vogliono dire "il dispositivo a questo IP"."""
    srv, _ = server
    srv.write_holding(2, [77])
    assert client.read_holding(unit_id, 2, 1) == [77]


# --------------------------------------------------- connessione e cadute

def test_porta_chiusa_spiega_il_motivo():
    engine = ModbusEngine()
    assert engine.connect_tcp("127.0.0.1", free_port(), 0.5) is False
    assert "non risponde entro 0.5 s" in engine.last_error
    with pytest.raises(ModbusError) as err:
        engine.read_holding(SLAVE, 0, 1)
    assert err.value.category == "connection"


def test_chiusura_brusca_spiegata_in_italiano():
    """Un dispositivo che chiude con un reset (RST), come fa spesso Windows:
    la frase deve essere la stessa di una chiusura normale. Su Windows il
    testo dell'errore arriva tradotto, quindi conta il tipo di eccezione."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def reset_after_request():
        conn, _ = listener.accept()
        conn.recv(256)
        linger = struct.pack("HH" if sys.platform == "win32" else "ii", 1, 0)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)    # chiusura = RST
        conn.close()

    threading.Thread(target=reset_after_request, daemon=True).start()
    engine = ModbusEngine()
    try:
        assert engine.connect_tcp("127.0.0.1", listener.getsockname()[1], 1)
        with pytest.raises(ModbusError) as err:
            engine.read_holding(SLAVE, 0, 1)
        assert (err.value.category, err.value.message) == (
            "connection", "connessione persa (il dispositivo ha chiuso la connessione)")
    finally:
        engine.disconnect()
        listener.close()


def test_server_caduto_e_riconnessione():
    srv = ModbusServerEngine(device_id=SLAVE)
    port = free_port()
    srv.start_tcp("127.0.0.1", port)
    srv.write_holding(1, [42])
    engine = ModbusEngine()
    try:
        assert engine.connect_tcp("127.0.0.1", port, 1)
        assert engine.read_holding(SLAVE, 1, 1) == [42]
        srv.stop_tcp()
        # frasi in italiano, senza il testo inglese di pymodbus
        closed = "connessione persa (il dispositivo ha chiuso la connessione)"
        refused = "connessione persa (il dispositivo non accetta la connessione: spento, cavo o rete)"
        with pytest.raises(ModbusError) as err:
            engine.read_holding(SLAVE, 1, 1)
        assert (err.value.category, err.value.message) == ("connection", closed)
        # Dopo una chiusura normale (Linux) pymodbus prova a ricollegarsi e la
        # porta rifiuta; dopo un reset (Windows) il socket resta quello chiuso
        # dall'altra parte; su Windows carico (build 7.18.1) puo' arrivare anche un
        # errore di rete generico. Le tre frasi sono giuste, purche' in italiano.
        cut = "connessione persa (interrotta dalla rete o dal dispositivo)"
        with pytest.raises(ModbusError) as err:
            engine.read_holding(SLAVE, 1, 1)
        assert err.value.category == "connection"
        assert err.value.message in (closed, refused, cut)
        srv.start_tcp("127.0.0.1", port)
        assert engine.reconnect(retries=3, backoff=0.2)
        assert engine.read_holding(SLAVE, 1, 1) == [42]
    finally:
        engine.disconnect()
        srv.shutdown()


# --------------------------------------------------------- traffico bus

def test_cattura_dei_frame_del_client(client):
    monitor = BusMonitor()
    monitor.start()
    try:
        client.set_frame_hook(monitor.wrap_client)
        client.read_holding(SLAVE, 1, 2)
        frames = [f for f in monitor.pop_frames() if f["src"] == "CLI"]
    finally:
        monitor.stop()
    assert [(f["dir"], f["bytes"], f["info"]) for f in frames] == [
        ("TX", 12, "TCP u7 FC03"),      # MBAP (7 byte) + FC + indirizzo + quantità
        ("RX", 13, "TCP u7 FC03"),      # MBAP + FC + byte count + 2 registri
    ]
    # dopo l'intestazione MBAP: unit 07, FC 03, indirizzo 0001, quantità 0002
    assert frames[0]["hex"].endswith("00 06 07 03 00 01 00 02")


# --------------------------------------- 7.18.4: scritture con eccezione e limiti esatti

@pytest.mark.parametrize("call, fc", [
    (lambda c: c.write_register(SLAVE, 500, 1), "FC06"),
    (lambda c: c.write_registers(SLAVE, 500, [1, 2]), "FC16"),
    (lambda c: c.write_coil(SLAVE, 500, True), "FC05"),
    (lambda c: c.write_coils(SLAVE, 500, [1, 0]), "FC15"),
])
def test_scrittura_con_eccezione_02_non_e_riuscita(client, call, fc):
    """Una scrittura rifiutata dal dispositivo (indirizzo che non c'e') e' un errore leggibile e
    conta come errore negli slave, non come scrittura riuscita."""
    with pytest.raises(ModbusError) as err:
        call(client)
    assert err.value.category == "modbus" and err.value.code == 2, fc
    stats = client.get_slave_stats(SLAVE)
    assert stats["ok"] == 0 and stats["errors"] == 1 and stats["codes"] == {2: 1}


def test_limiti_esatti_delle_scritture_multiple(client):
    """FC16: al massimo 123 registri; FC15: al massimo 1968 coil. Oltre si rifiuta prima della rete."""
    assert client.write_registers(SLAVE, 0, [0] * 123)
    with pytest.raises(ModbusError) as err:
        client.write_registers(SLAVE, 0, [0] * 124)
    assert err.value.category == "value"
    with pytest.raises(ModbusError) as err:
        client.write_coils(SLAVE, 0, [0] * 1969)
    assert err.value.category == "value"
    with pytest.raises(ModbusError) as err:            # 1968 si manda: il server ha 200 coil, eccezione 02
        client.write_coils(SLAVE, 0, [0] * 1968)
    assert err.value.category == "modbus"


@pytest.mark.parametrize("value", [True, -1, 1.5])
def test_registro_che_non_e_un_intero_a_16_bit_rifiutato(client, value):
    with pytest.raises(ModbusError) as err:
        client.write_register(SLAVE, 0, value)
    assert err.value.category == "value"
    assert client.slave_stats == {}


@pytest.mark.parametrize("write", [
    lambda e: e.write_coil(SLAVE, 0, True), lambda e: e.write_register(SLAVE, 0, 1),
    lambda e: e.write_coils(SLAVE, 0, [True, False]), lambda e: e.write_registers(SLAVE, 0, [1, 2])])
def test_una_scrittura_senza_risposta_parte_una_volta_sola(write):
    """pymodbus la ripeteva 3 volte: un comando a impulso poteva scattare 4 volte."""
    received = []
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def silent():
            with listener.accept()[0] as peer:
                while data := peer.recv(256):
                    received.append(data)

        thread = threading.Thread(target=silent, daemon=True)
        thread.start()
        engine = ModbusEngine()
        assert engine.connect_tcp("127.0.0.1", listener.getsockname()[1], timeout=0.3)
        try:
            with pytest.raises(ModbusError) as err:
                write(engine)
            assert err.value.category == "timeout"
            assert engine.client.transaction.retries == 3          # le letture tengono i tentativi
        finally:
            engine.disconnect()
        thread.join(timeout=3)
    assert len(received) == 1
