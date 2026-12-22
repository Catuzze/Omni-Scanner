"""Un'azione da amministratore su Linux senza avviare tutta l'app con sudo (7.33), senza Qt.

`pkexec` (polkit) c'e' in ogni desktop Linux: apre la finestra della password del sistema ed
esegue da root un solo comando. Lo usano la cattura dei pacchetti (`omni capture`, che legge la
scheda e manda i pacchetti all'app) e gli indirizzi IP aggiunti dal simulatore (`ip -batch`).
L'app resta dell'utente: impostazioni, file salvati e log non passano mai a root."""
import os
import shutil
import sys
from pathlib import Path

from .i18n import language, tr

DENIED = 126            # pkexec: finestra della password chiusa o annullata
NOT_AUTHORIZED = 127    # pkexec: non autorizzato, oppure nessuna finestra per chiedere la password


def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0


def find_tool(name):
    """Il percorso intero di un comando di sistema: su Debian /usr/sbin non e' nel PATH di un utente."""
    return shutil.which(name) or shutil.which(name, path="/usr/sbin:/sbin:/usr/bin:/bin") or ""


def prefix():
    """Quello che va davanti a un comando per eseguirlo da amministratore: niente se l'app e' gia'
    root, pkexec se c'e', None se non si puo' chiedere."""
    if is_root():
        return []
    tool = find_tool("pkexec")
    return [tool, "--disable-internal-agent"] if tool else None


def available():
    return sys.platform.startswith("linux") and prefix() is not None


def refused(code, detail=""):
    """Il motivo quando pkexec non esegue il comando; "" se il codice non e' suo."""
    if is_root():
        return ""
    if code == DENIED:
        return tr("permesso di amministratore negato")
    if code == NOT_AUTHORIZED and ("authoriz" in detail.lower() or "agent" in detail.lower()):
        return tr("il sistema non può chiedere la password di amministratore (manca un agente polkit) o il tuo utente non è autorizzato")
    return ""


def omni_command(args):
    """`omni <args>` di questa stessa copia dell'app, come lo puo' eseguire root (percorsi interi).

    Nella AppImage la cartella montata la legge solo l'utente che l'ha avviata: root esegue il
    file .AppImage, che con `omni` come primo argomento passa alla riga di comando."""
    args = ["--lang", language(), *args]
    if getattr(sys, "frozen", False):
        image, mounted = os.environ.get("APPIMAGE", ""), os.environ.get("APPDIR", "")
        if image and mounted and os.path.ismount(mounted):
            return [os.path.abspath(image), "omni", *args]
        return [str(Path(sys.executable).resolve().parent / "omni"), *args]
    root = Path(__file__).resolve().parent.parent
    return [find_tool("env"), f"PYTHONPATH={root}", sys.executable, "-m", "omni_cli", *args]
