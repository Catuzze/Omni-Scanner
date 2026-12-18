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
