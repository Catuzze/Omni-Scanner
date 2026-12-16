"""Regression tests for the 7.28.1 installer, reports, exports and file saves."""
import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from zipfile import ZipFile

import pytest
from PySide6.QtCore import QSettings

from core import documenti, legale, segnalazione
from frontend.i18n import initial_language
from tests.finestra import until
from tests.test_backend_e2e import app, backend
from tests.test_valori_non_finiti import fields


@pytest.mark.parametrize("name,code", [("english", "en"), ("italian", "it")])
def test_setup_language(tmp_path, name, code):
    settings = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    path = tmp_path / "setup-language.ini"
    path.write_text(f"[setup]\nlanguage={name}\n")
    assert initial_language(settings, path, "") == code
    other = "en" if code == "it" else "it"
    settings.setValue("ui/lang", other)
    assert initial_language(settings, path, "") == other
    assert initial_language(settings, path, code) == code
    assert settings.value("ui/lang") == other
    text = legale.write_installer_terms(tmp_path / "terms.txt", lang=code)
    assert text.read_text(encoding="utf-8-sig") == legale.terms(lang=code)


def test_reports_do_not_collide(tmp_path):
    now = datetime(2026, 1, 1, 12, 30)
    def create(i):
        return segnalazione.create(tmp_path, f"Report {i}", "", tmp_path, now)
    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(create, range(8)))
    assert len(set(paths)) == 8
    for i, path in enumerate(paths):
        with ZipFile(path) as archive:
            assert archive.read("descrizione.txt").decode().endswith(f"Report {i}\n")
    assert not list(tmp_path.glob("*.tmp"))


def test_csv_preview_matches_export(backend, tmp_path):
    fields(backend, address="0", high="")
    backend.addMonitorRow()
    key = backend.monitorRows.get(0)["key"]
    def sample(i):
        backend._apply_monitor_sample(key, [i], backend._monitor_conf[key])
    for i in range(601):
        sample(i)
    assert backend.prepareMonitorCsv().count("600") >= 2
    sample(601)
    path = tmp_path / "samples.csv"
    backend.exportMonitorCsv(str(path))
    assert until(path.exists)
    with path.open(encoding="utf-8-sig") as file:
        header, *rows = csv.reader(file, delimiter=";")
    assert [int(row[6]) for row in rows] == list(range(1, 601))
    backend.prepareMonitorCsv()
    backend.cancelMonitorCsv()
    assert backend._csv_pending is None


@pytest.mark.parametrize("options", [{"indent": 1}, {"indent": None, "separators": (",", ":")}])
def test_atomic_json(tmp_path, monkeypatch, options):
    path = tmp_path / "saved.json"
    path.write_text("[]")
    def fail(data, stream, **kwargs):
        stream.write("{")
        raise OSError("disk full")
    monkeypatch.setattr(json, "dump", fail)
    with pytest.raises(OSError):
        documenti.save_json(path, {}, **options)
    assert path.read_text() == "[]"
    assert list(tmp_path.iterdir()) == [path]
