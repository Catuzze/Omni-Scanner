"""Indirizzi IP in piu' sulla scheda di rete, per il Simulatore BACnet (7.12).

Un dispositivo simulato "su un IP" ha bisogno di un indirizzo del PC. Invece di
farlo aggiungere a mano (Windows, impostazioni avanzate di IPv4 o netsh), l'app
lo aggiunge da se':

- sulla scheda la cui rete contiene l'indirizzo (stessa subnet dell'impianto);
- solo se nessuno risponde gia' a quell'indirizzo (ping e tabella ARP), e dopo
  l'aggiunta Windows controlla i doppioni (stato "Duplicate": si toglie);
- solo su una scheda con IP fisso: con la scheda in DHCP Windows, aggiungendo un
  indirizzo, spegne il DHCP e toglie quello automatico, e il PC esce dalla rete
  (le macchine Windows della build, in DHCP, perdevano la rete). Lo controlla
  l'app prima di chiedere il permesso e di nuovo lo script, che aggiunge solo se
  la scheda risulta "Disabled";
- temporaneo (PolicyStore ActiveStore): sparisce al riavvio del PC;
- SkipAsSource: il PC non lo usa per il suo traffico normale;
- con PowerShell da amministratore: Windows chiede il permesso una volta per
  gruppo di indirizzi (niente richiesta se l'app e' gia' amministratore).

Su Linux (7.33) lo stesso con `ip -batch` eseguito da amministratore (core/permessi.py): una sola
password per tutti gli indirizzi, che spariscono al riavvio. Il DHCP non e' un problema: Linux
tiene l'indirizzo automatico accanto a quelli aggiunti.
"""
import base64
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from . import network, permessi
from .i18n import tr

POWERSHELL_TIMEOUT_S = 300          # il permesso di Windows e il primo indirizzo
IDLE_TIMEOUT_S = 120                # poi finche' lo script va avanti, al massimo cosi' fermo
ADDRESS_WAIT_S = 10                 # Windows controlla i doppioni (DAD) prima di usare l'indirizzo
USABLE_WAIT_S = 20                  # un indirizzo appena aggiunto, prima di aprirci la porta
PING_WORKERS = 32                   # controlli in parallelo prima di aggiungere


class IpAliasError(Exception):
    """Errore con il messaggio da mostrare."""


# ------------------------------------------------------------------ indirizzi
def split_address(text):
    """'192.168.1.201' o '192.168.1.201/24' -> ('192.168.1.201', 24 o None). ValueError in italiano."""
    raw = str(text or "").strip()
    ip_text, _, prefix_text = raw.partition("/")
    try:
        ip = ipaddress.IPv4Address(ip_text.strip())
        prefix = int(prefix_text) if prefix_text.strip() else None
        if prefix is not None and not 1 <= prefix <= 32:
            raise ValueError
    except ValueError:
        raise ValueError(tr("indirizzo IP \"{0}\" non valido: scrivi per esempio 192.168.1.201").format(raw)) from None
    return str(ip), prefix


def adapter_for(ip, adapters):
    """La scheda (dict con index, name, ip, prefix) la cui rete contiene ip; None se nessuna.
    Le schede di loopback non contano: un indirizzo li' non lo vede nessuno."""
    address = ipaddress.IPv4Address(ip)
    for adapter in adapters:
        if adapter.get("loopback"):
            continue
        net = ipaddress.IPv4Interface(f"{adapter['ip']}/{adapter['prefix']}").network
        if address in net and address not in (net.network_address, net.broadcast_address):
            return adapter
    return None


def consecutive(first, count, prefix):
    """count indirizzi da first in su, tutti nella rete first/prefix (ne' rete ne' broadcast)."""
    start = ipaddress.IPv4Address(first)
    net = ipaddress.IPv4Interface(f"{first}/{prefix}").network
    out = []
    for step in range(int(count)):
        address = start + step
        if address not in net or address in (net.network_address, net.broadcast_address):
            raise ValueError(tr("da {0} non ci stanno {1} indirizzi nella rete {2}").format(first, count, net))
        out.append(str(address))
    return out


