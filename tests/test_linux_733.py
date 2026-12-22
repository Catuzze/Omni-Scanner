"""7.33: Linux completo. Permesso di amministratore solo per l'azione che lo chiede (cattura, indirizzi
IP del simulatore), aggiornamento della AppImage, MS/TP su una seriale vera. Nessuna password e
nessuna scheda di rete vera: i comandi sono finti."""
import hashlib
import io
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import capture, ip_alias, permessi, piattaforma, seriale, updates

ROOT = Path(__file__).resolve().parent.parent
solo_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="processi e file di Linux")


# ---------------------------------------------------------------- permesso di amministratore
def test_motivi_del_rifiuto(monkeypatch):
    monkeypatch.setattr(permessi, "is_root", lambda: False)
    assert "negato" in permessi.refused(126)
    assert "polkit" in permessi.refused(127, "Error executing command as another user: Not authorized")
    assert permessi.refused(127, "env: 'python': No such file or directory") == ""    # errore del comando, non del permesso
    assert permessi.refused(1, "altro") == ""
    monkeypatch.setattr(permessi, "is_root", lambda: True)
    assert permessi.refused(126) == ""


def test_comando_omni_nei_tre_modi(monkeypatch, tmp_path):
    source = permessi.omni_command(["capture"])
    assert source[-3:] == ["--lang", "it", "capture"] and source[-5:-3] == ["-m", "omni_cli"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "OmniScanner"))
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert permessi.omni_command(["capture"])[0] == str(tmp_path.resolve() / "omni")
    # nella AppImage root non legge la cartella montata dall'utente: si riavvia il file
    monkeypatch.setenv("APPIMAGE", str(tmp_path / "x.AppImage"))
    monkeypatch.setenv("APPDIR", str(tmp_path))
    monkeypatch.setattr(permessi.os.path, "ismount", lambda p: True)
    assert permessi.omni_command(["capture"])[:2] == [os.path.abspath(tmp_path / "x.AppImage"), "omni"]


def elevated(monkeypatch, script):
    """ElevatedSource con un finto `omni capture --out -` (uno script Python)."""
    monkeypatch.setattr(permessi, "prefix", lambda: [])
    monkeypatch.setattr(permessi, "is_root", lambda: False)
    asked = []
    monkeypatch.setattr(permessi, "omni_command",
                        lambda args: asked.append(args) or [sys.executable, "-I", "-c", script])
    return capture.ElevatedSource("eth0", "udp port 47808"), asked[0]


def read_until(source, wanted, seconds=10):
    got, end = [], time.monotonic() + seconds
    while len(got) < wanted and time.monotonic() < end:
        item = source.read()
        if item:
            got.append(item)
    return got


@solo_linux
def test_cattura_da_amministratore_legge_i_pacchetti_a_pezzi(monkeypatch):
    data = capture.pcap_header(1) + capture.pcap_record(10.5, b"abcd", 60) + capture.pcap_record(11.25, b"x" * 1500, 1500)
    pieces = [data[:10], data[10:45], data[45:50], data[50:]]           # testata e record spezzati
    script = ("import sys,time\n" f"for p in {pieces!r}:\n sys.stdout.buffer.write(p); sys.stdout.flush(); time.sleep(.05)\n"
              "sys.stdin.read()\n")
    source, args = elevated(monkeypatch, script)
    ready = []
    source.on_ready = lambda: ready.append(1)
    proc = source._proc
    assert source.linktype is None                          # la password non c'e' ancora
    packets = read_until(source, 2)
    assert packets == [(10.5, b"abcd", 60), (11.25, b"x" * 1500, 1500)]
    assert source.linktype == 1 and ready == [1]
    assert args == ["capture", "--interface", "eth0", "--out", "-", "--until-stdin-closes", "--filter", "udp port 47808"]
    source.close()
    assert proc.returncode == 0                             # chiuso il suo ingresso, il comando finisce da se'
    source.close()                                          # due volte non e' un errore


@solo_linux
@pytest.mark.parametrize("code, text, error, match", [
    (126, "", capture.CapturePermissionError, "negato"),
    (127, "Not authorized", capture.CapturePermissionError, "polkit"),
    (1, "riga\nscheda sparita", capture.CaptureError, "scheda sparita"),
])
def test_cattura_da_amministratore_che_finisce_male(monkeypatch, code, text, error, match):
    source, _ = elevated(monkeypatch, f"import sys; sys.stderr.write({text!r}); sys.exit({code})")
    with pytest.raises(error, match=match):
        read_until(source, 1)
    source.close()


