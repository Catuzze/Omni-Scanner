"""Parità fra la riga di comando e l'app (7.32): gli stessi dati simulati letti da `omni` e dal
view-model della lettura (frontend.backend.Backend, senza finestra) o dal core BACnet che usa
la grafica. Lingua, stdout/stderr separati, redirezione su file e nomi con accenti."""
import json
import os
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core import bacnet as bn
from core import decoding as dec
from core import i18n
from core.bacnet_sim import SimulatedDevices
from core.modbus import ModbusServerEngine
from omni_cli import main as cli_main
from omni_cli import output
from tests.test_backend_e2e import app, connect, free_port, set_reader, wait_for  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SLAVE = 7

# Parole con tutti i byte sotto 0x7F: in nessun ordine un float diventa NaN o infinito.
SAFE = [0x4148, 0x0000, 0x3C4D, 0x1A2B, 0x1234, 0x5678, 0x2A3B, 0x4C5D]
# Parole con il bit alto acceso: per i tipi interi con segno.
NEG = [0xFFFE, 0xFFFF, 0x8001, 0x0002, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFD]
NEG_AT = 100


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(capsys, *args):
    """Il comando nello stesso processo: (codice, stdout, stderr)."""
    try:
        code = cli_main.main(["--lang", "it", *args])
    finally:
        i18n.set_language("it")
    out = capsys.readouterr()
    return code, out.out, out.err


def proc(*args, env=None, timeout=60):
    """Il comando in un processo vero (stdout e stderr separati, con il tempo massimo)."""
    base = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    base.pop("OMNI_LANG", None)
    base.update(env or {})
    return subprocess.run([sys.executable, "-m", "omni_cli", *args], cwd=ROOT, env=base,
                          capture_output=True, timeout=timeout)


# ------------------------------------------------------------------ Modbus: CLI contro app
@pytest.fixture(scope="module")
def server():
    srv = ModbusServerEngine(device_id=SLAVE)
    port = free_port()
    srv.start_tcp("127.0.0.1", port)
    srv.write_holding(0, SAFE)
    srv.write_holding(NEG_AT, NEG)
    srv.write_input(0, SAFE)
    srv.write_input(NEG_AT, NEG)
    srv.write_coils(0, [True, False, True, True, False, False, True, False])
    srv.write_discrete(0, [False, True, True, False, True, False, False, True])
    yield srv, port
    srv.shutdown()


@pytest.fixture(scope="module")
def gui(app, server):  # noqa: F811
    """Il view-model dell'app collegato allo stesso server."""
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    connect(b, server[1])
    yield b
    b.shutdown()


def gui_read(b, regtype, style, address, count, kind="Raw", order="ABCD"):
    """Una lettura dall'app (count = registri, come nella pagina Lettura) e le sue righe."""
    b._last_spec = b._last_values = None            # niente righe di prima: si aspetta questa lettura
    set_reader(b, regtype=regtype, addrStyle=style, address=str(address), count=str(count),
               kind=kind, order=order, slave=str(SLAVE))
    b.readOnce()
    assert wait_for(lambda: b._last_values is not None, 10), b.readerFailure
    assert b.readerFailure == ""
    return b.registers.items


def cli_json(capsys, server, *args):
    code, out, err = run(capsys, "modbus", "read", "--host", "127.0.0.1", "--port", str(server[1]),
                         "--slave", str(SLAVE), "--format", "json", *args)
    assert code == output.EXIT_OK, err
    return json.loads(out)


TABLES = {  # tabella CLI -> (tabella dell'app, indirizzo dell'offset 2 in notazione 0, 1 e PLC)
    "holding": ("Holding Registers", ("2", "3", "40003")),
    "input": ("Input Registers", ("2", "3", "30003")),
    "coils": ("Coils", ("2", "3", "00003")),
    "discrete": ("Discrete Inputs", ("2", "3", "10003")),
}
STYLES = {"0": "0-based", "1": "1-based", "plc": "PLC"}


