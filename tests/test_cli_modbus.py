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
        {"address": 0, "raw": 11, "value": 11, "status": "ok"},
        {"address": 1, "raw": 65535, "value": 65535, "status": "ok"},
        {"address": 2, "raw": 3, "value": 3, "status": "ok"},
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
        assert json.loads(out) == [{"address": 20, "raw": 77, "value": 77, "status": "ok"}]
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


# ---------------------------------------------------------------- scritture: intervallo del tipo
def wr(port, *extra):
    return ["modbus", "write", "--host", "127.0.0.1", "--port", str(port), "--slave", str(SLAVE),
            *extra]


class MotoreVietato:
    """Se il comando prova ad aprire il collegamento, la prova fallisce."""
    chiamate = 0

    def __init__(self, *a, **k):
        MotoreVietato.chiamate += 1


@pytest.mark.parametrize("vtype,value", [
    ("uint16", "-1"), ("uint16", "65536"), ("int16", "-32769"), ("int16", "32768"),
    ("int16", "65535"), ("int16", "0xFFFF"), ("uint16", "0b10000000000000000"),
    ("uint32", "-1"), ("uint32", "4294967296"), ("int32", "2147483648"),
    ("int32", "-2147483649"), ("uint64", "-1"), ("uint64", str(2 ** 64)),
    ("int64", str(2 ** 63)), ("int64", str(-2 ** 63 - 1)),
])
def test_write_fuori_intervallo_del_tipo_da_2_senza_motore(server, capsys, monkeypatch, vtype, value):
    srv, port = server
    srv.write_holding(80, [1234, 1234, 1234, 1234])
    monkeypatch.setattr("omni_cli.modbus_cmd.ModbusEngine", MotoreVietato)
    MotoreVietato.chiamate = 0
    code, out, err = run(capsys, *wr(port, "--address", "80", "--type", vtype, "--value", value, "--yes"))
    assert code == 2 and err and not out
    assert MotoreVietato.chiamate == 0
    assert list(srv.read_holding(80, 4)) == [1234] * 4


def test_write_piu_valori_uno_sbagliato_rifiuta_tutto(server, capsys, monkeypatch):
    srv, port = server
    srv.write_holding(90, [7, 7, 7])
    monkeypatch.setattr("omni_cli.modbus_cmd.ModbusEngine", MotoreVietato)
    MotoreVietato.chiamate = 0
    code, _, err = run(capsys, *wr(port, "--address", "90", "--type", "int16",
                                   "--value", "1", "2", "40000", "--yes"))
    assert code == 2 and MotoreVietato.chiamate == 0
    assert list(srv.read_holding(90, 3)) == [7, 7, 7]


@pytest.mark.parametrize("vtype,value,atteso", [
    ("uint16", "0", 0), ("uint16", "65535", 65535), ("uint16", "0xFFFF", 65535),
    ("uint16", "0b101", 5), ("int16", "-32768", 0x8000), ("int16", "32767", 0x7FFF),
    ("int16", "-1", 0xFFFF), ("int16", "0x7FFF", 0x7FFF),
])
def test_write_dentro_intervallo_del_tipo(server, capsys, vtype, value, atteso):
    srv, port = server
    code, _, _ = run(capsys, *wr(port, "--address", "100", "--type", vtype, "--value", value, "--yes"))
    assert code == 0 and list(srv.read_holding(100, 1)) == [atteso]
    # rilettura con lo stesso tipo: torna quanto scritto
    code, out, _ = run(capsys, *base(port, "--address", "100", "--type", vtype, "--format", "json"))
    assert code == 0
    assert json.loads(out)[0]["raw"] == atteso
    assert json.loads(out)[0]["value"] == (atteso - 0x10000 if vtype == "int16" and atteso > 0x7FFF else atteso)


# ---------------------------------------------------------------- abbreviazioni e conferma
@pytest.mark.parametrize("flag", ["--y", "--ye"])
def test_abbreviazione_di_yes_da_2_senza_scrivere(server, capsys, monkeypatch, flag):
    srv, port = server
    srv.write_holding(110, [3])
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    code, _, err = run(capsys, *wr(port, "--address", "110", "--value", "9", flag))
    assert code == 2 and err
    assert list(srv.read_holding(110, 1)) == [3]


def test_conferma_interattiva_no_non_scrive(server, capsys, monkeypatch):
    srv, port = server
    srv.write_holding(120, [3])

    class Tty(io.StringIO):
        def isatty(self):
            return True
    monkeypatch.setattr("sys.stdin", Tty("n\n"))
    code, _, _ = run(capsys, *wr(port, "--address", "120", "--value", "9"))
    assert code == 2 and list(srv.read_holding(120, 1)) == [3]
    monkeypatch.setattr("sys.stdin", Tty("s\n"))
    code, _, _ = run(capsys, *wr(port, "--address", "120", "--value", "9"))
    assert code == 0 and list(srv.read_holding(120, 1)) == [9]


