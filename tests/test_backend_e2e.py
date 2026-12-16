"""Il view-model dell'app (frontend.backend.Backend) guidato come farebbe la
UI, senza finestra, contro il server simulato su 127.0.0.1.

Qui si prova il percorso completo di un tecnico: connessione, lettura con
interpretazione e notazione PLC, scrittura FLOAT32, monitor con soglie,
riconnessione automatica, server che vede le scritture di un client esterno.
Si controlla anche il testo del log, che per i tecnici è la parte più
importante: prima la frase in italiano, poi il dato tecnico fra [ ].

Le impostazioni (QSettings) finiscono in una cartella temporanea: i test non
toccano quelle vere dell'app.
"""
import logging
import os
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSettings  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from core import decoding as dec  # noqa: E402
from core.modbus import ModbusEngine, ModbusServerEngine, float32_to_registers  # noqa: E402

logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

SLAVE = 7


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_backend_e2e")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    from tests.finestra import app_fonts         # 7.23: i font dell'app, come main_qt.main
    return app_fonts(QGuiApplication.instance() or QGuiApplication([]))


def wait_for(condition, timeout=5.0):
    """Fa girare il ciclo degli eventi Qt finché la condizione è vera: i worker
    consegnano i risultati al thread della UI con segnali in coda."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return condition()


def messages(backend, level=None):
    return [i["message"] for i in backend._log.items if level is None or i["level"] == level]


def logged(backend, text, level=None):
    return any(text in m for m in messages(backend, level))


@pytest.fixture
def server():
    srv = ModbusServerEngine(device_id=SLAVE)
    port = free_port()
    srv.start_tcp("127.0.0.1", port)
    yield srv, port
    srv.shutdown()


@pytest.fixture
def backend(app):
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def connect(backend, port):
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port),
                              "timeout": "1", "demo": False})
    assert wait_for(lambda: backend.connected), messages(backend)


def set_reader(backend, **fields):
    for key, value in fields.items():
        backend.setReaderField(key, value)


def test_lettura_float32_e_log(server, backend):
    srv, port = server
    srv.write_holding(1, list(float32_to_registers(12.5, "ABCD")) + [7, 0xFFFF])
    connect(backend, port)
    assert logged(backend, "Connesso: TCP 127.0.0.1:", "success")
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based",
               address="1", count="4", kind="FLOAT32", order="ABCD")
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == 4)
    rows = backend.registers.items
    assert [r["decimal"] for r in rows] == ["16712", "0", "7", "65535"]
    assert rows[3]["int16"] == "-1"
    assert rows[0]["interpreted"] == "12.5"
    assert backend.interpretedValue == "12.5"
    assert wait_for(lambda: logged(backend, "Lettura riuscita: slave 7, holding register da 1 a 4 (4 registri), risposta in"))
    assert messages(backend)[-1].endswith("[FC03]")


def test_notazione_plc_nel_campo_e_nel_log(server, backend):
    srv, port = server
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based", address="1", count="4")
    backend.setReaderField("addrStyle", "PLC")
    assert backend.readerFields["address"] == "40002"          # offset 1 in PLC
    backend.readOnce()
    assert wait_for(lambda: logged(backend, "holding register da 40002 a 40005 (4 registri)"))
    assert logged(backend, "[FC03, offset 1-4]")
    backend.setReaderField("regtype", "Coils")
    assert backend.readerFields["address"] == "00002"          # la tabella cambia il prefisso


def test_scrittura_float32_arriva_al_dispositivo(server, backend):
    srv, port = server
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based",
               address="1", count="4", kind="FLOAT32", order="CDAB")
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == 4)
    results = []
    backend.writeFinished.connect(lambda ok, text: results.append((ok, text)))
    backend.writeValue(0, "12.5", "FLOAT32")
    assert wait_for(lambda: results)
    assert results[0][0] is True, results
    assert list(srv.read_holding(1, 2)) == [0x0000, 0x4148]    # 12.5 in CDAB
    assert logged(backend, "Scrittura riuscita: slave 7, holding register da 1 a 2 (2 registri) = 12.5 "
                           "(FLOAT32, ordine CDAB)", "success")
    assert logged(backend, "[FC16: 0x0000 0x4148]")


@pytest.mark.parametrize("kind, order, numbers", [
    ("FLOAT32", "ABCD", [3.14159265, 22.3, 230.263107, 123456.789, 1e-30]),
    ("FLOAT32", "CDAB", [3.14159265, -0.1, -0.0]),          # -0.0: 0x8000 0x0000 resta cosi'
    ("FLOAT64", "ABCD", [3.141592653589793, 0.1, 1 / 3]),
    ("FLOAT64", "DCBA", [123456789.123456789, -2.5e-300, -0.0]),
])
def test_riscrivere_il_valore_letto_lascia_gli_stessi_registri(server, backend, kind, order, numbers):
    """7.18.1, correzione: il valore pieno (pannello Valore, colonna per Copia e la finestra
    Scrivi) teneva 6 decimali. Pi greco FLOAT32 (0x4049 0x0FDB) diventava 3.141593 e confermando
    Scrivi senza toccare il valore si scriveva 0x4049 0x0FDC. Ora il testo e' esatto per il tipo."""
    from core.modbus import float64_to_registers
    srv, port = server
    writer = float32_to_registers if kind == "FLOAT32" else float64_to_registers
    size = 2 if kind == "FLOAT32" else 4
    stored = [r for number in numbers for r in writer(number, order)]
    srv.write_holding(0, stored)
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based", address="0",
               count=str(len(stored)), kind=kind, order=order)
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == len(stored))
    results = []
    backend.writeFinished.connect(lambda ok, text: results.append((ok, text)))
    for i in range(len(numbers)):
        row = i * size
        backend.selectRow(row)
        full = backend.registers.get(row)["interpretedFull"]
        assert backend.interpretedValue == full                       # pannello Valore uguale
        assert any(p["value"] == full for p in backend.orderPreview if p["active"])
        backend.writeValue(row, full, kind)                           # Scrivi confermato com'e'
        assert wait_for(lambda: len(results) == i + 1)
        assert results[-1][0] is True, results
    assert list(srv.read_holding(0, len(stored))) == stored
    if kind == "FLOAT32" and order == "ABCD":
        assert backend.registers.get(0)["interpretedFull"] == "3.1415927"
        assert backend.registers.get(2)["interpretedFull"] == "22.3"
    if numbers[-1] == 0:                # -0.0: pieno "-0", a video "0"
        assert backend.registers.get(len(stored) - size)["interpretedFull"] == "-0"
        assert backend.registers.get(len(stored) - size)["interpreted"] == "0"


