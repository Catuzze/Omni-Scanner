"""Decodifica e notazione degli indirizzi Modbus, senza dipendenze da GUI.

Porta in `core` la logica pura che nella versione Tk vive in gui.py
(format/parse degli indirizzi, tabelle di interpretazione), così il frontend
Qt non importa tkinter. Le conversioni vere restano in core.modbus.
"""
import math
import re
import struct
from decimal import Decimal

from .modbus import (
    registers_to_int32, registers_to_uint32, registers_to_float32,
    registers_to_int64, registers_to_uint64, registers_to_float64,
    registers_to_ascii,
    int16_to_registers, uint16_to_registers,
    int32_to_registers, uint32_to_registers, float32_to_registers,
    int64_to_registers, uint64_to_registers, float64_to_registers,
    ascii_to_registers,
    MAX_REGISTERS_PER_READ, MAX_BITS_PER_READ,
)
from .i18n import tr

REGISTER_TYPES = ["Holding Registers", "Input Registers", "Coils", "Discrete Inputs"]
BIT_TYPES = {"Coils", "Discrete Inputs"}
WRITABLE_TYPES = {"Holding Registers", "Coils"}
MAX_WRITE_REGISTERS = 123      # FC16: al massimo 123 registri in una richiesta

BYTE_ORDERS = ["ABCD", "CDAB", "BADC", "DCBA"]
BYTE_ORDER_LABELS = {
    "ABCD": "ABCD · big-endian",
    "CDAB": "CDAB · word-swapped",
    "BADC": "BADC · byte-swapped",
    "DCBA": "DCBA · little-endian",
}

INTERPRET_OPTIONS = ["Raw", "INT32", "UINT32", "FLOAT32", "INT64", "UINT64", "FLOAT64", "ASCII"]

INTERPRET_READERS = {
    "INT32": (registers_to_int32, 2),
    "UINT32": (registers_to_uint32, 2),
    "FLOAT32": (registers_to_float32, 2),
    "INT64": (registers_to_int64, 4),
    "UINT64": (registers_to_uint64, 4),
    "FLOAT64": (registers_to_float64, 4),
}

INTERPRET_WRITERS = {
    "INT32": int32_to_registers,
    "UINT32": uint32_to_registers,
    "FLOAT32": float32_to_registers,
    "INT64": int64_to_registers,
    "UINT64": uint64_to_registers,
    "FLOAT64": float64_to_registers,
}

ADDR_STYLE_RAW = "0-based"
ADDR_STYLE_ONE = "1-based"
ADDR_STYLE_PLC = "PLC"
ADDR_STYLES = [ADDR_STYLE_RAW, ADDR_STYLE_ONE, ADDR_STYLE_PLC]

PLC_PREFIX = {"Holding Registers": 4, "Input Registers": 3, "Coils": 0, "Discrete Inputs": 1}


def read_limit(regtype):
    return MAX_BITS_PER_READ if regtype in BIT_TYPES else MAX_REGISTERS_PER_READ


def format_address(offset, regtype, style):
    if style == ADDR_STYLE_ONE:
        return str(offset + 1)
    if style == ADDR_STYLE_PLC:
        return f"{PLC_PREFIX.get(regtype, 4)}{offset + 1:04d}"
    return str(offset)


def parse_address(text, regtype, style):
    """Testo inserito -> offset di protocollo. Stretto: niente indovinelli."""
    text = str(text).strip()
    if not text:
        raise ValueError(tr("Indirizzo mancante"))
    if style in (ADDR_STYLE_RAW, ADDR_STYLE_ONE) and not text.lstrip("-").isdigit():
        raise ValueError(tr("scrivi un numero intero, non \"{0}\"").format(text))
    if style == ADDR_STYLE_RAW:
        value = int(text)
    elif style == ADDR_STYLE_ONE:
        value = int(text) - 1
        if value < 0:
            raise ValueError(tr("Indirizzo 1-based: il primo è 1"))
    else:
        prefix = PLC_PREFIX.get(regtype, 4)
        if not text.isdigit() or len(text) < 5 or text[0] != str(prefix):
            raise ValueError(tr("Indirizzo PLC incompleto, scrivi il numero intero (es. {0}0001)").format(prefix))
        value = int(text[1:]) - 1
        if value < 0:
            raise ValueError(tr("Posizione non valida in {0}").format(text))
    if not 0 <= value <= 65535:
        raise ValueError(tr("Indirizzo fuori range 0..65535"))
    return value


