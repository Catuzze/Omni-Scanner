"""Sniffer RS-485: BACnet MS/TP visto dal bus, senza trasmettere (ASHRAE 135, clausola 9).

Un frame MS/TP:

    55 FF  tipo  destinazione  sorgente  lunghezza (2 byte, alta per prima)  CRC dell'intestazione
    [dati (lunghezza byte)  CRC dei dati (2 byte, bassa per prima)]

- CRC dell'intestazione: 8 bit, polinomio x^8 + x^7 + 1, partenza 0xFF, sul filo
  il complemento a uno; chi riceve calcola il CRC anche sul byte del CRC e
  deve trovare 0x55 (Annex G.1).
- CRC dei dati: 16 bit, polinomio x^16 + x^12 + x^5 + 1 riflesso, partenza
  0xFFFF, sul filo il complemento a uno con il byte basso per primo; il resto
  su dati + CRC e' 0xF0B8 (Annex G.2).
- Tipi estesi (32, 33, 34, codifica COBS, addendum 135-2012an): i dati sono
  codificati COBS e mescolati con 0x55, poi viene il CRC-32K (anche lui COBS);
  il campo lunghezza vale due byte meno dei byte codificati, cosi' un
  dispositivo vecchio legge lunghezza + 2 byte e scarta il frame.

Qui ci sono codifica, controllo e frasi; l'anello (chi passa il token a chi,
tempo di giro, indirizzi cercati senza risposta) lo segue MstpRing.
"""
import struct
from collections import deque

from . import dissect
from .i18n import plural, tr

PREAMBLE = b"\x55\xFF"
HEADER_LENGTH = 8
BROADCAST = 255
MAX_DATA = 501                 # tipi classici
MAX_COBS_LENGTH = 2047         # tipi estesi: campo lunghezza dei dati codificati
HEADER_RESIDUE = 0x55
DATA_RESIDUE = 0xF0B8
CRC32K_RESIDUE = 0x0843323B
COBS_MASK = 0x55

TOKEN = 0
POLL_FOR_MASTER = 1
REPLY_TO_POLL_FOR_MASTER = 2
TEST_REQUEST = 3
TEST_RESPONSE = 4
DATA_EXPECTING_REPLY = 5
DATA_NOT_EXPECTING_REPLY = 6
REPLY_POSTPONED = 7
EXT_DATA_EXPECTING_REPLY = 32
EXT_DATA_NOT_EXPECTING_REPLY = 33
IPV6_ENCAPSULATION = 34
COBS_TYPES = frozenset((EXT_DATA_EXPECTING_REPLY, EXT_DATA_NOT_EXPECTING_REPLY, IPV6_ENCAPSULATION))

# tipo -> (chiave per l'interfaccia e i filtri, nome dello standard)
FRAME_TYPES = {
    TOKEN: ("token", "Token"),
    POLL_FOR_MASTER: ("pfm", "Poll For Master"),
    REPLY_TO_POLL_FOR_MASTER: ("reply_pfm", "Reply To Poll For Master"),
    TEST_REQUEST: ("test_request", "Test Request"),
    TEST_RESPONSE: ("test_response", "Test Response"),
    DATA_EXPECTING_REPLY: ("data_expecting_reply", "BACnet Data Expecting Reply"),
    DATA_NOT_EXPECTING_REPLY: ("data_not_expecting_reply", "BACnet Data Not Expecting Reply"),
    REPLY_POSTPONED: ("reply_postponed", "Reply Postponed"),
    EXT_DATA_EXPECTING_REPLY: ("ext_data_expecting_reply", "BACnet Extended Data Expecting Reply"),
    EXT_DATA_NOT_EXPECTING_REPLY: ("ext_data_not_expecting_reply", "BACnet Extended Data Not Expecting Reply"),
    IPV6_ENCAPSULATION: ("ipv6", "IPv6 over MS/TP"),
}

