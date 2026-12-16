"""BACnet/IP (7.0): le tabelle di un BBMD.

Un BBMD (BACnet Broadcast Management Device) inoltra i broadcast fra le
sottoreti. Ha due tabelle:
  * BDT (Broadcast Distribution Table): i BBMD dell'impianto, lui compreso, a
    cui inoltra i broadcast della sua sottorete;
  * FDT (Foreign Device Table): i Foreign Device iscritti (come l'app
    quando si collega "via BBMD"), con il tempo che resta.

Sono messaggi BVLL (Annex J), sotto il livello delle APDU: si mandano da una
presa UDP a parte e il BBMD risponde li'. Niente BACpypes3, cosi' funziona
anche senza avviare BACnet. Prima da una porta qualsiasi; se non risponde e
la porta 47808 e' libera, di nuovo da quella: alcuni BBMD rispondono solo
alla porta BACnet.

7.5: le risposte negative spiegano la causa probabile, BDT e FDT si leggono
ciascuna per conto suo (un BBMD senza Foreign Device rifiuta la FDT ma ha la
BDT) e la BDT si controlla prima di scriverla.
"""
import ipaddress
import socket
import struct
import time

from .bacnet import BACNET_PORT
from .i18n import N_, tr

BVLC_TYPE = 0x81
RESULT = 0x00
WRITE_BDT = 0x01
READ_BDT = 0x02
READ_BDT_ACK = 0x03
REGISTER_FOREIGN_DEVICE = 0x05
READ_FDT = 0x06
READ_FDT_ACK = 0x07
DELETE_FDT_ENTRY = 0x08

ALL_ONES = "255.255.255.255"

# i rifiuti di un BBMD (BVLC-Result) con la causa probabile, per il tecnico
RESULT_CODES = {
    0x0000: N_("riuscito"),
    0x0010: N_("il BBMD non accetta la BDT dalla rete: si cambia con il suo programma di configurazione"),
    0x0020: N_("lettura della BDT rifiutata: il dispositivo non è un BBMD, o la funzione BBMD è spenta"),
    0x0030: N_("iscrizione rifiutata: il BBMD non accetta Foreign Device (nel BBMD va abilitata la FDT)"),
    0x0040: N_("lettura della FDT rifiutata: il BBMD non accetta Foreign Device"),
    0x0050: N_("cancellazione rifiutata: il Foreign Device non è più nella FDT, o il BBMD non lo permette"),
    0x0060: N_("inoltro del broadcast rifiutato"),
}


def result_text(code):
    """Il risultato di un BBMD a parole, nella lingua scelta."""
    return tr(RESULT_CODES[code]) if code in RESULT_CODES else tr("codice {0:#06x}").format(code)


class BvllError(Exception):
    def __init__(self, message, category="error", code=None):
        self.message = message
        self.category = category          # value | timeout | connection | refused | error
        self.code = code                  # codice del BVLC-Result, se il BBMD ha rifiutato
        super().__init__(message)


def parse_bbmd(text):
    """'192.168.1.1' o '192.168.1.1:47808' -> (ip, porta)."""
    raw = str(text or "").strip()
    host, _, port = raw.partition(":")
    try:
        ipaddress.IPv4Address(host)
        port = int(port) if port else BACNET_PORT
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise BvllError(tr("indirizzo del BBMD \"{0}\" non valido: scrivi per esempio 192.168.1.1 oppure 192.168.1.1:47808").format(raw), "value") from None
    return host, port


def endpoint(text):
    """L'indirizzo scritto come lo mostra il BBMD: '192.168.1.1' -> '192.168.1.1:47808'."""
    host, port = parse_bbmd(text)
    return f"{host}:{port}"


def _pack(function, payload=b""):
    return struct.pack("!BBH", BVLC_TYPE, function, 4 + len(payload)) + payload


def _ip_port(data):
    return f"{socket.inet_ntoa(data[:4])}:{struct.unpack('!H', data[4:6])[0]}"


def _wait(sock, host, packet, target, expect, timeout, any_source):
    """Manda il pacchetto e aspetta 'expect' (o un BVLC-Result). None se non arriva
    niente. Da una porta qualsiasi arrivano solo le risposte a noi, quindi anche da
    un altro IP del BBMD (piu' schede, NAT); dalla 47808 solo da quello scritto."""
    sock.settimeout(0.3)
    sock.sendto(packet, target)
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        try:
            data, source = sock.recvfrom(2048)
        except socket.timeout:
            continue
        except ConnectionResetError:
            # Windows: il dispositivo ha risposto "porta UDP chiusa" (ICMP): li' non
            # ascolta nessun programma BACnet, inutile riprovare da un'altra porta
            raise BvllError(tr("{0}:{1} risponde che la porta UDP è chiusa: a quell'indirizzo non c'è un BBMD "
                               "(controllare IP e porta)").format(*target), "timeout") from None
        if (source[0] != host and not any_source) or len(data) < 4 or data[0] != BVLC_TYPE:
            continue
        function, length = data[1], struct.unpack("!H", data[2:4])[0]
        if length != len(data):
            continue
        if function == expect:
            return data[4:]
        if function == RESULT and len(data) >= 6:
            code = struct.unpack("!H", data[4:6])[0]
            if expect == RESULT:
                return data[4:]
            raise BvllError(result_text(code), "refused", code)
    return None


