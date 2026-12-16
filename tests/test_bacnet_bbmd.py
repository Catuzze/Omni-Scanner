"""BBMD (7.5): tabelle BDT e FDT e iscrizione come Foreign Device.

Contro un BBMD finto su 127.0.0.1 (core/bacnet_bvll.py, FakeBbmd), che sa
fare anche il dispositivo che non e' un BBMD, il BBMD senza Foreign Device e
quello che risponde solo alla porta BACnet:
  - i rifiuti si spiegano, BDT e FDT si leggono ciascuna per conto suo;
  - la seconda prova dalla porta BACnet, se la prima non ha risposta;
  - la pagina Strumenti (frontend/bacnet_backend.py): tabelle legate al BBMD
    letto, BDT cambiata in una copia e scritta tutta insieme;
  - l'iscrizione come Foreign Device dalla barra: riuscita, rifiutata o senza
    risposta, e il Who-Is che dice perche' non trova niente.
"""
import os
import re
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import bacnet as bn  # noqa: E402
from core import bacnet_bvll as bvll  # noqa: E402

ALL = bvll.ALL_ONES


def free_port():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


@pytest.fixture
def fakes():
    made = []

    def make(**kw):
        fake = bvll.FakeBbmd(**kw)
        made.append(fake)
        return fake

    yield make
    for fake in made:
        fake.close()


# ------------------------------------------------------------------ protocollo (core)
def test_rifiuti_spiegati(fakes):
    device = fakes(bbmd=False)
    with pytest.raises(bvll.BvllError, match="non è un BBMD") as info:
        bvll.read_bdt(device.address, 1)
    assert info.value.category == "refused" and info.value.code == 0x0020
    only_bdt = fakes(bdt=[("192.168.1.1", 47808, ALL)], foreign=False)
    assert bvll.read_bdt(only_bdt.address, 1) == [{"address": "192.168.1.1:47808", "mask": ALL}]
    with pytest.raises(bvll.BvllError, match="non accetta Foreign Device"):
        bvll.read_fdt(only_bdt.address, 1)
    only_bdt.read_only = True
    with pytest.raises(bvll.BvllError, match="programma di configurazione"):
        bvll.write_bdt(only_bdt.address, [{"address": "192.168.1.1"}])
    with pytest.raises(bvll.BvllError, match="non è più nella FDT"):
        bvll.delete_fdt_entry(fakes().address, "10.0.0.9")


def test_seconda_prova_dalla_porta_bacnet(fakes):
    port = free_port()
    fake = fakes(bdt=[("10.1.1.1", 47808, ALL)], answer_port=port)
    with pytest.raises(bvll.BvllError, match="nessuna risposta .*inviato dalla porta") as info:
        bvll.read_bdt(fake.address, 0.4)
    assert info.value.category == "timeout"
    assert bvll.read_bdt(fake.address, 0.4, fallback_port=port) == [{"address": "10.1.1.1:47808", "mask": ALL}]
    assert fake.requests[-1] == (bvll.READ_BDT, port)
    busy = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)       # porta gia' presa: niente seconda prova
    busy.bind(("", port))
    try:
        with pytest.raises(bvll.BvllError) as info:
            bvll.read_bdt(fake.address, 0.4, fallback_port=port)
        used = re.search(r"inviato dalla porta ([0-9, ]+)\)", info.value.message).group(1).split(", ")
        assert len(used) == 1 and used[0] != str(port)
    finally:
        busy.close()


def test_porta_chiusa_su_windows():
    """Windows segnala l'ICMP 'porta chiusa' con ConnectionResetError sulla presa UDP."""
    class Closed:
        def settimeout(self, _):
            pass

        def sendto(self, *_):
            pass

        def recvfrom(self, _):
            raise ConnectionResetError(10054, "reset")

    with pytest.raises(bvll.BvllError, match="porta UDP è chiusa") as info:
        bvll._wait(Closed(), "10.0.0.1", b"", ("10.0.0.1", 47808), bvll.READ_BDT_ACK, 1, True)
    assert info.value.category == "timeout"


