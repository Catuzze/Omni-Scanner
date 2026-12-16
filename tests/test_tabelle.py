"""Tabelle (7.10): ordinamento con un clic sull'intestazione, menu col tasto destro
sull'intestazione (ordinamento e colonne, al posto del pulsante "Colonne"), colonne che
riempiono la larghezza quando se ne tolgono, righe di separazione.

Il modello ordinato (frontend/models.py, SortedRows) si prova da solo, anche con i segnali
che riceve la vista; DataTable.qml in una finestra offscreen con theme e backend veri.
"""
import os
import random
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from frontend.models import ListModel, SortedRows, sort_key  # noqa: E402

QML = Path(__file__).resolve().parents[1] / "frontend" / "qml"


# ------------------------------------------------------------------ chiavi
def ordered(values, descending=False):
    return sorted(values, key=sort_key, reverse=descending)


def test_numeri_per_valore_anche_con_unita_e_in_esadecimale():
    assert ordered(["100", "23.5", "-4", "9", "0x1F", "21,5 °C", 7, 2.5]) == \
        ["-4", 2.5, 7, "9", "21,5 °C", "23.5", "0x1F", "100"]


def test_testo_in_ordine_naturale_senza_maiuscole():
    assert ordered(["AI 10", "ai 2", "AV 1", "BI 3"]) == ["ai 2", "AI 10", "AV 1", "BI 3"]
    assert ordered(["192.168.1.10", "192.168.1.9", "10.0.0.2"]) == ["10.0.0.2", "192.168.1.9", "192.168.1.10"]
    assert ordered(["12:30:05", "9:05:00", "12:04:59"]) == ["9:05:00", "12:04:59", "12:30:05"]


def test_vuoti_prima_poi_numeri_poi_testo():
    assert ordered(["errore", "", None, "5", "ON"]) == ["", None, "5", "errore", "ON"]
    assert ordered(["errore", "", "5"], descending=True) == ["errore", "5", ""]


# ------------------------------------------------------------------ modello ordinato
@pytest.fixture(scope="module")
def qt_app():
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.instance() or QGuiApplication([])


def value_role(model, name):
    return next(k for k, v in model.roleNames().items() if bytes(v).decode() == name)


def test_ordina_e_segue_il_modello_che_cambia(qt_app):
    """Righe aggiunte, tolte e cambiate a caso: la vista, tenuta solo con i segnali del
    modello ordinato (come fa ListView), e' sempre nell'ordine giusto."""
    rnd = random.Random(7)
    source = ListModel(["id", "value"])
    proxy = SortedRows()
    proxy.source = source
    proxy.role = "value"
    rid, rval = value_role(source, "id"), value_role(source, "value")

    def row(r):
        return proxy.data(proxy.index(r, 0), rid), proxy.data(proxy.index(r, 0), rval)

    mirror, counts = [], {"reset": 0, "move": 0}

    def on_reset():
        counts["reset"] += 1
        mirror[:] = [row(r) for r in range(proxy.rowCount())]

    def on_moved(_, a, b, __, dest):
        counts["move"] += 1
        block = mirror[a:b + 1]
        del mirror[a:b + 1]
        dest -= (b - a + 1) if dest > a else 0
        mirror[dest:dest] = block

    proxy.modelReset.connect(on_reset)
    proxy.rowsInserted.connect(lambda _, a, b: mirror.__setitem__(slice(a, a), [row(r) for r in range(a, b + 1)]))
    proxy.rowsRemoved.connect(lambda _, a, b: mirror.__delitem__(slice(a, b + 1)))
    proxy.rowsMoved.connect(on_moved)
    proxy.dataChanged.connect(lambda tl, br, roles=(): [mirror.__setitem__(r, row(r)) for r in range(tl.row(), br.row() + 1)])

    def value():
        return rnd.choice([rnd.randint(-50, 50), f"{rnd.uniform(-5, 5):.2f}", "", f"AI {rnd.randint(1, 20)}"])

    next_id = 0
    for step in range(1500):
        op = rnd.random()
        if op < 0.25:
            source.append({"id": next_id, "value": value()})
            next_id += 1
        elif op < 0.35:
            source.insert(rnd.randint(0, len(source.items)), {"id": next_id, "value": value()})
            next_id += 1
        elif op < 0.45 and source.items:
            source.remove(rnd.randrange(len(source.items)))
        elif op < 0.47 and len(source.items) > 5:
            source.trim_front(len(source.items) - 3)
        elif op < 0.8 and source.items:
            source.update(rnd.randrange(len(source.items)), {"value": value()})
        elif op < 0.95 and source.items:
            items = [dict(i) for i in source.items]
            items[rnd.randrange(len(items))]["value"] = value()
            source.replace(items)
        else:
            proxy.descending = not proxy.descending
        want = [i["id"] for i in sorted(source.items, key=lambda i: sort_key(i["value"]), reverse=proxy.descending)]
        assert [m[0] for m in mirror] == want, step
        assert mirror == [row(r) for r in range(proxy.rowCount())], step
        assert [source.items[proxy.sourceRow(r)]["id"] for r in range(proxy.rowCount())] == want
    # i valori che cambiano spostano righe, non rifanno la vista (che tornerebbe in cima)
    assert counts["move"] > 100
    assert counts["reset"] < 120