def in_use(ip, timeout=0.8):
    """Qualcuno risponde gia' a ip? Ping, poi la tabella ARP (un PC che blocca il ping
    risponde comunque all'ARP)."""
    return ip in in_use_many([ip], timeout)


def in_use_many(ips, timeout=0.8):
    """Gli indirizzi a cui qualcuno risponde gia': i ping in parallelo (con 100 indirizzi
    liberi, uno dopo l'altro, si aspettava un minuto e mezzo), poi una sola lettura della
    tabella ARP."""
    ips = list(ips)
    if not ips:
        return set()
    with ThreadPoolExecutor(max_workers=min(PING_WORKERS, len(ips))) as pool:
        replies = list(pool.map(lambda ip: network.ping(ip, timeout)[0], ips))
    busy = {ip for ip, alive in zip(ips, replies) if alive}
    arp = network.arp_cache()
    return busy | {ip for ip in ips if ip in arp}


# ------------------------------------------------------------------ PowerShell
def _quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def write_items(path, items):
    """Gli indirizzi per lo script, in un file: il comando da amministratore resta corto e
    uguale con 1 o 100 indirizzi (con 100 nella riga di comando erano 19 000 caratteri)."""
    with open(path, "w", encoding="ascii") as handle:
        json.dump({"items": [{"ip": str(ip), "prefix": int(prefix), "index": int(index)}
                             for ip, prefix, index in items]}, handle)


def write_ips(path, ips):
    with open(path, "w", encoding="ascii") as handle:
        json.dump({"items": [{"ip": str(ip)} for ip in ips]}, handle)


def _read_items(path):
    # ConvertFrom-Json di PowerShell 5.1 con -InputObject (in pipeline darebbe l'elenco intero
    # come un solo oggetto); @() tiene un elenco anche con un indirizzo solo
    return f"$items = @((ConvertFrom-Json -InputObject (Get-Content -Raw -LiteralPath {_quote(path)})).items)"


def _progress(path):
    return (f"  $done++\n  try {{ Set-Content -LiteralPath {_quote(path)} -Value \"$done/$($items.Count)\" }} "
            f"catch {{ }}")


def add_script(paths):
    """Lo script che aggiunge gli indirizzi scritti da write_items in paths["items"].
    Prima li aggiunge tutti, uno dopo l'altro, scrivendo l'avanzamento in paths["progress"]
    ("37/100"); poi aspetta che Windows li dia per buoni (Preferred) o doppioni (Duplicate, e
    allora li toglie): il controllo dei doppioni dura qualche secondo e cosi' si fa per tutti
    insieme, con una sola lettura degli indirizzi per giro. Esito in paths["result"] (JSON)."""
    return f"""$ErrorActionPreference = 'Stop'
{_read_items(paths["items"])}
$results = [ordered]@{{}}
$done = 0
foreach ($a in $items) {{
  $r = [ordered]@{{ ip = [string]$a.ip; ok = $false; message = '' }}
  try {{
    $ip = ([ipaddress][string]$a.ip).IPAddressToString
    $prefix = [int]$a.prefix
    $index = [int]$a.index
    # solo con la scheda in IP fisso: in DHCP Windows la staccherebbe dalla rete
    $dhcp = [string](Get-NetIPInterface -InterfaceIndex $index -AddressFamily IPv4).Dhcp
    if ($dhcp -ne 'Disabled') {{ $r.message = "dhcp $dhcp" }}
    else {{
      New-NetIPAddress -InterfaceIndex $index -IPAddress $ip -PrefixLength $prefix -SkipAsSource $true -PolicyStore ActiveStore | Out-Null
      $r.message = 'pending'
    }}
  }} catch {{ $r.message = $_.Exception.Message }}
  $results[$r.ip] = $r
{_progress(paths["progress"])}
}}
$deadline = (Get-Date).AddSeconds({int(ADDRESS_WAIT_S)})
do {{
  $states = @{{}}
  Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object {{ $states[[string]$_.IPAddress] = [string]$_.AddressState }}
  $waiting = 0
  foreach ($r in $results.Values) {{
    if ($r.message -ne 'pending') {{ continue }}
    $state = $states[$r.ip]
    if ($state -eq 'Preferred') {{ $r.ok = $true; $r.message = '' }}
    elseif ($state -eq 'Duplicate') {{
      Remove-NetIPAddress -IPAddress $r.ip -PolicyStore ActiveStore -Confirm:$false -ErrorAction SilentlyContinue
      $r.message = 'duplicate'
    }} else {{ $waiting++ }}
  }}
  if ($waiting -gt 0) {{ Start-Sleep -Milliseconds 250 }}
}} while ($waiting -gt 0 -and (Get-Date) -lt $deadline)
foreach ($r in $results.Values) {{
  if ($r.message -eq 'pending') {{ $r.ok = $true; $r.message = 'state tentative' }}
}}
$out = @($results.Values | ForEach-Object {{ New-Object PSObject -Property $_ }})
ConvertTo-Json -InputObject $out | Out-File -FilePath {_quote(paths["result"])} -Encoding utf8
"""


