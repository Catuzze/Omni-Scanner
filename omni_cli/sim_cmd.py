"""Simulatori da riga di comando (7.32): `omni sim bacnet` e `omni sim modbus`.

Restano attivi fino a Ctrl+C (o SIGTERM). Il BACnet vuole sempre --interface: mai ascolto su tutte
le schede, per non finire sulla rete dell'impianto senza volerlo."""
import asyncio
import errno
import os
import signal
import socket
import sys
import threading
import time

from core import bacnet as bn
from core import bacnet_sim as sim
from core.i18n import tr
from omni_cli import output
from omni_cli.bacnet_cmd import MAX_INSTANCE, check_udp_bind
from omni_cli.output import CliError

DEMO_NAME = "Demo"
MAX_DEVICES = 100
STATUS_EVERY_S = 10.0
MODBUS_TABLE = 200                 # indirizzi per tabella, come il server dell'app


class Stopper:
    """Attesa di Ctrl+C / SIGTERM: wait() torna quando arriva il segnale (o scade il tempo)."""

    def __init__(self):
        self.event = threading.Event()
        self._old = {}

    def __enter__(self):
        if threading.current_thread() is threading.main_thread():
            for name in ("SIGINT", "SIGTERM", "SIGBREAK"):      # SIGBREAK: Ctrl+Interr su Windows
                number = getattr(signal, name, None)
                if number is not None:
                    self._old[number] = signal.signal(number, lambda *_: self.event.set())
        return self

    def __exit__(self, *exc):
        for number, handler in self._old.items():
            signal.signal(number, handler)
        return False

    def wait(self, seconds):
        return self.event.wait(seconds)


def _wait_until_stopped(args, status):
    """Tiene vivo il processo; ogni STATUS_EVERY_S scrive la riga di stato. Con --duration esce da solo."""
    stopper = args.stopper
    started = time.monotonic()
    while True:
        left = None
        if args.duration:
            left = args.duration - (time.monotonic() - started)
            if left <= 0:
                return
        if stopper.wait(min(STATUS_EVERY_S, left) if left is not None else STATUS_EVERY_S):
            return
        status()


# ------------------------------------------------------------------ BACnet
def _stoppable(command):
    """Il segnale di stop (Ctrl+C, SIGTERM) vale da subito, anche mentre i dispositivi partono."""
    def run(args):
        with Stopper() as stopper:
            args.stopper = stopper
            return command(args)
    return run


def _profile_names():
    """Nome stampato -> nome interno: i profili del simulatore, il carico COV e la Demo."""
    names = {tr(name): name for name in sim.PROFILES}
    names[tr(sim.COV_LOAD_PROFILE)] = sim.COV_LOAD_PROFILE
    names[DEMO_NAME] = DEMO_NAME
    return names


def _find_profile(text):
    wanted = str(text).strip().lower()
    for shown, internal in _profile_names().items():
        if wanted in (shown.lower(), internal.lower()):
            return internal
    raise CliError(tr("profilo \"{0}\" sconosciuto: vedi l'elenco con --list-profiles").format(text))


def _list_profiles(args):
    rows = []
    for name in sim.PROFILES:
        rows.append({"profile": tr(name), "description": tr("{0} oggetti, modello {1}").format(
            len(sim.PROFILES[name]["objects"]), sim.PROFILES[name].get("model", ""))})
    rows.append({"profile": tr(sim.COV_LOAD_PROFILE),
                 "description": tr("punti che cambiano al ritmo scelto (--cov-rate, --cov-points, --cov-mode)")})
    rows.append({"profile": DEMO_NAME, "description": tr("{0} dispositivi di esempio, uno per porta").format(
        len(sim.DEMO_DEVICES))})
    output.emit(rows, args.format)
    return output.EXIT_OK


def _plan(args, profile):
    """I dispositivi da avviare: [(istanza, nome, profilo)]."""
    if profile == DEMO_NAME:
        return [(instance, sim.sim_text(name), prof) for instance, name, prof, _ in sim.DEMO_DEVICES]
    count = args.count
    if not 1 <= count <= MAX_DEVICES:
        raise CliError(tr("--count: da 1 a {0}").format(MAX_DEVICES))
    if args.instance + count - 1 > MAX_INSTANCE:
        raise CliError(tr("istanza fuori da 0–{0}").format(MAX_INSTANCE))
    out = []
    for n in range(count):
        base = args.name or tr(profile)
        out.append((args.instance + n, base if count == 1 else f"{base} {n + 1}", profile))
    return out


