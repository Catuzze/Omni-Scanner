"""Sniffer RS-485: Modbus RTU visto dal bus, senza trasmettere.

Qui ci sono solo le regole del protocollo: CRC-16, lunghezze possibili di un
frame a partire dai primi byte, lettura dei campi e frasi per il tecnico. La
divisione del flusso in frame, l'accoppiamento domanda/risposta e le
statistiche stanno in core/sniffer.py.

Domanda e risposta hanno lo stesso aspetto sul filo (indirizzo dello slave,
codice funzione, dati, CRC): non c'e' un bit che dica la direzione. Per ogni
codice funzione la domanda e la risposta hanno lunghezze diverse, e il CRC
dice quale delle due e' giusta; quando hanno la stessa lunghezza (FC05, FC06,
FC08 rimandano indietro la domanda) decide chi aspettava una risposta.

Gli indirizzi sono offset di protocollo (da 0), come nel resto dei log.
"""
from .i18n import N_, plural, tr
from .modbus import MODBUS_EXCEPTION_NAMES, MODBUS_EXCEPTION_TEXT, ModbusEngine

REQUEST = "request"
RESPONSE = "response"
EXCEPTION = "exception"

MAX_RTU_FRAME = 256           # indirizzo + PDU di 253 byte + CRC
BROADCAST = 0
MAX_SLAVE = 247

# codici funzione riconosciuti (domanda e risposta)
KNOWN_FUNCTIONS = frozenset((1, 2, 3, 4, 5, 6, 7, 8, 11, 15, 16, 17, 22, 23, 43))

READ_TABLES = {1: "coil", 2: "discrete", 3: "holding", 4: "input"}
WRITE_TABLES = {5: "coil", 6: "holding", 15: "coil", 16: "holding"}

# tabella -> (nome nel log, unita' al plurale): come TABLE_NAMES del backend
TABLE_WORDS = {"holding": ("holding register", N_("registri")),
               "input": ("input register", N_("registri")),
               "coil": ("coil", "coil"),
               "discrete": ("discrete input", N_("ingressi"))}

DIAGNOSTIC_SUBFUNCTIONS = {
    0: N_("ripeti i dati ricevuti"),
    1: N_("riavvia la comunicazione"),
    2: N_("leggi il registro di diagnostica"),
    4: N_("passa in solo ascolto"),
    10: N_("azzera contatori e registro di diagnostica"),
    11: N_("conta i messaggi sul bus"),
    12: N_("conta gli errori di comunicazione"),
    13: N_("conta le eccezioni"),
    14: N_("conta i messaggi per questo slave"),
    15: N_("conta i messaggi senza risposta"),
}

FUNCTION_TEXT = {
    7: N_("lettura dello stato di eccezione"),
    11: N_("lettura del contatore degli eventi"),
    17: N_("lettura dell'identificativo dello slave"),
    22: N_("scrittura con maschera"),
}


# ----------------------------------------------------------------- CRC-16
def _crc_table():
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
        table.append(crc)
    return tuple(table)


_CRC_TABLE = _crc_table()


def crc16_modbus(data, crc=0xFFFF):
    """CRC-16 di Modbus RTU (polinomio 0xA001 riflesso, partenza 0xFFFF). Sul
    filo va il byte basso per primo."""
    table = _CRC_TABLE
    for byte in data:
        crc = (crc >> 8) ^ table[(crc ^ byte) & 0xFF]
    return crc


def crc_ok(frame):
    """Il frame (CRC compreso) e' integro."""
    return len(frame) >= 4 and crc16_modbus(frame[:-2]) == (frame[-2] | (frame[-1] << 8))


def add_crc(body):
    """Il frame con il CRC in fondo (per le prove e i frame d'esempio)."""
    crc = crc16_modbus(body)
    return bytes(body) + bytes((crc & 0xFF, crc >> 8))


# ----------------------------------------------------------------- lunghezze
def _u16(b, o):
    return (b[o] << 8) | b[o + 1]


def _device_id_length(buf):
    """Lunghezza di una risposta FC43/14 camminando sugli oggetti, o None se
    mancano ancora byte per saperla (0 se non e' una risposta valida)."""
    if len(buf) < 8:
        return None
    if buf[2] != 0x0E:
        return 0
    count = buf[7]
    pos = 8
    for _ in range(count):
        if len(buf) < pos + 2:
            return None
        pos += 2 + buf[pos + 1]
        if pos + 2 > MAX_RTU_FRAME:
            return 0
    return pos + 2