def test_un_valore_che_cambia_sposta_una_riga_sola(qt_app):
    source = ListModel(["id", "value"])
    source.replace([{"id": i, "value": i * 10} for i in range(50)])
    proxy = SortedRows()
    proxy.source = source
    proxy.role = "value"
    proxy.descending = True
    events = []
    proxy.modelReset.connect(lambda: events.append("reset"))
    proxy.rowsMoved.connect(lambda *a: events.append(("move", a[1], a[4])))
    items = [dict(i) for i in source.items]
    items[3]["value"] = 1000                           # la riga 3 sale in cima
    source.replace(items)
    assert events == [("move", 46, 0)]
    assert proxy.sourceRow(0) == 3 and proxy.viewRow(3) == 0


# ------------------------------------------------------------------ DataTable.qml
def spin(ms=50):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + ms / 1000
    QCoreApplication.processEvents()
    while time.monotonic() < end:
        time.sleep(0.005)
        QCoreApplication.processEvents()


@pytest.fixture
def ui(qt_app, tmp_path):
    from types import SimpleNamespace
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings
    from PySide6.QtQml import QQmlEngine
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path))
    from frontend.backend import Backend
    from frontend.theme import Theme
    QSettings().clear()
    ctx = SimpleNamespace(backend=Backend(), theme=Theme(), engine=QQmlEngine(), objects=[])
    ctx.engine.rootContext().setContextProperty("backend", ctx.backend)
    ctx.engine.rootContext().setContextProperty("theme", ctx.theme)
    ctx.rows = ListModel(["name", "value", "unit"])
    ctx.rows.replace([{"name": f"Punto {i}", "value": v, "unit": "°C"}
                      for i, v in enumerate(["21.5", "-3", "105", "7", "", "40"])])
    ctx.engine.rootContext().setContextProperty("rows", ctx.rows)
    yield ctx
    for obj in ctx.objects:
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.backend.shutdown()
    spin()


def window(ui, table):
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtQuick import QQuickItem, QQuickWindow  # noqa: F401  (i tipi per PySide)
    component = QQmlComponent(ui.engine)
    component.setData(("import QtQuick\nWindow { visible: true; width: 700; height: 400\n" + table + "\n}").encode(),
                      QUrl.fromLocalFile(str(QML / "test.qml")))
    win = component.create()
    assert win is not None, [e.toString() for e in component.errors()]
    QObject.setParent(win, ui.engine)          # altrimenti la raccolta di JavaScript la cancella
    ui.objects.append(win)
    ui.components = getattr(ui, "components", []) + [component]
    spin(100)
    assert isinstance(win, QQuickWindow)
    return win, win.findChild(QQuickItem, "table")


TABLE = '''DataTable {
    objectName: "table"; anchors.fill: parent; settingsKey: "test/tabella"; model: rows
    property var got: []
    onActivated: function(row) { got = got.concat([row]) }
    columns: [{title: "NOME", role: "name", width: 120}, {title: "VALORE", role: "value", width: 100, align: "right"},
              {title: "UNITÀ", role: "unit", width: 60}]
}'''


def js(value):
    """Le liste di JavaScript (var in QML) arrivano come QJSValue."""
    return list(value.toVariant() if hasattr(value, "toVariant") else value)


def items_named(root, prefix):
    out = []
    stack = list(root.childItems())
    while stack:
        item = stack.pop()
        if item.objectName().startswith(prefix):
            out.append(item)
        stack.extend(c for c in item.childItems() if hasattr(c, "childItems"))
    return out


def click(win, item, button=None, double=False):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    at = QPoint(int(p.x()), int(p.y()))
    if double:
        QTest.mouseDClick(win, Qt.LeftButton, Qt.NoModifier, at)
    else:
        QTest.mouseClick(win, button or Qt.LeftButton, Qt.NoModifier, at)
    spin()


def list_view(table):
    stack = list(table.childItems())
    while stack:
        item = stack.pop(0)
        if item.metaObject().className() == "QQuickListView":
            return item
        stack.extend(c for c in item.childItems() if hasattr(c, "childItems"))
    raise AssertionError("ListView non trovata")


def view_rows(table):
    """Le righe del modello nell'ordine che si vede (le righe della ListView, dall'alto)."""
    view = list_view(table)
    rows = [i for i in view.childItems()[0].childItems()
            if i.property("sourceRow") is not None and i.property("visible")]
    return [int(i.property("sourceRow")) for i in sorted(rows, key=lambda i: i.property("y"))]