def cmd_sim_bacnet(args):
    if args.list_profiles:
        return _list_profiles(args)
    if not args.interface:
        raise CliError(tr("scrivi --interface (scheda e prefisso, per esempio 192.168.1.10/24): il simulatore non ascolta "
                          "su tutte le schede"))
    try:
        interface = bn.parse_interface(args.interface)
    except ValueError as exc:
        raise CliError(str(exc)) from None
    profile = _find_profile(args.profile)
    cov_load = None
    if profile == sim.COV_LOAD_PROFILE:
        try:
            rate, points, mode = sim.cov_load_settings(args.cov_rate, args.cov_points, args.cov_mode)
        except ValueError as exc:
            raise CliError(str(exc)) from None
        cov_load = (rate, points, mode)
    if not 0 <= args.instance <= MAX_INSTANCE:
        raise CliError(tr("istanza fuori da 0–{0}").format(MAX_INSTANCE))
    plan = _plan(args, profile)
    ip = str(interface.ip)
    port = args.port
    first_device_port = port + (1 if args.bbmd else 0)
    last_port = first_device_port + len(plan) - 1
    if not 1 <= port <= 65535 or last_port > 65535:
        raise CliError(tr("porta UDP fuori da 1–65535"))
    ports = ([port] if args.bbmd else []) + list(range(first_device_port, last_port + 1))
    for p in ports:
        check_udp_bind(ip, p)
    peers = [x.strip() for x in (args.bbmd_peers or "").split(",") if x.strip()]
    if peers and not args.bbmd:
        raise CliError(tr("--bbmd-peers vale solo con --bbmd"))

    started = []
    try:
        try:
            if args.bbmd:
                host = sim.SimulatedDevices(quick=True)
                host.start_bbmd(args.interface, port, args.bbmd_instance, tr("BBMD"), peers)
                started.append(host)
                output.info(tr("BBMD attivo su {0}:{1}").format(ip, port))
            for n, (instance, name, prof) in enumerate(plan):
                device = sim.SimulatedDevices(quick=True)
                device.start_ip(args.interface, first_device_port + n, instance, name, prof, None, cov_load)
                started.append(device)
                output.info(tr("dispositivo {0} «{1}» ({2}) su {3}:{4}").format(
                    instance, name, tr(prof), ip, first_device_port + n))
        except bn.BacnetError as exc:
            raise CliError(exc.message, output.EXIT_USAGE if exc.category == "value" else output.EXIT_DEVICE) from None
        output.info(tr("simulatore in rete: premi Ctrl+C per fermarlo"))

        def status():
            line = tr("in rete: {0} dispositivi").format(len(plan))
            if cov_load is not None:
                try:
                    info = started[-1].cov_status() or {}
                    line += tr(" · COV: {0} cambi, {1} notifiche, {2} iscrizioni").format(
                        info.get("changes", 0), info.get("sent", 0), info.get("subscriptions", 0))
                except bn.BacnetError:
                    pass
            output.info(line)

        _wait_until_stopped(args, status)
    finally:
        for device in started:
            try:
                device.stop()
            except Exception:     # noqa: BLE001 - li fermiamo tutti
                pass
    output.info(tr("simulatore fermato"))
    return output.EXIT_OK


# ------------------------------------------------------------------ Modbus
def _parse_slaves(text):
    slaves = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            number = int(part)
        except ValueError:
            raise CliError(tr("slave \"{0}\" non valido: scrivi numeri da 1 a 247 separati da virgola").format(part)) from None
        if not 1 <= number <= 247:
            raise CliError(tr("ID slave {0} non valido (ammessi 1-247)").format(number))
        if number in slaves:
            raise CliError(tr("lo slave {0} è scritto due volte").format(number))
        slaves.append(number)
    if not slaves:
        raise CliError(tr("scrivi almeno uno slave (per esempio --slaves 1,2)"))
    return slaves


