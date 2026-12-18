"""`omni modbus read` e `omni modbus write`: client Modbus TCP/RTU. Solo core/, niente Qt."""
import io
import os
import sys
import time

from core import decoding as dec
from core.i18n import tr
from core.modbus import ModbusEngine, ModbusError
from omni_cli import output

TABLES = {
    "coils": "Coils",
    "discrete": "Discrete Inputs",
    "input": "Input Registers",
    "holding": "Holding Registers",
}

# tipo scelto dal tecnico -> (tipo di core.decoding, registri per valore)
TYPES = {
    "uint16": ("Raw", 1), "int16": ("INT16", 1),
    "uint32": ("UINT32", 2), "int32": ("INT32", 2), "float32": ("FLOAT32", 2),
    "uint64": ("UINT64", 4), "int64": ("INT64", 4), "float64": ("FLOAT64", 4),
    "ascii": ("ASCII", 0),
}
NOTATIONS = {"0": dec.ADDR_STYLE_RAW, "1": dec.ADDR_STYLE_ONE, "plc": dec.ADDR_STYLE_PLC}


def _add_link_args(p):
    g = p.add_argument_group(tr("collegamento"))
    g.add_argument("--host", help=tr("indirizzo IP del dispositivo (Modbus TCP)"))
    g.add_argument("--port", type=int, default=502, help=tr("porta TCP (di partenza 502)"))
    g.add_argument("--serial", help=tr("porta seriale (Modbus RTU), per esempio COM3 o /dev/ttyUSB0"))
    g.add_argument("--baud", type=int, default=9600, help=tr("velocita' della seriale"))
    g.add_argument("--parity", choices=("N", "E", "O"), default="N", help=tr("parita' della seriale"))
    g.add_argument("--stopbits", type=int, choices=(1, 2), default=1, help=tr("bit di stop"))
    g.add_argument("--bytesize", type=int, choices=(7, 8), default=8, help=tr("bit per carattere"))
    g.add_argument("--timeout", type=float, default=1.0, help=tr("secondi di attesa della risposta"))
    p.add_argument("--slave", type=int, default=1, help=tr("indirizzo dello slave (di partenza 1)"))


def _add_data_args(p, tables):
    p.add_argument("--table", choices=tables, default="holding", help=tr("tabella Modbus"))
    p.add_argument("--address", required=True,
                   help=tr("indirizzo di partenza (da 0, o come dice --notation)"))
    p.add_argument("--notation", choices=tuple(NOTATIONS), default="0",
                   help=tr("0 = da zero (di partenza), 1 = da uno, plc = 40001"))
    p.add_argument("--type", dest="vtype", choices=tuple(TYPES), default="uint16",
                   help=tr("come leggere i registri (di partenza uint16)"))
    p.add_argument("--order", choices=dec.BYTE_ORDERS, default="ABCD",
                   help=tr("ordine di byte e parole dei valori a 32 e 64 bit"))


def _parse_address(args, regtype):
    try:
        return dec.parse_address(args.address, regtype, NOTATIONS[args.notation])
    except ValueError as exc:
        raise output.CliError(str(exc))


def _check_link_args(args):
    if bool(args.host) == bool(args.serial):
        raise output.CliError(tr("scegli il collegamento: --host IP (TCP) oppure --serial PORTA (RTU)"))
    if not 0 < args.timeout <= 60:
        raise output.CliError(tr("il timeout va da 0.1 a 60 secondi"))
    if args.host and not 1 <= args.port <= 65535:
        raise output.CliError(tr("la porta TCP va da 1 a 65535"))
    low, high = (1, 247) if args.serial else (0, 255)
    if not low <= args.slave <= high:
        raise output.CliError(tr("ID slave {0} non valido (ammessi {1}-{2})").format(args.slave, low, high))


def _dialout_hint():
    return tr(" - aggiungi il tuo utente al gruppo dialout (sudo usermod -aG dialout $USER) e riaccedi") \
        if sys.platform.startswith("linux") else ""


def connect(args):
    """Apre il collegamento o dice perche' no. Ritorna il motore connesso."""
    _check_link_args(args)
    engine = ModbusEngine()
    if args.host:
        ok = engine.connect_tcp(args.host, args.port, args.timeout)
    else:
        if os.path.exists(args.serial) and not os.access(args.serial, os.R_OK | os.W_OK):
            raise output.CliError(
                tr("nessun permesso sulla porta {0}").format(args.serial) + _dialout_hint(),
                output.EXIT_PERMISSION)
        ok = engine.connect_rtu(args.serial, args.baud, args.parity, args.stopbits,
                                args.bytesize, args.timeout)
    if not ok:
        message = engine.last_error or tr("collegamento non riuscito")
        if "ermission" in message or "ermesso" in message:
            raise output.CliError(message + _dialout_hint(), output.EXIT_PERMISSION)
        raise output.CliError(message, output.EXIT_DEVICE)
    return engine


