"""Log su file (core/logfiles.py): un file al giorno, righe leggibili, pulizia
dopo 14 giorni, nessun blocco se la cartella non e' scrivibile. Poi il Backend:
ogni riga del pannello finisce anche nel file, e il pulsante apre la cartella."""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core import logfiles
from core.edizione import DATA_DIR, EXE, NAME
from core.logfiles import DailyLog


class Clock:
    def __init__(self, when):
        self.now = when

    def __call__(self):
        return self.now


def read(path):
    return path.read_text(encoding="utf-8").splitlines()


def test_una_riga_per_messaggio_con_livello(tmp_path):
    log = DailyLog(tmp_path, clock=Clock(datetime(2026, 9, 23, 18, 55, 34)))
    log.write("Omni-Scanner 6.2 avviato")
    log.write("Lettura riuscita: slave 7, holding register da 1 a 4 [FC03]", "success")
    log.write("Monitor: sotto il minimo 20.8 °C", "warning")
    log.write("Lettura non riuscita: indirizzo non presente (eccezione 02)", "error")
    log.close()
    assert read(tmp_path / f"{EXE}-2026-09-23.log") == [
        "2026-09-23 18:55:34  INFO    Omni-Scanner 6.2 avviato",
        "2026-09-23 18:55:34  OK      Lettura riuscita: slave 7, holding register da 1 a 4 [FC03]",
        "2026-09-23 18:55:34  AVVISO  Monitor: sotto il minimo 20.8 °C",
        "2026-09-23 18:55:34  ERRORE  Lettura non riuscita: indirizzo non presente (eccezione 02)",
    ]


def test_messaggio_su_piu_righe_resta_rientrato(tmp_path):
    log = DailyLog(tmp_path, clock=Clock(datetime(2026, 9, 23, 9, 0, 0)))
    log.write("Errore imprevisto all'avvio:\nTraceback\n  File x", "error")
    log.close()
    lines = read(log.path_for(datetime(2026, 9, 23).date()))
    assert lines[0].endswith("ERRORE  Errore imprevisto all'avvio:")
    assert lines[1] == " " * 29 + "Traceback"
    assert lines[2] == " " * 29 + "  File x"


def test_un_file_al_giorno(tmp_path):
    clock = Clock(datetime(2026, 9, 23, 23, 59, 59))
    log = DailyLog(tmp_path, clock=clock)
    log.write("prima di mezzanotte")
    clock.now = datetime(2026, 9, 24, 0, 0, 1)
    log.write("dopo mezzanotte")
    log.close()
    assert [p.name for p in sorted(tmp_path.iterdir())] == [f"{EXE}-2026-09-23.log", f"{EXE}-2026-09-24.log"]
    assert read(tmp_path / f"{EXE}-2026-09-24.log")[0].endswith("dopo mezzanotte")


def test_nuova_sessione_aggiunge_in_fondo(tmp_path):
    clock = Clock(datetime(2026, 9, 23, 8, 0, 0))
    first = DailyLog(tmp_path, clock=clock)
    first.write("sessione 1")
    first.close()
    second = DailyLog(tmp_path, clock=clock)
    second.write("sessione 2")
    second.close()
    lines = read(tmp_path / f"{EXE}-2026-09-23.log")
    assert [l.split("  ")[-1] for l in lines] == ["sessione 1", "sessione 2"]


def test_tiene_solo_gli_ultimi_14_giorni(tmp_path):
    today = datetime(2026, 9, 23, 10, 0, 0)
    for age in range(20):
        (tmp_path / f"{EXE}-{today - timedelta(days=age):%Y-%m-%d}.log").write_text("x")
    (tmp_path / "appunti.txt").write_text("non e' un log")
    (tmp_path / f"{EXE}-2020-13-45.log").write_text("data impossibile")
    log = DailyLog(tmp_path, clock=Clock(today))
    log.write("apertura: fa anche pulizia")
    log.close()
    kept = sorted(p.name for p in tmp_path.glob(f"{EXE}-2026-*.log"))
    assert kept[0] == f"{EXE}-{today - timedelta(days=13):%Y-%m-%d}.log"
    assert kept[-1] == f"{EXE}-2026-09-23.log" and len(kept) == 14
    assert (tmp_path / "appunti.txt").exists() and (tmp_path / f"{EXE}-2020-13-45.log").exists()


def test_cartella_non_scrivibile_non_ferma_l_app(tmp_path):
    blocker = tmp_path / "file-non-cartella"
    blocker.write_text("x")
    log = DailyLog(blocker / "log")            # la cartella non si puo' creare
    log.write("prima riga")                    # nessuna eccezione
    log.write("seconda riga", "error")
    log.close()


