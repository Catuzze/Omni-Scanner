"""7.22: esportazione della mappa di decodifica per EBO (core/ebo.py, Backend.exportEbo, dialogo).

Il formato e' quello delle esportazioni vere dell'utente (EBO 3.2.1.630); i file di prova fatti con
queste regole l'utente li ha importati in EBO con tutti i punti giusti: Modbus TCP con slave e
porta (`DeviceAddress`, `IPPort`), seriale e seriale MPX. Qui si controlla che l'app scriva le
stesse cose: tipi di registro (la posizione nella tendina di EBO), indirizzi 0-based, function
code, gain e offset, versione e server scelti dal tecnico.
"""
import os
import xml.etree.ElementTree as ET

from PySide6.QtCore import QPointF

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import ebo  # noqa: E402
from tests.test_backend_e2e import app, backend, logged, messages  # noqa: E402,F401

HOLDING, INPUT = "Holding Registers", "Input Registers"
SETTINGS = {"family": "tcp", "name": "Prova Omni-Scanner TCP slave 4", "slave": "4", "ip": "192.168.1.50",
            "port": "503", "version": "3.2.1.630", "server": "/AS-P-Candioli", "outputs": False}


def entry(kind, address=0, label="", order="ABCD", scale=1.0, offset=0.0, unit=""):
    return {"type": kind, "address": address, "label": label or f"@{address} {kind}",
            "order": order, "scale": scale, "offset": offset, "unit": unit}


def parse(text):
    root = ET.fromstring(text.encode("utf-8"))
    device = root.find("ExportedObjects/OI")
    props = {pi.get("Name"): pi.get("Value") for pi in device.findall("PI")}
    points = [(oi.get("NAME"), oi.get("TYPE"), {pi.get("Name"): pi.get("Value") for pi in oi.findall("PI")})
              for oi in device.findall("OI")]
    return root, device, props, points


def export(entries, regtype=HOLDING, **changes):
    return ebo.export(entries, regtype, dict(SETTINGS, **changes))


# ------------------------------------------------------------------ tipi e indirizzi
def test_tendina_dei_tipi_di_EBO():
    """RegisterType e' la posizione nella tendina "Register type" (schermate dell'utente)."""
    names = ebo.EBO_TYPE_NAMES
    assert len(names) == 22
    assert names[0] == "Digital coil" and names[7] == "32 bit real" and names[21] == "64 bit signed swapped"
    expected = {("UINT16", "ABCD"): "16 bit unsigned", ("INT16", "CDAB"): "16 bit signed",
                ("BITFIELD", "ABCD"): "16 bit unsigned",
                ("UINT32", "ABCD"): "32 bit unsigned", ("UINT32", "CDAB"): "32 bit unsigned swapped",
                ("INT32", "ABCD"): "32 bit signed", ("INT32", "CDAB"): "32 bit signed swapped",
                ("FLOAT32", "ABCD"): "32 bit real", ("FLOAT32", "CDAB"): "32 bit real swapped",
                ("FLOAT64", "ABCD"): "64 bit real", ("FLOAT64", "CDAB"): "64 bit real swapped",
                ("UINT64", "ABCD"): "64 bit unsigned", ("UINT64", "CDAB"): "64 bit unsigned swapped",
                ("INT64", "ABCD"): "64 bit signed", ("INT64", "CDAB"): "64 bit signed swapped"}
    for (kind, order), name in expected.items():
        assert names[ebo.register_type(kind, order)] == name, (kind, order)


@pytest.mark.parametrize("order", ["BADC", "DCBA"])
def test_byte_scambiati_non_esportati(order):
    """EBO non ha i byte scambiati: la voce resta fuori e si dice perche'."""
    text, skipped, count = export([entry("FLOAT32", 10, "Buona"), entry("FLOAT32", 20, "Strana", order=order)])
    _, _, _, points = parse(text)
    assert [p[0] for p in points] == ["Buona"] and count == 1
    assert skipped and skipped[0][0] == "Strana" and order in skipped[0][1]
    # a un registro l'ordine delle word non conta
    assert ebo.register_type("UINT16", order) == 1