def test_voci_della_bdt():
    assert bvll.check_entry(" 192.168.2.1 ") == {"address": "192.168.2.1:47808", "mask": ALL}
    assert bvll.check_entry("192.168.2.1:47809", "255.255.255.0") == {"address": "192.168.2.1:47809",
                                                                      "mask": "255.255.255.0"}
    for address, mask in (("192.168.2", ""), ("abc", ""), ("192.168.2.1:0", ""), ("192.168.2.1", "255.255.0")):
        with pytest.raises(bvll.BvllError):
            bvll.check_entry(address, mask)
    assert bvll.forwarding("192.168.2.1:47808", ALL) == "diretto al BBMD"
    assert bvll.forwarding("192.168.2.1:47808", "255.255.255.0") == "broadcast a 192.168.2.255"
    assert bvll.forwarding("10.4.0.1:47808", "255.255.0.0") == "broadcast a 10.4.255.255"
    assert (bvll.remaining_text(275), bvll.remaining_text(3725), bvll.remaining_text(-3)) == ("4:35", "1:02:05", "0:00")
    assert bvll.endpoint("10.0.0.1") == "10.0.0.1:47808"


# ------------------------------------------------------------------ iscrizione come Foreign Device (motore)
@pytest.mark.parametrize("kw, expected", [({}, 0), ({"foreign": False}, 0x0030), ({"bbmd": False}, 0x0030)])
def test_iscrizione_foreign_device(fakes, kw, expected):
    fake = fakes(**kw)
    engine = bn.BacnetEngine()
    port = free_port()
    engine.start_ip("127.0.0.1/8", port, bbmd=fake.address, timeout_s=0.5)
    try:
        assert engine.bbmd == fake.address and engine.endpoint.endswith(f"via BBMD {fake.address}")
        assert engine.foreign_registration(3) == expected
        if expected == 0:
            assert ("127.0.0.1", port) in [(ip, p) for ip, p, _, _ in fake.fdt]
    finally:
        engine.stop()
    assert engine.bbmd == "" and engine.foreign_registration() is None


def test_iscrizione_senza_risposta():
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", free_port(), bbmd=f"127.0.0.1:{free_port()}", timeout_s=0.5)
    try:
        started = time.monotonic()
        assert engine.foreign_registration(0.6) == -1
        assert time.monotonic() - started < 2
    finally:
        engine.stop()


