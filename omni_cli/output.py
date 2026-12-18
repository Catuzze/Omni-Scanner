"""Uscita comune dei comandi: tabella per le persone, JSON per gli script, CSV per Excel.

Codici di uscita fissi, cosi' uno script capisce l'esito senza leggere il testo."""
import csv
import json
import sys

from core.i18n import tr

EXIT_OK = 0          # tutto bene
EXIT_DEVICE = 1      # il dispositivo ha risposto con un errore, o non ha risposto (timeout)
EXIT_USAGE = 2       # comando scritto male, valore non valido, conferma mancante
EXIT_PERMISSION = 3  # manca un permesso del sistema (porta, seriale, cattura)

FORMATS = ("table", "json", "csv")


class CliError(Exception):
    """Un errore da dire al tecnico in una riga, con il suo codice di uscita."""

    def __init__(self, message, code=EXIT_USAGE):
        super().__init__(message)
        self.code = code


def _columns(rows, columns):
    if columns:
        return list(columns)
    seen = []
    for row in rows:
        for key in row:
            if key not in seen:
                seen.append(key)
    return seen


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)  # valore pieno, mai arrotondato
    if isinstance(value, (list, tuple)):
        return " ".join(_cell(v) for v in value)
    return str(value)


def emit(rows, fmt="table", columns=None, stream=None):
    """Scrive le righe (lista di dizionari) nel formato scelto."""
    stream = stream or sys.stdout
    rows = list(rows)
    cols = _columns(rows, columns)
    if fmt == "json":
        json.dump(rows, stream, ensure_ascii=False, indent=2, default=str)
        stream.write("\n")
    elif fmt == "csv":
        writer = csv.DictWriter(stream, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: _cell(row.get(c)) for c in cols})
    else:
        if not rows:
            stream.write(tr("Nessun risultato") + "\n")
            return
        table = [[str(c) for c in cols]] + [[_cell(row.get(c)) for c in cols] for row in rows]
        widths = [max(len(line[i]) for line in table) for i in range(len(cols))]
        for n, line in enumerate(table):
            stream.write("  ".join(v.ljust(widths[i]) for i, v in enumerate(line)).rstrip() + "\n")
            if n == 0:
                stream.write("  ".join("-" * w for w in widths) + "\n")
    stream.flush()


def info(message, stream=None):
    """Una riga per la persona: va su stderr, cosi' non sporca il JSON o il CSV su stdout."""
    stream = stream or sys.stderr
    stream.write(message + "\n")
    stream.flush()


def confirm(prompt, yes=False, stdin=None):
    """Conferma di una scrittura. Con --yes passa; senza terminale (script) rifiuta."""
    if yes:
        return True
    stdin = stdin or sys.stdin
    if not stdin.isatty():
        raise CliError(tr("scrittura non confermata: aggiungi --yes per scrivere da uno script"))
    sys.stderr.write(prompt + " [s/N] ")
    sys.stderr.flush()
    answer = stdin.readline().strip().lower()
    return answer in ("s", "si", "sì", "y", "yes")