def test_file_come_quello_importato_in_EBO():
    """Gli stessi punti analogici del file di prova che l'utente ha importato in EBO (TCP, slave 4,
    porta 503): tipo, registro, function code e gain uguali."""
    entries = [entry("INT16", 100, "Temperatura mandata", scale=0.1),
               entry("UINT16", 10, "Umidità"),
               entry("FLOAT32", 20, "Potenza attiva"),
               entry("UINT32", 30, "Energia", order="CDAB")]
    root, device, props, points = parse(export(entries)[0])
    assert root.get("Version") == "3.2.1.630" and root.get("ExportMode") == "Standard"
    meta = {child.tag: child.get("Value") for child in root.find("MetaInformation")}
    assert meta == {"ExportMode": "Standard", "RuntimeVersion": "3.2.1.630", "SourceVersion": "3.2.1.630",
                    "ServerFullPath": "/AS-P-Candioli"}
    assert device.get("TYPE") == "modbus.network.TCPDevice" and device.get("NAME") == SETTINGS["name"]
    assert props == {"DeviceAddress": "4", "IPAddress": "192.168.1.50", "IPPort": "503", "PollRegister": "100"}
    assert points == [
        ("Temperatura mandata", "modbus.point.AnalogInput",
         {"Gain": "0.1", "Offset": "0", "ReadFunctionCode": "3", "RegisterNumber": "100", "RegisterType": "2"}),
        ("Umidità", "modbus.point.AnalogInput",
         {"Gain": "1", "Offset": "0", "ReadFunctionCode": "3", "RegisterNumber": "10", "RegisterType": "1"}),
        ("Potenza attiva", "modbus.point.AnalogInput",
         {"Gain": "1", "Offset": "0", "ReadFunctionCode": "3", "RegisterNumber": "20", "RegisterType": "7"}),
        ("Energia", "modbus.point.AnalogInput",
         {"Gain": "1", "Offset": "0", "ReadFunctionCode": "3", "RegisterNumber": "30", "RegisterType": "4"}),
    ]


def test_input_registers_leggono_con_FC04():
    _, _, props, points = parse(export([entry("UINT16", 7, "Corrente", scale=0.1)], INPUT)[0])
    assert points[0][2]["ReadFunctionCode"] == "4"
    # anche il controllo del dispositivo legge un input register (il codice di partenza e' 03)
    assert props["PollRegister"] == "7" and props["PollCode"] == "4"


def test_uscite_scrivibili():
    entries = [entry("INT16", 200, "Setpoint", scale=0.1), entry("FLOAT32", 210, "Velocità")]
    _, _, _, points = parse(export(entries, outputs=True)[0])
    assert [(p[1], p[2]["WriteFunctionCode"]) for p in points] == [
        ("modbus.point.AnalogOutput", "6"), ("modbus.point.AnalogOutput", "16")]
    # gli input register non si scrivono: restano ingressi anche con l'opzione accesa
    _, _, _, points = parse(export(entries, INPUT, outputs=True)[0])
    assert {p[1] for p in points} == {"modbus.point.AnalogInput"}
    assert all("WriteFunctionCode" not in p[2] for p in points)


def test_seriale_e_seriale_MPX():
    entries = [entry("UINT16", 40, "Pump Diagnostic")]
    _, device, props, points = parse(export(entries, family="rtu")[0])
    assert device.get("TYPE") == "modbus.network.MasterDevice"
    assert props == {"DeviceAddress": "4", "PollRegister": "40"}                 # niente IP e porta
    assert points[0][1] == "modbus.point.AnalogInput"
    _, device, props, points = parse(export(entries, family="mpx")[0])
    assert device.get("TYPE") == "bacnet.mpx.modbus.MasterDevice"
    assert props == {"DeviceAddress": "4", "PollRegister": "40", "PollCode": "3"}  # come nelle esportazioni MPX
    assert points[0][1] == "bacnet.mpx.modbus.point.AnalogInput" and points[0][2]["BitMask"] == "0"
    # l'oggetto BACnet lo assegna EBO all'importazione
    assert "ForeignAddress" not in points[0][2] and "BACnetName" not in points[0][2]


