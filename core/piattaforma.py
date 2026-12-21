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
    "distech_open",   # aprire EC-gfxProgram dal registro di Windows
    "dpapi",          # accesso Distech ricordato cifrato
}


def appimage():
    """Il file .AppImage da cui gira l'app, se l'app lo puo' sostituire; "" altrimenti."""
    path = os.environ.get("APPIMAGE", "")
    if (LINUX and getattr(sys, "frozen", False) and os.path.isfile(path)
            and os.access(path, os.W_OK) and os.access(os.path.dirname(os.path.abspath(path)), os.W_OK)):
        return os.path.abspath(path)
    return ""


def restore_environment():
    """Il pacchetto Linux parte con LD_LIBRARY_PATH sulle sue librerie: i programmi del sistema
    avviati dall'app (ping, ip, pkexec, il browser) devono invece trovare le loro. Le librerie
    dell'app non ne risentono: il percorso si legge una volta sola, all'avvio del processo."""
    if not (LINUX and getattr(sys, "frozen", False)):
        return
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original:
        os.environ["LD_LIBRARY_PATH"] = original
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)


def supports(feature):
    """True se la funzione c'e' su questo sistema."""
    if feature in _WINDOWS_ONLY:
        return WINDOWS
    if feature == "auto_update":        # Windows: l'installer nuovo; Linux: la AppImage si sostituisce
        return WINDOWS or bool(appimage())
    if feature == "ip_alias":           # indirizzi IP aggiunti alla scheda dal simulatore
        from . import permessi
        return WINDOWS or (LINUX and not in_container() and permessi.prefix() is not None
                           and bool(permessi.find_tool("ip")))
    return True


def name():
    if WINDOWS:
        return "windows"
    if LINUX:
        return "linux-container" if in_container() else "linux"
    return sys.platform