def _same_float32(text, value):
    """Il testo, riscritto come FLOAT32 (struct '>f', come la finestra Scrivi), da' `value`?"""
    try:
        return struct.unpack(">f", struct.pack(">f", float(text)))[0] == value
    except (OverflowError, struct.error):
        return False


def exact_text(value, kind="FLOAT64"):
    """Il valore pieno di un tipo interpretato: il testo piu' corto che riscritto da' lo stesso
    numero (7.18.1, correzione). Prima 6 decimali: pi greco FLOAT32 diventava 3.141593 e
    riscritto da Scrivi cambiava i registri (0x0FDB -> 0x0FDC), 22.3 si vedeva 22.299999.
    FLOAT32 fino a 9 cifre, ripassate per struct '>f'; FLOAT64 fino a 17; gli interi tutte le
    cifre (un UINT64 non passa per un float). Fra 1e-4 e 1e15 senza esponente.
    -0.0 resta "-0" (correzione): con "0" riscrivere 0x8000 0x0000 scriveva 0x0000 0x0000; il
    "-0" lo toglie solo value_text, a video."""
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, int):
        return str(value)
    value = float(value)
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    if value == 0:
        return "-0" if math.copysign(1.0, value) < 0 else "0"
    single = kind == "FLOAT32" and _same_float32(repr(value), value)
    for digits in range(1, 10 if single else 18):
        text = f"{value:.{digits - 1}e}"
        if _same_float32(text, value) if single else float(text) == value:
            break
    if 1e-4 <= abs(value) < 1e15:
        return format(Decimal(text).normalize(), "f")       # 1.2345679e+08 -> 123456790
    mantissa, exponent = text.split("e")
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
    return f"{mantissa}e{exponent}"                         # come %g: 3.4e+38, 1e-05


# 7.18.1: i decimali a video. "auto" o da 0 a 6, per riga del Monitor e voce della mappa;
# il valore pieno (exact_text) resta per Copia, CSV, pannello Valore e Scrivi.
MAX_DECIMALS = 6
DECIMALS_CHOICES = ["auto"] + [str(n) for n in range(MAX_DECIMALS + 1)]