def remove_script(paths):
    """Toglie gli indirizzi scritti da write_ips in paths["items"], con l'avanzamento."""
    return f"""$ErrorActionPreference = 'Stop'
{_read_items(paths["items"])}
$out = @()
$done = 0
foreach ($a in $items) {{
  $r = [ordered]@{{ ip = [string]$a.ip; ok = $false; message = '' }}
  try {{
    $ip = ([ipaddress][string]$a.ip).IPAddressToString
    Remove-NetIPAddress -IPAddress $ip -PolicyStore ActiveStore -Confirm:$false
    $r.ok = $true
  }} catch {{ $r.message = $_.Exception.Message }}
  $out += New-Object PSObject -Property $r
{_progress(paths["progress"])}
}}
ConvertTo-Json -InputObject @($out) | Out-File -FilePath {_quote(paths["result"])} -Encoding utf8
"""


def parse_results(text):
    """Il JSON scritto dallo script -> {ip: (ok, messaggio)}."""
    try:
        data = json.loads(text.lstrip("﻿") or "[]")
    except ValueError:
        return {}
    if isinstance(data, dict):
        data = [data]
    return {str(item.get("ip")): (bool(item.get("ok")), str(item.get("message") or ""))
            for item in data if isinstance(item, dict)}


def explain(message):
    """Il motivo di Windows in parole dell'app."""
    if message == "duplicate":
        return tr("Windows ha trovato un altro dispositivo con lo stesso indirizzo")
    if message.startswith("dhcp"):
        return dhcp_refused()
    if "dhcp" in message.lower() or "inconsistent" in message.lower():
        return tr("Windows non lo accetta con la scheda in DHCP (indirizzo automatico): "
                  "imposta un IP fisso sulla scheda, oppure usa il router simulato ({0})").format(message)
    if "already exists" in message.lower() or "esiste" in message.lower():
        return tr("c'è già sulla scheda")
    return message


def dhcp_refused():
    return tr("la scheda prende l'indirizzo in automatico (DHCP) e Windows, aggiungendone un altro, "
              "la staccherebbe dalla rete: dai alla scheda un IP fisso, oppure usa il router simulato "
              "(un IP solo)")


def dhcp_states(timeout=20):
    """{indice della scheda: "Enabled" | "Disabled"} per IPv4, senza permessi di amministratore.
    {} fuori da Windows o se PowerShell non risponde (allora decide lo script)."""
    if sys.platform != "win32":
        return {}
    script = "Get-NetIPInterface -AddressFamily IPv4 | ForEach-Object { '{0}={1}' -f $_.InterfaceIndex, $_.Dhcp }"
    try:
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded(script)],
                              capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_dhcp_states(proc.stdout.decode("utf-8", "replace"))


def parse_dhcp_states(text):
    return {int(index): state for index, state in re.findall(r"^\s*(\d+)=(\w+)\s*$", text, re.M)}


# ------------------------------------------------------------------ Linux
def linux_addresses():
    """{ip: (nome della scheda, prefisso)} degli indirizzi IPv4 del PC."""
    try:
        proc = subprocess.run([permessi.find_tool("ip"), "-json", "-4", "addr", "show"], capture_output=True, timeout=10)
        return {entry["local"]: (link["ifname"], entry["prefixlen"]) for link in json.loads(proc.stdout or b"[]")
                for entry in link.get("addr_info", []) if "local" in entry}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError):
        return {}


