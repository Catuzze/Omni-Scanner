"""Simulatore BACnet 7.12: gli indirizzi IP dei dispositivi simulati li aggiunge l'app.

- core/ip_alias.py: indirizzi, scheda giusta, indirizzi consecutivi, lo script
  PowerShell (temporaneo, SkipAsSource, controllo dei doppioni) e il comando da
  amministratore; su Windows lo script passa il parser di PowerShell (senza
  eseguirlo: niente cambia sulla scheda della macchina di prova);
- il view-model con un Windows finto: gli IP che mancano, l'aggiunta (uno gia'
  usato da un altro dispositivo resta fuori), l'avvio dopo l'aggiunta, il
  permesso negato, la rimozione, "Più dispositivi su IP consecutivi".
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import ip_alias  # noqa: E402


@pytest.fixture(autouse=True)
def _come_su_windows(monkeypatch):
    """7.32: queste prove riguardano le funzioni di Windows (su Linux si nascondono)."""
    from core import piattaforma
    monkeypatch.setattr(piattaforma, "WINDOWS", True)
    monkeypatch.setattr(piattaforma, "LINUX", False)

ADAPTERS = [{"index": 12, "name": "Ethernet", "ip": "192.168.1.10", "prefix": 24},
            {"index": 1, "name": "Loopback", "ip": "127.0.0.1", "prefix": 8, "loopback": True}]


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ core
def test_indirizzi_e_scheda_giusta():
    assert ip_alias.split_address(" 192.168.1.201 ") == ("192.168.1.201", None)
    assert ip_alias.split_address("10.0.0.5/16") == ("10.0.0.5", 16)
    for bad in ("192.168.1", "192.168.1.300", "1.2.3.4/40", ""):
        with pytest.raises(ValueError, match="non valido"):
            ip_alias.split_address(bad)
    assert ip_alias.adapter_for("192.168.1.201", ADAPTERS)["index"] == 12
    assert ip_alias.adapter_for("192.168.1.255", ADAPTERS) is None      # il broadcast della rete
    assert ip_alias.adapter_for("10.1.1.1", ADAPTERS) is None           # nessuna scheda in quella rete
    assert ip_alias.adapter_for("127.0.0.9", ADAPTERS) is None          # il loopback non conta


def test_indirizzi_consecutivi():
    assert ip_alias.consecutive("192.168.1.201", 3, 24) == ["192.168.1.201", "192.168.1.202", "192.168.1.203"]
    with pytest.raises(ValueError, match="non ci stanno"):
        ip_alias.consecutive("192.168.1.253", 3, 24)                    # arriverebbe al broadcast


PATHS = {"items": r"C:\Users\D'Angelo\indirizzi.json", "result": r"C:\Users\D'Angelo\esito.json",
         "progress": r"C:\Users\D'Angelo\avanzamento.txt"}


def test_script_powershell(tmp_path):
    script = ip_alias.add_script(PATHS)
    assert "New-NetIPAddress -InterfaceIndex $index -IPAddress $ip -PrefixLength $prefix" in script
    assert "-SkipAsSource $true -PolicyStore ActiveStore" in script               # temporaneo, non per il traffico
    # gli indirizzi dal file (l'apostrofo nel percorso), uno per uno con l'avanzamento
    assert ("$items = @((ConvertFrom-Json -InputObject (Get-Content -Raw -LiteralPath "
            r"'C:\Users\D''Angelo\indirizzi.json')).items)") in script
    assert r"Set-Content -LiteralPath 'C:\Users\D''Angelo\avanzamento.txt' -Value " + '"$done/$($items.Count)"' in script
    assert "([ipaddress][string]$a.ip).IPAddressToString" in script              # solo indirizzi veri
    assert "'Duplicate'" in script and "Remove-NetIPAddress" in script           # i doppioni si tolgono
    assert script.count("Get-NetIPAddress -AddressFamily IPv4") == 1             # una lettura per giro, non una per IP
    # solo con la scheda in IP fisso, e il controllo viene prima dell'aggiunta
    guard = script.index("if ($dhcp -ne 'Disabled') { $r.message = \"dhcp $dhcp\" }")
    assert script.index("Get-NetIPInterface -InterfaceIndex $index -AddressFamily IPv4") < guard
    assert guard < script.index("New-NetIPAddress")
    assert r"'C:\Users\D''Angelo\esito.json'" in script
    removal = ip_alias.remove_script(PATHS)
    assert "Remove-NetIPAddress -IPAddress $ip -PolicyStore ActiveStore -Confirm:$false" in removal
    assert "avanzamento.txt" in removal
    ip_alias.write_items(tmp_path / "i.json", [("192.168.1.201", 24, 12)])
    assert json.loads((tmp_path / "i.json").read_text()) == {"items": [{"ip": "192.168.1.201", "prefix": 24, "index": 12}]}
    ip_alias.write_ips(tmp_path / "r.json", ["192.168.1.201"])
    assert json.loads((tmp_path / "r.json").read_text()) == {"items": [{"ip": "192.168.1.201"}]}


def test_comando_da_amministratore():
    direct = ip_alias.elevated_command("Write-Output 'è'", admin=True)
    assert direct[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert base64.b64decode(direct[4]).decode("utf-16-le") == "Write-Output 'è'"
    asked = ip_alias.elevated_command("Write-Output 1", admin=False)
    assert asked[3] == "-Command" and "-Verb RunAs -Wait" in asked[4] and "-EncodedCommand" in asked[4]


def test_esito_e_motivi():
    assert ip_alias.parse_results('\ufeff[{"ip": "1.2.3.4", "ok": true, "message": ""}]') == {"1.2.3.4": (True, "")}
    assert ip_alias.parse_results('{"ip": "1.2.3.5", "ok": false, "message": "duplicate"}') == {"1.2.3.5": (False, "duplicate")}
    assert ip_alias.parse_results("non json") == {}
    assert "stesso indirizzo" in ip_alias.explain("duplicate")
    assert "DHCP" in ip_alias.explain("Inconsistent parameters PolicyStore PersistentStore and Dhcp Enabled")
    assert ip_alias.explain("dhcp Enabled") == ip_alias.dhcp_refused() and "IP fisso" in ip_alias.dhcp_refused()
    assert ip_alias.parse_dhcp_states("12=Enabled\r\n7=Disabled\r\n\r\n") == {12: "Enabled", 7: "Disabled"}


def test_fuori_da_windows_e_linux_si_dice(monkeypatch):
    monkeypatch.setattr(ip_alias.sys, "platform", "darwin")
    with pytest.raises(ip_alias.IpAliasError, match="solo su Windows"):
        ip_alias.add_addresses([("192.168.1.201", 24, 12)])


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell.exe"), reason="serve PowerShell (Windows)")
def test_gli_script_passano_il_parser_di_powershell(tmp_path):
    paths = {key: str(tmp_path / f"{key}.txt") for key in ("items", "result", "progress")}
    for name, script in (("add.ps1", ip_alias.add_script(paths)), ("remove.ps1", ip_alias.remove_script(paths))):
        path = tmp_path / name
        path.write_text(script, encoding="utf-8-sig")
        check = ("$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
                 f"'{path}', [ref]$null, [ref]$e); $e.Count")
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", check],
                             capture_output=True, text=True, timeout=60)
        assert out.stdout.strip() == "0", (name, out.stdout, out.stderr)


# ------------------------------------------------------------------ view-model con un Windows finto
@pytest.fixture(scope="module")
def qt_app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_simulatore_ip")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def wait_for(condition, timeout=10.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


class FakeWindows:
    """La scheda "Ethernet" (indice 7) nella rete 127.0.0.0/8: gli indirizzi aggiunti ci
    sono davvero (in locale sono tutti del PC), quindi i dispositivi partono."""

    def __init__(self, monkeypatch, busy=(), refuse=None):
        self.present = ["127.0.0.1"]
        self.added, self.removed, self.busy, self.refuse = [], [], set(busy), refuse
        self.dhcp = {7: "Disabled"}                                   # la scheda ha un IP fisso
        monkeypatch.setattr(ip_alias, "in_use_many", lambda ips, timeout=0.8: {ip for ip in ips if ip in self.busy})
        monkeypatch.setattr(ip_alias, "dhcp_states", lambda timeout=20: dict(self.dhcp))
        monkeypatch.setattr(ip_alias, "add_addresses", self.add)
        monkeypatch.setattr(ip_alias, "remove_addresses", self.remove)
        monkeypatch.setattr(ip_alias, "wait_for", lambda ips, present, timeout=10: True)

    def adapters(self):
        return [{"index": 7, "name": "Ethernet", "ip": ip, "prefix": 8, "loopback": False} for ip in self.present]

    def add(self, items, on_progress=None):
        if self.refuse:
            raise ip_alias.IpAliasError(self.refuse)
        for done in range(1, len(items) + 1):
            on_progress(done, len(items))
        self.added.append(list(items))
        self.present += [ip for ip, _prefix, _index in items]
        return {ip: (True, "") for ip, _prefix, _index in items}

    def remove(self, ips, on_progress=None):
        self.removed.append(list(ips))
        self.present = [ip for ip in self.present if ip not in ips]
        return {ip: (True, "") for ip in ips}


@pytest.fixture
def bacnet(qt_app, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.bacnet_backend import BacnetBackend
    QSettings().clear()
    b = BacnetBackend()
    windows = FakeWindows(monkeypatch)
    monkeypatch.setattr(b, "_adapters", windows.adapters)
    b.windows = windows
    yield b
    b.shutdown()
    QCoreApplication.processEvents()


def test_aggiunge_gli_ip_che_mancano_e_avvia(bacnet):
    b = bacnet
    port = str(free_udp_port())
    b.setField("simInterface", "127.0.0.71")
    b.setField("simPort", port)
    assert b.simMissingIps(0) == ["127.0.0.71"] and b.simMissingIp == "127.0.0.71"
    assert b.simMissingAdapter == "Ethernet"
    assert b.addSimRange("127.0.0.72", "2", "Fan coil") == ""
    for row in (1, 2):
        b.selectSimDevice(row)
        b.setField("simPort", port)
    b.windows.busy = {"127.0.0.73"}                               # gia' di un altro dispositivo
    assert b.simMissingIps(-1) == ["127.0.0.71", "127.0.0.72", "127.0.0.73"]
    busy_texts = []
    b.simChanged.connect(lambda: busy_texts.append(b.simBusy))
    b.startSimsAddingIps(-1)
    assert b.simBusy and "conferma la richiesta del sistema" in b.simBusy
    try:
        assert wait_for(lambda: not b.simBusy and b.simStarting == 0)
        assert "Aggiunta degli IP alla scheda di rete: 2 di 2…" in busy_texts        # l'avanzamento
        assert b.windows.added == [[("127.0.0.71", 8, 7), ("127.0.0.72", 8, 7)]]   # un solo permesso
        assert b.simAddedIps == ["127.0.0.71", "127.0.0.72"]
        items = b.simDevices.items
        assert [r["running"] for r in items] == [True, True, False], [r["error"] for r in items]
        assert "risponde già" in items[2]["error"]
        assert b.simDevices.items[0]["address"] == f"127.0.0.71:{port}"
        b.selectSimDevice(0)
        assert b.fields["simInterface"] == "127.0.0.71/8"          # con il prefisso della rete
        assert b.simMissingIps(-1) == ["127.0.0.73"]
        b.removeAddedIps()                                         # si fermano, poi si tolgono
        assert wait_for(lambda: not b.simBusy)
        assert b.windows.removed == [["127.0.0.71", "127.0.0.72"]]
        assert b.simAddedIps == [] and b.simActive == 0
    finally:
        b.stopAllSims()


def test_tanti_indirizzi_un_motivo_una_riga(bacnet, monkeypatch):
    """7.12.1: 100 indirizzi non aggiunti per lo stesso motivo: ogni voce ha il suo errore, il
    registro una riga sola; i messaggi d'attesa non elencano 100 indirizzi."""
    b = bacnet
    logs = []
    monkeypatch.setattr(b, "log", lambda message, level="info": logs.append((message, level)))
    b.windows.refuse = "Windows non ha risposto in tempo (permesso di amministratore?)"
    b.setField("simInterface", "127.0.2.1/8")
    assert b.addSimRange("127.0.2.2/8", "99", "Fan coil") == ""
    b.startSimsAddingIps(-1)
    assert "100 indirizzi, da 127.0.2.1 a 127.0.2.100" in b.simBusy
    assert wait_for(lambda: not b.simBusy and b.simStarting == 0)
    errors = [r["error"] for r in b.simDevices.items]
    assert all("non aggiunto: Windows non ha risposto in tempo" in e for e in errors) and b.simActive == 0
    lines = [m for m, level in logs if level == "error"]
    assert lines == ["BACnet: simulatore: 100 indirizzi, da 127.0.2.1 a 127.0.2.100: l'indirizzo non aggiunto: "
                     "Windows non ha risposto in tempo (permesso di amministratore?)"]


