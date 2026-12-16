"""Generate the guide screenshots from an isolated Demo session. See docs/README.md."""
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import finestra as ui
from test_backend_e2e import demo_read
from test_valori_non_finiti import fields


def save(ctx, name):
    suffix = "-en" if os.getenv("SCANNER_LANG") == "en" else ""
    target = Path("docs/img") / f"{name}{suffix}.png"
    ui.spin(0.55)
    if not ctx.win.grabWindow().save(str(target)):
        raise OSError(target)


def monitor_example(ctx):
    """Feed fixed samples without starting a polling thread."""
    model = ctx.backend
    ui.go(ctx, 3)
    for index in range(3):
        fields(model, address=str(index), high="100")
        model.addMonitorRow()
    model._monitor_running = True
    model.monitorChanged.emit()
    try:
        for index, value in enumerate((99, 101, 102)):
            row = model.monitorRows.get(index)["key"]
            model._apply_monitor_sample(row, [value], model._monitor_conf[row])
        assert model.monitorAlertCount == 2
        save(ctx, "monitor")
    finally:
        model.stopMonitor()


def capture(ctx):
    ui.go(ctx, 2)
    demo_read(ctx.backend, "0-based", "0")
    save(ctx, "modbus")
    bacnet = ctx.backend.bacnet
    bacnet.setField("demo", "true")
    bacnet.setField("whoWait", "0.5")
    bacnet.start()
    assert ui.until(lambda: bacnet.running and bacnet.demo)
    bacnet.discover()
    assert ui.until(lambda: not bacnet.discovering and bacnet.devices.count > 0)
    ui.go(ctx, ctx.win.property("pageBacnetExplore"))
    bacnet.selectNode("obj:1001:trend-log,1")
    assert ui.until(lambda: len(bacnet.trendSeries) == 1)
    ctx.theme.dark = False
    save(ctx, "bacnet")
    ctx.theme.dark = True
    ui.go(ctx, 0)
    save(ctx, "panoramica")
    monitor_example(ctx)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, pytest.MonkeyPatch.context() as patches:
        factory = SimpleNamespace(mktemp=lambda name: tempfile.mkdtemp(dir=folder))
        app = ui.make_app(factory, "Manual")
        window = ui.open_window(Path(folder), patches, 1440, 940)
        try:
            capture(window)
        finally:
            ui.close_window(window)