def test_open_source_chiede_il_permesso_solo_se_serve(monkeypatch):
    class Refused:
        def __init__(self, *a):
            raise capture.CapturePermissionError("no")
    monkeypatch.setattr(capture, "ElevatedSource", lambda device, bpf="": ("root", device, bpf))
    monkeypatch.setattr(capture, "NpcapSource", lambda device, bpf="": ("diretta", device, bpf))
    monkeypatch.setattr(permessi, "is_root", lambda: False)
    assert capture.open_source("eth0", "arp") == ("diretta", "eth0", "arp")
    monkeypatch.setattr(capture, "NpcapSource", Refused)
    monkeypatch.setattr(permessi, "available", lambda: True)
    assert capture.open_source("eth0", "arp") == ("root", "eth0", "arp")
    monkeypatch.setattr(permessi, "available", lambda: False)
    with pytest.raises(capture.CapturePermissionError):
        capture.open_source("eth0")


def test_omni_capture_su_stdout(monkeypatch):
    from omni_cli import capture_cmd
    packets = [(1.0, b"abc", 3), None, (2.0, b"de", 90)]

    class Source:
        linktype, closed = 1, False

        def read(self):
            return packets.pop(0) if packets else None

        def close(self):
            self.closed = True
    out, source = io.BytesIO(), Source()
    monkeypatch.setattr(capture_cmd.sys, "stdout", SimpleNamespace(buffer=out))
    assert capture_cmd._stream(source, 2, 5, threading.Event()) == 0
    assert out.getvalue() == capture.pcap_header(1) + capture.pcap_record(1.0, b"abc", 3) + capture.pcap_record(2.0, b"de", 90)
    assert source.closed


# ---------------------------------------------------------------- indirizzi IP del simulatore
def test_errori_di_ip_batch():
    text = ("RTNETLINK answers: File exists\nCommand failed -:1\n"
            "Error: ipv4: Address already assigned.\nCommand failed -:3\n")
    assert ip_alias.batch_errors(text) == {1: "File exists", 3: "Address already assigned."}
    assert ip_alias.batch_errors("") == {}


def test_indirizzi_su_linux(monkeypatch):
    """Una sola esecuzione per tutti gli indirizzi, e l'esito si legge dalla scheda."""
    present, runs = {"192.168.1.5": ("eth0", 24)}, []

    def run(lines, timeout=0):
        runs.append(lines)
        for line in lines:
            _, action, address, _, name = line.split()
            ip, prefix = address.split("/")
            if action == "del":
                present.pop(ip)
            elif ip != "192.168.1.8":
                present[ip] = (name, int(prefix))
        return {2: "File exists"} if "192.168.1.8" in lines[-1] else {}
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(ip_alias, "run_ip_batch", run)
    monkeypatch.setattr(ip_alias, "linux_addresses", lambda: dict(present))
    monkeypatch.setattr(ip_alias.socket, "if_indextoname", lambda index: "eth0", raising=False)
    added = ip_alias.add_addresses([("192.168.1.7", 24, 2), ("192.168.1.8", 24, 2)])
    assert added == {"192.168.1.7": (True, ""), "192.168.1.8": (False, "File exists")}
    assert runs == [["addr add 192.168.1.7/24 dev eth0", "addr add 192.168.1.8/24 dev eth0"]]
    # togliere: quello che non c'e' piu' va bene lo stesso, senza chiedere la password
    assert ip_alias.remove_addresses(["192.168.1.7", "10.0.0.1"]) == {"10.0.0.1": (True, ""), "192.168.1.7": (True, "")}
    assert runs[1:] == [["addr del 192.168.1.7/24 dev eth0"]] and "192.168.1.5" in present


@pytest.mark.parametrize("code, match", [(126, "negato"), (127, "polkit")])
def test_indirizzi_senza_permesso(monkeypatch, code, match):
    monkeypatch.setattr(permessi, "prefix", lambda: ["pkexec"])
    monkeypatch.setattr(permessi, "is_root", lambda: False)
    monkeypatch.setattr(permessi, "find_tool", lambda name: name)
    monkeypatch.setattr(ip_alias.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=code, stderr="Not authorized", stdout=""))
    with pytest.raises(ip_alias.IpAliasError, match=match):
        ip_alias.run_ip_batch(["addr add 192.168.1.7/24 dev eth0"])


