"""7.22, segnalazione dell'utente (schermata di Esplora su un impianto vero): nell'albero un'unita'
lunga ("kilojoules-per-kilogram-dry-air") prendeva tutta la larghezza che voleva, il nome
dell'oggetto restava "B0..." e un'unita' ancora piu' lunga finiva sopra il nome. Ora l'unita' ha un
tetto (un quinto della riga) con i puntini, e il nome resta leggibile.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402

from tests.test_backend_e2e import app, wait_for  # noqa: E402,F401

LABEL = "B08'Ahu203'Rm01'Sen'HxExHuAbs"
UNITS = "kilojoules-per-kilogram-dry-air-per-degree-kelvin"


@pytest.fixture
def ui(app, tmp_path, monkeypatch):
    from tests.finestra import close_window, open_window
    ctx = open_window(tmp_path, monkeypatch)
    b = ctx.backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    b.discover()
    assert wait_for(lambda: not b.discovering and b.explorer.count > 0, 15)
    yield ctx
    close_window(ctx)


def left(node):
    return node.mapToScene(QPointF(0, 0)).x()


def right(node):
    return node.mapToScene(QPointF(node.width(), 0)).x()


@pytest.mark.parametrize("width", [1440, 1180])
def test_unita_lunga_non_copre_il_nome(ui, width):
    from tests.finestra import go, texts, until
    b = ui.backend.bacnet
    ui.win.setProperty("width", width)
    go(ui, ui.win.property("pageBacnetExplore"))
    b.selectNode("dev:1001")
    key = "obj:1001:analog-input,1"
    assert wait_for(lambda: any(r["id"] == key for r in b.explorer.items) and not b.objectsLoading, 15)
    row = [r["id"] for r in b.explorer.items].index(key)
    b.explorer.update(row, {"label": LABEL, "units": UNITS, "value": "43.53"})
    found = {}

    def shown():
        found["units"] = [t for t in texts(ui, UNITS)]
        found["label"] = [t for t in texts(ui, LABEL)]
        found["value"] = [t for t in texts(ui, "43.53")]
        return all(found.values())
    assert until(shown), found
    units, label, value = found["units"][0], found["label"][0], found["value"][0]
    row_width = units.parentItem().parentItem().width()  # la voce dell'albero

    def laid_out():
        # si aspetta l'impaginazione, non un tempo fisso (sul runner Windows arriva tardi)
        return (units.width() <= row_width * 0.2 + 1 and right(label) <= left(value) + 0.5
                and right(value) <= left(units) + 0.5)
    until(laid_out)
    assert units.width() <= row_width * 0.2 + 1          # l'unita' ha un tetto (prima 258 px su 297)
    assert units.property("truncated")                    # con i puntini (intera nel suggerimento)
    assert right(label) <= left(value) + 0.5 and right(value) <= left(units) + 0.5   # niente sovrapposizioni
    assert label.width() >= max(60, row_width * 0.2)      # il nome si legge ancora (a 1180 l'albero e' stretto)
