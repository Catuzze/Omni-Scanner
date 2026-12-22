"""Aggiornamenti dell'app dalle release pubblicate su GitHub, senza Qt.

La voce aggiornamenti in edizioni/omni/edizione.ini indica il repository pubblico.
L'app riconosce solo il proprio installer
(<exe>-<versione>-Setup.exe), mai quello di un altro prodotto. Il flusso:

  1. check(): chiede a GitHub l'ultima release (le bozze e le pre-release
     sono escluse da GitHub stesso) e la confronta con la versione installata;
  2. download(): scarica l'installer e ne verifica l'impronta SHA-256, presa
     dal campo "digest" che GitHub calcola per ogni file della release o, in
     mancanza, dal file <installer>.sha256 pubblicato accanto;
  3. launch_installer(): avvia l'installer in modalita' silenziosa; l'app si
     chiude e l'installer la riapre alla fine (/AGGIORNA=1, vedi installer.iss).

Senza internet (tecnico in campo) il controllo fallisce con UpdateError e
l'app prosegue normalmente.
"""
import functools
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import piattaforma
from .edizione import CURRENT, EXE, NAME, PORTABLE, RELEASES_REPO
from .version import VERSION, version_key
from .i18n import tr

RELEASES_PAGE = f"https://github.com/{RELEASES_REPO}/releases/latest" if RELEASES_REPO else ""
MANUAL = CURRENT.manual
API_URL = "https://api.github.com"
USER_AGENT = f"{EXE}/{VERSION}"
INSTALLER_SUFFIX = "-Setup.exe"
APPIMAGE_PREFIX, APPIMAGE_SUFFIX = NAME.replace(" ", "_"), "-x86_64.AppImage"
_VERSION_TEXT = r"-\d+(?:\.\d+)*(?:-[A-Za-z0-9.]+)?"
_INSTALLER_NAME = re.compile(re.escape(EXE) + _VERSION_TEXT + re.escape(INSTALLER_SUFFIX))
_APPIMAGE_NAME = re.compile(re.escape(APPIMAGE_PREFIX) + _VERSION_TEXT + re.escape(APPIMAGE_SUFFIX))


def configured(repo=RELEASES_REPO):
    """C'e' un canale di aggiornamento? Senza, l'app non contatta GitHub."""
    return bool(repo)


def manual_url(repo=RELEASES_REPO, name=MANUAL, version=VERSION):
    """7.17: il manuale in PDF allegato alla release della versione installata (lo carica
    tools/pubblica_edizioni.py). "" se l'edizione non ha manuale o canale."""
    if not (repo and name):
        return ""
    return f"https://github.com/{repo}/releases/download/v{version}/{urllib.parse.quote(name)}"


def unavailable_message():
    return tr("Gli aggiornamenti automatici di {app} non sono ancora configurati.").format(app=NAME)


def installer_name(version):
    """Il file della release che aggiorna questa copia: l'installer, o la AppImage se gira da li'."""
    if piattaforma.appimage():
        return f"{APPIMAGE_PREFIX}-{version}{APPIMAGE_SUFFIX}"
    return f"{EXE}-{version}{INSTALLER_SUFFIX}"


def _check_installer_name(name, version=None):
    """Solo l'installer di questa edizione: quello di un altro prodotto
    installerebbe un'altra app sopra a questa."""
    pattern = _APPIMAGE_NAME if piattaforma.appimage() else _INSTALLER_NAME
    if not pattern.fullmatch(name) or (version is not None and name != installer_name(version)):
        raise UpdateError(tr("installer non valido per {app}").format(app=NAME))


class UpdateError(Exception):
    """Controllo o download non riuscito, con il motivo in italiano."""

    def __init__(self, message):
        self.message = message
        super().__init__(message)


@dataclass
class Update:
    version: str            # "6.1"
    installer_name: str     # "<exe>-6.1-Setup.exe"
    installer_url: str
    size: int
    sha256: str | None      # impronta attesa (esadecimale minuscolo), se GitHub la da'
    sha256_url: str | None  # altrimenti il file .sha256 pubblicato accanto
    page_url: str           # pagina della release (novita')
    notes: str


