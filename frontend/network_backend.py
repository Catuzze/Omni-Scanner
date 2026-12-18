"""Sezione Rete: scanner IP, cattura dei pacchetti e registro delle operazioni dell'app, sul thread UI.

Lo scanner mostra solo i dispositivi trovati: quelli che rispondono al ping o
a una porta TCP e (7.4) quelli visti mandare pacchetti nella Cattura, se sono
in una delle reti delle schede di questo PC. Chi non risponde non compare.

Il produttore della scheda di rete viene dal MAC (core/oui.py): l'elenco si
carica in un thread alla prima occasione, mai sul thread dell'interfaccia;
finche' non c'e' la colonna resta vuota.
"""
import csv
import ipaddress
import threading
from collections import deque
from datetime import datetime
from itertools import islice

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot, SLOT
from PySide6.QtNetwork import QAbstractSocket, QHostInfo, QNetworkInterface

from core import network, oui
from core.i18n import tr
from .capture_backend import CaptureBackend
from .models import ListModel

# colonne dell'esportazione CSV (con "note"); la tabella ha anche services e tone
HOST_KEYS = ("ip", "name", "mac", "vendor", "rtt", "ports", "evidence")


def vendor_text(mac):
    """Il produttore della scheda di rete; per un MAC amministrato localmente lo dice."""
    info = oui.describe(mac)
    if info["kind"] == oui.LOCAL:
        return tr("MAC casuale o virtuale")
    return info["vendor"]


