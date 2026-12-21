"""omni capture (7.32): elenco schede e cattura, con sorgente finta; una prova vera su lo (Linux, root)."""
import json
import socket
import sys

import pytest

from core import capture
from omni_cli import capture_cmd, main as cli_main, output


def ethernet_udp(port=47808):
    udp = (1234).to_bytes(2, "big") + port.to_bytes(2, "big") + (8 + 4).to_bytes(2, "big") + b"\0\0" + b"\x81\x0b\x00\x04"
    ip = bytes([0x45, 0, 0, 20 + len(udp), 0, 1, 0, 0, 64, 17, 0, 0, 10, 0, 0, 1, 10, 0, 0, 2]) + udp
    return b"\x02\0\0\0\0\x02\x02\0\0\0\0\x01\x08\x00" + ip


class FakeSource:
    linktype = 1

    def __init__(self, n=5):
        self.left, self.closed = n, False

    def read(self):
        if self.left:
            self.left -= 1
            frame = ethernet_udp()
            return 1700000000.5, frame, len(frame)
        return None

    def close(self):
        self.closed = True


class FakeLib:
    def devices(self):
        return [{"name": "eth9", "description": "Scheda di prova", "ips": ["10.0.0.1"], "loopback": False}]


@pytest.fixture
def finta(monkeypatch):
    seen = {}
    source = FakeSource()
    monkeypatch.setattr(capture.Npcap, "get", classmethod(lambda cls: FakeLib()))

    def open_source(interface, bpf=""):
        seen.update(interface=interface, bpf=bpf)
        return source
    monkeypatch.setattr(capture_cmd, "open_source", open_source)
    return seen, source


def test_elenco_schede_in_json(finta, capsys):
    assert cli_main.main(["capture", "--list", "--format", "json"]) == output.EXIT_OK
    rows = json.loads(capsys.readouterr().out)
    assert rows == [{"interface": "eth9", "ip": ["10.0.0.1"], "loopback": False, "description": "Scheda di prova"}]


def test_cattura_salva_pcap_e_riassume(finta, tmp_path, capsys):
    seen, source = finta
    out = tmp_path / "x.pcap"
    code = cli_main.main(["capture", "-i", "eth9", "--count", "3", "--filter", "udp port 47808",
                          "--out", str(out), "--format", "json"])
    assert code == output.EXIT_OK
    assert seen == {"interface": "eth9", "bpf": "udp port 47808"}
    assert source.closed
    packets, _ = capture.read_capture(str(out), 100)
    assert len(packets) == 3 and packets[0][3] == 1 and packets[0][1] == ethernet_udp()
    summary = json.loads(capsys.readouterr().out)
    assert summary[0]["packets"] == 3 and summary[0]["protocol"].startswith("BACnet")


def test_senza_scheda_codice_2(finta):
    assert cli_main.main(["capture"]) == output.EXIT_USAGE
    assert cli_main.main(["capture", "-i", "eth9", "--count", "0"]) == output.EXIT_USAGE


def test_permesso_mancante_codice_3(monkeypatch, capsys):
    monkeypatch.setattr(capture.Npcap, "get", classmethod(lambda cls: FakeLib()))

    def no(interface, bpf=""):
        raise capture.CapturePermissionError("manca il permesso")
    monkeypatch.setattr(capture_cmd, "open_source", no)
    assert cli_main.main(["capture", "-i", "eth9", "-c", "1"]) == output.EXIT_PERMISSION
    assert "manca il permesso" in capsys.readouterr().err


def test_libpcap_mancante_codice_1(monkeypatch, capsys):
    monkeypatch.setattr(capture.Npcap, "get", classmethod(lambda cls: None))
    monkeypatch.setattr(capture.Npcap, "why", classmethod(lambda cls: "installa libpcap"))
    assert cli_main.main(["capture", "--list"]) == output.EXIT_DEVICE
    assert "installa libpcap" in capsys.readouterr().err


def test_file_non_scrivibile(finta, tmp_path):
    assert cli_main.main(["capture", "-i", "eth9", "-c", "1", "-o", str(tmp_path / "no" / "x.pcap")]) == output.EXIT_USAGE


@pytest.mark.skipif(not sys.platform.startswith("linux") or not capture.is_admin() or capture.Npcap.get() is None,
                    reason="serve Linux con libpcap e il permesso di catturare")
def test_cattura_vera_su_lo(tmp_path, capsys):
    """libpcap vero: pacchetti UDP su lo, con filtro; porta scelta dal sistema."""
    import threading
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    port = receiver.getsockname()[1]
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send():
        import time
        for _ in range(40):
            sender.sendto(b"ciao", ("127.0.0.1", port))
            time.sleep(0.05)
    out = tmp_path / "lo.pcap"
    thread = threading.Thread(target=send)
    thread.start()
    code = cli_main.main(["capture", "-i", "lo", "-c", "3", "-s", "10", "-f", f"udp port {port}", "-o", str(out)])
    thread.join()
    assert code == output.EXIT_OK
    packets, _ = capture.read_capture(str(out), 100)
    assert len(packets) == 3
