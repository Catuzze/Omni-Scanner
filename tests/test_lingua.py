"""La lingua dell'interfaccia (7.0): italiano e inglese, scelta dall'interruttore
IT/EN in fondo alla barra laterale (o dalla palette comandi).

- ogni testo da tradurre (tr, N_, plural, qsTr, valori fissi delle opzioni,
  nomi della Demo) ha la sua traduzione in core/lingua_en.py;
- le traduzioni hanno gli stessi segnaposto e gli stessi spazi in testa e in
  coda (i pezzi di frase si concatenano);
- le parole che il QML cerca nei messaggi del backend (campo in rosso) ci
  sono anche nei messaggi tradotti;
- cambiando lingua cambiano tr(), i qsTr del QML e i testi dei view-model, e
  la scelta resta nelle impostazioni.

Le impostazioni (QSettings) finiscono in una cartella temporanea.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import i18n  # noqa: E402
from core.lingua_en import EN, SAME  # noqa: E402
from tools import lingua  # noqa: E402


def _show(pairs, limit=40):
    return "\n".join(f"  {a!r} -> {b!r}" for a, b in list(pairs)[:limit])


# ------------------------------------------------------------------ dizionario
def test_ogni_testo_ha_la_traduzione():
    missing = lingua.missing()
    listed = sorted(missing.items(), key=lambda kv: kv[1][0])
    assert not missing, (f"{len(missing)} testi senza traduzione in core/lingua_en.py "
                         f"(python tools/lingua.py mancanti):\n" + _show((w[0], t) for t, w in listed))


def test_nessuna_voce_avanzata():
    unused = lingua.unused()
    assert not unused, "voci del dizionario che nessun testo usa piu':\n" + "\n".join(map(repr, unused[:40]))


def test_stessi_segnaposto():
    bad = [(it, en) for it, en in EN.items() if lingua.placeholders(it) != lingua.placeholders(en)]
    assert not bad, "segnaposto diversi:\n" + _show(bad)


def test_stessi_spazi_in_testa_e_in_coda():
    def edges(text):
        return text[:1] == " ", text[-1:] == " ", text.count("\n") > 0
    bad = [(it, en) for it, en in EN.items() if edges(it) != edges(en)]
    assert not bad, "spazi o a capo diversi:\n" + _show(bad)


def test_nessuna_traduzione_vuota_ne_uguale():
    assert all(en.strip() for it, en in EN.items() if it.strip())
    assert not set(EN) & SAME


def test_le_parole_cercate_dal_qml_restano_nei_messaggi():
    """msg.indexOf(qsTr("Non riuscito")) === 0 e simili: la parola tradotta
    deve stare nel messaggio tradotto, altrimenti in inglese il campo non si
    colora piu'."""
    python = lingua.python_texts()
    keywords = lingua.qml_keywords()
    assert ("Non riuscito", "prefix") in keywords          # l'estrazione funziona
    bad = []
    for word, mode in keywords:
        word_en = i18n.translate(word, "en")
        for text in python:
            text_en = i18n.translate(text, "en")
            if mode == "prefix" and text.startswith(word) and not text_en.startswith(word_en):
                bad.append((f"{word} -> {word_en}", text_en))
            if mode == "contains" and word in text and word_en not in text_en:
                bad.append((f"{word} -> {word_en}", text_en))
    assert not bad, "parole chiave perse nella traduzione:\n" + _show(bad)


def test_i_prefissi_del_log_dell_app_restano():
    from frontend.backend import APP_LOG_PREFIXES
    bad = []
    for prefix in APP_LOG_PREFIXES:
        prefix_en = i18n.translate(prefix, "en")
        for text in lingua.python_texts():
            if text.startswith(prefix) and not i18n.translate(text, "en").startswith(prefix_en):
                bad.append((prefix, i18n.translate(text, "en")))
    assert not bad, _show(bad)


# ------------------------------------------------------------------ tr() e dati
@pytest.fixture
def inglese():
    i18n.set_language("en")
    yield
    i18n.set_language("it")


def test_tr_segue_la_lingua(inglese):
    from core import bacnet, bacnet_data
    assert i18n.tr("Pronto") == "Ready"
    assert i18n.tr("un testo che non c'e'") == "un testo che non c'e'"
    assert i18n.plural(3, "dispositivo", "dispositivi") == "3 devices"
    assert bacnet.format_value(True) == "yes"
    assert bacnet_data.date_text((255, 255, 255, 5)) == "every Friday"
    i18n.set_language("it")
    assert i18n.tr("Pronto") == "Pronto"
    assert bacnet_data.date_text((255, 255, 255, 5)) == "ogni venerdì"


def test_giorni_e_mesi_si_scrivono_in_tutte_e_due_le_lingue(inglese):
    from core import bacnet_data as bd
    italiano = bd.parse_weeknday("dicembre", "1", "venerdì")
    assert bd.parse_weeknday("December", "1", "Friday") == italiano
    assert bd.parse_weeknday("dicembre", "1", "ven") == italiano
    assert bd.parse_date("Fri 25/12/2026") == bd.parse_date("ven 25/12/2026") == bd.parse_date("25/12/2026")
    assert bd.weeknday_text(italiano).startswith("December")