def _check_url(url):
    """Solo HTTPS: un installer scaricato in chiaro si potrebbe sostituire per
    strada. L'eccezione e' 127.0.0.1, usato dalle prove automatiche."""
    parts = urllib.parse.urlparse(url)
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")):
        return url
    raise UpdateError(tr("indirizzo di download non sicuro ({0})").format(url))


def _safe_page(url):
    """La pagina della release da aprire nel browser: solo una pagina https di GitHub (7.18.4:
    `html_url` arrivava dalla risposta e si apriva qualunque fosse lo schema). Come in
    `_check_url`, 127.0.0.1 resta per le prove automatiche."""
    url = str(url or "")
    parts = urllib.parse.urlparse(url)
    if parts.scheme == "https" and parts.hostname == "github.com":
        return url
    if parts.scheme in ("http", "https") and parts.hostname in ("127.0.0.1", "localhost"):
        return url
    return RELEASES_PAGE


@functools.lru_cache(maxsize=1)
def _ssl_context():
    """Certificati verificati dal sistema operativo, come fa il browser
    (truststore). Con l'elenco proprio di Python, su alcuni PC Windows la
    verifica falliva ("unable to get local issuer certificate"): Windows
    scarica le radici solo quando servono, e antivirus o proxy aziendali che
    ispezionano l'HTTPS usano un certificato che solo Windows conosce."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:           # truststore assente o sistema non supportato
        return ssl.create_default_context()


def certificate_check():
    """Per la diagnostica: chi verifica i certificati HTTPS."""
    if type(_ssl_context()).__module__.startswith("truststore"):
        return tr("verificati dal sistema operativo (truststore)")
    return tr("elenco di Python (truststore non disponibile)")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """7.18.4: anche l'indirizzo di un rinvio (GitHub manda gli installer su un altro host) passa
    da _check_url; prima si controllava solo il primo indirizzo."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def urlopen(request, timeout):
    """urlopen con i certificati del sistema e i rinvii controllati."""
    opener = urllib.request.build_opener(_SafeRedirect(), urllib.request.HTTPSHandler(context=_ssl_context()))
    return opener.open(request, timeout=timeout)


