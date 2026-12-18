"""Riga di comando (7.32): omni modbus read / write contro un server simulato su 127.0.0.1."""
import csv
import io
import json
import logging
import socket

import pytest

from core import i18n
from core.modbus import ModbusServerEngine, float32_to_registers
from omni_cli import main as cli_main
from omni_cli import output

logging.getLogger("pymodbus").setLevel(logging.CRITICAL)
SLAVE = 7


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


@pytest.fixture(autouse=True)
def lingua_italiana(monkeypatch):
    monkeypatch.setenv("OMNI_LANG", "it")
    yield
    i18n.set_language("it")


def run(capsys, *argv):
    code = cli_main.main(list(argv))
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def base(port, *extra):
    return ["modbus", "read", "--host", "127.0.0.1", "--port", str(port), "--slave", str(SLAVE),
            "--timeout", "1", *extra]


def test_lettura_holding_json(server, capsys):
    srv, port = server
    srv.write_holding(0, [11, 0xFFFF, 3])
    code, out, _ = run(capsys, *base(port, "--address", "0", "--count", "3", "--format", "json"))
    assert code == 0
    assert json.loads(out) == [
        {"address": 0, "raw": 11, "value": 11},
        {"address": 1, "raw": 65535, "value": 65535},
        {"address": 2, "raw": 3, "value": 3},
    ]


def test_int16_con_segno(server, capsys):
    srv, port = server
    srv.write_holding(4, [0xFFFF])
    code, out, _ = run(capsys, *base(port, "--address", "4", "--type", "int16", "--format", "json"))
    assert code == 0 and json.loads(out)[0]["value"] == -1


def test_float32_valore_pieno(server, capsys):
    srv, port = server
    regs = list(float32_to_registers(22.3))
    srv.write_holding(10, regs)
    code, out, _ = run(capsys, *base(port, "--address", "10", "--type", "float32", "--format", "json"))
    assert code == 0
    row = json.loads(out)[0]
    assert row["address"] == 10 and row["value"] == pytest.approx(22.3, abs=1e-6)
    assert row["value"] != 22.3  # float32 -> double: nessun arrotondamento a 2 decimali
    assert len(repr(row["value"])) > 5


def test_notazione_plc_e_una_base(server, capsys):
    srv, port = server
    srv.write_holding(20, [77])
    for notation, text in (("plc", "40021"), ("1", "21")):
        code, out, _ = run(capsys, *base(port, "--address", text, "--notation", notation,
                                         "--format", "json"))
        assert code == 0
        assert json.loads(out) == [{"address": 20, "raw": 77, "value": 77}]
    code, _, err = run(capsys, *base(port, "--address", "123", "--notation", "plc"))
    assert code == 2 and err


def test_coils_e_csv(server, capsys):
    srv, port = server
    srv.write_coils(0, [1, 0, 1])
    code, out, _ = run(capsys, *base(port, "--table", "coils", "--address", "0", "--count", "3",
                                     "--format", "csv"))
    assert code == 0
    rows = list(csv.DictReader(io.StringIO(out)))
    assert [r["value"] for r in rows] == ["1", "0", "1"]


def test_tabella_a_video(server, capsys):
    _, port = server
    code, out, _ = run(capsys, *base(port, "--address", "0"))
    assert code == 0 and "address" in out.splitlines()[0]


def test_write_con_yes_e_rilettura(server, capsys):
    srv, port = server
    code, out, err = run(capsys, "modbus", "write", "--host", "127.0.0.1", "--port", str(port),
                         "--slave", str(SLAVE), "--address", "30", "--value", "5", "6", "--yes",
                         "--format", "json")
    assert code == 0
    assert [r["result"] for r in json.loads(out)] == ["scritto", "scritto"]
    assert list(srv.read_holding(30, 2)) == [5, 6]
    code, out, _ = run(capsys, "modbus", "write", "--host", "127.0.0.1", "--port", str(port),
                       "--slave", str(SLAVE), "--address", "40", "--type", "float32",
                       "--value", "1.5", "--yes", "--format", "json")
    assert code == 0 and list(srv.read_holding(40, 2)) == list(float32_to_registers(1.5))
    code, _, _ = run(capsys, "modbus", "write", "--host", "127.0.0.1", "--port", str(port),
                     "--slave", str(SLAVE), "--table", "coils", "--address", "50",
                     "--value", "1", "--yes")
    assert code == 0 and bool(srv.read_coils(50, 1)[0])


def test_write_senza_yes_da_script_da_2(server, capsys, monkeypatch):
    srv, port = server
    srv.write_holding(60, [0])
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    code, _, err = run(capsys, "modbus", "write", "--host", "127.0.0.1", "--port", str(port),
                       "--slave", str(SLAVE), "--address", "60", "--value", "9")
    assert code == 2 and "--yes" in err
    assert list(srv.read_holding(60, 1)) == [0]


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "1e999", "abc"])
def test_write_rifiuta_nan_e_infinito(server, capsys, bad):
    _, port = server
    code, _, err = run(capsys, "modbus", "write", "--host", "127.0.0.1", "--port", str(port),
                       "--slave", str(SLAVE), "--address", "70", "--type", "float32",
                       "--value", bad, "--yes")
    assert code == 2 and err


def test_porta_chiusa_da_1(capsys):
    code, _, err = run(capsys, *base(free_port(), "--address", "0"))
    assert code == 1 and err


def test_eccezione_modbus_da_1(server, capsys):
    _, port = server
    code, _, err = run(capsys, *base(port, "--address", "60000"))
    assert code == 1 and err


def test_collegamento_mancante_o_doppio_da_2(capsys):
    assert run(capsys, "modbus", "read", "--address", "0")[0] == 2
    assert run(capsys, "modbus", "read", "--address", "0", "--host", "127.0.0.1",
               "--serial", "COM1")[0] == 2


def test_seriale_senza_permesso_da_3(capsys, monkeypatch, tmp_path):
    dev = tmp_path / "ttyFAKE"
    dev.write_text("")
    monkeypatch.setattr("os.access", lambda *a, **k: False)
    code, _, err = run(capsys, "modbus", "read", "--serial", str(dev), "--address", "0")
    assert code == output.EXIT_PERMISSION
    assert "dialout" in err or "permesso" in err.lower()


def test_watch_json_una_riga_per_lettura(server, capsys, monkeypatch):
    srv, port = server
    srv.write_holding(0, [1])
    calls = {"n": 0}

    def fake_sleep(_):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr("omni_cli.modbus_cmd.time.sleep", fake_sleep)
    code, out, _ = run(capsys, *base(port, "--address", "0", "--watch", "0.1", "--format", "json"))
    assert code == 0
    lines = out.strip().splitlines()
    assert len(lines) == 2
    assert all(json.loads(l)["values"][0]["value"] == 1 for l in lines)


def test_messaggi_in_inglese(capsys):
    try:
        code, _, err = run(capsys, "--lang", "en", *base(free_port(), "--address", "0"))
        assert code == 1
        assert "error:" in err and "errore" not in err
        code, _, err = run(capsys, "--lang", "en", "modbus", "read", "--address", "0")
        assert code == 2 and "choose the link" in err
    finally:
        i18n.set_language("it")
