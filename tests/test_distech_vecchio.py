"""7.32: il vecchio accesso Distech salvato in forma leggibile (`plain:`, versioni fino alla 7.31).

Si riconosce dal solo prefisso (mai decodificato, mai nel log o nei messaggi) e si toglie solo su
conferma della persona; file DPAPI, sconosciuti e di altre edizioni non si toccano. File sempre
sintetici, in cartelle temporanee.
"""
import base64
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import distech  # noqa: E402
from core.edizione import CURRENT as EDITION  # noqa: E402
from tests import finestra as f  # noqa: E402

SEGRETO = "Segreta-Vecchia-9"
PLAIN = b"plain:" + base64.b64encode(('{"username":"tecnico","password":"%s"}' % SEGRETO).encode())


@pytest.fixture(autouse=True)
def cartella(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANNER_DATI_DIR", str(tmp_path / "dati"))
    (tmp_path / "dati").mkdir()
    return tmp_path / "dati"


def scrivi(contenuto):
    distech.path(EDITION).write_bytes(contenuto)


# ---------------------------------------------------------------- core
def test_fuori_da_windows_non_si_salvano_segreti(monkeypatch):
    monkeypatch.setattr(distech, "can_remember", lambda: False)
    with pytest.raises(OSError):
        distech.save(EDITION, {"username": "a", "password": "Segreta1"})
    assert not distech.path(EDITION).exists()


def test_riconosce_solo_il_formato_plain():
    assert not distech.legacy_plain(EDITION)             # niente file
    scrivi(PLAIN)
    assert distech.legacy_plain(EDITION)
    scrivi(b"dpapi:AAAA")
    assert not distech.legacy_plain(EDITION)
    scrivi(b"qualcosa di mai visto")
    assert not distech.legacy_plain(EDITION)
    scrivi(b"")
    assert not distech.legacy_plain(EDITION)


def test_il_riconoscimento_non_decodifica_il_contenuto(monkeypatch):
    scrivi(PLAIN)
    monkeypatch.setattr(base64, "b64decode", lambda *a, **k: pytest.fail("il contenuto non si decodifica"))
    assert distech.legacy_plain(EDITION)


def test_remove_legacy_toglie_il_file_plain():
    scrivi(PLAIN)
    assert distech.remove_legacy(EDITION) is True
    assert not distech.path(EDITION).exists()
    assert distech.remove_legacy(EDITION) is False        # gia' tolto


@pytest.mark.parametrize("contenuto", [b"dpapi:AAAA", b"sconosciuto", b"plainx"])
def test_remove_legacy_conserva_gli_altri_file(contenuto):
    scrivi(contenuto)
    assert distech.remove_legacy(EDITION) is False
    assert distech.path(EDITION).read_bytes() == contenuto


def test_remove_legacy_ricontrolla_al_momento_della_rimozione(monkeypatch):
    """Il file e' plain al primo controllo ma diventa DPAPI prima della rimozione: resta."""
    scrivi(PLAIN)
    chiamate = []
    vero = distech.legacy_plain

    def finto(edition):
        chiamate.append(1)
        risposta = vero(edition)
        scrivi(b"dpapi:AAAA")                              # cambia dopo il primo controllo
        return risposta
    monkeypatch.setattr(distech, "legacy_plain", finto)
    assert distech.legacy_plain(EDITION)
    monkeypatch.setattr(distech, "legacy_plain", vero)
    assert distech.remove_legacy(EDITION) is False
    assert distech.path(EDITION).read_bytes() == b"dpapi:AAAA"


def test_altre_edizioni_non_si_toccano(cartella, monkeypatch):
    """Il file di un'altra edizione (altra cartella dei dati) resta anche se e' plain."""
    from types import SimpleNamespace
    altra = SimpleNamespace(data_dir="AltraEdizione")
    monkeypatch.delenv("SCANNER_DATI_DIR")
    monkeypatch.setenv("LOCALAPPDATA", str(cartella / "local"))
    monkeypatch.setattr(sys, "platform", sys.platform)
    for edizione in (EDITION, altra):
        distech.path(edizione).parent.mkdir(parents=True, exist_ok=True)
        distech.path(edizione).write_bytes(PLAIN)
    if distech.path(EDITION) == distech.path(altra):
        pytest.skip("stessa cartella")
    assert distech.remove_legacy(EDITION) is True
    assert distech.path(altra).read_bytes() == PLAIN


def test_errore_di_permesso_ha_un_messaggio_chiaro(monkeypatch):
    scrivi(PLAIN)
    from pathlib import Path

    def nega(self, *a, **k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(Path, "unlink", nega)
    with pytest.raises(OSError, match="permessi") as errore:
        distech.remove_legacy(EDITION)
    assert SEGRETO not in str(errore.value)
    assert distech.path(EDITION).read_bytes() == PLAIN


def test_percorso_dpapi_di_windows_invariato(monkeypatch):
    """Con la DPAPI (imitata) salva e rilegge come prima e il file non e' un vecchio plain."""
    from core import cifratura
    monkeypatch.setattr(distech, "can_remember", lambda: True)
    monkeypatch.setattr(cifratura, "call", lambda name, data, entropy: base64.b85encode(data[::-1])
                        if name == "CryptProtectData" else base64.b85decode(data)[::-1])
    distech.save(EDITION, {"username": "admin", "password": "Segreta1"})
    assert distech.path(EDITION).read_bytes().startswith(b"dpapi:")
    assert not distech.legacy_plain(EDITION)
    assert distech.load(EDITION)["password"] == "Segreta1"


# ---------------------------------------------------------------- view-model
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    return f.make_app(tmp_path_factory, "test_distech_vecchio")


def nuovo_backend():
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    lines = []
    backend.bacnet._log_fn = lambda message, level="info": lines.append((level, message))
    return backend, backend.bacnet, lines


def test_avviso_senza_contenuto_nel_log_e_annulla_conserva(app):
    scrivi(PLAIN)
    backend, b, lines = nuovo_backend()
    assert f.until(lambda: b.distechLegacy)
    b.dismissDistechLegacy()
    assert not b.distechLegacy
    assert distech.path(EDITION).read_bytes() == PLAIN
    testo = " ".join(m for _, m in lines)
    assert SEGRETO not in testo and "tecnico" not in testo and base64.b64encode(SEGRETO.encode()).decode() not in testo
    assert any("forma leggibile" in m for _, m in lines)


def test_conferma_toglie_solo_quel_file(app):
    scrivi(PLAIN)
    altro = distech.path(EDITION).with_name("altro.dat")
    altro.write_bytes(b"dpapi:AAAA")
    backend, b, lines = nuovo_backend()
    assert f.until(lambda: b.distechLegacy)
    risultati = []
    b.distechLegacyRemoved.connect(lambda ok, t: risultati.append((ok, t)))
    b.removeDistechLegacy()
    assert f.until(lambda: risultati)
    assert risultati[0][0] is True
    assert not distech.path(EDITION).exists()
    assert altro.read_bytes() == b"dpapi:AAAA"
    assert not b.distechLegacy


@pytest.mark.parametrize("contenuto", [b"dpapi:AAAA", b"sconosciuto"])
def test_dpapi_e_sconosciuto_non_danno_avviso(app, contenuto):
    scrivi(contenuto)
    backend, b, lines = nuovo_backend()
    f.spin(0.5)
    assert not b.distechLegacy
    assert distech.path(EDITION).read_bytes() == contenuto


def test_errore_di_permesso_nel_view_model(app, monkeypatch):
    scrivi(PLAIN)
    backend, b, lines = nuovo_backend()
    assert f.until(lambda: b.distechLegacy)
    from pathlib import Path
    monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    risultati = []
    b.distechLegacyRemoved.connect(lambda ok, t: risultati.append((ok, t)))
    b.removeDistechLegacy()
    assert f.until(lambda: risultati)
    assert risultati[0][0] is False and "permessi" in risultati[0][1]
    assert SEGRETO not in risultati[0][1]
    assert distech.path(EDITION).read_bytes() == PLAIN


# ---------------------------------------------------------------- finestra vera
def test_finestra_avviso_annulla_poi_conferma(app, tmp_path, monkeypatch):
    scrivi(PLAIN)
    ctx = f.open_window(tmp_path, monkeypatch)
    try:
        f.go(ctx, ctx.win.property("bacnetOffset"))
        assert f.until(lambda: f.visible(ctx, "distechLegacyText"))
        testo = f.named(ctx, "distechLegacyText").property("text")
        assert "forma leggibile" in testo and SEGRETO not in testo
        f.spin(0.3)
        f.shot(ctx, tmp_path / "avviso.png")
        os.makedirs("/tmp/distech-vecchio", exist_ok=True)
        f.shot(ctx, "/tmp/distech-vecchio/avviso.png")
        f.click(ctx, f.named(ctx, "distechLegacyKeep"))
        assert f.until(lambda: not f.visible(ctx, "distechLegacyText"))
        assert distech.path(EDITION).read_bytes() == PLAIN
        assert not ctx.backend.bacnet.distechLegacy
        assert f.own_errors(ctx) == []
    finally:
        f.close_window(ctx)


def test_finestra_conferma_toglie(app, tmp_path, monkeypatch):
    scrivi(PLAIN)
    ctx = f.open_window(tmp_path, monkeypatch)
    try:
        f.go(ctx, ctx.win.property("bacnetOffset"))
        assert f.until(lambda: f.visible(ctx, "distechLegacyText"))
        f.click(ctx, f.named(ctx, "distechLegacyRemove"))
        assert f.until(lambda: not distech.path(EDITION).exists())
        assert f.until(lambda: not f.visible(ctx, "distechLegacyText"))
        assert f.own_errors(ctx) == []
    finally:
        f.close_window(ctx)