def _exchange(target, packet, expect, timeout=2.0, bind_ip="", fallback_port=None):
    """Manda un BVLL e aspetta la risposta 'expect' (o un BVLC-Result) dal BBMD.
    Prima da una porta qualsiasi; se tace e fallback_port (di solito 47808) e'
    libera, una seconda volta da quella."""
    host, port = parse_bbmd(target)
    used = []
    for local_port in (0, fallback_port) if fallback_port else (0,):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            try:
                sock.bind((bind_ip, local_port))
            except OSError:
                if local_port:            # la 47808 e' gia' usata (BACnet avviato, un altro client...)
                    continue
                raise
            used.append(str(sock.getsockname()[1]))
            reply = _wait(sock, host, packet, (host, port), expect, timeout, any_source=not local_port)
            if reply is not None:
                return reply
        except OSError as exc:
            raise BvllError(tr("errore di rete ({0})").format(exc.strerror or exc), "connection") from None
        finally:
            sock.close()
    raise BvllError(tr("nessuna risposta da {0}:{1} (inviato dalla porta {2}): non è un BBMD, è spento, "
                       "oppure la rete o un firewall bloccano la porta UDP").format(host, port, ", ".join(used)),
                    "timeout")


def read_bdt(target, timeout=2.0, bind_ip="", fallback_port=None):
    """-> [{address, mask}] della Broadcast Distribution Table."""
    payload = _exchange(target, _pack(READ_BDT), READ_BDT_ACK, timeout, bind_ip, fallback_port)
    rows = []
    for start in range(0, len(payload) - 9, 10):
        entry = payload[start:start + 10]
        rows.append({"address": _ip_port(entry[:6]), "mask": socket.inet_ntoa(entry[6:10])})
    return rows


def read_fdt(target, timeout=2.0, bind_ip="", fallback_port=None):
    """-> [{address, ttl, remaining}] della Foreign Device Table. remaining
    comprende i 30 s di tolleranza che il BBMD aggiunge al TTL."""
    payload = _exchange(target, _pack(READ_FDT), READ_FDT_ACK, timeout, bind_ip, fallback_port)
    rows = []
    for start in range(0, len(payload) - 9, 10):
        entry = payload[start:start + 10]
        ttl, remaining = struct.unpack("!HH", entry[6:10])
        rows.append({"address": _ip_port(entry[:6]), "ttl": ttl, "remaining": remaining})
    return rows


def check_entry(address, mask=""):
    """Una voce della BDT scritta a mano -> {address: 'ip:porta', mask}. La maschera
    vuota e' 255.255.255.255 (inoltro diretto al BBMD, il caso normale)."""
    host, port = parse_bbmd(address)
    text = str(mask or "").strip() or ALL_ONES
    try:
        ipaddress.IPv4Address(text)
    except ValueError:
        raise BvllError(tr("maschera \"{0}\" non valida: di solito 255.255.255.255").format(text), "value") from None
    return {"address": f"{host}:{port}", "mask": text}


def forwarding(address, mask):
    """Come il BBMD inoltra i broadcast a quella voce: con la maschera tutta a uno
    li manda al BBMD, che li ridistribuisce; con un'altra, in broadcast diretto
    sulla sottorete (serve che i router lo lascino passare)."""
    try:
        host, _ = parse_bbmd(address)
        bits = int(ipaddress.IPv4Address(str(mask).strip()))
    except (BvllError, ValueError):
        return ""
    if bits == 0xFFFFFFFF:
        return tr("diretto al BBMD")
    broadcast = ipaddress.IPv4Address(int(ipaddress.IPv4Address(host)) | (~bits & 0xFFFFFFFF))
    return tr("broadcast a {0}").format(broadcast)


def remaining_text(seconds):
    """Secondi -> '4:35' (minuti e secondi), '1:02:05' oltre l'ora."""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _entry(address, mask=ALL_ONES):
    row = check_entry(address, mask)
    host, port = parse_bbmd(row["address"])
    return socket.inet_aton(host) + struct.pack("!H", port) + socket.inet_aton(row["mask"])


def write_bdt(target, entries, timeout=2.0, bind_ip="", fallback_port=None):
    """Sostituisce la BDT del BBMD. entries: [{address, mask}]. Molti BBMD non
    lo permettono (si configura dal loro programma): allora BvllError."""
    payload = b"".join(_entry(e.get("address"), e.get("mask")) for e in entries)
    result = _exchange(target, _pack(WRITE_BDT, payload), RESULT, timeout, bind_ip, fallback_port)
    code = struct.unpack("!H", result[:2])[0]
    if code != 0:
        raise BvllError(result_text(code), "refused", code)