def parse_decimals(value):
    """'auto', vuoto, None o qualsiasi cosa fuori da 0-6 -> None (automatici); '2' o 2 -> 2."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        value = int(value) if value.is_integer() else -1
    try:
        number = int(str(value).strip())
    except ValueError:
        return None
    return number if 0 <= number <= MAX_DECIMALS else None


def _places(number, limit):
    """Le cifre decimali di un numero scritto (0.1 -> 1, 0.25 -> 2), al massimo `limit`."""
    number = abs(float(number))
    for n in range(limit + 1):
        if abs(round(number, n) - number) <= 1e-12 * number:     # 0.1 scritto e' 0.1 a 1 cifra
            return n
    return limit


def step_decimals(scale, offset=0.0):
    """Le cifre decimali di scala e offset di un intero scalato: x0.1 -> 1, x0.001 -> 3,
    +0.25 -> 2 (al massimo 6). Il valore non ne ha di piu' di cosi'."""
    return max(_places(scale, MAX_DECIMALS), _places(offset, MAX_DECIMALS))


def value_text(value, decimals=None, step=None):
    """Il numero a video (7.18.1: 231.89 invece di 231.890152).
    `decimals` da 0 a 6: sempre quelle cifre (la colonna non balla). Automatico (None): un intero
    resta intero; un intero scalato tiene le cifre della scala (`step`); gli altri 2 decimali da 1
    in su e 3 cifre significative sotto (come l'albero BACnet), senza zeri in fondo; molto piccoli
    o molto grandi in notazione esponenziale."""
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, int):
        # tutte le cifre: passando per un float un UINT64 perdeva le ultime (...615 -> ...616.00)
        return str(value) + ("." + "0" * decimals if decimals else "")
    value = float(value)
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    size = abs(value)
    # un intero scalato (step) e' un conteggio: in esponente solo da 1e15, come gli interi;
    # un float sopra 1e9 si', cosi' un ordine dei byte sbagliato si vede subito
    if size >= (1e15 if step is not None else 1e9) or (
            decimals is None and step is None and value != 0 and size < 1e-4):
        return f"{value:.3e}"
    if decimals is not None:
        text = f"{value:.{decimals}f}"
    else:
        if value == 0:
            return "0"
        places = step if step is not None else 2 if size >= 1 else 2 - math.floor(math.log10(size))
        text = f"{value:.{places}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
    if text.startswith("-") and float(text) == 0:      # niente "-0.00"
        text = text[1:]
    return text


def decode(kind, registers, order="ABCD"):
    """Valore decodificato (numero o stringa). Solleva ValueError se mancano registri."""
    if kind == "ASCII":
        return registers_to_ascii(registers)
    reader, n = INTERPRET_READERS[kind]
    return reader(registers[:n], order)


def registers_needed(kind):
    if kind in INTERPRET_READERS:
        return INTERPRET_READERS[kind][1]
    return 1


def interpreted_column(values, kind, order, text=None):
    """Una cella per riga: il valore combinato sulla prima riga di ogni gruppo.

    Ritorna (celle, gruppi) dove gruppi[i] è l'indice del gruppo della riga i,
    usato dalla UI per colorare insieme le righe di uno stesso valore. `text` scrive i
    numeri: di partenza il valore pieno del tipo (exact_text: Copia, CSV, Scrivi), o quello a
    video (value_text).
    """
    if text is None:
        def text(value):
            return exact_text(value, kind)
    count = len(values)
    if kind == "Raw" or kind not in INTERPRET_READERS and kind != "ASCII":
        return [""] * count, list(range(count))
    if kind == "ASCII":
        text = registers_to_ascii(values)
        return ([text] + [""] * (count - 1)) if count else [], [0] * count
    n = registers_needed(kind)
    cells, groups = [], []
    for i in range(count):
        group = i // n
        groups.append(group)
        if i % n == 0:
            chunk = values[i:i + n]
            cells.append(text(decode(kind, chunk, order)) if len(chunk) == n else "incompleto")
        else:
            cells.append("")
    return cells, groups


def order_preview(values, start, kind):
    """I quattro ordini byte/word per il valore che parte da `start`."""
    if kind not in INTERPRET_READERS:
        return []
    n = registers_needed(kind)
    chunk = values[start:start + n]
    if len(chunk) < n:
        return []
    return [{"order": o, "value": exact_text(decode(kind, chunk, o), kind)} for o in BYTE_ORDERS]


# ------------------------------------------------- mappa di decodifica
# Un device reale non espone un solo tipo: la stessa lettura contiene interi,
# float su due registri e registri di stato a bit. La mappa dice, indirizzo
# per indirizzo, come va letto quel pezzo — e diventa il profilo del device.

MAP_TYPES = ["INT16", "UINT16", "INT32", "UINT32", "FLOAT32", "INT64", "UINT64", "FLOAT64", "BITFIELD"]
MAP_TYPE_REGS = {"INT16": 1, "UINT16": 1, "INT32": 2, "UINT32": 2, "FLOAT32": 2,
                 "INT64": 4, "UINT64": 4, "FLOAT64": 4, "BITFIELD": 1}
MAP_TYPE_READERS = {"INT32": registers_to_int32, "UINT32": registers_to_uint32,
                    "FLOAT32": registers_to_float32, "INT64": registers_to_int64,
                    "UINT64": registers_to_uint64, "FLOAT64": registers_to_float64}
MAP_INT_TYPES = {"INT16", "UINT16", "INT32", "UINT32", "INT64", "UINT64"}


def map_display_label(label):
    """In tabella si mostra solo la parte a sinistra di '|': a destra ci sono
    i nomi dei bit, che appartengono al valore, non all'etichetta."""
    return label.split("|", 1)[0].strip() or label


def map_bit_names(label):
    """'Stato | 0=Run,3=Guasto' -> {0: 'Run', 3: 'Guasto'}. I pezzi malformati
    vengono ignorati: un'etichetta sbagliata non deve far sparire la voce."""
    names = {}
    if "|" not in label:
        return names
    for token in label.split("|", 1)[1].replace(";", ",").split(","):
        token = token.strip()
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        try:
            names[int(key.strip())] = value.strip()
        except ValueError:
            pass
    return names


def map_scaling_text(entry):
    if entry.get("type") == "BITFIELD":
        return "bit"
    scale, offset, unit = entry.get("scale", 1.0), entry.get("offset", 0.0), entry.get("unit", "")
    if scale == 1.0 and offset == 0.0 and not unit:
        return "—"
    parts = []
    if scale != 1.0:
        parts.append(f"×{scale:g}")
    if offset != 0.0:
        parts.append(f"{offset:+g}")
    return f"{' '.join(parts) or '×1'} {unit}".strip()


def full_number_text(value, entry=None):
    """Tutte le cifre di un valore di decode_entry: Copia valore, CSV, log, Assistente.
    Un intero resta intero (un UINT64 non perde le ultime cifre); un FLOAT32 della voce senza
    scala con il testo esatto del float32 (exact_text); un intero scalato con le cifre di scala
    e offset (222 x 0.1 fa 22.200000000000003 nel float64, ma il valore vero e' 22.2); il
    resto con il testo piu' corto del float64."""
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, int):
        return str(value)
    entry = entry or {}
    kind = entry.get("type")
    scale, offset = entry.get("scale", 1.0), entry.get("offset", 0.0)
    if kind in MAP_INT_TYPES and math.isfinite(value):
        # + 0.0: 0 x -0.1 fa -0.0, ma un intero scalato non ha lo zero negativo
        value = float(value) + 0.0
        places = max(_places(scale, 15), _places(offset, 15))
        if places < 15:             # con una scala sotto 1e-15 round(valore, 15) dava 0
            value = round(value, places) + 0.0
        return exact_text(value, "FLOAT64")
    if kind == "FLOAT32" and scale == 1.0 and offset == 0.0:
        return exact_text(value, "FLOAT32")
    return exact_text(value, "FLOAT64")