def _open(url, timeout, accept="application/vnd.github+json"):
    request = urllib.request.Request(_check_url(url), headers={
        "User-Agent": USER_AGENT, "Accept": accept, "X-GitHub-Api-Version": "2022-11-28"})
    try:
        return urlopen(request, timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError(tr("nessuna versione pubblicata")) from None
        if exc.code in (403, 429):
            raise UpdateError(tr("troppe richieste a GitHub in poco tempo, riprova fra un'ora")) from None
        raise UpdateError(tr("GitHub ha risposto con l'errore {0}").format(exc.code)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ssl.SSLCertVerificationError) or isinstance(exc, ssl.SSLCertVerificationError):
            raise UpdateError(tr("connessione sicura a GitHub non verificata: di solito un antivirus o un proxy aziendale che "
                                 "controlla le connessioni HTTPS con un certificato che Windows non riconosce [{0}]").format(getattr(reason, 'verify_message', '') or reason)) from None
        raise UpdateError(tr("GitHub non raggiungibile: nessuna connessione a internet o rete bloccata ({0})").format(reason)) from None


def latest_release(repo=RELEASES_REPO, api=API_URL, timeout=8):
    if not configured(repo):
        raise UpdateError(unavailable_message())
    with _open(f"{api}/repos/{repo}/releases/latest", timeout) as response:
        try:
            return json.load(response)
        except ValueError:
            raise UpdateError(tr("risposta di GitHub non leggibile")) from None
        except OSError as exc:
            raise UpdateError(tr("risposta di GitHub interrotta ({0})").format(exc)) from None


def find_update(release, current=VERSION):
    """Release di GitHub -> Update se e' piu' nuova della versione installata,
    altrimenti None."""
    tag = str(release.get("tag_name", ""))
    try:
        newer = version_key(tag) > version_key(current)
    except ValueError:
        raise UpdateError(tr("etichetta della release non valida ({0!r})").format(tag)) from None
    if not newer:
        return None
    version = tag.lstrip("vV")
    assets = release.get("assets") or []
    installer = next((a for a in assets if a.get("name") == installer_name(version)), None)
    if installer is None:
        raise UpdateError(tr("la versione {0} non contiene l'installer").format(version))
    digest = str(installer.get("digest") or "")
    sha256 = digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else None
    sidecar = next((a for a in assets if a.get("name") == installer["name"] + ".sha256"), None)
    if sha256 is None and sidecar is None:
        raise UpdateError(tr("la versione {0} non ha l'impronta SHA-256 dell'installer: non si installa").format(version))
    return Update(
        version=version,
        installer_name=installer["name"],
        installer_url=installer["browser_download_url"],
        size=int(installer.get("size") or 0),
        sha256=sha256,
        sha256_url=sidecar["browser_download_url"] if sidecar else None,
        page_url=_safe_page(release.get("html_url")),
        notes=str(release.get("body") or ""),
    )


def check(current=VERSION, repo=RELEASES_REPO, api=API_URL, timeout=8):
    """Update se su GitHub c'e' una versione piu' nuova, altrimenti None."""
    return find_update(latest_release(repo, api, timeout), current)


def _expected_sha256(update, timeout):
    if update.sha256:
        return update.sha256
    with _open(update.sha256_url, timeout, accept="application/octet-stream") as response:
        text = response.read(4096).decode("ascii", errors="replace").split()
    # 7.18.4: anche 64 caratteri che non sono esadecimali (prima diventava un "impronta diversa")
    if not text or not re.fullmatch(r"[0-9a-fA-F]{64}", text[0]):
        raise UpdateError(tr("file .sha256 dell'installer non valido"))
    return text[0].lower()


def download(update, folder, progress=None, timeout=30):
    """Scarica l'installer in `folder` e ne verifica l'impronta. Ritorna il
    percorso del file; se l'impronta non torna il file viene cancellato.
    progress(scaricati, totali) viene chiamato a ogni blocco."""
    _check_installer_name(update.installer_name, update.version)
    expected = _expected_sha256(update, timeout)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / Path(update.installer_name).name
    partial = final.with_name(final.name + ".part")
    digest = hashlib.sha256()
    done = 0
    try:
        with _open(update.installer_url, timeout, accept="application/octet-stream") as response, \
                open(partial, "wb") as out:
            total = int(response.headers.get("Content-Length") or update.size or 0)
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    except OSError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(tr("download interrotto ({0})").format(exc)) from None
    if digest.hexdigest() != expected:
        partial.unlink(missing_ok=True)
        raise UpdateError(tr("il file scaricato non corrisponde all'originale (impronta SHA-256 diversa): "
                          "non viene installato"))
    os.replace(partial, final)
    _VERIFIED[str(final)] = expected
    return final


# installer scaricati e verificati in questa sessione: percorso -> impronta. launch_installer la
# ricontrolla subito prima di avviarlo (7.18.4: fra il download e l'avvio un altro programma
# dello stesso utente poteva sostituire il file nella cartella temporanea)
_VERIFIED = {}


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def installer_command(path):
    """Installer di Inno Setup senza domande: mostra solo l'avanzamento, chiude
    l'app se e' ancora aperta e, con /AGGIORNA=1, la riapre alla fine. La
    cartella e la modalita' (utente o tutti gli utenti) restano quelle
    dell'installazione precedente."""
    _check_installer_name(Path(path).name)
    return [str(path), "/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/AGGIORNA=1"]


def can_self_update():
    """L'app installata su Windows e la AppImage si aggiornano da sole: dai sorgenti si
    aggiorna con git, il .deb con il gestore dei pacchetti."""
    if piattaforma.appimage():
        return True
    return PORTABLE is None and sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _launch_appimage(path, expected):
    """Mette la AppImage scaricata al posto di quella in uso e la avvia. Quella in uso resta aperta
    fino alla chiusura dell'app anche se il file non c'e' piu'. Se il nome del file ha il numero di
    versione prende quello nuovo; un nome scelto da te resta."""
    current = Path(piattaforma.appimage())
    target = current.with_name(Path(path).name) if _APPIMAGE_NAME.fullmatch(current.name) else current
    fresh = target.with_name(target.name + ".part")
    try:
        shutil.copyfile(path, fresh)
        fresh.chmod(current.stat().st_mode | 0o700)
        if _file_sha256(fresh) != expected:
            raise UpdateError(tr("l'installer è cambiato dopo il download (impronta SHA-256 diversa): non si avvia"))
        os.replace(fresh, target)
    except (OSError, UpdateError):
        fresh.unlink(missing_ok=True)
        raise
    # la copia nuova non deve credersi figlia di questa: ne' le variabili di AppImage ne' quelle del pacchetto
    env = {k: v for k, v in os.environ.items() if k not in ("APPIMAGE", "APPDIR", "ARGV0", "OWD")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([str(target)], env=env, start_new_session=True, close_fds=True, stdin=subprocess.DEVNULL)
    if target != current:
        current.unlink(missing_ok=True)


def launch_installer(path):
    command = installer_command(path)
    expected = _VERIFIED.get(str(path))
    if expected is None:
        raise UpdateError(tr("installer non scaricato da questa app: non si avvia"))
    try:
        if _file_sha256(path) != expected:
            raise UpdateError(tr("l'installer è cambiato dopo il download (impronta SHA-256 diversa): non si avvia"))
    except OSError as exc:
        raise UpdateError(tr("installer non leggibile ({0})").format(exc)) from None
    if piattaforma.appimage():
        _launch_appimage(path, expected)
        return
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    subprocess.Popen(command, creationflags=flags, close_fds=True)


# ------------------------------------------------------------------ Linux e altri sistemi (7.32)
def check_manual(current=VERSION, repo=RELEASES_REPO, api=API_URL, timeout=8):
    """Come check(), ma senza chiedere l'installer: serve dove l'app non si aggiorna da sola
    (Linux). Update con installer_url vuoto e page_url = pagina della release; None se sei aggiornato."""
    release = latest_release(repo, api, timeout)
    tag = str(release.get("tag_name", ""))
    try:
        newer = version_key(tag) > version_key(current)
    except ValueError:
        raise UpdateError(tr("etichetta della release non valida ({0!r})").format(tag)) from None
    if not newer:
        return None
    return Update(version=tag.lstrip("vV"), installer_name="", installer_url="", size=0, sha256=None,
                  sha256_url=None, page_url=_safe_page(release.get("html_url")), notes=str(release.get("body") or ""))


def auto_update_supported():
    """True dove l'app puo' aggiornarsi da sola: su Windows con l'installer, su Linux la AppImage."""
    return piattaforma.supports("auto_update")


def check_for_this_system(current=VERSION, repo=RELEASES_REPO, api=API_URL, timeout=8):
    """Il controllo giusto per questo sistema: check() dove l'app si aggiorna da sola, altrove
    check_manual(). Una release senza AppImage si segnala lo stesso: si apre la sua pagina."""
    if piattaforma.appimage():
        try:
            return check(current, repo, api, timeout)
        except UpdateError:
            return check_manual(current, repo, api, timeout)
    if auto_update_supported():
        return check(current, repo, api, timeout)
    return check_manual(current, repo, api, timeout)


def update_notice(update):
    """Cosa dire (e dove mandare) quando c'e' una versione nuova. Dizionario per l'interfaccia:
    {"version", "auto" (si installa da sola?), "url" (pagina delle release), "message"}.
    Su Linux niente installazione automatica: solo il testo e il link."""
    url = (update.page_url if update is not None else "") or RELEASES_PAGE
    version = update.version if update is not None else ""
    if auto_update_supported():
        message = tr("È disponibile la versione {0}").format(version)
    else:
        message = tr("È disponibile la versione {0}: su questo sistema l'aggiornamento non si installa da solo, "
                     "scaricala dalla pagina delle release: {1}").format(version, url)
    return {"version": version, "auto": auto_update_supported(), "url": url, "message": message}
