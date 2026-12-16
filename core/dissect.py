"""Dissettore dei pacchetti della cattura (7.4), senza dipendenze.

Riconosce quello che un tecnico incontra in un impianto: Ethernet (anche VLAN),
ARP, IPv4, IPv6, ICMP, TCP e UDP; sopra, Modbus/TCP, BACnet/IP, DNS, mDNS,
LLMNR, NetBIOS, DHCP, NTP, SSDP, HTTP, TLS (con il nome del server), SSH, LLDP
e Spanning Tree. Gli altri servizi si indicano dalla porta:
e' un'indicazione, non un riconoscimento.

dissect(data, linktype) da' il riassunto per l'elenco e per il filtro; con
detail=True anche i livelli, con posizione e lunghezza di ogni campo nei byte
del pacchetto (l'esadecimale li evidenzia). Un pacchetto troncato o malformato
non solleva eccezioni: il dissettore si ferma dove finiscono i byte e lo scrive.

`learn` dice chi ha mandato il pacchetto (indirizzo, MAC) e i nomi annunciati
(DHCP, NetBIOS, mDNS, LLDP, I-Am BACnet): lo scanner IP li usa per mostrare i
dispositivi visti nel traffico. Solo chi manda un pacchetto esiste davvero: un
indirizzo cercato (ARP "chi ha", ping senza risposta) non e' un dispositivo.
"""
import functools
import ipaddress
import struct

from core import oui
from core.i18n import N_, tr
from core.modbus import MODBUS_EXCEPTION_NAMES, MODBUS_EXCEPTION_TEXT

LINKTYPE_NULL = 0
LINKTYPE_ETHERNET = 1
LINKTYPE_RAW = 101
LINKTYPE_IPV4 = 228
LINKTYPE_IPV6 = 229
LINKTYPES = (LINKTYPE_NULL, LINKTYPE_ETHERNET, LINKTYPE_RAW, LINKTYPE_IPV4, LINKTYPE_IPV6)

ETHERTYPES = {0x0800: "IPv4", 0x0806: "ARP", 0x86DD: "IPv6", 0x8100: "802.1Q", 0x88A8: "802.1ad",
              0x88CC: "LLDP", 0x8892: "PROFINET", 0x88A4: "EtherCAT", 0x88B8: "GOOSE", 0x88BA: "SV",
              0x888E: "EAPOL", 0x8847: "MPLS", 0x8863: "PPPoE", 0x8864: "PPPoE", 0x88F7: "PTP",
              0x893A: "IEEE 1905", 0x9000: "Loopback"}
IP_PROTOCOLS = {1: "ICMP", 2: "IGMP", 6: "TCP", 17: "UDP", 47: "GRE", 50: "ESP", 51: "AH", 58: "ICMPv6",
                89: "OSPF", 103: "PIM", 112: "VRRP", 132: "SCTP"}

# servizi riconosciuti solo dalla porta: (nome, parola del filtro)
TCP_PORTS = {20: ("FTP-DATA", "ftp"), 21: ("FTP", "ftp"), 22: ("SSH", "ssh"), 23: ("Telnet", "telnet"),
             25: ("SMTP", "smtp"), 53: ("DNS", "dns"), 80: ("HTTP", "http"), 102: ("S7comm", "s7comm"),
             110: ("POP3", "pop"), 135: ("MS-RPC", "dcerpc"), 139: ("NetBIOS", "nbss"), 143: ("IMAP", "imap"),
             389: ("LDAP", "ldap"), 443: ("TLS", "tls"), 445: ("SMB", "smb"), 1883: ("MQTT", "mqtt"),
             1911: ("Niagara Fox", "fox"), 2404: ("IEC 104", "iec104"), 3389: ("RDP", "rdp"),
             4840: ("OPC UA", "opcua"), 4911: ("Niagara Fox", "fox"), 5900: ("VNC", "vnc"),
             8080: ("HTTP", "http"), 8443: ("TLS", "tls"), 8883: ("MQTT", "mqtt"), 20000: ("DNP3", "dnp3"),
             44818: ("EtherNet/IP", "enip")}
UDP_PORTS = {69: ("TFTP", "tftp"), 161: ("SNMP", "snmp"), 162: ("SNMP", "snmp"), 500: ("IKE", "isakmp"),
             514: ("Syslog", "syslog"), 1812: ("RADIUS", "radius"), 2222: ("EtherNet/IP", "enip"),
             3702: ("WS-Discovery", "wsd"), 4500: ("IPsec", "isakmp"), 5060: ("SIP", "sip"),
             5683: ("CoAP", "coap"), 20000: ("DNP3", "dnp3"), 34964: ("PROFINET", "pn_io"),
             44818: ("EtherNet/IP", "enip")}

# parole dei protocolli per il filtro (oltre a quelle dei servizi qui sopra)
PROTOCOL_KEYS = {"eth", "vlan", "llc", "stp", "cdp", "arp", "ip", "ipv6", "icmp", "icmpv6", "igmp", "tcp", "udp",
                 "modbus", "bacnet", "dns", "mdns", "llmnr", "nbns", "dhcp", "ntp", "ssdp", "http", "tls", "ssh",
                 "lldp", "gre", "esp", "ospf", "vrrp", "pim", "sctp", "profinet", "ethercat", "goose", "sv",
                 "eapol", "mpls", "pppoe", "ptp"}
PROTOCOL_KEYS |= {key for _name, key in list(TCP_PORTS.values()) + list(UDP_PORTS.values())}

MODBUS_PORT = 502
BACNET_PORTS = range(47808, 47824)          # 0xBAC0 - 0xBACF

MODBUS_FUNCTIONS = {
    1: N_("Lettura coil"), 2: N_("Lettura discrete input"), 3: N_("Lettura holding register"),
    4: N_("Lettura input register"), 5: N_("Scrittura coil"), 6: N_("Scrittura holding register"),
    7: N_("Lettura dello stato di eccezione"), 8: N_("Diagnostica"), 11: N_("Contatore degli eventi"),
    15: N_("Scrittura coil multipli"), 16: N_("Scrittura holding register multipli"),
    17: N_("Identificativo dello slave"), 22: N_("Scrittura con maschera"),
    23: N_("Lettura e scrittura holding register"), 43: N_("Identificazione del dispositivo"),
}

BVLC_FUNCTIONS = {0x00: "BVLC-Result", 0x01: "Write-BDT", 0x02: "Read-BDT", 0x03: "Read-BDT-Ack",
                  0x04: "Forwarded-NPDU", 0x05: "Register-Foreign-Device", 0x06: "Read-FDT",
                  0x07: "Read-FDT-Ack", 0x08: "Delete-FDT-Entry", 0x09: "Distribute-Broadcast-To-Network",
                  0x0A: "Original-Unicast-NPDU", 0x0B: "Original-Broadcast-NPDU", 0x0C: "Secure-BVLL"}
BACNET_CONFIRMED = {0: "AcknowledgeAlarm", 1: "ConfirmedCOVNotification", 2: "ConfirmedEventNotification",
                    3: "GetAlarmSummary", 4: "GetEnrollmentSummary", 5: "SubscribeCOV", 6: "AtomicReadFile",
                    7: "AtomicWriteFile", 8: "AddListElement", 9: "RemoveListElement", 10: "CreateObject",
                    11: "DeleteObject", 12: "ReadProperty", 14: "ReadPropertyMultiple", 15: "WriteProperty",
                    16: "WritePropertyMultiple", 17: "DeviceCommunicationControl",
                    18: "ConfirmedPrivateTransfer", 19: "ConfirmedTextMessage", 20: "ReinitializeDevice",
                    21: "VT-Open", 22: "VT-Close", 23: "VT-Data", 26: "ReadRange", 27: "LifeSafetyOperation",
                    28: "SubscribeCOVProperty", 29: "GetEventInformation", 30: "SubscribeCOVPropertyMultiple",
                    31: "ConfirmedCOVNotificationMultiple"}
BACNET_UNCONFIRMED = {0: "I-Am", 1: "I-Have", 2: "UnconfirmedCOVNotification", 3: "UnconfirmedEventNotification",
                      4: "UnconfirmedPrivateTransfer", 5: "UnconfirmedTextMessage", 6: "TimeSynchronization",
                      7: "Who-Has", 8: "Who-Is", 9: "UTCTimeSynchronization", 10: "WriteGroup",
                      11: "UnconfirmedCOVNotificationMultiple"}