EXPECTING_REPLY = frozenset((DATA_EXPECTING_REPLY, EXT_DATA_EXPECTING_REPLY, TEST_REQUEST))
REPLIES = frozenset((DATA_NOT_EXPECTING_REPLY, EXT_DATA_NOT_EXPECTING_REPLY, REPLY_POSTPONED, TEST_RESPONSE))
DATA_TYPES = frozenset((DATA_EXPECTING_REPLY, DATA_NOT_EXPECTING_REPLY,
                        EXT_DATA_EXPECTING_REPLY, EXT_DATA_NOT_EXPECTING_REPLY))


def type_key(frame_type):
    if frame_type in FRAME_TYPES:
        return FRAME_TYPES[frame_type][0]
    return "proprietary" if frame_type >= 128 else "unknown"


def type_name(frame_type):
    if frame_type in FRAME_TYPES:
        return FRAME_TYPES[frame_type][1]
    return f"{'Proprietary' if frame_type >= 128 else 'Type'} {frame_type}"


# ----------------------------------------------------------------- CRC (Annex G)
def header_crc_step(value, crc):
    """Un passo del CRC dell'intestazione, come nell'Annex G.1."""
    crc ^= value
    crc ^= (crc << 1) ^ (crc << 2) ^ (crc << 3) ^ (crc << 4) ^ (crc << 5) ^ (crc << 6) ^ (crc << 7)
    return ((crc & 0xFE) ^ ((crc >> 8) & 1)) & 0xFF


def header_crc(fields):
    """Il byte da trasmettere per tipo, destinazione, sorgente e lunghezza (5 byte)."""
    crc = 0xFF
    for value in fields:
        crc = header_crc_step(value, crc)
    return ~crc & 0xFF


def header_ok(header):
    """Gli 8 byte dell'intestazione (preambolo compreso) sono integri."""
    if len(header) < HEADER_LENGTH or header[0] != 0x55 or header[1] != 0xFF:
        return False
    crc = 0xFF
    for value in header[2:8]:
        crc = header_crc_step(value, crc)
    return crc == HEADER_RESIDUE


def _data_table():
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
        table.append(crc)
    return tuple(table)


_DATA_TABLE = _data_table()


def data_crc_run(data, crc=0xFFFF):
    table = _DATA_TABLE
    for byte in data:
        crc = (crc >> 8) ^ table[(crc ^ byte) & 0xFF]
    return crc


def data_crc(data):
    """Il CRC dei dati da trasmettere (16 bit, sul filo il byte basso per primo)."""
    return ~data_crc_run(data) & 0xFFFF


def data_ok(data_and_crc):
    return len(data_and_crc) >= 2 and data_crc_run(data_and_crc) == DATA_RESIDUE


def _crc32k_table():
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEB31D82E if crc & 1 else crc >> 1
        table.append(crc)
    return tuple(table)


_CRC32K_TABLE = _crc32k_table()


def crc32k_run(data, crc=0xFFFFFFFF):
    table = _CRC32K_TABLE
    for byte in data:
        crc = (crc >> 8) ^ table[(crc ^ byte) & 0xFF]
    return crc


def crc32k(data):
    """CRC-32K dei frame estesi da trasmettere (sul filo il byte basso per primo)."""
    return ~crc32k_run(data) & 0xFFFFFFFF


# ----------------------------------------------------------------- COBS
def cobs_encode(data, mask=COBS_MASK):
    """Codifica COBS (nessun byte 0 nel risultato) mescolata con `mask`."""
    out = bytearray([0])
    code_at, code, last_code = 0, 1, 0
    for byte in data:
        if byte:
            out.append(byte ^ mask)
            code += 1
            if code != 255:
                continue
        last_code = code
        out[code_at] = code ^ mask
        code_at, code = len(out), 1
        out.append(0)
    if last_code == 255 and code == 1:
        out.pop()           # ultimo gruppo di 254 byte esatti: il codice finale non serve
    else:
        out[code_at] = code ^ mask
    return bytes(out)


