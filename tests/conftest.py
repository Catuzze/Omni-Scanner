"""Configurazione comune ai test: la cartella del progetto va nel path, cosi'
`from core import decoding` funziona lanciando pytest da qualunque cartella."""
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# il log su file del Backend (core/logfiles.py) in una cartella temporanea:
# le prove non scrivono nella cartella dei log vera dell'utente
os.environ["SCANNER_LOG_DIR"] = tempfile.mkdtemp(prefix="scanner-test-log-")
# i dati cifrati di questo PC (core/cifratura.py, accesso Distech) in una cartella temporanea:
# mai quelli veri
os.environ["SCANNER_DATI_DIR"] = tempfile.mkdtemp(prefix="scanner-test-dati-")


@pytest.fixture(autouse=True)
def _lingua_di_partenza():
    """La lingua dei testi e' globale (core/i18n.py): una prova che passa all'inglese e non
    torna indietro farebbe leggere i messaggi in inglese a tutte le prove dopo (7.19: 209 prove
    rosse nella build per una sola prova). Dopo ogni prova si torna alla lingua di partenza."""
    from core import i18n
    yield
    if i18n.language() != i18n.DEFAULT:
        i18n.set_language(i18n.DEFAULT)


def pytest_report_header(config):
    """Le versioni in testa al report: quando un test si rompe solo sul PC di
    qualcun altro, la prima domanda e' sempre questa."""
    from importlib import metadata
    righe = []
    for pacchetto in ("pymodbus", "PySide6", "bacpypes3"):
        try:
            righe.append(f"{pacchetto}=={metadata.version(pacchetto)}")
        except metadata.PackageNotFoundError:
            righe.append(f"{pacchetto}==(assente)")
    return "librerie: " + "  ".join(righe)