def test_appena_aggiunti_si_aspetta_che_siano_usabili(bacnet, monkeypatch):
    """Un IP appena aggiunto, Windows lo controlla ancora: prima di aprirci la porta si aspetta."""
    b = bacnet
    waited = []
    monkeypatch.setattr(ip_alias, "wait_usable", lambda ip, timeout=20: waited.append(ip) or True)
    port = str(free_udp_port())
    b.setField("simInterface", "127.0.0.74/8")
    b.setField("simPort", port)
    b.addSimDevice("ip")
    b.setField("simInterface", "127.0.0.1/8")                    # gia' del PC: niente attesa
    b.setField("simPort", port)
    b.startSimsAddingIps(-1)
    try:
        assert wait_for(lambda: not b.simBusy and b.simStarting == 0)
        assert b.simActive == 2 and waited == ["127.0.0.74"]
    finally:
        b.stopAllSims()


def test_permesso_negato(bacnet, monkeypatch):
    b = bacnet
    b.windows.refuse = "permesso di amministratore negato: niente è cambiato sulla scheda"
    b.setField("simInterface", "127.0.0.81/8")
    b.startSimsAddingIps(0)
    assert wait_for(lambda: not b.simBusy)
    assert not b.simRunning and "permesso di amministratore negato" in b.simError
    assert b.simAddedIps == []