def test_clic_sull_intestazione_ordina_crescente_decrescente_e_torna(ui):
    win, table = window(ui, TABLE)
    head = items_named(win.contentItem(), "tableHead_value")[0]

    def values():
        return [ui.rows.items[r]["value"] for r in view_rows(table)]

    assert values() == ["21.5", "-3", "105", "7", "", "40"]
    click(win, head)
    assert table.property("sortRole") == "value" and not table.property("sortDescending")
    assert values() == ["", "-3", "7", "21.5", "40", "105"]
    click(win, head)
    assert table.property("sortDescending")
    assert values() == ["105", "40", "21.5", "7", "-3", ""]
    click(win, head)
    assert table.property("sortRole") == ""
    assert values() == ["21.5", "-3", "105", "7", "", "40"]


def test_righe_date_fuori_sono_quelle_del_modello(ui):
    """Con la tabella ordinata currentRow, activated e contextRequested danno la riga
    del modello: le pagine continuano a usare model.get(row)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win, table = window(ui, TABLE)
    table.setProperty("sortDescending", True)
    table.setProperty("sortRole", "value")
    spin(100)
    assert view_rows(table)[:2] == [2, 5]                        # "105", "40"
    first = [i for i in list_view(table).childItems()[0].childItems()
             if i.property("sourceRow") == 2 and i.property("visible")][0]
    click(win, first, double=True)
    assert table.property("currentRow") == 2
    assert js(table.property("got")) == [2]
    QTest.keyClick(win, Qt.Key_Down)                             # la riga sotto nella vista: "40"
    spin()
    assert table.property("currentRow") == 5


def test_menu_dell_intestazione_ordina_e_toglie_colonne(ui):
    from PySide6.QtCore import QMetaObject, QObject, Qt
    win, table = window(ui, TABLE)
    assert not items_named(win.contentItem(), "tableColumns_")   # niente piu' pulsante "Colonne"
    click(win, items_named(win.contentItem(), "tableHead_value")[0], Qt.RightButton)
    menu = table.findChild(QObject, "tableHeaderMenu_test/tabella")
    assert menu.property("visible") and menu.property("role") == "value"
    descending = table.findChild(QObject, "tableSortDescending_test/tabella")
    assert QMetaObject.invokeMethod(descending, "trigger")
    assert table.property("sortRole") == "value" and table.property("sortDescending")
    assert QMetaObject.invokeMethod(table.findChild(QObject, "tableSortNone_test/tabella"), "trigger")
    assert table.property("sortRole") == ""
    # la colonna tolta sparisce e le altre si allargano fino a riempire la tabella
    before = js(table.property("widths"))
    assert QMetaObject.invokeMethod(table.findChild(QObject, "tableColumn_test/tabella_unit"), "trigger")
    assert ui.backend.setting("tables/test/tabella/hiddenColumns") == '["unit"]'
    widths = js(table.property("widths"))
    assert len(widths) == 2 and abs(sum(widths) + 24 - table.width()) < 3
    assert widths[0] > before[0] and widths[1] > before[1]
    assert QMetaObject.invokeMethod(table.findChild(QObject, "tableColumnsReset_test/tabella"), "trigger")
    assert len(js(table.property("widths"))) == 3


def test_ordinata_per_una_colonna_tolta_torna_all_ordine_del_modello(ui):
    win, table = window(ui, TABLE)
    table.setProperty("sortRole", "unit")
    assert table.property("sorted")
    table.setProperty("hiddenColumns", ["unit"])
    spin()
    assert table.property("sortRole") == ""


def test_lettura_registri_sceglie_le_colonne_dall_intestazione(ui):
    """Le colonne della Lettura registri restano del backend (anche per la copia e il CSV):
    il menu dell'intestazione le cambia li'."""
    from PySide6.QtCore import QMetaObject, QObject
    ui.engine.rootContext().setContextProperty("rows", ui.backend.registers)
    win, table = window(ui, '''DataTable {
        objectName: "table"; anchors.fill: parent; model: rows
        columnChoices: [{title: "HEX", role: "hex"}, {title: "BINARIO", role: "binary"}]
        shownChoices: backend.readerColumns
        onColumnChoiceToggled: function(role, visible) { backend.setReaderColumn(role, visible) }
        columns: [{title: "INDIRIZZO", role: "address", width: 100}, {title: "HEX", role: "hex", width: 90}]
    }''')
    action = table.findChild(QObject, "tableColumn__binary")
    assert action.property("checked")
    assert QMetaObject.invokeMethod(action, "trigger")
    assert "binary" not in ui.backend.readerColumns
    assert not table.findChild(QObject, "tableColumn__binary").property("checked")
    assert not table.findChild(QObject, "tableColumn__address").property("enabled")
    assert QMetaObject.invokeMethod(table, "resetColumns")
    assert "binary" in ui.backend.readerColumns