def cobs_decode(encoded, mask=COBS_MASK):
    """I dati originali, o None se la codifica non torna."""
    out = bytearray()
    pos, n = 0, len(encoded)
    while pos < n:
        code = encoded[pos] ^ mask
        if code == 0 or pos + code > n:
            return None
        group = bytes(b ^ mask for b in encoded[pos + 1:pos + code])
        if 0 in group:
            return None
        out += group
        pos += code
        if code < 255 and pos < n:
            out.append(0)
    return bytes(out)


# ----------------------------------------------------------------- frame
def build_frame(frame_type, dst, src, data=b""):
    """Il frame come va sul filo (per le prove e i frame d'esempio)."""
    data = bytes(data)
    if frame_type in COBS_TYPES:
        body = cobs_encode(data) + cobs_encode(crc32k(data).to_bytes(4, "little"))
        length = len(body) - 2
        fields = bytes((frame_type, dst, src, length >> 8, length & 0xFF))
        return PREAMBLE + fields + bytes((header_crc(fields),)) + body
    fields = bytes((frame_type, dst, src, len(data) >> 8, len(data) & 0xFF))
    frame = PREAMBLE + fields + bytes((header_crc(fields),))
    if data:
        crc = data_crc(data)
        frame += data + bytes((crc & 0xFF, crc >> 8))
    return frame


def frame_length(buf):
    """Dato un buffer che comincia con 55 FF e un'intestazione integra, la
    lunghezza totale del frame (intestazione, dati e CRC); 0 se la lunghezza
    non e' possibile."""
    frame_type = buf[2]
    length = (buf[5] << 8) | buf[6]
    if length == 0:
        return HEADER_LENGTH
    limit = MAX_COBS_LENGTH if frame_type in COBS_TYPES else MAX_DATA
    if length > limit:
        return 0
    return HEADER_LENGTH + length + 2


def decode(frame):
    """I campi di un frame con intestazione integra: tipo, destinazione,
    sorgente, dati (decodificati per i tipi COBS) e ok (True, False; None per
    un frame esteso di cui non si riesce a controllare il contenuto)."""
    frame_type, dst, src = frame[2], frame[3], frame[4]
    length = (frame[5] << 8) | frame[6]
    info = {"type": frame_type, "key": type_key(frame_type), "name": type_name(frame_type),
            "dst": dst, "src": src, "length": length, "data": b"", "ok": True}
    if not length:
        return info
    body = bytes(frame[HEADER_LENGTH:])
    if frame_type in COBS_TYPES:
        data = cobs_decode(body[:-5]) if len(body) > 5 else None
        crc = cobs_decode(body[-5:]) if len(body) > 5 else None
        if data is None or crc is None or len(crc) != 4:
            info.update(data=body, ok=None)
        else:
            info.update(data=data, ok=crc32k_run(data + crc) == CRC32K_RESIDUE)
        return info
    info.update(data=body[:-2], ok=data_ok(body))
    return info


def bacnet_text(data):
    """Il servizio BACnet (NPDU + APDU) in una riga, con il dissettore della
    cattura: 'ReadProperty [1] analog-input,1 present-value'. Torna (testo, tono)."""
    packet = dissect.Packet()
    try:
        dissect._npdu(packet, data, 0, len(data))
    except (dissect.Truncated, IndexError, struct.error, ValueError):
        return (packet.info + " " if packet.info else "") + tr("[troncato o malformato]"), "warning"
    # Error, Reject e Abort sono "error"; il tono "ot" della cattura qui non serve
    return packet.info or packet.protocol, packet.tone if packet.tone in ("error", "warning") else ""


def _who(address):
    return tr("tutti") if address == BROADCAST else str(address)