BACNET_NETWORK_MESSAGES = {0x00: "Who-Is-Router-To-Network", 0x01: "I-Am-Router-To-Network",
                           0x02: "I-Could-Be-Router-To-Network", 0x03: "Reject-Message-To-Network",
                           0x04: "Router-Busy-To-Network", 0x05: "Router-Available-To-Network",
                           0x06: "Initialize-Routing-Table", 0x07: "Initialize-Routing-Table-Ack",
                           0x08: "Establish-Connection-To-Network", 0x09: "Disconnect-Connection-To-Network",
                           0x12: "What-Is-Network-Number", 0x13: "Network-Number-Is"}

DNS_TYPES = {1: "A", 2: "NS", 5: "CNAME", 6: "SOA", 12: "PTR", 15: "MX", 16: "TXT", 28: "AAAA", 33: "SRV",
             41: "OPT", 47: "NSEC", 255: "ANY"}
DNS_RCODES = {1: "Format error", 2: "Server failure", 3: "No such name", 4: "Not implemented", 5: "Refused"}
DHCP_TYPES = {1: "Discover", 2: "Offer", 3: "Request", 4: "Decline", 5: "ACK", 6: "NAK", 7: "Release",
              8: "Inform"}
TLS_CONTENT = {20: "Change Cipher Spec", 21: "Alert", 22: "Handshake", 23: "Application Data"}
TLS_HANDSHAKE = {1: "Client Hello", 2: "Server Hello", 4: "New Session Ticket", 8: "Encrypted Extensions",
                 11: "Certificate", 12: "Server Key Exchange", 13: "Certificate Request",
                 14: "Server Hello Done", 15: "Certificate Verify", 16: "Client Key Exchange", 20: "Finished"}

ICMP_TYPES = {0: N_("Echo (ping) risposta"), 3: N_("Destinazione irraggiungibile"), 4: "Source quench",
              5: "Redirect", 8: N_("Echo (ping) richiesta"), 9: "Router advertisement",
              10: "Router solicitation", 11: N_("Tempo scaduto (TTL)"), 12: N_("Problema di parametri"),
              13: "Timestamp", 14: "Timestamp reply"}
ICMP_UNREACHABLE = {0: N_("rete irraggiungibile"), 1: N_("host irraggiungibile"),
                    2: N_("protocollo irraggiungibile"), 3: N_("porta irraggiungibile"),
                    4: N_("serve la frammentazione"), 9: N_("rete vietata"), 10: N_("host vietato"),
                    13: N_("vietato da un filtro")}
ICMPV6_TYPES = {1: N_("Destinazione irraggiungibile"), 2: "Packet too big", 3: N_("Tempo scaduto (TTL)"),
                4: N_("Problema di parametri"), 128: N_("Echo (ping) richiesta"), 129: N_("Echo (ping) risposta"),
                130: "Multicast Listener Query", 131: "Multicast Listener Report",
                132: "Multicast Listener Done", 133: "Router Solicitation", 134: "Router Advertisement",
                135: "Neighbor Solicitation", 136: "Neighbor Advertisement", 143: "Multicast Listener Report v2"}
TCP_FLAGS = ((0x001, "FIN"), (0x002, "SYN"), (0x004, "RST"), (0x008, "PSH"), (0x010, "ACK"), (0x020, "URG"),
             (0x040, "ECE"), (0x080, "CWR"), (0x100, "NS"))


class Truncated(Exception):
    """I byte finiscono prima del campo che si sta leggendo."""


class _Layer:
    __slots__ = ("title", "start", "length", "fields")

    def __init__(self, title, start, length):
        self.title, self.start, self.length, self.fields = title, start, length, []

    def field(self, name, value, start, length):
        self.fields.append((name, str(value), start, length))
        return self

    def end(self, stop):
        self.length = max(0, stop - self.start)


class _NoLayer:
    """Livello del riassunto: i campi del dettaglio non si tengono."""
    __slots__ = ()

    def field(self, *args):
        return self

    def end(self, stop):
        pass


_NO_LAYER = _NoLayer()


class Packet:
    """Cosa c'e' in un pacchetto: la riga dell'elenco, i valori per il filtro
    e, con detail=True, i livelli del dettaglio."""
    __slots__ = ("protocol", "key", "src", "dst", "info", "tone", "protos", "fields", "addrs", "learn", "tree")

    def __init__(self, detail=False):
        self.protocol = ""
        self.key = ""
        self.src = self.dst = ""
        self.info = ""
        self.tone = ""              # "" | "ot" (Modbus, BACnet) | "warning" | "error"
        self.protos = set()
        self.fields = {}
        self.addrs = set()          # indirizzi IP del pacchetto (anche quelli di ARP)
        self.learn = []             # (ip, mac, nome, mittente)
        self.tree = [] if detail else None

    def top(self, name, key, info=None):
        self.protocol, self.key = name, key
        if key:
            self.protos.add(key)
        if info is not None:
            self.info = info

    def layer(self, title, start, length):
        if self.tree is None:
            return _NO_LAYER
        layer = _Layer(title, start, length)
        self.tree.append(layer)
        return layer

    def text(self):
        """La riga come la si vede: il filtro cerca le parole qui."""
        return f"{self.src} {self.dst} {self.protocol} {self.info}"

    def warn(self, tone="warning"):
        if self.tone != "error":
            self.tone = tone


# ----------------------------------------------------------------- lettura dei byte
def _need(b, end):
    if len(b) < end:
        raise Truncated()


def _u16(b, o):
    _need(b, o + 2)
    return (b[o] << 8) | b[o + 1]


def _u32(b, o):
    _need(b, o + 4)
    return int.from_bytes(b[o:o + 4], "big")


def _mac(b, o):
    _need(b, o + 6)
    return ":".join(f"{x:02x}" for x in b[o:o + 6])


def _ip4(b, o):
    _need(b, o + 4)
    return f"{b[o]}.{b[o + 1]}.{b[o + 2]}.{b[o + 3]}"


def _ip6(b, o):
    _need(b, o + 16)
    return str(ipaddress.IPv6Address(bytes(b[o:o + 16])))


def _text(raw, limit=120):
    text = bytes(raw).decode("utf-8", "replace")
    text = "".join(ch if ch.isprintable() else " " for ch in text).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _first_line(raw, limit=120):
    return _text(bytes(raw).split(b"\r\n", 1)[0].split(b"\n", 1)[0], limit)


def _unicast4(ip):
    return ip not in ("0.0.0.0", "255.255.255.255") and not 224 <= int(ip.split(".", 1)[0]) <= 239


def mac_note(mac):
    if mac == "ff:ff:ff:ff:ff:ff":
        return " (broadcast)"
    return " (multicast)" if int(mac[:2], 16) & 1 else ""


def mac_detail(mac, note=""):
    """Il MAC nel dettaglio dei livelli con, fra parentesi, broadcast/multicast e il produttore
    della scheda (core/oui.py). Il dettaglio si chiede anche dal thread dell'interfaccia: il
    produttore c'e' solo se l'elenco e' gia' in memoria (lo carica la Cattura nel suo thread),
    mai una lettura del file da qui. Solo il testo del valore: posizione e lunghezza non cambiano."""
    parts = [note] if note else []
    if oui.ready():
        info = oui.describe(mac)
        if info["vendor"]:
            parts.append(info["vendor"])
        elif info["kind"] == oui.LOCAL:
            parts.append(tr("MAC casuale o virtuale"))
    return f"{mac} ({', '.join(parts)})" if parts else mac


# ----------------------------------------------------------------- ingresso
def dissect(data, linktype=LINKTYPE_ETHERNET, detail=False):
    """Il pacchetto `data` (bytes) catturato su un collegamento `linktype`."""
    p = Packet(detail)
    p.fields["frame.len"] = len(data)
    try:
        if linktype == LINKTYPE_ETHERNET:
            _ethernet(p, data, 0)
        elif linktype in (LINKTYPE_RAW, LINKTYPE_IPV4, LINKTYPE_IPV6):
            _need(data, 1)
            (_ipv6 if data[0] >> 4 == 6 else _ipv4)(p, data, 0)
        elif linktype == LINKTYPE_NULL:
            # famiglia dell'indirizzo nell'ordine dei byte di chi ha catturato
            _need(data, 4)
            family = int.from_bytes(data[:4], "little")
            if family > 0xFFFF:
                family = int.from_bytes(data[:4], "big")
            p.layer(tr("Loopback, famiglia {0}").format(family), 0, 4)
            (_ipv6 if family in (24, 28, 30) else _ipv4)(p, data, 4)
        else:
            p.top(tr("Sconosciuto"), "", tr("Collegamento di tipo {0} non riconosciuto").format(linktype))
    except (Truncated, IndexError, struct.error, ValueError):
        p.info = (p.info + " " if p.info else "") + tr("[troncato o malformato]")
        p.warn()
    if not p.protocol:
        p.top(tr("Sconosciuto"), "")
    return p


