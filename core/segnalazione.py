"""Segnala un problema (7.17), senza Qt: uno zip da mandare a chi segue l'app.

Dentro:
- descrizione.txt: cosa e' successo, scritto dal tecnico, con data e versione;
- diagnostica.txt: versioni e stato dell'app (Backend.diagnostics);
- log/: i file del log degli ultimi giorni (core/logfiles.py).

L'app non manda niente da sola: lo zip resta sul PC (di solito sul Desktop) e il tecnico decide
se e a chi mandarlo.
"""
import re
from itertools import count
from tempfile import NamedTemporaryFile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from .edizione import EXE, NAME
from .i18n import tr
from .version import VERSION

LOG_DAYS = 3
_LOG_NAME = re.compile("^" + re.escape(EXE) + r"-(\d{4})-(\d{2})-(\d{2})\.log$")


def recent_logs(folder, days=LOG_DAYS, today=None):
    """I file del log degli ultimi `days` giorni (oggi compreso), dal piu' vecchio."""
    folder = Path(folder)
    today = today or datetime.now().date()
    first = today - timedelta(days=days - 1)
    found = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    for path in entries:
        match = _LOG_NAME.match(path.name)
        if not match or not path.is_file():
            continue
        try:
            day = datetime(*map(int, match.groups())).date()
        except ValueError:
            continue
        if first <= day <= today:
            found.append((day, path))
    return [path for _, path in sorted(found)]


def file_name(now):
    return f"{tr('Segnalazione')}-{EXE}-{now:%Y-%m-%d-%H%M}.zip"


def create(folder, description, diagnostics, log_folder, now=None, days=LOG_DAYS):
    """Scrive lo zip in `folder` e lo restituisce. OSError se non si puo' scrivere."""
    now = now or datetime.now()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / file_name(now)
    text = description.strip() or tr("(nessuna descrizione)")
    header = f"{NAME} {VERSION}\n{tr('Data')}: {now:%Y-%m-%d %H:%M}\n\n"
    with NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as temp:
        partial = Path(temp.name)
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("descrizione.txt", header + text + "\n")
            archive.writestr("diagnostica.txt", diagnostics + "\n")
            for path in recent_logs(log_folder, days, now.date()):
                try:
                    archive.write(path, f"log/{path.name}")
                except OSError:
                    pass    # il file del giorno aperto in scrittura altrove: si va avanti
        # Reserve a distinct destination even when reports finish simultaneously.
        for index in count(1):
            candidate = target if index == 1 else target.with_name(f"{target.stem}-{index}.zip")
            try:
                candidate.touch(exist_ok=False)
            except FileExistsError:
                continue
            try:
                partial.replace(candidate)
            except BaseException:
                candidate.unlink(missing_ok=True)
                raise
            return candidate
    finally:
        partial.unlink(missing_ok=True)