def decode_entry(entry, chunk, full=False):
    """Valore di una voce (tipo, ordine, scala, offset, nomi dei bit) sui suoi
    registri: (numero, testo senza unità). Usata dalla mappa e dal Monitor.
    Il testo e' quello a video (decimali della voce); con `full` tutte le cifre.
    Solleva ValueError/struct.error se i registri non bastano."""
    kind = entry["type"]
    if len(chunk) < MAP_TYPE_REGS.get(kind, 1):
        raise ValueError(tr("registri insufficienti"))
    if kind == "BITFIELD":
        register = int(chunk[0])
        names = map_bit_names(entry.get("label", ""))
        active = [i for i in range(16) if register & (1 << i)]
        if not active:
            return register, tr("nessun bit  (0x{0:04X})").format(register)
        return register, f"{', '.join(names.get(i, f'b{i}') for i in active)}  (0x{register:04X})"
    # Gli interi restano interi: passarli per un float (53 bit di mantissa)
    # cambiava le ultime cifre dei valori a 64 bit sopra 2^53.
    if kind == "UINT16":
        raw = int(chunk[0])
    elif kind == "INT16":
        raw = int(chunk[0]) - 65536 if chunk[0] > 32767 else int(chunk[0])
    else:
        raw = MAP_TYPE_READERS[kind](list(chunk), entry.get("order", "ABCD"))
    # 7.18.1: a video con i decimali della voce ("auto" o 0-6, value_text): 230.26 invece di
    # 230.263107. Il numero pieno (il primo valore) resta per il CSV, Copia valore e le soglie
    scale, offset = entry.get("scale", 1.0), entry.get("offset", 0.0)
    unscaled = scale == 1.0 and offset == 0.0
    value = raw if unscaled else raw * scale + offset
    if full:
        return value, full_number_text(value, entry)
    return value, value_text(value, *entry_digits(entry))


def entry_digits(entry):
    """(decimali, cifre della scala) di una voce per value_text: i decimali scelti (None =
    automatici) e, per un intero, le cifre di scala e offset (0 se non e' scalato)."""
    integer = entry.get("type") in MAP_INT_TYPES or entry.get("type") in ("BIT", "BITFIELD")
    step = step_decimals(entry.get("scale", 1.0), entry.get("offset", 0.0)) if integer else None
    return parse_decimals(entry.get("decimals")), step


