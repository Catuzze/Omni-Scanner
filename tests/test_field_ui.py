"""7.29, controlli della vista e della cronologia senza connessioni di rete."""
import json

from PySide6.QtCore import QMetaObject, QObject, QPointF, QSettings, Qt
from PySide6.QtQml import QQmlProperty

from tests import finestra
from tests.test_backend_e2e import app  # noqa: F401


def test_local_device_view(app):
    from frontend.bacnet_backend import BacnetBackend
    QSettings().clear()
    b = BacnetBackend()
    try:
        def device(n, location, state="ok"):
            return dict(instance=n, name=f"AHU {n}", address=f"192.0.2.{n}", vendor="V",
                        modelName="X", location=location, state=state)

        b.devices.replace([device(10, "Hall"), device(2, "Hall"), device(1, "", "error")])
        b._object_cache[2] = []
        b.setField("treeGroup", "location")
        b.setField("treeSort", "address")
        b.selectNode("net:location:Hall")
        assert [d["instance"] for d in b.networkDevices.items] == [2, 10]
        b.setField("treeSort", "name")
        b.setField("treeOrder", "desc")
        assert [d["instance"] for d in b.networkDevices.items] == [10, 2]
        b.setField("treeFilter", "hall")
        b.setField("treeStatus", "loaded")
        assert [d["instance"] for d in b.networkDevices.items] == [2]
        assert [row["id"] for row in b.explorer.items] == ["net:location:Hall", "dev:2"]
        b.setField("treeStatus", "unread")
        assert [d["instance"] for d in b.networkDevices.items] == [10]
        b.setField("treeStatus", "errors")
        assert not b.explorer.count and not b.networkDevices.count
        b.setField("treeGroup", "all")
        b.setField("treeFilter", "")
        assert [row["id"] for row in b.explorer.items] == ["net:all", "dev:1"]
        assert not QSettings().contains("bacnet/treeStatus")
        assert QSettings().value("bacnet/treeSort") == "name"
    finally:
        b.shutdown()
        QSettings().clear()


def test_tcp_recents_and_tree_controls(app, tmp_path, monkeypatch):
    from frontend.backend import Backend
    from PySide6.QtCore import Slot

    class LocalBackend(Backend):
        @Slot("QVariantMap")
        def toggleConnection(self, config):
            requests.append(config["host"])

    requests = []
    QSettings().clear()
    long_name = "controller-" * 8 + "example.test"
    QSettings().setValue("conn/recentHosts", json.dumps([long_name, "192.0.2.1"]))
    ctx = finestra.open_window(tmp_path, monkeypatch, 1180, 600, clear=False, backend=LocalBackend())
    try:
        finestra.go(ctx, 1)
        host = finestra.named(ctx, "tcpHost")
        assert host.property("editable")
        QMetaObject.invokeMethod(host, "openPopup")
        combo = next(c for c in host.childItems() if c.inherits("QQuickComboBox"))
        assert finestra.until(lambda: QQmlProperty.read(combo, "popup.opened"))
        assert finestra.until(lambda: finestra.texts(ctx, long_name))
        choice = finestra.texts(ctx, long_name)[0]
        assert finestra.until(lambda: choice.width() >= choice.property("contentWidth") - 1)
        finestra.click(ctx, choice)
        assert host.property("editText") == long_name and not requests
        host.setProperty("editText", "192.0.2.3")
        finestra.click(ctx, host)
        finestra.key(ctx, Qt.Key_Return)
        assert requests == ["192.0.2.3"]
        assert json.loads(ctx.backend.setting("conn/recentHosts"))[:2] == ["192.0.2.3", "192.168.1.10"]
        finestra.go(ctx, ctx.win.property("pageBacnetExplore"))
        search = finestra.named(ctx, "treeSearch")
        assert finestra.until(lambda: search.width() == search.property("restingWidth") > 100)
        before = search.width()
        finestra.click(ctx, search)
        assert finestra.until(lambda: search.width() == search.property("expandedWidth") > before)
        finestra.key(ctx, Qt.Key_Escape)
        assert finestra.until(lambda: search.width() == before)
        finestra.click(ctx, finestra.named(ctx, "treeViewOptions"))
        assert finestra.until(lambda: any(p.property("opened") for p in ctx.win.findChildren(QObject, "optionsPanel")))
        for name in ("treeGroup", "treeOrder", "treeSort", "treeStatus"):
            control = finestra.named(ctx, name)
            combo = next(c for c in control.childItems() if c.inherits("QQuickComboBox"))
            QMetaObject.invokeMethod(control, "openPopup")
            assert finestra.until(lambda: QQmlProperty.read(combo, "popup.opened"))
            x, y, w, h = [QQmlProperty.read(combo, "popup." + k) for k in ("x", "y", "width", "height")]
            p = combo.mapToScene(QPointF(x, y))
            assert 0 <= p.x() <= ctx.win.width() - w + 1 and 0 <= p.y() <= ctx.win.height() - h + 1
            QQmlProperty.write(combo, "popup.visible", False)
        assert not finestra.own_errors(ctx)
    finally:
        finestra.close_window(ctx)


def test_protocol_switch_sizes_and_selection(app, tmp_path, monkeypatch):
    ctx = finestra.open_window(tmp_path, monkeypatch, 1180, 600)
    try:
        sidebar = finestra.named(ctx, "sidebar")
        track = finestra.named(ctx, "sectionSwitch")
        origin = QPointF(0, 0)
        for width, expected in ((1180, 224), (1280, 249), (1440, 268)):
            ctx.win.setWidth(width)
            assert finestra.until(lambda: sidebar.width() == expected)
            assert track.height() == 52
            for key in ("modbus", "bacnet", "network"):
                item = finestra.named(ctx, "section_" + key)
                finestra.click(ctx, item)
                pill = finestra.named(ctx, "sectionPill")
                assert finestra.until(lambda: (ctx.win.property("section") == key and
                                              abs(pill.mapToScene(origin).x() - item.mapToScene(origin).x()) < 1))
                assert abs(item.width() - pill.width()) < 1
                label = next(c for c in item.childItems() if c.inherits("QQuickText"))
                assert label.width() <= item.width() - 6
        assert not finestra.own_errors(ctx)
    finally:
        finestra.close_window(ctx)
