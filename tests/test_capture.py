"""Cattura dei pacchetti (7.4): dissettore, filtro, file PCAP e view-model.

I pacchetti si costruiscono a mano, byte per byte: nessuna cattura vera
(servirebbero Npcap o l'amministratore), nessun pacchetto sulla rete.
"""
import socket
import struct
import sys
import time

import pytest

from core import capture, dissect
from core.capture import CaptureError
from core.dissect import LINKTYPE_ETHERNET, LINKTYPE_RAW
from core.packet_filter import compile_filter
from tools.cattura_demo import (ERROR, I_AM, PC, PLC, READ_ACK, READ_PROPERTY, ROUTER, WHO_IS, WRITE_PROPERTY, arp,
                                demo_packets, dhcp_request, dns_response, eth, frame_tcp, frame_udp, ipv4, mbap, udp)


# ------------------------------------------------------------------ dissettore
def test_arp_chi_ha_e_risposta():
    p = dissect.dissect(arp(1, PC, "192.168.1.10", "00:00:00:00:00:00", "192.168.1.1"))
    assert p.protocol == "ARP" and p.key == "arp"
    assert p.info == "Chi ha 192.168.1.1? Rispondere a 192.168.1.10"
    assert p.learn == [("192.168.1.10", PC, "", True)]          # chi e' cercato non e' un dispositivo
    assert {"192.168.1.10", "192.168.1.1"} <= p.addrs
    reply = dissect.dissect(arp(2, ROUTER, "192.168.1.1", PC, "192.168.1.10"))
    assert reply.info == f"192.168.1.1 è a {ROUTER}"
    probe = dissect.dissect(arp(1, PC, "0.0.0.0", "00:00:00:00:00:00", "192.168.1.77"))
    assert probe.learn == [] and "Sonda" in probe.info


def test_tcp_e_modbus():
    syn = dissect.dissect(frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, flags=0x02))
    assert syn.protocol == "TCP" and syn.info == "50123 → 502 [SYN] Win=64240 Len=0"
    assert syn.fields["tcp.dstport"] == 502 and syn.fields["ip.ttl"] == 64
    request = dissect.dissect(frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502,
                                        mbap(7, 1, struct.pack("!BHH", 3, 0, 10))))
    assert request.protocol == "Modbus/TCP" and request.tone == "ot"
    assert request.info == "Lettura holding register, unità 1: offset 0, quantità 10 [FC03, T7]"
    response = dissect.dissect(frame_tcp("192.168.1.20", "192.168.1.10", 502, 50123,
                                         mbap(7, 1, bytes([3, 6]) + struct.pack("!3H", 215, 0, 65535))))
    assert response.info == "Risposta a lettura holding register, unità 1: 3 registri = 215, 0, 65535 [FC03, T7]"
    exception = dissect.dissect(frame_tcp("192.168.1.20", "192.168.1.10", 502, 50123, mbap(8, 1, bytes([0x83, 2]))))
    assert exception.tone == "error" and exception.fields["modbus.exception"] == 2
    assert exception.info.startswith("Eccezione 02, unità 1, lettura holding register: indirizzo non presente")
    write = dissect.dissect(frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502,
                                      mbap(9, 5, struct.pack("!BHH", 5, 12, 0xFF00))))
    assert write.info == "Scrittura coil, unità 5: offset 12 = ON [FC05, T9]"


