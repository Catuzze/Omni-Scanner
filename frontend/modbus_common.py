"""Testi e controlli condivisi dalle pagine Modbus."""
import math

from core import decoding as dec
from core.i18n import N_, tr
from core.modbus import MODBUS_EXCEPTION_NAMES, MODBUS_EXCEPTION_TEXT


# Nei log ogni richiesta Modbus si scrive allo stesso modo:
#   slave 1, holding register da 0 a 11 (12 registri) ... [FC03]
# prima la frase che capisce chiunque (slave, tabella, indirizzi, quantita'),
# poi fra parentesi quadre in fondo il dato per il tecnico: function code ed
# eventuali registri in esadecimale. Gli indirizzi sono offset di protocollo
# (0-based), salvo nella Lettura dove seguono la notazione scelta a video.
TABLE_NAMES = {"Holding Registers": ("holding register", 3, N_("registri")),
               "Input Registers": ("input register", 4, N_("registri")),
               "Coils": ("coil", 1, "coil"),
               "Discrete Inputs": ("discrete input", 2, N_("ingressi"))}


def span(address, count=1, unit=None):
    if count <= 1:
        return f"{address}"
    return tr("da {0} a {1}").format(address, address + count - 1) + (f" ({count} {tr(unit)})" if unit else "")


def request(slave, regtype, address, count=1):
    name, _, unit = TABLE_NAMES.get(regtype, (regtype, 0, N_("indirizzi")))
    return f"slave {slave}, {name} {span(address, count, unit)}"


def fc_tag(regtype=None, fc=None, extra=""):
    code = fc or TABLE_NAMES.get(regtype, ("", 0, ""))[1]
    return f" [FC{code:02d}{extra}]" if code else ""


def registers_hex(values):
    return " ".join(f"0x{int(v) & 0xFFFF:04X}" for v in values)


def describe_exception(code):
    """"04 SLAVE DEVICE FAILURE (errore interno del dispositivo)" per i log."""
    if code is None:
        return tr("sconosciuta")
    name = MODBUS_EXCEPTION_NAMES.get(code, "")
    text = tr(MODBUS_EXCEPTION_TEXT.get(code, ""))
    return f"{code:02d}" + (f" {name}" if name else "") + (f" ({text})" if text else "")

def map_offset_tag(entry, style):
    """L'offset di protocollo fra [ ] in fondo, se a video c'e' un'altra notazione."""
    if style == dec.ADDR_STYLE_RAW:
        return ""
    words = dec.MAP_TYPE_REGS[entry["type"]]
    last = entry["address"] + words - 1
    return f" [offset {entry['address']}" + (f"-{last}" if words > 1 else "") + "]"


def map_entry_text(entry, regtype="Holding Registers", style=dec.ADDR_STYLE_RAW):
    """Voce della mappa nei log: tipo, ordine, indirizzi nella notazione a
    video (come la tabella dei registri) e scaling."""
    kind = entry["type"]
    words = dec.MAP_TYPE_REGS[kind]
    first = dec.format_address(entry["address"], regtype, style)
    last = dec.format_address(entry["address"] + words - 1, regtype, style)
    where = tr("registro {0}").format(first) if words == 1 else tr("registri da {0} a {1}").format(first, last)
    text = f"{kind}" + (f" {entry.get('order', 'ABCD')}" if words > 1 else "") + f", {where}"
    if kind == "BITFIELD":
        names = dec.map_bit_names(entry.get("label", ""))
        return text + (f", bit {', '.join(f'{b}={n}' for b, n in sorted(names.items()))}" if names else "")
    extra = []
    if entry.get("scale", 1.0) != 1.0:
        extra.append(f"gain {entry['scale']:g}")
    if entry.get("offset", 0.0) != 0.0:
        extra.append(f"offset {entry['offset']:g}")
    if entry.get("unit"):
        extra.append(tr("unità {0}").format(entry['unit']))
    return text + (", " + ", ".join(extra) if extra else "")


def finite(value):
    """float(value), ma NaN e infinito (anche "1e400") sono un errore: scala, offset e soglie
    devono essere numeri veri (RI-02 del ricontrollo della 7.18.2)."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{value!r}")
    return number
