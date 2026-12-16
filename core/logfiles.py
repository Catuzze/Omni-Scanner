"""Log dell'app su file, senza Qt: un file al giorno, tenuto 14 giorni.

Il log del pannello in basso vive in memoria e si perde alla chiusura (o se
l'app si blocca). Qui ogni riga viene scritta anche in

    %LOCALAPPDATA%\\<cartella_dati>\\log\\<exe>-AAAA-MM-GG.log

(cartella_dati ed exe da edizioni/<id>/edizione.ini): una cartella sempre
scrivibile dall'utente, anche quando l'app e' installata per tutti gli
utenti in Program Files. Il tecnico la apre dalla finestra
Informazioni o dal pannello del log e allega il file alla segnalazione.
Ci finiscono anche gli errori di avvio di main_qt.py (QML, font, eccezioni).

Scrivere il log non deve mai fermare l'app: con il disco pieno o la cartella
non scrivibile il file si abbandona e si va avanti.
"""
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from .edizione import DATA_DIR, EXE
from .i18n import language

KEEP_DAYS = 14
RETRY_S = 60          # 7.18.4: dopo un errore del disco si riprova a scrivere dopo tanti secondi
LEVELS = {"info": "INFO", "success": "OK", "warning": "AVVISO", "error": "ERRORE"}
# con l'app in inglese (7.1): parole corte, le colonne del file restano allineate
LEVELS_EN = {"info": "INFO", "success": "OK", "warning": "WARN", "error": "ERROR"}
_NAME = re.compile("^" + re.escape(EXE) + r"-(\d{4})-(\d{2})-(\d{2})\.log$")


def default_dir():
    """Cartella dei log. SCANNER_LOG_DIR la sposta (prove automatiche)."""
    override = os.environ.get("SCANNER_LOG_DIR")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / DATA_DIR / "log"
    return Path.home() / ".local" / "share" / DATA_DIR / "log"   # dai sorgenti su Linux/macOS


class DailyLog:
    def __init__(self, folder=None, keep_days=KEEP_DAYS, clock=datetime.now):
        self.folder = Path(folder) if folder else default_dir()
        self.keep_days = keep_days
        self._clock = clock
        self._lock = threading.Lock()
        self._file = None
        self._day = None
        self._broken = False
        self._retry_at = 0.0
        self.error = ""               # il motivo se il file non si scrive (7.18.4)

    def path_for(self, day):
        return self.folder / f"{EXE}-{day:%Y-%m-%d}.log"

    @property
    def current_path(self):
        return self.path_for(self._clock().date())

    def write(self, message, level="info"):
        """Una riga: data e ora, livello, messaggio. Le righe successive di un
        messaggio su piu' righe (un traceback) restano rientrate."""
        # Revisione 7.18.4: prima al primo errore del disco il log su file si spegneva per sempre e
        # senza avviso. Ora riprova dopo RETRY_S secondi, e `error` dice il motivo (Backend lo
        # mostra una volta nel pannello del log). Ogni riga va subito su disco: il file serve a
        # ricostruire scritture e guasti anche dopo un crash, e lo allega "Segnala un problema"
        if self._broken and time.monotonic() < self._retry_at:
            return
        now = self._clock()
        tags = LEVELS_EN if language() == "en" else LEVELS
        tag = tags.get(level, str(level).upper())
        text = str(message).replace("\r\n", "\n").replace("\n", "\n" + " " * 29)
        line = f"{now:%Y-%m-%d %H:%M:%S}  {tag:<6}  {text}\n"
        with self._lock:
            try:
                if self._day != now.date() or self._file is None:
                    self._open(now.date())
                self._file.write(line)
                self._file.flush()
                self._broken, self.error = False, ""
            except OSError as exc:
                self._broken, self.error = True, f"{self.folder}: {exc}"
                self._retry_at = time.monotonic() + RETRY_S
                self._close()

    def _open(self, day):
        self._close()
        self.folder.mkdir(parents=True, exist_ok=True)
        self._file = open(self.path_for(day), "a", encoding="utf-8")
        self._day = day
        self.cleanup(day)

    def cleanup(self, today=None):
        """Cancella i file piu' vecchi di keep_days giorni; gli altri file
        della cartella non si toccano."""
        today = today or self._clock().date()
        oldest = today - timedelta(days=self.keep_days - 1)
        try:
            items = list(self.folder.iterdir())
        except OSError:
            return
        for item in items:
            match = _NAME.match(item.name)
            if not match:
                continue
            try:
                if date(*map(int, match.groups())) < oldest:
                    item.unlink()
            except (ValueError, OSError):
                pass

    def _close(self):
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                pass
        self._file = None
        self._day = None

    def close(self):
        with self._lock:
            self._close()
