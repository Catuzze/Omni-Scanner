"""Riga di comando (7.32): parti comuni (uscita, codici, lingua)."""
import io
import json

from omni_cli import main as cli_main
from omni_cli import output


def test_json_tiene_il_valore_pieno():
    buf = io.StringIO()
    output.emit([{"a": 1, "v": 21.123456789}], "json", stream=buf)
    assert json.loads(buf.getvalue()) == [{"a": 1, "v": 21.123456789}]


def test_csv_e_tabella():
    rows = [{"ip": "10.0.0.1", "porte": [502, 47808]}]
    buf = io.StringIO()
    output.emit(rows, "csv", stream=buf)
    assert buf.getvalue().splitlines() == ["ip,porte", "10.0.0.1,502 47808"]
    buf = io.StringIO()
    output.emit(rows, "table", stream=buf)
    assert "10.0.0.1" in buf.getvalue()


def test_comando_mancante_e_scritto_male_danno_2():
    assert cli_main.main([]) == output.EXIT_USAGE
    assert cli_main.main(["--non-esiste"]) == output.EXIT_USAGE


def test_versione(capsys):
    assert cli_main.main(["--version"]) == output.EXIT_OK
    assert "Omni-Scanner" in capsys.readouterr().out


def test_conferma_senza_terminale_rifiuta():
    class NoTty(io.StringIO):
        def isatty(self):
            return False
    try:
        output.confirm("Scrivere?", yes=False, stdin=NoTty())
    except output.CliError as exc:
        assert exc.code == output.EXIT_USAGE
    else:
        raise AssertionError("doveva rifiutare")
    assert output.confirm("Scrivere?", yes=True)


def _rigido(text):
    def no(token):
        raise AssertionError("token non standard: " + token)
    return json.loads(text, parse_constant=no)


def test_json_non_finito_diventa_null_con_status():
    buf = io.StringIO()
    rows = [{"value": float("nan")}, {"value": float("inf")}, {"value": float("-inf")},
            {"value": 1.5, "status": "ok"}, {"value": 2 ** 64 - 1},
            {"nested": {"a": [float("nan"), 3], "b": (float("inf"),)}, "x": float("nan")}]
    output.emit(rows, "json", stream=buf)
    got = _rigido(buf.getvalue())
    assert got[0] == {"value": None, "status": "NaN"}
    assert got[1] == {"value": None, "status": "+Inf"}
    assert got[2] == {"value": None, "status": "-Inf"}
    assert got[3] == {"value": 1.5, "status": "ok"}
    assert got[4] == {"value": 2 ** 64 - 1} and "18446744073709551615" in buf.getvalue()
    assert got[5] == {"nested": {"a": [None, 3], "b": [None]}, "x": None}


def test_dumps_json_rifiuta_ogni_non_finito_rimasto():
    assert output.dumps_json({"v": float("nan")}) == '{"v": null}'
    assert output.json_safe([float("inf")]) == [None]


def test_csv_e_tabella_non_finiti_leggibili():
    rows = [{"v": float("nan")}, {"v": float("inf")}, {"v": float("-inf")}]
    for fmt in ("csv", "table"):
        buf = io.StringIO()
        output.emit(rows, fmt, stream=buf)
        assert all(t in buf.getvalue() for t in ("NaN", "+Inf", "-Inf"))


def test_bacnet_write_yes_e_y_si_ma_non_le_abbreviazioni(capsys):
    parser = cli_main.build_parser()
    base = ["bacnet", "write", "--interface", "127.0.0.1/24", "1", "av:1", "5"]
    assert parser.parse_args(base + ["--yes"]).yes is True
    assert parser.parse_args(base + ["-y"]).yes is True
    for abbreviazione in ("--y", "--ye"):
        assert cli_main.main(base + [abbreviazione]) == output.EXIT_USAGE
        assert capsys.readouterr().err