# ----------------------------------------------------------------- collegamento
def _ethernet(p, b, off):
    _need(b, off + 14)
    dst, src = _mac(b, off), _mac(b, off + 6)
    etype = _u16(b, off + 12)
    p.fields["eth.dst"], p.fields["eth.src"] = dst, src
    p.protos.add("eth")
    p.src, p.dst = src, dst
    layer = p.layer(tr("Ethernet II, da {0} a {1}").format(src, dst), off, 14)
    if p.tree is not None:                  # il produttore solo nel dettaglio, non nel riassunto
        layer.field(tr("Destinazione"), mac_detail(dst, mac_note(dst).strip(" ()")), off, 6)
        layer.field(tr("Origine"), mac_detail(src), off + 6, 6)
    pos = off + 12
    while etype in (0x8100, 0x88A8):
        tci = _u16(b, pos + 2)
        p.fields["vlan.id"] = tci & 0x0FFF
        p.protos.add("vlan")
        layer.field("VLAN", tr("{0} (priorità {1})").format(tci & 0x0FFF, tci >> 13), pos, 4)
        etype = _u16(b, pos + 4)
        pos += 4
    p.fields["eth.type"] = etype
    p.top("Ethernet", "eth", f"Ethertype 0x{etype:04x}")
    if etype <= 1500:                       # 802.3: lunghezza e LLC
        layer.field(tr("Lunghezza"), etype, pos, 2)
        layer.end(pos + 2)
        _llc(p, b, pos + 2, min(len(b), pos + 2 + etype))
        return
    name = ETHERTYPES.get(etype, "")
    layer.field(tr("Tipo"), f"{name} (0x{etype:04x})" if name else f"0x{etype:04x}", pos, 2)
    layer.end(pos + 2)
    pos += 2
    if etype == 0x0800:
        _ipv4(p, b, pos)
    elif etype == 0x86DD:
        _ipv6(p, b, pos)
    elif etype == 0x0806:
        _arp(p, b, pos)
    elif etype == 0x88CC:
        _lldp(p, b, pos)
    elif name:
        p.top(name, name.lower().replace(" ", ""), name)


def _llc(p, b, off, end):
    _need(b, off + 3)
    dsap, ssap, ctrl = b[off], b[off + 1], b[off + 2]
    layer = p.layer("LLC", off, 3)
    layer.field("DSAP", f"0x{dsap:02x}", off, 1).field("SSAP", f"0x{ssap:02x}", off + 1, 1)
    layer.field(tr("Controllo"), f"0x{ctrl:02x}", off + 2, 1)
    p.protos.add("llc")
    if dsap == 0x42 and ssap == 0x42:
        pos = off + 3
        _need(b, pos + 4)
        kind = b[pos + 3]
        text = {0x00: tr("configurazione"), 0x80: tr("cambio di topologia"), 0x02: "RSTP/MSTP"}.get(kind, f"0x{kind:02x}")
        info = f"Spanning Tree, BPDU {text}"
        stp = p.layer("Spanning Tree", pos, end - pos)
        stp.field(tr("Tipo di BPDU"), text, pos + 3, 1)
        if kind != 0x80 and end >= pos + 13:
            root = f"{_u16(b, pos + 5)}/{_mac(b, pos + 7)}"
            stp.field("Root", root, pos + 5, 8)
            info += f", root {root}"
        p.top("STP", "stp", info)
    elif dsap == 0xAA and ssap == 0xAA and end >= off + 8 and b[off + 3:off + 6] == b"\x00\x00\x0c" \
            and _u16(b, off + 6) == 0x2000:
        p.top("CDP", "cdp", "Cisco Discovery Protocol")
    else:
        p.top("LLC", "llc", f"DSAP 0x{dsap:02x}, SSAP 0x{ssap:02x}")


def _lldp(p, b, off):
    pos, items, mgmt = off, {}, ""
    layer = p.layer("LLDP", off, 0)
    names = {1: "Chassis ID", 2: "Port ID", 3: "TTL", 4: tr("Descrizione della porta"), 5: tr("Nome del sistema"),
             6: tr("Descrizione del sistema"), 7: tr("Funzioni"), 8: tr("Indirizzo di gestione")}
    while pos + 2 <= len(b):
        header = _u16(b, pos)
        kind, length = header >> 9, header & 0x1FF
        value = b[pos + 2:pos + 2 + length]
        if kind == 0:
            pos += 2
            break
        if kind in (1, 2) and value:
            sub = value[0]
            text = (":".join(f"{x:02x}" for x in value[1:7]) if sub in ((4,) if kind == 1 else (3,)) and len(value) == 7
                    else _text(value[1:]))
        elif kind == 3 and len(value) >= 2:
            text = f"{(value[0] << 8) | value[1]} s"
        elif kind == 8 and len(value) >= 6 and value[1] == 1:
            text = mgmt = f"{value[2]}.{value[3]}.{value[4]}.{value[5]}"
        elif kind == 7:
            text = value.hex()
        else:
            text = _text(value)
        items[kind] = text
        if kind in names:
            layer.field(names[kind], text, pos, 2 + length)
        pos += 2 + length
    layer.end(pos)
    system, port = items.get(5) or items.get(1, "?"), items.get(2) or items.get(4, "?")
    p.top("LLDP", "lldp", tr("LLDP: {0}, porta {1}").format(system, port))
    if mgmt and items.get(5):
        p.learn.append((mgmt, "", items[5], False))


def _arp(p, b, off):
    _need(b, off + 8)
    _htype, _ptype, hlen, plen, op = struct.unpack_from("!HHBBH", b, off)
    p.protos.add("arp")
    kinds = {1: tr("richiesta"), 2: tr("risposta")}
    layer = p.layer(f"ARP ({kinds.get(op, op)})", off, 8)
    layer.field(tr("Operazione"), f"{kinds.get(op, '?')} ({op})", off + 6, 2)
    if hlen != 6 or plen != 4:
        p.top("ARP", "arp", f"ARP {op}")
        return
    sha, spa, tha, tpa = _mac(b, off + 8), _ip4(b, off + 14), _mac(b, off + 18), _ip4(b, off + 24)
    detail = mac_detail if p.tree is not None else str
    layer.field(tr("MAC di chi manda"), detail(sha), off + 8, 6).field(tr("IP di chi manda"), spa, off + 14, 4)
    layer.field(tr("MAC cercato"), detail(tha), off + 18, 6).field(tr("IP cercato"), tpa, off + 24, 4)
    layer.end(off + 28)
    p.addrs.update((spa, tpa))
    p.fields["arp.src.ip"], p.fields["arp.dst.ip"] = spa, tpa
    if op == 1:
        if spa == "0.0.0.0":
            info = tr("Sonda ARP: chi ha {0}?").format(tpa)
        elif spa == tpa:
            info = tr("ARP gratuito: {0} è a {1}").format(spa, sha)
        else:
            info = tr("Chi ha {0}? Rispondere a {1}").format(tpa, spa)
    elif op == 2:
        info = tr("{0} è a {1}").format(spa, sha)
    else:
        info = f"ARP {op}"
    if spa != "0.0.0.0":
        p.learn.append((spa, sha, "", True))
    p.top("ARP", "arp", info)


