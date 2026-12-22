"""`omni scan`: scanner IP (ping + porte TCP) con produttore dal MAC. Solo core/, niente Qt."""
import ipaddress
import sys
import threading

from core import network, oui
from core.i18n import tr
from omni_cli import output


def parse_targets(text):
    """Uno o piu' bersagli separati da virgola o spazio: indirizzo, CIDR o intervallo
    (192.168.1.10-192.168.1.20, oppure 192.168.1.10-20). Al massimo network.MAX_HOSTS in tutto."""
    hosts = []
    seen = set()
    parts = [p for p in text.replace(",", " ").split() if p]
    if not parts:
        raise output.CliError(tr("scrivi almeno un bersaglio, per esempio 192.168.1.0/24"))
    for part in parts:
        try:
            if "-" in part:
                first, last = part.split("-", 1)
                start = ipaddress.IPv4Address(first.strip())
                last = last.strip()
                end = ipaddress.IPv4Address(last if "." in last else
                                            ".".join(str(start).split(".")[:3] + [last]))
                if int(end) < int(start):
                    raise ValueError(tr("L'intervallo {0} e' al contrario").format(part))
                if int(end) - int(start) + 1 > network.MAX_HOSTS:
                    raise ValueError(tr("Al massimo 1024 indirizzi per scansione"))
                found = [str(ipaddress.IPv4Address(n)) for n in range(int(start), int(end) + 1)]
            else:
                found = network.targets(part)
        except ipaddress.AddressValueError:
            raise output.CliError(tr("Inserisci un indirizzo IPv4 o una sottorete CIDR (es. 192.168.1.0/24)"))
        except ValueError as exc:
            raise output.CliError(str(exc))
        for ip in found:
            if ip not in seen:
                seen.add(ip)
                hosts.append(ip)
    if len(hosts) > network.MAX_HOSTS:
        raise output.CliError(tr("Al massimo 1024 indirizzi per scansione"))
    return hosts


def run(args):
    hosts = parse_targets(args.targets)
    try:
        scan_ports = network.ports(args.ports)
    except ValueError as exc:
        raise output.CliError(str(exc))
    if not 0 < args.timeout <= 30:
        raise output.CliError(tr("il timeout va da 0.1 a 30 secondi"))
    source = args.source or ""
    if source:
        try:
            ipaddress.IPv4Address(source)
        except ValueError:
            raise output.CliError(tr("--source vuole un indirizzo IPv4, per esempio 192.168.1.5"))

    stop = threading.Event()
    rows = []
    lock = threading.Lock()
    total = len(hosts)
    tty = sys.stderr.isatty() and not args.quiet

    def result(row):
        with lock:
            rows.append(row)
            if tty:
                sys.stderr.write("\r" + tr("scansione: {0}/{1}").format(len(rows), total))
                sys.stderr.flush()

    output.info(tr("scansione di {0} indirizzi, porte {1}").format(total, ",".join(map(str, scan_ports))))
    try:
        network.scan(hosts, scan_ports, args.timeout, stop, result, lambda event: None, source)
    except KeyboardInterrupt:
        stop.set()
        output.info("")
        output.info(tr("interrotto: mostro i risultati parziali"))
    if tty:
        sys.stderr.write("\n")

    macs = network.arp_cache()
    oui.available()  # l'elenco dei produttori si legge una volta sola
    order = {ip: n for n, ip in enumerate(hosts)}
    out = []
    for row in sorted(rows, key=lambda r: order.get(r["ip"], 0)):
        if not row["alive"] and not args.all:
            continue
        mac = macs.get(row["ip"], "")
        out.append({
            "ip": row["ip"],
            "alive": bool(row["alive"]),
            "ports": [int(p) for p in row["ports"]],
            "mac": mac,
            "vendor": oui.vendor(mac) if mac else "",
        })
    output.emit(out, args.format, columns=("ip", "alive", "ports", "mac", "vendor"))
    return output.EXIT_OK


def register(sub, common):
    p = sub.add_parser("scan", parents=[common],
                       help=tr("cerca i dispositivi in una rete IP (ping e porte TCP)"),
                       description=tr("Cerca i dispositivi in una rete IP: risposta al ping, porte TCP aperte, MAC e produttore se noti."))
    p.add_argument("targets", help=tr("indirizzo, sottorete o intervallo, per esempio 192.168.1.0/24 o 192.168.1.10-20"))
    p.add_argument("--ports", default=network.DEFAULT_PORTS,
                   help=tr("porte TCP da provare, separate da virgole (di partenza {0})").format(network.DEFAULT_PORTS))
    p.add_argument("--timeout", type=float, default=1.0, help=tr("secondi di attesa per ogni prova"))
    p.add_argument("--source", default="", help=tr("indirizzo IP della tua scheda da cui partire"))
    p.add_argument("--all", action="store_true", help=tr("mostra anche gli indirizzi che non rispondono"))
    p.add_argument("--quiet", action="store_true", help=tr("niente avanzamento su stderr"))
    p.set_defaults(func=run)
