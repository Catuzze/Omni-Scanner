"""Mappa automatica di un dispositivo sconosciuto (6.5, versione di prova).

Senza la mappa del costruttore un dispositivo Modbus e' una scatola nera. Qui
la si ricostruisce in tre passi, senza Qt:

  1. esplorazione (explore_table): quali indirizzi esistono. Si legge a
     blocchi; un blocco rifiutato (eccezione 02) si divide a meta' finche' non
     si trova il confine, cosi' il costo e' proporzionale ai buchi e non
     all'intervallo;
  2. campionamento (sample_tables): gli indirizzi trovati si rileggono piu'
     volte, per vedere cosa resta fermo, cosa cambia e cosa cresce;
  3. deduzione (infer_registers): per ogni gruppo di registri contigui si
     provano i tipi (testo ASCII, FLOAT32/64 nei quattro ordini, interi a 32 e
     64 bit, contatori, INT16, registri di stato) e si sceglie la
     combinazione piu' credibile. Ogni proposta ha un'affidabilita' e il
     motivo, perche' il tecnico possa confermarla o correggerla.

Sono proposte, non certezze: servono valori che cambiano nel tempo, e due
registri a 16 bit possono sembrare un FLOAT32. Le voci "bassa" vanno
controllate con la Lettura registri.
"""
import math
import struct
import time
from dataclasses import dataclass, field

from .decoding import BIT_TYPES, read_limit
from .modbus import (
    ModbusError, registers_to_float32, registers_to_float64, registers_to_int32, registers_to_uint32,
    registers_to_uint64,
)
from .i18n import N_, tr

# Blocco di esplorazione: 100 registri li accettano quasi tutti i dispositivi.
EXPLORE_BLOCK_REGISTERS = 100
EXPLORE_BLOCK_BITS = 512
# Sotto questa dimensione un blocco rifiutato si legge indirizzo per indirizzo.
EXPLORE_SPLIT_FLOOR = 8
# Blocchi di fila senza risposta dopo i quali si smette: il dispositivo tace.
EXPLORE_MAX_SILENT = 3
# Eccezioni 05 e 06 (dispositivo occupato): si riprova dopo una pausa, e se
# resta occupato l'indirizzo non si da' per assente (non si sa).
BUSY_CODES = (5, 6)
EXPLORE_BUSY_RETRIES = 2
EXPLORE_BUSY_PAUSE_S = 0.3

LEVELS = ((0.75, "alta"), (0.5, "media"), (0.0, "bassa"))
ORDERS = ("ABCD", "CDAB", "BADC", "DCBA")


def level(confidence):
    return next(name for threshold, name in LEVELS if confidence >= threshold)


# ------------------------------------------------------------------ intervalli
def parse_ranges(text, minimum=0, maximum=65535):
    """'0-1999, 3000-3100 40000' -> [(0, 1999), (3000, 3100), (40000, 40000)],
    ordinati e fusi. ValueError con un messaggio in italiano."""
    tokens = str(text or "").replace(";", ",").replace(",", " ").split()
    if not tokens:
        raise ValueError(tr("scrivi un intervallo, per esempio 0-1999"))
    ranges = []
    for token in tokens:
        first, sep, last = token.partition("-")
        try:
            a = int(first)
            b = int(last) if sep else a
        except ValueError:
            raise ValueError(tr("\"{0}\" non è un indirizzo né un intervallo (per esempio 0-1999)").format(token)) from None
        if a > b:
            a, b = b, a
        if a < minimum or b > maximum:
            raise ValueError(tr("indirizzi ammessi {0}–{1} (\"{2}\")").format(minimum, maximum, token))
        ranges.append((a, b))
    merged = []
    for a, b in sorted(ranges):
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def ranges_text(addresses):
    """[0, 1, 2, 5] -> '0–2, 5'."""
    parts = []
    for a, b in compress(addresses):
        parts.append(str(a) if a == b else f"{a}–{b}")
    return ", ".join(parts)


def compress(addresses):
    """Indirizzi -> [(inizio, fine)] contigui."""
    runs = []
    for address in sorted(set(addresses)):
        if runs and address == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], address)
        else:
            runs.append((address, address))
    return runs