def candidates(buf):
    """Le letture possibili di un frame che comincia in buf[0]:
    [(tipo, lunghezza)], con lunghezza None se servono ancora byte per
    saperla. Lista vuota: buf[0] non puo' essere l'inizio di un frame Modbus."""
    if len(buf) < 2:
        return [(REQUEST, None)] if buf and buf[0] <= MAX_SLAVE else []
    slave, fc = buf[0], buf[1]
    if slave > MAX_SLAVE:
        return []
    if fc & 0x80:
        base = fc & 0x7F
        return [(EXCEPTION, 5)] if base in KNOWN_FUNCTIONS and slave != BROADCAST else []
    if fc not in KNOWN_FUNCTIONS:
        return []
    out = []
    n = len(buf)
    # domanda
    if fc in (1, 2, 3, 4, 5, 6, 8):
        out.append((REQUEST, 8))
    elif fc in (7, 11, 17):
        out.append((REQUEST, 4))
    elif fc in (15, 16):
        out.append((REQUEST, 9 + buf[6] if n > 6 else None))
    elif fc == 22:
        out.append((REQUEST, 10))
    elif fc == 23:
        out.append((REQUEST, 13 + buf[10] if n > 10 else None))
    elif fc == 43:
        out.append((REQUEST, 7))
    # risposta (un broadcast non ha risposta)
    if slave != BROADCAST:
        if fc in (1, 2, 3, 4, 17, 23):
            out.append((RESPONSE, 5 + buf[2] if n > 2 else None))
        elif fc in (5, 6, 8, 11, 15, 16):
            out.append((RESPONSE, 8))
        elif fc == 7:
            out.append((RESPONSE, 5))
        elif fc == 22:
            out.append((RESPONSE, 10))
        elif fc == 43:
            length = _device_id_length(buf)
            if length != 0:
                out.append((RESPONSE, length))
    return [(kind, length) for kind, length in out if length is None or length <= MAX_RTU_FRAME]


def plausible(kind, frame):
    """Controlli di buon senso prima del CRC: quantita' nei limiti, contatori
    di byte coerenti. Tolgono quasi tutto il rumore senza calcolare CRC."""
    fc = frame[1] & 0x7F
    if kind == EXCEPTION:
        return frame[2] != 0
    if kind == REQUEST:
        if fc in (1, 2):
            return 1 <= _u16(frame, 4) <= 2000
        if fc in (3, 4):
            return 1 <= _u16(frame, 4) <= 125
        if fc == 5:
            return _u16(frame, 4) in (0x0000, 0xFF00)
        if fc == 15:
            qty = _u16(frame, 4)
            return 1 <= qty <= 1968 and frame[6] == (qty + 7) // 8
        if fc == 16:
            qty = _u16(frame, 4)
            return 1 <= qty <= 123 and frame[6] == 2 * qty
        if fc == 23:
            read_qty, write_qty = _u16(frame, 4), _u16(frame, 8)
            return 1 <= read_qty <= 125 and 1 <= write_qty <= 121 and frame[10] == 2 * write_qty
        if fc == 43:
            return frame[2] == 0x0E and 1 <= frame[3] <= 4
        return True
    # risposta
    if fc in (1, 2, 17):
        return frame[2] >= 1
    if fc in (3, 4, 23):
        return frame[2] >= 2 and frame[2] % 2 == 0
    if fc == 5:
        return _u16(frame, 4) in (0x0000, 0xFF00)
    if fc == 15:
        return 1 <= _u16(frame, 4) <= 1968
    if fc == 16:
        return 1 <= _u16(frame, 4) <= 123
    return True