def test_scheda_in_dhcp_niente_indirizzi_e_niente_permesso(bacnet):
    """In DHCP Windows staccherebbe la scheda dalla rete: l'app non chiede nemmeno il permesso."""
    b = bacnet
    b.windows.dhcp = {7: "Enabled"}
    b.setField("simInterface", "127.0.0.83/8")
    b.startSimsAddingIps(0)
    assert wait_for(lambda: not b.simBusy and b.simStarting == 0)
    assert b.windows.added == [] and not b.simRunning
    assert "DHCP" in b.simError and "router simulato" in b.simError and b.simAddedIps == []


def test_ip_fuori_dalle_reti_del_pc(bacnet):
    b = bacnet
    b.setField("simInterface", "10.99.0.5/24")
    b.startSimsAddingIps(0)
    assert wait_for(lambda: not b.simBusy)
    assert "nessuna scheda" in b.simError and b.windows.added == []


def test_piu_dispositivi_su_ip_consecutivi(bacnet):
    b = bacnet
    b.setField("simInterface", "127.0.0.90/8")
    assert b.simNextIp == "127.0.0.91"
    assert "da 1 a 100" in b.addSimRange("127.0.0.91", "0", "Fan coil")
    assert "profilo" in b.addSimRange("127.0.0.91", "2", "Lavatrice")
    assert "già di un'altra voce" in b.addSimRange("127.0.0.89", "3", "Fan coil")
    assert "nessuna scheda" in b.addSimRange("10.99.0.5", "2", "Fan coil")
    assert b.addSimRange("127.0.0.91", "3", "Contatore energia") == ""
    items = b.simDevices.items
    assert [r["address"].split(":")[0] for r in items] == ["127.0.0.90", "127.0.0.91", "127.0.0.92", "127.0.0.93"]
    assert len({r["instance"] for r in items}) == 4 and b.simSelected == 1
    assert b.simNextIp == "127.0.0.94"
    assert "da 1 a 100" in b.addSimRange("127.0.1.1", "101", "Fan coil")    # 7.12: fino a 100
    assert b.addSimRange("127.0.1.1", "100", "Fan coil") == "" and b.simDevices.count == 104