def decode_map_value(entry, values, base, regtype, full=False):
    """Valore di una voce sui registri dell'ultima lettura, o il motivo per cui
    non è decodificabile. Con `full` tutte le cifre (CSV), se no i decimali della voce."""
    if values is None or not values:
        return "—"
    if regtype in BIT_TYPES:
        return tr("N/A (registri)")
    need = MAP_TYPE_REGS.get(entry["type"], 1)
    index = entry["address"] - base
    if index < 0 or index + need > len(values):
        return tr("fuori lettura")
    try:
        _, text = decode_entry(entry, values[index:index + need], full)
        return f"{text} {entry.get('unit', '')}".strip()
    except Exception:
        return "ERR"


def parse_slaves(text, minimum=1, maximum=247):
    """'1-10, 12 15' -> [1, ..., 10, 12, 15]: elenco o intervalli di ID slave,
    in ordine e senza doppioni. ValueError con un messaggio in italiano."""
    slaves = []
    tokens = str(text or "").replace(";", ",").replace(",", " ").split()
    if not tokens:
        raise ValueError(tr("scrivi un ID o un elenco, per esempio 1 oppure 1-10, 12"))
    for token in tokens:
        first, sep, last = token.partition("-")
        try:
            a = int(first)
            b = int(last) if sep else a
        except ValueError:
            raise ValueError(tr("\"{0}\" non è un ID né un intervallo (per esempio 1-10)").format(token)) from None
        if a > b:
            a, b = b, a
        if a < minimum or b > maximum:
            raise ValueError(tr("ID ammessi {0}–{1} (\"{2}\")").format(minimum, maximum, token))
        slaves.extend(range(a, b + 1))
    return sorted(set(slaves))


def slaves_text(slaves):
    """[1, 2, 3, 5] -> '1-3, 5': il contrario di parse_slaves, per i log."""
    parts, run = [], []
    for slave in sorted(set(slaves)):
        if run and slave == run[-1] + 1:
            run.append(slave)
            continue
        if run:
            parts.append(str(run[0]) if len(run) == 1 else f"{run[0]}-{run[-1]}")
        run = [slave]
    if run:
        parts.append(str(run[0]) if len(run) == 1 else f"{run[0]}-{run[-1]}")
    return ", ".join(parts)


# ---------------------------------------------------------------- LogicMachine
# Profilo Modbus di LogicMachine (Embedded Systems), riferimento:
# https://kb.logicmachine.net/misc/modbus-profile/
# { manufacturer, description, mapping: [ {name, type, address, datatype,
#   bus_datatype, writable, value_multiplier, value_base, units, read_swap} ] }
#
# Corrispondenze con la mappa di decodifica (come nella Tk 5.1):
#   * etichetta      -> name (senza i nomi dei bit dopo '|')
#   * indirizzo      -> address: entrambi offset di protocollo 0-based
#   * tabella        -> "register" (Holding) / "inputregister" (Input)
#   * BITFIELD       -> uint16: LM gestisce i bit con value_bitmask, qui non
#                       modellato; si esporta il registro e lo si rifinisce in LM
#   * gain/offset    -> value_multiplier/value_base: stessa formula (v*gain+offset)
#   * unità °C       -> bus_datatype "temperature" (DPT9), come i profili LM delle sonde
#   * ordine byte    -> read_swap, SEMPRE esplicito sui multi-registro: il default
#                       di LM è il word swap, non ABCD.
# LM non ha uint64/float64 fra i tipi oggetto: diventano int64/float32 lato bus.

LM_TABLES = {"Holding Registers": "register", "Input Registers": "inputregister"}
LM_DATATYPES = {"INT16": "int16", "UINT16": "uint16", "INT32": "int32", "UINT32": "uint32",
                "FLOAT32": "float32", "INT64": "int64", "UINT64": "uint64",
                "FLOAT64": "float64", "BITFIELD": "uint16"}
LM_BUS_DATATYPES = dict(LM_DATATYPES, UINT64="int64", FLOAT64="float32")
LM_READ_SWAP = {"ABCD": "n", "CDAB": "w", "BADC": "b", "DCBA": "bw"}
LM_TEMPERATURE_UNITS = {"°c", "c", "gradi", "celsius"}


