"""Versione dell'app, scritta in un posto solo: il file VERSION nella radice.

Lo leggono anche Scanner.spec (dati dell'exe), installer.iss (nome e
versione dell'installer) e il flusso delle release, che controlla che
l'etichetta v<versione> coincida. Nell'exe il file sta accanto ai moduli
(_MEIPASS), dai sorgenti nella radice del progetto.
"""
import re
import sys
from pathlib import Path

_BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))



def _read():
    """Il file VERSION; installato come pacchetto (pip, pipx, immagine Docker: 7.32) il file non
    c'e' e il numero viene dai metadati, dove "7.32.0-beta1" e' scritto "7.32.0b1": lo si riporta
    alla forma del file, cosi' versione mostrata e confronti con le release restano uguali."""
    try:
        return (_BASE / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        from importlib.metadata import PackageNotFoundError, version
        try:
            text = version("omni-scanner")
        except PackageNotFoundError:
            raise RuntimeError("manca il file VERSION e Omni-Scanner non risulta installato") from None
        return re.sub(r"(\d)(a|b|rc)(\d+)$",
                      lambda m: f"{m.group(1)}-{ {'a': 'alpha', 'b': 'beta', 'rc': 'rc'}[m.group(2)] }{m.group(3)}", text)


VERSION = _read()


def version_tuple(text):
    """'v6.1' / '6.1.2' -> (6, 1, 2): confronto fra versioni. Le parti che
    mancano valgono 0, quindi 6.1 e 6.1.0 sono la stessa versione."""
    text = str(text).strip().lstrip("vV")
    parts = []
    for piece in text.split("."):
        digits = re.match(r"\d+", piece)           # "1-beta" -> 1
        if not digits:
            raise ValueError(f"versione non valida: {text!r}")
        parts.append(int(digits.group()))
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_prerelease(text):
    """'6.5-beta1' -> True: le versioni di prova hanno un trattino."""
    return "-" in str(text).strip()


def version_key(text):
    """Chiave per ordinare le versioni, beta comprese:
    6.4 < 6.5-beta1 < 6.5-beta2 < 6.5 < 6.5.1. Una beta viene prima della
    versione finale con lo stesso numero, cosi' chi ha la 6.5-beta1 riceve la
    6.5 quando esce."""
    base = version_tuple(text)
    if not is_prerelease(text):
        return base + (1, 0)
    suffix = str(text).strip().split("-", 1)[1]
    number = re.search(r"\d+", suffix)
    return base + (0, int(number.group()) if number else 0)
