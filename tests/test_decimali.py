"""Decimali a video (7.18.1): 231.89 V invece di 231.890152 V.

La richiesta: nel Monitor e nella Lettura i FLOAT32 si vedevano con sei decimali. Ora a video
le cifre sono automatiche (2 decimali, 3 cifre sotto 1) o scelte per riga del Monitor e per
voce della mappa (0-6); Copia valore, CSV, log delle soglie e scrittura usano sempre il valore
pieno, cosi' arrotondare non cambia mai un dato.

Correzione della 7.18.1: il valore pieno e' il testo esatto del tipo (exact_text), non piu' 6
decimali. Il FLOAT32 scritto come 231.890152 e' il float32 231.89015197753906, che si scrive
231.89015 (le cifre che lo identificano): con 6 decimali pi greco diventava 3.141593 e riscritto
da Scrivi cambiava i registri. Per questo qui il pieno e' "231.89015".
"""
import csv
import json
import logging
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

from core import decoding as dec  # noqa: E402
from core.modbus import float32_to_registers  # noqa: E402
from fakeline import FakeLine  # noqa: E402


# ----------------------------------------------------------------- le regole
@pytest.mark.parametrize("value, decimals, step, expected", [
    (231.890152, None, None, "231.89"),
    (230.5, None, None, "230.5"),
    (229.0, None, None, "229"),
    (0.523456, None, None, "0.523"),
    (0.0123456, None, None, "0.0123"),
    (0.000123, None, None, "0.000123"),
    (1.757682e-39, None, None, "1.758e-39"),       # ordine dei byte sbagliato: si vede che e' strano
    (-2.241273e+20, None, None, "-2.241e+20"),
    (1e10, None, None, "1.000e+10"),
    (0.0, None, None, "0"),
    (-0.0, None, None, "0"),
    (-0.001, None, None, "-0.001"),
    (float("nan"), None, None, "NaN"),
    (float("inf"), None, None, "+Inf"),
    (float("-inf"), 2, None, "-Inf"),
    (1234, None, None, "1234"),                     # un intero resta intero
    (2 ** 64 - 1, None, None, str(2 ** 64 - 1)),    # tutte le cifre di un UINT64
    (229.0, 2, None, "229.00"),                     # decimali scelti: la colonna non balla
    (231.890152, 1, None, "231.9"),
    (231.890152, 0, None, "232"),
    (1234, 2, None, "1234.00"),
    (-0.004, 2, None, "0.00"),                      # niente "-0.00"
    (0.000012, 3, None, "0.000"),
    (22.3, None, 1, "22.3"),                        # intero x0.1: le cifre della scala
    (25.0, None, 1, "25"),
    (123.456, None, 3, "123.456"),
    (0.00005, None, 5, "0.00005"),                  # con la scala niente esponente
])
def test_value_text(value, decimals, step, expected):
    assert dec.value_text(value, decimals, step) == expected


# 7.18.1 (correzione): gli interi non passano per un float e gli interi scalati non vanno in
# esponente sotto 1e15 (un contatore UINT32 x10 diventava "1.235e+10")
@pytest.mark.parametrize("value, decimals, step, expected", [
    (2 ** 64 - 1, 2, None, f"{2 ** 64 - 1}.00"),    # passando per float diventava ...616.00
    (2 ** 63 - 1, 1, None, f"{2 ** 63 - 1}.0"),
    (-(2 ** 63), 3, None, f"{-(2 ** 63)}.000"),
    (12345678901, 0, None, "12345678901"),
    (12345678900.0, None, 0, "12345678900"),        # UINT32 x10: niente esponente
    (1234567890.5, None, 1, "1234567890.5"),
    (123456789012345.6, None, 1, "123456789012345.6"),
    (1e16, None, 0, "1.000e+16"),                   # oltre 1e15 l'esponente torna
    (1e10, None, None, "1.000e+10"),                # un float sopra 1e9 resta in esponente
    (12345678900.0, 1, 0, "12345678900.0"),
])
def test_value_text_interi_grandi(value, decimals, step, expected):
    assert dec.value_text(value, decimals, step) == expected


