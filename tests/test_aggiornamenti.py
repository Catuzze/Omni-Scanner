"""Aggiornamenti dell'app: confronto delle versioni, lettura della release e
download verificato. Un piccolo server HTTP su 127.0.0.1 fa la parte di
GitHub (API delle release e file da scaricare), quindi niente rete vera."""
import hashlib
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core import edizione, updates
from core.edizione import EXE, NAME
from core.updates import Update, UpdateError, find_update
from core.version import VERSION, version_tuple

REPO = "BIG/rilasci"
INSTALLER = b"MZ" + b"installer finto di Omni-Scanner " * 40000      # ~1.2 MB, piu' blocchi
INSTALLER_SHA = hashlib.sha256(INSTALLER).hexdigest()


class FakeGitHub(ThreadingHTTPServer):
    """Risposte configurabili: routes[path] = (codice, corpo in bytes)."""
    daemon_threads = True

    def __init__(self):
        self.routes = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(inner):
                code, body = self.routes.get(inner.path, (404, b"{}"))
                inner.send_response(code)
                inner.send_header("Content-Length", str(len(body)))
                inner.end_headers()
                inner.wfile.write(body)

            def log_message(inner, *args):
                pass

        super().__init__(("127.0.0.1", 0), Handler)

    @property
    def base(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    def publish(self, tag, digest=True, sidecar=False, installer=True):
        name = updates.installer_name(tag.lstrip("v"))
        assets = []
        if installer:
            asset = {"name": name, "size": len(INSTALLER), "browser_download_url": f"{self.base}/dl/{name}"}
            if digest:
                asset["digest"] = f"sha256:{INSTALLER_SHA}"
            assets.append(asset)
            self.routes[f"/dl/{name}"] = (200, INSTALLER)
        if sidecar:
            assets.append({"name": name + ".sha256", "browser_download_url": f"{self.base}/dl/{name}.sha256"})
            self.routes[f"/dl/{name}.sha256"] = (200, f"{INSTALLER_SHA}  {name}\n".encode())
        release = {"tag_name": tag, "html_url": f"{self.base}/release/{tag}", "body": "Novità di prova", "assets": assets}
        self.routes[f"/repos/{REPO}/releases/latest"] = (200, json.dumps(release).encode())
        return release


@pytest.fixture
def github():
    server = FakeGitHub()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


# ------------------------------------------------------------------ versioni

@pytest.mark.parametrize("text, expected", [
    ("6.0", (6, 0, 0)), ("v6.1", (6, 1, 0)), ("6.0.2", (6, 0, 2)), ("V7", (7, 0, 0)), ("6.1-beta", (6, 1, 0)),
])
def test_version_tuple(text, expected):
    assert version_tuple(text) == expected


def test_version_confronto():
    assert version_tuple("6.0.1") > version_tuple("6.0")
    assert version_tuple("6.10") > version_tuple("6.9")          # numeri, non testo
    assert version_tuple("6.0") == version_tuple("6.0.0")


def test_le_beta_vengono_prima_della_versione_finale():
    from core.version import is_prerelease, version_key
    order = ["6.4", "6.5-beta1", "6.5-beta2", "6.5-beta10", "6.5", "6.5.1"]
    assert sorted(reversed(order), key=version_key) == order
    assert is_prerelease("v6.5-beta1") and not is_prerelease("6.5")


def test_chi_ha_una_beta_riceve_la_versione_finale(github):
    github.publish("v6.5")
    assert updates.check(current="6.5-beta1", repo=REPO, api=github.base).version == "6.5"


def test_una_beta_non_torna_indietro_alla_versione_precedente(github):
    """GitHub da' come "ultima" la 6.4 (le pre-release sono escluse): chi ha la
    6.5-beta1 non deve ricevere la proposta di "aggiornare" alla 6.4."""
    github.publish("v6.4")
    assert updates.check(current="6.5-beta1", repo=REPO, api=github.base) is None


def test_versione_letta_dal_file():
    assert version_tuple(VERSION) >= (6, 0, 0)


# ------------------------------------------------------------ release di GitHub

def test_release_piu_nuova(github):
    github.publish("v99.0")
    update = updates.check(current="6.0", repo=REPO, api=github.base)
    assert update.version == "99.0"
    assert update.installer_name == f"{EXE}-99.0-Setup.exe"
    assert update.sha256 == INSTALLER_SHA
    assert update.notes == "Novità di prova"


@pytest.mark.parametrize("tag", ["v6.0", "v6.0.0", "v5.9"])
def test_nessun_aggiornamento_se_uguale_o_vecchia(github, tag):
    github.publish(tag)
    assert updates.check(current="6.0", repo=REPO, api=github.base) is None


def test_repository_senza_release(github):
    with pytest.raises(UpdateError) as err:
        updates.check(current="6.0", repo=REPO, api=github.base)
    assert err.value.message == "nessuna versione pubblicata"


def test_github_non_raggiungibile():
    with socket.socket() as s:            # porta libera, nessuno in ascolto
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(UpdateError) as err:
        updates.check(current="6.0", repo=REPO, api=f"http://127.0.0.1:{port}", timeout=2)
    assert err.value.message.startswith("GitHub non raggiungibile")


def test_troppe_richieste(github):
    github.routes[f"/repos/{REPO}/releases/latest"] = (403, b"{}")
    with pytest.raises(UpdateError, match="troppe richieste"):
        updates.check(current="6.0", repo=REPO, api=github.base)


def test_release_senza_installer_o_senza_impronta():
    with pytest.raises(UpdateError, match="non contiene l'installer"):
        find_update({"tag_name": "v9", "assets": [{"name": "note.txt"}]}, current="6.0")
    with pytest.raises(UpdateError, match="impronta SHA-256"):
        find_update({"tag_name": "v9", "assets": [
            {"name": f"{EXE}-9-Setup.exe", "browser_download_url": "https://x/y"}]}, current="6.0")


def test_certificati_verificati_dal_sistema(monkeypatch):
    """Le richieste usano la verifica del sistema operativo (truststore), non
    l'elenco di certificati di Python: su alcuni PC Windows quello falliva."""
    import truststore
    import urllib.error
    import urllib.request
    seen = {}

    def fake_open(self, request, timeout=None):
        # 7.18.4: le richieste passano da un opener con i rinvii controllati (updates.urlopen)
        https = [h for h in self.handlers if isinstance(h, urllib.request.HTTPSHandler)]
        seen["context"] = https[0]._context
        raise urllib.error.URLError("fine della prova")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fake_open)
    with pytest.raises(UpdateError):
        updates.check(current="6.0", repo=REPO, api="https://api.github.com")
    assert isinstance(seen["context"], truststore.SSLContext)
    assert updates.certificate_check() == "verificati dal sistema operativo (truststore)"


