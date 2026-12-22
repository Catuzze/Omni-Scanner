"""Rete: verifica su loopback, nessuna scansione dell'impianto nei test."""
import csv
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from core import network, oui


def test_limits_and_input():
    assert network.targets("192.168.1.10/30") == ["192.168.1.9", "192.168.1.10"]
    assert network.targets("127.0.0.1") == ["127.0.0.1"]
    assert network.ports("502,80,502") == [80, 502]
    for text in ("10.0.0.0/8", "::1", "not-an-ip", "224.0.0.1", "0.0.0.0", "255.255.255.255"):
        with pytest.raises(ValueError): network.targets(text)
    for text in ("", "0", "65536", "22;whoami", ",".join(map(str, range(1, 18)))):
        with pytest.raises(ValueError): network.ports(text)


def test_ping_unreachable_is_not_alive(monkeypatch):
    monkeypatch.setattr(network.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout=b"Reply from 10.0.0.1: Destination host unreachable."))
    assert network.ping("192.0.2.1", .1) == (False, None)


def test_tcp_finds_host_even_when_ping_blocked(monkeypatch):
    monkeypatch.setattr(network, "ping", lambda *a: (False, None))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(10)
        port = listener.getsockname()[1]
        events, results = [], []
        network.scan(["127.0.0.1"], [port], .2, threading.Event(), results.append, events.append)
        assert results[0]["alive"] and results[0]["ports"] == [port]
        assert results[0]["evidence"] == "TCP"
        assert events[-1]["result"] == "open"


def test_tcp_refusal_is_reachable(monkeypatch):
    monkeypatch.setattr(network, "ping", lambda *a: (False, None))
    monkeypatch.setattr(network, "tcp_probe", lambda *a: ("closed", 1))
    row = network.inspect_host("192.0.2.1", [80], .1, threading.Event(), lambda r: None)
    assert row["alive"] and row["evidence"] == "TCP" and row["ports"] == []


def test_no_response_is_unknown_and_stop_prevents_requests(monkeypatch):
    monkeypatch.setattr(network, "ping", lambda *a: (False, None))
    monkeypatch.setattr(network, "tcp_probe", lambda *a: ("unknown", 100))
    row = network.inspect_host("192.0.2.1", [80], .1, threading.Event(), lambda r: None)
    assert row["alive"] is False and row["evidence"] == ""
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(network, "ping", lambda *a: pytest.fail("cancelled scan sent a packet"))
    results = []
    network.scan(["192.0.2.1"] * 30, [80], .1, stop, results.append, lambda r: None)
    assert results == []


def test_stop_during_scan_prevents_tcp_and_remaining_hosts(monkeypatch):
    entered, release, stop = threading.Event(), threading.Event(), threading.Event()
    started = []

    def held_ping(host, *args):
        started.append(host)
        entered.set()
        assert release.wait(2)
        return False, None

    monkeypatch.setattr(network, "ping", held_ping)
    monkeypatch.setattr(network, "tcp_probe", lambda *a: pytest.fail("TCP after stop"))
    results = []
    worker = threading.Thread(target=network.scan, args=(
        [f"192.0.2.{i}" for i in range(1, 60)], [80], .1, stop, results.append, lambda r: None))
    worker.start()
    try:
        assert entered.wait(2)
        stop.set()
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive() and results == []
    assert 1 <= len(started) <= 16


def test_backend_scan_export_filter_and_restart(monkeypatch, tmp_path):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from frontend.network_backend import NetworkBackend
    app = QGuiApplication.instance() or QGuiApplication([])
    monkeypatch.setattr(network, "ping", lambda *a: (False, None))
    monkeypatch.setattr(network, "arp_cache", lambda: {})
    net = NetworkBackend()
    monkeypatch.setattr(net, "_resolve_name", lambda *a: None)
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0)); listener.listen(10)
            port = listener.getsockname()[1]
            for _ in range(2):
                net.start("127.0.0.1", str(port), ".2", "")
                deadline = time.monotonic() + 3
                while net.busy and time.monotonic() < deadline:
                    app.processEvents(); time.sleep(.01)
                assert not net.busy and not net.error
                assert net.done == net.total == net.hosts.count == 1
                assert str(port) in net.hosts.items[0]["ports"]
        net.filterHosts("does-not-exist")
        assert net.hosts.count == 0
        net.filterHosts("")
        net._dns["127.0.0.1"] = "=malicious()"
        net._render_hosts()
        path = tmp_path / "hosts.csv"
        net.exportCsv(QUrl.fromLocalFile(str(path)), False)
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f, delimiter=";"))
        assert rows[0]["ip"] == "127.0.0.1" and rows[0]["name"] == "'=malicious()"
        net.toggleRecording()
        count = len(net._events)
        net.record("BACNET", "local", "test", "paused")
        assert len(net._events) == count
        net.toggleRecording()
        net.record("BACNET", "local", "test", "active")
        net.filterActivity("BACNET")
        assert net.activity.count == 1
    finally:
        net.shutdown()