def test_cartella_predefinita(monkeypatch, tmp_path):
    monkeypatch.delenv("SCANNER_LOG_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert logfiles.default_dir() == tmp_path / DATA_DIR / "log"
    monkeypatch.setenv("SCANNER_LOG_DIR", str(tmp_path / "prove"))
    assert logfiles.default_dir() == tmp_path / "prove"


# ------------------------------------------------------------ nell'app

@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_log_su_file")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def backend(qt_app, tmp_path):
    from PySide6.QtCore import QCoreApplication
    from frontend.backend import Backend
    b = Backend(file_log=DailyLog(tmp_path / "log"))
    b.opened = []
    b._open_url = b.opened.append
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def test_backend_scrive_ogni_riga_anche_su_file(backend):
    backend.log("Connesso: TCP 127.0.0.1:502 (in 3 ms)", "success")
    backend.log("Lettura non riuscita: il dispositivo non ha risposto entro 1 s [FC03]", "error")
    backend.clearLog()                                  # svuota il pannello, non il file
    backend.log("Disconnesso")
    lines = read(backend._file_log.current_path)
    assert f"INFO    {NAME}" in lines[0] and "avviato" in lines[0]
    assert lines[1].endswith("OK      Connesso: TCP 127.0.0.1:502 (in 3 ms)")
    assert lines[2].endswith("ERRORE  Lettura non riuscita: il dispositivo non ha risposto entro 1 s [FC03]")
    assert lines[-1].endswith("INFO    Disconnesso")


def test_pulsante_apre_la_cartella_dei_log(backend, tmp_path):
    from PySide6.QtCore import QUrl
    backend.openLogFolder()
    assert len(backend.opened) == 1
    assert Path(QUrl(backend.opened[0]).toLocalFile()) == tmp_path / "log"
    assert backend.logFolder == str(tmp_path / "log")
    assert f"Log su file: {backend._file_log.current_path}" in backend.diagnostics()


def test_errori_di_avvio_nello_stesso_file(monkeypatch, tmp_path):
    """main_qt scrive gli errori di avvio (QML, font, eccezioni) nel file del
    giorno, non piu' accanto all'exe dove in Program Files non si puo' scrivere."""
    import main_qt
    monkeypatch.setattr(main_qt, "FILE_LOG", DailyLog(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")       # niente MessageBox
    main_qt._alert("Impossibile caricare l'interfaccia QML.")
    main_qt._qt_message(None, None, "qrc:/x.qml: warning di prova")
    main_qt.FILE_LOG.close()
    lines = read(main_qt.FILE_LOG.current_path)
    assert lines[0].endswith("ERRORE  Impossibile caricare l'interfaccia QML.")
    assert lines[1].endswith("AVVISO  Qt: qrc:/x.qml: warning di prova")


def test_avvisi_qt_della_chiusura_contati_non_scritti(monkeypatch, tmp_path):
    """7.22, dal log dell'utente: chiudendo l'app (aggiornamento 7.20 -> 7.21) Qt smonta
    l'interfaccia e ogni elemento prova a leggere tema e font che non ci sono piu': 8244 righe
    "Cannot read property 'c' of null" in un secondo, 1.3 MB di log. Durante la chiusura gli
    avvisi Qt si contano e il log ne dice il numero in una riga."""
    import main_qt
    monkeypatch.setattr(main_qt, "FILE_LOG", DailyLog(tmp_path))
    monkeypatch.setattr(main_qt, "_QT_CLOSING", {"on": False, "count": 0})
    main_qt._qt_message(None, None, "prima della chiusura")
    main_qt._qt_closing_started()
    for _ in range(500):
        main_qt._qt_message(None, None, "file:///x/Icon.qml:9: TypeError: Cannot read property 'icons' of null")
    main_qt._qt_closing_done()
    main_qt.FILE_LOG.close()
    lines = read(main_qt.FILE_LOG.current_path)
    assert len(lines) == 2
    assert lines[0].endswith("AVVISO  Qt: prima della chiusura")
    assert "500" in lines[1] and "chiusura" in lines[1].lower() and "INFO" in lines[1]


def test_dopo_un_errore_del_disco_riprova_e_lo_dice(tmp_path, monkeypatch):
    """Revisione 7.18.4: al primo errore il log su file si spegneva per sempre e senza avviso."""
    from core import logfiles as lf
    blocker = tmp_path / "file-non-cartella"
    blocker.write_text("x")
    log = DailyLog(blocker / "log")
    log.write("prima riga")
    assert log.error and str(blocker) in log.error
    monkeypatch.setattr(lf, "RETRY_S", 0)
    blocker.unlink()                           # il disco torna a posto
    log._retry_at = 0
    log.write("seconda riga", "error")
    assert log.error == ""
    assert "seconda riga" in log.current_path.read_text(encoding="utf-8")
    log.close()


def test_il_pannello_dice_una_volta_che_il_file_non_si_scrive(qt_app, tmp_path):
    from frontend.backend import Backend
    blocker = tmp_path / "file-non-cartella"
    blocker.write_text("x")
    b = Backend(file_log=DailyLog(blocker / "log"))
    try:
        b.log("uno")
        b.log("due")
        warned = [r["message"] for r in b._log.items if "Il file di log non si scrive" in r["message"]]
        assert len(warned) == 1
    finally:
        b.shutdown()