@pytest.mark.parametrize("table", list(TABLES))
@pytest.mark.parametrize("notation", ["0", "1", "plc"])
def test_notazioni_stesso_indirizzo_e_stessi_valori(capsys, server, gui, table, notation):
    """Con la stessa notazione e lo stesso testo, CLI e app leggono lo stesso offset e gli stessi valori."""
    regtype, texts = TABLES[table]
    text = texts[["0", "1", "plc"].index(notation)]
    rows = cli_json(capsys, server, "--table", table, "--notation", notation, "--address", text, "--count", "4")
    app_rows = gui_read(gui, regtype, STYLES[notation], text, 4)
    assert [r["address"] for r in rows] == [r["offset"] for r in app_rows] == [2, 3, 4, 5]
    if table in ("coils", "discrete"):
        assert [r["value"] for r in rows] == [1 if r["hex"] == "ON" else 0 for r in app_rows]
    else:
        assert [r["value"] for r in rows] == [int(r["decimal"]) for r in app_rows]
    assert dec.parse_address(text, regtype, STYLES[notation]) == 2     # il core che usano tutte e due


def _cell_value(cell, kind):
    """Il testo pieno dell'app come numero, nella stessa precisione che stampa la CLI."""
    if kind == "FLOAT32":
        return struct.unpack(">f", struct.pack(">f", float(cell)))[0]
    return float(cell) if kind == "FLOAT64" else int(cell)


@pytest.mark.parametrize("vtype, kind, words", [
    ("uint32", "UINT32", 2), ("int32", "INT32", 2), ("float32", "FLOAT32", 2),
    ("uint64", "UINT64", 4), ("int64", "INT64", 4), ("float64", "FLOAT64", 4)])
@pytest.mark.parametrize("order", list(dec.BYTE_ORDERS))
@pytest.mark.parametrize("block", ["safe", "neg"])
def test_tipi_a_16_32_64_bit_e_quattro_ordini(capsys, server, gui, vtype, kind, words, order, block):
    # nel blocco "neg" (bit alto acceso) un float puo' essere NaN: li' solo i tipi interi
    if block == "neg" and kind.startswith("FLOAT"):
        return
    start = 0 if block == "safe" else NEG_AT
    count = 8 // words
    rows = cli_json(capsys, server, "--table", "holding", "--address", str(start), "--count", str(count),
                    "--type", vtype, "--order", order)
    app_rows = gui_read(gui, "Holding Registers", "0-based", start, 8, kind, order)
    assert len(rows) == count
    assert [r["address"] for r in rows] == [start + words * i for i in range(count)]
    shown = [app_rows[words * i]["interpretedFull"] for i in range(count)]
    assert [_cell_value(c, kind) for c in shown] == [r["value"] for r in rows]
    # e il grezzo della CLI e' lo stesso dei registri che l'app mostra
    for i, row in enumerate(rows):
        chunk = [int(app_rows[words * i + j]["decimal"]) for j in range(words)]
        assert row["raw"] == " ".join(f"0x{v:04X}" for v in chunk)
        if not kind.startswith("FLOAT"):
            assert dec.decode(kind, chunk, order) == row["value"]


def test_uint16_int16_e_ascii(capsys, server, gui):
    rows = cli_json(capsys, server, "--address", str(NEG_AT), "--count", "4", "--type", "int16")
    app_rows = gui_read(gui, "Holding Registers", "0-based", NEG_AT, 4)
    assert [r["value"] for r in rows] == [int(r["int16"]) for r in app_rows] == [-2, -1, -32767, 2]
    rows = cli_json(capsys, server, "--address", str(NEG_AT), "--count", "4")
    assert [r["value"] for r in rows] == [int(r["uint16"]) for r in app_rows]
    server[0].write_holding(150, [0x4F6D, 0x6E69])               # "Omni"
    rows = cli_json(capsys, server, "--address", "150", "--count", "2", "--type", "ascii")
    app_rows = gui_read(gui, "Holding Registers", "0-based", 150, 2, "ASCII")
    assert rows[0]["value"] == app_rows[0]["interpretedFull"] == "Omni"


def test_numero_di_valori_contro_numero_di_registri(capsys, server, gui):
    """--count conta i valori (tre float32 = sei registri); nell'app il numero e' di registri."""
    rows = cli_json(capsys, server, "--address", "0", "--count", "3", "--type", "float32")
    app_rows = gui_read(gui, "Holding Registers", "0-based", 0, 3, "FLOAT32")
    assert len(rows) == 3 and len(app_rows) == 3            # 3 registri nell'app: un valore e mezzo
    assert app_rows[2]["interpretedFull"] == "incompleto"   # il terzo float32 vuole un registro in piu'
    app_rows = gui_read(gui, "Holding Registers", "0-based", 0, 6, "FLOAT32")
    assert len(app_rows) == 6
    assert [r["address"] for r in rows] == [0, 2, 4]
    assert [_cell_value(app_rows[i]["interpretedFull"], "FLOAT32") for i in (0, 2, 4)] == [r["value"] for r in rows]


