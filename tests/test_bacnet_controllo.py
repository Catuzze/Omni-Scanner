"""Controllo dell'impianto e scritture da file (core/bacnet_checks.py e BACnet → Strumenti).

Il controllo contro i dispositivi simulati della Demo: un oggetto messo fuori servizio, uno in
guasto e un comando lasciato a priorita' 8 devono comparire; Rilascia libera la priorita'.
Le scritture da file si controllano tutte prima di scrivere.
"""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import bacnet as bn  # noqa: E402
from core import bacnet_checks as bc  # noqa: E402
from core.bacnet_sim import DEMO_ALL, SimulatedDevices  # noqa: E402

NETWORK = "test-controllo"


@pytest.fixture
def net():
    loop = bn.LoopThread("test-controllo")
    sim = SimulatedDevices(loop)
    sim.start_virtual(NETWORK)
    engine = bn.BacnetEngine()
    engine.start_virtual(NETWORK, loop_thread=loop, timeout_s=0.5)
    engine.who_is(wait_s=0.5)
    yield engine, sim, loop
    engine.stop()
    sim.stop()
    loop.stop()


def by(found, category):
    return [f for f in found if f["category"] == category]


def test_controllo_trova_fuori_servizio_guasti_e_priorita(net):
    engine, sim, _loop = net
    sim.set_object_fault(1001, "analog-input,1", "oos", True)
    sim.set_object_fault(1001, "analog-input,2", "fault", True)
    engine.write(1001, "analog-value,1", "present-value", "23.5", 8)
    oids = engine.object_list(1001)
    seen = []
    rows = bc.scan(engine, 1001, oids, lambda done, total: seen.append((done, total)))
    assert len(rows) == len(bc.checked(oids)) and seen and seen[-1][0] == seen[-1][1]
    found = bc.findings(1001, rows)
    assert [f["short"] for f in by(found, "oos")] == ["AI 1"]
    assert "AI 2" in [f["short"] for f in by(found, "reliability") + by(found, "fault")]
    prio = by(found, "priority")
    assert [(f["short"], f["priority"]) for f in prio] == [("AV 1", 8)]
    assert prio[0]["detail"].startswith("livello 8: 23.5")
    assert bc.summary(found)["priority"] == 1
    # rilasciata, al nuovo controllo non c'e' piu'
    engine.write(1001, "analog-value,1", "present-value", "null", 8)
    assert not by(bc.findings(1001, bc.scan(engine, 1001, oids)), "priority")


def test_controllo_tutto_a_posto_senza_oggetti():
    assert bc.findings(5, []) == [] and bc.summary([])["oos"] == 0


def test_esportazione_csv(tmp_path):
    rows = [{"device": 1001, "object": "analog-input,1", "short": "AI 1", "name": "T; mandata", "category": "oos",
             "problem": "Fuori servizio", "detail": "", "level": "warning", "priority": 0}]
    bc.export_csv(tmp_path / "c.csv", rows)
    lines = (tmp_path / "c.csv").read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("Dispositivo;Oggetto") and lines[1] == '1001;analog-input,1;"T; mandata";Fuori servizio;'


# ------------------------------------------------------------------ scritture da file
def test_file_di_scritture_buono():
    text = ("dispositivo;oggetto;proprietà;valore;priorità\n"
            "# commento\n"
            "1001;AV 1;present-value;21.5;8\n"
            "1001,binary-output,1,,null,8\n"
            "1002;MSV 1;;2\n"
            "1001;MSV 1;state-text[2];Estate\n")
    items, errors = bc.parse_writes(text)
    assert errors == []
    assert [(i["device"], i["object"], i["prop"], i["index"], i["value"], i["priority"]) for i in items] == [
        (1001, "analog-value,1", "present-value", None, "21.5", 8),
        (1001, "binary-output,1", "present-value", None, "null", 8),
        (1002, "multi-state-value,1", "present-value", None, "2", None),
        (1001, "multi-state-value,1", "state-text", 2, "Estate", None)]
    assert bc.write_label(items[0]) == "1001 · AV 1 · present-value = 21.5 @8"


def test_file_di_scritture_con_errori():
    items, errors = bc.parse_writes("abc;AV 1;;1\n1001;XX 9;;1\n1001;AV 1;;1;17\n1001;AV 1;;null\n1001;AV 1;;3\n")
    assert len(errors) == 4 and errors[0].startswith("riga 1:") and "priorità" in errors[2]
    assert "serve la priorità" in errors[3] and len(items) == 1