def test_certificato_non_verificato_spiegato(monkeypatch):
    """L'errore del collega: prima diceva "nessuna connessione a internet"."""
    import ssl
    import urllib.error
    import urllib.request
    detail = "certificate verify failed: unable to get local issuer certificate (_ssl.c:1032)"

    def fake_open(self, request, timeout=None):
        raise urllib.error.URLError(ssl.SSLCertVerificationError(1, detail))

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fake_open)
    with pytest.raises(UpdateError) as err:
        updates.check(current="6.0", repo=REPO, api="https://api.github.com")
    assert err.value.message.startswith("connessione sicura a GitHub non verificata: di solito un antivirus")
    assert "unable to get local issuer certificate" in err.value.message
    assert "nessuna connessione a internet" not in err.value.message


def test_indirizzi_non_sicuri_rifiutati(tmp_path):
    update = Update("9", f"{EXE}-9-Setup.exe", "http://esempio.it/a.exe", 1, "0" * 64, None, "", "")
    with pytest.raises(UpdateError, match="non sicuro"):
        updates.download(update, tmp_path)
    assert list(tmp_path.iterdir()) == []


# ------------------------------------------------------------------- download

def test_download_verificato(github, tmp_path):
    github.publish("v99.0")
    update = updates.check(current="6.0", repo=REPO, api=github.base)
    seen = []
    path = updates.download(update, tmp_path, progress=lambda done, total: seen.append((done, total)))
    assert path.read_bytes() == INSTALLER
    assert path.name == f"{EXE}-99.0-Setup.exe"
    assert seen[-1] == (len(INSTALLER), len(INSTALLER)) and len(seen) > 1
    assert not list(tmp_path.glob("*.part"))