# ----------------------------------------------------------------- rete
def _ipv4(p, b, off):
    _need(b, off + 20)
    ihl = (b[off] & 0x0F) * 4
    if b[off] >> 4 != 4 or ihl < 20:
        p.top("IPv4", "ip", tr("Intestazione IPv4 non valida"))
        p.warn()
        return
    _need(b, off + ihl)
    total, ident, frag = _u16(b, off + 2), _u16(b, off + 4), _u16(b, off + 6)
    ttl, proto = b[off + 8], b[off + 9]
    src, dst = _ip4(b, off + 12), _ip4(b, off + 16)
    end = min(len(b), off + total) if total >= ihl else len(b)       # senza il riempimento di Ethernet
    p.src, p.dst = src, dst
    p.addrs.update((src, dst))
    p.protos.add("ip")
    p.fields.update({"ip.src": src, "ip.dst": dst, "ip.ttl": ttl, "ip.proto": proto})
    name = IP_PROTOCOLS.get(proto, str(proto))
    layer = p.layer(tr("IPv4, da {0} a {1}").format(src, dst), off, ihl)
    layer.field(tr("Versione"), 4, off, 1).field(tr("Lunghezza dell'intestazione"), f"{ihl} byte", off, 1)
    layer.field("DSCP", b[off + 1] >> 2, off + 1, 1).field(tr("Lunghezza totale"), total, off + 2, 2)
    layer.field(tr("Identificazione"), f"0x{ident:04x} ({ident})", off + 4, 2)
    flags = [name for bit, name in ((0x4000, tr("non frammentare")), (0x2000, tr("altri frammenti"))) if frag & bit]
    layer.field(tr("Flag"), ", ".join(flags) or "—", off + 6, 1)
    layer.field(tr("Posizione del frammento"), (frag & 0x1FFF) * 8, off + 6, 2)
    layer.field("TTL", ttl, off + 8, 1).field(tr("Protocollo"), f"{name} ({proto})", off + 9, 1)
    layer.field("Checksum", f"0x{_u16(b, off + 10):04x}", off + 10, 2)
    layer.field(tr("Origine"), src, off + 12, 4).field(tr("Destinazione"), dst, off + 16, 4)
    if _unicast4(src):
        p.learn.append((src, p.fields.get("eth.src", ""), "", True))
    p.top("IPv4", "ip", name)
    if frag & 0x1FFF:
        p.info = tr("Frammento IP (posizione {0}, protocollo {1})").format((frag & 0x1FFF) * 8, name)
        return
    _transport(p, b, off + ihl, end, proto)
    if frag & 0x2000:
        p.info += " " + tr("[primo frammento]")


def _ipv6(p, b, off):
    _need(b, off + 40)
    if b[off] >> 4 != 6:
        p.top("IPv6", "ipv6", tr("Intestazione IPv6 non valida"))
        p.warn()
        return
    length, nxt, hops = _u16(b, off + 4), b[off + 6], b[off + 7]
    src, dst = _ip6(b, off + 8), _ip6(b, off + 24)
    end = min(len(b), off + 40 + length)
    p.src, p.dst = src, dst
    p.addrs.update((src, dst))
    p.protos.add("ipv6")
    p.fields.update({"ipv6.src": src, "ipv6.dst": dst})
    layer = p.layer(tr("IPv6, da {0} a {1}").format(src, dst), off, 40)
    layer.field(tr("Lunghezza del contenuto"), length, off + 4, 2)
    layer.field(tr("Intestazione successiva"), f"{IP_PROTOCOLS.get(nxt, '')} ({nxt})", off + 6, 1)
    layer.field(tr("Limite di salti"), hops, off + 7, 1)
    layer.field(tr("Origine"), src, off + 8, 16).field(tr("Destinazione"), dst, off + 24, 16)
    pos = off + 40
    while nxt in (0, 43, 60) and pos + 8 <= end:        # opzioni hop-by-hop, instradamento, destinazione
        size = (b[pos + 1] + 1) * 8
        layer.field(tr("Estensione"), {0: "Hop-by-hop", 43: "Routing", 60: "Destination"}[nxt], pos, size)
        nxt, pos = b[pos], pos + size
    layer.end(pos)
    p.top("IPv6", "ipv6", IP_PROTOCOLS.get(nxt, str(nxt)))
    if nxt == 44:
        p.info = tr("Frammento IPv6")
        return
    _transport(p, b, pos, end, nxt)


def _transport(p, b, off, end, proto):
    if proto == 6:
        _tcp(p, b, off, end)
    elif proto == 17:
        _udp(p, b, off, end)
    elif proto == 1:
        _icmp(p, b, off, end)
    elif proto == 58:
        _icmpv6(p, b, off, end)
    elif proto in IP_PROTOCOLS:
        name = IP_PROTOCOLS[proto]
        p.layer(name, off, end - off)
        p.top(name, name.lower(), name)


def _icmp(p, b, off, end):
    _need(b, off + 4)
    kind, code = b[off], b[off + 1]
    name = tr(ICMP_TYPES.get(kind, N_("Tipo {0}"))).format(kind)
    p.fields["icmp.type"] = kind
    layer = p.layer("ICMP", off, end - off)
    layer.field(tr("Tipo"), f"{name} ({kind})", off, 1).field(tr("Codice"), code, off + 1, 1)
    info = name
    if kind in (0, 8) and end >= off + 8:
        ident, seq = _u16(b, off + 4), _u16(b, off + 6)
        layer.field("ID", f"0x{ident:04x}", off + 4, 2).field(tr("Sequenza"), seq, off + 6, 2)
        info = f"{name} id=0x{ident:04x}, seq={seq}, ttl={p.fields.get('ip.ttl', '?')}"
    elif kind == 3:
        info = f"{name} ({tr(ICMP_UNREACHABLE.get(code, N_('codice {0}'))).format(code)})"
        p.warn()
        inner = off + 8                             # l'inizio del pacchetto che non e' arrivato
        if end >= inner + 20 and b[inner] >> 4 == 4:
            ihl = (b[inner] & 0x0F) * 4
            proto, target = b[inner + 9], _ip4(b, inner + 16)
            where = target
            if proto in (6, 17) and end >= inner + ihl + 4:
                where += f" {IP_PROTOCOLS[proto]} {_u16(b, inner + ihl + 2)}"
            info += " " + tr("per {0}").format(where)
    elif kind == 11:
        p.warn()
    p.top("ICMP", "icmp", info)


def _icmpv6(p, b, off, end):
    _need(b, off + 4)
    kind, code = b[off], b[off + 1]
    name = tr(ICMPV6_TYPES.get(kind, N_("Tipo {0}"))).format(kind)
    layer = p.layer("ICMPv6", off, end - off)
    layer.field(tr("Tipo"), f"{name} ({kind})", off, 1).field(tr("Codice"), code, off + 1, 1)
    info = name
    if kind in (135, 136) and end >= off + 24:
        target = _ip6(b, off + 8)
        layer.field(tr("Indirizzo cercato"), target, off + 8, 16)
        info = f"{name} {target}"
    elif kind in (128, 129) and end >= off + 8:
        info = f"{name} id=0x{_u16(b, off + 4):04x}, seq={_u16(b, off + 6)}"
    elif kind in (1, 3):
        p.warn()
    p.top("ICMPv6", "icmpv6", info)


# ----------------------------------------------------------------- trasporto
def _tcp(p, b, off, end):
    _need(b, off + 20)
    sport, dport, seq, ack = struct.unpack_from("!HHII", b, off)
    size = (b[off + 12] >> 4) * 4
    bits = ((b[off + 12] & 1) << 8) | b[off + 13]
    window = _u16(b, off + 14)
    flags = ", ".join(name for bit, name in TCP_FLAGS if bits & bit)
    start = off + max(20, size)
    length = max(0, end - start)
    p.fields.update({"tcp.srcport": sport, "tcp.dstport": dport, "tcp.flags": flags, "tcp.len": length,
                     "tcp.seq": seq, "tcp.ack": ack})
    p.protos.add("tcp")
    layer = p.layer(tr("TCP, porta {0} → {1}").format(sport, dport), off, max(20, size))
    layer.field(tr("Porta di origine"), sport, off, 2).field(tr("Porta di destinazione"), dport, off + 2, 2)
    layer.field(tr("Numero di sequenza"), seq, off + 4, 4).field(tr("Conferma"), ack, off + 8, 4)
    layer.field(tr("Lunghezza dell'intestazione"), f"{size} byte", off + 12, 1)
    layer.field(tr("Flag"), f"{flags or '—'} (0x{bits:03x})", off + 12, 2)
    layer.field(tr("Finestra"), window, off + 14, 2).field("Checksum", f"0x{_u16(b, off + 16):04x}", off + 16, 2)
    if size > 20:
        layer.field(tr("Opzioni"), f"{size - 20} byte", off + 20, size - 20)
    if size < 20:
        p.top("TCP", "tcp", tr("Intestazione TCP non valida"))
        p.warn()
        return
    if length:
        layer.field(tr("Dati"), f"{length} byte", start, length)
    p.top("TCP", "tcp", f"{sport} → {dport} [{flags}] Win={window} Len={length}")
    if bits & 0x004:
        p.warn()
    if length:
        _tcp_payload(p, b, start, end, sport, dport)


