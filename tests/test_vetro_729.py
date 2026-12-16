"""7.29: vetro (Liquid Glass) con la trasparenza di Windows, pillola che scivola (Tap Pill Glide)
nei controlli a segmenti e nei filtri, ricerca nel log (Search Expand)."""
import sys
import types

from PySide6.QtCore import QPointF, Qt

from tests import finestra
from tests.test_backend_e2e import app  # noqa: F401


def test_filtro_del_log_per_testo():
    from frontend.models import LevelFilter, ListModel
    source = ListModel(["time", "level", "message", "source"])
    source.replace([
        {"time": "10:00:00", "level": "info", "message": "Connesso a 192.0.2.5:502", "source": "modbus"},
        {"time": "10:00:01", "level": "error", "message": "Timeout dallo slave 3", "source": "modbus"},
        {"time": "10:00:02", "level": "warning", "message": "TIMEOUT di (device,7)", "source": "bacnet"},
    ])
    proxy = LevelFilter(source)
    proxy.text = "  timeout "
    assert proxy.text == "timeout" and proxy.count == 2
    proxy.level = "error"
    assert proxy.count == 1
    proxy.level = ""
    proxy.source = "bacnet"
    assert proxy.count == 1
    proxy.source = ""
    proxy.text = ""
    assert proxy.count == 3


def test_vetro_piatto_con_la_trasparenza_spenta(monkeypatch):
    from frontend import theme
    assert theme._windows_transparency_off() is False or sys.platform == "win32"

    class Key:
        def __init__(self, value):
            self.value = value

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    for stored, expected in ((0, True), (1, False)):
        fake = types.SimpleNamespace(HKEY_CURRENT_USER=1, OpenKey=lambda root, path, v=stored: Key(v),
                                     QueryValueEx=lambda key, name: (key.value, 4))
        monkeypatch.setitem(sys.modules, "winreg", fake)
        monkeypatch.setattr(sys, "platform", "win32")
        # senza windll (Linux) il contrasto elevato non si legge: conta solo la trasparenza
        assert theme._windows_transparency_off() is expected

    def missing(*args):
        raise FileNotFoundError

    monkeypatch.setitem(sys.modules, "winreg", types.SimpleNamespace(HKEY_CURRENT_USER=1, OpenKey=missing))
    assert theme._windows_transparency_off() is False   # Windows senza la voce: vetro acceso


def _pill_on(pill, item):
    origin = QPointF(0, 0)
    return (abs(pill.mapToScene(origin).x() - item.mapToScene(origin).x()) < 1
            and abs(pill.width() - item.width()) < 1)


def test_pillola_che_scivola_e_ricerca_nel_log(app, tmp_path, monkeypatch):
    ctx = finestra.open_window(tmp_path, monkeypatch, 1180, 600)
    try:
        finestra.go(ctx, 1)
        seg = finestra.named(ctx, "modeSeg")
        pill = next(n for n in finestra.items(ctx, lambda n: n.objectName() == "segmentedPill")
                    if n.parentItem().parentItem() == seg)
        labels = {t.property("text"): t.parentItem() for t in finestra.items(
            ctx, lambda n: n.inherits("QQuickText") and n.property("text") in ("TCP", "RTU"))
            if t.parentItem().parentItem().parentItem().parentItem() == seg}
        assert finestra.until(lambda: _pill_on(pill, labels[seg.property("current")]))
        other = "RTU" if seg.property("current") == "TCP" else "TCP"
        finestra.click(ctx, labels[other])
        assert seg.property("current") == other
        assert finestra.until(lambda: _pill_on(pill, labels[other]))

        log = finestra.named(ctx, "logPanel")
        log.setProperty("expanded", True)
        chips = finestra.named(ctx, "logLevelFilter")
        chip_pill = next(n for n in finestra.items(ctx, lambda n: n.objectName() == "filterPill")
                         if n.parentItem() == chips)
        errors = next(t.parentItem() for t in finestra.texts(ctx, "Errori") if t.parentItem().parentItem().parentItem() == chips)
        finestra.click(ctx, errors)
        assert ctx.backend.logModel.level == "error"
        assert finestra.until(lambda: _pill_on(chip_pill, errors))
        ctx.backend.logModel.level = ""

        search = finestra.named(ctx, "logSearch")
        resting = search.width()
        ctx.backend.log("Prova di ricerca nel log 7.29")
        field = next(c for c in search.childItems() if c.inherits("QQuickTextField"))
        finestra.click(ctx, field)
        assert finestra.until(lambda: search.width() > resting)
        for ch in "ricerca nel":
            finestra.key(ctx, 0, text=ch)
        assert finestra.until(lambda: ctx.backend.logModel.text == "ricerca nel")
        assert ctx.backend.logModel.count >= 1
        finestra.key(ctx, Qt.Key_Escape)
        assert finestra.until(lambda: ctx.backend.logModel.text == "" and field.property("text") == "")
        assert not finestra.own_errors(ctx)
    finally:
        finestra.close_window(ctx)


