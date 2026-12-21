"""core su Linux (7.32): ARP, permessi di cattura, libpcap, seriale, porte basse, accesso Distech,
aggiornamenti. Tutto con file e librerie finti: nessuna rete vera."""
import os
import sys

import pytest

from core import capture, ip_alias, network, seriale, updates


# ---------------------------------------------------------------- ARP
ARP = """IP address       HW type     Flags       HW address            Mask     Device
192.168.1.1      0x1         0x2         aa:bb:cc:dd:ee:01     *        eth0
192.168.1.2      0x1         0x0         00:00:00:00:00:00     *        eth0
192.168.1.3      0x1         0x2         00:00:00:00:00:00     *        eth0
192.168.1.4      0x1         0x2         de:ad:be:ef:00:04     *        eth0
192.168.1.5      0x1         0x0         de:ad:be:ef:00:05     *        eth0
rotta
"""


def test_arp_cache_linux_formato_windows(tmp_path, monkeypatch):
    f = tmp_path / "arp"
    f.write_text(ARP)
    assert network._arp_linux(str(f)) == {"192.168.1.1": "AA-BB-CC-DD-EE-01", "192.168.1.4": "DE-AD-BE-EF-00-04"}
    monkeypatch.setattr(network, "ARP_FILE", str(f))
    monkeypatch.setattr(sys, "platform", "linux")
    assert network.arp_cache()["192.168.1.1"] == "AA-BB-CC-DD-EE-01"


def test_arp_senza_file(tmp_path):
    assert network._arp_linux(str(tmp_path / "manca")) == {}


# ---------------------------------------------------------------- permessi di cattura
def test_cap_net_raw_da_proc(tmp_path):
    ok, no = tmp_path / "a", tmp_path / "b"
    ok.write_text("Name:\tx\nCapEff:\t0000000000002000\n")      # bit 13
    no.write_text("Name:\tx\nCapEff:\t0000000000000000\n")
    assert capture.has_cap_net_raw(str(ok)) and not capture.has_cap_net_raw(str(no))
    assert not capture.has_cap_net_raw(str(tmp_path / "manca"))