# ------------------------------------------------------------------ esplorazione
@dataclass
class TableExplore:
    regtype: str
    values: dict = field(default_factory=dict)      # indirizzo -> valore letto
    absent: list = field(default_factory=list)      # indirizzi rifiutati (eccezione)
    silent: list = field(default_factory=list)      # indirizzi senza risposta
    busy: list = field(default_factory=list)        # indirizzi con il dispositivo sempre occupato
    requests: int = 0
    unsupported: str = ""                           # la tabella intera non c'e' (eccezione 01)
    stopped: str = ""                               # perche' l'esplorazione si e' fermata prima

    @property
    def found(self):
        return len(self.values)


def _attempt(read, regtype, address, count):
    """('ok', valori) | ('rejected', eccezione) | ('silent', messaggio) |
    ('busy', messaggio) | ('unsupported', messaggio). Gli errori di
    connessione salgono al chiamante: senza linea non si esplora.

    BUGFIX (slave occupato dato per assente): solo le eccezioni 02 e 03 (e le
    altre del dispositivo) dicono che l'indirizzo non c'e'. Con 05/06 il
    dispositivo e' occupato: si riprova, e se resta occupato l'esito e'
    inconcludente, come un silenzio. 0A/0B vengono dal gateway: dietro non
    risponde nessuno."""
    for attempt in range(EXPLORE_BUSY_RETRIES + 1):
        try:
            return "ok", list(read(regtype, address, count))
        except ModbusError as exc:
            if exc.category == "connection":
                raise
            if exc.category != "modbus":
                return "silent", exc.message
            if exc.code == 1:
                return "unsupported", exc.message
            if exc.code in (10, 11):
                return "silent", exc.message
            if exc.code in BUSY_CODES:
                if attempt < EXPLORE_BUSY_RETRIES:
                    time.sleep(EXPLORE_BUSY_PAUSE_S)
                    continue
                return "busy", exc.message
            return "rejected", exc
    return "busy", ""


def explore_table(read, regtype, ranges, block=None, stop=None, progress=None):
    """Esplora gli intervalli di una tabella. read(regtype, inizio, quantita')
    legge una volta sola (engine.read_table_once). progress(fatti, totali,
    trovati) a ogni domanda; stop() -> True per fermarsi.

    Un blocco rifiutato si divide in due: se una meta' risponde, si continua a
    dividere l'altra (un buco in una zona piena si trova in poche domande); se
    le rifiuta tutte e due, la zona e' quasi vuota e si legge un indirizzo per
    volta. Non c'e' modo piu' rapido: un dispositivo che rifiuta ogni lettura
    con dentro un buco lascia trovare un registro isolato solo leggendolo da
    solo."""
    stop = stop or (lambda: False)
    bits = regtype in BIT_TYPES
    block = min(int(block or (EXPLORE_BLOCK_BITS if bits else EXPLORE_BLOCK_REGISTERS)), read_limit(regtype))
    result = TableExplore(regtype)
    state = {"done": 0, "silent_blocks": 0}
    total = sum(b - a + 1 for a, b in ranges)

    class _Stop(Exception):
        pass

    def ask(a, n):
        """Una domanda: 'ok', 'rejected' o 'silent' (i valori finiscono nel risultato)."""
        if stop():
            result.stopped = result.stopped or tr("fermata")
            raise _Stop
        outcome, data = _attempt(read, regtype, a, n)
        result.requests += 1
        if outcome == "unsupported":
            result.unsupported = data
            raise _Stop
        if outcome == "ok":
            state["silent_blocks"] = 0
            for offset, value in enumerate(data[:n]):
                result.values[a + offset] = int(value)
            state["done"] += n
        elif outcome in ("silent", "busy"):     # la zona si salta: non si sa cosa c'e'
            (result.silent if outcome == "silent" else result.busy).extend(range(a, a + n))
            state["done"] += n
            state["silent_blocks"] += 1
            if state["silent_blocks"] >= EXPLORE_MAX_SILENT:
                what = tr("senza risposta") if outcome == "silent" else tr("con il dispositivo occupato")
                result.stopped = tr("{0} blocchi di fila {1} ({2})").format(state['silent_blocks'], what, data)
                raise _Stop
        else:
            state["silent_blocks"] = 0
            if n == 1:
                result.absent.append(a)
                state["done"] += 1
        if progress:
            progress(state["done"], total, result.found)
        return outcome

    def one_by_one(a, n):
        for x in range(a, a + n):
            ask(x, 1)

    def rejected(a, n):
        """Il blocco [a, a+n) e' stato rifiutato: dove sono i buchi?"""
        if n <= EXPLORE_SPLIT_FLOOR:
            one_by_one(a, n)
            return
        half = n // 2
        left = ask(a, half)
        right = ask(a + half, n - half)
        if left == "rejected" and right == "rejected":
            one_by_one(a, n)             # quasi vuoto: dividere ancora costerebbe di piu'
            return
        if left == "rejected":
            rejected(a, half)
        if right == "rejected":
            rejected(a + half, n - half)

    try:
        for first, last in ranges:
            address = first
            while address <= last:
                count = min(block, last - address + 1)
                if ask(address, count) == "rejected":
                    if count == 1:
                        pass
                    else:
                        rejected(address, count)
                address += count
    except _Stop:
        pass
    return result