def test_nessun_parser_accetta_abbreviazioni():
    import argparse
    parser = cli_main.build_parser()
    visti = []

    def visita(p):
        visti.append(p)
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                for sp in action.choices.values():
                    visita(sp)
    visita(parser)
    assert len(visti) > 10
    assert all(p.allow_abbrev is False for p in visti)


# ---------------------------------------------------------------- JSON standard: valori non finiti
def rigido(text):
    """Analizza il JSON come un parser rigoroso: NaN e Infinity sono un errore."""
    def no(token):
        raise AssertionError("token non standard nel JSON: " + token)
    return json.loads(text, parse_constant=no)


NON_FINITI = [
    ((0x7FC0, 0x0000), "NaN"), ((0x7F80, 0x0000), "+Inf"), ((0xFF80, 0x0000), "-Inf"),
]


@pytest.mark.parametrize("regs,nome", NON_FINITI)
def test_float32_non_finito_e_null_con_status(server, capsys, regs, nome):
    srv, port = server
    srv.write_holding(140, list(regs))
    code, out, _ = run(capsys, *base(port, "--address", "140", "--type", "float32", "--format", "json"))
    assert code == 0
    row = rigido(out)[0]
    assert row["value"] is None and row["status"] == nome
    assert row["raw"] == f"0x{regs[0]:04X} 0x{regs[1]:04X}" and row["address"] == 140


def test_float64_non_finito_e_valori_normali_status_ok(server, capsys):
    srv, port = server
    srv.write_holding(145, [0x7FF8, 0, 0, 0, 0x3FF8, 0, 0, 0])
    code, out, _ = run(capsys, *base(port, "--address", "145", "--count", "2", "--type", "float64",
                                     "--format", "json"))
    rows = rigido(out)
    assert code == 0 and rows[0]["value"] is None and rows[0]["status"] == "NaN"
    assert rows[1]["value"] == 1.5 and rows[1]["status"] == "ok"


def test_uint64_grande_resta_esatto(server, capsys):
    srv, port = server
    srv.write_holding(155, [0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF])
    code, out, _ = run(capsys, *base(port, "--address", "155", "--type", "uint64", "--format", "json"))
    row = rigido(out)[0]
    assert code == 0 and row["value"] == 2 ** 64 - 1 and row["status"] == "ok"
    assert "18446744073709551615" in out


def test_csv_e_tabella_scrivono_nan_leggibile(server, capsys):
    srv, port = server
    srv.write_holding(160, [0x7FC0, 0, 0x7F80, 0, 0xFF80, 0])
    code, out, _ = run(capsys, *base(port, "--address", "160", "--count", "3", "--type", "float32",
                                     "--format", "csv"))
    rows = list(csv.DictReader(io.StringIO(out)))
    assert [(r["value"], r["status"]) for r in rows] == [("NaN", "NaN"), ("+Inf", "+Inf"), ("-Inf", "-Inf")]
    code, out, _ = run(capsys, *base(port, "--address", "160", "--count", "3", "--type", "float32"))
    assert "NaN" in out and "+Inf" in out and "-Inf" in out and "status" in out.splitlines()[0]


def test_watch_json_non_finito_e_json_standard(server, capsys, monkeypatch):
    srv, port = server
    srv.write_holding(170, [0x7FC0, 0])
    monkeypatch.setattr("omni_cli.modbus_cmd.time.sleep",
                        lambda _: (_ for _ in ()).throw(KeyboardInterrupt))
    code, out, _ = run(capsys, *base(port, "--address", "170", "--type", "float32", "--watch", "0.1",
                                     "--format", "json"))
    row = rigido(out.strip().splitlines()[0])["values"][0]
    assert code == 0 and row["value"] is None and row["status"] == "NaN"


def test_json_en_cambia_solo_i_messaggi(server, capsys):
    srv, port = server
    srv.write_holding(180, [0x7FC0, 0])
    argv = base(port, "--address", "180", "--type", "float32", "--format", "json")
    try:
        _, out_it, err_it = run(capsys, "--lang", "it", *argv)
        _, out_en, err_en = run(capsys, "--lang", "en", *argv)
        assert out_it == out_en and rigido(out_en)[0]["status"] == "NaN"
        _, _, err = run(capsys, "--lang", "en", *wr(port, "--address", "0", "--type", "int16",
                                                     "--value", "40000", "--yes"))
        assert "allowed values" in err and "ammessi" not in err
    finally:
        i18n.set_language("it")