def check_tcp_bind(ip, port):
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((ip, int(port)))
    except PermissionError as exc:
        raise CliError(tr("porta TCP {0}: permesso negato ({1}). Sotto la 1024 serve root: usa una porta più alta con --port")
                       .format(port, exc.strerror or exc), output.EXIT_PERMISSION) from None
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            raise CliError(tr("la porta TCP {0} su {1} è già usata da un altro programma: usa --port").format(port, ip),
                           output.EXIT_DEVICE) from None
        raise CliError(tr("porta TCP {0} su {1} non utilizzabile: {2}").format(port, ip, exc.strerror or exc),
                       output.EXIT_DEVICE) from None
    finally:
        probe.close()


def _modbus_values():
    """Dati di partenza riconoscibili: holding[i] = i, input[i] = 1000 + i, coil e discrete alternati."""
    return {"holding": list(range(MODBUS_TABLE)), "input": [1000 + i for i in range(MODBUS_TABLE)],
            "coil": [i % 2 == 1 for i in range(MODBUS_TABLE)], "discrete": [i % 2 == 0 for i in range(MODBUS_TABLE)]}


class _MultiSlaveServer:
    """Server Modbus TCP con piu' slave (il server dell'app ne ha uno solo): un SimDevice per ID."""

    def __init__(self, slaves, host, port):
        self.slaves, self.host, self.port = slaves, host, port
        self.loop = None
        self.thread = None
        self.server = None
        self.error = None

    def start(self):
        from pymodbus.server import ModbusTcpServer
        from pymodbus.simulator import DataType, SimData, SimDevice
        ready = threading.Event()
        values = _modbus_values()

        def device(slave):
            first = 0
            blocks = (
                [SimData(first, values=values["coil"], datatype=DataType.BITS)],
                [SimData(first, values=values["discrete"], datatype=DataType.BITS)],
                [SimData(first, values=values["holding"], datatype=DataType.REGISTERS)],
                [SimData(first, values=values["input"], datatype=DataType.REGISTERS)],
            )
            return SimDevice(slave, simdata=blocks)

        def run():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)

            async def main():
                try:
                    self.server = ModbusTcpServer([device(s) for s in self.slaves], address=(self.host, self.port))
                    if not await self.server.listen():
                        self.error = tr("Impossibile avviare il server tcp: bind/apertura della porta fallita")
                        return
                except Exception as exc:     # noqa: BLE001
                    self.error = tr("Impossibile creare il server {0}: {1}: {2}").format("tcp", type(exc).__name__, exc)
                    return
                finally:
                    ready.set()
                try:
                    await self.server.serving
                except Exception:             # noqa: BLE001 - chiuso da stop()
                    pass

            try:
                self.loop.run_until_complete(main())
            finally:
                self.loop.close()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        if not ready.wait(5):
            raise CliError(tr("Timeout in attesa dell'avvio del server {0}").format("tcp"), output.EXIT_DEVICE)
        if self.error:
            raise CliError(self.error, output.EXIT_DEVICE)

    def stop(self):
        if self.server is not None and self.loop is not None and self.thread.is_alive():
            try:
                asyncio.run_coroutine_threadsafe(self.server.shutdown(), self.loop).result(timeout=5)
            except Exception:                 # noqa: BLE001
                pass
        if self.thread is not None:
            self.thread.join(timeout=3)