# ------------------------------------------------------------------ pagina Strumenti e barra (backend)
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
    QCoreApplication.setApplicationName("test_bacnet_bbmd")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def b(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    backend.bacnet.engine.timeout_s = 0.3           # tempi brevi: il BBMD finto risponde subito
    yield backend.bacnet
    backend.shutdown()
    QCoreApplication.processEvents()


def read(b, address):
    b.setField("bbmdAddress", address)
    b.readBbmd()
    assert wait_for(lambda: b.bbmdInfo["target"] and not b.bbmdInfo["busy"])
    return b.bbmdInfo


def test_pagina_leggi_modifica_e_scrivi(b, fakes):
    fake = fakes(fdt=[("10.0.0.9", 47808, 300, 120)])
    host, port = fake.address.split(":")
    fake.bdt = [(host, int(port), ALL), ("192.168.2.1", 47808, "255.255.255.0")]
    assert b.bbmdInfo["bdt"] == "idle" and b.bdt.count == 0          # "non letta", non "vuota"
    info = read(b, fake.address)
    assert (info["bdt"], info["bdtText"], info["fdt"], info["fdtText"]) == ("ok", "2 voci", "ok", "1 voce")
    assert info["readAt"] and b.toolText["bbmd"] == f"BBMD {fake.address}: BDT 2 voci, FDT 1 voce"
    assert b.bdt.get(0)["note"] == "questo BBMD" and b.bdt.get(0)["forward"] == "diretto al BBMD"
    assert b.bdt.get(1)["forward"] == "broadcast a 192.168.2.255"
    assert (b.fdt.get(0)["ttl"], b.fdt.get(0)["remaining"]) == ("300 s", "2:00")

    assert b.addBdtEntry("192.168.9.1", "") == "Prima premi Modifica"   # la BDT si cambia solo in modifica
    b.editBdt()
    assert b.bbmdInfo["editing"] and b.bbmdInfo["changes"] == "Nessuna modifica ancora"
    assert "non valido" in b.addBdtEntry("192.168.9", "")
    assert b.addBdtEntry("192.168.9.1", "") == ""
    assert b.addBdtEntry("192.168.9.1:47808", "") == "192.168.9.1:47808 è già nella tabella"
    b.removeBdtEntry(1)
    assert b.bbmdInfo["changes"] == "Da scrivere nel BBMD: 1 voce aggiunta, 1 voce tolta"
    assert [r["address"] for r in b.bdt.items] == [fake.address, "192.168.9.1:47808"]
    assert b.bdt.get(1)["note"] == "da scrivere"
    assert fake.bdt[1][0] == "192.168.2.1"                        # niente e' ancora partito
    review = b.bdtReview()
    assert "La tabella diventa di 2 voci" in review["text"] and "manca questo BBMD" not in review["text"]
    b.writeBdt()
    assert wait_for(lambda: not b.bbmdInfo["busy"])
    assert not b.bbmdInfo["editing"] and b.toolText["bbmd"] == f"BBMD {fake.address}: BDT scritta (2 voci)"
    assert fake.bdt == [(host, int(port), ALL), ("192.168.9.1", 47808, ALL)]

    b.editBdt()                                                    # senza se stesso: avviso, poi Annulla
    b.removeBdtEntry(0)
    assert "manca questo BBMD" in b.bdtReview()["text"]
    b.cancelBdt()
    assert not b.bbmdInfo["editing"] and b.bdt.count == 2

    b.deleteFdtEntry(0)
    assert wait_for(lambda: not b.bbmdInfo["busy"])
    assert b.fdt.count == 0 and b.bbmdInfo["fdtText"] == "0 voci" and fake.fdt == []

    b.setField("bbmdAddress", "10.9.9.9")                          # altro BBMD: le tabelle di prima spariscono
    assert b.bdt.count == 0 and b.bbmdInfo["target"] == "" and b.bbmdInfo["bdt"] == "idle"
    b.editBdt()
    b.writeBdt()
    assert not b.bbmdInfo["editing"] and not b.bbmdInfo["busy"]


def test_pagina_bbmd_senza_foreign_device_e_non_bbmd(b, fakes):
    info = read(b, fakes(bdt=[("192.168.1.1", 47808, ALL)], foreign=False).address)
    assert info["bdt"] == "ok" and info["fdt"] == "error" and "non accetta Foreign Device" in info["fdtText"]
    assert b.bdt.count == 1 and b.toolText["bbmd"].endswith("BDT 1 voce, FDT rifiutata")
    info = read(b, fakes(bbmd=False).address)
    assert info["bdt"] == "error" and "non è un BBMD" in info["bdtText"] and info["fdt"] == "error"
    assert b.bdt.count == 0 and b.fdt.count == 0
    silent = fakes()
    silent.close()
    b.engine.timeout_s = 0.2
    info = read(b, silent.address)
    # Linux non dice niente; Windows riceve l'ICMP "porta chiusa" (ConnectionResetError)
    silence = ("nessuna risposta", "porta UDP è chiusa")
    assert info["bdt"] == info["fdt"] == "error" and info["bdtText"] == info["fdtText"]
    assert any(text in info["bdtText"] for text in silence), info["bdtText"]
    assert b.toolText["bbmd"] == f"BBMD {silent.address}: {info['bdtText']}"
    b.setField("bbmdAddress", "192.168.1")
    b.readBbmd()
    assert "non valido" in b.toolText["bbmd"] and b.bbmdInfo["target"] == ""


def test_barra_iscrizione_e_who_is(b, fakes):
    b.setField("interface", "127.0.0.1/8")
    b.setField("port", str(free_port()))
    b.setField("whoWait", "0.5")
    for fake, status, tone in ((fakes(), "Iscritto al BBMD", "success"),
                               (fakes(foreign=False), "BBMD: iscrizione rifiutata", "danger")):
        b.setField("bbmd", fake.address)
        b.start()
        assert wait_for(lambda: b.running)
        assert wait_for(lambda: b.foreignStatus == status and b.foreignTone == tone)
        if tone == "danger":
            b.discover()
            assert wait_for(lambda: not b.discovering)
            assert "l'iscrizione al BBMD" in b.discoveryPhase and "non accetta Foreign Device" in b.discoveryPhase
        b.stop()
        assert wait_for(lambda: b.state == "stopped")
        assert b.foreignStatus == ""


def test_barra_bbmd_che_risponde_tardi(b, fakes):
    """Il BBMD tace all'avvio e risponde dopo: la pastiglia passa da 'nessuna risposta' a iscritto."""
    fake = fakes()
    fake.mute = True                        # per ora non risponde a niente
    b.setField("interface", "127.0.0.1/8")
    b.setField("port", str(free_port()))
    b.setField("bbmd", fake.address)
    b.start()
    try:
        assert wait_for(lambda: b.running)
        assert wait_for(lambda: b.foreignStatus == "BBMD: nessuna risposta", 8)
        fake.mute = False                   # adesso risponde: BACpypes3 riprova entro 5 s
        assert wait_for(lambda: b.foreignStatus == "Iscritto al BBMD", 12)
    finally:
        b.stop()
        assert wait_for(lambda: b.state == "stopped")


def test_registrazione_controllata_anche_dopo_il_successo(b, fakes, monkeypatch):
    fake = fakes()
    b.setField("interface", "127.0.0.1/8")
    b.setField("port", str(free_port()))
    b.setField("bbmd", fake.address)
    b.start()
    assert wait_for(lambda: b.foreignTone == "success")
    assert "Cerca i dispositivi" in b.foreignDetail
    assert wait_for(lambda: b._fd_poll_app is None)
    monkeypatch.setattr(b.engine, "foreign_registration", lambda wait: -1)
    b._poll_foreign()
    assert wait_for(lambda: b.foreignTone == "warning")
    assert "Registrazione non confermata" in b.foreignDetail
    monkeypatch.setattr(b.engine, "foreign_registration", lambda wait: 0)
    b._poll_foreign()
    assert wait_for(lambda: b.foreignTone == "success")


def test_risultato_vecchia_sessione_non_cambia_la_nuova(b):
    old, current = object(), object()
    b._state, b.engine.bbmd, b.engine.app = "running", "10.0.0.1:47808", current
    b._fd_poll_app, b._fd_code = current, 0
    try:
        b._foreign_polled(old, b.engine.bbmd, -1)
        assert b._fd_code == 0 and b._fd_poll_app is current
    finally:
        b._state, b.engine.bbmd, b.engine.app = "stopped", "", None


def test_prova_guidata_cerca_in_broadcast_senza_cambiare_i_filtri(b, fakes, monkeypatch):
    fake = fakes()
    b.setField("interface", "127.0.0.1/8")
    b.setField("port", str(free_port()))
    b.setField("bbmd", fake.address)
    b.setField("whoAddress", "192.168.1.99")
    b.setField("whoLow", "100")
    b.setField("whoHigh", "200")
    b.start()
    assert wait_for(lambda: b.foreignTone == "success")
    calls = []
    monkeypatch.setattr(b.engine, "who_is", lambda *args: calls.append(args) or [])
    b.discoverViaBbmd()
    assert wait_for(lambda: calls and not b.discovering)
    assert calls[0][:3] == (None, None, None)
    assert b.fields["whoAddress"] == "192.168.1.99"
    assert b.fields["whoLow"] == "100" and b.fields["whoHigh"] == "200"


@pytest.mark.parametrize("address", ["2001:5", "192.168.1.1:0", "192.168.1.1:65536"])
def test_bbmd_richiede_endpoint_ipv4(address):
    engine = bn.BacnetEngine()
    with pytest.raises(bn.BacnetError, match="non valido"):
        engine.start_ip("127.0.0.1/8", free_port(), bbmd=address)
    assert not engine.running
