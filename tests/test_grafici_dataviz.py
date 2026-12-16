"""7.14.2: i grafici rivisti con le regole di leggibilita' dei grafici (skill dataviz).

- chartscale.js: le righe della griglia su numeri tondi (21 · 21,5 · 22, prima 20,63 · 21,5 ·
  22,37) e gli orari sotto i grafici BACnet su orari tondi dell'ora locale (prima sei etichette a
  intervalli uguali: in 2 s di registro "14:32:41" due volte);
- LiveChart (Monitor Modbus): passando col mouse il valore e l'ora del campione; in allarme la
  scritta "sopra max" / "sotto min" accanto al valore, non solo il rosso;
- BacnetTrendPage: la scheda Andamento e' alta almeno quanto il grafico (in Esplora restava a
  240 px: grafico tagliato e orari nascosti, con lo scorrimento dentro la scheda).
"""
import os
import time
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QML = Path(__file__).resolve().parents[1] / "frontend" / "qml"


def wait_for(condition, timeout=10.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_grafici_dataviz")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture(scope="module")
def js(app):
    """frontend/qml/chartscale.js eseguito con QJSEngine (una QQuickView propria nella suite si blocca)."""
    from PySide6.QtQml import QJSEngine
    engine = QJSEngine()
    engine.evaluate((QML / "chartscale.js").read_text(encoding="utf-8").replace(".pragma library", ""))
    glob = engine.globalObject()

    def call(name, *args):
        return glob.property(name).call(list(args)).toVariant()
    call.engine = engine
    return call


# ------------------------------------------------------------------ righe della griglia
@pytest.mark.parametrize("lo, hi, margin, ticks, values, texts", [
    (20.8, 22.2, 0.1, 4, [21, 21.5, 22], ["21.0", "21.5", "22.0"]),       # registro di temperatura
    (20.8, 22.2, 0.12, 2, [21, 22], ["21", "22"]),                          # Monitor, compatto
    (48, 49, 0.12, 2, [48, 49], ["48", "49"]),                              # umidita' intera
    (21.6, 21.6, 0.1, 4, [21, 22], ["21", "22"]),                           # valore fermo
    (2190, 2195, 0.12, 2, [2190, 2195], ["2190", "2195"]),                  # giri pompa
    (-5, 5, 0.1, 4, [-5, 0, 5], ["-5", "0", "5"]),
    (231.8779, 231.8781, 0.1, 4, [231.8779, 231.878, 231.8781], ["231.8779", "231.8780", "231.8781"]),
    (1e6, 3e6, 0.1, 4, [1e6, 2e6, 3e6], ["1.0e+6", "2.0e+6", "3.0e+6"]),   # numeri enormi: esponente
])
def test_righe_della_griglia_su_numeri_tondi(js, lo, hi, margin, ticks, values, texts):
    scale = js("range", lo, hi, False, margin, ticks)
    assert scale["values"] == pytest.approx(values)
    assert scale["lo"] < lo and scale["hi"] > hi                           # i valori non toccano i bordi
    assert scale["lo"] <= min(values) and max(values) <= scale["hi"]       # le righe dentro il grafico
    text = js.engine.globalObject().property("text")
    shown = js.engine.globalObject().property("range").call([lo, hi, False, margin, ticks])
    assert [text.call([v, shown]).toString() for v in scale["values"]] == texts


def test_sempre_almeno_due_righe(js):
    for lo, hi in ((0, 1), (0.5, 0.5), (10, 10.001), (0, 2193), (-1e-4, 1e-4), (99, 101)):
        for ticks in (2, 4):
            assert len(js("range", lo, hi, False, 0.1, ticks)["values"]) >= 2, (lo, hi, ticks)


# ------------------------------------------------------------------ orari sotto i grafici
def local(*args):
    return time.mktime(datetime(*args).timetuple())


@pytest.mark.parametrize("span, count, step, texts", [
    (40, 4, 10, ["10:03:20", "10:03:30", "10:03:40", "10:03:50"]),
    (600, 5, 120, ["10:04", "10:06", "10:08", "10:10", "10:12"]),
    (3600, 5, 900, ["10:15", "10:30", "10:45", "11:00"]),
    (8 * 3600, 6, 7200, ["12:00", "14:00", "16:00", "18:00"]),
    (3 * 86400, 6, 43200, ["12:00", "06/10", "12:00", "07/10", "12:00", "08/10"]),   # a mezzanotte la data
])
def test_orari_tondi_dell_ora_locale(js, span, count, step, texts):
    t0 = local(2026, 10, 5, 10, 3, 17)
    ticks = js("timeTicks", t0, t0 + span, count)
    assert ticks["step"] == step
    timetext = js.engine.globalObject().property("timeText")
    assert [timetext.call([t, step]).toString() for t in ticks["values"]] == texts
    assert all(t0 <= t <= t0 + span for t in ticks["values"])


def test_registro_di_pochi_secondi_senza_etichette_doppie(js):
    """Il caso del Monitor COV: 2 s di valori davano 14:32:41, 14:32:41, 14:32:42, 14:32:42..."""
    t0 = local(2026, 10, 5, 14, 32, 41)
    ticks = js("timeTicks", t0 + 0.3, t0 + 2.4, 6)
    timetext = js.engine.globalObject().property("timeText")
    texts = [timetext.call([t, ticks["step"]]).toString() for t in ticks["values"]]
    assert texts == ["14:32:42"] or len(set(texts)) == len(texts), texts
    assert js("timeTicks", t0, t0, 4)["values"] == []                       # un campione solo: niente righe


# ------------------------------------------------------------------ grafico del Monitor
def live_chart(backend, props):
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from frontend.theme import Theme
    engine, theme = QQmlEngine(), Theme()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("theme", theme)
    component = QQmlComponent(engine)
    body = "\n".join(f"    {k}: {v}" for k, v in props.items())
    component.setData(f"import QtQuick\nLiveChart {{\n    width: 420; height: 148\n{body}\n}}\n".encode(),
                      QUrl.fromLocalFile(str(QML / "test_livechart.qml")))
    root = component.create()
    assert root is not None, [e.toString() for e in component.errors()]
    QObject.setParent(root, engine)
    return engine, theme, root


def child(root, name):
    from PySide6.QtCore import QObject
    return root.findChild(QObject, name)


@pytest.fixture
def monitor(app):
    from PySide6.QtCore import QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    backend.setMonitorField("label", "Temperatura")
    backend.setMonitorField("unit", "°C")
    backend.setMonitorField("scale", "0.1")
    backend.setMonitorField("high", "22.2")
    backend.addMonitorRow()
    key = backend.monitorRows.get(0)["key"]
    yield backend, key
    backend.shutdown()


def test_valore_e_ora_sotto_il_mouse(monitor):
    from PySide6.QtCore import QMetaObject, Q_ARG
    backend, key = monitor
    for raw in (210, 215, 220):                                            # 21.0, 21.5, 22.0 (scala 0.1)
        backend._apply_monitor_sample(key, [raw], backend._monitor_conf[key])
    engine, theme, chart = live_chart(backend, {"rowKey": f'"{key}"', "unit": '"°C"', "high": 22.2})
    try:
        assert chart.property("pointCount") == 3                           # lo storico, con le ore
        times = backend.monitorTimes(key)
        assert len(times) == 3 and all(len(t) == 8 and t[2] == t[5] == ":" for t in times)
        chart.setProperty("x0", 40.0)
        chart.setProperty("x1", 400.0)
        tip = child(chart, "chartTip")
        assert not tip.property("visible")
        chart.setProperty("mouseX", 222.0)                                 # a meta': il campione in mezzo
        assert chart.property("hover") == 1 and tip.property("visible")
        assert child(chart, "chartTipValue").property("text") == "21.5 °C"
        chart.setProperty("mouseX", 400.0)
        assert child(chart, "chartTipValue").property("text") == "22 °C"
        QMetaObject.invokeMethod(chart, "push", Q_ARG("QVariant", 21.7))   # un campione nuovo
        assert chart.property("hover") == 3                                # col mouse fermo a destra
        assert child(chart, "chartTipValue").property("text") == "21.7 °C"
        chart.setProperty("mouseX", -1.0)
        assert chart.property("hover") == -1 and not tip.property("visible")
    finally:
        chart.deleteLater()


def test_con_la_serie_piena_l_etichetta_segue_i_campioni(monitor):
    from PySide6.QtCore import QMetaObject, Q_ARG
    backend, key = monitor
    engine, theme, chart = live_chart(backend, {"rowKey": f'"{key}"', "maxPoints": 3})
    try:
        for v in (1, 2, 3, 4, 5):
            QMetaObject.invokeMethod(chart, "push", Q_ARG("QVariant", float(v)))
        assert chart.property("pointCount") == 3 and chart.property("lastValue") == 5
        chart.setProperty("x0", 0.0)
        chart.setProperty("x1", 100.0)
        chart.setProperty("mouseX", 0.0)
        assert child(chart, "chartTipValue").property("text") == "3"
        QMetaObject.invokeMethod(chart, "push", Q_ARG("QVariant", 6.0))    # pointCount resta 3
        assert child(chart, "chartTipValue").property("text") == "4"
        assert chart.property("lastValue") == 6
    finally:
        chart.deleteLater()


def test_in_allarme_lo_dice_anche_a_parole(monitor):
    from PySide6.QtCore import QMetaObject, Q_ARG
    backend, key = monitor
    engine, theme, chart = live_chart(backend, {"rowKey": f'"{key}"', "low": 20.8, "high": 22.2,
                                                "rowState": '"ok"'})
    try:
        badge = child(chart, "chartAlarm")
        QMetaObject.invokeMethod(chart, "push", Q_ARG("QVariant", 21.0))
        assert chart.property("alarmText") == "" and not badge.property("visible")
        QMetaObject.invokeMethod(chart, "push", Q_ARG("QVariant", 22.6))
        chart.setProperty("rowState", "alarm")
        assert chart.property("alarmText") == "sopra max" and badge.property("visible")
        QMetaObject.invokeMethod(chart, "push", Q_ARG("QVariant", 20.1))
        assert chart.property("alarmText") == "sotto min"
        chart.setProperty("rowState", "ok")
        assert not badge.property("visible")
    finally:
        chart.deleteLater()


def test_bobina_sotto_il_mouse_on_off(monitor):
    from PySide6.QtCore import QMetaObject, Q_ARG
    backend, key = monitor
    engine, theme, chart = live_chart(backend, {"rowKey": f'"{key}"', "stepped": "true"})
    try:
        for v in (0.0, 1.0, 1.0, 0.0):
            QMetaObject.invokeMethod(chart, "push", Q_ARG("QVariant", v))
        chart.setProperty("x0", 0.0)
        chart.setProperty("x1", 300.0)
        chart.setProperty("mouseX", 99.0)                                  # prima del secondo campione
        assert chart.property("hover") == 0                                # a gradino: vale quello prima
        assert child(chart, "chartTipValue").property("text") == "OFF"
        chart.setProperty("mouseX", 101.0)
        assert child(chart, "chartTipValue").property("text") == "ON"
    finally:
        chart.deleteLater()


# ------------------------------------------------------------------ scheda Andamento in Esplora
def test_andamento_in_esplora_non_taglia_il_grafico(app):
    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QSettings, QUrl, Q_ARG
    from PySide6.QtQml import QQmlApplicationEngine
    from frontend.backend import Backend
    from frontend.theme import Theme
    QSettings().clear()
    theme, backend, engine = Theme(), Backend(), QQmlApplicationEngine()
    theme.intro = False
    for name, obj in (("theme", theme), ("backend", backend), ("bacnet", backend.bacnet)):
        engine.rootContext().setContextProperty(name, obj)
    try:
        engine.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
        win = engine.rootObjects()[0]
        win.setProperty("width", 1440)
        win.setProperty("height", 900)
        b = backend.bacnet
        b.setField("demo", "true")
        b.setField("whoWait", "0.5")
        b.start()
        assert wait_for(lambda: b.running)
        b.discover()
        assert wait_for(lambda: not b.discovering and b.devices.count > 0, timeout=15)
        QMetaObject.invokeMethod(win, "go", Q_ARG("QVariant", win.property("pageBacnetExplore")))
        b.selectNode("obj:1001:trend-log,1")
        assert wait_for(lambda: len(b.trendSeries) == 1, timeout=15)
        assert wait_for(lambda: win.findChild(QObject, "trendCharts") is not None)
        charts = win.findChild(QObject, "trendCharts")
        assert wait_for(lambda: charts.property("height") > 0 and charts.property("contentHeight") > 0)
        # il grafico (con gli orari sotto) sta tutto nella scheda: niente scorrimento dentro
        assert wait_for(lambda: charts.property("contentHeight") <= charts.property("height") + 0.5), \
            (charts.property("contentHeight"), charts.property("height"))
        assert charts.property("height") >= 220
    finally:
        for obj in [*engine.rootObjects(), engine]:
            obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        backend.shutdown()
        QCoreApplication.processEvents()
