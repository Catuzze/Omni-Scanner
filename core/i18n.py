"""Due lingue (7.0): italiano, la lingua in cui l'app e' scritta, e inglese.

I testi restano scritti in italiano nel codice, come sempre; tr() li traduce
nella lingua scelta con il dizionario di core/lingua_en.py (italiano ->
inglese). Un testo che non c'e' nel dizionario resta in italiano: niente si
rompe, e il test tests/test_lingua.py dice quali mancano. Niente Qt: vale
anche per core/. In QML i testi passano da qsTr(), e il traduttore di Qt
(frontend/i18n.py) usa lo stesso dizionario.

Segnaposto: in Python {nome}, riempiti con .format() dopo tr(); in QML %1,
%2, riempiti con .arg(). Il dizionario ha gli stessi segnaposto nelle due
lingue (lo controlla il test).

Le tabelle di testi (errori BACnet, nomi delle regole...) si scrivono con
N_("..."), che non traduce subito ma segna il testo per il test; si
traducono con tr() quando si usano, cosi' seguono la lingua del momento.
"""
LANGUAGES = ("it", "en")
DEFAULT = "it"

_language = DEFAULT
_catalogs = {}


def _catalog(language):
    if language not in _catalogs:
        if language == "en":
            from .lingua_en import EN
            _catalogs[language] = EN
        else:
            _catalogs[language] = {}
    return _catalogs[language]


def set_language(language):
    """Cambia la lingua dei testi che si fanno da qui in poi."""
    global _language
    _language = language if language in LANGUAGES else DEFAULT


def language():
    return _language


def tr(text):
    """Il testo nella lingua scelta (in italiano se manca la traduzione)."""
    if _language == DEFAULT or not text:
        return text
    return _catalog(_language).get(text, text)


def translate(text, language):
    """Come tr, ma in una lingua data (per il traduttore di Qt e i test)."""
    if language == DEFAULT or not text:
        return text
    return _catalog(language).get(text, text)


def N_(text):
    """Segna un testo da tradurre quando si usa (tabelle): non lo cambia."""
    return text


def plural(n, one, many):
    """'1 dispositivo', '3 dispositivi' nella lingua scelta. Una parola che in
    italiano non cambia ('3 record', '3 slave') ha il plurale inglese nel
    dizionario come "record|plurale"."""
    if n == 1:
        return f"{n} {tr(one)}"
    if one == many and _language != DEFAULT:
        return f"{n} {_catalog(_language).get(many + '|plurale', tr(many))}"
    return f"{n} {tr(many)}"