def test_chi_non_risponde_non_compare(monkeypatch):
    """7.4: prima ogni indirizzo provato finiva in tabella come "Nessuna risposta"."""
    from PySide6.QtGui import QGuiApplication
    from frontend.network_backend import NetworkBackend
    app = QGuiApplication.instance() or QGuiApplication([])
    monkeypatch.setattr(network, "ping", lambda host, *a: (host == "192.0.2.2", 1.5 if host == "192.0.2.2" else None))
    monkeypatch.setattr(network, "tcp_probe", lambda *a: ("unknown", 100))
    monkeypatch.setattr(network, "arp_cache", lambda: {"192.0.2.2": "AA-BB-CC-00-00-02"})
    net = NetworkBackend()
    monkeypatch.setattr(net, "_resolve_name", lambda *a: None)
    try:
        net.start("192.0.2.0/29", "80", ".1", "")
        deadline = time.monotonic() + 5
        while net.busy and time.monotonic() < deadline:
            app.processEvents(); time.sleep(.01)
        assert net.done == net.total == 6
        assert [r["ip"] for r in net.hosts.items] == ["192.0.2.2"] and net.found == 1
        row = net.hosts.items[0]
        assert (row["rtt"], row["evidence"], row["mac"]) == ("1.5 ms", "ICMP", "AA-BB-CC-00-00-02")
        assert net.activity.items[-1]["detail"] == "6 indirizzi provati, 1 rispondono"
    finally:
        net.shutdown()


def test_dispositivi_visti_nel_traffico():
    """Dalla Cattura: compare solo chi manda pacchetti, e solo nelle reti di questo PC;
    i nomi annunciati completano le righe; due MAC per un IP si segnalano."""
    import ipaddress
    from PySide6.QtGui import QGuiApplication
    from frontend.network_backend import NetworkBackend
    QGuiApplication.instance() or QGuiApplication([])
    net = NetworkBackend()
    net._resolve_name = lambda *a: None
    try:
        net._local_nets = [ipaddress.IPv4Network("192.168.50.0/24")]
        net.learn([("192.168.50.20", "aa:bb:cc:00:00:20", "", True),
                   ("8.8.8.8", "aa:bb:cc:00:00:fe", "", True),          # fuori dalle reti del PC
                   ("192.168.50.255", "aa:bb:cc:00:00:21", "", True),     # broadcast
                   ("192.168.50.30", "", "plc01", False),                 # solo un nome: non esiste per questo
                   ("192.168.50.20", "", "device,1001", False)])
        net._flush()
        assert [(r["ip"], r["name"], r["mac"], r["evidence"]) for r in net.hosts.items] == [
            ("192.168.50.20", "device,1001", "aa:bb:cc:00:00:20", "traffico")]
        assert net.found == net.foundInTraffic == 1
        net.learn([("192.168.50.20", "aa:bb:cc:00:00:99", "", True)])
        net._flush()
        row = net.hosts.items[0]
        assert row["tone"] == "warning" and "aa:bb:cc:00:00:99" in row["note"]
        assert net.activity.items[-1]["result"] == "IP doppio?"
        net.capture.clear()                                            # svuotare la cattura li dimentica
        assert net.hosts.count == 0
    finally:
        net.shutdown()


def test_reverse_dns_callback():
    from PySide6.QtGui import QGuiApplication
    from frontend.network_backend import NetworkBackend
    app = QGuiApplication.instance() or QGuiApplication([])
    net = NetworkBackend()
    try:
        net._all_rows["127.0.0.1"] = {"ip": "127.0.0.1", "name": ""}
        net._resolve_name("127.0.0.1", net._generation)
        deadline = time.monotonic() + 2
        while net._lookups and time.monotonic() < deadline:
            app.processEvents(); time.sleep(.01)
        assert not net._lookups
    finally:
        net.shutdown()


