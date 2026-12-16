"""7.21: revisione grafica dell'interfaccia, le parti che si provano sulla finestra vera.

- Barra laterale: Comandi, Informazioni, Tema e Lingua su una riga di icone (prima cinque righe
  da 34 px in fondo); a 1180x600 l'elenco delle pagine Modbus ne mostra di piu'.
- Pagine che scorrono: la barra di scorrimento si vede sempre e ha la sua corsia, non copre il
  bordo delle schede.
- Lettura registri: Leggi e' l'azione principale, Lettura continua secondaria.
- Server simulato: TCP e RTU in una pillola sola.
- Errore di collegamento: testo intero su due righe, non tagliato su una.
- Panoramica: una misura per riga (Lettura continua e Monitor separati, BBMD come le altre).
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_backend_e2e import app  # noqa: E402,F401


@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    yield ctx
    close_window(ctx)


def test_barra_laterale_strumenti_su_una_riga(ui):
    from PySide6.QtCore import QPointF
    from tests.finestra import go, named, until
    go(ui, 1)
    ui.win.setProperty("width", 1180)
    ui.win.setProperty("height", 600)
    names = ("sidebar_palette", "sidebar_about", "sidebar_theme", "languageSwitch")
    assert until(lambda: len({round(named(ui, n).mapToScene(QPointF(0, 0)).y()) for n in names}) == 1)
    # Personalizza resta una riga con il nome, sopra
    custom = named(ui, "sidebar_customize")
    assert custom.mapToScene(QPointF(0, 0)).y() < named(ui, "sidebar_palette").mapToScene(QPointF(0, 0)).y()
    # a 600 px restano in vista almeno sei voci dell'elenco delle pagine (prima tre o quattro)
    nav = named(ui, "navList")
    assert until(lambda: nav.height() >= 6 * 36)


def test_barra_laterale_strumenti_funzionano(ui):
    from tests.finestra import click, named, until
    dark = ui.theme.dark
    click(ui, named(ui, "sidebar_theme"))
    assert until(lambda: ui.theme.dark != dark)
    click(ui, named(ui, "sidebar_theme"))
    lang = ui.backend.i18n.lang
    try:
        click(ui, named(ui, "languageSwitch"))
        assert until(lambda: ui.backend.i18n.lang != lang)
    finally:
        ui.backend.i18n.setLanguage("it")


def test_pagina_che_scorre_ha_la_corsia_della_barra(ui):
    from PySide6.QtCore import QObject
    from tests.finestra import go, until
    go(ui, ui.win.property("pageSniffer"))       # Ascolto bus: minContentHeight 800
    ui.win.setProperty("height", 600)
    pages = [p for p in ui.win.findChildren(QObject) if p.metaObject().className().startswith("ScrollPage")]
    assert until(lambda: any(p.property("interactive") and p.property("visible") for p in pages))
    page = next(p for p in pages if p.property("interactive") and p.property("visible"))
    assert page.property("gutter") == 12
    ui.win.setProperty("height", 1000)
    assert until(lambda: not page.property("interactive"))
    assert page.property("gutter") == 0


def test_lettura_leggi_e_l_azione_principale(ui):
    from tests.finestra import go, named
    go(ui, 2)
    assert named(ui, "readerReadOnce").property("variant") == "primary"
    assert named(ui, "readerToggle").property("variant") == "secondary"


def test_server_una_pillola_per_tcp_e_rtu(ui):
    from tests.finestra import go, named
    go(ui, 4)
    pill = named(ui, "serverListenPill")
    assert pill.property("text") == "Server fermo"
    assert pill.property("tone") == "neutral"


def test_errore_di_collegamento_intero(ui):
    from tests.finestra import go, named, until
    go(ui, 1)
    ui.win.setProperty("width", 1180)
    b = ui.backend
    message = ("Connessione non riuscita: 192.168.1.50:502 non risponde. Controlla che il dispositivo sia "
               "acceso, che l'indirizzo e la porta siano giusti e che nessun firewall blocchi la porta 502.")
    b._connection_error = message
    b.connectionErrorChanged.emit()
    strip = named(ui, "modbusErrorBar")
    assert until(lambda: strip.height() > 34)        # su due righe, non tagliato su una
    assert strip.property("message") == message
    b._connection_error = ""
    b.connectionErrorChanged.emit()


def test_panoramica_una_misura_per_riga(ui):
    from tests.finestra import go, named, texts
    go(ui, 0)
    named(ui, "overviewModbus")
    assert texts(ui, "Lettura continua") and texts(ui, "Monitor")
    assert not texts(ui, "Lettura / Monitor")
    assert named(ui, "overviewBacnetSecondaryStatus").property("value") == "Non in uso"


@pytest.mark.parametrize("lang", ["it", "en"])
def test_schede_numeriche_intere_a_1180(ui, lang):
    """A 1180 px le quattro schede numeriche dell'Ascolto bus: nessun testo esce
    dal bordo (prima "Dispositivi che trasmettono" finiva tagliato dal bordo della scheda)."""
    from PySide6.QtCore import QPointF
    from tests.finestra import go, items, spin
    ui.backend.i18n.setLanguage(lang)
    try:
        ui.win.setProperty("width", 1180)
        ui.win.setProperty("height", 600)
        for page in ("pageSniffer",):
            go(ui, ui.win.property(page))
            spin(0.3)
            cards = [c for c in items(ui, lambda n: n.metaObject().className().startswith("MetricCard")) if c.isVisible()]
            assert len(cards) == 4, page
            for card in cards:
                right = card.mapToScene(QPointF(card.width(), 0)).x()
                for text in items(ui, lambda n: n.inherits("QQuickText") and n.isVisible()):
                    node = text.parentItem()
                    while node is not None and node is not card:
                        node = node.parentItem()
                    if node is card:
                        assert text.mapToScene(QPointF(text.width(), 0)).x() <= right - 8, text.property("text")
    finally:
        ui.backend.i18n.setLanguage("it")


def test_panoramica_bassa_mostra_che_scorre(ui):
    from tests.finestra import go, named, until
    go(ui, 0)
    overview = named(ui, "overviewPage")
    ui.win.setProperty("width", 1180)
    ui.win.setProperty("height", 600)
    assert until(lambda: overview.property("scrolls"))
    assert overview.property("gutter") == 12
    ui.win.setProperty("height", 1400)
    assert until(lambda: not overview.property("scrolls"))
    assert overview.property("gutter") == 0