def test_nomi_dei_punti():
    """Etichetta senza i nomi dei bit, unita' fra parentesi, niente '/', nomi tutti diversi."""
    entries = [entry("BITFIELD", 1, "Stato | 0=Marcia, 3=Guasto"),
               entry("FLOAT32", 2, "Tensione L1/N", unit="V"),
               entry("FLOAT32", 4, "Potenza (kW)", unit="kW"),
               entry("UINT16", 6, "Contatore"), entry("UINT16", 7, "contatore"),
               entry("UINT16", 8, "")]
    _, _, _, points = parse(export(entries)[0])
    assert [p[0] for p in points] == ["Stato", "Tensione L1-N (V)", "Potenza (kW)", "Contatore",
                                      "contatore (2)", "@8 UINT16"]
    assert points[0][2]["RegisterType"] == "1"                      # BITFIELD: registro intero


def test_testi_con_caratteri_speciali():
    """Nomi e descrizioni con <, & e virgolette restano XML valido e tornano uguali."""
    text, _, _ = export([entry("UINT16", 1, 'Valvola "A" & <B>')], name="UTA <1> & \"2\"",
                        description="Laboratori & uffici")
    _, device, _, points = parse(text)
    assert device.get("NAME") == 'UTA <1> & "2"' and device.get("DESCR") == "Laboratori & uffici"
    assert points[0][0] == 'Valvola "A" & <B>'


def test_gain_e_offset():
    _, _, _, points = parse(export([entry("INT16", 1, "T", scale=0.5, offset=-40)])[0])
    assert points[0][2]["Gain"] == "0.5" and points[0][2]["Offset"] == "-40"


@pytest.mark.parametrize("version", ["3.2.1.630", "6.0.4.90", "2024.1", "7.0.2.348"])
def test_qualsiasi_versione(version):
    root, _, _, _ = parse(export([entry("UINT16")], version=version)[0])
    assert root.get("Version") == version
    assert root.find("MetaInformation/RuntimeVersion").get("Value") == version


@pytest.mark.parametrize("changes,part", [
    ({"name": "  "}, "nome"), ({"slave": "0"}, "Slave"), ({"slave": "abc"}, "Slave"),
    ({"ip": ""}, "IP"), ({"port": "70000"}, "Porta"), ({"version": "tre"}, "Versione"),
    ({"version": ""}, "Versione"), ({"server": "AS-P"}, "Server"), ({"family": "knx"}, "dispositivo"),
])
def test_campi_controllati(changes, part):
    message = ebo.check_settings(dict(SETTINGS, **changes))
    assert part.lower() in message.lower()
    with pytest.raises(ValueError):
        export([entry("UINT16")], **changes)


def test_seriale_senza_ip():
    assert ebo.check_settings(dict(SETTINGS, family="rtu", ip="", port="")) == ""


def test_tabelle_di_bit_rifiutate():
    with pytest.raises(ValueError):
        ebo.export([entry("UINT16")], "Coils", SETTINGS)


def test_righe_come_windows():
    text, _, _ = export([entry("UINT16")])
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\r\n') and "\n" not in text.replace("\r\n", "")


# ------------------------------------------------------------------ Backend
def add(b, address, kind, label, order="ABCD", scale="1"):
    for key, value in (("address", str(address)), ("type", kind), ("order", order), ("label", label),
                       ("scale", scale), ("offset", "0"), ("unit", "")):
        b.setDecodeField(key, value)
    b.addDecodeEntry()


def test_backend_salva_e_ricorda(backend, tmp_path):
    add(backend, 100, "INT16", "Temperatura", scale="0.1")
    add(backend, 20, "FLOAT32", "Potenza")
    add(backend, 30, "FLOAT32", "Strana", order="BADC")
    settings = dict(SETTINGS, version="6.0.4.90", server="/AS-P-2", family="rtu")
    backend.exportEbo(str(tmp_path / "pompa"), HOLDING, settings)
    path = tmp_path / "pompa.xml"
    assert path.is_file()
    _, device, props, points = parse(path.read_text(encoding="utf-8"))
    assert device.get("TYPE") == "modbus.network.MasterDevice"
    assert [p[0] for p in points] == ["Temperatura", "Potenza"]
    assert logged(backend, "File EBO salvato: 2 punti", "success")
    assert logged(backend, "Strana non esportata", "warning")
    remembered = backend.eboSettings
    assert (remembered["version"], remembered["server"], remembered["family"]) == ("6.0.4.90", "/AS-P-2", "rtu")


