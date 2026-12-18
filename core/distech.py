"""Controller Distech in BACnet ed EC-gfxProgram (7.22), senza Qt.

Dopo il Who-Is l'app riconosce i dispositivi Distech dal vendor ID dell'I-Am (364, dal registro
dei produttori BACnet) o dal vendor-name, e per quelli raggiungibili su BACnet/IP apre
EC-gfxProgram gia' collegato al controller, come fa la pagina web del controller.

EC-gfxProgram registra in Windows il protocollo `dc-gfxapp:` (HKEY_CLASSES_ROOT\\dc-gfxapp, che
lancia DC.Gpl.Application.exe con l'indirizzo). Il formato non e' documentato: viene dalla
lettura di DC.Plugin.dll di EC-gfxProgram 7.10 (RestPluginStarter, PluginStarter.DecodeCommandLine):
- dopo `dc-gfxapp:` la prima parola e' il tipo di avvio, `rest` per un controller su IP;
- poi parametri `-nome=valore` separati da spazi (%20), nomi senza maiuscole: hostaddress,
  username, password, webservicehttpsenabled, webservicehttpsport, webservicehttpenabled,
  webservicehttpport, online;
- EC-gfxProgram decodifica l'indirizzo (%xx) e divide le parole sugli spazi, tenendo insieme quelle
  fra virgolette; da ogni parola toglie virgolette e spazi in testa e in coda. Una password con
  spazi va quindi fra virgolette, una con le virgolette dentro non si puo' passare: senza password
  EC-gfxProgram la chiede in una sua finestra.

L'accesso (utente, password, HTTPS, porta) lo sceglie il tecnico una volta per tutti i controller.
Se chiede di ricordarlo sta in %LOCALAPPDATA%\\<cartella dati>\\distech.dat, cifrato con DPAPI
(core/cifratura.py; SCANNER_DATI_DIR nelle prove). La password non va mai nel log, nelle impostazioni o nella
segnalazione; finisce solo nell'indirizzo passato a EC-gfxProgram.
"""
import base64
import ipaddress
import json
import os
import sys
from urllib.parse import quote

from . import cifratura, piattaforma
from .i18n import N_, tr

VENDOR_ID = 364                 # Distech Controls, Inc. nel registro dei vendor ID BACnet
SCHEME = "dc-gfxapp"
HANDLER_KEY = r"dc-gfxapp\shell\open\command"
FILE_NAME = "distech.dat"
_ENTROPY = b"scanner-distech-accesso"
DEFAULT_USER = "admin"
DEFAULT_PORTS = {True: 443, False: 80}


def is_distech(vendor_id=None, vendor_name=""):
    """Vero se il vendor ID e' quello di Distech o il vendor-name lo nomina."""
    try:
        if vendor_id is not None and int(vendor_id) == VENDOR_ID:
            return True
    except (TypeError, ValueError):
        pass
    return "distech" in str(vendor_name or "").lower()


def ip_host(raw_address, network=None, virtual=False):
    """L'IPv4 di un dispositivo su BACnet/IP ("192.168.1.10" o "192.168.1.10:47808"), o "" se il
    dispositivo non si raggiunge con un indirizzo IP: dietro un router (MS/TP), virtuale o altro."""
    if network is not None or virtual or not raw_address:
        return ""
    host = str(raw_address).strip().rsplit(":", 1)[0] if str(raw_address).count(":") == 1 else str(raw_address).strip()
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return ""
    if address.is_unspecified or address.is_multicast or address.is_loopback:
        return ""
    return str(address)


def check_access(username, password, https=True, port=None):
    """L'accesso ripulito: {"username", "password", "https", "port"}, o ValueError con il motivo."""
    username = str(username or "").strip()
    if not username:
        raise ValueError(N_("scrivi l'utente"))
    if any(ch in username for ch in "\"' ") or not username.isprintable():
        raise ValueError(N_("l'utente non può avere spazi o virgolette"))
    https = bool(https)
    if port in (None, ""):
        port = DEFAULT_PORTS[https]
    try:
        port = int(str(port).strip())
    except ValueError:
        raise ValueError(N_("la porta deve essere un numero")) from None
    if not 1 <= port <= 65535:
        raise ValueError(N_("la porta va da 1 a 65535"))
    password = str(password or "")
    if not password.isprintable():
        raise ValueError(N_("la password contiene caratteri non validi"))
    return {"username": username, "password": password, "https": https, "port": port}


def password_passable(password):
    """Vero se EC-gfxProgram riceve la password dall'indirizzo cosi' com'e' (vedi sopra)."""
    password = str(password or "")
    return bool(password) and '"' not in password and "'" not in password and password == password.strip()


