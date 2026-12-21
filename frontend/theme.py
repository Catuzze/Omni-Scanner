"""Palette chiara/scura esposta a QML come `theme` (colori in theme.c.*),
con il marchio dell'edizione in theme.edition (nome, firma, logo...)."""
import functools
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtGui import QCursor
from PySide6.QtCore import QPointF, QObject, Property, QSettings, QUrl, Signal, Slot

from core.edizione import CURRENT as EDITION

# I colori sono dell'edizione: sezioni [scuro] e [chiaro] di
# edizioni/<id>/edizione.ini, con le stesse voci per tutte le edizioni
# brandA e brandB colorano il radar. onX indica il testo sopra il colore X.
DARK = EDITION.dark
LIGHT = EDITION.light


def _windows_animations_off():
    """True se in Windows sono spente le animazioni (SPI_GETCLIENTAREAANIMATION)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        value = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0):
            return not value.value
    except (OSError, AttributeError):
        pass
    return False


@functools.lru_cache(maxsize=1)
def _linux_animations_off():
    """True se nel desktop Linux sono spente le animazioni (GNOME e derivati, KDE Plasma)."""
    if not sys.platform.startswith("linux"):
        return False
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    if "KDE" in desktop:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kdeglobals"
        try:
            text = config.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return re.search(r"^AnimationDurationFactor=0(?:\.0*)?\s*$", text, re.M) is not None
    tool = shutil.which("gsettings") if desktop else None
    if not tool:
        return False
    try:
        proc = subprocess.run([tool, "get", "org.gnome.desktop.interface", "enable-animations"],
                              capture_output=True, timeout=1)
        return proc.stdout.strip() == b"false"
    except (OSError, subprocess.TimeoutExpired):
        return False


def _windows_transparency_off():
    """True se in Windows sono spenti gli effetti di trasparenza o e' acceso il contrasto elevato.

    Windows 10 (1607+) e 11 scrivono la scelta in Personalize -> EnableTransparency; il contrasto
    elevato (SPI_GETHIGHCONTRAST) vale per tutti e due. Con uno dei due il vetro diventa piatto."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        class HIGHCONTRAST(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwFlags", ctypes.c_uint),
                        ("lpszDefaultScheme", ctypes.c_wchar_p)]
        info = HIGHCONTRAST()
        info.cbSize = ctypes.sizeof(HIGHCONTRAST)
        if ctypes.windll.user32.SystemParametersInfoW(0x0042, info.cbSize, ctypes.byref(info), 0) \
                and info.dwFlags & 0x1:
            return True
    except (OSError, AttributeError):
        pass
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            value, _kind = winreg.QueryValueEx(key, "EnableTransparency")
            return int(value) == 0
    except (ImportError, OSError, ValueError, TypeError):
        return False


class Theme(QObject):
    changed = Signal()
    introChanged = Signal()

    def __init__(self):
        super().__init__()
        self._settings = QSettings()
        self._dark = self._settings.value("ui/dark", True, type=bool)
        self._intro = self._settings.value("ui/intro", True, type=bool)

    @Property(bool, notify=changed)
    def dark(self):
        return self._dark

    @dark.setter
    def dark(self, value):
        if bool(value) != self._dark:
            self._dark = bool(value)
            self._settings.setValue("ui/dark", self._dark)
            self.changed.emit()

    @Slot(result=QPointF)
    def popupPointer(self):
        return QPointF(QCursor.pos())

    @Slot()
    def toggle(self):
        self.dark = not self._dark

    # radar di caricamento all'avvio (Splash.qml, aperto da main_qt.py): si
    # spegne dalla palette comandi e resta spento ai prossimi avvii
    @Property(bool, notify=introChanged)
    def intro(self):
        return self._intro

    @intro.setter
    def intro(self, value):
        if bool(value) != self._intro:
            self._intro = bool(value)
            self._settings.setValue("ui/intro", self._intro)
            self.introChanged.emit()

    # 7.18.4: le animazioni continue (pallini che pulsano, rotelle) si fermano se in Windows sono
    # spente le animazioni (Impostazioni > Accessibilita' > Effetti visivi > Effetti animazione)
    @Property(bool, constant=True)
    def reduceMotion(self):
        return _windows_animations_off() or _linux_animations_off()

    # 7.29: vetro piatto (niente riflessi e sfumature) se Windows ha spento la trasparenza
    @Property(bool, constant=True)
    def plainGlass(self):
        return _windows_transparency_off()

    @Property("QVariantMap", constant=True)
    def edition(self):
        """Il marchio dell'edizione per il QML: il QML non scrive mai il nome
        di un prodotto, lo prende da qui (theme.edition.name)."""
        return {
            "id": EDITION.id,
            "name": EDITION.name,
            "publisher": EDITION.publisher,
            "author": EDITION.author,
            "signature": EDITION.signature,
            "logo": QUrl.fromLocalFile(str(EDITION.path("logo.png"))).toString(),
            "splashLogo": EDITION.splash_logo,
            "splashSignature": EDITION.splash_signature,
        }

    @Property("QVariantMap", notify=changed)
    def c(self):
        return DARK if self._dark else LIGHT

    @Property(str, constant=True)
    def sans(self):
        return "Poppins"

    @Property(str, constant=True)
    def mono(self):
        return "JetBrains Mono"

    @Property(str, constant=True)
    def icons(self):
        # versione a contorno, come le icone del sito (stessi codepoint della piena)
        return "Material Icons Outlined"
