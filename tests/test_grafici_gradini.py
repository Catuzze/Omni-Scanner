"""7.13.2: i grafici dei punti a stati (binari, multistato) vanno a gradini.

Un binario passa da 0 a 1 di colpo: fra due campioni il valore resta quello di prima, e la linea
sale in verticale al cambio. Prima i grafici univano i campioni in obliquo (Monitor COV, Registri,
e nel Monitor Modbus le bobine e gli ingressi digitali).
- core/bacnet.is_discrete: quali oggetti sono a stati;
- BacnetBackend: `stepped` nelle serie dei registri e nelle righe del Monitor COV;
- frontend/qml/chartscale.js (TimeChart e LiveChart): con `stepped` la scala ha solo gli interi
  (un binario: 0 e 1).
"""
import os
from pathlib import Path

import pytest

QML = Path(__file__).resolve().parents[1] / "frontend" / "qml"


def test_quali_oggetti_sono_a_stati():
    from core import bacnet as bn
    for kind in ("binary-input,3", "binary-output,1", "binary-value,2", "multi-state-value,1", "BI 3", "MSV 1"):
        assert bn.is_discrete(kind), kind
    assert bn.is_discrete("binary-input")
    for kind in ("analog-input,1", "AV 2", "trend-log,1", "", "boh", None):
        assert not bn.is_discrete(kind), kind


@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_grafici_gradini")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def test_i_registri_di_un_binario_vanno_a_gradini(qt_app):
    from frontend.bacnet_backend import BacnetBackend
    b = BacnetBackend()
    try:
        def records(values):
            return [{"t": 1700000000 + 10 * i, "value": v, "time": f"t{i}", "text": str(v), "flags": "",
                     "kind": "value"} for i, v in enumerate(values)]
        for discrete, values in ((True, [0, 0, 1, 1, 0]), (False, [21.0, 21.5, 22.0])):
            info = {"multiple": False, "series": [{"label": "BI 1 present-value", "units": "", "name": "Pompa",
                                                   "discrete": discrete}]}
            data = {"records": records(values), "method": "ReadRange", "count": len(values)}
            b._trend_loaded(b._trend_generation, 1001, "trend-log,1", info, data, None, 0.1)
            assert [s["stepped"] for s in b.trendSeries] == [discrete]
    finally:
        b.shutdown()


def scale(lo, hi, stepped, margin=0.1, ticks=4):
    """frontend/qml/chartscale.js (la scala dei due grafici), eseguito con QJSEngine."""
    from PySide6.QtQml import QJSEngine
    engine = QJSEngine()
    code = (QML / "chartscale.js").read_text(encoding="utf-8").replace(".pragma library", "")
    engine.evaluate(code)
    result = engine.globalObject().property("range").call([lo, hi, stepped, margin, ticks]).toVariant()
    return result["lo"], result["hi"], result["values"]


def test_la_scala_dei_grafici_a_gradini(qt_app):
    lo, hi, values = scale(0, 1, True, 0.15)                  # binario: 0 e 1, un po' di margine
    assert (lo, hi, values) == (pytest.approx(-0.15), pytest.approx(1.15), [0, 1])
    assert scale(1, 1, True)[2] == [0, 1]                      # sempre acceso: comunque 0 e 1
    assert scale(1, 4, True)[2] == [1, 2, 3, 4]                # multistato: gli stati
    assert scale(2, 2, True)[2] == [1, 2, 3]                   # fisso su 2
    lo, hi, values = scale(0, 1, False)                        # valore continuo: come prima
    assert (lo, hi) == (pytest.approx(-0.1), pytest.approx(1.1))
    assert values == [0, 0.5, 1]                               # 7.14.2: righe su numeri tondi
    assert scale(0, 50, True)[2] == [0, 20, 40]                # tanti stati: righe intere a passo uguale