def gfx_url(host, access):
    """L'indirizzo dc-gfxapp: che apre EC-gfxProgram collegato al controller. Senza password (vuota o
    non passabile) EC-gfxProgram la chiede lui."""
    access = check_access(access.get("username"), access.get("password"), access.get("https", True),
                          access.get("port"))
    https = access["https"]
    words = ["rest", f"-hostaddress={host}", f"-username={access['username']}"]
    if password_passable(access["password"]):
        words.append(f"-password={access['password']}")
    words += [
        f"-webservicehttpsenabled={'true' if https else 'false'}",
        f"-webservicehttpenabled={'false' if https else 'true'}",
        f"-webservicehttpsport={access['port']}" if https else f"-webservicehttpport={access['port']}",
        "-online=true",
    ]
    words = [f'"{w}"' if " " in w else w for w in words]
    return f"{SCHEME}:" + "%20".join(quote(w, safe="-=._~") for w in words)


def gfx_handler():
    """Il comando registrato per dc-gfxapp (EC-gfxProgram installato), o "" se non c'e'."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, HANDLER_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "")
    except OSError:
        return ""
    return str(value or "").strip()


def open_gfx(url):
    """Passa l'indirizzo a Windows, che apre EC-gfxProgram. OSError se non si apre."""
    if sys.platform != "win32":
        raise OSError(N_("EC-gfxProgram si apre solo su Windows: su Linux apri l'indirizzo dei controller dal browser"))
    os.startfile(url)  # noqa: S606 - l'indirizzo lo costruisce gfx_url, il programma e' quello registrato


# ------------------------------------------------------------------ accesso ricordato
_PLAIN_PREFIX = b"plain:"


def path(edition):
    return cifratura.folder(edition) / FILE_NAME


def can_remember():
    """L'accesso si puo' ricordare su questo PC? Solo con la cifratura di Windows (DPAPI): altrove la
    password resta in memoria fino alla chiusura, mai scritta in chiaro su disco."""
    return piattaforma.supports("dpapi")


def can_open():
    """EC-gfxProgram si apre da qui? Solo su Windows."""
    return piattaforma.supports("distech_open")


def save(edition, access):
    if not can_remember():
        raise OSError(tr("su questo sistema l'accesso non si ricorda (la password non si salva mai in chiaro): "
                         "resta in uso fino alla chiusura dell'app"))
    access = check_access(access.get("username"), access.get("password"), access.get("https", True),
                          access.get("port"))
    raw = json.dumps(access).encode("utf-8")
    target = path(edition)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = b"dpapi:" + base64.b64encode(cifratura.call("CryptProtectData", raw, _ENTROPY))
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    return access


def load(edition):
    """L'accesso ricordato, o None se non c'e' o non si legge (altro utente, file rovinato)."""
    try:
        data = path(edition).read_bytes()
    except OSError:
        return None
    try:
        kind, _, payload = data.partition(b":")
        raw = base64.b64decode(payload, validate=True)
        if kind == b"dpapi" and can_remember():
            raw = cifratura.call("CryptUnprotectData", raw, _ENTROPY)
        else:
            return None     # file di un altro sistema (o vecchio, in chiaro): mai letto
        item = json.loads(raw.decode("utf-8"))
        return check_access(item.get("username"), item.get("password"), item.get("https", True), item.get("port"))
    except (ValueError, OSError, UnicodeDecodeError, AttributeError):
        return None


def legacy_plain(edition):
    """C'e' un vecchio accesso salvato in forma leggibile (formato `plain:` delle versioni fino alla
    7.31)? Si guarda solo il prefisso: il contenuto non si decodifica, non si mostra e non va nel log.
    Un file DPAPI, sconosciuto, rovinato o assente: False."""
    try:
        with open(path(edition), "rb") as handle:
            return handle.read(len(_PLAIN_PREFIX)) == _PLAIN_PREFIX
    except OSError:
        return False


def remove_legacy(edition):
    """Toglie il vecchio file `plain:`, solo se e' ancora in quel formato (si ricontrolla qui).
    True se tolto, False se non c'era piu' o non e' piu' nel vecchio formato (file DPAPI, sconosciuto,
    di un'altra edizione: non si tocca). OSError con un testo chiaro se il file non si puo' togliere."""
    if not legacy_plain(edition):
        return False
    try:
        path(edition).unlink()
    except FileNotFoundError:
        return False
    except OSError as error:
        raise OSError(tr("non riesco a togliere il vecchio accesso salvato ({0}): controlla i permessi del file "
                         "e riprova").format(error.strerror or error.__class__.__name__)) from error
    return True


def remove(edition):
    try:
        path(edition).unlink()
        return True
    except FileNotFoundError:
        return False