def test_bacnet():
    who = dissect.dissect(frame_udp("192.168.1.10", "192.168.1.255", 47808, 47808, WHO_IS))
    assert who.protocol == "BACnet" and who.info == "Who-Is" and who.fields["bacnet.dnet"] == 0xFFFF
    iam = dissect.dissect(frame_udp("192.168.1.30", "192.168.1.255", 47808, 47808, I_AM, smac=PLC))
    assert iam.info == "I-Am device,1001, vendor 15" and iam.fields["bacnet.instance"] == 1001
    assert ("192.168.1.30", "", "device,1001", False) in iam.learn
    read = dissect.dissect(frame_udp("192.168.1.10", "192.168.1.30", 47808, 47808, READ_PROPERTY, dmac=PLC))
    assert read.info == "ReadProperty [5] analog-input,1 present-value" and read.fields["bacnet.invoke"] == 5
    ack = dissect.dissect(frame_udp("192.168.1.30", "192.168.1.10", 47808, 47808, READ_ACK, smac=PLC, dmac=PC))
    assert ack.info == "ReadProperty ACK [5] analog-input,1 present-value = 21.5"
    write = dissect.dissect(frame_udp("192.168.1.10", "192.168.1.30", 47808, 47808, WRITE_PROPERTY, dmac=PLC))
    assert write.info == "WriteProperty [6] analog-value,2 present-value = 50 (priorità 8)"
    error = dissect.dissect(frame_udp("192.168.1.30", "192.168.1.10", 47808, 47808, ERROR, smac=PLC, dmac=PC))
    assert error.tone == "error" and error.info == "Error ReadProperty [6] object: unknown-object"


def test_dns_dhcp_icmp():
    dns = dissect.dissect(frame_udp("192.168.1.1", "192.168.1.10", 53, 53000, dns_response(), smac=ROUTER, dmac=PC))
    assert dns.protocol == "DNS"
    assert dns.info == "Risposta 0x1234 A example.com A 93.184.216.34"
    assert dns.fields["dns.qry.name"] == "example.com"
    dhcp = dissect.dissect(dhcp_request())
    assert dhcp.protocol == "DHCP" and dhcp.info == "DHCP Request - transazione 0xdeadbeef (plc01) 192.168.1.50"
    assert ("192.168.1.50", PLC, "plc01", False) in dhcp.learn
    ping = dissect.dissect(eth(PLC, PC, 0x0800, ipv4("192.168.1.10", "192.168.1.20", 1,
                                                     struct.pack("!BBHHH", 8, 0, 0, 1, 12))))
    assert ping.info == "Echo (ping) richiesta id=0x0001, seq=12, ttl=64"
    original = ipv4("192.168.1.10", "192.168.1.5", 17, udp(47808, 47808, b""))[:28]
    unreachable = dissect.dissect(eth(PC, ROUTER, 0x0800, ipv4("192.168.1.1", "192.168.1.10", 1,
                                                               struct.pack("!BBHI", 3, 3, 0, 0) + original)))
    assert unreachable.tone == "warning"
    assert unreachable.info == "Destinazione irraggiungibile (porta irraggiungibile) per 192.168.1.5 UDP 47808"


def test_la_cattura_di_prova_si_riconosce_tutta():
    """tools/cattura_demo.py: ogni pacchetto ha il suo protocollo, niente di troncato."""
    found = [dissect.dissect(data) for _ts, data, _n, _link in demo_packets()]
    assert [p.protocol for p in found] == (["ARP"] * 2 + ["TCP"] * 3 + ["Modbus/TCP"] * 6 + ["BACnet"] * 6
                                           + ["DHCP", "DNS", "ICMP", "ICMP", "TLS"])
    assert not any("troncato" in p.info for p in found)
    assert found[-1].info == "Client Hello (SNI=update.example.com)" and found[-1].fields["tls.sni"] == "update.example.com"


def test_troncato_non_solleva_e_ip_senza_ethernet():
    full = frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(1, 1, struct.pack("!BHH", 3, 0, 1)))
    for cut in (5, 14, 20, 30, 40, 54, 60):
        p = dissect.dissect(full[:cut])
        assert p.protocol                                            # sempre qualcosa da mostrare
    assert "[troncato o malformato]" in dissect.dissect(full[:30]).info
    raw = dissect.dissect(full[14:], LINKTYPE_RAW)                   # socket raw: niente Ethernet
    assert raw.protocol == "Modbus/TCP" and raw.src == "192.168.1.10" and "eth.src" not in raw.fields