@pytest.mark.parametrize("style,address", [("0-based", "5"), ("1-based", "6"), ("PLC", "40006")])
def test_fc06_diretta_senza_letture(server, backend, monkeypatch, style, address):
    """Il traffico contiene solo FC06: nessuna lettura prima o dopo, anche con campi non validi."""
    srv, port = server
    connect(backend, port)
    set_reader(backend, slave="99", regtype="Input Registers", count="non valido", address="999")
    backend._reader_paused = True
    results, functions = [], []
    backend.directWriteFinished.connect(lambda ok, text: results.append((ok, text)))
    client = backend.engine.client
    original = client.execute

    def execute(no_response_expected, request):
        functions.append(request.function_code)
        return original(no_response_expected, request)

    monkeypatch.setattr(client, "execute", execute)
    backend.writeRegisterDirect("7", address, "0xBEEF", style)
    assert wait_for(lambda: results)
    assert results[0][0], results
    assert list(srv.read_holding(5, 1)) == [0xBEEF]
    # Il metodo che prima rileggeva accodava la richiesta sul thread: lasciamo passare gli eventi.
    assert not wait_for(lambda: len(functions) > 1, timeout=0.15)
    assert functions == [6]
    assert backend.registers.count == 0 and backend._last_spec is None
    assert backend.readerPaused and not backend.directWriteBusy
    assert logged(backend, f"holding register {address} = 0xBEEF", "success")
    assert any("FC06" in m for m in messages(backend))


def test_fc06_diretta_errore_dispositivo_senza_letture(server, backend):
    srv, port = server
    connect(backend, port)
    results = []
    backend.directWriteFinished.connect(lambda ok, text: results.append((ok, text)))
    backend.writeRegisterDirect("7", "200", "1", "0-based")
    assert wait_for(lambda: results)
    assert not results[0][0] and "indirizzo" in results[0][1]
    assert not backend.directWriteBusy and backend.registers.count == 0
    assert backend.engine.get_slave_stats(7)["requests"] == 1


def test_eccezione_spiegata_nel_log(server, backend):
    _, port = server
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based", address="500", count="2")
    backend.readOnce()
    assert wait_for(lambda: backend.errorCount == 1)
    assert messages(backend, "error")[-1] == (
        "Lettura non riuscita: slave 7, holding register da 500 a 501 (2 registri): indirizzo non presente "
        "nel dispositivo (eccezione 02 ILLEGAL DATA ADDRESS) [FC03]")