def test_informazioni_aiuto_su_una_riga(app, tmp_path, monkeypatch):
    """7.29 (richiesta dell'utente): Manuale, Termini e licenze, Cartella log e Ko-fi su una riga,
    anche in inglese e alla finestra minima."""
    from PySide6.QtCore import QMetaObject, QObject
    ctx = finestra.open_window(tmp_path, monkeypatch, 1180, 600)
    ctx.backend.i18n.attach(ctx.engine)
    try:
        for lang, coffee in (("it", "Offrimi un caffè"), ("en", "Buy me a coffee")):
            ctx.backend.i18n.setLanguage(lang)
            about = ctx.win.findChild(QObject, "aboutDialog")
            QMetaObject.invokeMethod(about, "open")
            assert finestra.until(lambda: about.property("opened"))
            buttons = [ctx.win.findChild(QObject, n) for n in ("aboutManual", "aboutLegal", "aboutLogFolder", "aboutKoFi")]
            assert finestra.until(lambda: buttons[3].property("text") == coffee)
            assert all(b.property("visible") for b in buttons)
            assert finestra.until(lambda: len({b.y() for b in buttons}) == 1), [b.y() for b in buttons]
            QMetaObject.invokeMethod(about, "close")
            assert finestra.until(lambda: not about.property("visible"))
        assert not finestra.own_errors(ctx)
    finally:
        ctx.backend.i18n.setLanguage("it")
        finestra.close_window(ctx)


def test_oggetti_raggruppati_o_elenco_unico(app):
    """7.29 (richiesta dell'utente): in Esplora gli oggetti di un dispositivo si possono vedere
    raggruppati per tipo (come prima) o in un elenco unico; la scelta si salva."""
    from PySide6.QtCore import QSettings
    from frontend.bacnet_backend import BacnetBackend
    QSettings().clear()
    b = BacnetBackend()
    try:
        def obj(kind, short, n, name):
            return dict(type=kind, instance=n, key=f"{kind},{n}", name=name, short=f"{short} {n}", value="1",
                        units="", alarm=False, flags="", description="")

        b.devices.replace([dict(instance=7, name="AHU 7", address="192.0.2.7", vendor="V", modelName="X",
                                location="", state="ok")])
        b._object_cache[7] = [obj("binary-value", "BV", 1, "Pompa"), obj("analog-input", "AI", 2, "Mandata"),
                              obj("analog-input", "AI", 1, "Ripresa")]
        b._node_open["dev:7"] = True
        b._render_explorer()
        kinds = [r["kind"] for r in b.explorer.items]
        assert kinds.count("group") == 2
        b.setField("treeObjects", "flat")
        rows = [r for r in b.explorer.items if r["kind"] == "object"]
        assert not [r for r in b.explorer.items if r["kind"] == "group"]
        assert [r["key"] for r in rows] == ["analog-input,1", "analog-input,2", "binary-value,1"]
        assert all(r["depth"] == 2 for r in rows)
        b.setField("treeFilter", "pompa")
        assert [r["key"] for r in b.explorer.items if r["kind"] == "object"] == ["binary-value,1"]
        assert QSettings().value("bacnet/treeObjects") == "flat"
        b.setField("treeObjects", "nessuno")          # valore sconosciuto: rifiutato
        assert b.fields["treeObjects"] == "flat"
    finally:
        b.shutdown()
        QSettings().clear()