def test_il_file_di_log_segue_la_lingua(inglese, tmp_path):
    """Nel file di log anche l'etichetta del livello: WARN ed ERROR in inglese,
    corte come AVVISO ed ERRORE, cosi' le colonne restano allineate."""
    from core.logfiles import DailyLog
    log = DailyLog(tmp_path)
    log.write("Monitor: slave 9 not replying", "warning")
    log.write("Read failed", "error")
    i18n.set_language("it")
    log.write("Lettura riuscita", "success")
    log.close()
    lines = log.current_path.read_text(encoding="utf-8").splitlines()
    assert lines[0][19:] == "  WARN    Monitor: slave 9 not replying"
    assert lines[1][19:] == "  ERROR   Read failed"
    assert lines[2][19:] == "  OK      Lettura riuscita"


def test_i_nomi_della_demo_si_traducono(inglese):
    from core.bacnet_sim import sim_text
    assert sim_text("Temperatura ambiente") != "Temperatura ambiente"
    assert sim_text("Luce zona 5").endswith(" 5") and sim_text("Luce zona 5") != "Luce zona 5"
    assert sim_text("CO2") == "CO2"


def test_i_messaggi_del_bbmd_e_degli_errori_seguono_la_lingua(inglese):
    from core import bacnet
    from core.modbus import _describe_error_response

    class Risposta:
        exception_code = 2

    assert "address" in _describe_error_response(Risposta()).lower()
    error = bacnet.BacnetError("error", i18n.tr(bacnet.ERROR_CODES["unknown-object"]), "unknown-object")
    assert error.message == i18n.translate("oggetto inesistente", "en")


# ------------------------------------------------------------------ app
@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_lingua")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def app_backend(qt_app, monkeypatch):
    from frontend.backend import Backend
    monkeypatch.delenv("SCANNER_LANG", raising=False)
    backend = Backend()
    yield backend
    backend.i18n.setLanguage("it")


def test_l_interruttore_cambia_lingua_a_tutta_l_app(app_backend):
    from PySide6.QtCore import QCoreApplication, QSettings, QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    engine = QQmlEngine()
    app_backend.i18n.attach(engine)
    component = QQmlComponent(engine)
    source = 'import QtQuick\nQtObject { property string t: qsTr("Esplora") + " · " + qsTr("Pronto") }'
    component.setData(source.encode("utf-8"), QUrl("prova.qml"))
    obj = component.create()
    assert obj is not None, component.errorString()
    assert obj.property("t") == "Esplora · Pronto"
    assert app_backend.i18n.lang == "it"
    app_backend._set_status("Pronto")                             # la barra di stato a riposo

    changed = []
    app_backend.i18n.changed.connect(lambda: changed.append(app_backend.i18n.lang))
    app_backend.i18n.toggle()
    assert changed == ["en"]
    assert app_backend.i18n.lang == "en"
    assert obj.property("t") == "Explore · Ready"                 # il QML si e' ritradotto
    assert app_backend.status == "Ready"                          # e i testi del view-model
    assert QCoreApplication.translate("Main", "Strumenti") == "Tools"
    assert QSettings().value("ui/lang") == "en"                   # la scelta resta

    app_backend.i18n.setLanguage("it")
    assert obj.property("t") == "Esplora · Pronto"
    assert app_backend.status == "Pronto"
    assert QSettings().value("ui/lang") == "it"
    # un testo senza traduzione (o in italiano) resta com'e': Qt non riceve stringhe vuote
    assert QCoreApplication.translate("Main", "testo qualsiasi %1") == "testo qualsiasi %1"


def _wait_for(condition, timeout=8.0):
    import time
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


def test_l_albero_bacnet_si_ritraduce(app_backend):
    """Con la rete della Demo: cambiando lingua l'albero di Esplora, gli
    indirizzi dei dispositivi dietro il router e i gruppi si rifanno, e i
    dispositivi restano sotto la loro rete."""
    from core.bacnet_sim import DEMO_ALL
    en = lambda text: i18n.translate(text, "en")  # noqa: E731
    b = app_backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    try:
        assert _wait_for(lambda: b.running)
        b.discover()
        assert _wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
        b.selectNode("dev:1001")
        assert _wait_for(lambda: any(r["id"] == "grp:1001:ai" for r in b.explorer.items) and not b.objectsLoading)
        tree = {r["id"]: r for r in b.explorer.items}
        assert tree["net:local"]["label"] == "Rete della Demo" and tree["net:2001"]["label"] == "Rete 2001"
        assert tree["grp:1001:ai"]["label"] == "Ingressi analogici"
        routed = next(d for d in b.devices.items if d["instance"] == 5001)
        assert routed["address"].startswith("rete 2001")

        app_backend.i18n.setLanguage("en")
        tree = {r["id"]: r for r in b.explorer.items}
        order = [r["id"] for r in b.explorer.items]
        assert tree["net:local"]["label"] == en("Rete della Demo") != "Rete della Demo"
        assert tree["net:2001"]["label"] == en("Rete {0}").format(2001)
        assert tree["net:2001"]["value"] == "2 " + en("dispositivi")
        assert tree["grp:1001:ai"]["label"] == en("Ingressi analogici") != "Ingressi analogici"
        assert order.index("dev:5001") > order.index("net:2001")      # sempre sotto la sua rete
        routed = next(d for d in b.devices.items if d["instance"] == 5001)
        assert routed["address"] == en("rete {0} · MAC {1}").format(2001, 5)
        assert b.discoveryPhase and not b.discoveryWarning
    finally:
        app_backend.shutdown()
