"""La lingua dell'interfaccia (7.0), esposta al QML come `i18n`.

I testi del QML passano da qsTr("..."): Translator, un QTranslator scritto
qui, li cerca nel dizionario di core/lingua_en.py (lo stesso di tr() in
Python), quindi non ci sono file .qm da compilare e distribuire. Cambiando
lingua il motore QML ricalcola tutti i qsTr (QQmlEngine.retranslate) e i
view-model rifanno i testi che costruiscono loro (albero di Esplora...).
La scelta resta nelle impostazioni (ui/lang); SCANNER_LANG=en|it nell'ambiente
la sostituisce senza salvarla (schermate del manuale, prove).
"""
import os
import sys
from configparser import ConfigParser, Error
from pathlib import Path

from PySide6.QtCore import Property, QCoreApplication, QObject, QSettings, QTranslator, Signal, Slot

from core import i18n

_translator = None


class Translator(QTranslator):
    """Traduce i qsTr del QML con il dizionario dell'app."""

    def translate(self, context, source_text, disambiguation=None, n=-1):
        # None = nessuna traduzione (QString nulla): Qt usa il testo com'e'. Una
        # stringa vuota invece varrebbe come traduzione e svuoterebbe anche i
        # testi di Qt stesso (pulsanti dei dialoghi, "QString::arg: argument missing")
        if i18n.language() == i18n.DEFAULT or not source_text:
            return None
        if disambiguation:
            # qsTr("Proprietà", "campo"): lo stesso testo italiano con due traduzioni,
            # nel dizionario come "Proprietà|campo"
            key = f"{source_text}|{disambiguation}"
            text = i18n.translate(key, i18n.language())
            if text != key:
                return text
        text = i18n.translate(source_text, i18n.language())
        return text if text != source_text else None

    def isEmpty(self):
        return False


def setup_language(path):
    ini = ConfigParser(interpolation=None)
    try:
        ini.read(path, encoding="utf-8-sig")
        name = ini.get("setup", "language", fallback="")
    except (Error, UnicodeError):
        return i18n.DEFAULT
    return {"english": "en", "italian": "it"}.get(name, i18n.DEFAULT)


def initial_language(settings, path, forced):
    if forced in i18n.LANGUAGES:
        return forced
    saved = settings.value("ui/lang", "")
    if saved in i18n.LANGUAGES:
        return saved
    if path is None:
        return i18n.DEFAULT
    from core.edizione import PORTABLE
    if PORTABLE:
        from PySide6.QtCore import QLocale
        lang = "it" if QLocale.system().language() == QLocale.Language.Italian else "en"
    else:
        lang = setup_language(path)
    settings.setValue("ui/lang", lang)
    return lang


def install():
    """La lingua salvata e il traduttore dell'app, installato una volta sola.
    main_qt lo chiama appena c'e' l'applicazione, cosi' e' tradotto anche il
    radar di avvio; I18n lo richiama (non fa niente la seconda volta)."""
    global _translator
    app = QCoreApplication.instance()
    if app is None or _translator is not None:
        return
    forced = os.environ.get("SCANNER_LANG", "").strip().lower()
    path = Path(sys.executable).with_name("setup-language.ini") if getattr(sys, "frozen", False) else None
    i18n.set_language(initial_language(QSettings(), path, forced))
    _translator = Translator(app)
    app.installTranslator(_translator)


class I18n(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._settings = QSettings()
        install()
        self._engines = []
        self._listeners = []

    def attach(self, engine):
        """Il motore QML da ritradurre quando cambia la lingua."""
        self._engines.append(engine)

    def on_change(self, callback):
        """Chi rifa' i testi che costruisce lui (i view-model)."""
        self._listeners.append(callback)

    @Property(str, notify=changed)
    def lang(self):
        return i18n.language()

    @Property("QVariantList", constant=True)
    def languages(self):
        return list(i18n.LANGUAGES)

    @Slot(str)
    def setLanguage(self, language):
        if language not in i18n.LANGUAGES or language == i18n.language():
            return
        i18n.set_language(language)
        if not os.environ.get("SCANNER_LANG"):
            self._settings.setValue("ui/lang", language)
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                pass
        for engine in list(self._engines):
            try:
                engine.retranslate()
            except RuntimeError:           # motore gia' chiuso
                self._engines.remove(engine)
        self.changed.emit()

    @Slot()
    def toggle(self):
        self.setLanguage("en" if i18n.language() == "it" else "it")

    @Slot(str, result=str)
    def tr(self, text):
        """Per i testi che arrivano gia' fatti (per esempio dalle tabelle del backend)."""
        return i18n.tr(text)