# ------------------------------------------------------------------ produttore
def _scan(net, subnet, source="", timeout=".2", ports="80", limit=8):
    """Una scansione dal backend fino alla fine, con i produttori gia' caricati."""
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])
    net.start(subnet, ports, timeout, source)
    deadline = time.monotonic() + limit
    while (net.busy or not oui.ready() or net._queue) and time.monotonic() < deadline:
        app.processEvents(); time.sleep(.01)
    net._flush()
    assert not net.busy


def test_produttore_nelle_righe_nel_filtro_e_nel_csv(monkeypatch, tmp_path):
    """Produttore dal MAC: nella riga, cercabile dal filtro, nel CSV; per un MAC amministrato
    localmente "MAC casuale o virtuale". L'elenco si legge in un thread, mai su quello
    dell'interfaccia."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from frontend.network_backend import NetworkBackend
    QGuiApplication.instance() or QGuiApplication([])
    readers, real_read = [], oui._read

    def read(path):
        readers.append(threading.current_thread() is threading.main_thread())
        return real_read(path)

    monkeypatch.setattr(oui, "_read", read)
    oui._reset()
    alive = {"192.0.2.1", "192.0.2.2", "192.0.2.3"}
    monkeypatch.setattr(network, "ping", lambda host, *a: (host in alive, 1.0 if host in alive else None))
    monkeypatch.setattr(network, "tcp_probe", lambda *a: ("unknown", 100))
    monkeypatch.setattr(network, "arp_cache", lambda: {"192.0.2.1": "00-1B-1B-12-34-56",
                                                       "192.0.2.2": "02-11-22-33-44-55"})
    net = NetworkBackend()
    net._resolve_name = lambda *a: None
    try:
        net._render_hosts()                     # prima della scansione: niente letture qui
        assert readers == []
        _scan(net, "192.0.2.0/29")
        assert readers == [False]               # una lettura, e non dal thread dell'interfaccia
        rows = {r["ip"]: r for r in net.hosts.items}
        assert rows["192.0.2.1"]["vendor"] == "Siemens"
        assert rows["192.0.2.2"]["vendor"] == "MAC casuale o virtuale"
        assert rows["192.0.2.3"]["vendor"] == "" and rows["192.0.2.3"]["mac"] == ""
        net.filterHosts("SIEMENS")
        assert [r["ip"] for r in net.hosts.items] == ["192.0.2.1"]
        net.filterHosts("")
        path = tmp_path / "host.csv"
        net.exportCsv(QUrl.fromLocalFile(str(path)), False)
        with path.open(encoding="utf-8-sig", newline="") as f:
            table = list(csv.DictReader(f, delimiter=";"))
        assert list(table[0]) == ["ip", "name", "mac", "vendor", "rtt", "ports", "evidence", "note"]
        assert [(r["ip"], r["vendor"]) for r in table] == [
            ("192.0.2.1", "Siemens"), ("192.0.2.2", "MAC casuale o virtuale"), ("192.0.2.3", "")]
    finally:
        net.shutdown()


def test_produttore_dei_dispositivi_visti_nel_traffico():
    """Un MAC che arriva dalla Cattura (thread dell'interfaccia): il produttore compare dopo il
    caricamento in sottofondo, senza leggere il file da qui."""
    import ipaddress
    from PySide6.QtGui import QGuiApplication
    from frontend.network_backend import NetworkBackend
    app = QGuiApplication.instance() or QGuiApplication([])
    oui._reset()
    net = NetworkBackend()
    net._resolve_name = lambda *a: None
    try:
        net._local_nets = [ipaddress.IPv4Network("192.168.50.0/24")]
        net.learn([("192.168.50.20", "00:24:6d:01:02:03", "", True)])
        net._flush()
        assert net.hosts.items[0]["vendor"] == ""          # elenco non ancora in memoria
        deadline = time.monotonic() + 5
        while net.hosts.items[0]["vendor"] == "" and time.monotonic() < deadline:
            app.processEvents(); time.sleep(.01)
            net._flush()
        assert net.hosts.items[0]["vendor"] == "Weinzierl Engineering"
    finally:
        net.shutdown()
