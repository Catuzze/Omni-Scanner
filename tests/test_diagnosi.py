"""Diagnosi della linea (6.5, versione di prova): dai sintomi alle cause.

Prima le regole (core/diagnosis.py) su statistiche costruite a mano, poi la
prova attiva contro una finta linea Modbus TCP con i problemi veri: uno slave
disturbato, due dispositivi con lo stesso ID, uno slave lento al limite del
timeout, uno che non c'e'. Infine la Demo, dove l'inverter disturba.
"""
import logging
import os
import random
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

from core import diagnosis as diag  # noqa: E402
from core.modbus import ModbusEngine, new_slave_stats, record_stats  # noqa: E402
from fakeline import FakeLine  # noqa: E402

RTU = {"mode": "RTU", "baud": 9600, "bits_per_char": 11, "timeout_s": 0.5}
TCP = {"mode": "TCP", "baud": None, "bits_per_char": 10, "timeout_s": 1.0}


def stats(n, crc=0.0, timeouts=0.0, times=(10, 20), codes=None, seed=3):
    rng = random.Random(seed)
    st = new_slave_stats()
    for _ in range(n):
        r = rng.random()
        if r < crc:
            record_stats(st, False, "crc")
        elif r < crc + timeouts:
            record_stats(st, False, "timeout")
        else:
            record_stats(st, True, elapsed_ms=rng.uniform(*times))
    for code, count in (codes or {}).items():
        for _ in range(count):
            record_stats(st, False, "modbus", code, 12)
    return st


def titles(findings):
    return [(f.severity, f.title) for f in findings]


# ------------------------------------------------------------------ regole
def test_linea_in_ordine():
    findings, rows = diag.diagnose({1: stats(100), 2: stats(100)}, RTU)
    assert titles(findings) == [("ok", "Linea in ordine")]
    assert [r["verdict"] for r in rows] == ["in ordine", "in ordine"]
    assert diag.summary(findings) == "Linea in ordine"


def test_nessun_dato():
    findings, rows = diag.diagnose({}, RTU)
    assert titles(findings) == [("info", "Ancora nessun dato")] and rows == []


def test_disturbi_su_tutta_la_linea():
    findings, _ = diag.diagnose({1: stats(200, crc=0.05), 2: stats(200, crc=0.03), 3: stats(200, crc=0.04)}, RTU)
    assert titles(findings)[0] == ("error", "Risposte illeggibili su tutta la linea")
    assert any("terminazione" in c for c in findings[0].causes)
    assert any("60 Ω" in c for c in findings[0].checks)


def test_disturbi_su_uno_slave_solo():
    findings, rows = diag.diagnose({1: stats(200), 2: stats(200), 17: stats(200, crc=0.06)}, RTU)
    assert titles(findings) == [("error", "Slave 17: risposte illeggibili")]
    assert "gli altri slave rispondono puliti" in findings[0].detail
    assert [r["state"] for r in rows] == ["ok", "ok", "bad"]


def test_timeout_troppo_stretto():
    findings, _ = diag.diagnose({1: stats(200, timeouts=0.05, times=(250, 480))}, RTU)
    assert ("warning", "Slave 1: timeout troppo stretto") in titles(findings)
    assert any(c.startswith("aumenta il timeout") for c in findings[0].checks)


def test_silenzi_a_intermittenza():
    findings, _ = diag.diagnose({1: stats(200, timeouts=0.08)}, RTU)
    assert titles(findings)[0] == ("warning", "Slave 1: a volte non risponde")
    assert any("altro master" in c for c in findings[0].causes)


def test_nessuno_risponde():
    findings, _ = diag.diagnose({1: stats(5, timeouts=1.0), 2: stats(5, timeouts=1.0)}, RTU)
    assert titles(findings)[0] == ("error", "Nessun dispositivo risponde")
    assert any("A e B invertiti" in c for c in findings[0].causes)
    tcp, _ = diag.diagnose({1: stats(5, timeouts=1.0)}, TCP)
    assert any("gateway" in c for c in tcp[0].causes)