def _tcp_payload(p, b, start, end, sport, dport):
    data = b[start:min(end, start + 8)]
    if MODBUS_PORT in (sport, dport):
        _modbus(p, b, start, end, request=dport == MODBUS_PORT)
    elif data.startswith((b"GET ", b"POST ", b"PUT ", b"HEAD ", b"DELETE ", b"OPTIONS ", b"PATCH ", b"HTTP/1.")):
        line = _first_line(b[start:end])
        p.layer("HTTP", start, end - start).field(tr("Prima riga"), line, start, min(end - start, len(line)))
        p.top("HTTP", "http", line)
        if line.startswith("HTTP/1.") and line[9:10] in ("4", "5"):
            p.warn()
    elif len(data) >= 3 and data[0] in TLS_CONTENT and data[1] == 3 and data[2] <= 4:
        _tls(p, b, start, end)
    elif data.startswith(b"SSH-"):
        line = _first_line(b[start:end])
        p.layer("SSH", start, end - start).field(tr("Versione"), line, start, len(line))
        p.top("SSH", "ssh", line)
    else:
        _by_port(p, TCP_PORTS, sport, dport, end - start)


def _udp(p, b, off, end):
    _need(b, off + 8)
    sport, dport, length = _u16(b, off), _u16(b, off + 2), _u16(b, off + 4)
    stop = min(end, off + length) if length >= 8 else end
    size = max(0, stop - off - 8)
    p.fields.update({"udp.srcport": sport, "udp.dstport": dport, "udp.len": size})
    p.protos.add("udp")
    layer = p.layer(tr("UDP, porta {0} → {1}").format(sport, dport), off, 8)
    layer.field(tr("Porta di origine"), sport, off, 2).field(tr("Porta di destinazione"), dport, off + 2, 2)
    layer.field(tr("Lunghezza"), length, off + 4, 2).field("Checksum", f"0x{_u16(b, off + 6):04x}", off + 6, 2)
    p.top("UDP", "udp", f"{sport} → {dport} Len={size}")
    start = off + 8
    if not size:
        return
    ports = (sport, dport)
    if (sport in BACNET_PORTS or dport in BACNET_PORTS) and b[start] == 0x81:
        _bacnet(p, b, start, stop)
    elif 53 in ports:
        _dns(p, b, start, stop, "DNS", "dns")
    elif 5353 in ports:
        _dns(p, b, start, stop, "mDNS", "mdns")
    elif 5355 in ports:
        _dns(p, b, start, stop, "LLMNR", "llmnr")
    elif 137 in ports:
        _nbns(p, b, start, stop)
    elif 67 in ports or 68 in ports:
        _dhcp(p, b, start, stop)
    elif 123 in ports:
        _ntp(p, b, start, stop)
    elif 1900 in ports:
        line = _first_line(b[start:stop])
        p.layer("SSDP", start, stop - start).field(tr("Prima riga"), line, start, len(line))
        p.top("SSDP", "ssdp", line)
    elif 514 in ports:
        text = _text(b[start:stop])
        p.layer("Syslog", start, stop - start).field(tr("Messaggio"), text, start, stop - start)
        p.top("Syslog", "syslog", text)
    elif MODBUS_PORT in ports:
        _modbus(p, b, start, stop, request=dport == MODBUS_PORT)
    else:
        _by_port(p, UDP_PORTS, sport, dport, size)


def _by_port(p, table, sport, dport, size):
    port = dport if dport in table else sport if sport in table else None
    if port is None:
        return
    name, key = table[port]
    p.top(name, key, f"{name}: {sport} → {dport} Len={size}")


# ----------------------------------------------------------------- Modbus/TCP
def modbus_function(fc):
    return tr(MODBUS_FUNCTIONS[fc]) if fc in MODBUS_FUNCTIONS else tr("Funzione {0}").format(fc)