def test_messaggio_di_permesso_ha_il_comando(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    text = capture.permission_message()
    assert "sudo" in text and "setcap" not in text      # setcap su python darebbe il permesso a ogni programma


def test_libpcap_mancante_messaggio(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(capture.ctypes.util, "find_library", lambda name: None)

    def boom(name):
        raise OSError(name)
    monkeypatch.setattr(capture.ctypes, "CDLL", boom)
    monkeypatch.setattr(capture.Npcap, "_instance", None)
    assert capture.Npcap.get() is None
    assert "sudo apt install libpcap0.8" in capture.Npcap.why()
    monkeypatch.setattr(capture.Npcap, "_error", "")


class FakeLib:
    """libpcap finta: pcap_open_live fallisce con 'Operation not permitted'."""
    def pcap_open_live(self, *a):
        a[-1].value = b"eth0: You don't have permission to capture on that device (socket: Operation not permitted)"
        return None


def test_apertura_senza_permesso_da_errore_di_permesso(monkeypatch):
    class Lib:
        lib = FakeLib()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(capture.Npcap, "get", classmethod(lambda cls: Lib()))
    with pytest.raises(capture.CapturePermissionError, match="sudo"):
        capture.NpcapSource("eth0")


@pytest.mark.skipif(not sys.platform.startswith("linux") or capture.Npcap.get() is None,
                    reason="serve Linux con libpcap")
def test_elenco_schede_vero_con_lo():
    names = [d["name"] for d in capture.Npcap.get().devices()]
    assert "lo" in names
    assert any(d["loopback"] for d in capture.Npcap.get().devices())


# ---------------------------------------------------------------- seriale
def test_permesso_seriale(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    assert seriale.is_permission_error(PermissionError(13, "Permission denied"))
    assert seriale.is_permission_error(OSError("[Errno 13] could not open port /dev/ttyUSB0: Permission denied"))
    assert not seriale.is_permission_error(OSError("No such file"))
    assert "sudo usermod -aG dialout $USER" in seriale.explain(PermissionError(13, "x"), "/dev/ttyUSB0")
    assert seriale.explain(OSError("altro"), "/dev/ttyUSB0") == "altro"
    assert seriale.access_problem("COM3") == "" and seriale.access_problem("") == ""
    assert seriale.access_problem("/dev/non-esiste-xyz") == ""


def test_porta_senza_permesso_nel_motore(monkeypatch):
    """Una /dev/tty* che esiste ma non si puo' aprire: il consiglio del gruppo dialout. Il file e i
    permessi si imitano: una porta vera non c'e' nella CI, e root aprirebbe comunque tutto."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(seriale.os.path, "exists", lambda p: p == "/dev/ttyUSB9")
    monkeypatch.setattr(seriale.os, "access", lambda p, mode: False)
    assert "dialout" in seriale.access_problem("/dev/ttyUSB9")
    monkeypatch.setattr(seriale.os, "access", lambda p, mode: True)
    assert seriale.access_problem("/dev/ttyUSB9") == ""


def test_connect_rtu_dice_dialout(monkeypatch):
    from core.modbus import ModbusEngine
    monkeypatch.setattr(seriale, "access_problem", lambda port: seriale.permission_message(port))
    engine = ModbusEngine()
    assert engine.connect_rtu("/dev/ttyUSB0") is False
    assert "dialout" in engine.last_error


def test_elenco_porte_linux(monkeypatch):
    class P:
        def __init__(self, device, description="n/a"):
            self.device, self.description = device, description
    monkeypatch.setattr(sys, "platform", "linux")
    ports = [P("/dev/ttyUSB10", "Adattatore (/dev/ttyUSB10)"), P("/dev/ttyUSB2"), P("/dev/ttyACM0"),
             P("/dev/ttyS1"), P("/dev/null-strano")]
    assert [p["port"] for p in seriale.list_ports(lambda: ports)] == [
        "/dev/ttyACM0", "/dev/ttyS1", "/dev/ttyUSB2", "/dev/ttyUSB10"]
    assert seriale.list_ports(lambda: ports)[-1]["detail"] == "Adattatore"


# ---------------------------------------------------------------- porte sotto la 1024
def test_porta_bassa_senza_root(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(network, "_has_capability", lambda bit: False)
    assert "5020" in network.privileged_port_problem(502)
    assert network.privileged_port_problem(5020) == ""
    assert network.privileged_port_problem("abc") == ""
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    assert network.privileged_port_problem(502) == ""
    monkeypatch.setattr(sys, "platform", "win32")
    assert network.privileged_port_problem(502) == ""


# ---------------------------------------------------------------- funzioni solo Windows
def test_ip_alias_su_linux_messaggio_chiaro(monkeypatch):
    """Senza pkexec non si puo' chiedere il permesso: l'app da' il comando da usare."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(ip_alias.socket, "if_indextoname", lambda index: "eth0", raising=False)
    with pytest.raises(ip_alias.IpAliasError, match="sudo ip addr add"):
        ip_alias.add_addresses([("192.168.1.9", 24, 1)])


def test_distech_su_linux_apertura_e_ricordo(monkeypatch):
    from core import distech
    from core.edizione import CURRENT
    monkeypatch.setattr(distech.piattaforma, "WINDOWS", False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert not distech.can_remember() and not distech.can_open()
    assert distech.gfx_handler() == ""
    with pytest.raises(OSError, match="Linux|sistema"):
        distech.open_gfx("dc-gfxapp:x")
    with pytest.raises(OSError, match="mai in chiaro"):
        distech.save(CURRENT, {"username": "admin", "password": "x"})


# ---------------------------------------------------------------- aggiornamenti
def release(tag, with_installer=False):
    assets = []
    if with_installer:
        name = updates.installer_name(tag.lstrip("v"))
        assets = [{"name": name, "digest": "sha256:" + "0" * 64, "browser_download_url": "https://x/" + name}]
    return {"tag_name": tag, "html_url": "https://github.com/x/y/releases/tag/" + tag, "assets": assets, "body": "novità"}


def test_aggiornamento_su_linux_senza_installer(monkeypatch):
    monkeypatch.setattr(updates, "latest_release", lambda *a, **k: release("v99.0"))
    update = updates.check_manual(current="1.0", repo="x/y")
    assert update.version == "99.0" and update.installer_url == "" and update.page_url.startswith("https://github.com/")
    monkeypatch.setattr(updates, "auto_update_supported", lambda: False)
    notice = updates.update_notice(update)
    assert notice["auto"] is False and notice["url"] == update.page_url and "99.0" in notice["message"]
    assert update.page_url in notice["message"]
    assert updates.check_for_this_system(current="1.0", repo="x/y").version == "99.0"


def test_aggiornato_su_linux(monkeypatch):
    monkeypatch.setattr(updates, "latest_release", lambda *a, **k: release("v1.0"))
    assert updates.check_manual(current="1.0", repo="x/y") is None


def test_su_windows_resta_il_controllo_con_installer(monkeypatch):
    monkeypatch.setattr(updates, "auto_update_supported", lambda: True)
    monkeypatch.setattr(updates, "latest_release", lambda *a, **k: release("v99.0", with_installer=True))
    update = updates.check_for_this_system(current="1.0", repo="x/y")
    assert update.installer_url.startswith("https://x/") and updates.update_notice(update)["auto"] is True
