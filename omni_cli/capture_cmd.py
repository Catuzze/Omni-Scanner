"""omni capture: elenco delle schede e cattura dei pacchetti salvata in un file PCAP (7.32).

Su Linux serve libpcap e il permesso di catturare (root o CAP_NET_RAW); su Windows Npcap.
Senza permesso il comando esce con il codice 3."""
import argparse
import os
import sys
import threading
import time

from core import capture, dissect
from core.i18n import tr
from omni_cli import output

MAX_PACKETS = 1_000_000          # per non riempire la memoria se non si indica un limite


def _npcap():
    """La libreria di cattura, o l'errore con il consiglio per installarla."""
    lib = capture.Npcap.get()
    if lib is None:
        raise output.CliError(capture.Npcap.why() or tr("Npcap non è installato"), output.EXIT_DEVICE)
    return lib


def open_source(interface, bpf=""):
    """Apre la scheda in cattura. Le prove la sostituiscono."""
    return capture.NpcapSource(interface, bpf)


def list_interfaces(args):
    try:
        devices = _npcap().devices()
    except capture.CapturePermissionError as exc:
        raise output.CliError(str(exc), output.EXIT_PERMISSION) from None
    except capture.CaptureError as exc:
        raise output.CliError(str(exc), output.EXIT_DEVICE) from None
    rows = [{"interface": d["name"], "ip": d["ips"], "loopback": d["loopback"],
             "description": d["description"]} for d in devices]
    output.emit(rows, args.format, columns=["interface", "ip", "loopback", "description"])
    return output.EXIT_OK


def _summary(packets):
    """Una riga per protocollo: pacchetti e byte."""
    counts = {}
    for _ts, data, length, link in packets:
        name = dissect.dissect(data, link).protocol or tr("Sconosciuto")
        row = counts.setdefault(name, {"protocol": name, "packets": 0, "bytes": 0})
        row["packets"] += 1
        row["bytes"] += length
    return sorted(counts.values(), key=lambda r: (-r["packets"], r["protocol"]))


def _stream(source, limit, seconds, stopped):
    """--out -: i pacchetti in formato PCAP su stdout, man mano che arrivano."""
    out = sys.stdout.buffer
    count, started = 0, time.monotonic()
    try:
        out.write(capture.pcap_header(source.linktype))
        out.flush()
        while not stopped.is_set() and (limit is None or count < limit) \
                and (seconds is None or time.monotonic() - started < seconds):
            item = source.read()
            if item is not None:
                out.write(capture.pcap_record(*item))
                count += 1
            out.flush()
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:         # chi legge ha finito
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except capture.CaptureError as exc:
        raise output.CliError(str(exc), output.EXIT_DEVICE) from None
    finally:
        source.close()
    output.info(tr("{0} pacchetti inviati").format(count))
    return output.EXIT_OK


def _stop_with_stdin(stopped):
    """L'app che ha avviato la cattura da amministratore non puo' fermare un processo di root:
    gli chiude l'ingresso (o cade), e la cattura finisce."""
    def wait():
        while os.read(sys.stdin.fileno(), 4096):
            pass
        stopped.set()
    threading.Thread(target=wait, daemon=True).start()


def run_capture(args):
    if not args.interface:
        raise output.CliError(tr("indica la scheda con --interface (l'elenco con --list)"), output.EXIT_USAGE)
    if args.count is not None and args.count < 1:
        raise output.CliError(tr("--count deve essere almeno 1"), output.EXIT_USAGE)
    if args.seconds is not None and args.seconds <= 0:
        raise output.CliError(tr("--seconds deve essere maggiore di zero"), output.EXIT_USAGE)
    stream = args.out == "-"
    if stream and sys.stdout.isatty():
        raise output.CliError(tr("--out - manda il PCAP a un altro programma: aggiungi | programma, oppure indica un file"),
                              output.EXIT_USAGE)
    limit = min(args.count or MAX_PACKETS, MAX_PACKETS)
    try:
        _npcap()
        source = open_source(args.interface, args.filter or "")
    except capture.CapturePermissionError as exc:
        raise output.CliError(str(exc), output.EXIT_PERMISSION) from None
    except capture.CaptureError as exc:
        raise output.CliError(str(exc), output.EXIT_DEVICE) from None
    if stream:
        stopped = threading.Event()
        if args.until_stdin_closes:
            _stop_with_stdin(stopped)
        return _stream(source, args.count, args.seconds, stopped)
    if args.count is None and args.seconds is None:
        output.info(tr("Catturo finché non premi Ctrl+C"))
    packets = []
    started = time.monotonic()
    try:
        while len(packets) < limit and (args.seconds is None or time.monotonic() - started < args.seconds):
            item = source.read()
            if item is not None:
                packets.append((*item, source.linktype))
    except KeyboardInterrupt:
        pass
    except capture.CaptureError as exc:
        raise output.CliError(str(exc), output.EXIT_DEVICE) from None
    finally:
        source.close()
    if args.out:
        try:
            capture.write_capture(args.out, packets)
        except OSError as exc:
            if isinstance(exc, PermissionError):
                raise output.CliError(tr("non posso scrivere {0}: {1}").format(args.out, exc),
                                      output.EXIT_PERMISSION) from None
            raise output.CliError(tr("non posso scrivere {0}: {1}").format(args.out, exc), output.EXIT_USAGE) from None
        output.info(tr("{0} pacchetti salvati in {1}").format(len(packets), args.out))
    else:
        output.info(tr("{0} pacchetti catturati (nessun file: aggiungi --out)").format(len(packets)))
    output.emit(_summary(packets), args.format, columns=["protocol", "packets", "bytes"])
    return output.EXIT_OK


def run(args):
    if args.list:
        return list_interfaces(args)
    return run_capture(args)


def register(sub, common):
    p = sub.add_parser("capture", parents=[common], help=tr("cattura di pacchetti in un file PCAP"),
                       description=tr("Elenca le schede (--list) o cattura i pacchetti di una scheda in un file PCAP."))
    p.add_argument("--list", action="store_true", help=tr("elenca le schede di rete"))
    p.add_argument("--interface", "-i", help=tr("nome della scheda (vedi --list)"))
    p.add_argument("--count", "-c", type=int, help=tr("si ferma dopo questo numero di pacchetti"))
    p.add_argument("--seconds", "-s", type=float, help=tr("si ferma dopo questi secondi"))
    p.add_argument("--filter", "-f", help=tr('filtro di cattura, per esempio "udp port 47808"'))
    p.add_argument("--out", "-o", help=tr("file PCAP in cui salvare (.pcapng per PCAPNG); - lo manda su stdout"))
    p.add_argument("--until-stdin-closes", action="store_true", help=argparse.SUPPRESS)      # core/capture.py
    p.set_defaults(func=run)