# ------------------------------------------------------------------ campionamento
def sample_tables(read, addresses, samples=10, interval_s=1.0, stop=None, progress=None):
    """Rilegge gli indirizzi trovati `samples` volte, uno ogni `interval_s`;
    addresses: {tabella: [indirizzi]}. A ogni istante si leggono tutte le
    tabelle, cosi' i campioni sono allineati nel tempo (servono al clone). Si
    leggono solo blocchi di indirizzi che hanno gia' risposto, quindi non
    capitano rifiuti; una lettura fallita lascia None.
    -> ({tabella: {indirizzo: [valori]}}, [istanti in s dall'inizio])."""
    stop = stop or (lambda: False)
    plan = {}
    for regtype, found in addresses.items():
        limit = min(read_limit(regtype),
                    EXPLORE_BLOCK_BITS if regtype in BIT_TYPES else EXPLORE_BLOCK_REGISTERS)
        runs = []
        for a, b in compress(found):
            while a <= b:
                n = min(limit, b - a + 1)
                runs.append((a, n))
                a += n
        plan[regtype] = runs
    series = {regtype: {address: [] for address in sorted(set(found))} for regtype, found in addresses.items()}
    times = []
    samples = max(1, int(samples))
    start = time.monotonic()
    for index in range(samples):
        if stop():
            break
        tick = time.monotonic()
        times.append(round(tick - start, 3))
        for regtype, runs in plan.items():
            for a, n in runs:
                try:
                    data = list(read(regtype, a, n))
                except ModbusError as exc:
                    if exc.category == "connection":
                        raise
                    data = [None] * n
                for offset in range(n):
                    value = data[offset] if offset < len(data) else None
                    series[regtype][a + offset].append(None if value is None else int(value))
        if progress:
            progress(index + 1, samples)
        if index + 1 < samples:
            wait = interval_s - (time.monotonic() - tick)
            while wait > 0 and not stop():
                time.sleep(min(0.05, wait))
                wait -= 0.05
    return series, times


# ------------------------------------------------------------------ deduzione
@dataclass
class Proposal:
    address: int
    width: int
    type: str               # tipo della mappa (FLOAT32, UINT16...), "ASCII" per i testi, "BIT"
    order: str
    confidence: float
    value: str              # ultimo valore, decodificato
    trend: str              # "costante", "varia 229.1 … 231.4", "cresce"
    reason: str
    name: str = ""          # "Frequenza?" quando il valore lo suggerisce
    unit: str = ""
    scale: float = 1.0

    @property
    def level(self):
        return level(self.confidence)

    def label(self):
        return self.name or f"{self.type} {self.address}"


def _f32(value):
    return struct.unpack(">f", struct.pack(">f", value))[0]


def _digits(value, single):
    """Cifre significative del decimale piu' corto che da' esattamente questo
    float: 230.1 -> 4, 49.95 -> 4, 8388609.0 -> 7. I bit a caso letti come
    float ne vogliono quasi sempre 7 (o 17 per un FLOAT64); le costanti vere
    di un dispositivo (230.0, 49.98, 100.0) poche."""
    if value == 0:
        return 1
    for digits in range(1, 8 if single else 16):
        shortest = float(f"{value:.{digits}g}")
        if (_f32(shortest) == value) if single else (shortest == value):
            return digits
    return 99


def _plausible(value):
    return math.isfinite(value) and (value == 0 or 1e-4 <= abs(value) <= 1e9)


