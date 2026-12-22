"""Cattura dei pacchetti (7.4): da dove arrivano e come si salvano.

Due modi di catturare, scelti da soli:
- Su Linux libpcap: con root direttamente, altrimenti da un comando a parte che il sistema
  autorizza con la password (ElevatedSource, 7.33). E' nella AppImage e nel .deb.
- Npcap, il driver gratuito di cattura, se e' installato: trame Ethernet complete
  (anche ARP, LLDP, Spanning Tree), su qualsiasi scheda, senza amministratore.
  Si usa wpcap.dll con ctypes: niente da installare o distribuire con l'app
  (la licenza di Npcap non permette di includerlo nell'installer).
- Il socket raw di Windows (SIO_RCVALL), se l'app gira come amministratore:
  solo pacchetti IPv4, di una scheda, senza intestazione Ethernet.

E i file: PCAP classico (anche nanosecondi e byte invertiti) e PCAPNG in
lettura, PCAP in scrittura (PCAPNG se i pacchetti vengono da collegamenti di
tipo diverso): i formati standard delle catture.

Nessun Qt qui: il thread di cattura chiama read() finche' non gli si dice basta.
"""
import ctypes
import ctypes.util
import os
import socket
import struct
import subprocess
import sys
import threading
import time

from core.dissect import LINKTYPE_ETHERNET, LINKTYPE_RAW
from core.i18n import tr

SNAPLEN = 65535
READ_TIMEOUT_MS = 100
NPCAP_URL = "https://npcap.com/#download"


class CaptureError(Exception):
    """Un messaggio per il tecnico, gia' tradotto."""


class CapturePermissionError(CaptureError):
    """Manca il permesso di catturare (su Linux: root o CAP_NET_RAW)."""


CAP_NET_RAW = 13
LIBPCAP_NAMES = ("libpcap.so.1", "libpcap.so.0.8", "libpcap.so")


def has_cap_net_raw(status_path="/proc/self/status"):
    """Linux: il processo ha la capability CAP_NET_RAW (bit 13 di CapEff)?"""
    try:
        with open(status_path, encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("CapEff:"):
                    return bool(int(line.split()[1], 16) >> CAP_NET_RAW & 1)
    except (OSError, ValueError, IndexError):
        pass
    return False


def permission_message():
    """Cosa fare quando manca il permesso di catturare."""
    if sys.platform == "win32":
        return tr("Per catturare senza Npcap avvia l'app come amministratore")
    return tr("Per catturare serve il permesso di amministratore: lancia lo stesso comando con sudo")


def is_admin():
    """Windows: amministratore. Linux: root o con il permesso CAP_NET_RAW."""
    if sys.platform != "win32":
        return (hasattr(os, "geteuid") and os.geteuid() == 0) or has_cap_net_raw()
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# ----------------------------------------------------------------- Npcap
class _Sockaddr(ctypes.Structure):
    _fields_ = [("family", ctypes.c_ushort), ("data", ctypes.c_ubyte * 14)]


class _PcapAddr(ctypes.Structure):
    pass


_PcapAddr._fields_ = [("next", ctypes.POINTER(_PcapAddr)), ("addr", ctypes.POINTER(_Sockaddr)),
                      ("netmask", ctypes.POINTER(_Sockaddr)), ("broadaddr", ctypes.POINTER(_Sockaddr)),
                      ("dstaddr", ctypes.POINTER(_Sockaddr))]


class _PcapIf(ctypes.Structure):
    pass


_PcapIf._fields_ = [("next", ctypes.POINTER(_PcapIf)), ("name", ctypes.c_char_p),
                    ("description", ctypes.c_char_p), ("addresses", ctypes.POINTER(_PcapAddr)),
                    ("flags", ctypes.c_uint)]


class _Timeval(ctypes.Structure):
    _fields_ = [("sec", ctypes.c_long), ("usec", ctypes.c_long)]       # long: 32 bit su Windows


class _PktHdr(ctypes.Structure):
    _fields_ = [("ts", _Timeval), ("caplen", ctypes.c_uint32), ("len", ctypes.c_uint32)]


class _BpfProgram(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint), ("insns", ctypes.c_void_p)]