def describe(info):
    """La frase del frame per il tecnico, con il dato tecnico fra parentesi
    quadre in fondo. Torna (testo, servizio BACnet o "", tono)."""
    frame_type, src, dst = info["type"], info["src"], info["dst"]
    name = info["name"]
    size = len(info["data"])
    tag = f"[MS/TP {name}" + (f", {size} byte]" if size else "]")
    service, tone = "", ""
    if info["ok"] is False:
        text = tr("Frame con i dati rovinati (CRC dei dati sbagliato) da {0} a {1}").format(_who(src), _who(dst))
        return f"{text} {tag}", "", "error"
    if frame_type == TOKEN:
        text = tr("Il master {0} passa il token al master {1}").format(src, dst)
    elif frame_type == POLL_FOR_MASTER:
        text = tr("Il master {0} cerca un master all'indirizzo {1}").format(src, dst)
    elif frame_type == REPLY_TO_POLL_FOR_MASTER:
        text = tr("L'indirizzo {0} risponde al master {1}: è un master pronto a entrare nell'anello").format(src, dst)
    elif frame_type == TEST_REQUEST:
        text = tr("Prova di comunicazione da {0} a {1}").format(_who(src), _who(dst))
    elif frame_type == TEST_RESPONSE:
        text = tr("Risposta alla prova da {0} a {1}").format(_who(src), _who(dst))
    elif frame_type == REPLY_POSTPONED:
        text = tr("Il dispositivo {0} risponderà più tardi al dispositivo {1}").format(src, dst)
    elif frame_type in DATA_TYPES:
        service, tone = bacnet_text(info["data"]) if info["ok"] is not None else ("", "warning")
        extended = frame_type in COBS_TYPES
        if frame_type in EXPECTING_REPLY:
            text = (tr("Dati BACnet estesi da {0} a {1}, aspetta una risposta") if extended else
                    tr("Dati BACnet da {0} a {1}, aspetta una risposta")).format(_who(src), _who(dst))
        else:
            text = (tr("Dati BACnet estesi da {0} a {1}") if extended else
                    tr("Dati BACnet da {0} a {1}")).format(_who(src), _who(dst))
        if service:
            text += f": {service}"
    elif frame_type == IPV6_ENCAPSULATION:
        text = tr("Pacchetto IPv6 da {0} a {1}").format(_who(src), _who(dst))
    elif frame_type >= 128:
        text = tr("Frame proprietario del costruttore, tipo {0}, da {1} a {2}").format(frame_type, _who(src), _who(dst))
    else:
        text = tr("Frame di tipo sconosciuto {0} da {1} a {2}").format(frame_type, _who(src), _who(dst))
    if info["ok"] is None:
        text += " " + tr("(contenuto esteso non verificabile)")
        tone = "warning"
    return f"{text} {tag}", service, tone


# ----------------------------------------------------------------- anello
CYCLES_KEPT = 50