def logicmachine_profile(entries, regtype, manufacturer, description):
    """Mappa di decodifica -> (profilo LM, nomi delle voci declassate a int64/float32)."""
    lm_type = LM_TABLES[regtype]
    mapping, downgraded = [], []
    for entry in entries:
        kind = entry["type"]
        item = {
            "name": map_display_label(entry.get("label") or "") or f"@{entry['address']} {kind}",
            "type": lm_type,
            "address": int(entry["address"]),
            "datatype": LM_DATATYPES[kind],
            "bus_datatype": LM_BUS_DATATYPES[kind],
            "writable": False,
        }
        if kind in ("UINT64", "FLOAT64"):
            downgraded.append(item["name"])
        if kind != "BITFIELD":
            unit = (entry.get("unit") or "").strip()
            scale, offset = float(entry.get("scale", 1.0)), float(entry.get("offset", 0.0))
            if unit.lower() in LM_TEMPERATURE_UNITS and kind in ("INT16", "UINT16", "FLOAT32", "FLOAT64"):
                item["bus_datatype"] = "temperature"
            if scale != 1.0:
                item["value_multiplier"] = scale
            if offset != 0.0:
                item["value_base"] = offset
            if unit and item["bus_datatype"] != "temperature":
                item["units"] = unit
        if MAP_TYPE_REGS[kind] > 1:
            item["read_swap"] = LM_READ_SWAP.get(entry.get("order", "ABCD"), "n")
        mapping.append(item)
    profile = {"manufacturer": manufacturer.strip() or "Unknown",
               "description": description.strip() or "Modbus device",
               "mapping": mapping}
    return profile, downgraded


# ---------------------------------------------------------------- server
# Il server simulato ragiona per "formato della riga": un indirizzo può
# ospitare un intero a 16 bit, un numero a 32/64 bit su più word, o una
# stringa ASCII. Formato e ordine byte/word vanno scelti una volta e usati
# sia per scrivere sia per rileggere, altrimenti il valore mostrato non
# coincide con quello che leggerebbe un client.

SERVER_RAW = "Raw (INT16/UINT16)"
SERVER_ASCII = "ASCII String"
SERVER_FORMATS = {SERVER_RAW: 1, "INT32": 2, "UINT32": 2, "FLOAT32": 2,
                  "INT64": 4, "UINT64": 4, "FLOAT64": 4, SERVER_ASCII: None}
SERVER_TABLES = {"Holding Register": "holding", "Input Register": "input",
                 "Coil": "coil", "Discrete Input": "discrete"}
SERVER_TABLE_LABELS = {v: k for k, v in SERVER_TABLES.items()}
SERVER_REGISTER_TABLES = ("holding", "input")
SIGNAL_KINDS = ["Random", "Sinusoide", "Rampa", "Triangolo", "Gradino", "Costante", "CSV"]


def _ascii_registers(text, max_registers=None):
    """Registri di una stringa ASCII. Revisione 7.18.4: una lettera accentata diventava "?"
    senza dirlo ("Città" scritto come "Citt?"); ora si rifiuta, e con `max_registers` anche
    una stringa che non entra in una sola scrittura (FC16: 123 registri)."""
    wrong = sorted({ch for ch in text if ord(ch) > 127})
    if wrong:
        raise ValueError(tr("ASCII: solo lettere senza accenti e simboli comuni (non ammessi: {0})")
                         .format(" ".join(wrong)))
    registers = list(ascii_to_registers(text))
    if max_registers is not None and len(registers) > max_registers:
        raise ValueError(tr("ASCII: al massimo {0} caratteri in una scrittura").format(max_registers * 2))
    return registers


def _parse_int(text, kind):
    """Intero scritto dal tecnico: decimale (anche con zeri davanti, "0100" = 100), 0x esadecimale,
    0b binario. Revisione 7.18.4: "0100" dava l'errore di Python in inglese."""
    try:
        return int(text, 0)
    except ValueError:
        if re.fullmatch(r"[+-]?\d+", text):
            return int(text, 10)
        raise ValueError(tr("{0}: valore intero richiesto (es. 100 o 0x64)").format(kind)) from None


def _parse_float(text, kind):
    """Numero con la virgola scritto dal tecnico, sempre finito. Revisione 7.18.4: verso un
    dispositivo NaN, infinito e 1e999 partivano come "Scritto"."""
    try:
        number = float(text.replace(",", "."))
    except ValueError:
        raise ValueError(tr("{0}: valore numerico richiesto (es. 3.14)").format(kind)) from None
    if not math.isfinite(number):
        raise ValueError(tr("{0}: valore non finito (NaN o infinito) non ammesso").format(kind))
    return number