PCAP_IF_LOOPBACK = 0x1
# voci di libpcap su Linux che non sono schede di rete ("any" mescola piu' collegamenti in un
# formato che l'app non legge)
_NOT_NETWORK = ("any", "bluetooth", "nflog", "nfqueue", "dbus-", "usbmon")
AF_INET = 2


class Npcap:
    """wpcap.dll di Npcap (o di WinPcap) su Windows, libpcap su Linux, caricata una volta."""
    _instance = None
    _error = ""

    @classmethod
    def get(cls):
        """Npcap, oppure None; il motivo resta in Npcap.why(). Finche' manca si
        riprova a ogni chiamata: il tecnico puo' installarlo con l'app aperta."""
        if cls._instance is None:
            try:
                cls._instance = cls()
                cls._error = ""
            except (OSError, AttributeError, CaptureError) as exc:
                cls._error = str(exc) or type(exc).__name__
        return cls._instance

    @classmethod
    def why(cls):
        return cls._error

    def __init__(self):
        if sys.platform == "win32":
            lib = self._load_windows()
        elif sys.platform.startswith("linux"):
            lib = self._load_linux()
        else:
            raise CaptureError(tr("La cattura dei pacchetti c'è solo su Windows e Linux"))
        lib.pcap_findalldevs.argtypes = [ctypes.POINTER(ctypes.POINTER(_PcapIf)), ctypes.c_char_p]
        lib.pcap_findalldevs.restype = ctypes.c_int
        lib.pcap_freealldevs.argtypes = [ctypes.POINTER(_PcapIf)]
        lib.pcap_freealldevs.restype = None
        lib.pcap_open_live.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]
        lib.pcap_open_live.restype = ctypes.c_void_p
        lib.pcap_next_ex.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(_PktHdr)),
                                     ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
        lib.pcap_next_ex.restype = ctypes.c_int
        lib.pcap_datalink.argtypes = [ctypes.c_void_p]
        lib.pcap_datalink.restype = ctypes.c_int
        lib.pcap_geterr.argtypes = [ctypes.c_void_p]
        lib.pcap_geterr.restype = ctypes.c_char_p
        lib.pcap_close.argtypes = [ctypes.c_void_p]
        lib.pcap_close.restype = None
        lib.pcap_compile.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BpfProgram), ctypes.c_char_p,
                                     ctypes.c_int, ctypes.c_uint32]
        lib.pcap_compile.restype = ctypes.c_int
        lib.pcap_setfilter.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BpfProgram)]
        lib.pcap_setfilter.restype = ctypes.c_int
        lib.pcap_freecode.argtypes = [ctypes.POINTER(_BpfProgram)]
        lib.pcap_freecode.restype = None
        if sys.platform != "win32":
            lib.pcap_setnonblock.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]
            lib.pcap_setnonblock.restype = ctypes.c_int
            lib.pcap_get_selectable_fd.argtypes = [ctypes.c_void_p]
            lib.pcap_get_selectable_fd.restype = ctypes.c_int
        lib.pcap_lib_version.argtypes = []
        lib.pcap_lib_version.restype = ctypes.c_char_p
        self.lib = lib

    @staticmethod
    def _load_windows():
        system = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
        folder = os.path.join(system, "Npcap")
        path = next((p for p in (os.path.join(folder, "wpcap.dll"), os.path.join(system, "wpcap.dll"))
                     if os.path.exists(p)), None)
        if path is None:
            raise CaptureError(tr("Npcap non è installato"))
        Npcap._dll_dir = os.add_dll_directory(os.path.dirname(path))       # Packet.dll accanto
        return ctypes.CDLL(path)

    @staticmethod
    def _load_linux():
        names = [ctypes.util.find_library("pcap"), *LIBPCAP_NAMES]
        for name in dict.fromkeys(n for n in names if n):
            try:
                return ctypes.CDLL(name)
            except OSError:
                continue
        raise CaptureError(tr("libpcap non è installata: installa libpcap (sudo apt install libpcap0.8)"))

    def version(self):
        """'Npcap 1.79', dalla stringa 'Npcap version 1.79, based on libpcap version 1.10.4'."""
        text = (self.lib.pcap_lib_version() or b"").decode("ascii", "replace")
        head = text.split(",", 1)[0].split(" (", 1)[0].replace(" version", "")
        return head or ("libpcap" if sys.platform != "win32" else "Npcap")

    def devices(self):
        """[{name, description, ips, loopback}] delle schede che Npcap vede."""
        first = ctypes.POINTER(_PcapIf)()
        errbuf = ctypes.create_string_buffer(256)
        if self.lib.pcap_findalldevs(ctypes.byref(first), errbuf) != 0:
            text = errbuf.value.decode("utf-8", "replace")
            if sys.platform != "win32" and _is_permission_text(text):
                raise CapturePermissionError(permission_message())
            raise CaptureError(tr("Npcap non elenca le schede di rete: {0}").format(text))
        out = []
        try:
            node = first
            while node:
                item = node.contents
                ips = []
                addr = item.addresses
                while addr:
                    entry = addr.contents
                    if entry.addr and entry.addr.contents.family == AF_INET:
                        ips.append(".".join(str(x) for x in entry.addr.contents.data[2:6]))
                    addr = entry.next
                name = (item.name or b"").decode("utf-8", "replace")
                if sys.platform.startswith("linux") and name.startswith(_NOT_NETWORK):
                    node = item.next
                    continue
                out.append({"name": name,
                            "description": (item.description or b"").decode("utf-8", "replace"),
                            "ips": ips, "loopback": bool(item.flags & PCAP_IF_LOOPBACK)})
                node = item.next
        finally:
            if first:
                self.lib.pcap_freealldevs(first)
        return out