def cmd_sim_modbus(args):
    slaves = _parse_slaves(args.slaves)
    if not 1 <= args.port <= 65535:
        raise CliError(tr("porta TCP fuori da 1–65535"))
    try:
        socket.inet_aton(args.interface)
    except OSError:
        raise CliError(tr("indirizzo \"{0}\" non valido: scrivi per esempio 127.0.0.1").format(args.interface)) from None
    check_tcp_bind(args.interface, args.port)
    if len(slaves) == 1:
        from core.modbus import ModbusServerEngine, ModbusServerError
        engine = ModbusServerEngine(device_id=slaves[0])
        try:
            engine.start_tcp(args.interface, args.port)
            values = _modbus_values()
            engine.write_holding(0, values["holding"])
            engine.write_input(0, values["input"])
            engine.write_coils(0, values["coil"])
            engine.write_discrete(0, values["discrete"])
        except ModbusServerError as exc:
            engine.shutdown()
            raise CliError(exc.message, output.EXIT_DEVICE) from None
        stop = engine.shutdown
    else:
        server = _MultiSlaveServer(slaves, args.interface, args.port)
        server.start()
        stop = server.stop
    try:
        output.info(tr("server Modbus TCP su {0}:{1}, slave {2}: premi Ctrl+C per fermarlo").format(
            args.interface, args.port, ",".join(str(s) for s in slaves)))
        _wait_until_stopped(args, lambda: output.info(tr("in rete: slave {0}").format(",".join(str(s) for s in slaves))))
    finally:
        try:
            stop()
        except Exception:     # noqa: BLE001
            pass
    output.info(tr("simulatore fermato"))
    return output.EXIT_OK


# ------------------------------------------------------------------ registrazione
def register(sub, common):
    group = sub.add_parser("sim", parents=[common], help=tr("simulatori: BACnet/IP e server Modbus TCP"))
    cmds = group.add_subparsers(dest="sim_command", metavar=tr("comando"))

    p = cmds.add_parser("bacnet", parents=[common], help=tr("dispositivi BACnet/IP simulati, fino a Ctrl+C"))
    p.add_argument("--interface", metavar="IP/MASCHERA",
                   help=tr("scheda di rete (obbligatoria), per esempio 192.168.1.10/24"))
    p.add_argument("--port", type=int, default=bn.BACNET_PORT,
                   help=tr("porta UDP del primo dispositivo; gli altri usano le porte successive"))
    p.add_argument("--profile", default="Regolatore ambiente", metavar="NOME",
                   help=tr("profilo (vedi --list-profiles); Demo avvia i dispositivi di esempio"))
    p.add_argument("--list-profiles", action="store_true", help=tr("elenca i profili e termina"))
    p.add_argument("--instance", type=int, default=1001, metavar="N", help=tr("istanza del primo dispositivo"))
    p.add_argument("--name", help=tr("nome del dispositivo"))
    p.add_argument("--count", type=int, default=1, metavar="N", help=tr("quanti dispositivi (uno per porta)"))
    p.add_argument("--cov-rate", default=sim.COV_LOAD_RATE, metavar="N", help=tr("carico COV: cambi al secondo per dispositivo"))
    p.add_argument("--cov-points", default=sim.COV_LOAD_POINTS, metavar="N", help=tr("carico COV: punti per dispositivo"))
    p.add_argument("--cov-mode", default="steady", choices=sorted(sim.COV_LOAD_MODES),
                   help=tr("carico COV: steady (costante) o burst (a raffica)"))
    p.add_argument("--bbmd", action="store_true",
                   help=tr("avvia anche un BBMD sulla porta --port (i dispositivi passano alle porte successive)"))
    p.add_argument("--bbmd-instance", type=int, default=9000, metavar="N", help=tr("istanza del BBMD"))
    p.add_argument("--bbmd-peers", metavar="IP:PORTA,...", help=tr("gli altri BBMD della tabella di distribuzione"))
    p.add_argument("--duration", type=float, metavar="SECONDI", help=tr("si ferma da solo dopo questo tempo"))
    p.set_defaults(func=_stoppable(cmd_sim_bacnet))

    p = cmds.add_parser("modbus", parents=[common], help=tr("server Modbus TCP simulato, fino a Ctrl+C"))
    p.add_argument("--interface", default="127.0.0.1", metavar="IP", help=tr("indirizzo su cui ascoltare"))
    p.add_argument("--port", type=int, default=5020, help=tr("porta TCP (5020 se non scrivi niente)"))
    p.add_argument("--slaves", default="1", metavar="1,2", help=tr("ID degli slave, separati da virgola"))
    p.add_argument("--duration", type=float, metavar="SECONDI", help=tr("si ferma da solo dopo questo tempo"))
    p.set_defaults(func=_stoppable(cmd_sim_modbus))

    group.set_defaults(func=lambda args: (group.print_help(sys.stderr), output.EXIT_USAGE)[1])