@pytest.mark.parametrize("value, kind, expected", [
    # FLOAT32: il testo piu' corto che riscritto da' lo stesso float32
    (3.1415927410125732, "FLOAT32", "3.1415927"),   # format_number dava 3.141593 (0x0FDB -> 0x0FDC)
    (22.299999237060547, "FLOAT32", "22.3"),        # format_number dava 22.299999
    (230.2631072998047, "FLOAT32", "230.2631"),
    (231.89015197753906, "FLOAT32", "231.89015"),
    (0.5234000086784363, "FLOAT32", "0.5234"),
    (123456792.0, "FLOAT32", "123456790"),          # niente esponente inutile
    (16777216.0, "FLOAT32", "16777216"),
    (1000000.0, "FLOAT32", "1000000"),
    (3.3999999521443642e+38, "FLOAT32", "3.4e+38"),  # molto grandi e molto piccoli in esponente
    (1.000000013351432e-10, "FLOAT32", "1e-10"),
    (-0.0, "FLOAT32", "-0"),                        # il pieno tiene il segno: riscritto resta 0x8000
    (-0.0, "FLOAT64", "-0"),
    (0.0, "FLOAT64", "0"),
    (-12.5, "FLOAT32", "-12.5"),
    (float("nan"), "FLOAT32", "NaN"),
    (float("inf"), "FLOAT64", "+Inf"),
    (float("-inf"), "FLOAT32", "-Inf"),
    # FLOAT64: il piu' corto fino a 17 cifre
    (0.1, "FLOAT64", "0.1"),
    (1 / 3, "FLOAT64", "0.3333333333333333"),
    (22.200000000000003, "FLOAT64", "22.200000000000003"),
    (3.141592653589793, "FLOAT64", "3.141592653589793"),
    (1e20, "FLOAT64", "1e+20"),
    (0.00001, "FLOAT64", "1e-05"),
    (123456789012.5, "FLOAT64", "123456789012.5"),
    # interi: tutte le cifre
    (2 ** 64 - 1, "UINT64", str(2 ** 64 - 1)),
    (-5, "INT32", "-5"),
    (True, "UINT16", "1"),
])
def test_exact_text(value, kind, expected):
    assert dec.exact_text(value, kind) == expected


@pytest.mark.parametrize("value", [3.14159265, 22.3, 230.263107, 1e-30, 3.4028234e38, -1.17549435e-38, 1.4e-45,
                                   0.1, 65504.0, 123456.789])
@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
def test_float32_riscritto_uguale(value, order):
    """Il valore pieno riscritto dalla finestra Scrivi deve dare gli stessi registri."""
    registers = list(float32_to_registers(value, order))
    text = dec.exact_text(dec.decode("FLOAT32", registers, order), "FLOAT32")
    assert dec.encode_for_write("FLOAT32", text, order, "Holding Registers") == registers, text


@pytest.mark.parametrize("value", [3.141592653589793, 0.1, 1 / 3, 1e300, 5e-324, 22.3, 123456789.123456789])
def test_float64_riscritto_uguale(value):
    from core.modbus import float64_to_registers
    registers = list(float64_to_registers(value, "ABCD"))
    text = dec.exact_text(dec.decode("FLOAT64", registers, "ABCD"), "FLOAT64")
    assert dec.encode_for_write("FLOAT64", text, "ABCD", "Holding Registers") == registers, text


@pytest.mark.parametrize("kind, registers", [("FLOAT32", [0x8000, 0x0000]), ("FLOAT64", [0x8000, 0, 0, 0])])
@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
def test_meno_zero_riscritto_uguale(kind, registers, order):
    """-0.0 (0x8000 0x0000): il pieno era "0" e riscritto da Scrivi diventava 0x0000 0x0000
    (7.18.1, correzione). A video resta "0"."""
    from core.modbus import float32_to_registers, float64_to_registers
    stored = list((float32_to_registers if kind == "FLOAT32" else float64_to_registers)(-0.0, order))
    if order == "ABCD":
        assert stored == registers
    value = dec.decode(kind, stored, order)
    text = dec.exact_text(value, kind)
    assert text == "-0" and dec.value_text(value) == "0"
    assert dec.encode_for_write(kind, text, order, "Holding Registers") == stored
    assert dec.encode_server_value(kind, order, text) == stored
    assert dec.decode_server_registers(kind, order, stored, full=True) == "-0"
    assert dec.decode_server_registers(kind, order, stored) == "0"


def test_meno_zero_di_un_intero_scalato():
    """0 x -0.1 fa -0.0 nel float64: un intero scalato non ha lo zero negativo."""
    assert dec.decode_entry({"type": "INT16", "scale": -0.1}, [0], full=True)[1] == "0"
    assert dec.decode_entry({"type": "INT16", "scale": -0.1}, [0])[1] == "0"


@pytest.mark.parametrize("scale, raw", [(1e-16, 5), (1e-17, 3), (2.5e-18, 7)])
def test_pieno_con_scala_piccolissima(scale, raw):
    """Scala sotto 1e-15: round(valore, 15) dava 0 o 1e-15 (7.18.1, correzione). Si arrotonda
    solo quando le cifre della scala sono meno di 15."""
    text = dec.decode_entry({"type": "UINT16", "scale": scale}, [raw], full=True)[1]
    assert float(text) == raw * scale, text