def test_monitor_raggruppa_e_segnala_le_soglie(server, backend):
    srv, port = server
    srv.write_holding(1, [215, 0, 250])
    connect(backend, port)
    for key, value in (("slave", "7"), ("regtype", "Holding Registers"), ("address", "1"),
                       ("sign", "UINT16"), ("scale", "0.1"), ("offset", "0"), ("unit", "°C"),
                       ("low", "20"), ("high", "24"), ("interval", "100")):
        backend.setMonitorField(key, value)
    backend.addMonitorRow()
    backend.setMonitorField("address", "3")
    backend.addMonitorRow()
    assert backend.monitorTransactions == 1                     # 1 e 3 in una sola lettura
    backend.startMonitor()
    assert wait_for(lambda: all(r["valueText"] != "—" for r in backend.monitorRows.items))
    assert [r["valueText"] for r in backend.monitorRows.items] == ["21.5", "25"]
    assert [r["state"] for r in backend.monitorRows.items] == ["ok", "alarm"]
    assert logged(backend, "Monitor: slave 7, holding register 3 = 25 °C, sopra il massimo 24 (valore grezzo 250)",
                  "warning")
    srv.write_holding(3, [230])
    assert wait_for(lambda: logged(backend, "holding register 3 = 23 °C, di nuovo nei limiti"))
    backend.stopMonitor()


def test_riconnessione_automatica_in_lettura_continua(server, backend):
    srv, port = server
    srv.write_holding(1, [42])
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based",
               address="1", count="1", kind="Raw", interval="100")
    backend.startReader()
    assert wait_for(lambda: backend.registers.count == 1)
    srv.stop_tcp()
    assert wait_for(lambda: logged(backend, "Connessione persa (2 errori di fila durante la lettura continua)"))
    srv.start_tcp("127.0.0.1", port)
    assert wait_for(lambda: logged(backend, f"Riconnesso a TCP 127.0.0.1:{port}", "success"), timeout=15)
    srv.write_holding(1, [99])                                   # la lettura riprende davvero
    assert wait_for(lambda: backend.registers.items[0]["decimal"] == "99")
    backend.stopReader()


def test_cambio_slave_svuota_la_tabella(server, backend):
    """7.5: con i valori dello slave 7 a video si passa allo slave 8, che non c'e'. Prima la
    tabella restava quella dello slave 7 e sembrava di leggere l'8."""
    srv, port = server
    srv.write_holding(1, [11, 22])
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based", address="1", count="2",
               kind="Raw")
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == 2)
    assert backend.shownSlave == 7 and backend.lastReadAt and backend.interpretedValue == "11"
    backend.setReaderField("slave", "8")
    assert backend.registers.count == 0 and backend.shownSlave == -1 and backend.lastReadAt == ""
    assert backend.interpretedValue == "—"
    assert logged(backend, "Lettura registri: slave cambiato, tabella svuotata (i valori erano dello slave 7)")
    backend.readOnce()
    assert wait_for(lambda: backend.readerFailure.startswith("Slave 8: "), timeout=10)
    assert backend.registers.count == 0
    backend.setReaderField("slave", "7")
    assert backend.readerFailure == ""
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == 2 and backend.shownSlave == 7)
    backend.setReaderField("slave", "7 ")                 # stesso slave: la tabella resta
    assert backend.registers.count == 2


def test_lettura_continua_cambio_slave(server, backend):
    """In lettura continua: cambiando slave la tabella si svuota subito, una lettura dello
    slave di prima arrivata dopo non la riempie, e lo slave che tace si vede."""
    srv, port = server
    srv.write_holding(1, [5])
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based", address="1", count="1",
               kind="Raw", interval="100")
    backend.startReader()
    assert wait_for(lambda: backend.registers.count == 1)
    backend.setReaderField("slave", "8")
    assert backend.registers.count == 0
    backend._reader_result({"slave": 7, "regtype": "Holding Registers", "address": 1, "count": 1,
                            "interval": 100}, [5], 1.0)       # lettura dello slave 7 in ritardo
    assert backend.registers.count == 0
    assert wait_for(lambda: backend.readerFailure.startswith("Slave 8: "), timeout=10)
    assert backend.registers.count == 0
    backend.setReaderField("slave", "7")
    assert wait_for(lambda: backend.registers.count == 1 and backend.readerFailure == "")
    backend.stopReader()