def test_eccezioni():
    findings, _ = diag.diagnose({1: stats(50, codes={2: 5, 6: 4, 11: 2})}, TCP)
    assert set(titles(findings)) >= {
        ("warning", "Dispositivi occupati (eccezioni 04 e 06)"),
        ("warning", "Il gateway non raggiunge alcuni dispositivi (eccezioni 0A e 0B)"),
        ("info", "Richieste che i dispositivi non accettano (eccezioni 01, 02, 03)")}


def test_lento_e_irregolare():
    slow, _ = diag.diagnose({1: stats(100, times=(300, 320))}, RTU)
    assert ("info", "Slave 1: risponde lentamente") in titles(slow)
    rng = random.Random(1)
    st = new_slave_stats()
    for i in range(100):
        record_stats(st, True, elapsed_ms=300 if i % 10 == 0 else rng.uniform(10, 15))
    jitter, _ = diag.diagnose({1: st}, RTU)
    assert ("info", "Slave 1: tempi di risposta irregolari") in titles(jitter)


def test_slave_muto_non_e_linea_in_ordine():
    """Uno slave che risponde bene e uno che non risponde mai: la linea non e'
    "in ordine", e il riepilogo lo dice (prima: badge verde, slave allo 0%)."""
    findings, rows = diag.diagnose({1: stats(20), 8: stats(3, timeouts=1.0)}, RTU)
    assert titles(findings) == [("warning", "Uno slave non risponde mai")]
    assert diag.summary(findings) == "1 avviso"
    assert [r["verdict"] for r in rows] == ["in ordine", "non risponde"]


def test_id_duplicato():
    a, b = ("ok", [1, 2, 3, 4]), ("ok", [9, 9, 9, 9])
    assert "si alternano" in diag.duplicate_signs([a, b] * 6)
    assert "con un'eccezione" in diag.duplicate_signs([a, ("exception", 2)] * 6)
    # una misura che oscilla di un'unita' non e' un ID duplicato
    assert diag.duplicate_signs([("ok", [215, 0, 0, 0]), ("ok", [216, 0, 0, 0])] * 6) == ""
    assert diag.duplicate_signs([a] * 10) == ""
    findings, _ = diag.diagnose({3: stats(60)}, TCP, {3: "le risposte si alternano"})
    assert titles(findings)[0] == ("error", "Slave 3: probabile ID duplicato")


# ------------------------------------------------------------------ prova attiva
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_diagnosi")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=30.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return condition()


@pytest.fixture
def backend(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def messages(backend, level=None):
    return [i["message"] for i in backend._log.items if level is None or i["level"] == level]


def plain(values):
    return {"holding": {a: v for a, v in enumerate(values)}}


def line_test(backend, fake, slaves, count="40", timeout="0.3"):
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(fake.port), "timeout": timeout,
                              "demo": False})
    assert wait_for(lambda: backend.connected)
    for key, value in {"slaves": slaves, "count": count, "address": "0", "regtype": "Holding Registers"}.items():
        backend.setDiagnosisField(key, value)
    backend.startLineTest()
    assert wait_for(lambda: not backend.diagnosisRunning, 60), messages(backend)[-5:]


def found(backend):
    return {(f["severity"], f["title"]) for f in backend.diagnosisFindings}


