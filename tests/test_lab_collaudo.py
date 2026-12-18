"""Collaudo del Lab con un processo vero (python -m omni_lab): T1-T7 con tools/lab_collaudo.py,
T6 ripetuta e T8 (arresto, porte libere, ripartenza con pompe ferme)."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import lab_client as mb  # noqa: E402
import lab_collaudo as collaudo  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def porta_libera(port):
    """Nessuno ascolta piu' (connessione rifiutata) e un nuovo server puo' legarla (come fa asyncio, con SO_REUSEADDR)."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return False
    except OSError:
        pass
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


class Banco:
    """`python -m omni_lab` in un processo vero, con lo stderr letto da un thread."""

    def __init__(self):
        self.http, self.modbus = free_port(), free_port()
        while self.modbus == self.http:
            self.modbus = free_port()
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        self.proc = subprocess.Popen([sys.executable, "-m", "omni_lab", "--http", f"127.0.0.1:{self.http}",
                                      "--modbus", f"127.0.0.1:{self.modbus}"], cwd=ROOT, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.lines, self._pronto = [], threading.Event()
        threading.Thread(target=self._leggi, daemon=True).start()
        assert self._pronto.wait(20), "il banco non e' partito: " + "\n".join(self.lines)

    def _leggi(self):
        for riga in self.proc.stderr:
            self.lines.append(riga.rstrip())
            if "SIMULAZIONE attiva" in riga:
                self._pronto.set()
        self._pronto.set()

    def ferma(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
        try:
            return self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            return self.proc.wait()

    def args(self):
        return ["--http-port", str(self.http), "--modbus-port", str(self.modbus), "--pid", str(self.proc.pid)]

    def banco(self):
        return collaudo.Banco("127.0.0.1", self.http, self.modbus)


@pytest.fixture
def banco():
    b = Banco()
    yield b
    b.ferma()


def test_collaudo_t1_t7_contro_un_processo_vero(banco, tmp_path):
    t0 = time.monotonic()
    esito = tmp_path / "esito.json"
    code = collaudo.main([*banco.args(), "--json", str(esito)])
    dati = json.loads(esito.read_text(encoding="utf-8"))
    assert code == 0, json.dumps(dati, ensure_ascii=False, indent=1)
    assert [p["prova"] for p in dati["prove"]] == [f"T{i}" for i in range(1, 8)]
    assert all(p["esito"] == "SUPERATA" for p in dati["prove"]) and dati["ok"] is True
    assert time.monotonic() - t0 < 40
    assert banco.ferma() == 0
    assert porta_libera(banco.http) and porta_libera(banco.modbus)


def test_t6_ripetuta_tre_volte_nessuna_partenza_tardiva(banco):
    b = banco.banco()
    for giro, come in enumerate(("ferma", "reset", "reset-globale"), 1):
        ok, msg = collaudo._annullo(b, come)
        assert ok, f"giro {giro}, {come}: {msg}"
    # e dopo i giri una partenza vera funziona ancora
    b.reset()
    b.wr_reg(1, 0, 300)
    b.wr_coil(1, 0, 1)
    ok, _ = collaudo.attendi(lambda: b.rd("discrete", 1, 0)[0] == 1)
    assert ok and b.rd("input", 1, 0) == [300]


def test_t8_arresto_porte_libere_e_ripartenza_con_pompe_ferme(banco):
    b = banco.banco()
    b.wr_reg(1, 0, 900)
    b.wr_coil(1, 0, 1)
    ok, _ = collaudo.attendi(lambda: b.rd("discrete", 1, 0)[0] == 1)
    assert ok and b.stato(1)[4] == 900
    http, modbus = banco.http, banco.modbus
    assert banco.ferma() == 0, "\n".join(banco.lines)
    assert banco.proc.poll() == 0
    assert porta_libera(http) and porta_libera(modbus)
    with pytest.raises(OSError):
        mb.read_coils("127.0.0.1", modbus, 1, 0, 1, timeout=1)
    # ripartenza sulle stesse porte: nulla e' stato salvato
    nuovo = Banco.__new__(Banco)
    nuovo.http, nuovo.modbus = http, modbus
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    nuovo.proc = subprocess.Popen([sys.executable, "-m", "omni_lab", "--http", f"127.0.0.1:{http}",
                                   "--modbus", f"127.0.0.1:{modbus}"], cwd=ROOT, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    nuovo.lines, nuovo._pronto = [], threading.Event()
    threading.Thread(target=nuovo._leggi, daemon=True).start()
    try:
        assert nuovo._pronto.wait(20), "\n".join(nuovo.lines)
        c = nuovo.banco()
        for unit in (1, 2):
            assert c.stato(unit) == (0, 0, 0, 500, 0)
            assert c.device(unit)["phase"] == "stopped"
    finally:
        assert nuovo.ferma() == 0
    assert porta_libera(http) and porta_libera(modbus)


def test_porta_occupata_esce_con_codice_3_e_non_lascia_porte():
    with socket.socket() as occupata:
        occupata.bind(("127.0.0.1", 0))
        occupata.listen()
        porta = occupata.getsockname()[1]
        http = free_port()
        r = subprocess.run([sys.executable, "-m", "omni_lab", "--http", f"127.0.0.1:{http}", "--modbus", f"127.0.0.1:{porta}"],
                           cwd=ROOT, capture_output=True, text=True, timeout=20)
        assert r.returncode == 3, r.stderr
    assert porta_libera(http)


def test_client_indipendente_non_importa_il_modello():
    testo = (ROOT / "tools" / "lab_client.py").read_text(encoding="utf-8")
    assert "omni_lab" not in testo.replace("Omni", "") .split('"""', 2)[2] and "pymodbus" not in testo.split('"""', 2)[2]
