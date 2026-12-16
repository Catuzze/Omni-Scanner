"""Porta condivisa (7.6).

Con "Condividi porta" l'app non tiene la 47808 tutta per se': la apre in
condivisione solo per i broadcast e parla con i dispositivi da una porta sua,
cosi' parte anche con un altro programma BACnet sulla porta.

In locale (UDP su 127.0.0.1): un simulatore BACnet/IP fa "l'altro programma"
che tiene la porta; i broadcast si mandano a mano alla porta condivisa.
"""
import asyncio
import os
import socket
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import bacnet as bn  # noqa: E402
from core.bacnet_sim import SimulatedDevices  # noqa: E402

# I-Am di device,4321 (APDU non confermata con NPDU locale), da mettere in un BVLL
I_AM = bytes.fromhex("0100" "1000" "C4020010E1" "2205C4" "9103" "210F")


def bvll(function, payload):
    return bytes([0x81, function]) + (4 + len(payload)).to_bytes(2, "big") + payload


def free_port():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


@pytest.fixture
def other_program():
    """Un altro programma BACnet (qui il simulatore, device 555) sulla porta."""
    port = free_port()
    sim = SimulatedDevices()
    sim.start_ip("127.0.0.1/8", port, 555, "Altro programma", "Centrale termica")
    yield port
    sim.stop()


def test_porta_occupata_si_condivide(other_program):
    port = other_program
    with pytest.raises(bn.BacnetError, match="Condividi porta"):
        bn.BacnetEngine().start_ip("127.0.0.1/8", port, timeout_s=0.5)
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", port, timeout_s=0.5, share_port=True)
    try:
        assert engine.shared_port == port and engine.local_port not in (0, port)
        assert engine.endpoint == f"127.0.0.1/8:{engine.local_port} · {port} condivisa"
        assert engine.shared_warning == ""
        # le risposte arrivano alla porta dell'app: l'altro programma non perde niente
        found = engine.who_is(address=f"127.0.0.1:{port}", wait_s=1)
        assert [(d["instance"], d["address"]) for d in found] == [(555, f"127.0.0.1:{port}")]
        assert bn.format_value(engine.read(555, "device,555", "object-name")) == "Altro programma"
        assert engine.own_mac == socket.inet_aton("127.0.0.1") + engine.local_port.to_bytes(2, "big")
    finally:
        engine.stop()
    assert engine.shared_port == 0 and engine.local_port == 0 and engine._shared_transport is None


@pytest.mark.skipif(os.name == "nt", reason="broadcast su 127.255.255.255: solo il loopback di Linux lo consegna")
def test_who_is_in_broadcast_con_la_porta_condivisa(other_program):
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", other_program, timeout_s=0.5, share_port=True)
    try:
        found = engine.who_is(wait_s=1.5)
        assert [(d["instance"], d["address"]) for d in found] == [(555, f"127.0.0.1:{other_program}")]
    finally:
        engine.stop()


def test_sulla_porta_condivisa_passano_solo_i_broadcast():
    """Un I-Am in broadcast (Original-Broadcast-NPDU) arriva all'app; lo stesso I-Am
    diretto alla porta (Original-Unicast-NPDU) e' per un altro programma e resta fuori."""
    port = free_port()
    engine = bn.BacnetEngine()
    engine.start_ip("127.0.0.1/8", port, timeout_s=0.5, share_port=True)
    try:
        for function, expected in ((0x0B, [4321]), (0x0A, [])):
            device = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            device.bind(("127.0.0.1", 0))
            source = device.getsockname()[1]
            timer = threading.Timer(0.3, lambda d=device, f=function: d.sendto(bvll(f, I_AM), ("127.0.0.1", port)))
            timer.start()
            try:
                found = engine.who_is(address=f"127.0.0.1:{source}", wait_s=1)
            finally:
                timer.join()
                device.close()
            assert [d["instance"] for d in found] == expected, hex(function)
    finally:
        engine.stop()