def test_dettaglio_con_posizioni_dei_campi():
    data = frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(7, 1, struct.pack("!BHH", 3, 0, 10)))
    p = dissect.dissect(data, detail=True)
    titles = [layer.title for layer in p.tree]
    assert titles[0].startswith("Ethernet II") and titles[1].startswith("IPv4") and titles[2].startswith("TCP")
    assert titles[3].startswith("Modbus/TCP, richiesta")
    fields = {name: (value, start, length) for layer in p.tree for name, value, start, length in layer.fields}
    value, start, length = next((v, s, n) for layer in p.tree if layer.title.startswith("IPv4")
                                for name, v, s, n in layer.fields if name == "Origine")
    assert (value, start, length) == ("192.168.1.10", 26, 4)
    assert data[start:start + length] == socket.inet_aton("192.168.1.10")
    assert fields["Unità (slave)"][1:] == (54 + 6, 1)
    assert dissect.dissect(data).tree is None                      # nel riassunto niente dettaglio


def test_produttore_accanto_ai_mac_nel_dettaglio():
    """Ethernet, ARP e MAC del client DHCP: il produttore fra parentesi accanto al MAC, solo nel
    dettaglio e solo se l'elenco e' in memoria (il dettaglio si chiede anche dal thread
    dell'interfaccia). Posizione e lunghezza dei campi non cambiano: l'esadecimale evidenzia
    sempre gli stessi byte."""
    from core import oui
    siemens, local, weinzierl = "00:1b:1b:12:34:56", "02:11:22:33:44:55", "00:24:6d:01:02:03"
    data = arp(1, siemens, "192.168.1.10", "00:00:00:00:00:00", "192.168.1.1")
    oui._reset()
    try:
        cold = dissect.dissect(data, detail=True)
        assert not oui.ready()                                    # il dettaglio non legge il file
        fields = {name: (value, start, length) for layer in cold.tree for name, value, start, length in layer.fields}
        assert fields["Origine"] == (siemens, 6, 6)
        oui.available()
        p = dissect.dissect(data, detail=True)
        fields = {name: (value, start, length) for layer in p.tree for name, value, start, length in layer.fields}
        assert fields["Destinazione"] == ("ff:ff:ff:ff:ff:ff (broadcast)", 0, 6)
        assert fields["Origine"] == (siemens + " (Siemens)", 6, 6)
        assert fields["MAC di chi manda"] == (siemens + " (Siemens)", 22, 6)
        assert fields["MAC cercato"] == ("00:00:00:00:00:00", 32, 6)   # tutto zero: non e' una scheda
        assert data[22:28] == bytes.fromhex("001b1b123456")
        # riassunto, filtro e learn come prima: solo il MAC
        summary = dissect.dissect(data)
        assert summary.src == siemens and summary.learn == [("192.168.1.10", siemens, "", True)]
        dhcp = dissect.dissect(dhcp_request(client=weinzierl), detail=True)
        value, start, length = next((v, s, n) for layer in dhcp.tree for name, v, s, n in layer.fields
                                    if name == "MAC del client")
        assert value == weinzierl + " (Weinzierl Engineering)" and length == 6
        assert dhcp_request(client=weinzierl)[start:start + 6] == bytes.fromhex("00246d010203")
        virtual = dissect.dissect(frame_udp("192.168.1.10", "192.168.1.20", 5000, 5001, b"x", smac=local),
                                  detail=True)
        origin = next(v for layer in virtual.tree for name, v, s, n in layer.fields if name == "Origine")
        assert origin == local + " (MAC casuale o virtuale)"
    finally:
        oui.available()


# ------------------------------------------------------------------ filtro
def _packets():
    return {
        "arp": dissect.dissect(arp(1, PC, "192.168.1.10", "00:00:00:00:00:00", "192.168.1.1")),
        "modbus": dissect.dissect(frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502,
                                            mbap(7, 1, struct.pack("!BHH", 3, 0, 10)))),
        "syn": dissect.dissect(frame_tcp("192.168.1.10", "10.0.0.5", 50124, 443, flags=0x02)),
        "who": dissect.dissect(frame_udp("192.168.1.30", "192.168.1.255", 47808, 47808, WHO_IS, smac=PLC)),
        "dns": dissect.dissect(frame_udp("192.168.1.1", "192.168.1.10", 53, 53000, dns_response(), smac=ROUTER)),
    }


