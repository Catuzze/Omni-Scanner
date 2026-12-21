"""Nomi delle proprieta' proprietarie dei produttori BACnet, senza Qt.

Le proprieta' con numero 512 e oltre le definisce il produttore: il dispositivo manda solo il
numero. core/vendor_properties.csv ha i nomi noti per vendor ID (Siemens, Sauter, Beckhoff,
Bosch...), una riga "vendor,property,name"; le righe con # sono commenti.

    property_name(7, 3000)   -> "User designation"
    property_name(7, 99999)  -> ""

Il file si legge alla prima domanda, una volta sola anche con piu' thread (1.300 righe: pochi
millisecondi). Se manca o e' rovinato i nomi restano vuoti e il resto funziona. Nell'exe il file
va incluso dallo .spec in core/.
"""
import csv
import sys
import threading
from pathlib import Path

_BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
DATA = _BASE / "core" / "vendor_properties.csv"

_lock = threading.Lock()
_table = None


def _read(path):
    table = {}
    with open(path, encoding="utf-8", newline="") as f:
        rows = csv.reader(line for line in f if line.strip() and not line.startswith("#"))
        for row in rows:
            if len(row) != 3 or not row[0].strip().isdigit() or not row[1].strip().isdigit():
                continue                                    # intestazione o riga rovinata
            name = row[2].strip()
            if name:
                table[(int(row[0]), int(row[1]))] = name
    return table


def _load():
    global _table
    table = _table
    if table is not None:
        return table
    with _lock:
        if _table is None:
            try:
                _table = _read(DATA)
            except (OSError, UnicodeError, csv.Error):
                _table = {}
        return _table


def property_name(vendor_id, prop):
    """Il nome della proprieta' proprietaria `prop` per il produttore `vendor_id`, o ""."""
    try:
        key = (int(vendor_id), int(prop))
    except (TypeError, ValueError):
        return ""
    if key[1] < 512:
        return ""
    return _load().get(key, "")


def vendors():
    """I vendor ID che hanno almeno un nome nell'elenco."""
    return sorted({vendor for vendor, _prop in _load()})