def _device_error(exc):
    """Un errore del motore Modbus -> CliError con il codice giusto."""
    if exc.category == "value":
        return output.CliError(str(exc), output.EXIT_USAGE)
    if exc.category == "timeout":
        return output.CliError(str(exc), output.EXIT_DEVICE)
    return output.CliError(str(exc), output.EXIT_DEVICE)


def _signed16(value):
    return value - 0x10000 if value > 0x7FFF else value


def _rows(regtype, vtype, order, start, data):
    """Righe indirizzo / grezzo / valore pieno (mai arrotondato) / stato da quanto letto.
    "status" c'e' sempre: "ok", oppure NaN, +Inf, -Inf (allora in JSON "value" e' null)."""
    rows = _rows_values(regtype, vtype, order, start, data)
    for row in rows:
        row["status"] = output.non_finite_name(row["value"]) or "ok"
    return rows


def _rows_values(regtype, vtype, order, start, data):
    if regtype in dec.BIT_TYPES:
        return [{"address": start + i, "raw": int(bool(b)), "value": int(bool(b))}
                for i, b in enumerate(data)]
    kind, n = TYPES[vtype]
    if kind == "Raw":
        return [{"address": start + i, "raw": v, "value": v} for i, v in enumerate(data)]
    if kind == "INT16":
        return [{"address": start + i, "raw": v, "value": _signed16(v)} for i, v in enumerate(data)]
    if kind == "ASCII":
        return [{"address": start, "raw": " ".join(f"0x{v:04X}" for v in data),
                 "value": dec.decode("ASCII", data)}]
    rows = []
    for i in range(0, len(data) - n + 1, n):
        chunk = data[i:i + n]
        value = dec.decode(kind, chunk, order)
        rows.append({"address": start + i, "raw": " ".join(f"0x{v:04X}" for v in chunk),
                     "value": value})
    return rows


def read_once(engine, args, regtype, start, count):
    kind, n = TYPES[args.vtype]
    if regtype in dec.BIT_TYPES:
        total = count
    elif kind == "ASCII":
        total = count  # per ascii --count e' il numero di registri
    else:
        total = count * n
    if total > dec.read_limit(regtype):
        raise output.CliError(tr("quantita' {0} non valida (ammessa 1-{1})").format(
            total, dec.read_limit(regtype)))
    try:
        data = engine.read_table(regtype, args.slave, start, total)
    except ModbusError as exc:
        raise _device_error(exc)
    return _rows(regtype, args.vtype, args.order, start, data)


def run_read(args):
    regtype = TABLES[args.table]
    if args.count < 1:
        raise output.CliError(tr("--count vuole un numero da 1 in su"))
    if args.watch is not None and args.watch <= 0:
        raise output.CliError(tr("--watch vuole un numero di secondi maggiore di zero"))
    start = _parse_address(args, regtype)
    engine = connect(args)
    try:
        if args.watch is None:
            output.emit(read_once(engine, args, regtype, start, args.count), args.format,
                        columns=("address", "raw", "value", "status"))
            return output.EXIT_OK
        return _watch(engine, args, regtype, start)
    finally:
        engine.disconnect()


def _watch(engine, args, regtype, start):
    """Ripete la lettura fino a Ctrl+C. JSON: una riga per lettura (NDJSON)."""
    first = True
    failed = False
    try:
        while True:
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
            try:
                rows = read_once(engine, args, regtype, start, args.count)
                failed = False
            except output.CliError as exc:
                if exc.code == output.EXIT_USAGE:
                    raise
                output.info(tr("errore: {0}").format(exc))
                failed = True
                rows = None
            if rows is not None:
                if args.format == "json":
                    sys.stdout.write(output.dumps_json({"time": stamp, "values": rows}) + "\n")
                    sys.stdout.flush()
                elif args.format == "csv":
                    buf = io.StringIO()
                    output.emit([dict(time=stamp, **r) for r in rows], "csv",
                                ("time", "address", "raw", "value", "status"), stream=buf)
                    lines = buf.getvalue().splitlines()
                    sys.stdout.write("\n".join(lines if first else lines[1:]) + "\n")
                    sys.stdout.flush()
                else:
                    output.info(stamp)
                    output.emit(rows, "table", columns=("address", "raw", "value", "status"))
                first = False
            time.sleep(args.watch)
    except KeyboardInterrupt:
        output.info(tr("interrotto"))
    return output.EXIT_DEVICE if failed else output.EXIT_OK