def test_pieno_degli_interi_scalati():
    """raw x scala e' un float64: il testo pieno ha le cifre della scala, non il rumore del float
    (222 x 0.1 = 22.200000000000003 -> 22.2)."""
    assert dec.decode_entry({"type": "UINT16", "scale": 0.1}, [222], full=True)[1] == "22.2"
    assert dec.decode_entry({"type": "UINT16", "scale": 0.1}, [223], full=True)[1] == "22.3"
    assert dec.decode_entry({"type": "INT16", "scale": 0.01, "offset": -0.5}, [0xFFFF], full=True)[1] == "-0.51"
    assert dec.decode_entry({"type": "UINT32", "scale": 10.0}, [0x4996, 0x02D2], full=True)[1] == "12345678900"
    # un FLOAT32 scalato e' un float64: tutte le sue cifre
    value, text = dec.decode_entry({"type": "FLOAT32", "scale": 2.0}, list(float32_to_registers(0.1, "ABCD")),
                                   full=True)
    assert float(text) == value
    assert dec.full_number_text(2 ** 64 - 1) == str(2 ** 64 - 1)


@pytest.mark.parametrize("value, expected", [
    ("auto", None), ("", None), (None, None), ("2", 2), (2, 2), (2.0, 2), (" 3 ", 3), ("0", 0),
    ("7", None), (-1, None), ("x", None), (True, None), (2.5, None),
])
def test_parse_decimals(value, expected):
    assert dec.parse_decimals(value) == expected


@pytest.mark.parametrize("scale, offset, expected", [
    (1.0, 0.0, 0), (0.1, 0.0, 1), (0.001, 0.0, 3), (1.0, 0.25, 2), (10.0, 0.0, 0), (0.1, 0.05, 2),
    (1e-9, 0.0, 6), (2, 0, 0),
])
def test_step_decimals(scale, offset, expected):
    assert dec.step_decimals(scale, offset) == expected


def test_decode_entry_a_video_e_pieno():
    registers = list(float32_to_registers(231.890152, "ABCD"))
    entry = {"type": "FLOAT32", "order": "ABCD"}
    value, shown = dec.decode_entry(entry, registers)
    assert shown == "231.89"
    assert dec.decode_entry(entry, registers, full=True) == (value, "231.89015")
    assert dec.decode_entry(dict(entry, decimals=3), registers)[1] == "231.890"
    assert dec.decode_entry({"type": "UINT16", "scale": 0.1}, [223])[1] == "22.3"
    assert dec.decode_entry({"type": "UINT16", "decimals": 1}, [223])[1] == "223.0"
    # i nomi dei bit non hanno decimali
    assert dec.decode_entry({"type": "BITFIELD", "label": "Stato | 0=Marcia", "decimals": 2}, [1])[1] == \
        "Marcia  (0x0001)"


def test_lettura_mostra_due_decimali_e_copia_tutte_le_cifre():
    registers = list(float32_to_registers(231.890152, "ABCD")) + list(float32_to_registers(0.5234, "ABCD"))
    shown, groups = dec.interpreted_column(registers, "FLOAT32", "ABCD", text=dec.value_text)
    full, _ = dec.interpreted_column(registers, "FLOAT32", "ABCD")
    assert shown == ["231.89", "", "0.523", ""] and groups == [0, 0, 1, 1]
    assert full == ["231.89015", "", "0.5234", ""]


# ------------------------------------------------------------ backend e linea
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_decimali")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=8.0):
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


@pytest.fixture
def line():
    lines = []

    def make(devices):
        lines.append(FakeLine(devices))
        return lines[-1]
    yield make
    for fake in lines:
        fake.close()


def connect(backend, fake):
    backend.toggleConnection({"mode": "TCP", "host": "127.0.0.1", "port": str(fake.port), "timeout": "0.2",
                              "demo": False})
    assert wait_for(lambda: backend.connected)


def messages(backend):
    return [i["message"] for i in backend._log.items]


def add(backend, **fields):
    defaults = {"slave": "1", "regtype": "Holding Registers", "addrStyle": "0-based", "type": "FLOAT32",
                "order": "ABCD", "label": "", "scale": "1", "offset": "0", "unit": "", "low": "", "high": "",
                "decimals": "auto"}
    for key, value in {**defaults, **fields}.items():
        backend.setMonitorField(key, str(value))
    backend.addMonitorRow()
    assert backend.monitorError == ""