class MstpRing:
    """L'anello del token visto dal bus: chi passa il token a chi, tempo di
    giro, Poll For Master verso indirizzi vuoti, chi risponde. Non e' sicuro
    fra thread da solo: lo protegge il lock di chi lo usa."""

    def __init__(self):
        self.stations = {}
        self.successor = {}
        self.pfm_empty = {}              # indirizzo -> volte cercato senza risposta
        self.tokens = 0
        self.polls = 0
        self.unanswered = 0
        self._last_token = {}
        self._cycles = deque(maxlen=CYCLES_KEPT)
        self._last_cycle = None
        self._pending_poll = None        # (sorgente, destinazione)
        self._pending_reply = None       # (sorgente, destinazione)

    def _station(self, address):
        station = self.stations.get(address)
        if station is None:
            station = self.stations[address] = {
                "address": address, "frames": 0, "tokens": 0, "polls": 0, "replies": 0,
                "initiated": 0, "unanswered": 0, "master": False, "last_t": None, "last_wall": None}
        return station

    def add(self, info, t, wall):
        frame_type, src, dst = info["type"], info["src"], info["dst"]
        # prima si chiude quello che il frame precedente aspettava
        if self._pending_poll is not None:
            poller, polled = self._pending_poll
            self._pending_poll = None
            if frame_type == REPLY_TO_POLL_FOR_MASTER and src == polled and dst == poller:
                self.pfm_empty.pop(polled, None)
            else:
                self.pfm_empty[polled] = self.pfm_empty.get(polled, 0) + 1
        is_reply = False
        if self._pending_reply is not None:
            asker, asked = self._pending_reply
            self._pending_reply = None
            if src == asked and dst == asker and frame_type in REPLIES:
                is_reply = True
            else:
                self.unanswered += 1
                self._station(asked)["unanswered"] += 1
        station = self._station(src)
        station["frames"] += 1
        station["last_t"], station["last_wall"] = t, wall
        self.pfm_empty.pop(src, None)
        if frame_type == TOKEN:
            self.tokens += 1
            station["tokens"] += 1
            station["master"] = True
            self._station(dst)["master"] = True
            self.successor[src] = dst
            previous = self._last_token.get(src)
            if previous is not None and t > previous:
                self._last_cycle = (t - previous) * 1000.0
                self._cycles.append(self._last_cycle)
            self._last_token[src] = t
        elif frame_type == POLL_FOR_MASTER:
            self.polls += 1
            station["polls"] += 1
            station["master"] = True
            if dst != BROADCAST:
                self._pending_poll = (src, dst)
        elif frame_type == REPLY_TO_POLL_FOR_MASTER:
            station["master"] = True
            station["replies"] += 1
        elif is_reply:
            station["replies"] += 1
        elif frame_type in DATA_TYPES or frame_type == TEST_REQUEST:
            # chi manda dati senza che glieli abbiano chiesti ha il token: e' un master
            station["initiated"] += 1
            station["master"] = True
        if frame_type in EXPECTING_REPLY and dst != BROADCAST:
            self._pending_reply = (src, dst)

    def ring(self):
        """I master nell'ordine in cui si passano il token, dal piu' basso."""
        if not self.successor:
            return []
        order, address = [], min(self.successor)
        while address is not None and address not in order:
            order.append(address)
            address = self.successor.get(address)
        return order

    def snapshot(self):
        stations = {}
        for address, station in self.stations.items():
            item = dict(station)
            item["role"] = "master" if station["master"] else "slave" if station["replies"] else "unknown"
            item["successor"] = self.successor.get(address)
            stations[address] = item
        cycles = list(self._cycles)
        return {
            "stations": stations,
            "ring": self.ring(),
            "masters": sorted(a for a, s in self.stations.items() if s["master"]),
            "slaves": sorted(a for a, s in self.stations.items() if not s["master"] and s["replies"]),
            "pfm_empty": dict(self.pfm_empty),
            "tokens": self.tokens,
            "polls": self.polls,
            "unanswered": self.unanswered,
            "token_cycle_ms": self._last_cycle,
            "token_cycle_avg_ms": sum(cycles) / len(cycles) if cycles else None,
            "token_cycle_max_ms": max(cycles) if cycles else None,
        }


def ring_text(snapshot):
    """Una riga per il tecnico sull'anello: '3 master (1, 3, 7), giro del token 45.2 ms'."""
    masters = snapshot["ring"] or snapshot["masters"]
    text = tr("{0} nell'anello").format(plural(len(masters), "master", "master"))
    if masters:
        text += " (" + " → ".join(map(str, masters)) + ")"
    if snapshot["token_cycle_avg_ms"] is not None:
        text += ", " + tr("giro del token {0} ms").format(f"{snapshot['token_cycle_avg_ms']:.1f}")
    if snapshot["pfm_empty"]:
        text += ", " + tr("indirizzi cercati senza risposta: {0}").format(
            ", ".join(map(str, sorted(snapshot["pfm_empty"])[:12])))
    return text