def _trend(values, fmt=lambda v: f"{v:g}"):
    if not values:
        return "—"
    if all(v == values[0] for v in values):
        return tr("costante")
    if all(b >= a for a, b in zip(values, values[1:])):
        return tr("cresce {0} → {1}").format(fmt(values[0]), fmt(values[-1]))
    return tr("varia {0} … {1}").format(fmt(min(values)), fmt(max(values)))


def _increasing(values):
    """Cresce sempre, con almeno tre valori diversi: una misura che in poche
    letture passa da 318 a 319 non e' ancora un contatore."""
    return len(set(values)) >= 3 and all(b >= a for a, b in zip(values, values[1:]))


def _float_hint(values):
    """Grandezze tipiche di un analizzatore di rete: nome, unita'."""
    lo, hi = min(values), max(values)
    if (49.5 <= lo and hi <= 50.5) or (59.5 <= lo and hi <= 60.5):
        return tr("Frequenza?"), "Hz", 0.2
    if 180 <= lo and hi <= 260:
        return tr("Tensione fase-neutro?"), "V", 0.1
    if 340 <= lo and hi <= 450:
        return tr("Tensione concatenata?"), "V", 0.1
    if all(0.3 <= abs(v) <= 1 for v in values) and any(abs(v) != 1 for v in values):
        return tr("Fattore di potenza?"), "", 0.0
    return "", "", 0.0


def _int_hint(values):
    """Interi scalati: 2301 = 230,1 V con scala 0,1."""
    lo, hi = min(values), max(values)
    for low, high, name, unit, scale in (
            (1800, 2600, N_("Tensione?"), "V", 0.1), (4950, 5050, N_("Frequenza?"), "Hz", 0.01),
            (5950, 6050, N_("Frequenza?"), "Hz", 0.01), (495, 505, N_("Frequenza?"), "Hz", 0.1),
            (595, 605, N_("Frequenza?"), "Hz", 0.1)):
        if low <= lo and hi <= high:
            return tr(name), unit, scale
    return "", "", 1.0


def _complete(series, addresses):
    """Campioni in cui tutti gli indirizzi hanno un valore (una lettura fallita
    lascia None)."""
    columns = [series[a] for a in addresses]
    return [list(row) for row in zip(*columns) if None not in row]


def _candidate_float(rows, width, order):
    reader = registers_to_float32 if width == 2 else registers_to_float64
    try:
        values = [reader(row, order) for row in rows]
    except Exception:
        return None
    if not values or all(all(r == 0 for r in row) for row in rows):
        return None
    if not all(_plausible(v) for v in values):
        return None
    if order in ("BADC", "DCBA") and all(r < 0x1000 for row in rows for r in row):
        # piccoli interi (322 e 0) con i byte scambiati danno float "tondi" (32.25):
        # sono interi, non un float con un ordine raro
        return None
    single = width == 2
    digits = [_digits(v, single) for v in values]
    name, unit, bonus = _float_hint(values)
    if all(v == values[0] for v in values):
        # costante: due registri qualsiasi (19200 baud e 1) letti come float
        # danno 8388609.0; una costante vera e' un decimale corto (230.0, 49.98)
        if digits[0] > (5 if single else 10):
            confidence, reason = 0.3, tr("costante che letta come float dà un numero strano")
        else:
            confidence = 0.6 + (0.15 if digits[0] <= (3 if single else 6) else 0.0)
            reason = tr("costante che letta come float è un decimale corto")
    else:
        # una misura viva ha tutte le cifre (230.2245): qui contano solo che
        # il valore sia sensato e che vari con continuita'
        confidence = 0.55
        top = max(abs(v) for v in values) or 1.0
        spread = (max(values) - min(values)) / top
        if spread > 2:
            confidence -= 0.3
        elif spread < 0.5:
            confidence += 0.15
        reason = tr("misura che varia con continuità, letta come float")
    confidence += bonus
    if order in ("BADC", "DCBA"):
        confidence -= 0.05              # byte scambiati: esistono, ma sono rari
    if all(abs(v) < 0.01 for v in values):
        confidence -= 0.1               # grandezze minuscole: poco probabili
    kind = "FLOAT32" if single else "FLOAT64"
    return Proposal(0, width, kind, order, min(confidence, 0.97), f"{values[-1]:.6g}", _trend(values, lambda v: f"{v:.6g}"),
                    reason, name, unit)