class NetworkBackend(QObject):
    changed = Signal()
    interfacesChanged = Signal()
    overviewChanged = Signal()
    activityChanged = Signal()

    def __init__(self, parent=None, settings=None):
        super().__init__(parent)
        self._rows = ListModel(HOST_KEYS + ("services", "tone", "note"), self)
        self._activity = ListModel(("time", "protocol", "peer", "result", "detail"), self)
        self._all_rows = {}         # risposte alla scansione: solo chi ha risposto
        self._seen = {}             # visti nel traffico: ip -> {"mac": ...}
        self._names = {}            # nomi annunciati nel traffico (DHCP, NetBIOS, mDNS, BACnet)
        self._dns = {}              # nomi dal DNS inverso
        self._macs = {}             # ip -> MAC visti mandare pacchetti (due = indirizzo doppio?)
        self._vendors = {}          # MAC -> produttore (quando l'elenco OUI e' in memoria)
        self._oui_loading = False
        self._settings = settings
        self._local_nets = []
        self._own_ips = set()
        self._events = deque(maxlen=3000)
        self._activity_dirty = self._hosts_dirty = False
        self._queue = deque()
        self._filter = ""
        self._activity_filter = ""
        self._busy = False
        self._recording = True
        self._done = self._total = self._generation = 0
        self._error = ""
        self._stop = threading.Event()
        self._interfaces = []
        self._lookups = {}
        self.refreshInterfaces()
        self._capture = CaptureBackend(on_learn=self.learn, on_clear=self.forgetTraffic, parent=self)
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._flush)
        self._timer.start()

    @Property("QVariantList", notify=overviewChanged)
    def overviewHosts(self):
        # Independent of the search filter in the scanner.
        return [self._host_row(ip) for ip in self._ips()[:3]]

    @Property("QVariantList", notify=activityChanged)
    def recentActivity(self):
        return [dict(row) for row in islice(reversed(self._events), 5)]

    @Property(QObject, constant=True)
    def hosts(self): return self._rows

    @Property(QObject, constant=True)
    def activity(self): return self._activity

    @Property(QObject, constant=True)
    def capture(self): return self._capture

    @Property(bool, notify=changed)
    def busy(self): return self._busy

    @Property(bool, notify=changed)
    def recording(self): return self._recording

    @Property(int, notify=changed)
    def done(self): return self._done

    @Property(int, notify=changed)
    def total(self): return self._total

    @Property(int, notify=changed)
    def found(self): return len(set(self._all_rows) | set(self._seen))

    @Property(int, notify=changed)
    def foundInTraffic(self): return len(set(self._seen) - set(self._all_rows))

    @Property(str, notify=changed)
    def error(self): return self._error

    @Property("QVariantList", notify=interfacesChanged)
    def interfaces(self): return self._interfaces

    @Slot()
    def refreshInterfaces(self):
        rows, nets, own = [], [], set()
        for iface in QNetworkInterface.allInterfaces():
            if not iface.flags() & QNetworkInterface.IsUp:
                continue
            for entry in iface.addressEntries():
                if entry.ip().protocol() != QAbstractSocket.IPv4Protocol or entry.ip().isLoopback():
                    continue
                ip = entry.ip().toString()
                prefix = entry.prefixLength()
                own.add(ip)
                if 0 < prefix <= 32:
                    nets.append(ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False))
                # Proposta /24 sulle reti grandi; l'utente puo' cambiarla esplicitamente.
                subnet = str(ipaddress.IPv4Network(f"{ip}/{max(24, prefix)}", strict=False))
                rows.append({"label": f"{iface.humanReadableName()} · {ip}/{prefix}", "ip": ip, "subnet": subnet,
                             "prefix": prefix})
        self._interfaces, self._local_nets, self._own_ips = rows, nets, own
        self.interfacesChanged.emit()

    @Slot(str)
    def filterHosts(self, text):
        self._filter = text.lower().strip()
        self._render_hosts()

    @Slot(str)
    def filterActivity(self, text):
        self._activity_filter = text.lower().strip()
        self._render_activity()

    def _ips(self):
        return sorted(set(self._all_rows) | set(self._seen),
                      key=lambda a: int(ipaddress.IPv4Address(a)))

    def _vendor(self, mac):
        """Il produttore dalla cache. Se l'elenco OUI non e' ancora in memoria lo si carica in un
        thread (circa 80 ms) e per ora resta vuoto: a caricamento finito le righe si ridisegnano."""
        if not mac:
            return ""
        if not oui.ready():
            self._load_vendors()
            return ""
        text = self._vendors.get(mac)
        if text is None:
            text = self._vendors[mac] = vendor_text(mac)
        return text

    def _load_vendors(self):
        if self._oui_loading:
            return
        self._oui_loading = True

        def work():
            try:
                oui.available()
            finally:
                self._queue.append((None, "oui", None))
        threading.Thread(target=work, daemon=True).start()

    def _host_row(self, ip):
        active, seen = self._all_rows.get(ip), self._seen.get(ip)
        evidence = [active.get("evidence", "")] if active else []
        if seen:
            evidence.append(tr("traffico"))
        names = [n for n in (self._dns.get(ip, ""), self._names.get(ip, "")) if n]
        name = " · ".join(dict.fromkeys(names))
        if ip in self._own_ips:
            name = (name + " " if name else "") + tr("(questo PC)")
        macs = self._macs.get(ip, set())
        mac = (active or {}).get("mac") or (seen or {}).get("mac", "")
        ports = (active or {}).get("ports", "")
        return {"ip": ip, "name": name, "mac": mac, "vendor": self._vendor(mac),
                "rtt": (active or {}).get("rtt", "—"), "ports": ports, "services": ports,
                "evidence": " + ".join(e for e in evidence if e),
                "tone": "warning" if len(macs) > 1 else "",
                "note": tr("Stesso indirizzo IP da MAC diversi: {0}").format(", ".join(sorted(macs)))
                if len(macs) > 1 else ""}

    def _render_hosts(self):
        rows = [self._host_row(ip) for ip in self._ips()]
        # il filtro cerca nei valori della riga (anche il produttore)
        self._rows.replace([r for r in rows if self._filter in " ".join(str(v) for v in r.values()).lower()])
        self._hosts_dirty = False
        self.overviewChanged.emit()

    def retranslate(self):
        """La lingua e' cambiata: il produttore ("MAC casuale o virtuale") si rifa'."""
        self._vendors.clear()
        self._render_hosts()

    def _render_activity(self):
        self._activity.replace([r for r in self._events
                                if self._activity_filter in " ".join(str(v) for v in r.values()).lower()])
        self._activity_dirty = False
        self.activityChanged.emit()

    def record(self, protocol, peer, result, detail):
        """Solo dal thread UI (anche Backend.log). I pacchetti sono nella Cattura."""
        if self._recording:
            self._events.append({"time": datetime.now().strftime("%H:%M:%S.%f")[:-3],
                                 "protocol": protocol, "peer": peer, "result": result, "detail": detail})
            self._activity_dirty = True

    @Slot()
    def toggleRecording(self):
        self._recording = not self._recording
        self.changed.emit()

    @Slot()
    def clearActivity(self):
        self._events.clear()
        self._render_activity()

    # ------------------------------------------------------------ dal traffico
    def _local(self, ip):
        try:
            address = ipaddress.IPv4Address(ip)
        except ValueError:
            return False
        return any(address in net and (net.prefixlen >= 31 or address not in (net.network_address,
                                                                               net.broadcast_address))
                   for net in self._local_nets)

    def learn(self, entries):
        """Dalla Cattura: (ip, mac, nome, mittente). Solo chi ha mandato un
        pacchetto diventa un dispositivo; i nomi completano le righe."""
        for ip, mac, name, sender in entries:
            already = self._seen.get(ip)
            if already is not None and sender and not name and (not mac or mac == already["mac"]):
                continue                    # il caso di quasi tutti i pacchetti: niente di nuovo
            if not self._local(ip):
                continue
            if name and self._names.get(ip) != name:
                self._names[ip] = name
                self._hosts_dirty = True
            if not sender:
                continue
            row = self._seen.get(ip)
            if row is None:
                row = self._seen[ip] = {"mac": ""}
                self._hosts_dirty = True
                if ip not in self._all_rows:
                    self._resolve_name(ip)
            if mac and mac != row["mac"]:
                known = self._macs.setdefault(ip, set())
                if mac not in known:
                    known.add(mac)
                    self._hosts_dirty = True
                    if len(known) == 2:
                        self.record("ARP", ip, tr("IP doppio?"),
                                    tr("Stesso indirizzo IP da MAC diversi: {0}").format(", ".join(sorted(known))))
                row["mac"] = mac

    @Slot()
    def forgetTraffic(self):
        """La Cattura e' stata svuotata: via i dispositivi visti solo nel traffico."""
        self._seen.clear()
        self._macs.clear()
        self._names.clear()
        self._render_hosts()
        self.changed.emit()

    # ------------------------------------------------------------ scansione
    def _cancel_lookups(self):
        for lookup in self._lookups:
            QHostInfo.abortHostLookup(lookup)
        self._lookups.clear()

    @Slot(str, result=int)
    def portCount(self, text):
        try:
            return len(network.ports(text))
        except ValueError:
            return 0

    @Slot(str, str, str, str)
    def start(self, subnet, port_text, timeout_text, source):
        if self._busy:
            return
        try:
            hosts, scan_ports = network.targets(subnet), network.ports(port_text)
            timeout = float(timeout_text.replace(",", "."))
            if not 0.1 <= timeout <= 3:
                raise ValueError(tr("Timeout: da 0,1 a 3 secondi"))
            if source:
                ipaddress.IPv4Address(source)
        except ValueError as exc:
            self._error = str(exc)
            self.changed.emit()
            return
        self._cancel_lookups()
        self._generation += 1
        generation = self._generation
        self._stop = threading.Event()
        stop = self._stop
        self._queue.clear()
        self._all_rows.clear()
        self._load_vendors()                # l'elenco dei produttori, in un thread
        self._render_hosts()
        self._busy, self._done, self._total, self._error = True, 0, len(hosts), ""
        self.record("IP", subnet, tr("Avvio"), ", ".join(map(str, scan_ports)))
        self.changed.emit()

        def put(kind, data):
            self._queue.append((generation, kind, data))

        def work():
            error, macs = "", {}
            try:
                network.scan(hosts, scan_ports, timeout, stop, lambda row: put("host", row),
                             lambda row: put("event", row), source)
                if not stop.is_set():
                    macs = network.arp_cache()
            except Exception as exc:
                error = str(exc)
            put("finish", (error, macs))

        threading.Thread(target=work, daemon=True).start()

    @Slot()
    def stop(self):
        self._stop.set()
        self._cancel_lookups()
        self.changed.emit()

    def _resolve_name(self, ip, generation=None):
        if ip in self._dns or any(pending == ip for pending, _gen in self._lookups.values()):
            return
        lookup = QHostInfo.lookupHost(ip, self, SLOT("_name_resolved(QHostInfo)"))
        self._lookups[lookup] = (ip, self._generation if generation is None else generation)

    @Slot(QHostInfo)
    def _name_resolved(self, info):
        ip, _generation = self._lookups.pop(info.lookupId(), ("", -1))
        if ip and info.error() == QHostInfo.NoError:
            name = info.hostName()
            self._dns[ip] = name if name != ip else ""
            if ip in self._all_rows or ip in self._seen:
                self._render_hosts()

    def _flush(self):
        dirty = False
        while self._queue:
            generation, kind, data = self._queue.popleft()
            if kind == "oui":               # l'elenco dei produttori e' in memoria: vale per tutte le righe
                dirty = True
                continue
            if generation != self._generation:
                continue
            if kind == "host":
                self._done += 1
                ip = data["ip"]
                if data["alive"]:           # chi non risponde non compare
                    self._all_rows[ip] = {
                        "rtt": f"{data['rtt']:g} ms" if data["rtt"] is not None else "—",
                        "ports": ", ".join(f"{p} ({network.SERVICES[p]}?)" if p in network.SERVICES else str(p)
                                           for p in data["ports"]),
                        "evidence": data["evidence"], "mac": ""}
                    if not self._stop.is_set():
                        self._resolve_name(ip, generation)
                dirty = True
            elif kind == "event":
                state = {"reply": tr("Risponde"), "open": tr("Aperta"), "closed": tr("Chiusa"),
                         "unknown": tr("Nessuna risposta")}[data["result"]]
                self.record(data["protocol"], data["peer"], state,
                            f"{data['ms']:g} ms" if data["ms"] is not None else "")
            else:
                self._error, macs = data
                for ip, row in self._all_rows.items():
                    row["mac"] = macs.get(ip, "")
                self._busy = False
                self.record("IP", "", tr("Fermata") if self._stop.is_set() else tr("Completata"),
                            self._error or tr("{0} indirizzi provati, {1} rispondono").format(
                                self._done, len(self._all_rows)))
                dirty = True
        if dirty or self._hosts_dirty:
            self._render_hosts()
            self.changed.emit()
        if self._activity_dirty:
            self._render_activity()

    @Slot(QUrl, bool)
    def exportCsv(self, url, activity):
        rows = self._activity.items if activity else self._rows.items
        keys = ("time", "protocol", "peer", "result", "detail") if activity else HOST_KEYS + ("note",)
        path = url.toLocalFile()
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow(keys)
                for row in rows:
                    # I nomi DNS e i messaggi remoti non devono diventare formule in Excel.
                    writer.writerow("'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
                                    for value in (str(row.get(k, "")) for k in keys))
            self._error = ""
            self.record("CSV", path, tr("Salvato"), str(len(rows)))
        except OSError as exc:
            self._error = str(exc)
        self.changed.emit()

    def shutdown(self):
        self._stop.set()
        self._generation += 1
        self._cancel_lookups()
        self._timer.stop()
        self._capture.shutdown()
