"""Simulatori da riga di comando (7.32): omni sim bacnet / omni sim modbus, in un processo vero."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core import i18n
from omni_cli import main as cli_main
from omni_cli import output

ROOT = Path(__file__).resolve().parent.parent


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def free_tcp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Process:
    """`python -m omni_cli ...` con lo stderr letto da un thread: si aspetta una riga, poi Ctrl+C."""

    def __init__(self, *args):
        env = dict(os.environ, OMNI_LANG="it", PYTHONUNBUFFERED="1", QT_QPA_PLATFORM="offscreen")
        self.proc = subprocess.Popen([sys.executable, "-m", "omni_cli", *args], cwd=ROOT, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.lines = []
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self):
        for line in self.proc.stderr:
            self.lines.append(line.rstrip("\n"))
            if "Ctrl+C" in line:
                self._ready.set()
        self._ready.set()

    def wait_ready(self, timeout=40):
        assert self._ready.wait(timeout), "il simulatore non e' partito: " + "\n".join(self.lines)
        assert any("Ctrl+C" in line for line in self.lines), "\n".join(self.lines)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
        try:
            code = self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            code = self.proc.wait()
        self._thread.join(timeout=5)
        return code


def run(capsys, *args):
    code = cli_main.main(["--lang", "it", *args])
    out = capsys.readouterr()
    return code, out.out, out.err


def client(*extra):
    return ["--interface", "127.0.0.1/8", "--port", str(free_udp_port()), "--timeout", "1", "--wait", "1", *extra]


# ------------------------------------------------------------------ BACnet
def test_elenco_profili(capsys):
    code, out, _ = run(capsys, "sim", "bacnet", "--list-profiles", "--format", "json")
    names = [r["profile"] for r in json.loads(out)]
    assert code == output.EXIT_OK
    assert {"Regolatore ambiente", "Centrale termica", "Carico COV", "Demo"} <= set(names)


def test_senza_interface_rifiuta(capsys):
    code, _, err = run(capsys, "sim", "bacnet")
    assert code == output.EXIT_USAGE and "--interface" in err
    code, _, _ = run(capsys, "sim", "bacnet", "--interface", "127.0.0.1/8", "--profile", "Inesistente")
    assert code == output.EXIT_USAGE


def test_sim_bacnet_letto_e_scritto_dalla_cli(capsys):
    port = free_udp_port()
    proc = Process("sim", "bacnet", "--interface", "127.0.0.1/8", "--port", str(port), "--instance", "777",
                   "--profile", "Centrale termica")
    try:
        proc.wait_ready()
        address = ["--address", f"127.0.0.1:{port}"]
        code, out, _ = run(capsys, "bacnet", "whois", *client(*address, "--details", "--format", "json"))
        assert code == output.EXIT_OK and json.loads(out)[0]["instance"] == 777
        code, _, _ = run(capsys, "bacnet", "write", "777", "ao:1", "61", "--yes", *client(*address))
        assert code == output.EXIT_OK
        code, out, _ = run(capsys, "bacnet", "read", "777", "ao:1", *client(*address), "--format", "json")
        assert json.loads(out)[0]["value"] == "61"
    finally:
        assert proc.stop() == 0
    assert any("simulatore fermato" in line for line in proc.lines)


def test_sim_bacnet_demo_e_carico_cov_e_bbmd():
    port = free_udp_port()
    demo = Process("sim", "bacnet", "--interface", "127.0.0.1/8", "--port", str(port), "--profile", "Demo")
    try:
        demo.wait_ready()
        assert sum("dispositivo" in line and "127.0.0.1:" in line for line in demo.lines) == 5
    finally:
        assert demo.stop() == 0
    port = free_udp_port()
    peers = f"127.0.0.1:{free_udp_port()}"
    load = Process("sim", "bacnet", "--interface", "127.0.0.1/8", "--port", str(port), "--profile", "Carico COV",
                   "--cov-rate", "20", "--cov-points", "5", "--bbmd", "--bbmd-peers", peers, "--count", "2")
    try:
        load.wait_ready()
        assert any(line.startswith("BBMD attivo") for line in load.lines)
        assert sum(line.startswith("dispositivo") for line in load.lines) == 2
    finally:
        assert load.stop() == 0


def test_sim_bacnet_porta_occupata_e_cov_non_valido(capsys):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as busy:
        busy.bind(("127.0.0.1", 0))
        code, _, err = run(capsys, "sim", "bacnet", "--interface", "127.0.0.1/8",
                           "--port", str(busy.getsockname()[1]))
        assert code == output.EXIT_DEVICE and "già usata" in err
    code, _, _ = run(capsys, "sim", "bacnet", "--interface", "127.0.0.1/8", "--port", str(free_udp_port()),
                     "--profile", "Carico COV", "--cov-rate", "5000")
    assert code == output.EXIT_USAGE


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="serve un utente senza root")
def test_porta_bassa_senza_root_da_permesso(capsys):
    code, _, err = run(capsys, "sim", "bacnet", "--interface", "127.0.0.1/8", "--port", "80")
    assert code == output.EXIT_PERMISSION and "root" in err
    code, _, _ = run(capsys, "sim", "modbus", "--port", "80")
    assert code == output.EXIT_PERMISSION


# ------------------------------------------------------------------ Modbus
def _modbus_client(port):
    from pymodbus.client import ModbusTcpClient
    client = ModbusTcpClient("127.0.0.1", port=port, timeout=3)
    assert client.connect()
    return client


def test_sim_modbus_uno_slave():
    port = free_tcp_port()
    proc = Process("sim", "modbus", "--port", str(port))
    try:
        proc.wait_ready()
        client = _modbus_client(port)
        try:
            holding = client.read_holding_registers(3, count=4, device_id=1)
            assert not holding.isError() and holding.registers == [3, 4, 5, 6]
            assert client.write_register(10, 4321, device_id=1).isError() is False
            assert client.read_holding_registers(10, count=1, device_id=1).registers == [4321]
            assert client.read_input_registers(2, count=1, device_id=1).registers == [1002]
        finally:
            client.close()
    finally:
        assert proc.stop() == 0


def test_sim_modbus_piu_slave():
    port = free_tcp_port()
    proc = Process("sim", "modbus", "--port", str(port), "--slaves", "1,2")
    try:
        proc.wait_ready()
        client = _modbus_client(port)
        try:
            for slave in (1, 2):
                response = client.read_holding_registers(0, count=2, device_id=slave)
                assert not response.isError() and response.registers == [0, 1]
            assert client.write_register(5, 99, device_id=2).isError() is False
            assert client.read_holding_registers(5, count=1, device_id=1).registers == [5]    # slave separati
            assert client.read_holding_registers(5, count=1, device_id=2).registers == [99]
        finally:
            client.close()
    finally:
        assert proc.stop() == 0


def test_sim_modbus_parametri_sbagliati(capsys):
    for args in (["--slaves", "0"], ["--slaves", "1,1"], ["--slaves", "x"], ["--interface", "no"]):
        code, _, _ = run(capsys, "sim", "modbus", "--port", str(free_tcp_port()), *args)
        assert code == output.EXIT_USAGE
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        code, _, err = run(capsys, "sim", "modbus", "--port", str(busy.getsockname()[1]))
        assert code == output.EXIT_DEVICE and "già usata" in err


def test_sim_inglese(capsys):
    try:
        code = cli_main.main(["--lang", "en", "sim", "bacnet"])
        assert code == output.EXIT_USAGE and "does not listen on all cards" in capsys.readouterr().err
    finally:
        i18n.set_language("it")