def test_tabelle_a_bit_non_hanno_tipi(capsys, server, gui):
    rows = cli_json(capsys, server, "--table", "coils", "--address", "0", "--count", "8", "--type", "float32")
    assert [r["value"] for r in rows] == [1, 0, 1, 1, 0, 0, 1, 0]       # il tipo non conta sui bit
    assert len(rows) == 8
    app_rows = gui_read(gui, "Coils", "0-based", 0, 8, "FLOAT32")
    assert [1 if r["hex"] == "ON" else 0 for r in app_rows] == [r["value"] for r in rows]


# ------------------------------------------------------------------ Modbus: errori
def test_eccezione_modbus_stesso_messaggio(capsys, server, gui):
    code, _, err = run(capsys, "modbus", "read", "--host", "127.0.0.1", "--port", str(server[1]),
                       "--slave", str(SLAVE), "--address", "65530", "--count", "6")
    assert code == output.EXIT_DEVICE
    gui._last_spec = gui._last_values = None
    set_reader(gui, regtype="Holding Registers", addrStyle="0-based", address="65530", count="6", kind="Raw")
    gui.readOnce()
    assert wait_for(lambda: gui.readerFailure, 10)
    message = err.strip().removeprefix("errore: ")
    assert "ILLEGAL DATA ADDRESS" in message and message in gui.readerFailure


def test_oltre_65535_rifiutato_da_tutti_e_due(capsys, server, gui):
    code, _, err = run(capsys, "modbus", "read", "--host", "127.0.0.1", "--port", str(server[1]),
                       "--slave", str(SLAVE), "--address", "65530", "--count", "10")
    assert code == output.EXIT_USAGE and "65535" in err
    set_reader(gui, regtype="Holding Registers", addrStyle="0-based", address="65530", count="10")
    gui.readOnce()
    assert wait_for(lambda: any("65535" in i["message"] for i in gui._log.items), 10)
    assert "Lettura non eseguita" in gui._log.items[-1]["message"]


def test_timeout_stesso_messaggio(capsys, app):  # noqa: F811
    """Un dispositivo che accetta il collegamento e non risponde mai."""
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    held = []
    threading.Thread(target=lambda: [held.append(listener.accept()) for _ in range(2)], daemon=True).start()
    port = listener.getsockname()[1]
    b = None
    try:
        code, _, err = run(capsys, "modbus", "read", "--host", "127.0.0.1", "--port", str(port),
                           "--address", "0", "--timeout", "0.3")
        assert code == output.EXIT_DEVICE and "non ha risposto" in err
        QSettings().clear()
        b = Backend()
        b.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(port), "timeout": "0.3", "demo": False})
        assert wait_for(lambda: b.connected, 5)
        set_reader(b, slave="1", regtype="Holding Registers", addrStyle="0-based", address="0", count="1")
        b.readOnce()
        assert wait_for(lambda: b.readerFailure, 10)
        assert err.strip().removeprefix("errore: ") in b.readerFailure
    finally:
        if b is not None:
            b.shutdown()
        listener.close()
        for conn, _ in held:
            conn.close()


def test_collegamento_rifiutato_codice_1(capsys):
    port = free_port()                                          # libera, quindi nessuno ascolta
    code, out, err = run(capsys, "modbus", "read", "--host", "127.0.0.1", "--port", str(port),
                         "--address", "0", "--timeout", "0.3")
    assert code == output.EXIT_DEVICE and out == "" and err.strip()


# ------------------------------------------------------------------ lingua, flussi, file
def test_lingua_cambia_stderr_non_stdout(server):
    args = ("modbus", "read", "--host", "127.0.0.1", "--port", str(server[1]), "--slave", str(SLAVE),
            "--address", "0", "--count", "2", "--type", "float32", "--format", "json")
    it, en = proc("--lang", "it", *args), proc("--lang", "en", *args)
    assert it.returncode == en.returncode == 0
    assert it.stdout == en.stdout and json.loads(it.stdout)[0].keys() == {"address", "raw", "value", "status"}
    bad = ("modbus", "read", "--host", "127.0.0.1", "--port", str(server[1]), "--slave", str(SLAVE),
           "--address", "65530", "--count", "6", "--format", "json")
    it, en = proc("--lang", "it", *bad), proc("--lang", "en", *bad)
    assert it.returncode == en.returncode == output.EXIT_DEVICE
    assert it.stdout == en.stdout == b""                         # niente sporca stdout
    assert b"indirizzo non presente" in it.stderr and b"address" in en.stderr and it.stderr != en.stderr


