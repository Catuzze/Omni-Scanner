"""Comandi BACnet/IP da riga di comando (7.32): who-is, objects, read, write.

Usa solo core/ (BacnetEngine): niente Qt. Il dispositivo si indica con la sua istanza; si trova con
un Who-Is, oppure con --address (Who-Is diretto o indirizzo noto, senza broadcast)."""
import errno
import os
import socket
import sys

from core import bacnet as bn
from core.i18n import tr
from omni_cli import output
from omni_cli.output import CliError

MAX_INSTANCE = 4194302
WRITE_PRIORITY = 8


def _fail(exc):
    """Un errore BACnet diventa un CliError: valore sbagliato = uso (2), il resto = dispositivo (1)."""
    code = output.EXIT_USAGE if exc.category == "value" else output.EXIT_DEVICE
    return CliError(exc.message, code)


def check_udp_bind(ip, port):
    """Prova ad aprire la porta UDP: un permesso mancante (porta sotto 1024 senza root su Linux) e
    una porta gia' usata si dicono chiari, con il codice giusto. CliError se non si puo'."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.bind((ip, int(port)))
    except PermissionError as exc:
        raise CliError(tr("porta UDP {0}: permesso negato ({1}). Sotto la 1024 serve root: usa una porta più alta con --port")
                       .format(port, exc.strerror or exc), output.EXIT_PERMISSION) from None
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            raise CliError(tr("la porta UDP {0} su {1} è già usata da un altro programma: chiudilo oppure usa --port")
                           .format(port, ip), output.EXIT_DEVICE) from None
        raise CliError(tr("porta UDP {0} su {1} non utilizzabile: {2}").format(port, ip, exc.strerror or exc),
                       output.EXIT_DEVICE) from None
    finally:
        probe.close()


def _instance(text):
    try:
        number = int(str(text).strip())
    except ValueError:
        raise CliError(tr("dispositivo \"{0}\": scrivi il numero di istanza, per esempio 1001").format(text)) from None
    if not 0 <= number <= MAX_INSTANCE:
        raise CliError(tr("istanza fuori da 0–{0}").format(MAX_INSTANCE))
    return number


def _object(text):
    try:
        return bn.parse_object(text)
    except ValueError as exc:
        raise CliError(str(exc)) from None


def _add_network(parser):
    parser.add_argument("--interface", required=True, metavar="IP/MASCHERA",
                        help=tr("scheda di rete da usare, per esempio 192.168.1.10/24"))
    parser.add_argument("--port", type=int, default=bn.BACNET_PORT, help=tr("porta UDP del client (47808 se non scrivi niente)"))
    parser.add_argument("--bbmd", metavar="IP:PORTA",
                        help=tr("entra come Foreign Device nel BBMD indicato (per arrivare a dispositivi su un'altra sottorete)"))
    parser.add_argument("--share-port", action="store_true",
                        help=tr("apre la porta BACnet in condivisione con gli altri programmi e parla da una porta sua"))
    parser.add_argument("--timeout", type=float, default=bn.DEFAULT_TIMEOUT_S, metavar="SECONDI",
                        help=tr("attesa di ogni risposta del dispositivo"))
    parser.add_argument("--wait", type=float, default=bn.WHO_IS_WAIT_S, metavar="SECONDI",
                        help=tr("quanto attendere le risposte al Who-Is"))


def _add_device(parser):
    parser.add_argument("device", metavar="DEVICE", help=tr("istanza del dispositivo (per esempio 1001)"))
    parser.add_argument("--address", metavar="IP[:PORTA]",
                        help=tr("indirizzo del dispositivo, se lo conosci: niente Who-Is in broadcast"))


class _Session:
    """Il client BACnet aperto per la durata di un comando."""

    def __init__(self, args):
        self.args = args
        self.engine = bn.BacnetEngine()

    def __enter__(self):
        args = self.args
        if not 0.2 <= args.timeout <= 30:
            raise CliError(tr("timeout: da 0.2 a 30 secondi"))
        if not 0.5 <= args.wait <= 60:
            raise CliError(tr("attesa: da 0.5 a 60 secondi"))
        try:
            interface = bn.parse_interface(args.interface)
        except ValueError as exc:
            raise CliError(str(exc)) from None
        if not 1 <= args.port <= 65535:
            raise CliError(tr("porta UDP fuori da 1–65535"))
        if not args.share_port:
            check_udp_bind(str(interface.ip), args.port)
        try:
            self.engine.start_ip(args.interface, args.port, bbmd=args.bbmd, timeout_s=args.timeout,
                                 share_port=args.share_port)
        except bn.BacnetError as exc:
            raise _fail(exc) from None
        if args.bbmd:
            status = self.engine.foreign_registration(4.0)
            if status:      # -1 nessuna risposta, altro = rifiutata
                output.info(tr("avviso: il BBMD {0} non ha accettato l'iscrizione come Foreign Device: i broadcast "
                               "potrebbero non arrivare").format(args.bbmd))
        return self.engine

    def __exit__(self, *exc):
        try:
            self.engine.stop()
        except Exception:     # noqa: BLE001 - la chiusura non deve nascondere l'esito
            pass
        return False


def _known(engine, args, instance):
    """Fa conoscere il dispositivo al client: indirizzo dato, oppure Who-Is sulla sua istanza."""
    try:
        if args.address:
            engine.add_device(instance, args.address)
            return
        found = engine.who_is(low=instance, high=instance, wait_s=args.wait)
    except bn.BacnetError as exc:
        raise _fail(exc) from None
    except ValueError as exc:
        raise CliError(str(exc)) from None
    if not any(d["instance"] == instance for d in found):
        raise CliError(tr("il dispositivo {0} non ha risposto al Who-Is: controlla scheda e rete, oppure usa --address")
                       .format(instance), output.EXIT_DEVICE)


# ------------------------------------------------------------------ whois
def cmd_whois(args):
    low = high = None
    if args.low is not None or args.high is not None:
        low = args.low if args.low is not None else 0
        high = args.high if args.high is not None else MAX_INSTANCE
        if not (0 <= low <= high <= MAX_INSTANCE):
            raise CliError(tr("intervallo di istanze non valido: da 0 a {0}, con --low non oltre --high").format(MAX_INSTANCE))
    rows = []
    with _Session(args) as engine:
        try:
            found = engine.who_is(low, high, args.address, wait_s=args.wait)
        except bn.BacnetError as exc:
            raise _fail(exc) from None
        except ValueError as exc:
            raise CliError(str(exc)) from None
        for item in found:
            row = {"instance": item["instance"], "address": item["address"], "vendorId": item["vendorId"]}
            if args.details:
                try:
                    details = engine.device_details(item["instance"])
                except bn.BacnetError:
                    details = {}
                row["name"] = details.get("object-name", "")
                row["vendor"] = details.get("vendor-name", "")
                row["model"] = details.get("model-name", "")
            rows.append(row)
    if not rows:
        output.info(tr("nessun dispositivo ha risposto"))
        return output.EXIT_DEVICE if args.address else output.EXIT_OK
    output.emit(rows, args.format)
    return output.EXIT_OK


# ------------------------------------------------------------------ objects
def cmd_objects(args):
    instance = _instance(args.device)
    rows = []
    with _Session(args) as engine:
        _known(engine, args, instance)
        try:
            oids = engine.object_list(instance)
            summary = {}
            if args.details:
                summary = {bn.object_text(r["oid"]): r["values"] for r in engine.objects_summary(instance, oids)}
        except bn.BacnetError as exc:
            raise _fail(exc) from None
        for oid in oids:
            row = {"object": bn.object_text(oid), "type": str(oid[0]), "instance": int(oid[1])}
            if args.details:
                values = summary.get(bn.object_text(oid), {})
                row["name"] = bn.format_full(values["object-name"]) if values.get("object-name") is not None else ""
                row["value"] = bn.format_full(values["present-value"]) if values.get("present-value") is not None else ""
            rows.append(row)
    output.emit(rows, args.format)
    return output.EXIT_OK


# ------------------------------------------------------------------ read
def cmd_read(args):
    instance = _instance(args.device)
    oid = _object(args.object)
    with _Session(args) as engine:
        _known(engine, args, instance)
        try:
            if args.all:
                pairs = engine.read_all(instance, oid)
                rows = [{"object": bn.object_text(oid), "property": name,
                         "value": value.message if isinstance(value, bn.PropertyError) else bn.format_full(value)}
                        for name, value in pairs]
            else:
                value = engine.read(instance, oid, args.property)
                rows = [{"object": bn.object_text(oid), "property": args.property, "value": bn.format_full(value)}]
        except bn.BacnetError as exc:
            raise _fail(exc) from None
    output.emit(rows, args.format)
    return output.EXIT_OK


# ------------------------------------------------------------------ write
def cmd_write(args):
    instance = _instance(args.device)
    oid = _object(args.object)
    prop = args.property
    priority = args.priority
    if priority is None and prop == "present-value":
        priority = WRITE_PRIORITY
    if priority is not None and not 1 <= priority <= 16:
        raise CliError(tr("priorità fuori da 1–16"))
    if args.null:
        if args.value is not None:
            raise CliError(tr("con --null non scrivere anche un valore"))
        if priority is None:
            raise CliError(tr("per rilasciare serve una priorità (--priority 1–16)"))
        text = "null"
    else:
        if args.value is None:
            raise CliError(tr("manca il valore (oppure usa --null per rilasciare)"))
        text = args.value
    what = tr("rilascio") if args.null else text
    prompt = tr("Scrivo «{0}» su {1} {2} del dispositivo {3}{4}?").format(
        what, bn.object_text(oid), prop, instance,
        tr(" (priorità {0})").format(priority) if priority is not None else "")
    if not output.confirm(prompt, args.yes):
        output.info(tr("scrittura annullata"))
        return output.EXIT_USAGE
    with _Session(args) as engine:
        _known(engine, args, instance)
        try:
            engine.write(instance, oid, prop, text, priority=priority)
        except bn.BacnetError as exc:
            raise _fail(exc) from None
        row = {"object": bn.object_text(oid), "property": prop, "written": what,
               "priority": priority if priority is not None else ""}
        try:        # rilettura per conferma, se il dispositivo risponde
            row["now"] = bn.format_full(engine.read(instance, oid, prop))
        except bn.BacnetError:
            row["now"] = ""
    output.info(tr("scritto"))
    output.emit([row], args.format)
    return output.EXIT_OK


# ------------------------------------------------------------------ registrazione
def register(sub, common):
    group = sub.add_parser("bacnet", parents=[common], help=tr("client BACnet/IP: Who-Is, oggetti, letture, scritture"),
                           description=tr("Client BACnet/IP. Ogni comando vuole --interface (scheda e prefisso)."))
    cmds = group.add_subparsers(dest="bacnet_command", metavar=tr("comando"))

    p = cmds.add_parser("whois", parents=[common], help=tr("cerca i dispositivi (Who-Is)"))
    _add_network(p)
    p.add_argument("--low", type=int, metavar="N", help=tr("prima istanza dell'intervallo"))
    p.add_argument("--high", type=int, metavar="N", help=tr("ultima istanza dell'intervallo"))
    p.add_argument("--address", metavar="IP[:PORTA]", help=tr("Who-Is diretto a un indirizzo, senza broadcast"))
    p.add_argument("--details", action="store_true", help=tr("legge anche nome, produttore e modello (più lento)"))
    p.set_defaults(func=cmd_whois)

    p = cmds.add_parser("objects", parents=[common], help=tr("elenco degli oggetti di un dispositivo"))
    _add_network(p)
    _add_device(p)
    p.add_argument("--details", action="store_true", help=tr("legge anche nome e valore di ogni oggetto"))
    p.set_defaults(func=cmd_objects)

    p = cmds.add_parser("read", parents=[common], help=tr("legge una proprietà (o tutte) di un oggetto"))
    _add_network(p)
    _add_device(p)
    p.add_argument("object", metavar="OGGETTO", help=tr("per esempio analog-value,3 oppure av:3"))
    p.add_argument("property", nargs="?", default="present-value", metavar="PROPRIETA",
                   help=tr("proprietà da leggere (present-value se non scrivi niente)"))
    p.add_argument("--all", action="store_true", help=tr("legge tutte le proprietà dell'oggetto"))
    p.set_defaults(func=cmd_read)

    p = cmds.add_parser("write", parents=[common], help=tr("scrive una proprietà (chiede conferma)"))
    _add_network(p)
    _add_device(p)
    p.add_argument("object", metavar="OGGETTO", help=tr("per esempio analog-value,3 oppure av:3"))
    p.add_argument("value", nargs="?", metavar="VALORE", help=tr("valore da inviare"))
    p.add_argument("--property", default="present-value", help=tr("proprietà su cui scrivere"))
    p.add_argument("--priority", type=int, metavar="1-16",
                   help=tr("priorità della scrittura (8 per present-value se non la scrivi)"))
    p.add_argument("--null", action="store_true", help=tr("rilascia la priorità (scrive Null)"))
    p.add_argument("--yes", "-y", action="store_true", help=tr("non chiede conferma"))
    p.set_defaults(func=cmd_write)

    group.set_defaults(func=lambda args: (group.print_help(sys.stderr), output.EXIT_USAGE)[1])

