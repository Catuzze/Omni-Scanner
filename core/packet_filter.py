"""Filtro di visualizzazione della cattura (7.4), con la sintassi classica dei
filtri di visualizzazione, per i casi di tutti i giorni:

    modbus                      un protocollo (tcp, udp, arp, icmp, dns, bacnet, dhcp, http, tls...)
    ip.addr == 192.168.1.10     anche ip.src, ip.dst, eth.addr, tcp.port, udp.port, frame.len...
    ip.addr == 192.168.1.0/24   una sottorete
    tcp.port == 502 && !arp     and/or/not, &&/||/!, parentesi; due condizioni vicine valgono "and"
    192.168.1.10                un indirizzo da solo: i pacchetti che lo contengono (anche ARP)
    502                         un numero da solo: una porta TCP o UDP
    host 192.168.1.10, port 502 come nei filtri di cattura
    "Who-Is"                    un testo fra virgolette, o una parola che non e' un protocollo:
                                cerca nella riga (indirizzi, protocollo, info)

compile_filter(testo) da' una funzione pacchetto -> bool, oppure None per il
filtro vuoto; un filtro sbagliato solleva ValueError con il motivo in italiano.
Il pacchetto e' un core.dissect.Packet: protos, fields, addrs, text().
"""
import ipaddress
import re

from core.dissect import PROTOCOL_KEYS
from core.i18n import tr

# campo del filtro -> campi del pacchetto (vero se uno dei due va bene)
FIELDS = {
    "ip.addr": ("ip.src", "ip.dst"), "ip.src": ("ip.src",), "ip.dst": ("ip.dst",),
    "ipv6.addr": ("ipv6.src", "ipv6.dst"), "ipv6.src": ("ipv6.src",), "ipv6.dst": ("ipv6.dst",),
    "eth.addr": ("eth.src", "eth.dst"), "eth.src": ("eth.src",), "eth.dst": ("eth.dst",),
    "eth.type": ("eth.type",), "vlan.id": ("vlan.id",),
    "tcp.port": ("tcp.srcport", "tcp.dstport"), "tcp.srcport": ("tcp.srcport",),
    "tcp.dstport": ("tcp.dstport",), "tcp.len": ("tcp.len",), "tcp.flags": ("tcp.flags",),
    "udp.port": ("udp.srcport", "udp.dstport"), "udp.srcport": ("udp.srcport",),
    "udp.dstport": ("udp.dstport",), "udp.len": ("udp.len",),
    "port": ("tcp.srcport", "tcp.dstport", "udp.srcport", "udp.dstport"),
    "frame.len": ("frame.len",), "ip.ttl": ("ip.ttl",), "ip.proto": ("ip.proto",), "icmp.type": ("icmp.type",),
    "arp.src.proto_ipv4": ("arp.src.ip",), "arp.dst.proto_ipv4": ("arp.dst.ip",),
    "modbus.unit": ("modbus.unit",), "modbus.func": ("modbus.func",), "mbtcp.trans_id": ("modbus.tid",),
    "modbus.exception": ("modbus.exception",),
    "bacnet.service": ("bacnet.service",), "bacnet.invoke": ("bacnet.invoke",),
    "bacnet.instance": ("bacnet.instance",), "bacnet.dnet": ("bacnet.dnet",), "bacnet.snet": ("bacnet.snet",),
    "dns.qry.name": ("dns.qry.name",), "dhcp.hostname": ("dhcp.hostname",), "tls.sni": ("tls.sni",),
    "host": (),                                     # qualsiasi indirizzo IP, anche quelli di ARP
}
ADDRESS_FIELDS = {"ip.src", "ip.dst", "ipv6.src", "ipv6.dst", "arp.src.ip", "arp.dst.ip"}
MAC_FIELDS = {"eth.src", "eth.dst"}
TEXT_FIELDS = {"tcp.flags", "bacnet.service", "dns.qry.name", "dhcp.hostname", "tls.sni"}
ALIASES = {"ipv4": "ip", "bootp": "dhcp", "https": "tls", "ssl": "tls", "mbtcp": "modbus", "bvlc": "bacnet",
           "bacapp": "bacnet", "bacnet-ip": "bacnet", "icmp6": "icmpv6", "netbios": "nbns"}