@pytest.mark.parametrize("text, expected", [
    ("modbus", {"modbus"}),
    ("mbtcp", {"modbus"}),
    ("tcp", {"modbus", "syn"}),
    ("ip.addr == 192.168.1.20", {"modbus"}),
    ("ip.addr == 192.168.1.0/24 && !arp", {"modbus", "syn", "who", "dns"}),
    ("ip.src == 192.168.1.10 and tcp.port == 443", {"syn"}),
    ("tcp.port == 502 || udp.port == 53", {"modbus", "dns"}),
    ("192.168.1.1", {"arp", "dns"}),                                # un indirizzo da solo: anche ARP
    ("host 192.168.1.30", {"who"}),
    ("port 47808", {"who"}),
    ("502", {"modbus"}),
    ('"Who-Is"', {"who"}),
    ("who-is", {"who"}),                                            # non e' un protocollo: testo
    (f"eth.src == {PLC.upper().replace(':', '-')}", {"who"}),
    ("ip.dst != 192.168.1.20 && tcp", {"syn"}),
    ("modbus.func == 3", {"modbus"}),
    ("bacnet.service contains who", {"who"}),
    ("frame.len > 60", {"modbus", "dns"}),
    ("not (ip or arp)", set()),
    ("modbus 192.168.1.20", {"modbus"}),                            # due condizioni vicine: and
])
def test_filtro(text, expected):
    predicate = compile_filter(text)
    assert {name for name, p in _packets().items() if predicate(p)} == expected


@pytest.mark.parametrize("text", ["ip.addr ==", "(tcp", "tcp)", "foo.bar == 1", "ip.addr == pippo",
                                  "tcp.port == abc", "== 3", "eth.addr > 1", "tcp &&"])
def test_filtro_sbagliato(text):
    with pytest.raises(ValueError):
        compile_filter(text)


def test_filtro_vuoto():
    assert compile_filter("  ") is None


# ------------------------------------------------------------------ file
def test_pcap_e_pcapng_avanti_e_indietro(tmp_path):
    frames = [frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, flags=0x02), WHO_IS]
    packets = [(1700000000.25, frames[0], len(frames[0]), LINKTYPE_ETHERNET),
               (1700000001.5, frames[1], 1500, LINKTYPE_ETHERNET)]
    path = tmp_path / "prova.pcap"
    capture.write_capture(str(path), packets)
    assert path.read_bytes()[:4] == struct.pack("<I", 0xA1B2C3D4)
    back, truncated = capture.read_capture(str(path), 100)
    assert not truncated and [(round(t, 6), d, n, link) for t, d, n, link in back] == packets
    assert capture.read_capture(str(path), 1) == ([back[0]], True)
    mixed = packets + [(1700000002.0, frames[0][14:], len(frames[0]) - 14, LINKTYPE_RAW)]
    ng = tmp_path / "prova.pcapng"
    capture.write_capture(str(ng), mixed)                          # due collegamenti: PCAPNG
    back, truncated = capture.read_capture(str(ng), 100)
    assert [(round(t, 6), d, n, link) for t, d, n, link in back] == mixed


def test_pcap_nanosecondi_a_byte_invertiti_e_file_sbagliati(tmp_path):
    data = WHO_IS
    raw = struct.pack(">IHHiIII", 0xA1B23C4D, 2, 4, 0, 0, 65535, LINKTYPE_ETHERNET)
    raw += struct.pack(">IIII", 10, 500_000_000, len(data), len(data)) + data
    path = tmp_path / "ns.pcap"
    path.write_bytes(raw + b"\x00\x01")                             # tagliato in fondo
    (ts, back, length, link), = capture.read_capture(str(path), 10)[0]
    assert ts == pytest.approx(10.5) and (back, length, link) == (data, len(data), LINKTYPE_ETHERNET)
    wrong = tmp_path / "testo.pcap"
    wrong.write_bytes(b"non e' una cattura, solo testo qualsiasi")
    with pytest.raises(CaptureError):
        capture.read_capture(str(wrong), 10)