def batch_errors(text):
    """{riga (da 1): motivo} dall'uscita di `ip -force -batch -`: ogni errore e' seguito da
    "Command failed -:N"."""
    errors, last = {}, ""
    for line in (text or "").splitlines():
        match = re.match(r"\s*Command failed .*:(\d+)\s*$", line)
        if match:
            errors[int(match[1])] = last
            last = ""
        elif line.strip():
            last = re.sub(r"^(Error: |RTNETLINK answers: )(ipv4: )?", "", line.strip())
    return errors


def run_ip_batch(lines, timeout=POWERSHELL_TIMEOUT_S):
    """Esegue le righe con `ip` da amministratore, con una sola password. {riga: motivo} di
    quelle non riuscite; IpAliasError se non si puo' o se il permesso e' negato."""
    prefix, tool = permessi.prefix(), permessi.find_tool("ip")
    if prefix is None or not tool:
        raise IpAliasError(tr("per aggiungere indirizzi IP alla scheda servono i comandi pkexec e ip: aggiungili tu "
                              "con «sudo ip addr add <indirizzo>/24 dev <scheda>»"))
    try:
        proc = subprocess.run([*prefix, tool, "-force", "-batch", "-"], input="\n".join(lines) + "\n",
                              capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise IpAliasError(tr("il permesso di amministratore non è arrivato in tempo")) from None
    except OSError as exc:
        raise IpAliasError(str(exc)) from None
    refused = permessi.refused(proc.returncode, proc.stderr)
    if refused:
        raise IpAliasError(tr("{0}: niente è cambiato sulla scheda").format(refused))
    return batch_errors(proc.stderr)


def _linux_change(action, items):
    """action: add o del; items: [(ip, prefix, nome della scheda)] -> {ip: (ok, messaggio)}."""
    errors = run_ip_batch([f"addr {action} {ipaddress.IPv4Address(ip)}/{int(prefix)} dev {name}"
                           for ip, prefix, name in items])
    present = linux_addresses()
    results = {}
    for number, (ip, _prefix, _name) in enumerate(items, 1):
        ok = (ip in present) == (action == "add")
        results[ip] = (ok, "" if ok else errors.get(number) or tr("il sistema non ha dato l'esito"))
    return results


def _linux_add(items):
    try:
        named = [(ip, prefix, socket.if_indextoname(index)) for ip, prefix, index in items]
    except OSError as exc:              # la scheda (un adattatore USB) non c'e' piu'
        raise IpAliasError(str(exc)) from None
    return _linux_change("add", named)


def _linux_remove(ips):
    present = linux_addresses()
    results = {ip: (True, "") for ip in ips if ip not in present}
    items = [(ip, present[ip][1], present[ip][0]) for ip in ips if ip in present]
    return {**results, **(_linux_change("del", items) if items else {})}


def supported():
    """Il simulatore puo' aggiungere indirizzi alla scheda da solo?"""
    from core import piattaforma
    return piattaforma.supports("ip_alias")


def is_admin():
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def encoded(script):
    """-EncodedCommand: lo script senza problemi di virgolette, spazi o apostrofi nei percorsi
    (e senza file .ps1, quindi senza i criteri di esecuzione degli script)."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def elevated_command(script, admin):
    """Il comando che esegue lo script da amministratore: diretto se l'app lo e' gia',
    se no con Start-Process -Verb RunAs (Windows chiede il permesso) e -Wait."""
    inner = ["-NoProfile", "-NonInteractive", "-EncodedCommand", encoded(script)]
    if admin:
        return ["powershell.exe"] + inner
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "Start-Process powershell.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "
            + _quote(" ".join(inner))]


def run_elevated(script_for, write, on_progress=None, first_timeout=POWERSHELL_TIMEOUT_S,
                 idle_timeout=IDLE_TIMEOUT_S):
    """Esegue da amministratore lo script script_for(paths), dopo write(paths["items"]), e ne
    restituisce l'esito ({ip: (ok, messaggio)}). on_progress(fatti, totale) mentre lavora.
    Tempo: first_timeout per il permesso di Windows e il primo indirizzo, poi finche' va
    avanti (al massimo idle_timeout fermo). IpAliasError se non si puo' o se il permesso e' negato."""
    if sys.platform != "win32":
        raise IpAliasError(tr("si possono aggiungere indirizzi IP alla scheda solo su Windows: su Linux aggiungili tu "
                              "con «sudo ip addr add <indirizzo>/24 dev <scheda>»"))
    folder = tempfile.mkdtemp(prefix="scanner-ip-")
    paths = {key: os.path.join(folder, name) for key, name in
             (("items", "indirizzi.json"), ("result", "esito.json"), ("progress", "avanzamento.txt"),
              ("errors", "errori.txt"))}
    write(paths["items"])
    try:
        with open(paths["errors"], "wb") as errors:
            proc = subprocess.Popen(elevated_command(script_for(paths), is_admin()), stdout=subprocess.DEVNULL,
                                    stderr=errors, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        raise IpAliasError(tr("PowerShell non si avvia: {0}").format(exc)) from None
    if not wait_process(proc, paths["progress"], on_progress, first_timeout, idle_timeout):
        proc.kill()
        raise IpAliasError(tr("Windows non ha risposto in tempo (permesso di amministratore?)"))
    try:
        with open(paths["result"], encoding="utf-8-sig") as handle:
            return parse_results(handle.read())
    except OSError:
        try:
            with open(paths["errors"], "rb") as handle:
                detail = handle.read().decode(errors="replace").strip()
        except OSError:
            detail = ""
        # annullato dalla finestra di Windows (ERROR_CANCELLED 1223); altro errore: lo si dice
        if any(word in detail.lower() for word in ("cancel", "annullat", "1223")) or (proc.returncode and not detail):
            raise IpAliasError(tr("permesso di amministratore negato: niente è cambiato sulla scheda")) from None
        raise IpAliasError(tr("Windows non ha dato l'esito ({0})").format(detail or proc.returncode)) from None


def parse_progress(text):
    """'37/100' -> (37, 100); None se non si legge."""
    match = re.match(r"\s*(\d+)\s*/\s*(\d+)", text or "")
    return (int(match[1]), int(match[2])) if match else None


def wait_process(proc, progress_path, on_progress, first_timeout, idle_timeout, poll=0.25):
    """Aspetta la fine di proc leggendo l'avanzamento. False se scade: first_timeout senza il
    primo avanzamento (il permesso di Windows), poi idle_timeout senza novita'."""
    last, since, limit = None, time.monotonic(), first_timeout
    while True:
        finished = proc.poll() is not None
        try:
            with open(progress_path, encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read().strip()
        except OSError:
            text = ""
        if text and text != last:
            last, since, limit = text, time.monotonic(), idle_timeout
            step = parse_progress(text)
            if step and on_progress:
                on_progress(*step)
        if finished:
            return True
        if time.monotonic() - since > limit:
            return False
        time.sleep(poll)


def add_addresses(items, on_progress=None):
    """items = [(ip, prefix, indice della scheda)] -> {ip: (ok, messaggio)}, un solo permesso."""
    items = list(items)
    if not items:
        return {}
    if sys.platform.startswith("linux"):
        return _linux_add(items)
    return run_elevated(add_script, lambda path: write_items(path, items), on_progress)


def remove_addresses(ips, on_progress=None):
    ips = list(ips)
    if not ips:
        return {}
    if sys.platform.startswith("linux"):
        return _linux_remove(ips)
    return run_elevated(remove_script, lambda path: write_ips(path, ips), on_progress)


def wait_usable(ip, timeout=USABLE_WAIT_S):
    """Aspetta che il PC possa usare ip, appena aggiunto: finche' Windows controlla i doppioni
    l'indirizzo e' "Tentative" e non ci si apre una porta (WinError 10049)."""
    end = time.monotonic() + timeout
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind((ip, 0))
            return True
        except OSError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.25)


def wait_for(ips, present, timeout=ADDRESS_WAIT_S):
    """Aspetta che gli indirizzi compaiano fra quelli del PC (present: funzione che li elenca)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if set(ips) <= set(present()):
            return True
        time.sleep(0.25)
    return set(ips) <= set(present())
