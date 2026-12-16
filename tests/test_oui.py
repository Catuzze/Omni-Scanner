"""Produttore dal MAC (core/oui.py) e file dei produttori (core/oui.tsv.gz, tools/oui_genera.py).

I produttori "noti" qui sotto sono stati controllati sui CSV del registro IEEE scaricati
(oui.csv, mam.csv, oui36.csv, iab.csv), non scritti a memoria; il nome atteso e' quello del
registro dopo la pulizia di oui_genera.clean_name (per esempio "Siemens AG," -> "Siemens").
"""
import gzip
import importlib
import sys
import threading
from pathlib import Path

import pytest

from core import oui

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import oui_genera  # noqa: E402


@pytest.fixture
def data_file(tmp_path, monkeypatch):
    """Un file dei produttori di prova al posto di quello vero."""
    def make(lines, name="oui.tsv.gz"):
        path = tmp_path / name
        with gzip.open(path, "wt", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")
        monkeypatch.setattr(oui, "DATA", path)
        oui._reset()
        return path
    yield make
    oui._reset()


@pytest.fixture(autouse=True)
def _real_file_after():
    yield
    oui._reset()


# ----------------------------------------------------------------- formati
@pytest.mark.parametrize("mac", [
    "00:1B:1B:12:34:56", "00-1B-1B-12-34-56", "001b.1b12.3456", "001B1B123456",
    "00:1b:1b:12:34:56", "  00:1b:1b:12:34:56\n", "0:1b:1b:12:34:56", bytes.fromhex("001b1b123456"),
])
def test_formati_diversi_stesso_produttore(mac):
    assert oui.normalize(mac) == "00:1B:1B:12:34:56"
    assert oui.vendor(mac) == "Siemens"
    assert oui.describe(mac) == {"vendor": "Siemens", "kind": "globale"}


@pytest.mark.parametrize("mac", [
    "", "   ", None, 123, "00:1B:1B:12:34", "00:1B:1B:12:34:56:78", "00:1B-1B:12:34:56",
    "001B.1B12.34", "001B1B12345", "001B1B1234567", "00:1B:1B:12:34:5G", "001B1B12345Z",
    "00::1B:1B:12:34", "000:1B:1B:12:34:56", b"\x00\x1b\x1b", "00 1B 1B 12 34 56",
])
def test_mac_non_validi(mac):
    assert oui.normalize(mac) == ""
    assert oui.vendor(mac) == ""
    assert oui.describe(mac) == {"vendor": "", "kind": ""}


def test_mac_tutto_zero_non_e_una_scheda():
    assert oui.normalize("00:00:00:00:00:00") == "00:00:00:00:00:00"
    assert oui.describe("00:00:00:00:00:00") == {"vendor": "", "kind": ""}


# ----------------------------------------------------------------- tipi di indirizzo
def test_broadcast():
    assert oui.describe("ff:ff:ff:ff:ff:ff") == {"vendor": "", "kind": "broadcast"}
    assert oui.describe("FFFF.FFFF.FFFF") == {"vendor": "", "kind": "broadcast"}


def test_amministrato_localmente_senza_produttore():
    assert oui.describe("02:11:22:33:44:55") == {"vendor": "", "kind": "locale"}
    # MAC casuale tipico di un telefono (secondo carattere 2, 6, A o E)
    for mac in ("DA:A1:19:00:00:01", "3E:22:33:44:55:66", "f6:00:00:00:00:01"):
        assert oui.describe(mac) == {"vendor": "", "kind": "locale"}
    # il registro ha ancora blocchi storici con il bit locale (02-07-01): non si usano
    assert "020701" in oui._load()
    assert oui.describe("02:07:01:00:00:01") == {"vendor": "", "kind": "locale"}


def test_multicast_con_il_produttore_del_blocco():
    assert oui.describe("01:00:5E:00:00:FB") == {"vendor": "ICANN, IANA Department", "kind": "multicast"}
    assert oui.describe("01:80:C2:00:00:00") == {"vendor": "IEEE 802.1 Working Group", "kind": "multicast"}
    assert oui.describe("01:00:0C:CC:CC:CC") == {"vendor": "Cisco Systems", "kind": "multicast"}
    # multicast IPv6: 33-33 e' anche locale, nessun produttore
    assert oui.describe("33:33:00:00:00:01") == {"vendor": "", "kind": "multicast"}


# ----------------------------------------------------------------- prefisso piu' lungo
def test_vince_il_prefisso_piu_lungo(data_file):
    data_file(["# prova", "00AA11\tGrande", "00AA11D\tMedio", "00AA11DEF\tPiccolo",
               "00AA22\tAltro", "", "riga senza tab", "XYZ123\tNon esadecimale",
               "00AA3\tLunghezza sbagliata"])
    assert oui.vendor("00:AA:11:DE:F0:01") == "Piccolo"     # 36 bit
    assert oui.vendor("00:AA:11:DE:00:01") == "Medio"       # 28 bit
    assert oui.vendor("00:AA:11:D0:00:01") == "Medio"
    assert oui.vendor("00:AA:11:C0:00:01") == "Grande"      # 24 bit
    assert oui.vendor("00:AA:22:00:00:00") == "Altro"
    assert oui.vendor("00:AA:33:00:00:00") == ""
    assert oui.count() == 4


def test_prefisso_piu_lungo_sul_file_vero():
    # 6C-2A-DF e 00-50-C2 sono blocchi grandi della IEEE divisi fra altri: non sono nel file
    table = oui._load()
    assert "6C2ADF" not in table and "0050C2" not in table and "70B3D5" not in table
    assert oui.vendor("6C:2A:DF:31:22:33") == "Johnson Controls IR, Sabroe Controls"   # MA-M
    assert oui.vendor("00:1B:C5:00:01:23") == "Converging Systems"                      # MA-S 001BC5000
    assert oui.vendor("00:1B:C5:00:11:23") == "OpenRB.com, Direct SIA"                  # MA-S 001BC5001
    assert oui.vendor("00:50:C2:AF:01:23") == "Fr. Sauter"                              # IAB


@pytest.mark.parametrize("mac, name", [
    ("00:00:0C:01:02:03", "Cisco Systems"),            # "Cisco Systems, Inc"
    ("00:1B:1B:01:02:03", "Siemens"),                  # "Siemens AG,"
    ("00:01:05:01:02:03", "Beckhoff Automation"),      # "Beckhoff Automation GmbH"
    ("00:30:DE:01:02:03", "WAGO Kontakttechnik"),      # "WAGO Kontakttechnik GmbH"
    ("00:A0:45:01:02:03", "Phoenix Contact"),          # "Phoenix Contact GmbH & Co. KG"
    ("B8:27:EB:01:02:03", "Raspberry Pi Foundation"),  # nessuna forma societaria
])
def test_produttori_noti_dal_registro(mac, name):
    assert oui.vendor(mac) == name


# ----------------------------------------------------------------- file mancante o rovinato
def test_file_mancante_non_rompe_niente(tmp_path, monkeypatch):
    monkeypatch.setattr(oui, "DATA", tmp_path / "manca.tsv.gz")
    oui._reset()
    assert not oui.available() and oui.count() == 0
    assert oui.vendor("00:1B:1B:12:34:56") == ""
    assert oui.describe("00:1B:1B:12:34:56") == {"vendor": "", "kind": "globale"}
    assert oui.describe("02:00:00:00:00:01")["kind"] == "locale"


def test_file_rovinato_non_rompe_niente(tmp_path, monkeypatch):
    for content in (b"non e' gzip", gzip.compress(b"001B1B\t\xff\xfe testo non utf-8 \xc3\n"),
                    gzip.compress("001B1B\tSiemens\n".encode("utf-8"))[:-6]):
        path = tmp_path / "rovinato.tsv.gz"
        path.write_bytes(content)
        monkeypatch.setattr(oui, "DATA", path)
        oui._reset()
        assert oui.vendor("00:1B:1B:12:34:56") == ""
        assert oui.describe("00:1B:1B:12:34:56")["kind"] == "globale"


def test_percorso_dentro_l_exe(tmp_path, monkeypatch):
    """Nell'exe i file stanno sotto sys._MEIPASS: lo .spec mette il file in core/."""
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    try:
        importlib.reload(oui)
        assert oui.DATA == tmp_path / "core" / "oui.tsv.gz"
    finally:
        monkeypatch.undo()
        importlib.reload(oui)
    assert oui.DATA == ROOT / "core" / "oui.tsv.gz"


# ----------------------------------------------------------------- thread
def test_ready_non_legge_il_file(monkeypatch):
    """ready() dice se l'elenco e' in memoria senza leggerlo: lo usa chi sta sul thread
    dell'interfaccia (dettaglio della Cattura, Scanner IP) e fa leggere il file in un thread."""
    calls = []
    real = oui._read
    monkeypatch.setattr(oui, "_read", lambda path: calls.append(path) or real(path))
    oui._reset()
    assert oui.ready() is False and calls == []
    assert oui.available() and oui.ready() is True and len(calls) == 1


def test_caricato_una_volta_con_thread_concorrenti(monkeypatch):
    calls = []
    real = oui._read

    def counted(path):
        calls.append(threading.get_ident())
        return real(path)

    monkeypatch.setattr(oui, "_read", counted)
    oui._reset()
    start = threading.Barrier(16)
    results, errors = [], []

    def work():
        try:
            start.wait()
            for _ in range(50):
                results.append((oui.vendor("00:1B:1B:12:34:56"), oui.describe("B8-27-EB-00-00-01")["vendor"]))
        except Exception as exc:     # pragma: no cover - finisce nell'assert sotto
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors
    assert len(calls) == 1
    assert len(results) == 16 * 50
    assert set(results) == {("Siemens", "Raspberry Pi Foundation")}


# ----------------------------------------------------------------- file dei produttori
def test_file_vero_ordinato_e_completo():
    lines = gzip.decompress(oui.DATA.read_bytes()).decode("utf-8").splitlines()
    assert lines[0].startswith("# ") and "IEEE Registration Authority" in lines[0]
    rows = [line.split("\t") for line in lines[1:]]
    assert all(len(r) == 2 and r[1] and r[1] == r[1].strip() for r in rows)
    prefixes = [r[0] for r in rows]
    assert prefixes == sorted(prefixes) and len(set(prefixes)) == len(prefixes)
    assert {len(p) for p in prefixes} == {6, 7, 9}
    assert all(set(p) <= set("0123456789ABCDEF") for p in prefixes)
    assert len(prefixes) > 50000 and oui.count() == len(prefixes)
    assert not any(r[1].casefold() == "private" for r in rows)


def test_file_compresso_senza_data():
    raw = oui.DATA.read_bytes()
    assert raw[:3] == b"\x1f\x8b\x08"
    assert raw[3] == 0                     # nessun nome di file nell'intestazione
    assert raw[4:8] == b"\0\0\0\0"         # mtime 0


def test_generatore_stessi_dati_stessi_byte(tmp_path):
    regs = {"MA-L": [("001B1B", "Siemens AG,"), ("080030", "CERN"), ("080030", "NETWORK RESEARCH CORPORATION"),
                     ("70B3D5", "IEEE Registration Authority"), ("00C0E4", "  SIEMENS   BUILDING ")],
            "MA-S": [("70B3D59F3", "IEEE Registration Authority"), ("001BC5000", "Converging Systems Inc.")]}
    lines = oui_genera.build(regs)
    assert lines == ["001B1B\tSiemens", "001BC5000\tConverging Systems", "00C0E4\tSIEMENS BUILDING",
                     "080030\tCERN / NETWORK RESEARCH", "70B3D59F3\tIEEE Registration Authority"]
    a, b = tmp_path / "a.gz", tmp_path / "b.gz"
    oui_genera.write(lines, {"MA-L": 5, "MA-S": 2}, a)
    oui_genera.write(list(lines), {"MA-L": 5, "MA-S": 2}, b)
    assert a.read_bytes() == b.read_bytes()
    assert not (tmp_path / "a.gz.tmp").exists()


@pytest.mark.parametrize("raw, clean", [
    ("Cisco Systems, Inc", "Cisco Systems"),
    ("Siemens AG,", "Siemens"),
    ("Phoenix Contact GmbH & Co. KG", "Phoenix Contact"),
    ("Adolf Nissen Elektrobau GmbH + Co. KG", "Adolf Nissen Elektrobau"),
    ("Hon Hai Precision Ind. Co.,Ltd.", "Hon Hai Precision Ind."),
    ("SHEN ZHEN YINGJIACHUANG ELECTRONICS TECHNOLOGY CO.,LTD.", "SHEN ZHEN YINGJIACHUANG ELECTRONICS TECHNOLOGY"),
    ("SIRTI S.p.A.", "SIRTI"),
    ("ASCS Sp. z o.o.", "ASCS"),
    ("G.i.N. mbH", "G.i.N."),
    ("COMMISSARIAT A L`ENERGIE ATOM.", "COMMISSARIAT A L`ENERGIE ATOM."),   # niente da togliere
    ("S.A. SISTEL", "S.A. SISTEL"),                                         # forma solo in fondo
    ("Intel Corporate", "Intel Corporate"),
    ("Raspberry Pi Foundation", "Raspberry Pi Foundation"),
    ("  Molti   spazi \t qui  ", "Molti spazi qui"),
    ("Inc.", "Inc."),                                                       # resterebbe vuoto
    ("A Co.", "A Co."),                                                     # una lettera sola
])
def test_pulizia_dei_nomi(raw, clean):
    assert oui_genera.clean_name(raw) == clean


def test_generatore_rifiuta_un_file_che_non_e_il_registro():
    with pytest.raises(ValueError):
        oui_genera.parse("<html>Request Rejected</html>", "MA-L", 6)
    header = "Registry,Assignment,Organization Name,Organization Address\n"
    with pytest.raises(ValueError):
        oui_genera.parse(header + "MA-L,001B1,Corto,Via\n", "MA-L", 6)
    with pytest.raises(ValueError):          # troppo poche righe: download a meta'
        oui_genera.parse(header + "MA-L,001B1B,\"Siemens AG,\",Via\n", "MA-L", 6)