def test_chiavi_json_e_csv_non_si_traducono(server):
    base = ("modbus", "read", "--host", "127.0.0.1", "--port", str(server[1]), "--slave", str(SLAVE),
            "--address", "0", "--count", "2")
    for lang in ("it", "en"):
        out = proc("--lang", lang, *base, "--format", "csv").stdout.decode().splitlines()
        assert out[0] == "address,raw,value,status" and out[1] == "0,16712,16712,ok"


def test_redirezione_su_file_in_bash(server, tmp_path):
    """`> file 2> errori`: i risultati nel primo, i messaggi nel secondo, anche con l'errore."""
    ok, bad = tmp_path / "ok.json", tmp_path / "bad.json"
    errors = tmp_path / "errori.txt"
    base = f'"{sys.executable}" -m omni_cli --lang en modbus read --host 127.0.0.1 --port {server[1]} --slave {SLAVE}'
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    done = subprocess.run(["bash", "-c", f'{base} --address 0 --count 2 --format json > "{ok}" 2> "{errors}"'],
                          cwd=ROOT, env=env, timeout=60)
    assert done.returncode == 0 and len(json.loads(ok.read_text(encoding="utf-8"))) == 2
    assert errors.read_text() == ""
    done = subprocess.run(["bash", "-c", f'{base} --address 65530 --count 6 --format json > "{bad}" 2> "{errors}"'],
                          cwd=ROOT, env=env, timeout=60)
    assert done.returncode == output.EXIT_DEVICE
    assert bad.read_text() == "" and "ILLEGAL DATA ADDRESS" in errors.read_text()


def test_scrittura_senza_yes_da_script_codice_2(server):
    done = proc("--lang", "en", "modbus", "write", "--host", "127.0.0.1", "--port", str(server[1]),
                "--slave", str(SLAVE), "--address", "50", "--value", "5")
    assert done.returncode == output.EXIT_USAGE and done.stdout == b"" and b"--yes" in done.stderr
    assert list(server[0].read_holding(50, 1)) == [0]


def test_scrittura_float32_stessi_registri_dell_app(capsys, server, gui):
    """Scrive dalla CLI e dall'app lo stesso valore con lo stesso ordine: stessi registri sul server."""
    code, _, err = run(capsys, "modbus", "write", "--host", "127.0.0.1", "--port", str(server[1]),
                       "--slave", str(SLAVE), "--address", "60", "--value", "12.5", "--type", "float32",
                       "--order", "CDAB", "--yes")
    assert code == 0, err
    from_cli = list(server[0].read_holding(60, 2))
    gui_read(gui, "Holding Registers", "0-based", 70, 2, "FLOAT32", "CDAB")
    results = []
    gui.writeFinished.connect(lambda ok, text: results.append((ok, text)))
    gui.writeValue(0, "12.5", "FLOAT32")
    assert wait_for(lambda: results, 10) and results[0][0] is True, results
    assert from_cli == list(server[0].read_holding(70, 2)) == [0x0000, 0x4148]


# ------------------------------------------------------------------ BACnet: CLI contro il core della grafica
NAME = "Caldaia più calda"
INSTANCE = 4321


@pytest.fixture(scope="module")
def bacnet_sim():
    port = free_udp_port()
    sim = SimulatedDevices()
    sim.start_ip("127.0.0.1/8", port, INSTANCE, NAME, "Centrale termica")
    yield port
    sim.stop()


@pytest.fixture
def core(bacnet_sim):
    """Il motore BACnet come lo usa la grafica (stesso core), su una porta sua."""
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", free_udp_port(), timeout_s=1.5)
    engine.add_device(INSTANCE, f"127.0.0.1:{bacnet_sim}")
    yield engine
    engine.stop()


def bacnet_args(port, *extra):
    return ["--interface", "127.0.0.1/8", "--port", str(free_udp_port()), "--timeout", "1", "--wait", "1",
            "--address", f"127.0.0.1:{port}", *extra]