def rows(backend):
    return backend.monitorRows.items


def run(backend, until, timeout=8.0):
    backend.setMonitorField("interval", "80")
    backend.startMonitor()
    try:
        assert wait_for(until, timeout), messages(backend)[-10:]
    finally:
        backend.stopMonitor()


def plant():
    return {1: {"holding": {**dict(enumerate(float32_to_registers(231.890152, "ABCD"))),
                            **dict(zip(range(2, 4), float32_to_registers(0.5234, "ABCD"))),
                            4: 223, 5: 1},
                "coils": {0: 1}}}


def test_monitor_valore_a_video_e_pieno(backend, line, tmp_path):
    from PySide6.QtCore import QUrl
    fake = line(plant())
    connect(backend, fake)
    add(backend, address="0", label="Tensione", unit="V")
    add(backend, address="2", label="Cos fi")
    add(backend, address="4", type="UINT16", scale="0.1", label="Temperatura", unit="°C")
    add(backend, regtype="Coils", address="0", label="Uscita")
    assert [r["decimals"] for r in rows(backend)] == ["auto", "auto", "auto", ""]
    run(backend, lambda: all(r["valueText"] != "—" for r in rows(backend)))
    shown = {r["name"]: (r["valueText"], r["fullText"]) for r in rows(backend)}
    assert shown["Tensione"] == ("231.89", "231.89015")
    assert shown["Cos fi"] == ("0.523", "0.5234")
    assert shown["Temperatura"] == ("22.3", "22.3")
    assert shown["Uscita"][0] in ("ON", "OFF")
    # il grafico mostra il campione sotto il mouse con le stesse cifre della riga
    key = rows(backend)[0]["key"]
    assert backend.monitorValueText(key, 231.890152) == "231.89"
    # il CSV ha tutte le cifre
    backend.exportMonitorCsv(QUrl.fromLocalFile(str(tmp_path / "campioni.csv")))
    assert wait_for(lambda: (tmp_path / "campioni.csv").exists())     # 7.18.4: si scrive nel lavoro
    with open(tmp_path / "campioni.csv", encoding="utf-8-sig", newline="") as stream:
        table = list(csv.reader(stream, delimiter=";"))
    assert any(row[2] == "Tensione" and row[7] == "231,89015" for row in table[1:])


def test_monitor_decimali_della_riga_dal_menu(backend, line):
    fake = line(plant())
    connect(backend, fake)
    add(backend, address="0", label="Tensione", unit="V")
    add(backend, regtype="Coils", address="0", label="Uscita")
    run(backend, lambda: rows(backend)[0]["valueText"] != "—")
    backend._monitor_saved = backend._monitor_signature()
    backend.setMonitorDecimals(0, "1")
    assert rows(backend)[0]["valueText"] == "231.9" and rows(backend)[0]["decimals"] == "1"
    assert backend.monitorDirty                       # l'elenco va salvato di nuovo
    assert messages(backend)[-1].startswith("Monitor: Tensione (slave 1, holding register da 0 a 1")
    assert messages(backend)[-1].endswith(" ora con 1 decimale")
    key = rows(backend)[0]["key"]
    assert backend.monitorValueText(key, 231.890152) == "231.9"
    backend.setMonitorDecimals(0, "auto")
    assert rows(backend)[0]["valueText"] == "231.89" and rows(backend)[0]["decimals"] == "auto"
    assert "ora con decimali automatici" in messages(backend)[-1]
    # una bobina non ha decimali: niente cambia, niente log
    count = len(messages(backend))
    backend.setMonitorDecimals(1, "2")
    assert rows(backend)[1]["decimals"] == "" and len(messages(backend)) == count
    # i campioni dopo usano i decimali nuovi
    backend.setMonitorDecimals(0, "3")
    rows(backend)[0]["valueText"] = "—"
    run(backend, lambda: rows(backend)[0]["valueText"] == "231.890")


def test_soglia_nel_log_con_tutte_le_cifre(backend, line):
    """Con 0 decimali 231.89 si vede 232: il log dice il valore vero, che supera il massimo 231.5."""
    fake = line(plant())
    connect(backend, fake)
    add(backend, address="0", label="Tensione", unit="V", decimals="0", high="231.5")
    run(backend, lambda: rows(backend)[0]["state"] == "alarm")
    assert rows(backend)[0]["valueText"] == "232"
    assert any("Tensione (slave 1, holding register da 0 a 1 (2 registri)) = 231.89015 V, sopra il massimo 231.5"
               in m for m in messages(backend)), messages(backend)[-5:]