def delete_fdt_entry(target, address, timeout=2.0, bind_ip="", fallback_port=None):
    """Toglie un Foreign Device dalla FDT del BBMD."""
    host, port = parse_bbmd(address)
    payload = socket.inet_aton(host) + struct.pack("!H", port)
    result = _exchange(target, _pack(DELETE_FDT_ENTRY, payload), RESULT, timeout, bind_ip, fallback_port)
    code = struct.unpack("!H", result[:2])[0]
    if code != 0:
        raise BvllError(result_text(code), "refused", code)


class FakeBbmd:
    """Un BBMD finto per le prove: risponde a letture e scritture delle tabelle e
    alle iscrizioni dei Foreign Device. bbmd=False fa un dispositivo qualsiasi
    (rifiuta la BDT), foreign=False un BBMD senza Foreign Device (rifiuta FDT e
    iscrizioni); answer_port manda le risposte sempre a quella porta, come i
    BBMD che rispondono solo alla 47808; mute=True non risponde a niente (spento,
    firewall), finche' non torna False."""

    def __init__(self, bdt=None, fdt=None, host="127.0.0.1", read_only=False, bbmd=True, foreign=True,
                 answer_port=None):
        import threading
        self.bdt = list(bdt or [])            # [(ip, porta, maschera)]
        self.fdt = list(fdt or [])            # [(ip, porta, ttl, rimanenti)]
        self.read_only = read_only
        self.is_bbmd = bbmd
        self.foreign = foreign
        self.answer_port = answer_port
        self.mute = False
        self.requests = []                    # (funzione, porta del mittente)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, 0))
        self.sock.settimeout(0.2)
        self.address = f"{host}:{self.sock.getsockname()[1]}"
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _reply(self, source, function, payload=b""):
        if self.mute:
            return
        if self.answer_port:
            source = (source[0], self.answer_port)
        self.sock.sendto(_pack(function, payload), source)

    def _result(self, source, code):
        self._reply(source, RESULT, struct.pack("!H", code))

    def _run(self):
        while not self._stop:
            try:
                data, source = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except ConnectionResetError:
                # Windows: una risposta mandata a una porta chiusa torna come errore
                # alla ricezione successiva; il BBMD finto deve continuare ad ascoltare
                continue
            except OSError:
                return
            if len(data) < 4 or data[0] != BVLC_TYPE:
                continue
            function, payload = data[1], data[4:]
            self.requests.append((function, source[1]))
            if not self.is_bbmd and function in (READ_BDT, WRITE_BDT, READ_FDT, DELETE_FDT_ENTRY,
                                                 REGISTER_FOREIGN_DEVICE):
                self._result(source, {READ_BDT: 0x0020, WRITE_BDT: 0x0010, READ_FDT: 0x0040,
                                      DELETE_FDT_ENTRY: 0x0050, REGISTER_FOREIGN_DEVICE: 0x0030}[function])
            elif function == READ_BDT:
                self._reply(source, READ_BDT_ACK, b"".join(
                    socket.inet_aton(ip) + struct.pack("!H", port) + socket.inet_aton(mask)
                    for ip, port, mask in self.bdt))
            elif function == READ_FDT:
                if not self.foreign:
                    self._result(source, 0x0040)
                    continue
                self._reply(source, READ_FDT_ACK, b"".join(
                    socket.inet_aton(ip) + struct.pack("!HHH", port, ttl, remaining)
                    for ip, port, ttl, remaining in self.fdt))
            elif function == REGISTER_FOREIGN_DEVICE:
                if not self.foreign:
                    self._result(source, 0x0030)
                    continue
                ttl = struct.unpack("!H", payload[:2])[0]
                self.fdt = [e for e in self.fdt if (e[0], e[1]) != source] + [(source[0], source[1], ttl, ttl + 30)]
                self._result(source, 0)
            elif function == WRITE_BDT:
                if self.read_only:
                    self._result(source, 0x0010)
                    continue
                self.bdt = [(socket.inet_ntoa(payload[i:i + 4]), struct.unpack("!H", payload[i + 4:i + 6])[0],
                             socket.inet_ntoa(payload[i + 6:i + 10])) for i in range(0, len(payload) - 9, 10)]
                self._result(source, 0)
            elif function == DELETE_FDT_ENTRY:
                ip, port = socket.inet_ntoa(payload[:4]), struct.unpack("!H", payload[4:6])[0]
                before = len(self.fdt)
                self.fdt = [e for e in self.fdt if (e[0], e[1]) != (ip, port)]
                self._result(source, 0 if len(self.fdt) < before else 0x0050)

    def close(self):
        self._stop = True
        self._thread.join(timeout=1)
        self.sock.close()
