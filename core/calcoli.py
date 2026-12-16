"""Calcolatori locali. Mantieni i valori come testo al confine con QML (anche UINT64)."""
import re
from decimal import Decimal, localcontext

from . import decoding as dec
from .i18n import language, tr
from .modbus import MODBUS_EXCEPTION_TEXT


def _number(text):
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)", text):
        raise ValueError(tr("Inserisci un numero decimale."))
    return Decimal(text.replace(",", "."))


def _show(value):
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",") if language() == "it" else text


def _integer(text, base):
    formats = {"DEC": (10, r"[+-]?[0-9]+"), "HEX": (16, r"(?:0x)?[0-9a-f]+"),
               "BIN": (2, r"(?:0b)?[01]+")}
    radix, pattern = formats[base]
    if not re.fullmatch(pattern, text, re.I):
        raise ValueError(tr("Valore non valido per la base selezionata."))
    return int(text, radix)


def _calculate(mode, inputs):
    a, b, c = inputs
    if mode == "number":
        value = _integer(a, b)
        bits = int(c)
        if bits not in (8, 16, 32, 64):
            raise ValueError(tr("Larghezza non valida."))
        sign = 1 << (bits - 1)
        if not -sign <= value < sign * 2:
            raise ValueError(tr("Il valore non entra in {0} bit.").format(bits))
        raw = value % (sign * 2)
        return [(f"UINT{bits}", str(raw)), (f"INT{bits}", str(raw if raw < sign else raw - sign * 2)),
                ("HEX", f"{raw:0{bits // 4}X}"), ("BIN", f"{raw:0{bits}b}")]
    if mode == "address":
        if b not in dec.ADDR_STYLES or c not in dec.PLC_PREFIX or not a.isascii():
            raise ValueError(tr("Indirizzo non valido."))
        index = dec.parse_address(a, c, b)
        return [(style, dec.format_address(index, c, style)) for style in dec.ADDR_STYLES]
    if mode == "scale":
        raw, gain, bias = map(_number, inputs)
        return [(tr("Risultato"), _show(raw * gain + bias))]
    if mode == "compare":
        ref, measured = _number(a), _number(b)
        delta = measured - ref
        percent = _show(round(delta * 100 / abs(ref), 4)) + " %" if ref else tr("Riferimento zero")
        return [(tr("Differenza"), _show(delta)), (tr("Scostamento"), percent)]
    if mode == "error":
        code = _integer(a, c)
        if not 0 <= code <= 65535:
            raise ValueError(tr("Codice fuori intervallo."))
        if b == "Modbus":
            description = tr(MODBUS_EXCEPTION_TEXT[code]) if code in MODBUS_EXCEPTION_TEXT else ""
        else:
            from .bacnet import ErrorCode
            description = str(ErrorCode(code))
        if not description or description.isdigit():
            raise ValueError(tr("Codice non riconosciuto."))
        return [(b, description), ("DEC", str(code)), ("HEX", f"0x{code:02X}")]
    raise ValueError(tr("Operazione non valida."))


def calculate(mode, values):
    try:
        inputs = [str(x).strip() for x in values]
        if len(inputs) != 3 or any(len(x) > 68 for x in inputs):
            raise ValueError(tr("Valore troppo lungo."))
        with localcontext() as ctx:
            ctx.prec = 220
            rows = _calculate(mode, inputs)
        return {"error": "", "rows": [{"label": k, "value": v} for k, v in rows]}
    except (ValueError, KeyError, ArithmeticError) as exc:
        return {"error": str(exc) or tr("Operazione non valida."), "rows": []}