def test_elenco_salvato_con_i_decimali(backend, tmp_path):
    from PySide6.QtCore import QUrl
    add(backend, address="0", label="Tensione", unit="V", decimals="2")
    add(backend, address="2", label="Corrente", unit="A")
    backend.saveMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "elenco.json")))
    data = json.loads((tmp_path / "elenco.json").read_text(encoding="utf-8"))
    assert data["rows"][0]["decimals"] == 2
    assert "decimals" not in data["rows"][1]          # automatici: il file resta quello di prima
    assert "2 decimali" in [m for m in messages(backend) if "Tensione" in m][0]
    backend.clearMonitorRows()
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "elenco.json")))
    assert [r["decimals"] for r in rows(backend)] == ["2", "auto"]
    # un valore sbagliato nel file vale "automatici", la riga resta
    data["rows"][1]["decimals"] = "tanti"
    (tmp_path / "elenco.json").write_text(json.dumps(data), encoding="utf-8")
    backend.loadMonitorConfig(QUrl.fromLocalFile(str(tmp_path / "elenco.json")))
    assert [r["decimals"] for r in rows(backend)] == ["2", "auto"]


def test_mappa_con_i_decimali(backend, tmp_path):
    from PySide6.QtCore import QUrl
    backend._last_values = list(float32_to_registers(231.890152, "ABCD")) + [223]
    backend._last_spec = {"regtype": "Holding Registers", "address": 0, "count": 3, "slave": 1}
    for key, value in {"address": "0", "type": "FLOAT32", "label": "Tensione", "unit": "V",
                       "decimals": "1"}.items():
        backend.setDecodeField(key, value)
    backend.addDecodeEntry()
    for key, value in {"address": "2", "type": "UINT16", "label": "Temperatura", "unit": "°C", "scale": "0.1",
                       "decimals": "auto"}.items():
        backend.setDecodeField(key, value)
    backend.addDecodeEntry()
    assert backend.decodeError == ""
    assert backend._decode_map[0]["decimals"] == 1 and "decimals" not in backend._decode_map[1]
    items = backend.decodeMap.items
    assert [(i["valueText"], i["valueFull"]) for i in items] == [("231.9 V", "231.89015 V"),
                                                                   ("22.3 °C", "22.3 °C")]
    assert items[0]["scalingText"] == "×1 V · 1 decimale" and items[1]["scalingText"] == "×0.1 °C"
    # profilo: i decimali restano
    backend.saveDecodeProfile(QUrl.fromLocalFile(str(tmp_path / "profilo.json")))
    profile = json.loads((tmp_path / "profilo.json").read_text(encoding="utf-8"))
    assert profile["entries"][0]["decimals"] == 1 and "decimals" not in profile["entries"][1]
    backend.clearDecodeMap()
    backend.loadDecodeProfile(QUrl.fromLocalFile(str(tmp_path / "profilo.json")))
    assert [i["valueText"] for i in backend.decodeMap.items] == ["231.9 V", "22.3 °C"]
    # CSV della mappa: tutte le cifre e la scala senza i decimali
    backend.exportDecodeCsv(QUrl.fromLocalFile(str(tmp_path / "mappa.csv")))
    with open(tmp_path / "mappa.csv", encoding="utf-8-sig", newline="") as stream:
        table = list(csv.reader(stream, delimiter=";"))
    assert table[1][4:] == ["×1 V", "231.89015 V"]
    # dalla mappa al Monitor: la riga tiene i decimali della voce
    backend.setMonitorField("slave", "1")
    backend.setMonitorField("regtype", "Holding Registers")
    backend.addMonitorFromMap()
    assert [r["decimals"] for r in rows(backend)] == ["1", "auto"]


def test_lettura_copia_e_csv_con_tutte_le_cifre(backend, tmp_path):
    from PySide6.QtCore import QUrl
    backend.setReaderField("kind", "FLOAT32")
    backend.setReaderField("order", "ABCD")
    backend._last_spec = {"regtype": "Holding Registers", "address": 0, "count": 2, "slave": 1}
    backend._last_values = list(float32_to_registers(231.890152, "ABCD"))
    backend._render_registers()
    row = backend._registers.get(0)
    assert row["interpreted"] == "231.89" and row["interpretedFull"] == "231.89015"
    assert backend.rowAsText(0).endswith("\t231.89015")
    assert backend.tableAsText(False).splitlines()[0].endswith("\t231.89015")
    backend.exportCsv(QUrl.fromLocalFile(str(tmp_path / "lettura.csv")))
    with open(tmp_path / "lettura.csv", encoding="utf-8-sig", newline="") as stream:
        table = list(csv.reader(stream, delimiter=";"))
    assert table[2][-1] == "231.89015"