@pytest.mark.skipif(sys.platform != "win32" or capture.is_admin(), reason="serve Windows senza amministratore")
def test_socket_raw_senza_amministratore_dice_cosa_fare():
    with pytest.raises(CaptureError, match="amministratore"):
        capture.RawSource("127.0.0.1")


# ------------------------------------------------------------------ view-model
@pytest.fixture
def qt_app():
    from PySide6.QtGui import QGuiApplication      # non QCoreApplication: le prove con la finestra dopo cadrebbero
    return QGuiApplication.instance() or QGuiApplication([])


def _feed(cap, frames, start=1000.0):
    for i, frame in enumerate(frames):
        cap._queue.append(("packet", cap._generation, start + i * 0.5, frame, len(frame), LINKTYPE_ETHERNET,
                           dissect.dissect(frame)))
    cap._flush()


def test_view_model_elenco_filtro_dettaglio_e_file(qt_app, tmp_path):
    from PySide6.QtCore import QCoreApplication, QUrl
    from frontend.capture_backend import CaptureBackend
    learned = []
    cap = CaptureBackend(on_learn=learned.extend)
    try:
        frames = [arp(1, PC, "192.168.1.10", "00:00:00:00:00:00", "192.168.1.20"),
                  frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(7, 1, struct.pack("!BHH", 3, 0, 10))),
                  frame_udp("192.168.1.30", "192.168.1.255", 47808, 47808, I_AM, smac=PLC)]
        _feed(cap, frames)
        assert cap.total == cap.packets.count == 3
        row = cap.packets.get(1)
        assert (row["no"], row["time"], row["protocol"], row["key"]) == (2, "0.500000", "Modbus/TCP", "modbus")
        assert ("192.168.1.30", PLC, "", True) in learned and ("192.168.1.30", "", "device,1001", False) in learned
        assert {s["key"]: s["count"] for s in cap.stats} == {"arp": 1, "modbus": 1, "bacnet": 1}

        cap.setFilter("bacnet")
        assert cap.packets.count == 1 and not cap.filterError
        _feed(cap, [frame_udp("192.168.1.10", "192.168.1.255", 47808, 47808, WHO_IS)], start=1002)
        assert cap.packets.count == 2 and cap.total == 4                # i nuovi passano dal filtro
        cap.setFilter("ip.addr ==")
        assert cap.filterError and cap.packets.count == 2               # un filtro sbagliato non si applica
        assert cap.checkFilter("tcp") == "" and cap.checkFilter("(tcp")
        cap.setFilter("")
        assert cap.packets.count == 4

        cap.select(1)
        titles = [layer["title"] for layer in cap.detail]
        assert titles[0].startswith("Pacchetto 2:") and titles[-1].startswith("Modbus/TCP")
        html = cap.hexHtml(26, 4, "#123456", "#ffffff", "#888888")
        assert html.count("background-color:#123456") >= 2 and "c0" in html     # 192 = c0, evidenziato
        assert html.startswith('<span style="color:#888888">0000</span>')

        path = tmp_path / "salvata.pcap"
        cap.setFilter("modbus")
        cap.saveFile(QUrl.fromLocalFile(str(path)))
        assert len(capture.read_capture(str(path), 10)[0]) == 1        # solo i pacchetti mostrati
        learned.clear()
        cap.openFile(QUrl.fromLocalFile(str(path)))
        deadline = time.monotonic() + 5
        while (cap.loading or cap.total != 1) and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            cap._flush()
            time.sleep(0.02)
        assert cap.total == 1 and cap.source == "salvata.pcap" and not cap.running
        assert learned == []                                          # un file non aggiunge dispositivi
        cap.clear()
        assert cap.total == 0 and cap.packets.count == 0 and cap.detail == []
    finally:
        cap.shutdown()


