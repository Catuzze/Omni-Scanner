"""Palette chiara/scura esposta a QML come `theme` (colori in theme.c.*),
con il marchio dell'edizione in theme.edition (nome, firma, logo...)."""
from PySide6.QtCore import QObject, Property, QSettings, QUrl, Signal, Slot
from PySide6.QtGui import QFont, QPainterPath

from core.edizione import CURRENT as EDITION

# I colori sono dell'edizione: sezioni [scuro] e [chiaro] di
# edizioni/<id>/edizione.ini, con le stesse voci per tutte le edizioni
# (brandA -> brandB e' la sfumatura del marchio per etichette, icone e
# pulsante principale; onX e' il testo sopra il colore X).
DARK = EDITION.dark
LIGHT = EDITION.light


def _windows_animations_off():
    """True se in Windows sono spente le animazioni (SPI_GETCLIENTAREAANIMATION)."""
    import sys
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
        return _windows_animations_off()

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

    @Slot(str, str, int, int, result=float)
    def glyphTop(self, text, family, pixel_size, weight):
        """Distanza (negativa) dalla linea di base alla cima del disegno del testo.
        PathText (GradientText, GradientIcon) mette in y la cima del disegno, non
        la riga: con questa misura il testo sfumato si allinea a un Text normale."""
        font = QFont(family)
        font.setPixelSize(max(1, pixel_size))
        font.setWeight(QFont.Weight(weight))
        path = QPainterPath()
        path.addText(0, 0, font, text)
        return path.boundingRect().y() if text else 0.0
