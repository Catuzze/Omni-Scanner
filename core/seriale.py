"""Porte seriali su Linux (7.32): elenco reale e permessi, senza Qt.

Su Linux le porte sono file /dev/tty*: se il tuo utente non e' nel gruppo `dialout` l'apertura
fallisce con "Permission denied" e il programma non sa dire il perche'. Qui si controlla prima e si
spiega cosa fare. Su Windows non cambia niente (i due controlli tornano sempre "tutto bene")."""
import errno
import os
import sys

from core.i18n import tr

PREFIXES = ("/dev/ttyUSB", "/dev/ttyACM", "/dev/ttyS", "/dev/ttyAMA", "/dev/rfcomm",
            "/dev/ttyXRUSB", "/dev/ttyAP")       # le ultime due: schede industriali Exar e Advantech


def is_linux():
    return sys.platform.startswith("linux")


def port_group(port):
    """Il gruppo che puo' usare la porta: dialout su Debian, Ubuntu e Fedora, uucp su Arch."""
    try:
        import grp
        name = grp.getgrgid(os.stat(port).st_gid).gr_name
    except (ImportError, KeyError, OSError):
        return "dialout"
    return "dialout" if name == "root" else name


def permission_message(port=""):
    """Come darti il permesso di usare la porta."""
    where = f" {port}" if port else ""
    return tr("Non hai il permesso di aprire la porta seriale{0}: aggiungi il tuo utente al gruppo {1} "
              "(sudo usermod -aG {1} $USER), poi esci dalla sessione e rientra").format(where, port_group(port))


def is_permission_error(exc):
    """L'eccezione dice che manca il permesso (anche dentro una SerialException)?"""
    if isinstance(exc, PermissionError):
        return True
    if getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM):
        return True
    text = str(exc).lower()
    return "permission denied" in text or "errno 13" in text


def access_problem(port):
    """"" se si puo' provare ad aprire la porta; altrimenti il messaggio per il tecnico.
    Solo su Linux e solo per un file che esiste davvero: un nome inesistente lo dice l'apertura."""
    if not is_linux() or not port or not str(port).startswith("/dev/"):
        return ""
    if os.path.exists(port) and not os.access(port, os.R_OK | os.W_OK):
        return permission_message(port)
    return ""


def explain(exc, port=""):
    """Il testo da mostrare per un errore di apertura: il consiglio se e' il permesso, altrimenti l'errore."""
    if is_linux() and is_permission_error(exc):
        return permission_message(port)
    return str(exc)


def list_ports(comports=None):
    """[{"port", "detail"}] delle porte presenti. Su Linux ttyUSB*, ttyACM*, ttyS* reali (pyserial
    toglie le ttyS senza hardware); ordine per nome e numero. `comports` serve alle prove."""
    if comports is None:
        try:
            from serial.tools import list_ports as lp
        except ImportError:
            return []
        comports = lp.comports
    ports = list(comports())

    def key(p):
        device = p.device
        digits = ""
        for ch in reversed(device):
            if ch.isdigit():
                digits = ch + digits
            else:
                break
        return (device[:len(device) - len(digits)], int(digits) if digits else 0)

    out = []
    for p in sorted(ports, key=key):
        if is_linux() and not p.device.startswith(PREFIXES):
            continue
        detail = p.description if p.description and p.description != "n/a" else ""
        out.append({"port": p.device, "detail": detail.replace(f" ({p.device})", "")})
    return out