def _candidate_int32(rows, order):
    words = [row if order == "ABCD" else [row[1], row[0]] for row in rows]
    his = [w[0] for w in words]
    los = [w[1] for w in words]
    unsigned = [registers_to_uint32(row, order) for row in rows]
    if all(v == 0 for v in unsigned):
        return None
    if all(h == 0xFFFF for h in his) and all(lo >= 0x8000 for lo in los):
        values = [registers_to_int32(row, order) for row in rows]
        return Proposal(0, 2, "INT32", order, 0.75, str(values[-1]), _trend(values),
                        tr("numero negativo su 32 bit (parte alta 0xFFFF)"))
    # in un contatore cambia prima la parte bassa: se cambia solo quella alta,
    # le due word vanno lette nell'ordine opposto
    if _increasing(unsigned) and any(h != 0 for h in his) and len(set(los)) > 1:
        # anche un float positivo che cresce, letto come intero, cresce: sopra
        # 0x10000000 (268 milioni) e' piu' facile che sia un float
        confidence = 0.85 if unsigned[-1] < 0x10000000 else 0.5
        return Proposal(0, 2, "UINT32", order, confidence, str(unsigned[-1]), _trend(unsigned),
                        tr("cresce sempre, oltre 65535: un contatore"), tr("Contatore?"))
    if all(h == 0 for h in his):
        if _increasing(unsigned):
            return Proposal(0, 2, "UINT32", order, 0.55, str(unsigned[-1]), _trend(unsigned),
                            tr("cresce sempre: contatore a 32 bit (per ora nella parte bassa)"), tr("Contatore?"))
        if all(lo != 0 for lo in los) and not any(lo >= 0xF000 for lo in los):
            return Proposal(0, 2, "UINT32", order, 0.4, str(unsigned[-1]), _trend(unsigned),
                            tr("parte alta a 0: intero a 32 bit, oppure un registro a 0 e uno a 16 bit"))
        return None
    if all(0 < h <= 0x00FF for h in his) and len(set(his)) == 1 and len(set(los)) > 1:
        return Proposal(0, 2, "UINT32", order, 0.4, str(unsigned[-1]), _trend(unsigned),
                        "parte alta piccola: intero a 32 bit")
    return None


def _candidate_uint64(rows, order):
    values = [registers_to_uint64(row, order) for row in rows]
    if not _increasing(values) or max(values) < 65536:
        return None
    # come per i 32 bit: in un contatore cambia la word meno significativa
    lowest = [row[3] if order in ("ABCD", "BADC") else row[0] for row in rows]
    if len(set(lowest)) < 2:
        return None
    if max(values) < 2 ** 32:
        # la parte alta e' a 0: piu' probabile un contatore a 32 bit seguito da
        # registri a 0 (che vince, se c'e')
        return Proposal(0, 4, "UINT64", order, 0.35, str(values[-1]), _trend(values),
                        tr("cresce sempre: contatore a 64 bit, o a 32 bit seguito da registri a 0"), tr("Contatore?"))
    return Proposal(0, 4, "UINT64", order, 0.6, str(values[-1]), _trend(values),
                    tr("cresce sempre: contatore a 64 bit"), tr("Contatore?"))


def _candidate_single(values):
    if all(v == 0 for v in values):
        return Proposal(0, 1, "UINT16", "ABCD", 0.15, "0", tr("costante"),
                        tr("vale sempre 0: non si può dire di più"))
    if any(v >= 0x8000 for v in values) and all(v >= 0xF000 or v < 0x1000 for v in values):
        signed = [v - 65536 if v >= 0x8000 else v for v in values]
        return Proposal(0, 1, "INT16", "ABCD", 0.6, str(signed[-1]), _trend(signed), "piccolo numero negativo")
    if len(set(values)) > 1 and not _increasing(values):
        # registro di stato: a ogni cambio si accendono o spengono uno o due bit,
        # sempre gli stessi e non solo quelli bassi (45 <-> 46 e' una misura)
        flips = [a ^ b for a, b in zip(values, values[1:]) if a != b]
        toggled = 0
        for f in flips:
            toggled |= f
        if (flips and all(bin(f).count("1") <= 2 for f in flips) and bin(toggled).count("1") <= 4
                and toggled >= 8):
            bits = ", ".join(f"b{i}" for i in range(16) if toggled & (1 << i))
            return Proposal(0, 1, "BITFIELD", "ABCD", 0.55, f"0x{values[-1]:04X}", f"cambiano i bit {bits}",
                            tr("a ogni cambio si accendono o spengono singoli bit: registro di stato"))
    if _increasing(values):
        return Proposal(0, 1, "UINT16", "ABCD", 0.5, str(values[-1]), _trend(values),
                        tr("cresce sempre: contatore a 16 bit"), tr("Contatore?"))
    name, unit, scale = _int_hint(values)
    reason = "intero a 16 bit"
    if name:
        reason += tr(", come {0} con scala {1:g}").format(name.rstrip('?').lower(), scale)
    return Proposal(0, 1, "UINT16", "ABCD", 0.45 if name else 0.4, str(values[-1]), _trend(values), reason,
                    name, unit, scale)