def test_prova_attiva_su_una_linea_con_problemi(backend, app):
    fake = FakeLine(
        {1: plain([10, 20, 30, 40]), 2: plain([1, 2, 3, 4]), 3: plain([5, 6, 7, 8]), 4: plain([7, 7, 7, 7])},
        behavior={2: {"garble": 0.15},                                         # disturbato
                  3: {"twin": plain([900, 800, 700, 600])},                    # ID duplicato
                  4: {"delays": [0.02, 0.2, 0.22, 0.24, 0.26, 0.4]}})          # lento, al limite
    try:
        line_test(backend, fake, "1-5")
    finally:
        fake.close()
    assert backend.diagnosisSource == "prova"
    got = found(backend)
    assert ("error", "Slave 2: risposte illeggibili") in got
    assert ("error", "Slave 3: probabile ID duplicato") in got
    assert ("warning", "Slave 4: timeout troppo stretto") in got
    assert ("warning", "Uno slave non risponde mai") in got
    rows = {r["slave"]: r for r in backend.diagnosisRows.items}
    assert rows[1]["verdict"] == "in ordine" and rows[5]["verdict"] == "non risponde"
    assert rows[5]["requests"] == 3                    # uno slave muto non si insiste
    assert any(m.startswith("Diagnosi: prova finita, ") and "Slave 3: probabile ID duplicato" in m
               for m in messages(backend, "error"))
    # il referto per il collega
    from PySide6.QtGui import QGuiApplication
    backend.copyDiagnosis()
    text = QGuiApplication.clipboard().text()
    assert "Diagnosi della linea (ultima prova attiva)" in text
    assert "[PROBLEMA] Slave 3: probabile ID duplicato" in text
    # le stesse letture sono anche nella sessione
    backend.setDiagnosisSource("sessione")
    assert ("error", "Slave 2: risposte illeggibili") in found(backend)
    backend.resetDiagnosisStats()
    assert found(backend) == {("info", "Ancora nessun dato")}


def test_prova_su_una_linea_sana(backend):
    fake = FakeLine({1: plain([1, 2, 3, 4]), 2: plain([5, 6, 7, 8])})
    try:
        line_test(backend, fake, "1, 2", count="25")
    finally:
        fake.close()
    assert found(backend) == {("ok", "Linea in ordine")}
    assert backend.diagnosisSummary == "Linea in ordine"


def test_campi_sbagliati(backend):
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": "502", "timeout": "1", "demo": True})
    assert wait_for(lambda: backend.connected)
    backend.setDiagnosisField("slaves", "0-3")
    backend.startLineTest()
    assert not backend.diagnosisRunning and backend.diagnosisError.startswith("Slave:")


def test_in_demo_l_inverter_disturba(backend):
    # un quarto delle risposte dello slave 17 rovinate: ben oltre la soglia
    # dell'errore (5%). Con il 10% su 80 letture, 3 volte su 100 ne uscivano
    # meno di 4 e la diagnosi diceva giustamente solo "avviso".
    backend._demo_engine.error_rate = 0
    backend._demo_engine.noise_rate = 0.25
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": "502", "timeout": "1", "demo": True})
    assert wait_for(lambda: backend.connected)
    for key, value in {"slaves": "1, 17", "count": "80", "address": "0", "regtype": "Holding Registers"}.items():
        backend.setDiagnosisField(key, value)
    backend.startLineTest()
    assert wait_for(lambda: not backend.diagnosisRunning, 60)
    assert ("error", "Slave 17: risposte illeggibili") in found(backend)


def test_statistiche_del_motore_con_i_tempi():
    """ModbusEngine registra risposte illeggibili, eccezioni con il codice e
    tempi di risposta: la diagnosi della sessione parte da li'."""
    fake = FakeLine({1: plain([1, 2, 3, 4])}, behavior={1: {"garble": 0.5}})
    engine = ModbusEngine()
    try:
        assert engine.connect_tcp("127.0.0.1", fake.port, timeout=0.3)
        for _ in range(20):
            try:
                engine.read_table_once("Holding Registers", 1, 0, 2)
            except Exception:
                pass
        try:
            engine.read_table_once("Holding Registers", 1, 100, 1)
        except Exception:
            pass
    finally:
        engine.disconnect()
        fake.close()
    st = engine.all_stats()[1]
    assert st["requests"] == 21 and st["crc"] > 0 and st["ok"] > 0
    assert st["ok"] + st["crc"] + st["exceptions"] == 21
    assert len(st["times"]) == st["ok"] + st["exceptions"]
    assert all(t >= 0 for t in st["times"])