def _is_permission_text(text):
    low = text.lower()
    return "permission" in low or "not permitted" in low or "denied" in low


class NpcapSource:
    """Cattura da una scheda con Npcap (libpcap su Linux), in modo promiscuo."""

    def __init__(self, device, bpf=""):
        """bpf: filtro di cattura (per esempio "udp port 47808"), applicato dal sistema."""
        npcap = Npcap.get()
        if npcap is None:
            raise CaptureError(Npcap.why() or tr("Npcap non è installato"))
        self._lib = npcap.lib
        errbuf = ctypes.create_string_buffer(256)
        self._handle = self._lib.pcap_open_live(device.encode("utf-8"), SNAPLEN, 1, READ_TIMEOUT_MS, errbuf)
        if not self._handle:
            text = errbuf.value.decode("utf-8", "replace")
            if sys.platform != "win32" and (_is_permission_text(text) or not is_admin()):
                raise CapturePermissionError(permission_message())
            raise CaptureError(tr("Npcap non apre la scheda: {0}").format(text))
        self.linktype = self._lib.pcap_datalink(self._handle)
        self._fd = -1
        if sys.platform != "win32":
            # su Linux il tempo massimo di pcap_next_ex non vale con un filtro che scarta tutto:
            # si legge senza bloccare e si aspetta con select
            self._fd = self._lib.pcap_get_selectable_fd(self._handle)
            if self._fd >= 0 and self._lib.pcap_setnonblock(self._handle, 1, errbuf) != 0:
                self._fd = -1
        if bpf:
            self._set_filter(bpf)
        self._header = ctypes.POINTER(_PktHdr)()
        self._data = ctypes.POINTER(ctypes.c_ubyte)()

    def _set_filter(self, bpf):
        program = _BpfProgram()
        if self._lib.pcap_compile(self._handle, ctypes.byref(program), bpf.encode("utf-8"), 1, 0) != 0:
            text = (self._lib.pcap_geterr(self._handle) or b"").decode("utf-8", "replace")
            self.close()
            raise CaptureError(tr("Filtro di cattura non valido: {0}").format(text))
        try:
            if self._lib.pcap_setfilter(self._handle, ctypes.byref(program)) != 0:
                text = (self._lib.pcap_geterr(self._handle) or b"").decode("utf-8", "replace")
                self.close()
                raise CaptureError(tr("Filtro di cattura non valido: {0}").format(text))
        finally:
            self._lib.pcap_freecode(ctypes.byref(program))

    def read(self):
        """(istante, byte, lunghezza vera) oppure None se in 100 ms non e' arrivato niente."""
        result = self._lib.pcap_next_ex(self._handle, ctypes.byref(self._header), ctypes.byref(self._data))
        if result == 1:
            header = self._header.contents
            return (header.ts.sec + header.ts.usec / 1e6, ctypes.string_at(self._data, header.caplen), header.len)
        if result == 0:
            if self._fd >= 0:
                import select
                try:
                    select.select([self._fd], [], [], READ_TIMEOUT_MS / 1000)
                except (OSError, ValueError):
                    pass
            return None
        raise CaptureError(tr("Cattura interrotta: {0}").format(
            (self._lib.pcap_geterr(self._handle) or b"").decode("utf-8", "replace")))

    def close(self):
        if self._handle:
            self._lib.pcap_close(self._handle)
            self._handle = None