def _ascii_stretches(series, run):
    """Tratti di almeno 2 registri costanti che, letti come testo, danno
    caratteri stampabili con almeno una lettera: numeri di serie, modelli."""
    def text_of(address):
        values = [v for v in series[address] if v is not None]
        if not values or any(v != values[0] for v in values):
            return None
        hi, lo = values[0] >> 8, values[0] & 0xFF
        if all(b == 0 or 0x20 <= b <= 0x7E for b in (hi, lo)) and (hi or lo):
            return bytes(b for b in (hi, lo) if b).decode("ascii")
        return None

    stretches, current = [], []
    for address in run:
        text = text_of(address)
        if text is not None:
            current.append((address, text))
            continue
        if len(current) >= 2:
            stretches.append(current)
        current = []
    if len(current) >= 2:
        stretches.append(current)
    found = []
    for stretch in stretches:
        text = "".join(t for _, t in stretch).strip()
        letters = sum(ch.isalpha() for ch in text)
        alnum = sum(ch.isalnum() for ch in text)
        # i testi dei dispositivi: "EM24DINAV93", "iEM3255", "SN:1234", "V1.02"
        if (len(text) >= 4 and letters >= 2 and alnum >= 0.75 * len(text)
                and not any(ch in "\\^`{|}~[]<>\"'" for ch in text)):
            found.append((stretch[0][0], len(stretch), text))
    return found


def infer_registers(series):
    """{indirizzo: [campioni]} di una tabella di registri -> [Proposal]. Per
    ogni gruppo di indirizzi contigui si sceglie la combinazione di tipi con
    l'affidabilita' complessiva piu' alta (programmazione dinamica: ogni voce
    conta per affidabilita' x registri occupati)."""
    proposals = []
    for first, last in compress(a for a, v in series.items() if any(x is not None for x in v)):
        run = list(range(first, last + 1))
        options = {address: [] for address in run}      # inizio -> [Proposal]
        for start, width, text in _ascii_stretches(series, run):
            options[start].append(Proposal(start, width, "ASCII", "ABCD", 0.85 if width >= 4 else 0.6, text,
                                           tr("costante"),
                                           tr("caratteri leggibili: un testo (modello, numero di serie)")))
        for address in run:
            single = [v for v in series[address] if v is not None]
            if single:
                p = _candidate_single(single)
                p.address = address
                options[address].append(p)
            for width in (2, 4):
                span = list(range(address, address + width))
                if span[-1] > last:
                    continue
                rows = _complete(series, span)
                if not rows:
                    continue
                candidates = []
                for order in ORDERS:
                    candidates.append(_candidate_float(rows, width, order))
                    if width == 2 and order in ("ABCD", "CDAB"):
                        candidates.append(_candidate_int32(rows, order))
                    if width == 4 and order in ("ABCD", "CDAB"):
                        candidates.append(_candidate_uint64(rows, order))
                for p in candidates:
                    if p is not None:
                        p.address = address
                        options[address].append(p)
        # best[a] = (punteggio da a alla fine del gruppo, proposta scelta in a).
        # BUGFIX (memoria): prima ogni indirizzo teneva la sua copia del
        # percorso intero, O(n^2) su un gruppo lungo (224 MB su 8000 registri
        # contigui, decine di GB su un PLC che risponde a tutti i 65536). Ora
        # si tiene solo la scelta e il percorso si ricostruisce alla fine.
        # A parita' si preferisce l'ordine piu' comune (quello elencato prima).
        best = {last + 1: (0.0, None)}
        for address in reversed(run):
            choice = (-1.0, None)
            for p in options[address]:
                end = address + p.width
                if end not in best:
                    continue
                score = _score(p, series) + best[end][0]
                if score > choice[0] + 1e-9:
                    choice = (score, p)
            best[address] = choice
        chosen = []
        address = first
        while address <= last and best[address][1] is not None:
            chosen.append(best[address][1])
            address += best[address][1].width
        _flag_shifted_floats(chosen, options, series)
        proposals.extend(chosen)
    return proposals


