"""Avvio del banco: python -m omni_lab [--bench FILE] [--http HOST:PORT] [--modbus HOST:PORT].

Un processo solo: modello in memoria, server Modbus TCP, pannello web e un ticker che fa scadere i
ritardi anche quando nessuno legge. SIGINT/SIGTERM chiudono tutto e liberano le porte."""
import argparse
import signal
import sys
import threading

from omni_lab import profile as prof
from omni_lab.clock import MonotonicClock
from omni_lab.model import Bench
from omni_lab.modbus_tcp import ModbusStartError, ModbusTcpAdapter

TICK_S = 0.05


def _host_port(text, what):
    host, sep, port = str(text).rpartition(":")
    try:
        number = int(port)
    except ValueError:
        number = -1
    if not sep or not host or not 0 <= number <= 65535:
        raise SystemExit(f"--{what}: scrivi HOST:PORTA, per esempio 127.0.0.1:{'8080' if what == 'http' else '5020'}")
    return host.strip("[]"), number


def _log(text):
    print(f"[omni-lab] {text}", file=sys.stderr, flush=True)


def build(bench_path=None, clock=None):
    """Banco pronto da avviare (lo usano anche le prove)."""
    profiles = prof.load_profiles()
    config = prof.load_bench(bench_path or prof.FILE_BENCH, profiles)
    return Bench(config, profiles, clock or MonotonicClock())


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m omni_lab",
                                     description="Omni-Scanner Lab: dispositivi virtuali per il collaudo (SIMULAZIONE)")
    parser.add_argument("--bench", metavar="FILE", help="banco JSON (omni-lab/bench@1); di serie le due pompe")
    parser.add_argument("--http", default="127.0.0.1:8080", metavar="HOST:PORTA", help="pannello web")
    parser.add_argument("--modbus", default=None, metavar="HOST:PORTA",
                        help="server Modbus TCP (se manca: quello scritto nel banco, poi 127.0.0.1:5020)")
    args = parser.parse_args(argv)

    try:
        bench = build(args.bench)
    except (OSError, ValueError) as exc:
        _log(f"banco non valido: {exc}")
        return 2
    snap = bench.snapshot()["bench"]["modbus"]
    mb_host, mb_port = _host_port(args.modbus or f"{snap['host']}:{snap['port']}", "modbus")
    http_host, http_port = _host_port(args.http, "http")

    from omni_lab.web import PanelServer
    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM"):
        number = getattr(signal, name, None)
        if number is not None:
            signal.signal(number, lambda *_: stop.set())

    modbus = ModbusTcpAdapter(bench, mb_host, mb_port)
    panel = PanelServer(bench, http_host, http_port)
    try:
        try:
            modbus.start()
        except ModbusStartError as exc:
            _log(f"Modbus TCP non avviato: {exc}")
            return 3
        try:
            panel.start()
        except OSError as exc:
            _log(f"pannello non avviato su {http_host}:{http_port}: {exc}")
            return 3
        units = ", ".join(str(u) for u in bench.unit_ids())
        _log(f"SIMULAZIONE attiva: Modbus TCP su {mb_host}:{modbus.port} (ID {units}), "
             f"pannello su http://{http_host}:{panel.port}")
        while not stop.wait(TICK_S):
            bench.tick()
    finally:
        panel.stop()
        modbus.stop()
        _log("banco fermato")
    return 0


if __name__ == "__main__":
    sys.exit(main())