OPERATORS = {"==": "==", "eq": "==", "!=": "!=", "ne": "!=", ">": ">", "gt": ">", "<": "<", "lt": "<",
             ">=": ">=", "ge": ">=", "<=": "<=", "le": "<=", "contains": "contains", "~": "contains"}

_TOKEN = re.compile(r'\s*(?:(&&|\|\||==|!=|>=|<=|[()!<>~])|"((?:[^"\\]|\\.)*)"|([^\s()!=<>&|~"]+))')
_MAC = re.compile(r"^([0-9a-f]{2})[:\-.]?([0-9a-f]{2})[:\-.]?([0-9a-f]{2})[:\-.]?([0-9a-f]{2})[:\-.]?"
                  r"([0-9a-f]{2})[:\-.]?([0-9a-f]{2})$", re.I)


def _tokens(text):
    out, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match or match.end() == pos:
            raise ValueError(tr("Carattere non valido nel filtro: {0}").format(text[pos:].strip()[:1]))
        symbol, quoted, word = match.groups()
        if symbol:
            out.append(("sym", symbol))
        elif quoted is not None:
            out.append(("str", quoted.replace('\\"', '"')))
        else:
            lower = word.lower()
            if lower in ("and", "or", "not"):
                out.append(("sym", {"and": "&&", "or": "||", "not": "!"}[lower]))
            elif lower in OPERATORS:
                out.append(("op", OPERATORS[lower]))
            else:
                out.append(("word", word))
        pos = match.end()
    return [("op", OPERATORS[v]) if kind == "sym" and v in OPERATORS else (kind, v) for kind, v in out]


def _mac(text):
    match = _MAC.match(text.strip())
    return ":".join(match.groups()).lower() if match else None


def _number(text):
    for base in (0, 10):                    # 0x0800, 502, ma anche 0502
        try:
            return int(text, base)
        except ValueError:
            pass
    raise ValueError(tr("Numero non valido: {0}").format(text))


def _in_network(value, net):
    address = _as_address(value)
    return address is not None and address.version == net.version and address in net


def _network(text):
    try:
        return ipaddress.ip_network(text, strict=False)
    except ValueError:
        return None


def _as_address(value):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def _values(packet, field):
    if field == "host":
        return list(packet.addrs)
    return [packet.fields[name] for name in FIELDS[field] if name in packet.fields]


def _comparison(field, op, raw):
    names = FIELDS[field] or ("ip.src",)
    if field == "host" or names[0] in ADDRESS_FIELDS:
        net = _network(raw)
        if net is None:
            raise ValueError(tr("Indirizzo non valido: {0}").format(raw))
        if op not in ("==", "!="):
            raise ValueError(tr("Per gli indirizzi si usano == e !="))

        def test(value):
            return _in_network(value, net)
    elif names[0] in MAC_FIELDS:
        mac = _mac(raw)
        if mac is None or op not in ("==", "!="):
            raise ValueError(tr("MAC non valido: {0}").format(raw))

        def test(value):
            return value == mac
    elif names[0] in TEXT_FIELDS:
        wanted = raw.lower()
        if op == "contains":
            def test(value):
                return wanted in str(value).lower()
        elif op in ("==", "!="):
            def test(value):
                return str(value).lower() == wanted
        else:
            raise ValueError(tr("Per i testi si usano ==, != e contains"))
    else:
        number = _number(raw)
        test = {"==": lambda v: v == number, "!=": lambda v: v == number, ">": lambda v: v > number,
                "<": lambda v: v < number, ">=": lambda v: v >= number, "<=": lambda v: v <= number,
                "contains": lambda v: v == number}[op]
    if op == "!=":                          # nessuno dei campi e' quel valore
        return lambda packet: not any(test(v) for v in _values(packet, field))
    return lambda packet: any(test(v) for v in _values(packet, field))