def test_bacnet_oggetti_e_present_value(capsys, bacnet_sim, core):
    code, out, err = run(capsys, "bacnet", "objects", str(INSTANCE), *bacnet_args(bacnet_sim), "--format", "json")
    assert code == 0, err
    assert [r["object"] for r in json.loads(out)] == [bn.object_text(o) for o in core.object_list(INSTANCE)]
    code, out, _ = run(capsys, "bacnet", "read", str(INSTANCE), "ai:1", *bacnet_args(bacnet_sim), "--format", "json")
    row = json.loads(out)[0]
    assert code == 0 and row["property"] == "present-value"
    assert row["value"] == bn.format_full(core.read(INSTANCE, "analog-input,1", "present-value"))
    code, out, _ = run(capsys, "bacnet", "read", str(INSTANCE), "ao:1", "--all", *bacnet_args(bacnet_sim),
                       "--format", "json")
    app_pairs = core.read_all(INSTANCE, "analog-output,1")
    assert [r["property"] for r in json.loads(out)] == [name for name, _ in app_pairs]


def test_bacnet_scrittura_con_priorita_e_rilascio(capsys, bacnet_sim, core):
    oid = "analog-output,1"
    before = bn.format_full(core.read(INSTANCE, oid, "present-value"))
    code, out, err = run(capsys, "bacnet", "write", str(INSTANCE), "ao:1", "23.5", "--priority", "9", "--yes",
                         *bacnet_args(bacnet_sim), "--format", "json")
    assert code == 0, err
    row = json.loads(out)[0]
    assert row["written"] == "23.5" and row["priority"] == 9 and row["now"] == "23.5"
    assert bn.format_full(core.read(INSTANCE, oid, "present-value")) == "23.5"
    slots = bn.priority_slots(core.read(INSTANCE, oid, "priority-array"))
    assert slots[8] == "23.5" and all(s == "" for i, s in enumerate(slots) if i != 8)   # solo il livello 9
    code, out, err = run(capsys, "bacnet", "write", str(INSTANCE), "ao:1", "--null", "--priority", "9", "--yes",
                         *bacnet_args(bacnet_sim), "--format", "json")
    assert code == 0, err
    assert json.loads(out)[0]["written"] == "rilascio"
    assert bn.priority_slots(core.read(INSTANCE, oid, "priority-array")) == [""] * 16
    assert bn.format_full(core.read(INSTANCE, oid, "present-value")) == before     # torna il valore di riposo
    # lo stesso comando dato dall'app (core) lascia lo stesso segno che la CLI legge
    core.write(INSTANCE, oid, "present-value", "31", priority=10)
    code, out, _ = run(capsys, "bacnet", "read", str(INSTANCE), "ao:1", *bacnet_args(bacnet_sim), "--format", "json")
    assert float(json.loads(out)[0]["value"]) == 31.0
    core.write(INSTANCE, oid, "present-value", "null", priority=10)


def test_bacnet_priorita_fuori_intervallo_codice_2(capsys, bacnet_sim):
    for priority in ("0", "17"):
        code, _, err = run(capsys, "bacnet", "write", str(INSTANCE), "ao:1", "1", "--priority", priority, "--yes",
                           *bacnet_args(bacnet_sim))
        assert code == output.EXIT_USAGE and "1–16" in err


# ------------------------------------------------------------------ nomi con accenti
def test_nome_con_accenti_in_json_e_csv(bacnet_sim, core, tmp_path):
    args = ("bacnet", "whois", *bacnet_args(bacnet_sim), "--details")
    for locale in ("C", "POSIX", "en_US.UTF-8"):
        env = {"LC_ALL": locale, "LANG": locale}
        done = proc("--lang", "it", *args, "--format", "json", env=env)
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout.decode("utf-8"))[0]["name"] == NAME
        assert "più".encode("utf-8") in done.stdout                        # i byte sono utf-8, non escape
        done = proc("--lang", "it", *args, "--format", "csv", env=env)
        assert NAME in done.stdout.decode("utf-8").splitlines()[1]
    # su file con la redirezione di bash
    target = tmp_path / "dispositivi.csv"
    cmd = f'"{sys.executable}" -m omni_cli bacnet whois {" ".join(args[2:])} --format csv > "{target}" 2>/dev/null'
    done = subprocess.run(["bash", "-c", cmd], cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM="offscreen",
                                                                   LC_ALL="C"), timeout=60)
    assert done.returncode == 0
    assert NAME in target.read_text(encoding="utf-8")
    assert core.read(INSTANCE, f"device,{INSTANCE}", "object-name") == NAME     # stesso nome che vede l'app