def test_download_con_file_sha256(github, tmp_path):
    github.publish("v99.0", digest=False, sidecar=True)
    update = updates.check(current="6.0", repo=REPO, api=github.base)
    assert update.sha256 is None and update.sha256_url
    assert updates.download(update, tmp_path).read_bytes() == INSTALLER


def test_download_manomesso_non_si_installa(github, tmp_path):
    github.publish("v99.0")
    update = updates.check(current="6.0", repo=REPO, api=github.base)
    github.routes[f"/dl/{update.installer_name}"] = (200, INSTALLER[:-1] + b"X")
    with pytest.raises(UpdateError, match="impronta SHA-256 diversa"):
        updates.download(update, tmp_path)
    assert list(tmp_path.iterdir()) == []                  # niente file a meta' o sbagliati


def test_comando_installer_silenzioso_che_riapre_l_app():
    command = updates.installer_command(f"C:/Temp/{EXE}-9-Setup.exe")
    assert command[0] == f"C:/Temp/{EXE}-9-Setup.exe"
    assert {"/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/AGGIORNA=1"} <= set(command)


def test_dai_sorgenti_non_si_aggiorna_da_solo():
    assert updates.can_self_update() is False      # pytest non gira nell'exe installato


@pytest.mark.parametrize("repo", ["", None])
def test_senza_canale_nessuna_richiesta(repo, monkeypatch):
    """Un'edizione senza repository delle release (voce aggiornamenti vuota)
    non contatta GitHub."""
    monkeypatch.setattr(updates, "_open", lambda *a, **k: pytest.fail("nessuna richiesta senza canale"))
    assert not updates.configured(repo)
    with pytest.raises(UpdateError, match="non sono ancora configurati"):
        updates.check(repo=repo)


@pytest.mark.parametrize("other", [e for e in edizione.available() if e != edizione.ID])
def test_installer_di_un_altra_edizione_rifiutato(other, tmp_path, monkeypatch):
    """L'installer dell'altro prodotto non si propone, non si scarica e non si
    avvia: installerebbe un'altra app sopra a questa."""
    name = f"{edizione.load(other).exe}-99.0-Setup.exe"
    with pytest.raises(UpdateError, match="non contiene l'installer"):
        find_update({"tag_name": "v99.0", "assets": [{"name": name, "digest": "sha256:" + INSTALLER_SHA,
                                                      "browser_download_url": "https://example.org/" + name}]})
    monkeypatch.setattr(updates, "_open", lambda *a, **k: pytest.fail("download dell'altra edizione"))
    with pytest.raises(UpdateError, match="installer non valido"):
        updates.download(Update("99.0", name, "https://example.org/a.exe", 1, INSTALLER_SHA, None, "", ""), tmp_path)
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda *a, **k: pytest.fail("installer dell'altra edizione avviato"))
    with pytest.raises(UpdateError, match="installer non valido"):
        updates.launch_installer("C:/Temp/" + name)


# ------------------------------------------------- nell'app (view-model Qt)
# Il Backend guidato come farebbe la UI: controllo, barra in alto, download,
# avvio dell'installer e chiusura dell'app. L'installer e la chiusura sono
# finti (si registra solo che sarebbero partiti).

@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_aggiornamenti")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=5.0):
    import time
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return condition()


class Spy:
    """Installer, chiusura dell'app e browser finti."""

    def __init__(self):
        self.installer = None
        self.quit = 0
        self.opened = []