def test_funzioni_disponibili_su_linux(monkeypatch, tmp_path):
    monkeypatch.setattr(piattaforma, "WINDOWS", False)
    monkeypatch.setattr(piattaforma, "LINUX", True)
    monkeypatch.setattr(piattaforma, "in_container", lambda: False)
    monkeypatch.setattr(permessi, "find_tool", lambda name: "/usr/sbin/" + name)
    assert not piattaforma.supports("ip_alias")             # niente pkexec
    monkeypatch.setattr(permessi, "prefix", lambda: ["/usr/bin/pkexec"])
    assert piattaforma.supports("ip_alias")
    monkeypatch.setattr(piattaforma, "in_container", lambda: True)
    assert not piattaforma.supports("ip_alias")


# ---------------------------------------------------------------- AppImage
@pytest.fixture
def image(monkeypatch, tmp_path):
    """L'app che gira da una AppImage dell'utente."""
    current = tmp_path / f"{updates.APPIMAGE_PREFIX}-7.32.0-x86_64.AppImage"
    current.write_bytes(b"vecchia")
    current.chmod(0o755)
    monkeypatch.setattr(piattaforma, "WINDOWS", False)
    monkeypatch.setattr(piattaforma, "LINUX", True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPIMAGE", str(current))
    monkeypatch.setenv("APPDIR", "/tmp/.mount_x")
    started = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda command, **k: started.append((command, k["env"])))
    return current, started


def downloaded(tmp_path, data=b"nuova"):
    folder = tmp_path / "scaricati"
    folder.mkdir()
    path = folder / updates.installer_name("9.9.9")
    path.write_bytes(data)
    updates._VERIFIED[str(path)] = hashlib.sha256(b"nuova").hexdigest()
    return path


@solo_linux
def test_la_appimage_si_sostituisce_e_riparte(image, tmp_path):
    current, started = image
    assert updates.can_self_update() and updates.auto_update_supported()
    updates.launch_installer(str(downloaded(tmp_path)))
    new = tmp_path / f"{updates.APPIMAGE_PREFIX}-9.9.9-x86_64.AppImage"
    assert new.read_bytes() == b"nuova" and os.access(new, os.X_OK) and not current.exists()
    (command, env), = started
    assert command == [str(new)] and "APPIMAGE" not in env and "APPDIR" not in env
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


@solo_linux
def test_un_nome_scelto_da_te_resta(image, tmp_path, monkeypatch):
    current, started = image
    mine = current.rename(tmp_path / "omni.AppImage")
    monkeypatch.setenv("APPIMAGE", str(mine))
    updates.launch_installer(str(downloaded(tmp_path)))
    assert mine.read_bytes() == b"nuova" and started[0][0] == [str(mine)]


@solo_linux
def test_una_appimage_cambiata_dopo_il_download_non_parte(image, tmp_path):
    current, started = image
    with pytest.raises(updates.UpdateError, match="SHA-256"):
        updates.launch_installer(str(downloaded(tmp_path, b"manomessa")))
    assert current.read_bytes() == b"vecchia" and started == []
    assert not list(tmp_path.glob("*.part"))


@solo_linux
def test_release_senza_appimage_apre_la_pagina(image, monkeypatch):
    def no(*a):
        raise updates.UpdateError("manca il file")
    monkeypatch.setattr(updates, "check", no)
    monkeypatch.setattr(updates, "check_manual", lambda *a: "pagina")
    assert updates.check_for_this_system() == "pagina"


def test_ambiente_del_sistema_per_i_programmi_avviati(monkeypatch):
    monkeypatch.setattr(piattaforma, "LINUX", True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/pacchetto")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/mia")
    piattaforma.restore_environment()
    assert os.environ["LD_LIBRARY_PATH"] == "/mia" and "LD_LIBRARY_PATH_ORIG" not in os.environ
    piattaforma.restore_environment()
    assert "LD_LIBRARY_PATH" not in os.environ