# intervallo ammesso dai tipi a 16 bit scelti con --type (i 32 e 64 bit li controlla core/decoding)
_RANGES16 = {"Raw": (0, 0xFFFF), "INT16": (-0x8000, 0x7FFF)}


def _encode_16(kind, text):
    """Un valore a 16 bit con il suo intervallo: uint16 0..65535, int16 -32768..32767.
    Decimale, 0x esadecimale e 0b binario valgono per quello che scrivi: 0xFFFF come int16 e' fuori
    intervallo (65535), non diventa -1. Nessuna conversione in silenzio."""
    low, high = _RANGES16[kind]
    name = "uint16" if kind == "Raw" else "int16"
    number = dec._parse_int(str(text).strip(), name)
    if not low <= number <= high:
        raise ValueError(tr("{0}: valori ammessi {1}..{2}").format(name, low, high))
    return [number & 0xFFFF]


def _encode(args, regtype):
    """Valori scritti dal tecnico -> lista di valori da mandare (registri o coil).
    Se un valore e' sbagliato l'errore esce qui, prima di conferma e collegamento: non si scrive niente."""
    kind, n = TYPES[args.vtype]
    values = []
    for text in args.value:
        try:
            if regtype == "Coils":
                values += dec.encode_for_write("Raw", text, args.order, regtype)
            elif kind in _RANGES16:
                values += _encode_16(kind, text)
            else:
                values += dec.encode_for_write(kind, text, args.order, regtype)
        except ValueError as exc:
            raise output.CliError(str(exc))
    return values


def run_write(args):
    regtype = TABLES[args.table]
    start = _parse_address(args, regtype)
    values = _encode(args, regtype)
    if not values or len(values) > (dec.MAX_WRITE_REGISTERS if regtype != "Coils" else 1968):
        raise output.CliError(tr("quantita' {0} non valida (ammessa 1-{1})").format(
            len(values), dec.MAX_WRITE_REGISTERS if regtype != "Coils" else 1968))
    if start + len(values) > 65536:
        raise output.CliError(tr("gli indirizzi superano l'ultimo possibile (65535)"))
    _check_link_args(args)
    where = args.host or args.serial
    prompt = tr("Scrivere {0} in {1} da {2} (slave {3}, {4})?").format(
        " ".join(args.value), args.table, start, args.slave, where)
    if not output.confirm(prompt, args.yes):
        raise output.CliError(tr("scrittura annullata"), output.EXIT_USAGE)
    engine = connect(args)
    try:
        try:
            if regtype == "Coils":
                if len(values) == 1:
                    engine.write_coil(args.slave, start, bool(values[0]))
                else:
                    engine.write_coils(args.slave, start, [bool(v) for v in values])
            elif len(values) == 1:
                engine.write_register(args.slave, start, values[0])
            else:
                engine.write_registers(args.slave, start, values)
        except ModbusError as exc:
            raise _device_error(exc)
    finally:
        engine.disconnect()
    rows = [{"address": start + i, "written": v, "result": tr("scritto")}
            for i, v in enumerate(values)]
    output.emit(rows, args.format, columns=("address", "written", "result"))
    output.info(tr("scritti {0} valori in {1} dall'indirizzo {2}").format(len(values), args.table, start))
    return output.EXIT_OK


def register(sub, common):
    group = sub.add_parser("modbus", parents=[common], help=tr("leggi e scrivi registri Modbus"),
                           description=tr("Client Modbus TCP e RTU."))
    inner = group.add_subparsers(dest="modbus_command", metavar=tr("azione"))
    group.set_defaults(func=lambda a: (group.print_help(sys.stderr), output.EXIT_USAGE)[1])

    r = inner.add_parser("read", parents=[common], help=tr("leggi registri o bit"))
    _add_link_args(r)
    _add_data_args(r, tuple(TABLES))
    r.add_argument("--count", type=int, default=1, help=tr("quanti valori leggere (di partenza 1)"))
    r.add_argument("--watch", type=float, metavar=tr("SECONDI"),
                   help=tr("ripeti la lettura ogni tot secondi fino a Ctrl+C"))
    r.set_defaults(func=run_read)

    w = inner.add_parser("write", parents=[common], help=tr("scrivi registri o coil"))
    _add_link_args(w)
    _add_data_args(w, ("holding", "coils"))
    w.add_argument("--value", nargs="+", required=True,
                   help=tr("uno o piu' valori per la scrittura (coil: 0, 1, on, off)"))
    w.add_argument("--yes", action="store_true", help=tr("non chiedere conferma"))
    w.set_defaults(func=run_write)
