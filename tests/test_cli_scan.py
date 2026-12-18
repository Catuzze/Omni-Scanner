"""Riga di comando (7.32): omni scan su 127.0.0.1."""
import csv
import io
import json
import socket

import pytest

from core import i18n
from omni_cli import main as cli_main
from omni_cli import output, scan_cmd


@pytest.fixture
def porta_aperta():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)
    yield s.getsockname()[1]
    s.close()


@pytest.fixture(autouse=True)
def lingua_italiana(monkeypatch):
    monkeypatch.setenv("OMNI_LANG", "it")
    yield
    i18n.set_language("it")


def run(capsys, *argv):
    code = cli_main.main(list(argv))
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_scan_locale_trova_la_porta_aperta(capsys, porta_aperta):
    code, out, err = run(capsys, "scan", "127.0.0.1", "--ports", str(porta_aperta),
                         "--format", "json", "--quiet")
    assert code == 0
    rows = json.loads(out)
    assert rows[0]["ip"] == "127.0.0.1" and rows[0]["alive"] is True
    assert rows[0]["ports"] == [porta_aperta]
    assert set(rows[0]) == {"ip", "alive", "ports", "mac", "vendor"}
    assert err  # l'avanzamento sta su stderr, mai su stdout


def test_scan_csv(capsys, porta_aperta):
    code, out, _ = run(capsys, "scan", "127.0.0.1", "--ports", str(porta_aperta),
                       "--format", "csv", "--quiet")
    assert code == 0
    assert list(csv.DictReader(io.StringIO(out)))[0]["ports"] == str(porta_aperta)


def test_bersagli():
    assert scan_cmd.parse_targets("10.0.0.1-10.0.0.3") == ["10.0.0.1", "10.0.0.2", "10.0.0.3"]
    assert scan_cmd.parse_targets("10.0.0.254-255,10.0.0.254") == ["10.0.0.254", "10.0.0.255"]
    assert len(scan_cmd.parse_targets("10.0.0.0/30")) == 2
    for bad in ("", "pippo", "10.0.0.0/8", "10.0.0.5-10.0.0.1", "10.0.0.1-10.0.99.1"):
        with pytest.raises(output.CliError) as exc:
            scan_cmd.parse_targets(bad)
        assert exc.value.code == 2


def test_parametri_sbagliati_danno_2(capsys):
    assert run(capsys, "scan", "pippo")[0] == 2
    assert run(capsys, "scan", "127.0.0.1", "--ports", "0")[0] == 2
    assert run(capsys, "scan", "127.0.0.1", "--timeout", "0")[0] == 2
    assert run(capsys, "scan", "127.0.0.1", "--source", "xx")[0] == 2


def test_scan_in_inglese(capsys):
    try:
        code, _, err = run(capsys, "--lang", "en", "scan", "pippo")
        assert code == 2 and "Enter an IPv4" in err
    finally:
        i18n.set_language("it")
