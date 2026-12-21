"""Cosa c'e' su questo sistema, per il QML (`backend.platform`, 7.32).

Le funzioni che esistono solo su Windows (indirizzi IP aggiunti dal simulatore, EC-gfxProgram,
accesso Distech ricordato, installazione automatica dell'aggiornamento) si nascondono invece di
rompersi: il QML legge queste proprieta', il Python chiede a `core.piattaforma`."""
import sys

from PySide6.QtCore import Property, QObject, Slot

from core import piattaforma


# l'esempio di porta seriale per i campi e i messaggi: COM3 su Windows, /dev/ttyUSB0 su Linux.
# Dal sistema vero, non da core.piattaforma: le prove che imitano Windows lo cambiano per un po',
# e un valore letto all'importazione in quel momento resterebbe sbagliato per tutto il processo.
SERIAL_EXAMPLE = "/dev/ttyUSB0" if sys.platform.startswith("linux") else "COM3"


class PlatformInfo(QObject):
    """Valori letti alla creazione: il sistema non cambia mentre l'app gira."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._name = piattaforma.name()
        self._windows = bool(piattaforma.WINDOWS)
        self._linux = bool(piattaforma.LINUX)
        self._features = {feature: bool(piattaforma.supports(feature))
                          for feature in ("ip_alias", "distech_open", "dpapi", "auto_update")}

    @Property(str, constant=True)
    def name(self): return self._name

    @Property(bool, constant=True)
    def isWindows(self): return self._windows

    @Property(bool, constant=True)
    def isLinux(self): return self._linux

    @Property(bool, constant=True)
    def ipAlias(self): return self._features["ip_alias"]

    @Property(bool, constant=True)
    def distechOpen(self): return self._features["distech_open"]

    @Property(bool, constant=True)
    def dpapi(self): return self._features["dpapi"]

    @Property(bool, constant=True)
    def autoUpdate(self): return self._features["auto_update"]

    @Property(str, constant=True)
    def serialExample(self): return SERIAL_EXAMPLE

    @Slot(str, result=bool)
    def supports(self, feature):
        return bool(self._features.get(feature, True))
