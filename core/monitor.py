"""Regole comuni alle righe del Monitor inserite a mano o importate da JSON."""
from decimal import Decimal, InvalidOperation
import math

from . import decoding as dec
from .i18n import tr


def threshold(value, label):
    """Gli interi restano esatti anche oltre i 53 bit della mantissa del double."""
    if value is None or value == "":
        return None
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError(tr("{0}: valore numerico richiesto (vuoto = disattivata)").format(label)) from None
    if not number.is_finite() or not math.isfinite(float(number)):
        raise ValueError(tr("{0}: NaN e infinito non sono ammessi, scrivi un numero").format(label))
    return int(number) if number == number.to_integral_value() else float(number)


def limits(low, high):
    low = threshold(low, tr("Soglia minima"))
    high = threshold(high, tr("Soglia massima"))
    if low is not None and high is not None and low > high:
        raise ValueError(tr("Soglia minima maggiore della massima"))
    return low, high


def alarm_state(value, conf):
    """Solo gli interi scalati richiedono la correzione decimale (222 × 0,1 = 22,2)."""
    if isinstance(value, float) and conf["type"] in dec.MAP_INT_TYPES:
        value = float(dec.full_number_text(value, conf))
    if conf["low"] is not None and value < conf["low"]:
        return "low"
    if conf["high"] is not None and value > conf["high"]:
        return "high"
    return None


def identity(conf):
    return conf["slave"], conf["regtype"], conf["address"], conf["type"], conf["order"]


def unique_rows(items, existing=()):
    """Tiene la prima occorrenza. La verifica del limite usa le stesse righe dell'inserimento."""
    seen = {identity(c) for c in existing}
    rows = []
    for slave, template in items:
        conf = dict(template, slave=slave)
        key = identity(conf)
        if key not in seen:
            seen.add(key)
            rows.append(conf)
    return rows