# ----------------------------------------------------------------- campi
def parse(kind, frame):
    """I campi di un frame integro, come dizionario: address/quantity per
    letture e scritture, values (registri o bit), value, code (eccezione)..."""
    fc = frame[1] & 0x7F
    info = {"slave": frame[0], "function": fc, "kind": kind}
    if kind == EXCEPTION:
        info["code"] = frame[2]
        return info
    if kind == REQUEST:
        if fc in (1, 2, 3, 4):
            info.update(address=_u16(frame, 2), quantity=_u16(frame, 4), table=READ_TABLES[fc])
        elif fc == 5:
            info.update(address=_u16(frame, 2), quantity=1, table="coil",
                        values=[1 if _u16(frame, 4) == 0xFF00 else 0])
        elif fc == 6:
            info.update(address=_u16(frame, 2), quantity=1, table="holding", values=[_u16(frame, 4)])
        elif fc == 15:
            qty = _u16(frame, 4)
            bits = [(frame[7 + i // 8] >> (i % 8)) & 1 for i in range(qty)]
            info.update(address=_u16(frame, 2), quantity=qty, table="coil", values=bits)
        elif fc == 16:
            qty = _u16(frame, 4)
            info.update(address=_u16(frame, 2), quantity=qty, table="holding",
                        values=[_u16(frame, 7 + 2 * i) for i in range(qty)])
        elif fc == 23:
            write_qty = _u16(frame, 8)
            info.update(address=_u16(frame, 2), quantity=_u16(frame, 4), table="holding",
                        write_address=_u16(frame, 6), write_quantity=write_qty,
                        values=[_u16(frame, 11 + 2 * i) for i in range(write_qty)])
        elif fc == 8:
            info.update(sub=_u16(frame, 2), data=_u16(frame, 4))
        elif fc == 22:
            info.update(address=_u16(frame, 2), quantity=1, table="holding",
                        and_mask=_u16(frame, 4), or_mask=_u16(frame, 6))
        elif fc == 43:
            info.update(level=frame[3], object=frame[4])
        return info
    # risposta
    if fc in (1, 2):
        data = frame[3:3 + frame[2]]
        info.update(byte_count=frame[2], values=[(byte >> i) & 1 for byte in data for i in range(8)])
    elif fc in (3, 4, 23):
        info.update(byte_count=frame[2], values=[_u16(frame, 3 + 2 * i) for i in range(frame[2] // 2)])
    elif fc == 5:
        info.update(address=_u16(frame, 2), quantity=1, table="coil",
                    values=[1 if _u16(frame, 4) == 0xFF00 else 0])
    elif fc == 6:
        info.update(address=_u16(frame, 2), quantity=1, table="holding", values=[_u16(frame, 4)])
    elif fc in (15, 16):
        info.update(address=_u16(frame, 2), quantity=_u16(frame, 4), table=WRITE_TABLES[fc])
    elif fc == 8:
        info.update(sub=_u16(frame, 2), data=_u16(frame, 4))
    elif fc == 7:
        info.update(status=frame[2])
    elif fc == 11:
        info.update(status=_u16(frame, 2), events=_u16(frame, 4))
    elif fc == 17:
        info.update(byte_count=frame[2], data=bytes(frame[3:3 + frame[2]]))
    elif fc == 22:
        info.update(address=_u16(frame, 2), quantity=1, table="holding",
                    and_mask=_u16(frame, 4), or_mask=_u16(frame, 6))
    elif fc == 43:
        objects, pos = {}, 8
        for _ in range(frame[7]):
            object_id, size = frame[pos], frame[pos + 1]
            objects[object_id] = bytes(frame[pos + 2:pos + 2 + size]).decode("latin-1", "replace")
            pos += 2 + size
        info.update(level=frame[3], objects=objects)
    return info


def fits(request, response):
    """La risposta e' quella che la domanda aspetta (stessa funzione, numero
    di byte giusto, eco uguale per le scritture)."""
    if request["function"] != response["function"] or request["slave"] != response["slave"]:
        return False
    if response["kind"] == EXCEPTION:
        return True
    fc = request["function"]
    if fc in (1, 2):
        return response["byte_count"] == (request["quantity"] + 7) // 8
    if fc in (3, 4, 23):
        return response["byte_count"] == 2 * request["quantity"]
    if fc in (5, 6, 22):
        return (response.get("address"), response.get("values"), response.get("and_mask")) == \
            (request.get("address"), request.get("values"), request.get("and_mask"))
    if fc in (15, 16):
        return (response["address"], response["quantity"]) == (request["address"], request["quantity"])
    if fc == 8:
        return response["sub"] == request["sub"]
    return True


def read_values(request, response):
    """[(tabella, indirizzo, valore)] letti da una coppia domanda/risposta."""
    fc = request["function"]
    if fc in READ_TABLES:
        values = response["values"][:request["quantity"]]
        return [(READ_TABLES[fc], request["address"] + i, v) for i, v in enumerate(values)]
    if fc == 23:
        values = response["values"][:request["quantity"]]
        return [("holding", request["address"] + i, v) for i, v in enumerate(values)]
    return []


def written_values(request):
    """[(tabella, indirizzo, valore)] scritti da una domanda."""
    fc = request["function"]
    if fc in WRITE_TABLES:
        return [(WRITE_TABLES[fc], request["address"] + i, v) for i, v in enumerate(request["values"])]
    if fc == 23:
        return [("holding", request["write_address"] + i, v) for i, v in enumerate(request["values"])]
    return []


# ----------------------------------------------------------------- frasi
def short_list(values, limit=8):
    shown = ", ".join(str(v) for v in values[:limit])
    return shown + (" …" if len(values) > limit else "")


def registers_hex(values, limit=8):
    shown = " ".join(f"0x{int(v) & 0xFFFF:04X}" for v in values[:limit])
    return shown + (" …" if len(values) > limit else "")


def span(table, address, count=1):
    """'holding register da 100 a 103 (4 registri)' / 'coil 5'."""
    name, unit = TABLE_WORDS.get(table, (table, N_("indirizzi")))
    if count <= 1:
        return f"{name} {address}"
    return f"{name} " + tr("da {0} a {1}").format(address, address + count - 1) + f" ({count} {tr(unit)})"


def _bits_text(table, values):
    if table == "coil" and len(values) == 1:
        return "ON" if values[0] else "OFF"
    return short_list(values)


def request_text(info):
    """Cosa chiede la domanda, senza chi: 'lettura di holding register da 100 a 103 (4 registri)'."""
    fc = info["function"]
    if fc in READ_TABLES:
        return tr("lettura di {0}").format(span(info["table"], info["address"], info["quantity"]))
    if fc in (5, 15):
        return tr("scrittura di {0} = {1}").format(span("coil", info["address"], info["quantity"]),
                                                  _bits_text("coil", info["values"]))
    if fc in (6, 16):
        return tr("scrittura di {0} = {1}").format(span("holding", info["address"], info["quantity"]),
                                                  short_list(info["values"]))
    if fc == 23:
        return tr("lettura di {0} e scrittura di {1} = {2}").format(
            span("holding", info["address"], info["quantity"]),
            span("holding", info["write_address"], info["write_quantity"]), short_list(info["values"]))
    if fc == 8:
        what = DIAGNOSTIC_SUBFUNCTIONS.get(info["sub"])
        return tr("diagnostica, sottofunzione {0}").format(info["sub"]) + (f" ({tr(what)})" if what else "")
    if fc == 43:
        return tr("identificazione del dispositivo, livello {0}").format(info["level"])
    if fc == 22:
        return tr("scrittura con maschera di {0}").format(span("holding", info["address"]))
    return tr(FUNCTION_TEXT.get(fc, N_("funzione {0}"))).format(fc)


def request_tag(info):
    fc = info["function"]
    if fc in (6, 16) or fc == 23:
        return f"FC{fc:02d}: {registers_hex(info['values'])}"
    if fc == 8:
        return f"FC08: 0x{info['sub']:04X} 0x{info['data']:04X}"
    if fc == 43:
        return f"FC43/14: {info['level']}, 0x{info['object']:02X}"
    if fc == 22:
        return f"FC22: AND 0x{info['and_mask']:04X} OR 0x{info['or_mask']:04X}"
    return f"FC{fc:02d}"


def describe_request(info):
    slave = info["slave"]
    who = tr("Domanda a tutti gli slave (broadcast)") if slave == BROADCAST else \
        tr("Domanda allo slave {0}").format(slave)
    return f"{who}: {request_text(info)} [{request_tag(info)}]"


def _ms(value):
    return f"{value:.1f}"


NOT_SEEN = N_("(domanda non vista)")
MISMATCH = N_("(non corrisponde alla domanda)")


def _answer_body(info, request, note=NOT_SEEN):
    """Il contenuto di una risposta a parole; con la domanda anche gli indirizzi."""
    fc = info["function"]
    if fc in (1, 2, 3, 4, 23):
        values = info["values"]
        if request is not None:
            values = values[:request["quantity"]]
            table = "holding" if fc == 23 else READ_TABLES[fc]
            return f"{span(table, request['address'], request['quantity'])} = {short_list(values)}"
        if fc in (1, 2):
            return tr("{0} byte di bit").format(info["byte_count"]) + " " + tr(note)
        return f"{plural(len(values), 'registro', 'registri')} = {short_list(values)} {tr(note)}"
    if fc in (5, 6, 15, 16, 22):
        if fc in (5, 6):
            what = f"{span(info['table'], info['address'])} = {_bits_text(info['table'], info['values'])}"
        else:
            what = span(info["table"], info["address"], info["quantity"])
            if request is not None and fc == 15:
                what += " = " + _bits_text("coil", request["values"])
            elif request is not None and fc == 16:
                what += " = " + short_list(request["values"])
        return tr("scrittura confermata, {0}").format(what)
    if fc == 8:
        return tr("diagnostica confermata, sottofunzione {0}").format(info["sub"])
    if fc == 7:
        return tr("stato di eccezione 0x{0:02X}").format(info["status"])
    if fc == 11:
        return tr("contatore degli eventi {0}").format(info["events"])
    if fc == 17:
        return tr("identificativo dello slave: {0}").format(info["data"].hex(" "))
    if fc == 43:
        names = ModbusEngine.DEVICE_ID_OBJECTS
        parts = [f"{tr(names[k]) if k in names else hex(k)}: {v}" for k, v in sorted(info["objects"].items())]
        return tr("identificazione: {0}").format("; ".join(parts) if parts else "-")
    return tr(FUNCTION_TEXT.get(fc, N_("funzione {0}"))).format(fc)


def describe_response(info, request=None, response_ms=None, mismatch=False):
    """mismatch: la risposta arriva dallo slave e con la funzione della domanda
    in sospeso, ma non le corrisponde (per esempio meno registri di quelli chiesti)."""
    slave = info["slave"]
    who = tr("Risposta dello slave {0}").format(slave) if response_ms is None else \
        tr("Risposta dello slave {0} in {1} ms").format(slave, _ms(response_ms))
    fc = info["function"]
    tag = f"FC{fc:02d}"
    if fc in (3, 4, 23):
        values = info["values"] if request is None else info["values"][:request["quantity"]]
        tag += ": " + registers_hex(values)
    body = _answer_body(info, request, MISMATCH if mismatch else NOT_SEEN)
    if mismatch and request is None and fc not in (1, 2, 3, 4, 23):
        body += " " + tr(MISMATCH)
    return f"{who}: {body} [{tag}]"


def exception_text(code):
    """'indirizzo non presente nel dispositivo (eccezione 02 ILLEGAL DATA ADDRESS)'."""
    meaning = tr(MODBUS_EXCEPTION_TEXT.get(code, N_("risposta di errore non standard")))
    name = MODBUS_EXCEPTION_NAMES.get(code, "")
    return f"{meaning} (" + tr("eccezione {0}").format(f"{code:02d}" + (f" {name}" if name else "")) + ")"


def describe_exception(info, request=None, response_ms=None):
    slave, fc = info["slave"], info["function"]
    who = tr("Eccezione dello slave {0}").format(slave) if response_ms is None else \
        tr("Eccezione dello slave {0} in {1} ms").format(slave, _ms(response_ms))
    text = f"{who}: {exception_text(info['code'])}"
    if request is not None:
        text += ", " + tr("domanda: {0}").format(request_text(request))
    return f"{text} [FC{fc:02d}, 0x{fc | 0x80:02X} {info['code']:02X}]"


def describe_timeout(request, waited_ms):
    who = tr("Nessuna risposta dello slave {0} entro {1} ms").format(request["slave"], _ms(waited_ms))
    return f"{who}: {request_text(request)} [{request_tag(request)}]"


def describe_garbled(request):
    who = tr("Risposta illeggibile dello slave {0} (CRC sbagliato o frame troncato)").format(request["slave"])
    return f"{who}: {request_text(request)} [{request_tag(request)}]"