@pytest.fixture
def app_backend(qt_app, github, tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    spy = Spy()
    monkeypatch.setattr(updates, "launch_installer", lambda path: setattr(spy, "installer", path))
    b = Backend()
    b._updates_api, b._updates_repo = github.base, REPO
    b._update_folder = tmp_path / "scaricati"
    b._quit_app = lambda: setattr(spy, "quit", spy.quit + 1)
    b._open_url = spy.opened.append
    b.spy = spy
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def log_of(backend, level=None):
    return [i["message"] for i in backend._log.items if level is None or i["level"] == level]


def checked(backend, manual=False):
    backend.checkUpdates(manual)
    assert wait_for(lambda: backend.updateState != "checking"), log_of(backend)


def test_app_avvisa_della_versione_nuova(app_backend, github):
    github.publish("v99.0")
    checked(app_backend)
    assert app_backend.updateState == "available"
    assert app_backend.updateVersion == "99.0"
    assert app_backend.updateBanner
    assert f"Aggiornamento disponibile: {NAME} 99.0 (installata {VERSION})" in log_of(app_backend, "success")


def test_app_aggiorna_e_si_riavvia(app_backend, github, monkeypatch):
    monkeypatch.setattr(updates, "can_self_update", lambda: True)
    monkeypatch.setattr(updates, "auto_update_supported", lambda: True)  # 7.32: come su Windows
    github.publish("v99.0")
    checked(app_backend)
    app_backend.installUpdate()
    assert app_backend.updateState == "downloading"
    assert wait_for(lambda: app_backend.spy.quit == 1, timeout=8), log_of(app_backend)
    assert app_backend.spy.installer.read_bytes() == INSTALLER
    assert app_backend.spy.installer.parent == app_backend._update_folder
    assert app_backend.updateState == "installing"
    assert app_backend.updateProgress == 1.0
    assert any("installer verificato (SHA-256)" in m for m in log_of(app_backend, "success"))


def test_app_non_installa_un_download_manomesso(app_backend, github, monkeypatch):
    monkeypatch.setattr(updates, "can_self_update", lambda: True)
    monkeypatch.setattr(updates, "auto_update_supported", lambda: True)  # 7.32: come su Windows
    github.publish("v99.0")
    checked(app_backend)
    github.routes[f"/dl/{EXE}-99.0-Setup.exe"] = (200, INSTALLER[:-1] + b"X")
    app_backend.installUpdate()
    assert wait_for(lambda: app_backend.updateState == "error"), log_of(app_backend)
    assert app_backend.spy.installer is None and app_backend.spy.quit == 0
    assert app_backend.updateBanner                  # la barra resta, con "Riprova"
    assert any("impronta SHA-256 diversa" in m for m in log_of(app_backend, "error"))
    # l'originale torna disponibile: "Riprova" installa
    github.routes[f"/dl/{EXE}-99.0-Setup.exe"] = (200, INSTALLER)
    app_backend.installUpdate()
    assert wait_for(lambda: app_backend.spy.quit == 1, timeout=8), log_of(app_backend)


def test_app_dai_sorgenti_apre_la_pagina(app_backend, github):
    release = github.publish("v99.0")
    checked(app_backend)
    app_backend.installUpdate()                      # pytest non e' l'exe installato
    assert app_backend.spy.opened == [release["html_url"]]
    assert app_backend.spy.installer is None and app_backend.updateState == "available"


def test_app_gia_aggiornata(app_backend, github):
    github.publish(f"v{VERSION}")
    checked(app_backend)                             # all'avvio: nessun messaggio
    assert app_backend.updateState == "latest" and not app_backend.updateBanner
    assert not any("ultima versione" in m for m in log_of(app_backend))
    checked(app_backend, manual=True)                # dalla finestra Informazioni
    assert f"Aggiornamenti: {NAME} {VERSION} è l'ultima versione" in log_of(app_backend, "success")


def test_app_senza_internet_all_avvio_non_disturba(app_backend):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        app_backend._updates_api = f"http://127.0.0.1:{s.getsockname()[1]}"
    checked(app_backend)
    assert app_backend.updateState == "" and not app_backend.updateBanner
    assert log_of(app_backend, "warning") == []
    checked(app_backend, manual=True)
    assert app_backend.updateMessage.startswith("Controllo non riuscito: GitHub non raggiungibile")
    assert any("controllo non riuscito" in m for m in log_of(app_backend, "warning"))


def test_app_chiudi_l_avviso(app_backend, github):
    github.publish("v99.0")
    checked(app_backend)
    app_backend.dismissUpdate()
    assert not app_backend.updateBanner
    assert app_backend.updateState == "available"    # resta nella finestra Informazioni


def test_app_controllo_all_avvio_si_puo_spegnere(app_backend, github):
    from PySide6.QtCore import QSettings
    github.publish("v99.0")
    app_backend.setProperty("updateAuto", False)
    assert QSettings().value("updates/auto", type=bool) is False
    app_backend._update_delay_ms = 0
    app_backend.startUpdateCheck()
    assert not wait_for(lambda: app_backend.updateState != "", timeout=0.5)
    app_backend.setProperty("updateAuto", True)
    app_backend.startUpdateCheck()
    assert wait_for(lambda: app_backend.updateState == "available"), log_of(app_backend)


def test_app_controllo_fallito_non_toglie_la_versione_trovata(app_backend, github):
    github.publish("v99.0")
    checked(app_backend)
    github.routes.clear()                            # GitHub non risponde piu'
    checked(app_backend, manual=True)
    assert app_backend.updateState == "available" and app_backend.updateBanner
    assert any("controllo non riuscito" in m for m in log_of(app_backend, "warning"))


def test_app_senza_canale_non_contatta_github(app_backend, monkeypatch):
    """Edizione senza canale: niente controllo all'avvio ne' a mano, niente
    download, niente pagina, niente barra; Informazioni dice perche'."""
    monkeypatch.setattr(updates, "check", lambda *a, **k: pytest.fail("nessun canale configurato"))
    app_backend._updates_repo = ""
    app_backend._update_delay_ms = 0
    assert not app_backend.updateConfigured and not app_backend.updateAuto
    app_backend.startUpdateCheck()
    app_backend.checkUpdates(True)
    app_backend.installUpdate()
    app_backend.openUpdatePage()
    assert wait_for(lambda: app_backend.updateState == "disabled")
    assert "non sono ancora configurati" in app_backend.updateMessage
    assert not app_backend.updateBanner and app_backend.spy.opened == [] and app_backend.spy.installer is None


def test_app_cancella_l_installer_dell_aggiornamento_precedente(app_backend):
    folder = app_backend._update_folder
    folder.mkdir(parents=True)
    (folder / f"{EXE}-6.0-Setup.exe").write_bytes(INSTALLER)
    (folder / "altro.txt").write_text("non e' nostro")
    app_backend._update_delay_ms = 0
    app_backend.setProperty("updateAuto", False)
    app_backend.startUpdateCheck()
    assert wait_for(lambda: not (folder / f"{EXE}-6.0-Setup.exe").exists())
    assert (folder / "altro.txt").exists()


# ---------------------------------------------- 7.18.4: rinvii, impronte e avvio dell'installer
def test_rinvio_verso_un_indirizzo_non_sicuro_rifiutato():
    import urllib.request
    handler = updates._SafeRedirect()
    request = urllib.request.Request("https://github.com/x")
    with pytest.raises(UpdateError, match="non sicuro"):
        handler.redirect_request(request, None, 302, "Found", {}, "http://esempio.it/installer.exe")
    assert handler.redirect_request(request, None, 302, "Found", {}, "https://objects.githubusercontent.com/a")


def test_pagina_della_release_solo_github():
    assert updates._safe_page("https://github.com/a/b/releases/tag/v9") == "https://github.com/a/b/releases/tag/v9"
    assert updates._safe_page("file:///C:/Windows/System32/calc.exe") == updates.RELEASES_PAGE
    assert updates._safe_page("https://esempio.it/x") == updates.RELEASES_PAGE


def test_sha256_non_esadecimale_rifiutato(monkeypatch):
    import io
    update = Update("9", f"{EXE}-9-Setup.exe", "https://esempio.it/a.exe", 1, None,
                    "https://esempio.it/a.sha256", "", "")
    monkeypatch.setattr(updates, "_open", lambda *a, **k: io.BytesIO(b"z" * 64 + b"  a.exe"))
    with pytest.raises(UpdateError, match="non valido"):
        updates._expected_sha256(update, 5)


def test_installer_non_scaricato_o_cambiato_non_si_avvia(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(updates.subprocess, "Popen", lambda *a, **k: pytest.fail("installer avviato"))
    path = tmp_path / f"{EXE}-9-Setup.exe"
    path.write_bytes(b"installer")
    with pytest.raises(UpdateError, match="non scaricato"):
        updates.launch_installer(path)
    monkeypatch.setitem(updates._VERIFIED, str(path), hashlib.sha256(b"installer").hexdigest())
    path.write_bytes(b"cambiato")                              # sostituito dopo il download
    with pytest.raises(UpdateError, match="cambiato"):
        updates.launch_installer(path)
