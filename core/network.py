"""Scansione IPv4 limitata e interrompibile, senza dipendenze aggiuntive.

Una porta aperta e' un indizio sul servizio, non un'identificazione del protocollo.
Un timeout non dimostra che un dispositivo sia spento.
"""
import errno
import ipaddress
import re
import socket
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from core.i18n import tr

MAX_HOSTS = 1024
MAX_PORTS = 16
DEFAULT_PORTS = "80,443,502,22,8080"
SERVICES = {22: "SSH", 80: "HTTP", 443: "HTTPS", 502: "Modbus TCP", 8080: "HTTP"}


def targets(text):
    try:
        net = ipaddress.IPv4Network(text.strip(), strict=False)
    except ValueError:
        raise ValueError(tr("Inserisci un indirizzo IPv4 o una sottorete CIDR (es. 192.168.1.0/24)")) from None
    if net.num_addresses > MAX_HOSTS:
        raise ValueError(tr("Al massimo 1024 indirizzi per scansione"))
    if any(a.is_multicast or a.is_unspecified or a == ipaddress.IPv4Address("255.255.255.255")
           for a in (net.network_address, net.broadcast_address)):
        raise ValueError(tr("Usa indirizzi unicast"))
    return [str(a) for a in net.hosts()]


def ports(text):
    try:
        result = sorted({int(p.strip()) for p in text.split(",") if p.strip()})
        if not result or len(result) > MAX_PORTS or any(p < 1 or p > 65535 for p in result):
            raise ValueError
        return result
    except ValueError:
        raise ValueError(tr("Inserisci da 1 a 16 porte TCP, separate da virgole (1–65535)")) from None


def ping(host, timeout, source=""):
    """TTL distingue Echo Reply da 'destinazione irraggiungibile' (exit code 0 su Windows)."""
    cmd = (["ping", "-n", "1", "-w", str(int(timeout * 1000))] if sys.platform == "win32"
           else ["ping", "-n", "-c", "1", "-W", str(max(1, int(timeout)))])
    if source:
        cmd += ["-S" if sys.platform == "win32" else "-I", source]
    try:
        started = time.monotonic()
        proc = subprocess.run(cmd + [host], capture_output=True, timeout=timeout + 1,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        reply = bool(re.search(rb"ttl[= ]\d+", proc.stdout, re.I))
        # Il tempo include l'avvio del processo, quindi si usa il RTT riportato da ping.
        match = re.search(rb"[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", proc.stdout, re.I)
        elapsed = float(match[1].replace(b",", b".")) if match else (time.monotonic() - started) * 1000
        return reply, round(elapsed, 1) if reply else None
    except (OSError, subprocess.TimeoutExpired):
        return False, None


def tcp_probe(host, port, timeout, source=""):
    started = time.monotonic()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            if source:
                sock.bind((source, 0))
            result = sock.connect_ex((host, port))
        state = "open" if result == 0 else "closed" if result in (errno.ECONNREFUSED, 10061) else "unknown"
    except OSError:
        state = "unknown"
    return state, round((time.monotonic() - started) * 1000, 1)


def inspect_host(host, scan_ports, timeout, stop, event, source=""):
    if stop.is_set():
        return None
    alive, rtt = ping(host, timeout, source)
    event({"peer": host, "protocol": "ICMP", "result": "reply" if alive else "unknown", "ms": rtt})
    opened = []
    evidence = "ICMP" if alive else ""
    for port in scan_ports:
        if stop.is_set():
            return None
        state, duration = tcp_probe(host, port, timeout, source)
        event({"peer": f"{host}:{port}", "protocol": "TCP", "result": state, "ms": duration})
        if state == "open":
            opened.append(port)
        if state in ("open", "closed"):
            alive = True
            evidence = evidence or "TCP"
    return {"ip": host, "alive": alive, "rtt": rtt, "ports": opened, "evidence": evidence}


def scan(hosts, scan_ports, timeout, stop, result, event, source=""):
    """Al massimo 16 host in volo; Ferma impedisce nuove richieste."""
    iterator = iter(hosts)
    with ThreadPoolExecutor(max_workers=16) as pool:
        pending = set()

        def submit():
            host = next(iterator, None)
            if host is not None and not stop.is_set():
                pending.add(pool.submit(inspect_host, host, scan_ports, timeout, stop, event, source))

        for _ in range(16):
            submit()
        while pending:
            done, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for future in done:
                row = future.result()
                if row is not None:
                    result(row)
                submit()


def arp_cache():
    """MAC disponibili nella cache locale; nessuna inferenza attraverso router."""
    if sys.platform.startswith("linux"):
        return _arp_linux()
    if sys.platform != "win32":
        return {}
    try:
        proc = subprocess.run(["arp", "-a"], capture_output=True, timeout=2,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        return {ip.decode(): mac.decode().upper() for ip, mac in re.findall(
            rb"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s", proc.stdout)}
    except (OSError, subprocess.TimeoutExpired):
        return {}


ARP_FILE = "/proc/net/arp"
ARP_COMPLETE = 0x2      # flag ATF_COM: la voce ha un MAC vero


def _arp_linux(path=None):
    """Legge /proc/net/arp; MAC come su Windows (maiuscolo, con i trattini).
    Salta le voci incomplete e il MAC tutto a zero."""
    result = {}
    try:
        with open(path or ARP_FILE, encoding="ascii", errors="replace") as handle:
            lines = handle.read().splitlines()[1:]
    except OSError:
        return {}
    for line in lines:
        parts = line.split()
        if len(parts) < 4:
            continue
        ip, flags, mac = parts[0], parts[2], parts[3]
        try:
            complete = int(flags, 16) & ARP_COMPLETE
        except ValueError:
            continue
        if not complete or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac):
            continue
        if mac == "00:00:00:00:00:00" or not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip):
            continue
        result[ip] = mac.replace(":", "-").upper()
    return result


CAP_NET_BIND_SERVICE = 10


def _has_capability(bit, status_path="/proc/self/status"):
    try:
        with open(status_path, encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("CapEff:"):
                    return bool(int(line.split()[1], 16) >> bit & 1)
    except (OSError, ValueError, IndexError):
        pass
    return False


def privileged_port_problem(port):
    """Linux: una porta sotto la 1024 si apre solo da root (o con CAP_NET_BIND_SERVICE).
    "" se va bene (o su altri sistemi), altrimenti il consiglio per il tecnico."""
    import os
    if not sys.platform.startswith("linux"):
        return ""
    try:
        number = int(port)
    except (TypeError, ValueError):
        return ""
    if number >= 1024 or number < 1:
        return ""
    if os.geteuid() == 0 or _has_capability(CAP_NET_BIND_SERVICE):
        return ""
    return tr("La porta {0} è sotto la 1024 e su Linux serve root: usa la porta 5020 (o un'altra sopra la 1024), "
              "oppure lancia con sudo").format(number)