def test_backend_rifiuta_senza_salvare(backend, tmp_path):
    backend.exportEbo(str(tmp_path / "vuota.xml"), HOLDING, SETTINGS)
    assert logged(backend, "la mappa è vuota", "warning")
    add(backend, 1, "UINT16", "A")
    backend.exportEbo(str(tmp_path / "x.xml"), HOLDING, dict(SETTINGS, version="x"))
    assert logged(backend, "File EBO non salvato: Versione", "error")
    assert backend.checkEbo(dict(SETTINGS, name="")) != "" and backend.checkEbo(SETTINGS) == ""
    add(backend, 2, "FLOAT32", "B", order="DCBA")
    backend.clearDecodeMap()
    add(backend, 2, "FLOAT32", "B", order="DCBA")
    backend.exportEbo(str(tmp_path / "y.xml"), HOLDING, SETTINGS)
    assert logged(backend, "nessuna voce si può esportare", "error")
    assert not (tmp_path / "x.xml").exists() and not (tmp_path / "y.xml").exists()
    assert not any("File EBO salvato" in m for m in messages(backend))


def test_backend_parte_dalla_connessione(backend):
    backend.setSetting("conn/host", "10.0.0.7")
    backend.setSetting("conn/port", "5020")
    backend.setSetting("conn/mode", "RTU")
    s = backend.eboSettings
    assert (s["ip"], s["port"], s["family"], s["version"], s["server"]) == ("10.0.0.7", "5020", "rtu", "3.2.1.630", "")


# ------------------------------------------------------------------ finestra
def test_dialogo_nella_lettura_registri(app, tmp_path, monkeypatch):
    from tests.finestra import click, close_window, go, named, open_window, own_errors, shot, texts, until
    ctx = open_window(tmp_path, monkeypatch)
    try:
        add(ctx.backend, 100, "INT16", "Temperatura mandata", scale="0.1")
        go(ctx, 2)
        assert until(lambda: texts(ctx, "Mappa"))
        click(ctx, texts(ctx, "Mappa")[0])           # il pannello della mappa, accanto alla tabella
        button = named(ctx, "mapExport")
        assert until(lambda: button.property("enabled"))
        # la riga dei comandi della mappa non esce dal pannello (prima c'erano CSV e LM a parte)
        panel = button.parentItem()
        right = button.mapToScene(QPointF(button.width(), 0)).x()
        assert right <= panel.mapToScene(QPointF(panel.width(), 0)).x() + 0.5
        click(ctx, button)
        entries = []
        assert until(lambda: entries.__setitem__(slice(None), texts(ctx, "Dispositivo Modbus per EBO…")) or entries)
        assert texts(ctx, "Mappa in CSV…") and texts(ctx, "Profilo Modbus LogicMachine…")
        click(ctx, entries[0])
        assert until(lambda: named(ctx, "eboName").isVisible())
        # tutto dentro il dialogo (le due scelte affiancate spingevano fuori Esporta)
        from PySide6.QtCore import QObject
        content = ctx.win.findChild(QObject, "eboDialog").property("contentItem")
        # si aspetta la condizione: sul runner Windows l'impaginazione del dialogo arriva tardi
        # (build 253: Esporta ancora dov'era prima che il dialogo prendesse la sua larghezza)
        def inside(name):
            item = named(ctx, name)
            edge = content.mapToScene(QPointF(content.width(), 0)).x()
            return item.mapToScene(QPointF(item.width(), 0)).x() <= edge + 0.5
        for name in ("eboNext", "eboFamily", "eboTable", "eboServer"):
            assert until(lambda: inside(name)), name
        # senza nome il dialogo lo dice e non chiede il file
        click(ctx, named(ctx, "eboNext"))
        error = named(ctx, "eboError")
        assert "nome" in error.property("text")
        shot(ctx, tmp_path / "ebo_dialogo.png")
        assert not own_errors(ctx), own_errors(ctx)
    finally:
        close_window(ctx)
