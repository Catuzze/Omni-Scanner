"""Cosa c'e' su questo sistema (7.32): Windows, Linux, o un container.

Un posto solo per le domande "si puo' fare qui?", cosi' l'interfaccia e la riga di comando
nascondono una funzione che manca invece di romperla. Niente Qt."""
import os
import sys

WINDOWS = sys.platform == "win32"
LINUX = sys.platform.startswith("linux")


def in_container():
    """Dentro Docker o Podman (file messi dal motore del container)."""
    return LINUX and (os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv"))


# le funzioni che esistono solo su Windows
_WINDOWS_ONLY = {
    "ip_alias",       # indirizzi IP aggiunti alla scheda dal simulatore (PowerShell)
    "distech_open",   # aprire EC-gfxProgram dal registro di Windows
    "dpapi",          # accesso Distech ricordato cifrato
    "auto_update",    # scarica e lancia l'installer nuovo
}


def supports(feature):
    """True se la funzione c'e' su questo sistema."""
    if feature in _WINDOWS_ONLY:
        return WINDOWS
    return True


def name():
    if WINDOWS:
        return "windows"
    if LINUX:
        return "linux-container" if in_container() else "linux"
    return sys.platform