def test_il_comando_resta_corto_anche_per_100_indirizzi():
    """7.12.1: gli indirizzi stanno in un file, non nel comando per il permesso di Windows (con
    100 erano 19 000 caratteri): lo stesso comando per 1 o 100 indirizzi, un solo permesso."""
    command = " ".join(ip_alias.elevated_command(ip_alias.add_script(PATHS), admin=False))
    assert len(command) < 10000 and "192.168" not in command


def test_avanzamento_e_tempo_massimo(tmp_path):
    """Si aspetta finche' lo script va avanti; scade solo se resta fermo."""
    progress = tmp_path / "avanzamento.txt"
    writer = ("import sys, time\n"
              "for i in range(1, 9):\n"
              "    open(sys.argv[1], 'w').write(f'{i}/8')\n"
              "    time.sleep(0.2)\n")
    seen = []
    proc = subprocess.Popen([sys.executable, "-c", writer, str(progress)])
    # 1,6 s in tutto, ma mai fermo oltre 0,5 s: non scade
    assert ip_alias.wait_process(proc, str(progress), lambda d, t: seen.append((d, t)), 0.5, 0.5, poll=0.05)
    assert seen[-1] == (8, 8) and len(seen) >= 4
    assert ip_alias.parse_progress("37/100") == (37, 100) and ip_alias.parse_progress("") is None
    stuck = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    started = time.monotonic()
    try:
        assert not ip_alias.wait_process(stuck, str(tmp_path / "niente.txt"), None, 0.5, 0.5, poll=0.05)
        assert time.monotonic() - started < 2
    finally:
        stuck.kill()


def test_indirizzo_usabile():
    assert ip_alias.wait_usable("127.0.0.1", timeout=1)
    started = time.monotonic()
    assert not ip_alias.wait_usable("192.0.2.123", timeout=0.5)               # non e' del PC
    assert time.monotonic() - started >= 0.5


def test_controlli_in_parallelo(monkeypatch):
    from core import network
    calls = []

    def ping(ip, timeout):
        calls.append(ip)
        time.sleep(0.2)
        return ip.endswith(".5"), None
    monkeypatch.setattr(network, "ping", ping)
    monkeypatch.setattr(network, "arp_cache", lambda: {"192.168.1.7": "00-11-22-33-44-55"})
    started = time.monotonic()
    busy = ip_alias.in_use_many([f"192.168.1.{i}" for i in range(1, 41)])
    assert time.monotonic() - started < 2.0 and len(calls) == 40          # non 40 x 0,2 s
    assert busy == {"192.168.1.5", "192.168.1.7"}                         # il ping o la tabella ARP