def encode_server_value(fmt, order, text):
    """Testo inserito -> registri da scrivere nel datastore del server."""
    text = str(text).strip()
    if fmt == SERVER_ASCII:
        if not text:
            raise ValueError(tr("Stringa ASCII vuota"))
        return _ascii_registers(text)
    if fmt in ("FLOAT32", "FLOAT64"):
        try:
            number = float(text.replace(",", "."))
        except ValueError:
            raise ValueError(tr("{0}: valore numerico richiesto (es. 3.14)").format(fmt)) from None
        # BUGFIX: 1e40 non entra in un FLOAT32 (OverflowError, che la UI non
        # gestiva) e 1e400 diventava infinito senza dirlo. NaN e infinito si
        # scrivono solo se chiesti per esteso (nan, inf).
        if not math.isfinite(number) and text.lower().lstrip("+-") not in ("nan", "inf", "infinity"):
            raise ValueError(tr("{0}: valore fuori scala").format(fmt))
        writer = float32_to_registers if fmt == "FLOAT32" else float64_to_registers
        try:
            return list(writer(number, order))
        except OverflowError:
            raise ValueError(tr("{0}: valore fuori scala (al massimo ±3.4e38)").format(fmt)) from None
    try:
        number = int(text)
    except ValueError:
        raise ValueError(tr("{0}: valore intero richiesto").format(fmt)) from None
    if fmt == SERVER_RAW:
        if not -0x8000 <= number <= 0xFFFF:
            raise ValueError(tr("Raw a 16 bit: valori ammessi −32768..65535"))
        return list(int16_to_registers(number) if number < 0 else uint16_to_registers(number))
    writers = {"INT32": int32_to_registers, "UINT32": uint32_to_registers,
               "INT64": int64_to_registers, "UINT64": uint64_to_registers}
    return list(writers[fmt](number, order))


def decode_server_registers(fmt, order, registers, full=False):
    """Inverso di encode_server_value: registri -> testo a video (value_text: 229.71). Con
    `full` il valore pieno (exact_text: 229.71446183824344), per il dialogo di scrittura e il
    log: riscritto da' gli stessi registri."""
    if not registers:
        return "—"
    if fmt == SERVER_RAW:
        raw = registers[0]
        return str(raw - 0x10000 if raw > 0x7FFF else raw)
    if fmt == SERVER_ASCII:
        return f'"{registers_to_ascii(registers)}"'
    need = SERVER_FORMATS.get(fmt, 1) or 1
    if len(registers) < need:
        return "—"
    readers = {"INT32": registers_to_int32, "UINT32": registers_to_uint32,
               "FLOAT32": registers_to_float32, "INT64": registers_to_int64,
               "UINT64": registers_to_uint64, "FLOAT64": registers_to_float64}
    value = readers[fmt](registers[:need], order)
    return exact_text(value, fmt) if full else value_text(value)


def encode_for_write(kind, text, order, regtype):
    """Testo inserito dall'utente -> lista di valori da scrivere.

    Coils: [0|1]. Holding: registri 0..65535 (INT16 negativi convertiti).
    """
    text = str(text).strip()
    if regtype == "Coils":
        lowered = text.lower()
        if lowered in ("1", "on", "true", "vero"):
            return [1]
        if lowered in ("0", "off", "false", "falso"):
            return [0]
        raise ValueError(tr("Coil: valori ammessi 0, 1, ON, OFF"))
    if not text:
        raise ValueError(tr("Valore mancante"))
    if kind == "ASCII":
        return _ascii_registers(text, MAX_WRITE_REGISTERS)
    if kind in INTERPRET_WRITERS:
        number = _parse_float(text, kind) if kind.startswith("FLOAT") else _parse_int(text, kind)
        try:
            return list(INTERPRET_WRITERS[kind](number, order))
        except (OverflowError, struct.error):
            limit = tr(" (al massimo ±3.4e38)") if kind == "FLOAT32" else ""
            raise ValueError(tr("{0}: valore fuori scala").format(kind) + limit) from None
    number = _parse_int(text, tr("Registro a 16 bit"))
    if -32768 <= number < 0:
        return [number + 65536]
    if 0 <= number <= 65535:
        return [number]
    raise ValueError(tr("Registro a 16 bit: valori ammessi -32768..65535"))
