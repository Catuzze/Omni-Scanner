import os
import re
from pathlib import Path

import pytest

from core import edizione

ROOT = Path(__file__).resolve().parent.parent
EDITIONS = [edizione.load(ident) for ident in edizione.available()]
IMAGES = ("app.ico", "logo.png", "wizard.bmp", "wizard@2x.bmp", "wizard-small.bmp", "wizard-small@2x.bmp")
COLOR = re.compile(r"#(?:[0-9a-f]{6}|[0-9a-f]{8})")


@pytest.mark.parametrize("edition", EDITIONS, ids=lambda e: e.id)
def test_voci_complete(edition):
    for value in (edition.name, edition.exe, edition.publisher, edition.signature, edition.organization,
                  edition.data_dir, edition.format, edition.demo_brand):
        assert value.strip()
    assert re.fullmatch(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}", edition.app_id)
    assert re.fullmatch(r"[A-Za-z0-9]+", edition.exe)          # nome di file senza spazi
    assert edition.releases_repo == "" or re.fullmatch(r"[\w.-]+/[\w.-]+", edition.releases_repo)


@pytest.mark.parametrize("edition", EDITIONS, ids=lambda e: e.id)
def test_prodotto_in_ascii_per_inno_setup(edition):
    """installer.iss legge [prodotto] con ReadIni, che non conosce l'UTF-8."""
    text = edition.path("edizione.ini").read_text(encoding="utf-8")
    product = text.split("[prodotto]", 1)[1].split("\n[", 1)[0]
    assert product.isascii()


def test_installer_iss_trova_le_voci():
    keys = re.findall(r'ReadIni\(EdizioneIni, "prodotto", "(\w+)"', (ROOT / "installer.iss").read_text(encoding="utf-8"))
    assert {"nome", "editore", "exe", "app_id", "cartella_dati"} <= set(keys)
    for edition in EDITIONS:
        text = edition.path("edizione.ini").read_text(encoding="utf-8")
        for key in keys:
            assert re.search(rf"^{key} = \S", text, re.MULTILINE), f"{edition.id}: manca {key}"


def test_stessi_colori_in_tutte_le_edizioni():
    """Una voce che manca in un'edizione lascerebbe il QML senza colore."""
    reference = set(EDITIONS[0].dark)
    for edition in EDITIONS:
        assert set(edition.dark) == reference and set(edition.light) == reference, edition.id
        for value in list(edition.dark.values()) + list(edition.light.values()):
            assert COLOR.fullmatch(value), f"{edition.id}: colore non valido {value!r}"


@pytest.mark.parametrize("edition", EDITIONS, ids=lambda e: e.id)
def test_immagini_del_marchio(edition):
    for name in IMAGES:
        assert edition.path(name).is_file(), f"{edition.id}: manca {name} (tools/make_icon.py {edition.id})"


def test_tema_espone_il_marchio_al_qml():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QUrl
    from frontend.theme import DARK, LIGHT, Theme
    theme = Theme()
    info = theme.edition
    assert info["name"] == edizione.NAME and info["publisher"] == edizione.PUBLISHER
    assert info["author"] == edizione.CURRENT.author
    assert Path(QUrl(info["logo"]).toLocalFile()).is_file()
    assert DARK == edizione.CURRENT.dark and LIGHT == edizione.CURRENT.light


def test_autore_ed_editore():
    """7.15.1: l'autore (copyright di exe e installer, "Sviluppato da") e' lo stesso in tutte le
    edizioni; l'editore e' chi distribuisce quell'edizione e puo' essere un altro."""
    authors = {edition.author for edition in EDITIONS}
    assert len(authors) == 1 and all(a.strip() for a in authors)
    assert 'StringStruct("LegalCopyright", f"Copyright \\u00a9 {EDITION.author}")' in (ROOT / "Scanner.spec").read_text(encoding="utf-8")
    assert "AppCopyright=Copyright (C) {#AppAuthor}" in (ROOT / "installer.iss").read_text(encoding="utf-8")


def test_sviluppato_da_in_informazioni():
    """La riga "Sviluppato da": l'autore, piu' "per <editore>" quando a distribuire e' un altro."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QJSEngine
    QGuiApplication.instance() or QGuiApplication([])     # QJSEngine vuole l'applicazione
    expr = re.search(r'v: (theme\.edition\.author === theme\.edition\.publisher[^}]*?)\s*\},',
                     (ROOT / "frontend" / "qml" / "AboutDialog.qml").read_text(encoding="utf-8"), re.S).group(1)
    js = QJSEngine()
    js.globalObject().setProperty("qsTr", js.evaluate("(function(s) { return s })"))
    # .arg() lo aggiunge QML alle stringhe: qui come in Qt, sostituisce il %N piu' basso
    js.evaluate("String.prototype.arg = function(v) { var s = String(this);"
                " var low = Math.min.apply(null, s.match(/%\\d+/g).map(function(x) { return +x.slice(1) }));"
                " return s.split('%' + low).join(String(v)) }")
    for edition in EDITIONS:
        js.globalObject().setProperty("theme", js.toScriptValue({"edition": {
            "author": edition.author, "publisher": edition.publisher}}))
        text = js.evaluate(expr).toString()
        expected = edition.author if edition.author == edition.publisher else f"{edition.author} per {edition.publisher}"
        assert text == expected, (edition.id, text)
