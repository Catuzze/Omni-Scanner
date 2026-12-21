"""7.32: Who-Is a elenchi di istanze, I-Am del client e gli altri trasporti BACnet."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import bacnet as bn  # noqa: E402
from core.bacnet_sim import SimulatedDevices  # noqa: E402

NETWORK = "test-trasporti"


@pytest.fixture
def net():
    loop = bn.LoopThread("test-trasporti")
    sim = SimulatedDevices(loop)
    sim.start_virtual(NETWORK)
    engine = bn.BacnetEngine()
    engine.start_virtual(NETWORK, loop_thread=loop, timeout_s=0.5)
    yield engine, sim, loop
    engine.stop()
    sim.stop()
    loop.stop()


def test_elenco_di_istanze():
    assert bn.parse_instance_ranges("4, 8-10, 56") == [(4, 4), (8, 10), (56, 56)]
    assert bn.parse_instance_ranges("10..8; 3") == [(8, 10), (3, 3)]
    assert bn.parse_instance_ranges("") == []
    for bad in ("a", "4-", "5000000", ",".join(str(i) for i in range(40))):
        with pytest.raises(ValueError):
            bn.parse_instance_ranges(bad)


def test_who_is_a_intervalli(net):
    engine, _sim, _loop = net
    found = engine.who_is_ranges([(1001, 1001), (2000, 3001)], wait_s=0.5)
    assert [d["instance"] for d in found] == [1001, 2001, 3001]
    engine.i_am()                                         # non deve sollevare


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
    QCoreApplication.setApplicationName("test_bacnet_trasporti_732")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def test_interfaccia_elenco_nelle_opzioni(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    b = backend.bacnet
    try:
        b.setField("demo", "true")
        b.setField("whoWait", "0.5")
        b.start()
        assert wait_for(lambda: b.running)
        b.setField("whoLow", "1001, 5001-5002")
        b.discover()
        assert wait_for(lambda: not b.discovering and b.devices.count == 3)
        assert sorted(d["instance"] for d in b.devices.items) == [1001, 5001, 5002]
        b.setField("whoLow", "1001, x")
        b.discover()
        assert "Who-Is non inviato" in b.discoveryPhase
        b.sendIAm()
    finally:
        backend.shutdown()
        QCoreApplication.processEvents()


# ------------------------------------------------------------------ MS/TP attivo
from core import bacnet_mstp as mstp  # noqa: E402


def mstp_device(bus, mac=7, instance=707):
    """Un dispositivo BACnet MS/TP vero (applicazione BACpypes3) sul bus in memoria."""
    from bacpypes3.app import Application
    from bacpypes3.local.analog import AnalogValueObject
    from bacpypes3.local.device import DeviceObject
    from bacpypes3.pdu import Address
    from bacpypes3.primitivedata import ObjectIdentifier
    loop = bn.LoopThread(f"mstp-{mac}")
    node = mstp.MstpNode(bus.line(f"dev{mac}"), mac, max_master=10)

    async def build():
        device = DeviceObject(objectIdentifier=("device", instance), objectName=f"Fancoil {mac}", vendorIdentifier=7,
                              maxApduLengthAccepted=480, segmentationSupported="no-segmentation")
        value = AnalogValueObject(objectIdentifier=("analog-value", 1), objectName="Setpoint", presentValue=21.5,
                                  statusFlags=[0, 0, 0, 0], eventState="normal", outOfService=False,
                                  units="degrees-celsius")
        app = Application.from_object_list([device, value])
        import asyncio
        link = mstp.link_layer(node, asyncio.get_running_loop())
        app.link_layers[ObjectIdentifier("network-port,1")] = link
        app.nsap.bind(link, address=Address(mac))
        return app

    app = loop.call(build(), 5)
    node.start()
    return app, node, loop


def test_anello_di_due_master():
    bus = mstp.MemoryBus()
    seen = []
    a = mstp.MstpNode(bus.line("a"), 1, max_master=10, on_receive=lambda s, d: None)
    b = mstp.MstpNode(bus.line("b"), 5, max_master=10, on_receive=lambda s, d: seen.append((s, d)))
    a.start()
    b.start()
    try:
        assert wait_for(lambda: a.stats["masters"] == {5} and b.stats["masters"] == {1}, 5)
        assert wait_for(lambda: a.ns == 5 and b.ns == 1, 3)
        a.send(5, b"\x01\x00ciao").sent.wait(2)
        assert wait_for(lambda: seen == [(1, b"\x01\x00ciao")], 3)
    finally:
        a.stop()
        b.stop()


def test_nodo_rifiuta_parametri_sbagliati():
    bus = mstp.MemoryBus()
    with pytest.raises(mstp.MstpError):
        mstp.MstpNode(bus.line(), 128)
    with pytest.raises(mstp.MstpError):
        mstp.MstpNode(bus.line(), 20, max_master=10)
    with pytest.raises(mstp.MstpError):
        mstp.MstpNode(bus.line(), 1).send(5, b"x" * 600)


def test_motore_su_mstp_who_is_lettura_scrittura():
    bus = mstp.MemoryBus()
    _app, node, loop = mstp_device(bus)
    engine = bn.BacnetEngine()
    try:
        engine.start_mstp("bus", 38400, mac=1, max_master=10, line=bus.line("pc"), timeout_s=3)
        assert engine.mode == "mstp" and "MAC 1" in engine.endpoint
        found = engine.who_is(wait_s=1.5)
        assert [(d["instance"], d["address"]) for d in found] == [(707, "7")]
        assert float(engine.read(707, "analog-value,1", "present-value")) == 21.5
        engine.write(707, "analog-value,1", "present-value", "19", 8)
        assert float(engine.read(707, "analog-value,1", "present-value")) == 19.0
        status = engine.mstp_status()
        assert status["alive"] and status["masters"] == [7] and status["sent"] >= 3
    finally:
        engine.stop()
        node.stop()
        loop.stop()
    assert engine.mstp_status() is None


def test_motore_mstp_controlla_i_parametri():
    engine = bn.BacnetEngine()
    for args in ((38400, 200, 127), (38400, 10, 5), (12345, 1, 127)):
        with pytest.raises(bn.BacnetError):
            engine.start_mstp("COM99", *args)


def test_interfaccia_mstp_e_porta_occupata(app, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    bus = mstp.MemoryBus()
    _dev, node, loop = mstp_device(bus, mac=3, instance=303)
    monkeypatch.setattr(mstp, "SerialLine", lambda port, baud: bus.line(port))
    backend = Backend()
    b = backend.bacnet
    try:
        for key, value in (("link", "mstp"), ("mstpPort", "COM7"), ("mstpMac", "1"), ("mstpMaxMaster", "10"),
                           ("whoWait", "1.5")):
            b.setField(key, value)
        b.start()
        assert wait_for(lambda: b.running)
        assert b.mstp_port_in_use("com7") and "MS/TP" in backend._serial_port_refusal("COM7")
        assert "MS/TP" in backend._serial_port_user("COM7")
        b.discover()
        assert wait_for(lambda: not b.discovering and b.devices.count == 1, 20)
        assert b.devices.get(0)["address"] == "MAC 3"
        b._mstp_check()
    finally:
        backend.shutdown()
        QCoreApplication.processEvents()
        node.stop()
        loop.stop()
    assert not b.mstp_port_in_use("COM7")


def test_pcap_dei_frame_mstp(tmp_path):
    import struct
    from core import sniffer as sn
    from core import sniffer_mstp as fr
    token = fr.build_frame(fr.TOKEN, 5, 1)
    data = fr.build_frame(fr.DATA_NOT_EXPECTING_REPLY, 255, 5, b"\x01\x20\xff\xff\x00\xff\x10\x08")
    frames = [sn._new_frame(protocol="mstp", raw=token, wall=1000.25),
              sn._new_frame(protocol="modbus", raw=b"\x01\x03\x00\x00\x00\x01\x84\x0a", wall=1000.5),
              sn._new_frame(protocol="mstp", raw=data, wall=1001.0),
              sn._new_frame(protocol="mstp", raw=b"", wall=1002.0, synthetic=True)]
    path = tmp_path / "bus.pcap"
    assert sn.export_frames_pcap(path, frames) == 2
    raw = path.read_bytes()
    magic, major, minor, _zone, _sig, snap, link = struct.unpack("<IHHiIII", raw[:24])
    assert (magic, major, minor, link) == (0xA1B2C3D4, 2, 4, 165)
    sec, usec, incl, orig = struct.unpack("<IIII", raw[24:40])
    assert (sec, usec, incl, orig) == (1000, 250000, len(token), len(token)) and raw[40:40 + incl] == token
    rest = raw[40 + incl:]
    assert struct.unpack("<IIII", rest[:16])[0] == 1001 and rest[16:] == data