def _bare(kind, value):
    """Una parola da sola: protocollo, indirizzo, MAC, porta o testo da cercare."""
    if kind == "str":
        wanted = value.lower()
        return lambda packet: wanted in packet.text().lower()
    word = value.lower()
    key = ALIASES.get(word, word)
    if key in PROTOCOL_KEYS:
        return lambda packet: key in packet.protos
    if word in FIELDS:
        names = FIELDS[word]
        return lambda packet: any(name in packet.fields for name in names) if names else bool(packet.addrs)
    mac = _mac(word)
    if mac and not word.isdigit():
        return lambda packet: mac in (packet.fields.get("eth.src"), packet.fields.get("eth.dst"))
    if re.fullmatch(r"[0-9a-f:.]+(/\d+)?", word) and (":" in word or word.count(".") == 3 or "/" in word):
        net = _network(word)
        if net is not None:
            return lambda packet: any(_in_network(v, net) for v in packet.addrs)
    if word.isdigit():
        port = int(word)
        return lambda packet: port in [packet.fields.get(k) for k in FIELDS["port"]]
    return lambda packet: word in packet.text().lower()


class _Parser:
    def __init__(self, tokens):
        self.tokens, self.pos = tokens, 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def take(self):
        token = self.peek()
        self.pos += 1
        return token

    def expression(self):
        left = self.conjunction()
        while self.peek() == ("sym", "||"):
            self.take()
            right = self.conjunction()
            left = (lambda a, b: lambda packet: a(packet) or b(packet))(left, right)
        return left

    def conjunction(self):
        left = self.negation()
        while True:
            kind, value = self.peek()
            if (kind, value) == ("sym", "&&"):
                self.take()
            elif kind in ("word", "str") or (kind, value) in (("sym", "("), ("sym", "!")):
                pass                                # due condizioni vicine: "and"
            else:
                return left
            right = self.negation()
            left = (lambda a, b: lambda packet: a(packet) and b(packet))(left, right)

    def negation(self):
        if self.peek() == ("sym", "!"):
            self.take()
            inner = self.negation()
            return lambda packet: not inner(packet)
        return self.primary()

    def primary(self):
        kind, value = self.take()
        if kind is None:
            raise ValueError(tr("Il filtro finisce a metà"))
        if (kind, value) == ("sym", "("):
            inner = self.expression()
            if self.take() != ("sym", ")"):
                raise ValueError(tr("Manca la parentesi chiusa"))
            return inner
        if kind == "sym":
            raise ValueError(tr("Filtro non valido vicino a \"{0}\"").format(value))
        if kind == "op":
            raise ValueError(tr("Manca il campo prima di {0}").format(value))
        field = value.lower() if kind == "word" else None
        next_kind, next_value = self.peek()
        if next_kind == "op":
            if field not in FIELDS:
                raise ValueError(tr("Campo sconosciuto: {0}").format(value))
            self.take()
            value_kind, raw = self.take()
            if value_kind not in ("word", "str"):
                raise ValueError(tr("Manca il valore dopo {0}").format(next_value))
            return _comparison(field, next_value, raw)
        if field in ("host", "port") and next_kind == "word":
            self.take()
            return _comparison(field, "==", next_value)
        return _bare(kind, value)


def compile_filter(text):
    text = (text or "").strip()
    if not text:
        return None
    tokens = _tokens(text)
    parser = _Parser(tokens)
    predicate = parser.expression()
    if parser.pos < len(tokens):
        kind, value = tokens[parser.pos]
        if (kind, value) == ("sym", ")"):
            raise ValueError(tr("Parentesi chiusa di troppo"))
        raise ValueError(tr("Filtro non valido vicino a \"{0}\"").format(value))
    return predicate
