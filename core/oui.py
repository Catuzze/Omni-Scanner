"""Produttore della scheda di rete dal MAC, senza Qt.

I primi 24, 28 o 36 bit di un MAC "globale" sono un blocco che la IEEE Registration Authority
assegna a un produttore (registri MA-L, MA-M, MA-S e i vecchi IAB). L'elenco sta in
core/oui.tsv.gz, una riga "PREFISSO<TAB>Produttore" per blocco (6, 7 o 9 cifre esadecimali),
scritto da tools/oui_genera.py dal registro pubblico; vince il prefisso piu' lungo.

    vendor("00:1B:1B:12:34:56")       -> "Siemens"
    describe("02:11:22:33:44:55")     -> {"vendor": "", "kind": "locale"}

`kind` dice che indirizzo e':
- "globale": assegnato dal produttore della scheda (il prefisso dice chi e');
- "locale": amministrato localmente (bit 0x02 del primo byte): di solito il MAC casuale di
  telefoni e PC sul Wi-Fi o una macchina virtuale; il prefisso non e' di nessun produttore;
- "multicast": indirizzo di gruppo (bit 0x01); il produttore e' chi possiede il blocco con quel
  bit spento (01-00-5E: IANA, 01-80-C2: IEEE 802.1), se il blocco non e' locale;
- "broadcast": FF-FF-FF-FF-FF-FF, tutti;
- "": non e' un MAC (o e' tutto zero, che non e' una scheda).

Il file si carica alla prima domanda, una volta sola anche con piu' thread. Se manca o e'
rovinato il produttore resta vuoto e il resto funziona. Nell'exe il file va incluso dallo
.spec in core/ (accanto ai moduli, sotto sys._MEIPASS).
"""
import gzip
import re
import sys
import threading
import zlib
from pathlib import Path

_BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
DATA = _BASE / "core" / "oui.tsv.gz"
LENGTHS = (9, 7, 6)            # cifre esadecimali dei prefissi, dal piu' lungo

GLOBAL, LOCAL, MULTICAST, BROADCAST = "globale", "locale", "multicast", "broadcast"

_HEX = "0123456789ABCDEF"
_SEPARATED = re.compile(r"[0-9A-Fa-f]{1,2}([:-])(?:[0-9A-Fa-f]{1,2}\1){4}[0-9A-Fa-f]{1,2}")
_DOTTED = re.compile(r"[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}")
_PLAIN = re.compile(r"[0-9A-Fa-f]{12}")

_lock = threading.Lock()
_table = None


def _digits(mac):
    """Le 12 cifre esadecimali maiuscole del MAC, o "" se non e' un MAC. Accetta
    AA:BB:CC:DD:EE:FF, AA-BB-CC-DD-EE-FF (anche con cifre singole, 0:1b:...), aabb.ccdd.eeff,
    aabbccddeeff e i 6 byte grezzi."""
    if isinstance(mac, (bytes, bytearray, memoryview)):
        raw = bytes(mac)
        return raw.hex().upper() if len(raw) == 6 else ""
    if not isinstance(mac, str):
        return ""
    text = mac.strip()
    if _SEPARATED.fullmatch(text):
        return "".join(part.zfill(2) for part in re.split(r"[:-]", text)).upper()
    if _DOTTED.fullmatch(text):
        return text.replace(".", "").upper()
    if _PLAIN.fullmatch(text):
        return text.upper()
    return ""


def normalize(mac):
    """Il MAC come AA:BB:CC:DD:EE:FF, o "" se non e' un MAC."""
    digits = _digits(mac)
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)) if digits else ""


def _read(path):
    table, names = {}, {}
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        for line in lines:
            if not line.strip() or line.startswith("#"):
                continue
            prefix, _tab, name = line.rstrip("\r\n").partition("\t")
            prefix, name = prefix.strip().upper(), name.strip()
            if len(prefix) in LENGTHS and name and all(c in _HEX for c in prefix):
                # un nome solo in memoria per tutti i blocchi dello stesso produttore
                table[prefix] = names.setdefault(name, name)
    return table


def _load():
    """L'elenco {prefisso: produttore}, letto una volta sola; {} se il file manca o e'
    rovinato (e non si riprova a ogni MAC)."""
    global _table
    table = _table
    if table is not None:
        return table
    with _lock:
        if _table is None:
            try:
                _table = _read(DATA)
            except (OSError, EOFError, UnicodeDecodeError, zlib.error, ValueError):
                _table = {}
        return _table


def _reset():
    """Per le prove: il prossimo uso rilegge DATA."""
    global _table
    with _lock:
        _table = None


def ready():
    """True se l'elenco e' gia' stato letto (o si e' gia' visto che manca), senza leggerlo:
    chi non puo' aspettare il primo caricamento (il thread dell'interfaccia) chiede prima
    questo e, se e' False, fa leggere l'elenco in un thread (available())."""
    return _table is not None


def available():
    """True se l'elenco dei produttori c'e' (file presente e leggibile)."""
    return bool(_load())


def count():
    """Quanti blocchi ci sono nell'elenco."""
    return len(_load())


def _lookup(digits):
    table = _load()
    for length in LENGTHS:
        name = table.get(digits[:length])
        if name:
            return name
    return ""


def describe(mac):
    """{"vendor": produttore o "", "kind": "globale" | "locale" | "multicast" | "broadcast" | ""}."""
    digits = _digits(mac)
    if not digits or digits == "0" * 12:
        return {"vendor": "", "kind": ""}
    if digits == "F" * 12:
        return {"vendor": "", "kind": BROADCAST}
    first = int(digits[:2], 16)
    if first & 0x02:
        # il prefisso lo ha scelto chi gestisce la rete o il sistema, non un produttore
        return {"vendor": "", "kind": MULTICAST if first & 0x01 else LOCAL}
    if first & 0x01:
        return {"vendor": _lookup(f"{first & 0xFE:02X}" + digits[2:]), "kind": MULTICAST}
    return {"vendor": _lookup(digits), "kind": GLOBAL}


def vendor(mac):
    """Il produttore della scheda con questo MAC, o "" se non si sa (MAC non valido, locale,
    broadcast, blocco non nell'elenco, file mancante)."""
    return describe(mac)["vendor"]
