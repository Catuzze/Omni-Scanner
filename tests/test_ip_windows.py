"""7.12: il comando da amministratore e la scheda di rete, su un Windows vero.

Girano solo sulla macchina Windows della build (GitHub Actions, gia' amministratore: il
permesso passa senza finestra), ma con il comando che l'app usa da utente normale
(Start-Process -Verb RunAs):
- 100 indirizzi in un permesso solo (7.12.1: dal file, con l'avanzamento fino a 100/100);
- la scheda della macchina e' in DHCP (Azure): lo script non aggiunge l'indirizzo e la
  scheda resta com'era. Con la prima versione dello script l'aggiunta aveva staccato
  dalla rete le macchine della build (spento il DHCP, perso l'indirizzo automatico):
  qui un indirizzo vero non si aggiunge mai.
"""
import ipaddress
import os
import socket
import sys

import pytest

from core import ip_alias

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true" or not ip_alias.is_admin(),
    reason="solo sulla macchina Windows della build: cambia gli indirizzi della scheda di rete")


def adapters():
    """Come BacnetBackend._adapters: le schede IPv4 accese con i loro indirizzi."""
    from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
    out = []
    for iface in QNetworkInterface.allInterfaces():
        flags = iface.flags()
        if not flags & QNetworkInterface.IsUp:
            continue
        for entry in iface.addressEntries():
            if entry.ip().protocol() == QAbstractSocket.IPv4Protocol:
                out.append({"index": iface.index(), "name": iface.humanReadableName(), "ip": entry.ip().toString(),
                            "prefix": entry.prefixLength() if entry.prefixLength() > 0 else 24,
                            "loopback": bool(flags & QNetworkInterface.IsLoopBack)})
    return out


def pc_ips():
    return {a["ip"] for a in adapters()}


def outbound_ip():
    """L'IP con cui la macchina esce in rete (nessun pacchetto parte)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]


def dhcp_states():
    """Lo stato DHCP delle schede, con tempo largo e un secondo tentativo: sulla macchina della build,
    carica mentre gira la suite, PowerShell a volte non risponde entro i 20 s dell'app (7.13.5: {})."""
    for _ in range(2):
        states = ip_alias.dhcp_states(timeout=90)
        if states:
            return states
    return states


def dhcp_adapter():
    """La scheda della macchina della build (in DHCP) e il suo stato; skip se ha un IP fisso."""
    primary = outbound_ip()
    adapter = ip_alias.adapter_for(primary, adapters())
    assert adapter, (primary, adapters())
    states = dhcp_states()
    assert adapter["index"] in states, (adapter, states)
    if states[adapter["index"]] == "Disabled":
        pytest.skip("scheda con IP fisso: sulla macchina della build non si aggiungono indirizzi veri")
    return primary, adapter, states[adapter["index"]]


def test_scheda_in_dhcp_lo_script_non_aggiunge(monkeypatch):
    """Un indirizzo solo (l'elenco di un elemento in PowerShell 5.1): rifiutato, scheda com'era."""
    monkeypatch.setattr(ip_alias, "is_admin", lambda: False)         # come da utente normale
    primary, adapter, state = dhcp_adapter()
    net = ipaddress.IPv4Interface(f"{adapter['ip']}/{adapter['prefix']}").network
    ip = str(net.broadcast_address - 10)
    results = ip_alias.add_addresses([(ip, adapter["prefix"], adapter["index"])])
    assert results == {ip: (False, f"dhcp {state}")}, results
    assert ip not in pc_ips() and outbound_ip() == primary
    assert dhcp_states().get(adapter["index"]) == state     # la scheda com'era


def test_100_indirizzi_dal_file_con_l_avanzamento(monkeypatch):
    """7.12.1: 100 indirizzi in un permesso solo: lo script li legge dal file, dice
    l'avanzamento fino a 100/100 e da' l'esito di ognuno (qui tutti rifiutati: DHCP)."""
    monkeypatch.setattr(ip_alias, "is_admin", lambda: False)
    primary, adapter, state = dhcp_adapter()
    net = ipaddress.IPv4Interface(f"{adapter['ip']}/{adapter['prefix']}").network
    ips = [str(net.broadcast_address - 20 - k) for k in range(100)]
    seen = []
    results = ip_alias.add_addresses([(ip, adapter["prefix"], adapter["index"]) for ip in ips],
                                     lambda done, total: seen.append((done, total)))
    assert results == {ip: (False, f"dhcp {state}") for ip in ips}, list(results.items())[:3]
    assert seen and seen[-1] == (100, 100), seen[-5:]
    assert not set(ips) & pc_ips() and outbound_ip() == primary