# Punteggio di un registro sempre a 0 letto da solo (vedi _candidate_single).
ZERO_SCORE = 0.15


def _zero_words(p, series):
    return [a for a in range(p.address, p.address + p.width)
            if all(v in (0, None) for v in series[a])]


def _score(p, series):
    """Punteggio nella programmazione dinamica: affidabilita' x registri.

    BUGFIX (float spostato di un registro): in un float un registro sempre a
    0 vale quanto uno 0 letto da solo. Prima uno 0 accanto a un float
    (0, 16944, 62922) diventava la parte bassa di un float CDAB "tondo" (44.0)
    e vinceva, con affidabilita' alta, sul float vero ABCD che parte un
    registro dopo (44.24)."""
    if p.type not in ("FLOAT32", "FLOAT64"):
        return p.confidence * p.width
    zeros = len(_zero_words(p, series))
    return p.confidence * (p.width - zeros) + ZERO_SCORE * zeros


def _flag_shifted_floats(chosen, options, series):
    """Un FLOAT32 scelto con un registro sempre a 0 e' ambiguo se la sua parte
    non nulla, letta insieme al registro dall'altra parte, da' un altro float
    nell'ordine piu' comune (ABCD) o almeno altrettanto affidabile: non resta
    ad affidabilita' alta e la nota dice l'alternativa. (Un 50.0 ABCD preceduto
    da un registro qualsiasi non si tocca: ABCD e' l'ordine piu' comune.)"""
    for p in chosen:
        zeros = _zero_words(p, series)
        if p.type != "FLOAT32" or not zeros:
            continue
        nonzero = set(range(p.address, p.address + p.width)) - set(zeros)
        alternatives = [q for start in (p.address - 1, p.address + 1) for q in options.get(start, ())
                        if q.type == "FLOAT32" and q.value != p.value
                        and nonzero & set(range(q.address, q.address + q.width))
                        and ((q.order == "ABCD" and p.order != "ABCD") or q.confidence >= p.confidence)]
        if not alternatives:
            continue
        q = max(alternatives, key=lambda q: q.confidence)
        p.confidence = min(p.confidence, 0.6)
        p.reason += tr("; oppure FLOAT32 {0} da {1} = {2}").format(q.order, q.address, q.value)


def infer_bits(series):
    """Coil e ingressi: un bit, ON o OFF. Si segnala solo se cambia."""
    out = []
    for address in sorted(series):
        values = [v for v in series[address] if v is not None]
        if not values:
            continue
        changes = len(set(values)) > 1
        out.append(Proposal(address, 1, "BIT", "ABCD", 0.9, "ON" if values[-1] else "OFF",
                            tr("cambia") if changes else tr("costante"), tr("bit leggibile")))
    return out


def summary(proposals):
    """'24 valori: 8 alta, 10 media, 6 bassa affidabilità'."""
    counts = {"alta": 0, "media": 0, "bassa": 0}
    for p in proposals:
        counts[p.level] += 1
    total = len(proposals)
    return (tr("{0} {1}: {2} ad affidabilità alta, {3} media, {4} bassa").format(total, tr('valore' if total == 1 else 'valori'), counts['alta'], counts['media'], counts['bassa']))


def to_map_entries(proposals, minimum="media"):
    """Proposte -> voci della mappa di decodifica (profilo .json). I testi e i
    registri sempre a 0 restano fuori; minimum: livello minimo da includere."""
    keep = {"alta": ("alta",), "media": ("alta", "media"), "bassa": ("alta", "media", "bassa")}[minimum]
    entries = []
    for p in proposals:
        if p.type in ("ASCII", "BIT") or p.level not in keep:
            continue
        entries.append({"address": p.address, "type": p.type, "order": p.order, "label": p.label(),
                        "scale": p.scale, "offset": 0.0, "unit": p.unit})
    return entries
