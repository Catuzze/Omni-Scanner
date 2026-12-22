"""Riga di comando BACnet (7.32): whois, objects, read, write contro un simulatore in locale."""
import json
import socket

import pytest

from core import i18n
from core.bacnet_sim import SimulatedDevices
from omni_cli import main as cli_main
from omni_cli import output


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def sim_port():
    port = free_udp_port()
    sim = SimulatedDevices()
    sim.start_ip("127.0.0.1/8", port, 555, "Centrale di prova", "Centrale termica")
    try:
        yield port
    finally:
        sim.stop()


def run(capsys, *args):
    """Lancia il comando con una porta del client libera; torna (codice, stdout, stderr)."""
    code = cli_main.main(["--lang", "it", *args])
    out = capsys.readouterr()
    return code, out.out, out.err


def client(*extra):
    return ["--interface", "127.0.0.1/8", "--port", str(free_udp_port()), "--timeout", "1", "--wait", "1", *extra]


def test_whois_diretto_con_dettagli(capsys, sim_port):
    code, out, _ = run(capsys, "bacnet", "whois", *client("--address", f"127.0.0.1:{sim_port}", "--details",
                                                          "--format", "json"))
    assert code == output.EXIT_OK
    rows = json.loads(out)
    assert rows[0]["instance"] == 555 and rows[0]["address"] == f"127.0.0.1:{sim_port}"
    assert rows[0]["name"] == "Centrale di prova" and rows[0]["model"]


def test_whois_senza_risposta_con_address_da_1(capsys):
    code, out, err = run(capsys, "bacnet", "whois", *client("--address", f"127.0.0.1:{free_udp_port()}"))
    assert code == output.EXIT_DEVICE and "nessun dispositivo" in err


def test_interface_obbligatoria(capsys):
    code, _, _ = run(capsys, "bacnet", "whois")
    assert code == output.EXIT_USAGE


def test_objects_e_read(capsys, sim_port):
    base = ["--address", f"127.0.0.1:{sim_port}"]
    code, out, _ = run(capsys, "bacnet", "objects", "555", *client(*base), "--format", "json", "--details")
    assert code == output.EXIT_OK
    rows = json.loads(out)
    assert any(r["object"] == "analog-output,1" for r in rows) and all("name" in r for r in rows)
    code, out, _ = run(capsys, "bacnet", "read", "555", "ai:1", *client(*base), "--format", "json")
    assert code == output.EXIT_OK
    row = json.loads(out)[0]
    assert row["object"] == "analog-input,1" and row["property"] == "present-value"
    float(row["value"])                        # un numero, scritto per intero
    code, out, _ = run(capsys, "bacnet", "read", "555", "analog-input,1", "object-name", *client(*base),
                       "--format", "csv")
    assert code == output.EXIT_OK and out.splitlines()[0] == "object,property,value"
    code, out, _ = run(capsys, "bacnet", "read", "555", "ao,1", "--all", *client(*base), "--format", "json")
    names = [r["property"] for r in json.loads(out)]
    assert code == output.EXIT_OK and "present-value" in names and "object-name" in names


def test_read_errori(capsys, sim_port):
    base = ["--address", f"127.0.0.1:{sim_port}"]
    code, _, err = run(capsys, "bacnet", "read", "555", "pippo", *client(*base))
    assert code == output.EXIT_USAGE and "oggetto" in err
    code, _, err = run(capsys, "bacnet", "read", "abc", "ai:1", *client(*base))
    assert code == output.EXIT_USAGE
    code, _, _ = run(capsys, "bacnet", "read", "555", "ai:999", *client(*base))
    assert code == output.EXIT_DEVICE
    code, _, err = run(capsys, "bacnet", "read", "556", "ai:1", *client("--address", f"127.0.0.1:{free_udp_port()}"))
    assert code == output.EXIT_DEVICE


def test_write_senza_yes_da_script_da_2_e_non_scrive(capsys, sim_port):
    base = ["--address", f"127.0.0.1:{sim_port}"]
    code, _, err = run(capsys, "bacnet", "write", "555", "ao:1", "12", *client(*base))
    assert code == output.EXIT_USAGE and "--yes" in err
    code, out, _ = run(capsys, "bacnet", "read", "555", "ao:1", *client(*base), "--format", "json")
    assert json.loads(out)[0]["value"] != "12"


def test_write_con_yes_priorita_e_rilascio(capsys, sim_port):
    base = ["--address", f"127.0.0.1:{sim_port}"]
    code, out, _ = run(capsys, "bacnet", "write", "555", "ao:1", "77", "--priority", "8", "--yes", *client(*base),
                       "--format", "json")
    assert code == output.EXIT_OK
    row = json.loads(out)[0]
    assert row["priority"] == 8 and row["now"] == "77"
    code, out, _ = run(capsys, "bacnet", "write", "555", "ao:1", "--null", "--priority", "8", "--yes", *client(*base),
                       "--format", "json")
    assert code == output.EXIT_OK and json.loads(out)[0]["now"] != "77"


def test_write_rifiuta_nan_infinito_e_priorita_sbagliata(capsys, sim_port):
    base = ["--address", f"127.0.0.1:{sim_port}"]
    for bad in ("nan", "inf", "-inf"):
        # con "--" un valore negativo non si scambia per un'opzione
        code, _, err = run(capsys, "bacnet", "write", "555", "ao:1", "--yes", *client(*base), "--", bad)
        assert code == output.EXIT_USAGE and "non finito" in err
    code, _, _ = run(capsys, "bacnet", "write", "555", "ao:1", "1", "--priority", "17", "--yes", *client(*base))
    assert code == output.EXIT_USAGE
    code, _, _ = run(capsys, "bacnet", "write", "555", "ao:1", "--yes", *client(*base))      # manca il valore
    assert code == output.EXIT_USAGE
    code, _, _ = run(capsys, "bacnet", "write", "555", "ao:1", "--null", "--property", "object-name", "--yes",
                     *client(*base))                                                          # niente priorita'
    assert code == output.EXIT_USAGE


def test_inglese(capsys, sim_port):
    try:
        code = cli_main.main(["--lang", "en", "bacnet", "write", "555", "ao:1", "5", *client(
            "--address", f"127.0.0.1:{sim_port}")])
        err = capsys.readouterr().err
        assert code == output.EXIT_USAGE and "write not confirmed" in err
        code = cli_main.main(["--lang", "en", "bacnet", "read", "555", "pippo", *client(
            "--address", f"127.0.0.1:{sim_port}")])
        assert code == output.EXIT_USAGE and "error:" in capsys.readouterr().err
    finally:
        i18n.set_language("it")