# ---------------------------------------------------------------- seriale
def test_gruppo_vero_della_porta(monkeypatch):
    """Su Arch il gruppo delle seriali e' uucp, non dialout."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(seriale, "port_group", lambda port: "uucp")
    assert "sudo usermod -aG uucp $USER" in seriale.permission_message("/dev/ttyUSB0")


class SlowPort:
    """pyserial: read(n) torna solo con n byte o a tempo scaduto."""
    def __init__(self):
        self.data, self.timeout, self.waited = b"", 0, 0.0

    @property
    def in_waiting(self):
        return len(self.data)

    def read(self, size):
        if len(self.data) < size:
            self.waited += self.timeout
        out, self.data = self.data[:size], self.data[size:]
        return out

    def write(self, data):
        self.sent = time.monotonic()

    def flush(self):
        pass


def test_mstp_legge_appena_arriva_un_frame(monkeypatch):
    """7.33: la lettura aspettava tutto il tempo a disposizione anche con il frame gia' arrivato,
    e su una seriale vera (Windows compreso) il token si perdeva."""
    import serial
    from core import bacnet_mstp
    port = SlowPort()
    monkeypatch.setattr(serial, "Serial", lambda **k: port)
    line = bacnet_mstp.SerialLine("COM9", 9600)
    port.data = b"\x55\xff\x00\x01\x07\x00\x00\x00"
    assert line.read(512, 0.5) == b"\x55\xff\x00\x01\x07\x00\x00\x00" and port.waited == 0
    heard = time.monotonic()
    line.write(b"x")
    assert port.sent - heard >= 0.8 * 40 / 9600              # T_turnaround: 40 bit di silenzio
    assert line.read(512, 0.5) == b"" and port.waited == 0.5


@solo_linux
def test_mstp_fra_due_porte_seriali_vere():
    """Due nodi su una coppia di pseudo-terminali: il token gira."""
    import pty
    import tty
    from core import bacnet_mstp
    m1, s1 = pty.openpty()
    m2, s2 = pty.openpty()
    for fd in (m1, s1, m2, s2):
        tty.setraw(fd)
    stop = threading.Event()

    def cable(source, target):
        import select
        while not stop.is_set():
            if select.select([source], [], [], 0.1)[0]:
                os.write(target, os.read(source, 4096))
    cables = [threading.Thread(target=cable, args=pair, daemon=True) for pair in ((m1, m2), (m2, m1))]
    for thread in cables:
        thread.start()
    a, b = (bacnet_mstp.MstpNode(bacnet_mstp.SerialLine(os.ttyname(fd), 38400), mac, max_master=8)
            for fd, mac in ((s1, 1), (s2, 5)))
    try:
        b.start()
        a.start()
        end = time.monotonic() + 15
        while time.monotonic() < end and min(a.stats["tokens"], b.stats["tokens"]) < 20:
            time.sleep(0.05)
        assert a.stats["tokens"] >= 20 and b.stats["tokens"] >= 20, (a.stats, b.stats)
    finally:
        a.stop()
        b.stop()
        stop.set()
        for thread in cables:
            thread.join(2)
        for fd in (m1, s1, m2, s2):
            os.close(fd)


# ---------------------------------------------------------------- riga di comando e pacchetti
def test_simulatore_demo_in_inglese(capsys):
    """Il profilo Demo in inglese si fermava su "unknown profile" (anche su Windows)."""
    from omni_cli import main as cli_main
    from tests.test_cli_sim import free_udp_port
    code = cli_main.main(["--lang", "en", "sim", "bacnet", "--interface", "127.0.0.1", "--port", str(free_udp_port()),
                          "--profile", "Demo", "--duration", "0.5"])
    assert code == 0, capsys.readouterr().err


@pytest.mark.parametrize("name", ["Linux.spec", "Omni.spec", "Scanner.spec", "pyproject.toml"])
def test_file_di_dati_in_ogni_pacchetto(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    for data in ("oui.tsv.gz", "vendor_properties.csv"):
        assert data in text, f"{data} manca in {name}"


def test_pacchetto_linux_con_i_moduli_di_apri_e_salva():
    """Senza Qt.labs.folderlistmodel la finestra Apri di Qt faceva cadere l'app."""
    spec = (ROOT / "Linux.spec").read_text(encoding="utf-8")
    assert "Qt/labs/folderlistmodel/" in spec and "xdgdesktopportal" in spec


@solo_linux
def test_script_dei_pacchetti():
    subprocess.run(["bash", "-n", str(ROOT / "tools/linux.sh")], check=True)
    text = (ROOT / "tools/linux.sh").read_text(encoding="utf-8")
    developer = re.search(r"<developer id=.*", text)[0]
    assert "tr 'A-Z' 'a-z'" in developer                     # appstream lo vuole minuscolo