def test_view_model_tiene_al_massimo_max_kept(qt_app, monkeypatch):
    from frontend import capture_backend
    monkeypatch.setattr(capture_backend, "MAX_KEPT", 5)
    cap = capture_backend.CaptureBackend()
    try:
        shifted = []
        cap.packets.shifted.connect(shifted.append)
        _feed(cap, [frame_tcp("192.168.1.10", "192.168.1.20", 50000 + i, 502, flags=0x02) for i in range(8)])
        assert cap.total == 5 and cap.dropped == 3 and cap.packets.count == 5
        assert cap.packets.get(0)["no"] == 4
        cap.select(4)
        _feed(cap, [frame_tcp("192.168.1.10", "192.168.1.20", 51000, 502, flags=0x02)], start=2000)
        assert shifted == [1] and cap.packets.get(0)["no"] == 5 and cap.selectedNumber == 8
    finally:
        cap.shutdown()


def test_senza_npcap_e_senza_amministratore_niente_cattura(qt_app, monkeypatch):
    from frontend.capture_backend import CaptureBackend
    monkeypatch.setattr(capture.Npcap, "get", classmethod(lambda cls: None))
    monkeypatch.setattr(capture, "is_admin", lambda: False)
    cap = CaptureBackend()
    try:
        assert not cap.canCapture and cap.interfaces == []
        cap.start(0)
        assert not cap.running and cap.error == "Scegli una scheda di rete"
    finally:
        cap.shutdown()


def test_filtro_su_molti_pacchetti_in_un_thread(qt_app, monkeypatch):
    """7.18.4 (prestazioni): oltre FILTER_INLINE pacchetti il filtro gira in un thread e il risultato
    arriva dal _flush, con i pacchetti arrivati nel frattempo; Salva aspetta il filtro."""
    from PySide6.QtCore import QCoreApplication
    from frontend import capture_backend
    from frontend.capture_backend import CaptureBackend
    monkeypatch.setattr(capture_backend, "FILTER_INLINE", 2)
    cap = CaptureBackend()
    try:
        frames = [arp(1, PC, "192.168.1.10", "00:00:00:00:00:00", "192.168.1.20"),
                  frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(7, 1, struct.pack("!BHH", 3, 0, 10))),
                  frame_udp("192.168.1.30", "192.168.1.255", 47808, 47808, I_AM, smac=PLC)]
        _feed(cap, frames)
        cap.setFilter("bacnet")
        deadline = time.monotonic() + 5
        while cap.packets.count != 1 and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            cap._flush()
            time.sleep(0.02)
        assert cap.packets.count == 1 and cap.packets.get(0)["key"] == "bacnet"
        cap.setFilter("")
        assert cap.packets.count == 3
    finally:
        cap.shutdown()


def test_un_file_malformato_non_blocca_la_pagina(qt_app, tmp_path, monkeypatch):
    from PySide6.QtCore import QUrl
    from frontend.capture_backend import CaptureBackend

    def block(kind, body):
        size = 12 + len(body)
        return struct.pack("<II", kind, size) + body + struct.pack("<I", size)

    # l'opzione della risoluzione del tempo dichiara un byte che non c'e'
    path = tmp_path / "rovinato.pcapng"
    path.write_bytes(block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
                     + block(1, struct.pack("<HHI", 1, 0, 65535) + struct.pack("<HH", 9, 1)))
    assert capture.read_capture(str(path), 10) == ([], False)

    def broken(*_):
        raise IndexError("rotto")

    monkeypatch.setattr(capture, "read_capture", broken)
    cap = CaptureBackend()
    try:
        cap.openFile(QUrl.fromLocalFile(str(path)))
        deadline = time.monotonic() + 5
        while cap.loading and time.monotonic() < deadline:
            time.sleep(0.02)
            cap._flush()
        assert not cap.loading and "IndexError" in cap.error
    finally:
        cap.shutdown()
