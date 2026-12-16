"""7.14: le correzioni della critica dell'interfaccia che si provano senza guardare
uno schermo.

- Contrasto: il testo tenue (textFaint) e l'azzurro usato per testi e link devono
  leggersi su schede e fondi, in tutte e due le edizioni e in tutti e due i temi
  (almeno 4,5:1, il minimo WCAG AA per il testo normale). Il testo sul pulsante
  principale (onBrand sulla sfumatura brandA -> brandB) idem.
- Log: la pastiglia conta gli errori nuovi; aprendo il log (markErrorsSeen) si
  azzerano, il totale (errorCount) resta.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSettings  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from core import edizione  # noqa: E402


def luminance(color):
    rgb = [int(color.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


PALETTES = [(ident, name) for ident in edizione.available() for name in ("dark", "light")]


@pytest.mark.parametrize("ident,name", PALETTES)
def test_testo_tenue_leggibile(ident, name):
    palette = getattr(edizione.load(ident), name)
    for background in ("bg", "surface", "surface2", "sidebar"):
        ratio = contrast(palette["textFaint"], palette[background])
        assert ratio >= 4.5, f"{ident} {name}: textFaint su {background} {ratio:.2f}:1"


@pytest.mark.parametrize("ident,name", PALETTES)
def test_azzurro_e_pulsante_principale_leggibili(ident, name):
    palette = getattr(edizione.load(ident), name)
    for background in ("bg", "surface"):
        ratio = contrast(palette["accent"], palette[background])
        assert ratio >= 4.5, f"{ident} {name}: accent su {background} {ratio:.2f}:1"
    for stop in ("brandA", "brandB"):
        ratio = contrast(palette["onBrand"], palette[stop])
        assert ratio >= 4.5, f"{ident} {name}: onBrand su {stop} {ratio:.2f}:1"


@pytest.mark.parametrize("ident,name", PALETTES)
def test_colori_di_stato_leggibili(ident, name):
    """Revisione 7.18.4: il verde dei testi nel tema chiaro era a 4.1:1 sul bianco e 3.6:1 nelle
    pillole; ora successo, avviso, errore e azzurro sono a 4.5:1 su fondi, schede, pillole e righe
    selezionate."""
    palette = getattr(edizione.load(ident), name)
    for color in ("success", "warning", "danger", "accent"):
        for background in ("bg", "surface", "surface2", "selection", color + "Soft"):
            if background not in palette:
                continue
            ratio = contrast(palette[color], palette[background])
            assert ratio >= 4.5, f"{ident} {name}: {color} su {background} {ratio:.2f}:1"


@pytest.mark.parametrize("ident,name", PALETTES)
def test_bordo_dei_campi_visibile(ident, name):
    """Revisione 7.18.4 (WCAG 1.4.11): il bordo e' l'unico segno di un campo, almeno 3:1."""
    palette = getattr(edizione.load(ident), name)
    for background in ("input", "surface", "surface2"):
        ratio = contrast(palette["inputBorder"], palette[background])
        assert ratio >= 3, f"{ident} {name}: inputBorder su {background} {ratio:.2f}:1"


@pytest.mark.parametrize("ident,name", PALETTES)
def test_testi_sui_fondi_della_7_21_leggibili(ident, name):
    """7.21: la pillola neutra ha il fondo `hover` (su surface2 nel tema chiaro spariva sul fondo
    della pagina) e la barra laterale scrive IT/EN in textMuted: tutti e due a 4,5:1."""
    palette = getattr(edizione.load(ident), name)
    for color, background in (("textMuted", "hover"), ("textMuted", "surface2"), ("accent", "accentSoft")):
        ratio = contrast(palette[color], palette[background])
        assert ratio >= 4.5, f"{ident} {name}: {color} su {background} {ratio:.2f}:1"


@pytest.fixture(scope="module")
def backend(tmp_path_factory):
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_critica_interfaccia")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    QGuiApplication.instance() or QGuiApplication([])
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def test_errori_nuovi_si_azzerano_aprendo_il_log(backend):
    backend.clearLog()
    backend.log("Lettura non riuscita: prova", "error")
    backend.log("Lettura non riuscita: prova 2", "error")
    backend.log("Lettura riuscita", "success")
    assert (backend.errorCount, backend.unseenErrors) == (2, 2)

    backend.markErrorsSeen()
    assert (backend.errorCount, backend.unseenErrors) == (2, 0)

    backend.log("Lettura non riuscita: prova 3", "error")
    assert (backend.errorCount, backend.unseenErrors) == (3, 1)

    backend.clearLog()
    assert (backend.errorCount, backend.unseenErrors) == (0, 0)