def test_server_vede_le_scritture_di_un_client_esterno(backend):
    port = free_port()
    for key, value in (("slaveId", "7"), ("tcpHost", "127.0.0.1"), ("tcpPort", str(port)),
                       ("newTable", "Holding Register"), ("newAddress", "10"),
                       ("newFormat", "Raw (INT16/UINT16)"), ("newValue", "1234")):
        backend.setServerField(key, value)
    backend.addServerRow()
    assert backend.serverRows.items[0]["valueText"] == "1234"
    backend.toggleServerTcp()
    assert wait_for(lambda: backend.serverTcpRunning)
    external = ModbusEngine()
    try:
        assert external.connect_tcp("127.0.0.1", port, 1)
        external.write_register(SLAVE, 10, 4321)
        assert wait_for(lambda: backend.serverRows.items[0]["valueText"] == "4321")
        assert wait_for(lambda: logged(backend, "Server: un client ha scritto holding register 10 = 0x10E1 [FC06]"))
    finally:
        external.disconnect()
    backend.toggleServerTcp()
    assert wait_for(lambda: not backend.serverTcpRunning)
    assert not logged(backend, "si è fermato inaspettatamente")


@pytest.mark.parametrize("fmt, text, shown", [("FLOAT64", "229.71446183824344", "229.71"),
                                               ("FLOAT32", "-0", "0")])
def test_server_a_video_arrotondato_e_scrittura_col_pieno(backend, fmt, text, shown):
    """7.18.1, correzione: la tabella del Server mostrava 229.71446183824344 a ogni giro. A video
    i decimali soliti; il dialogo di scrittura parte dal valore pieno, cosi' confermando senza
    toccare i registri restano uguali (anche -0.0, 0x8000 0x0000), e il log ha il pieno."""
    for key, value in (("newTable", "Holding Register"), ("newAddress", "20"), ("newFormat", fmt),
                       ("wordOrder", "ABCD"), ("newValue", text)):
        backend.setServerField(key, value)
    backend.addServerRow()
    row = backend.serverRows.items[-1]
    engine = backend._server()
    before = list(engine.read_holding(20, 4 if fmt == "FLOAT64" else 2))
    assert row["valueText"] == shown and row["valueFull"] == text
    assert backend.serverRowInfo(len(backend.serverRows.items) - 1)["value"] == text
    assert logged(backend, f"valore {text}")
    backend.writeServerRow(len(backend.serverRows.items) - 1, backend.serverRowInfo(len(backend.serverRows.items) - 1)["value"])
    assert list(engine.read_holding(20, len(before))) == before
    backend._server_poll()
    assert backend.serverRows.items[-1]["valueText"] == shown
    backend.clearServerRows()


# ---------------------------------------------------------- mappa di decodifica

def demo_read(backend, style, address):
    # la Demo simula un timeout su una lettura su cento: qui la lettura deve
    # riuscire sempre, altrimenti il test fallisce a caso (build di main, 6.3)
    backend._demo_engine.error_rate = 0
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": "502", "timeout": "1", "demo": True})
    assert wait_for(lambda: backend.connected), messages(backend)
    set_reader(backend, slave="1", regtype="Holding Registers", addrStyle=style, address=address,
               count="12", kind="FLOAT32", order="ABCD")
    backend._last_values = None
    backend.readOnce()
    assert wait_for(lambda: backend._last_values is not None), messages(backend)


def map_rows(backend):
    return [backend._decode_model.get(i) for i in range(backend._decode_model.count)]


@pytest.mark.parametrize("style, address", [("0-based", "0"), ("1-based", "1"), ("PLC", "40001")])
def test_mappa_con_la_notazione_della_tabella(backend, style, address):
    """Il caso di un collega: leggeva in 1-based (o PLC), scriveva nella mappa
    l'indirizzo visto in tabella e otteneva "altri valori", perche' la mappa
    voleva sempre l'offset 0-based. Ora la mappa usa la notazione della tabella
    e mostra gli stessi valori, con le stesse cifre, del pannello Valore (7.18.1: tutte nel
    CSV; a video lo stesso numero con i decimali automatici)."""
    demo_read(backend, style, address)
    orders = ("ABCD", "CDAB", "BADC", "DCBA")
    for order in orders:
        for key, value in {"address": address, "type": "FLOAT32", "order": order, "label": order}.items():
            backend.setDecodeField(key, value)
        backend.addDecodeEntry()
        assert backend.decodeError == ""
    panel = {p["order"]: p["value"] for p in backend.orderPreview}
    rows = map_rows(backend)
    assert [r["valueFull"] for r in rows] == [panel[o] for o in orders]
    registers = backend._last_values[:2]
    assert [r["valueText"] for r in rows] == [dec.value_text(dec.decode("FLOAT32", registers, o)) for o in orders]
    assert rows[0]["addressText"] == f"{address} · ABCD"
    assert all(e["address"] == 0 for e in backend._decode_map)          # nel profilo: offset di protocollo
    last = messages(backend)[-1]
    expected_tag = "" if style == "0-based" else " [offset 0-1]"
    assert last.endswith(f"registri da {address} a {int(address) + 1}){expected_tag}")