def test_file_di_scritture_colonne_in_piu():
    """Con la virgola come separatore 21,5 diventava 21 con priorita' 5, e l'8 spariva."""
    items, errors = bc.parse_writes("1001,AV 3,present-value,21,5,8\n")
    assert items == [] and "più di 5 colonne" in errors[0]
    items, errors = bc.parse_writes("1001;AV 3;present-value;21,5;8;;\n")          # colonne vuote di Excel
    assert errors == [] and (items[0]["value"], items[0]["priority"]) == ("21,5", 8)


# ------------------------------------------------------------------ interfaccia
def wait_for(condition, timeout=15.0):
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
    QCoreApplication.setApplicationName("test_bacnet_controllo")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def demo(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    b = backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    yield backend, b
    backend.shutdown()
    QCoreApplication.processEvents()


def test_interfaccia_controllo_filtro_e_rilascio(demo, tmp_path):
    from PySide6.QtCore import QUrl
    _backend, b = demo
    b._demo_sim.set_object_fault(1001, "analog-input,1", "oos", True)
    b.engine.write(1001, "analog-value,1", "present-value", "19", 8)
    b.runCheck("1001, 2001-2001")
    assert wait_for(lambda: not b.checkInfo["busy"] and b.checkInfo["at"])
    info = b.checkInfo
    assert info["devices"] == 2 and info["counts"]["oos"] >= 1 and info["counts"]["priority"] == 1
    b.setCheckFilter("priority")
    assert b.checkRows.count == 1 and b.checkRows.get(0)["short"] == "AV 1"
    b.exportCheck(QUrl.fromLocalFile(str(tmp_path / "controllo.csv")))
    assert wait_for(lambda: (tmp_path / "controllo.csv").exists())
    b.releaseCheckPriority(0)
    assert wait_for(lambda: b.checkRows.count == 0)
    assert bn.priority_slots(b.engine.read(1001, "analog-value,1", "priority-array"))[7] == ""
    b.setCheckFilter("")
    assert b.checkRows.count == b.checkInfo["total"] > 0


def test_interfaccia_controllo_dispositivi_sconosciuti(demo):
    _backend, b = demo
    b.runCheck("77")
    assert b.checkInfo["text"].startswith("Non riuscito") and not b.checkInfo["busy"]


def test_interfaccia_scritture_da_file(demo, tmp_path):
    from PySide6.QtCore import QUrl
    _backend, b = demo
    bad = tmp_path / "male.csv"
    bad.write_text("1001;AV 1;;1;99\n", encoding="utf-8")
    b.loadWrites(QUrl.fromLocalFile(str(bad)))
    assert wait_for(lambda: b.writeInfo["errors"])
    assert b.writeInfo["count"] == 0
    good = tmp_path / "buono.csv"
    good.write_text("1001;AV 1;present-value;22.5;9\n1001;AV 1;present-value;null;9\n77;AV 1;present-value;5\n",
                    encoding="utf-8")
    b.loadWrites(QUrl.fromLocalFile(str(good)))
    assert wait_for(lambda: b.writeInfo["count"] == 3 and not b.writeInfo["errors"])
    b.runWrites()
    assert wait_for(lambda: not b.writeInfo["busy"] and b.writeInfo["ok"] + b.writeInfo["failed"] == 3)
    assert b.writeInfo["ok"] == 2 and b.writeInfo["failed"] == 1        # il dispositivo 77 non c'e'
    assert [b.writeRows.get(i)["state"] for i in range(3)] == ["ok", "ok", "error"]
    b.clearWrites()
    assert b.writeRows.count == 0 and b.writeInfo["count"] == 0


def test_scritture_da_un_csv_ansi_di_excel(demo, tmp_path):
    from PySide6.QtCore import QUrl
    _backend, b = demo
    path = tmp_path / "ansi.csv"
    path.write_bytes("1001;AV 1;description;Unità è;\n".encode("cp1252"))
    b.loadWrites(QUrl.fromLocalFile(str(path)))
    assert wait_for(lambda: b.writeInfo["count"] == 1)
    assert b.writeRows.get(0)["label"].endswith("= Unità è")
    b.clearWrites()