class ElevatedSource:
    """Cattura su Linux da un utente normale (7.33): `omni capture --out -` gira da amministratore
    (core/permessi.py: la password la chiede il sistema) e manda qui i pacchetti in formato PCAP.
    Chiudendo il suo ingresso il comando si ferma, anche se l'app cade."""

    def __init__(self, device, bpf=""):
        from . import permessi
        prefix = permessi.prefix()
        if prefix is None:
            raise CapturePermissionError(permission_message())
        command = ["capture", "--interface", device, "--out", "-", "--until-stdin-closes"]
        if bpf:
            command += ["--filter", bpf]
        try:
            self._proc = subprocess.Popen(prefix + permessi.omni_command(command), stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        except OSError as exc:
            raise CaptureError(tr("La cattura da amministratore non parte: {0}").format(exc)) from None
        self.linktype = None            # si sa dalla testata, quando il permesso e' arrivato
        self.on_ready = None
        self._buffer = b""

    def _next(self):
        """Il prossimo pacchetto gia' arrivato, o None."""
        if self.linktype is None:
            if len(self._buffer) < 24:
                return None
            self.linktype = struct.unpack("<I", self._buffer[20:24])[0]
            self._buffer = self._buffer[24:]
            if self.on_ready:
                self.on_ready()
        if len(self._buffer) < 16:
            return None
        sec, usec, size, length = struct.unpack("<IIII", self._buffer[:16])
        if size > SNAPLEN:
            raise CaptureError(tr("Cattura interrotta: {0}").format(tr("dati non leggibili")))
        if len(self._buffer) < 16 + size:
            return None
        data, self._buffer = self._buffer[16:16 + size], self._buffer[16 + size:]
        return sec + usec / 1e6, data, length

    def read(self):
        item = self._next()
        if item is not None:
            return item
        import select
        if not select.select([self._proc.stdout], [], [], READ_TIMEOUT_MS / 1000)[0]:
            return None
        chunk = os.read(self._proc.stdout.fileno(), 65536)
        if not chunk:
            self._failed()
        self._buffer += chunk
        return self._next()

    def _failed(self):
        """Il comando e' finito da solo: perche'."""
        from . import permessi
        detail = self._proc.stderr.read().decode("utf-8", "replace").strip()
        code = self._proc.wait()
        refused = permessi.refused(code, detail)
        if refused:
            raise CapturePermissionError(tr("Cattura non avviata: {0}").format(refused))
        last = detail.splitlines()[-1] if detail else tr("codice {0}").format(code)
        raise CaptureError(tr("Cattura interrotta: {0}").format(last))

    def close(self):
        proc, self._proc = self._proc, None
        if proc is None:
            return
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()        # la finestra della password e' ancora aperta
            except PermissionError:
                pass                    # gia' root: si ferma da se', il suo ingresso e' chiuso
            threading.Thread(target=proc.wait, daemon=True).start()


def open_source(device, bpf=""):
    """La scheda in cattura: direttamente se il processo ha il permesso, altrimenti su Linux
    chiedendolo al sistema solo per la cattura."""
    try:
        return NpcapSource(device, bpf)
    except CapturePermissionError:
        from . import permessi
        if not permessi.available() or permessi.is_root():
            raise
        return ElevatedSource(device, bpf)


# ----------------------------------------------------------------- socket raw
class RawSource:
    """Cattura IPv4 dal socket raw di Windows: serve l'avvio come amministratore."""
    linktype = LINKTYPE_RAW

    def __init__(self, ip):
        if sys.platform != "win32":
            raise CaptureError(tr("Il socket raw si usa solo su Windows: su Linux installa libpcap"))
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 10013 or exc.errno in (13, 10013):
                raise CaptureError(tr("Per catturare senza Npcap avvia l'app come amministratore")) from None
            raise CaptureError(tr("Socket raw non disponibile: {0}").format(exc)) from None
        try:
            sock.bind((ip, 0))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
            sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
            sock.settimeout(READ_TIMEOUT_MS / 1000)
        except OSError as exc:
            sock.close()
            raise CaptureError(tr("La scheda {0} non si può mettere in cattura: {1}").format(ip, exc)) from None
        self._sock = sock

    def read(self):
        try:
            data = self._sock.recv(SNAPLEN)
        except socket.timeout:
            return None
        except OSError as exc:
            raise CaptureError(tr("Cattura interrotta: {0}").format(exc)) from None
        return time.time(), data, len(data)

    def close(self):
        if self._sock is not None:
            try:
                self._sock.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
            except OSError:
                pass
            self._sock.close()
            self._sock = None


def capture_loop(source, stop, on_packet):
    """Nel thread di cattura: legge finche' stop non e' impostato, poi chiude."""
    try:
        while not stop.is_set():
            packet = source.read()
            if packet is not None:
                on_packet(*packet)
    finally:
        source.close()


# ----------------------------------------------------------------- file
PCAP_MAGIC_US = 0xA1B2C3D4
PCAP_MAGIC_NS = 0xA1B23C4D
PCAPNG_SHB = 0x0A0D0D0A


def pcap_header(linktype):
    return struct.pack("<IHHiIII", PCAP_MAGIC_US, 2, 4, 0, 0, SNAPLEN, linktype)


def pcap_record(ts, data, length):
    sec = int(ts)
    usec = min(999999, int(round((ts - sec) * 1e6)))
    return struct.pack("<IIII", sec, usec, len(data), length) + data


def write_capture(path, packets):
    """packets: [(istante, byte, lunghezza vera, linktype)]. PCAP, o PCAPNG con
    piu' tipi di collegamento (o se il nome finisce in .pcapng)."""
    linktypes = sorted({p[3] for p in packets}) or [LINKTYPE_ETHERNET]
    if len(linktypes) > 1 or str(path).lower().endswith(".pcapng"):
        return _write_pcapng(path, packets, linktypes)
    with open(path, "wb") as out:
        out.write(pcap_header(linktypes[0]))
        for ts, data, length, _link in packets:
            out.write(pcap_record(ts, data, length))


def _block(kind, body):
    body += b"\x00" * (-len(body) % 4)
    size = 12 + len(body)
    return struct.pack("<II", kind, size) + body + struct.pack("<I", size)


def _write_pcapng(path, packets, linktypes):
    index = {link: i for i, link in enumerate(linktypes)}
    with open(path, "wb") as out:
        out.write(_block(PCAPNG_SHB, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1)))
        for link in linktypes:
            out.write(_block(1, struct.pack("<HHI", link, 0, SNAPLEN)))
        for ts, data, length, link in packets:
            micros = int(round(ts * 1e6))
            out.write(_block(6, struct.pack("<IIIII", index[link], micros >> 32, micros & 0xFFFFFFFF,
                                            len(data), length) + data))