def _modbus(p, b, off, end, request):
    if end - off < 8:
        return
    tid, pid, length, unit, fc = struct.unpack_from("!HHHBB", b, off)
    if pid != 0 or length < 2:
        return
    stop = min(end, off + 6 + length)
    function = fc & 0x7F
    name = modbus_function(function)
    p.protos.add("modbus")
    p.fields.update({"modbus.tid": tid, "modbus.unit": unit, "modbus.func": function})
    layer = p.layer(f"Modbus/TCP, {tr('richiesta') if request else tr('risposta')}: {name}", off, stop - off)
    layer.field(tr("Transazione"), tid, off, 2).field(tr("Protocollo"), pid, off + 2, 2)
    layer.field(tr("Lunghezza"), length, off + 4, 2).field(tr("Unità (slave)"), unit, off + 6, 1)
    layer.field(tr("Funzione"), f"{name} (FC{function:02d})", off + 7, 1)
    pdu = off + 8
    tag = f"[FC{function:02d}, T{tid}]"
    if fc & 0x80:
        code = b[pdu] if pdu < stop else 0
        text = tr(MODBUS_EXCEPTION_TEXT.get(code, N_("risposta di errore non standard")))
        layer.field(tr("Eccezione"), f"{code:02d} {MODBUS_EXCEPTION_NAMES.get(code, '')}".strip(), pdu, 1)
        p.fields["modbus.exception"] = code
        info = tr("Eccezione {0:02d}, unità {1}, {2}: {3}").format(code, unit, name.lower(), text) + " " + tag
        p.top("Modbus/TCP", "modbus", info)
        p.tone = "error"
        return
    info = tr("{0}, unità {1}").format(name if request else tr("Risposta a {0}").format(name.lower()), unit)
    if request and function in (1, 2, 3, 4, 15, 16, 23) and stop >= pdu + 4:
        addr, qty = _u16(b, pdu), _u16(b, pdu + 2)
        layer.field(tr("Indirizzo (offset)"), addr, pdu, 2).field(tr("Quantità"), qty, pdu + 2, 2)
        info += ": " + tr("offset {0}, quantità {1}").format(addr, qty)
        if function == 16 and stop >= pdu + 5:
            values = [_u16(b, pdu + 5 + 2 * i) for i in range(min(qty, (stop - pdu - 5) // 2))]
            for i, value in enumerate(values):
                layer.field(tr("Registro {0}").format(addr + i), f"{value} (0x{value:04x})", pdu + 5 + 2 * i, 2)
            info += " = " + _short_list(values)
    elif function in (5, 6) and stop >= pdu + 4:
        addr, value = _u16(b, pdu), _u16(b, pdu + 2)
        shown = ("ON" if value == 0xFF00 else "OFF" if value == 0 else f"0x{value:04x}") if function == 5 else str(value)
        layer.field(tr("Indirizzo (offset)"), addr, pdu, 2).field(tr("Valore"), shown, pdu + 2, 2)
        info += ": " + tr("offset {0} = {1}").format(addr, shown)
    elif not request and function in (1, 2, 3, 4, 23) and stop > pdu:
        count = b[pdu]
        layer.field(tr("Byte di dati"), count, pdu, 1)
        if function in (3, 4, 23):
            values = [_u16(b, pdu + 1 + 2 * i) for i in range(min(count, stop - pdu - 1) // 2)]
            for i, value in enumerate(values):
                layer.field(tr("Registro {0}").format(i), f"{value} (0x{value:04x})", pdu + 1 + 2 * i, 2)
            info += ": " + tr("{0} registri").format(len(values)) + (" = " + _short_list(values) if values else "")
        else:
            data = b[pdu + 1:min(stop, pdu + 1 + count)]
            bits = [(byte >> i) & 1 for byte in data for i in range(8)]
            layer.field(tr("Bit"), "".join(map(str, bits[:64])), pdu + 1, len(data))
            info += ": " + tr("{0} byte di bit").format(count)
    elif not request and function in (15, 16) and stop >= pdu + 4:
        addr, qty = _u16(b, pdu), _u16(b, pdu + 2)
        layer.field(tr("Indirizzo (offset)"), addr, pdu, 2).field(tr("Quantità"), qty, pdu + 2, 2)
        info += ": " + tr("offset {0}, quantità {1}").format(addr, qty)
    extra = 0
    pos = stop
    while pos + 8 <= end and _u16(b, pos + 2) == 0 and _u16(b, pos + 4) >= 2:     # altri messaggi nello stesso segmento
        extra += 1
        pos += 6 + _u16(b, pos + 4)
    if extra:
        info += " " + tr("(e altri {0} messaggi)").format(extra)
    p.top("Modbus/TCP", "modbus", f"{info} {tag}")
    p.tone = "ot"


def _short_list(values, limit=8):
    shown = ", ".join(map(str, values[:limit]))
    return shown + (" …" if len(values) > limit else "")


# ----------------------------------------------------------------- BACnet/IP
@functools.lru_cache(maxsize=None)
def _bacnet_name(kind, number):
    """Nome standard (analog-input, present-value, ...) dalle tabelle di BACpypes3."""
    try:
        if kind == "object":
            from bacpypes3.primitivedata import ObjectType as enum
        else:
            from bacpypes3 import basetypes
            enum = getattr(basetypes, {"property": "PropertyIdentifier", "class": "ErrorClass", "code": "ErrorCode",
                                       "reject": "RejectReason", "abort": "AbortReason"}[kind])
        return str(enum(number))
    except Exception:
        return str(number)


def object_text(value):
    return f"{_bacnet_name('object', value >> 22)},{value & 0x3FFFFF}"


def _tag(b, pos):
    """Un tag BACnet: (numero, di contesto, lunghezza o valore, inizio dei dati, fine)."""
    _need(b, pos + 1)
    first = b[pos]
    number, context, lvt = first >> 4, bool(first & 0x08), first & 0x07
    pos += 1
    if number == 15:
        _need(b, pos + 1)
        number, pos = b[pos], pos + 1
    if context and lvt in (6, 7):                    # apertura e chiusura
        return number, context, lvt, pos, pos
    if lvt == 5:
        _need(b, pos + 1)
        lvt, pos = b[pos], pos + 1
        if lvt == 254:
            lvt, pos = _u16(b, pos), pos + 2
        elif lvt == 255:
            lvt, pos = _u32(b, pos), pos + 4
    if not context and number == 1:                  # booleano: il valore e' nella lunghezza
        return number, context, lvt, pos, pos
    _need(b, pos + lvt)
    return number, context, lvt, pos, pos + lvt


def _tags(b, pos, end, limit=64):
    """I tag di primo livello di un servizio; quelli fra apertura e chiusura hanno depth > 0."""
    out, depth = [], 0
    while pos < end and len(out) < limit:
        number, context, lvt, start, stop = _tag(b, pos)
        if context and lvt == 7:
            depth -= 1
        out.append((depth, number, context, lvt, start, stop))
        if context and lvt == 6:
            depth += 1
        pos = stop
    return out


def _unsigned(b, start, stop):
    return int.from_bytes(b[start:stop], "big") if stop > start else 0


def _app_value(b, number, lvt, start, stop):
    """Valore di un tag applicativo, come testo."""
    if number == 0:
        return "null"
    if number == 1:
        return "true" if lvt else "false"
    if number in (2, 9):
        return str(_unsigned(b, start, stop))
    if number == 3:
        return str(int.from_bytes(b[start:stop], "big", signed=True))
    if number == 4 and stop - start == 4:
        return f"{struct.unpack('>f', bytes(b[start:stop]))[0]:.6g}"
    if number == 5 and stop - start == 8:
        return f"{struct.unpack('>d', bytes(b[start:stop]))[0]:.10g}"
    if number == 7 and stop > start:
        return '"' + _text(b[start + 1:stop], 60) + '"'
    if number == 8 and stop > start:
        unused = b[start]
        bits = "".join(f"{byte:08b}" for byte in b[start + 1:stop])
        return bits[:len(bits) - unused] if unused < 8 else bits
    if number == 10 and stop - start == 4:
        y, m, d = b[start], b[start + 1], b[start + 2]
        return f"{'*' if y == 255 else y + 1900}-{'*' if m == 255 else f'{m:02d}'}-{'*' if d == 255 else f'{d:02d}'}"
    if number == 11 and stop - start == 4:
        return ":".join("*" if x == 255 else f"{x:02d}" for x in b[start:start + 3])
    if number == 12 and stop - start == 4:
        return object_text(_u32(b, start))
    return bytes(b[start:stop]).hex()


def _bacnet(p, b, off, end):
    _need(b, off + 4)
    function, length = b[off + 1], _u16(b, off + 2)
    name = BVLC_FUNCTIONS.get(function, f"BVLC 0x{function:02x}")
    stop = min(end, off + length) if length >= 4 else end
    p.protos.add("bacnet")
    p.fields["bacnet.bvlc"] = name
    layer = p.layer("BACnet/IP (BVLC)", off, 4)
    layer.field(tr("Tipo"), "BACnet/IP (0x81)", off, 1).field(tr("Funzione"), name, off + 1, 1)
    layer.field(tr("Lunghezza"), length, off + 2, 2)
    pos = off + 4
    p.top("BACnet/IP", "bacnet", name)
    p.tone = "ot"
    if function == 0x04 and stop >= pos + 6:
        origin = f"{_ip4(b, pos)}:{_u16(b, pos + 4)}"
        layer.field(tr("Mandato da"), origin, pos, 6)
        pos += 6
    layer.end(pos)
    if function == 0x00 and stop >= pos + 2:
        code = _u16(b, pos)
        p.info = f"BVLC-Result: {code}" + ("" if code == 0 else " " + tr("(rifiutato)"))
        if code:
            p.tone = "error"
    elif function == 0x05 and stop >= pos + 2:
        p.info = f"{name}, TTL {_u16(b, pos)} s"
    elif function in (0x04, 0x09, 0x0A, 0x0B):
        _npdu(p, b, pos, stop)


def _npdu(p, b, off, end):
    _need(b, off + 2)
    control = b[off + 1]
    pos = off + 2
    layer = p.layer("BACnet NPDU", off, 0)
    layer.field(tr("Versione"), b[off], off, 1).field(tr("Controllo"), f"0x{control:02x}", off + 1, 1)
    if control & 0x20:
        dnet, dlen = _u16(b, pos), b[pos + 2]
        layer.field(tr("Rete di destinazione"), "65535 (broadcast)" if dnet == 0xFFFF else dnet, pos, 2)
        p.fields["bacnet.dnet"] = dnet
        pos += 3 + dlen
    if control & 0x08:
        snet, slen = _u16(b, pos), b[pos + 2]
        layer.field(tr("Rete di origine"), snet, pos, 2)
        layer.field(tr("Indirizzo di origine"), bytes(b[pos + 3:pos + 3 + slen]).hex(), pos + 3, slen)
        p.fields["bacnet.snet"] = snet
        pos += 3 + slen
    if control & 0x20:
        layer.field(tr("Salti rimasti"), b[pos], pos, 1)
        pos += 1
    layer.end(pos)
    if control & 0x80:
        _need(b, pos + 1)
        kind = b[pos]
        name = BACNET_NETWORK_MESSAGES.get(kind, f"0x{kind:02x}")
        networks = [_u16(b, q) for q in range(pos + 1, end - 1, 2)] if kind in (0x01, 0x00) else []
        info = name + (" " + ", ".join(map(str, networks[:12])) if networks else "")
        p.layer(tr("Messaggio di rete: {0}").format(name), pos, end - pos)
        p.top("BACnet NPDU", "bacnet", info)
        p.tone = "ot"
        return
    _apdu(p, b, pos, end)


def _apdu(p, b, off, end):
    _need(b, off + 2)
    kind = b[off] >> 4
    invoke, info, service = None, "", ""
    if kind == 0:                                           # richiesta confermata
        segmented = b[off] & 0x08
        invoke = b[off + 2]
        pos = off + 3 + (2 if segmented else 0)
        _need(b, pos + 1)
        service = BACNET_CONFIRMED.get(b[pos], tr("servizio {0}").format(b[pos]))
        info = f"{service} [{invoke}] " + _service(p, b, b[pos], pos + 1, end, confirmed=True, ack=False)
        header = pos + 1 - off
    elif kind == 1:                                         # richiesta non confermata
        service = BACNET_UNCONFIRMED.get(b[off + 1], tr("servizio {0}").format(b[off + 1]))
        info = f"{service} " + _service(p, b, b[off + 1], off + 2, end, confirmed=False, ack=False)
        header = 2
    elif kind == 2:                                         # SimpleACK
        _need(b, off + 3)
        invoke, service = b[off + 1], BACNET_CONFIRMED.get(b[off + 2], str(b[off + 2]))
        info = f"SimpleACK {service} [{invoke}]"
        header = 3
    elif kind == 3:                                         # ComplexACK
        segmented = b[off] & 0x08
        invoke = b[off + 1]
        pos = off + 2 + (2 if segmented else 0)
        _need(b, pos + 1)
        service = BACNET_CONFIRMED.get(b[pos], str(b[pos]))
        info = f"{service} ACK [{invoke}] " + _service(p, b, b[pos], pos + 1, end, confirmed=True, ack=True)
        header = pos + 1 - off
    elif kind == 4:
        invoke = b[off + 1]
        info, header = f"SegmentACK [{invoke}]", 2
    elif kind == 5:                                         # Error
        _need(b, off + 3)
        invoke, service = b[off + 1], BACNET_CONFIRMED.get(b[off + 2], str(b[off + 2]))
        values = [_unsigned(b, start, stop) for _d, number, context, _l, start, stop in _tags(b, off + 3, end)
                  if not context and number == 9]
        reason = (f"{_bacnet_name('class', values[0])}: {_bacnet_name('code', values[1])}"
                  if len(values) >= 2 else "")
        info = f"Error {service} [{invoke}] {reason}"
        p.tone = "error"
        header = 3
    elif kind in (6, 7):                                    # Reject, Abort
        _need(b, off + 3)
        invoke = b[off + 1]
        word = "Reject" if kind == 6 else "Abort"
        info = f"{word} [{invoke}] {_bacnet_name('reject' if kind == 6 else 'abort', b[off + 2])}"
        p.tone = "error"
        header = 3
    else:
        info, header = f"APDU {kind}", 1
    apdu = p.layer(f"BACnet APDU: {info.strip()}", off, end - off)
    apdu.field(tr("Tipo"), ("Confirmed-REQ", "Unconfirmed-REQ", "SimpleACK", "ComplexACK", "SegmentACK", "Error",
                            "Reject", "Abort")[kind] if kind < 8 else kind, off, 1)
    if invoke is not None:
        p.fields["bacnet.invoke"] = invoke
        apdu.field("Invoke ID", invoke, off + (2 if kind == 0 else 1), 1)
    if service:
        p.fields["bacnet.service"] = service
        apdu.field(tr("Servizio"), service, off + header - 1, 1)
    p.top("BACnet", "bacnet", info.strip())
    if p.tone != "error":
        p.tone = "ot"


def _service(p, b, choice, pos, end, confirmed, ack):
    """I parametri principali di un servizio, in una riga: oggetto, proprieta', valore."""
    tags = _tags(b, pos, end)
    top = [t for t in tags if t[0] == 0]
    context = {number: (start, stop, lvt) for _d, number, is_ctx, lvt, start, stop in top if is_ctx and lvt not in (6, 7)}

    def ctx_object(n):
        return object_text(_unsigned(b, *context[n][:2])) if n in context and context[n][2] == 4 else ""

    def ctx_property(n):
        return _bacnet_name("property", _unsigned(b, *context[n][:2])) if n in context else ""

    def first_value(after):
        """Il primo valore dentro l'apertura [after]."""
        inside = False
        for depth, number, is_ctx, lvt, start, stop in tags:
            if is_ctx and lvt == 6 and number == after and depth == 0:
                inside = True
            elif inside and not is_ctx:
                return _app_value(b, number, lvt, start, stop)
            elif inside and is_ctx and lvt == 7 and depth == 0:
                break
        return ""

    if not confirmed:
        if choice == 0:                                     # I-Am
            values = [(number, start, stop, lvt) for _d, number, is_ctx, lvt, start, stop in top if not is_ctx]
            if values and values[0][0] == 12:
                instance = _u32(b, values[0][1]) & 0x3FFFFF
                p.fields["bacnet.instance"] = instance
                vendor = _unsigned(b, values[3][1], values[3][2]) if len(values) >= 4 else None
                if p.fields.get("ip.src"):
                    p.learn.append((p.fields["ip.src"], "", f"device,{instance}", False))
                return f"device,{instance}" + (f", vendor {vendor}" if vendor is not None else "")
            return ""
        if choice == 8:                                     # Who-Is
            if 0 in context and 1 in context:
                return f"{_unsigned(b, *context[0][:2])}–{_unsigned(b, *context[1][:2])}"
            return ""
        if choice == 7:                                     # Who-Has
            if 2 in context:
                return ctx_object(2)
            if 3 in context:
                return '"' + _text(b[context[3][0] + 1:context[3][1]], 60) + '"'
            return ""
        if choice == 1:                                     # I-Have: dispositivo, oggetto, nome
            values = [(number, lvt, start, stop) for _d, number, is_ctx, lvt, start, stop in top if not is_ctx]
            if len(values) >= 3 and values[1][0] == 12:
                return f"{object_text(_u32(b, values[1][2]))} {_app_value(b, *values[2])}"
            return ""
        if choice == 2:                                     # COV non confermata
            return ctx_object(2)
        if choice in (6, 9):                                # sincronizzazione dell'ora
            values = [_app_value(b, number, lvt, start, stop) for _d, number, is_ctx, lvt, start, stop in top
                      if not is_ctx]
            return " ".join(values[:2])
        return ""
    if choice in (12, 15, 26):                              # ReadProperty, WriteProperty, ReadRange
        text = " ".join(x for x in (ctx_object(0), ctx_property(1)) if x)
        if 2 in context:
            text += f"[{_unsigned(b, *context[2][:2])}]"
        value = first_value(3) if (choice == 15 or (ack and choice == 12)) else ""
        if value:
            text += f" = {value}"
        if choice == 15 and 4 in context:
            text += " " + tr("(priorità {0})").format(_unsigned(b, *context[4][:2]))
        return text
    if choice == 14:                                        # ReadPropertyMultiple
        objects = [object_text(_unsigned(b, start, stop)) for depth, number, is_ctx, lvt, start, stop in tags
                   if depth == 0 and is_ctx and number == 0 and lvt == 4]
        return ", ".join(objects[:4]) + (" …" if len(objects) > 4 else "")
    if choice in (5, 28, 1):                                # SubscribeCOV, COV confermata
        return ctx_object(1 if choice != 1 else 2)
    if choice in (6, 7, 10, 11):                            # file, oggetti
        return ctx_object(0) or next((object_text(_unsigned(b, start, stop)) for _d, number, is_ctx, lvt, start, stop
                                      in top if not is_ctx and number == 12), "")
    return ""


# ----------------------------------------------------------------- servizi su UDP
def _dns_name(b, pos, base, end):
    """Un nome DNS con la compressione; restituisce (nome, posizione dopo il nome)."""
    labels, jumps, after = [], 0, None
    while True:
        _need(b, pos + 1)
        length = b[pos]
        if length == 0:
            pos += 1
            break
        if length & 0xC0 == 0xC0:
            _need(b, pos + 2)
            if after is None:
                after = pos + 2
            pos = base + (((length & 0x3F) << 8) | b[pos + 1])
            jumps += 1
            if jumps > 32 or pos >= end:
                raise ValueError("DNS loop")
            continue
        _need(b, pos + 1 + length)
        labels.append(bytes(b[pos + 1:pos + 1 + length]).decode("utf-8", "replace"))
        pos += 1 + length
        if len(labels) > 64:
            raise ValueError("DNS name")
    return ".".join(labels) or "<root>", after if after is not None else pos


def _dns(p, b, off, end, name, key):
    _need(b, off + 12)
    ident, flags, questions, answers, _ns, _ar = struct.unpack_from("!6H", b, off)
    response, rcode = flags >> 15, flags & 0x0F
    layer = p.layer(name, off, end - off)
    layer.field("ID", f"0x{ident:04x}", off, 2)
    layer.field(tr("Tipo"), tr("risposta") if response else tr("domanda"), off + 2, 2)
    layer.field(tr("Domande / risposte"), f"{questions} / {answers}", off + 4, 4)
    pos, query, qtype = off + 12, "", ""
    if questions:
        start = pos
        query, pos = _dns_name(b, pos, off, end)
        qtype = DNS_TYPES.get(_u16(b, pos), str(_u16(b, pos)))
        pos += 4
        layer.field(tr("Domanda"), f"{query} {qtype}", start, pos - start)
        p.fields["dns.qry.name"] = query
    found = []
    for _ in range(min(answers, 8) if response else 0):
        start = pos
        owner, pos = _dns_name(b, pos, off, end)
        _need(b, pos + 10)
        rtype, _rclass, ttl, size = struct.unpack_from("!HHIH", b, pos)
        data = pos + 10
        pos = data + size
        _need(b, pos)
        if rtype == 1 and size == 4:
            value = _ip4(b, data)
            if key in ("mdns", "llmnr") or owner.endswith(".local"):
                p.learn.append((value, "", owner.removesuffix(".local"), False))
        elif rtype == 28 and size == 16:
            value = _ip6(b, data)
        elif rtype in (2, 5, 12):
            value = _dns_name(b, data, off, end)[0]
        else:
            value = f"{size} byte"
        text = f"{DNS_TYPES.get(rtype, rtype)} {value}"
        found.append(text)
        layer.field(tr("Risposta"), f"{owner} {text} (TTL {ttl} s)", start, pos - start)
    head = tr("Risposta") if response else tr("Domanda")
    info = f"{head} 0x{ident:04x} {qtype} {query}".rstrip()
    if found:
        info += " " + " ".join(found[:3])
    if response and rcode:
        info += " " + DNS_RCODES.get(rcode, f"rcode {rcode}")
        p.warn()
    p.top(name, key, info)


def _netbios_name(b, pos):
    _need(b, pos + 34)
    if b[pos] != 32:
        raise ValueError("NetBIOS")
    raw = b[pos + 1:pos + 33]
    chars = bytes(((raw[i] - 65) << 4) | (raw[i + 1] - 65) for i in range(0, 32, 2))
    return chars[:15].decode("latin-1", "replace").rstrip(), chars[15]


def _nbns(p, b, off, end):
    _need(b, off + 12)
    ident, flags, questions, answers = struct.unpack_from("!4H", b, off)
    response, opcode = flags >> 15, (flags >> 11) & 0x0F
    name, suffix = _netbios_name(b, off + 12) if (questions or answers) else ("", 0)
    kinds = {0: tr("Richiesta del nome"), 5: tr("Registrazione del nome"), 6: tr("Rilascio del nome"),
             8: tr("Rinnovo del nome"), 9: tr("Rinnovo del nome")}
    what = kinds.get(opcode, f"opcode {opcode}")
    info = f"{what} {name}<{suffix:02x}>" + (" " + tr("(risposta)") if response else "")
    layer = p.layer("NetBIOS Name Service", off, end - off)
    layer.field("ID", f"0x{ident:04x}", off, 2).field(tr("Operazione"), what, off + 2, 2)
    layer.field(tr("Nome"), f"{name}<{suffix:02x}>", off + 12, 34)
    src = p.fields.get("ip.src", "")
    if name and suffix in (0x00, 0x20) and src and opcode in (5, 8, 9) and not response:
        p.learn.append((src, "", name, False))
    elif name and response and answers and end >= off + 12 + 34 + 16:
        data = off + 12 + 34 + 10                           # dopo tipo, classe, TTL e lunghezza
        if _u16(b, data - 2) >= 6:                          # flag (2 byte) e indirizzo
            ip = _ip4(b, data + 2)
            p.learn.append((ip, "", name, False))
            info += f" {ip}"
    p.top("NBNS", "nbns", info)


def _dhcp(p, b, off, end):
    _need(b, off + 240)
    hlen, xid = b[off + 2], _u32(b, off + 4)
    ciaddr, yiaddr = _ip4(b, off + 12), _ip4(b, off + 16)
    mac = _mac(b, off + 28) if hlen == 6 else ""
    layer = p.layer("DHCP", off, end - off)
    layer.field(tr("Transazione"), f"0x{xid:08x}", off + 4, 4)
    layer.field(tr("IP del client"), ciaddr, off + 12, 4).field(tr("IP assegnato"), yiaddr, off + 16, 4)
    if mac:
        layer.field(tr("MAC del client"), mac_detail(mac) if p.tree is not None else mac, off + 28, 6)
    if _u32(b, off + 236) != 0x63825363:
        p.top("BOOTP", "dhcp", f"BOOTP 0x{xid:08x}")
        return
    pos, options = off + 240, {}
    while pos < end:
        code = b[pos]
        if code == 0:
            pos += 1
            continue
        if code == 255 or pos + 2 > end:
            break
        size = b[pos + 1]
        value = b[pos + 2:pos + 2 + size]
        options[code] = value
        names = {53: tr("Tipo di messaggio"), 12: tr("Nome host"), 50: tr("IP richiesto"), 54: tr("Server"),
                 60: tr("Classe del fornitore"), 51: tr("Durata del prestito"), 1: tr("Maschera"), 3: "Gateway",
                 6: "DNS"}
        if code in names:
            if code == 53 and value:
                shown = DHCP_TYPES.get(value[0], value[0])
            elif code in (50, 54, 1, 3, 6) and len(value) >= 4:
                shown = ", ".join(f"{value[i]}.{value[i + 1]}.{value[i + 2]}.{value[i + 3]}"
                                  for i in range(0, len(value) - 3, 4))
            elif code == 51 and len(value) == 4:
                shown = f"{int.from_bytes(value, 'big')} s"
            else:
                shown = _text(value, 60)
            layer.field(names[code], shown, pos, 2 + size)
        pos += 2 + size
    kind = DHCP_TYPES.get(options.get(53, b"\x00")[0] if options.get(53) else 0, "")
    host = _text(options[12], 60) if 12 in options else ""
    p.fields["dhcp.hostname"] = host
    info = f"DHCP {kind or '?'} - {tr('transazione')} 0x{xid:08x}" + (f" ({host})" if host else "")
    ip = yiaddr if yiaddr != "0.0.0.0" else ciaddr if ciaddr != "0.0.0.0" else \
        (".".join(map(str, options[50][:4])) if len(options.get(50, b"")) == 4 else "")
    if ip:
        info += f" {ip}"
    if host and ip and ip != "0.0.0.0":
        p.learn.append((ip, mac, host, False))
    p.top("DHCP", "dhcp", info)
    if kind == "NAK":
        p.warn()


def _ntp(p, b, off, end):
    _need(b, off + 2)
    version, mode, stratum = (b[off] >> 3) & 7, b[off] & 7, b[off + 1]
    modes = {1: "symmetric active", 2: "symmetric passive", 3: "client", 4: "server", 5: "broadcast"}
    layer = p.layer("NTP", off, end - off)
    layer.field(tr("Versione"), version, off, 1).field(tr("Modo"), modes.get(mode, mode), off, 1)
    layer.field("Stratum", stratum, off + 1, 1)
    p.top("NTP", "ntp", tr("NTP versione {0}, {1}").format(version, modes.get(mode, mode)))


def _tls(p, b, off, end):
    pos, parts = off, []
    while pos + 5 <= end and len(parts) < 4:
        kind, version, length = b[pos], _u16(b, pos + 1), _u16(b, pos + 3)
        if kind not in TLS_CONTENT:
            break
        text = TLS_CONTENT[kind]
        if kind == 22 and pos + 6 <= end:
            handshake = b[pos + 5]
            text = TLS_HANDSHAKE.get(handshake, "Encrypted Handshake Message" if length and parts else text)
            if handshake == 1:
                sni = _tls_sni(b, pos + 9, min(end, pos + 5 + length))
                if sni:
                    p.fields["tls.sni"] = sni
                    text += f" (SNI={sni})"
        p.layer(f"TLS: {text}", pos, min(end, pos + 5 + length) - pos) \
            .field(tr("Tipo"), TLS_CONTENT[kind], pos, 1).field(tr("Versione"), f"0x{version:04x}", pos + 1, 2) \
            .field(tr("Lunghezza"), length, pos + 3, 2)
        parts.append(text)
        pos += 5 + length
    if parts:
        p.top("TLS", "tls", ", ".join(dict.fromkeys(parts)))
        if "Alert" in parts:
            p.warn()


def _tls_sni(b, pos, end):
    try:
        pos += 2 + 32                                        # versione, casuale
        pos += 1 + b[pos]                                    # id di sessione
        pos += 2 + _u16(b, pos)                              # cifrari
        pos += 1 + b[pos]                                    # compressione
        stop = min(end, pos + 2 + _u16(b, pos))
        pos += 2
        while pos + 4 <= stop:
            kind, size = _u16(b, pos), _u16(b, pos + 2)
            if kind == 0 and size >= 5:
                length = _u16(b, pos + 7)
                return bytes(b[pos + 9:pos + 9 + length]).decode("ascii", "replace")
            pos += 4 + size
    except (Truncated, IndexError):
        pass
    return ""