def test_i_propri_broadcast_e_i_pacchetti_estranei_si_scartano():
    got = []

    class Server:
        async def confirmation(self, pdu):
            got.append((str(pdu.pduSource), type(pdu.pduDestination).__name__))

    async def run():
        protocol = bn.SharedPortProtocol(Server(), ("10.0.0.5", 50000))
        protocol.connection_made(None)
        protocol.datagram_received(bvll(0x0B, I_AM), ("10.0.0.5", 50000))     # il nostro Who-Is che torna
        protocol.datagram_received(bvll(0x0A, I_AM), ("10.0.0.7", 47808))     # per un altro programma
        protocol.datagram_received(b"\x01\x02\x03", ("10.0.0.7", 47808))      # non e' BACnet/IP
        protocol.datagram_received(bvll(0x04, bytes.fromhex("0A000009BAC0") + I_AM), ("10.0.0.1", 47808))
        protocol.datagram_received(bvll(0x0B, I_AM), ("10.0.0.7", 47808))
        await asyncio.sleep(0.05)

    asyncio.run(run())
    # BACpypes3 scrive l'indirizzo senza la porta quando e' la 47808
    assert got == [("10.0.0.1", "LocalBroadcast"), ("10.0.0.7", "LocalBroadcast")]


def test_porta_in_uso_esclusivo_parte_lo_stesso_e_lo_dice():
    """Un programma che tiene la porta in esclusiva (Windows: SO_EXCLUSIVEADDRUSE; Linux: senza
    SO_REUSEPORT): l'app parte dalla sua porta, ma avvisa che i broadcast non arrivano."""
    blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    blocker.bind(("", 0))
    port = blocker.getsockname()[1]
    engine = bn.BacnetEngine()
    try:
        engine.start_ip("127.0.0.1/8", port, timeout_s=0.5, share_port=True)
        assert engine.running and engine.local_port != port
        assert "uso esclusivo" in engine.shared_warning
    finally:
        engine.stop()
        blocker.close()


def test_via_bbmd_basta_la_porta_dell_app(other_program):
    """Come Foreign Device i broadcast li manda il BBMD alla porta dell'app: niente presa
    condivisa, e si parte anche con la porta BACnet occupata."""
    from core import bacnet_bvll as bvll
    fake = bvll.FakeBbmd()
    engine = bn.BacnetEngine()
    try:
        engine.start_ip("127.0.0.1/8", other_program, bbmd=fake.address, timeout_s=0.5, share_port=True)
        assert engine._shared_transport is None and engine.local_port != other_program
        assert engine.foreign_registration(3) == 0
        assert ("127.0.0.1", engine.local_port) in [(ip, p) for ip, p, _, _ in fake.fdt]
    finally:
        engine.stop()
        fake.close()


# ------------------------------------------------------------------ dall'interfaccia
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


@pytest.fixture
def backend(tmp_path):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_porta_condivisa")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path))
    QGuiApplication.instance() or QGuiApplication([])
    from frontend.backend import Backend
    QSettings().clear()
    b = Backend()
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def test_condividi_porta_dalla_barra(backend, other_program):
    b = backend.bacnet
    b.setField("demo", "false")
    b.setField("interface", "127.0.0.1/8")
    b.setField("port", str(other_program))
    b.start()
    assert wait_for(lambda: b.state == "stopped" and b.error)
    assert "Condividi porta" in b.error
    b.setField("sharePort", "true")
    b.start()
    assert wait_for(lambda: b.running)
    assert f"{other_program} condivisa" in b.endpoint
    assert b.endpointShort == f"{other_program} condivisa · :{b.engine.local_port}"
    logs = [i["message"] for i in backend._log.items]
    assert any(f"porta {other_program} condivisa con gli altri programmi" in m for m in logs)
    b.stop()
    assert wait_for(lambda: b.state == "stopped")
