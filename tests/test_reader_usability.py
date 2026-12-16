"""Regressioni del lettore: acquisizioni, preferenze e configurazioni salvate."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QGuiApplication

@pytest.fixture
def backend(tmp_path):
    from frontend.backend import Backend
    app = QGuiApplication.instance() or QGuiApplication([])
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path))
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    app.processEvents()


def reading(b, values):
    b.setReaderField('count', str(len(values)))
    spec = b._parse_reader_spec()
    b._reader_result(spec, values, 8)
    return spec


@pytest.mark.parametrize("slave,address,value,style", [
    ("x", "0", "1", "0-based"), ("256", "0", "1", "0-based"),
    ("1", "65536", "1", "0-based"), ("1", "0", "1", "1-based"),
    ("1", "30001", "1", "PLC"), ("1", "0", "65536", "0-based"),
    ("1", "0", "1.5", "0-based"), ("1", "0", "", "0-based"),
    ("1", "0", "1", "sconosciuta"),
])
def test_fc06_diretta_rifiuta_parametri_senza_richieste(backend, monkeypatch, slave, address, value, style):
    b = backend
    b._state = "connected"
    monkeypatch.setattr(b, "_thread", lambda *args: pytest.fail("Non deve partire una richiesta"))
    results = []
    b.directWriteFinished.connect(lambda ok, text: results.append((ok, text)))
    b.writeRegisterDirect(slave, address, value, style)
    assert len(results) == 1 and not results[0][0] and results[0][1]
    assert not b.directWriteBusy


def test_fc06_diretta_non_connesso_o_letture_attive(backend, monkeypatch):
    b = backend
    monkeypatch.setattr(b, "_thread", lambda *args: pytest.fail("Non deve partire una richiesta"))
    results = []
    b.directWriteFinished.connect(lambda ok, text: results.append((ok, text)))
    b.writeRegisterDirect("1", "0", "1", "0-based")
    b._state = "connected"
    b._reader_running = True
    b.writeRegisterDirect("1", "0", "1", "0-based")
    b._reader_running = False
    b._monitor_running = True
    b.writeRegisterDirect("1", "0", "1", "0-based")
    assert len(results) == 3 and all(not ok for ok, _ in results)
    b._monitor_running = False


def test_fc06_diretta_non_duplica_e_conserva_la_tabella(backend, monkeypatch):
    b = backend
    reading(b, [10, 20])
    before = (b.registers.items.copy(), b.lastReadAt, b._last_spec.copy())
    b._state = "connected"
    jobs, writes = [], []
    monkeypatch.setattr(b, "_thread", lambda job: jobs.append(job))
    monkeypatch.setattr(b.engine, "write_register", lambda *args: writes.append(args))
    monkeypatch.setattr(b, "readOnce", lambda: pytest.fail("Nessuna rilettura"))
    b.writeRegisterDirect("7", "6", "-1", "0-based")
    assert b.directWriteBusy
    b.writeRegisterDirect("7", "6", "2", "0-based")
    assert len(jobs) == 1
    jobs[0]()
    QGuiApplication.processEvents()
    assert writes == [(7, 6, 65535)] and not b.directWriteBusy
    assert (b.registers.items, b.lastReadAt, b._last_spec) == before


def test_pause_ignores_queued_results_and_writes(backend):
    b = backend
    spec = reading(b, [10, 20])
    at = b.lastReadAt
    b._reader_running = True
    generation = b._reader_generation
    b.pauseReader()
    b._reader_result(spec, [30, 40], 9, generation)
    b._reader_failed_now(spec, 'late failure', generation)
    assert b.readerPaused and not b.readerRunning
    assert b.registers.get(0)['decimal'] == '10' and b.lastReadAt == at
    assert not b.readerFailure
    results = []
    b.writeFinished.connect(lambda ok, msg: results.append(ok))
    b.writeValue(0, '100', 'UINT16')
    assert results == [False]
    b._reader_paused = False  # dopo la ripresa: le vecchie risposte restano obsolete
    b._reader_result(spec, [50, 60], 9, generation)
    assert b.registers.get(0)['decimal'] == '10'


def test_recent_configs_are_deduplicated_restored_without_reading(backend):
    b = backend
    reading(b, [1, 2])
    reading(b, [3, 4])
    assert len(b.readerRecent) == 1
    b.setReaderField('addrStyle', 'PLC')
    reading(b, [5, 6, 7])
    assert len(b.readerRecent) == 2
    b.restoreReaderRecent(1)
    assert b.readerFields['addrStyle'] == '0-based'
    assert b.readerFields['address'] == '0' and b.readerFields['count'] == '2'
    assert not b.readerRunning


def test_columns_and_panel_width_are_persisted(backend):
    b = backend
    b.setReaderColumn('binary', False)
    b.setReaderColumn('mapLabel', True)
    b.setReaderPaneWidth(380)
    from frontend.backend import Backend
    other = Backend()
    try:
        assert 'binary' not in other.readerColumns
        assert 'mapLabel' in other.readerColumns
        assert other.readerPaneWidth == 380
    finally:
        other.shutdown()


def test_map_labels_and_dirty_state_follow_save_load_remove(backend, tmp_path):
    b = backend
    reading(b, [1, 2])
    assert not b.decodeDirty
    b.setDecodeField('address', '0')
    b.setDecodeField('type', 'UINT32')
    b.setDecodeField('label', 'Energia')
    b.setDecodeField('unit', 'kWh')
    b.addDecodeEntry()
    assert b.decodeDirty
    assert [r['mapLabel'] for r in b.registers.items] == ['Energia · kWh'] * 2
    url = QUrl.fromLocalFile(str(tmp_path / 'profile.json'))
    b.saveDecodeProfile(url)
    assert not b.decodeDirty
    b.removeDecodeEntry(0)
    assert b.decodeDirty and not b.registers.get(0)['mapLabel']
    b.loadDecodeProfile(url)
    assert not b.decodeDirty and b.registers.get(1)['mapLabel'] == 'Energia · kWh'
    b.setDecodeField('address', '4')
    b.addDecodeEntry()
    b.saveDecodeProfile(QUrl.fromLocalFile(str(tmp_path / 'missing' / 'profile.json')))
    assert b.decodeDirty


def test_monitor_dirty_ignores_samples_and_failed_save(backend, tmp_path):
    b = backend
    assert not b.monitorDirty
    b.addMonitorRow()
    assert b.monitorDirty
    url = QUrl.fromLocalFile(str(tmp_path / 'monitor.json'))
    b.saveMonitorConfig(url)
    assert not b.monitorDirty
    b._monitor_rows.update(0, {'valueText': '42', 'state': 'ok'})
    assert not b.monitorDirty
    b.setMonitorField('interval', '800')
    assert b.monitorDirty
    b.saveMonitorConfig(QUrl.fromLocalFile(str(tmp_path / 'missing' / 'monitor.json')))
    assert b.monitorDirty
    b.saveMonitorConfig(url)
    import json
    assert json.loads((tmp_path / 'monitor.json').read_text())['interval'] == 800
    b.loadMonitorConfig(url)
    assert not b.monitorDirty


def qml_object(backend, source):
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from frontend.theme import Theme
    engine = QQmlEngine()
    theme = Theme()
    engine.rootContext().setContextProperty('backend', backend)
    engine.rootContext().setContextProperty('theme', theme)
    component = QQmlComponent(engine)
    component.setData(source.encode(), QUrl.fromLocalFile(str(__import__('pathlib').Path(__file__).resolve().parents[1] / 'frontend/qml/test.qml')))
    root = component.create()
    assert root is not None, [e.toString() for e in component.errors()]
    QObject.setParent(root, engine)
    return engine, theme, root


def test_table_preferences_are_separate_restore_and_keep_identity(backend):
    from PySide6.QtCore import QObject, QMetaObject
    source = '''import QtQuick
import QtQuick.Controls.Basic
DataTable {
    width: 600; height: 300
    settingsKey: "test/one"
    model: backend.monitorRows
    columns: [{title: "ID", role: "key", width: 100}, {title: "Value", role: "valueText", flex: 1}]
}'''
    engine, theme, root = qml_object(backend, source)
    action = root.findChild(QObject, 'tableColumn_test/one_valueText')
    assert action is not None and QMetaObject.invokeMethod(action, 'trigger')
    assert backend.setting('tables/test/one/hiddenColumns') == '["valueText"]'
    identity = root.findChild(QObject, 'tableColumn_test/one_key')
    assert not identity.property('enabled')
    assert root.setProperty('settingsKey', 'test/two')
    assert root.findChild(QObject, 'tableColumn_test/two_valueText').property('checked')
    assert root.setProperty('settingsKey', 'test/one')
    assert not root.findChild(QObject, 'tableColumn_test/one_valueText').property('checked')
    assert QMetaObject.invokeMethod(root, 'resetColumns')
    assert backend.setting('tables/test/one/hiddenColumns') == '[]'
    root.deleteLater()


def test_monitor_error_details_clear_after_recovery(backend):
    backend.addMonitorRow()
    item = backend.monitorRows.get(0)
    key = item['key']
    backend._apply_monitor_error(key, 'timeout', 'Device did not reply')
    assert backend.monitorRows.get(0)['errorDetail'] == 'Device did not reply'
    backend._apply_monitor_sample(key, [10], backend._monitor_conf[key])
    assert backend.monitorRows.get(0)['state'] == 'ok'
    assert backend.monitorRows.get(0)['errorDetail'] == ''


def test_panel_width_restores_per_view(backend):
    backend.setSetting('panels/test', '380')
    source = '''import QtQuick
import QtQuick.Controls.Basic
PaneSplit {
    id: split
    settingsKey: "test"; defaultWidth: 320
    width: 1000; height: 400
    Rectangle { SplitView.fillWidth: true; SplitView.minimumWidth: 320 }
    Rectangle { objectName: "rightPane"; SplitView.preferredWidth: split.savedWidth; SplitView.minimumWidth: 240 }
}'''
    engine, theme, root = qml_object(backend, source)
    assert root.property('savedWidth') == 380
    root.deleteLater()


def test_panel_drag_remembers_width(backend):
    from PySide6.QtCore import QPoint, QObject, Qt
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    source = '''import QtQuick
import QtQuick.Controls.Basic
Window {
    visible: true; width: 1000; height: 400
    PaneSplit {
        id: split; anchors.fill: parent
        settingsKey: "drag"; defaultWidth: 300
        Rectangle { SplitView.fillWidth: true; SplitView.minimumWidth: 320 }
        Rectangle { objectName: "rightPane"; SplitView.preferredWidth: split.savedWidth; SplitView.minimumWidth: 240 }
    }
}'''
    engine, theme, win = qml_object(backend, source)
    assert isinstance(win, QQuickWindow)
    QTest.qWait(30)
    pane = win.findChild(QObject, 'rightPane')
    x = int(pane.property('x')) - 8
    QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, QPoint(x, 200))
    QTest.mouseMove(win, QPoint(x - 80, 200))
    QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, QPoint(x - 80, 200))
    QTest.qWait(20)
    assert float(backend.setting('panels/drag')) > 300
    win.close()
    win.deleteLater()