def read_capture(path, limit):
    """([(istante, byte, lunghezza vera, linktype)], troncato?) da un file PCAP o
    PCAPNG. Un file tagliato a meta' da' i pacchetti letti fin li'."""
    with open(path, "rb") as handle:
        raw = handle.read()
    if len(raw) < 24:
        raise CaptureError(tr("Il file non è in formato PCAP o PCAPNG"))
    magic = struct.unpack("<I", raw[:4])[0]
    if magic == PCAPNG_SHB:
        return _read_pcapng(raw, limit)
    for order in ("<", ">"):
        magic = struct.unpack(order + "I", raw[:4])[0]
        if magic in (PCAP_MAGIC_US, PCAP_MAGIC_NS):
            return _read_pcap(raw, order, 1e-9 if magic == PCAP_MAGIC_NS else 1e-6, limit)
    raise CaptureError(tr("Il file non è in formato PCAP o PCAPNG"))


def _read_pcap(raw, order, unit, limit):
    link = struct.unpack(order + "I", raw[20:24])[0] & 0x0FFFFFFF
    packets, pos = [], 24
    while pos + 16 <= len(raw):
        if len(packets) >= limit:
            return packets, True
        sec, frac, caplen, length = struct.unpack(order + "IIII", raw[pos:pos + 16])
        if pos + 16 + caplen > len(raw) or caplen > 262144:
            break
        packets.append((sec + frac * unit, raw[pos + 16:pos + 16 + caplen], length, link))
        pos += 16 + caplen
    return packets, False