def test_mappa_segue_il_cambio_di_notazione(backend):
    demo_read(backend, "0-based", "0")
    for key, value in {"address": "6", "type": "FLOAT32", "order": "ABCD", "label": "Corrente"}.items():
        backend.setDecodeField(key, value)
    backend.addDecodeEntry()
    backend.setReaderField("addrStyle", "PLC")
    assert map_rows(backend)[0]["addressText"] == "40007 · ABCD"
    assert backend.decodeFields["address"] == "40007"                 # anche il campo della nuova voce
    backend.setReaderField("addrStyle", "1-based")
    assert map_rows(backend)[0]["addressText"] == "7 · ABCD"


def test_mappa_indirizzo_sbagliato_spiegato(backend):
    demo_read(backend, "PLC", "40001")
    backend.setDecodeField("address", "1")
    backend.addDecodeEntry()
    assert backend.decodeError.startswith("Indirizzo (PLC, come nella tabella): Indirizzo PLC incompleto")
    assert map_rows(backend) == []


def test_aggiungi_alla_mappa_dalla_tabella_in_1_based(backend):
    demo_read(backend, "1-based", "1")
    backend.setDecodeField("type", "UINT16")
    backend.addDecodeFromReader(3)                                     # quarta riga: indirizzo 4, offset 3
    assert backend._decode_map[-1]["address"] == 3
    assert map_rows(backend)[-1]["addressText"] == "4"
    assert map_rows(backend)[-1]["valueText"] == str(backend._last_values[3])


# ---------------------------------------------- 7.18.4: scritture rifiutate o non riuscite

@pytest.mark.parametrize("text", ["nan", "inf", "-inf", "1e999"])
def test_scrittura_float_non_finita_rifiutata_prima_della_rete(server, backend, text):
    """Revisione 7.18.4: NaN e infinito partivano verso il dispositivo come "Scritto"."""
    srv, port = server
    srv.write_holding(0, [0x1111, 0x2222])
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based",
               address="0", count="2", kind="FLOAT32", order="ABCD")
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == 2)
    results = []
    backend.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    backend.writeValue(0, text, "FLOAT32")
    assert wait_for(lambda: results)
    assert results[0][0] is False and "non finito" in results[0][1], results
    assert list(srv.read_holding(0, 2)) == [0x1111, 0x2222]        # niente e' arrivato
    assert not logged(backend, "Scrittura riuscita")


def test_scrittura_rifiutata_dal_dispositivo_non_e_riuscita(server, backend):
    """Ramo d'errore di writeValueTo: il dispositivo risponde con l'eccezione 02 (il FLOAT32 della
    riga 199 va oltre l'ultimo indirizzo, 199). L'esito e' "non riuscita", con il testo italiano."""
    srv, port = server
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Holding Registers", addrStyle="0-based",
               address="199", count="1", kind="Raw", order="ABCD")
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == 1)
    results = []
    backend.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    backend.writeValue(0, "12.5", "FLOAT32")                    # 2 registri: 199 e 200
    assert wait_for(lambda: results)
    assert results[0][0] is False, results
    assert logged(backend, "Scrittura non riuscita", "error")
    assert logged(backend, "eccezione 02 ILLEGAL DATA ADDRESS")
    assert not logged(backend, "Scrittura riuscita")


def test_input_register_non_si_scrivono(server, backend):
    """Input register e discrete input sono di sola lettura: nessuna richiesta parte."""
    srv, port = server
    srv.write_input(0, [5])
    connect(backend, port)
    set_reader(backend, slave="7", regtype="Input Registers", addrStyle="0-based",
               address="0", count="1", kind="Raw", order="ABCD")
    backend.readOnce()
    assert wait_for(lambda: backend.registers.count == 1)
    srv.pop_log_lines()
    results = []
    backend.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    backend.writeValue(0, "9", "Raw")
    assert wait_for(lambda: results)
    assert results[0][0] is False, results
    assert not [line for line in srv.pop_log_lines() if "ha scritto" in line]
    assert list(srv.read_input(0, 1)) == [5]