def _read_pcapng(raw, limit):
    packets, pos, order, interfaces = [], 0, "<", []
    while pos + 12 <= len(raw):
        kind = struct.unpack(order + "I", raw[pos:pos + 4])[0]
        if kind == PCAPNG_SHB:
            magic = raw[pos + 8:pos + 12]
            order = "<" if magic == b"\x4d\x3c\x2b\x1a" else ">"
            interfaces = []
        size = struct.unpack(order + "I", raw[pos + 4:pos + 8])[0]
        if size < 12 or pos + size > len(raw):
            break
        body = raw[pos + 8:pos + size - 4]
        if kind == 1 and len(body) >= 8:                    # interfaccia
            link = struct.unpack(order + "H", body[:2])[0]
            unit = 1e-6
            opt = 8
            while opt + 4 <= len(body):
                code, olen = struct.unpack(order + "HH", body[opt:opt + 4])
                if code == 0:
                    break
                if code == 9 and olen >= 1 and opt + 4 < len(body):               # risoluzione del tempo
                    value = body[opt + 4]
                    unit = 2.0 ** -(value & 0x7F) if value & 0x80 else 10.0 ** -value
                opt += 4 + olen + (-olen % 4)
            interfaces.append((link, unit))
        elif kind in (6, 2) and len(body) >= 20:            # pacchetto (e il vecchio formato)
            if len(packets) >= limit:
                return packets, True
            if kind == 6:
                iface, high, low, caplen, length = struct.unpack(order + "IIIII", body[:20])
            else:
                iface, _drops, high, low, caplen, length = struct.unpack(order + "HHIIII", body[:20])
            link, unit = interfaces[iface] if iface < len(interfaces) else (LINKTYPE_ETHERNET, 1e-6)
            packets.append((((high << 32) | low) * unit, body[20:20 + caplen], length, link))
        elif kind == 3 and len(body) >= 4:                  # pacchetto semplice
            if len(packets) >= limit:
                return packets, True
            length = struct.unpack(order + "I", body[:4])[0]
            link, _unit = interfaces[0] if interfaces else (LINKTYPE_ETHERNET, 1e-6)
            packets.append((0.0, body[4:4 + length], length, link))
        pos += size
    return packets, False
