"""Pagina Cattura (7.4): i pacchetti della rete.

Il thread di cattura legge e riconosce i pacchetti (core.dissect) e li mette
in una coda; il timer del thread UI li prende ogni 200 ms, li tiene (al massimo
MAX_KEPT, i piu' vecchi escono), applica il filtro e aggiorna l'elenco. Il
dettaglio di un pacchetto si rifa' quando lo si sceglie.

Chi manda un pacchetto e i nomi annunciati passano allo scanner IP
(`on_learn`): cosi' lo scanner mostra anche i dispositivi visti nel traffico.
"""
import ctypes
import os
import subprocess
import sys
import threading
from collections import Counter, deque
from datetime import datetime
from html import escape

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Property, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface

from core import capture, dissect, oui
from core.i18n import tr
from core.packet_filter import compile_filter

MAX_KEPT = 50000
FILTER_INLINE = 5000          # 7.18.4: fino a tanti pacchetti il filtro si applica subito, oltre in un thread
HEX_LIMIT = 16384
LINK_NAMES = {dissect.LINKTYPE_ETHERNET: "Ethernet", dissect.LINKTYPE_RAW: "IP", dissect.LINKTYPE_IPV4: "IPv4",
              dissect.LINKTYPE_IPV6: "IPv6", dissect.LINKTYPE_NULL: "Loopback"}


class Captured:
    __slots__ = ("num", "ts", "data", "length", "linktype", "packet")

    def __init__(self, num, ts, data, length, linktype, packet):
        self.num, self.ts, self.data, self.length, self.linktype, self.packet = num, ts, data, length, linktype, packet


class PacketModel(QAbstractListModel):
    """L'elenco dei pacchetti mostrati: le righe si fanno quando la vista le chiede."""
    ROLES = ("no", "time", "src", "dst", "protocol", "length", "info", "tone")
    countChanged = Signal()
    shifted = Signal(int)                   # righe tolte in cima: la riga scelta scende di tante

    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner
        self._roles = {Qt.UserRole + i: name for i, name in enumerate(self.ROLES)}
        self.rows = []

    def roleNames(self):
        return {value: name.encode() for value, name in self._roles.items()}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def _value(self, item, name):
        if name == "no":
            return item.num
        if name == "time":
            return f"{item.ts - self._owner.t0:.6f}"
        if name == "length":
            return item.length
        return getattr(item.packet, name)          # src, dst, protocol, info, tone

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        name = self._roles.get(role)
        return self._value(self.rows[index.row()], name) if name else None

    @Property(int, notify=countChanged)
    def count(self):
        return len(self.rows)

    @Slot(int, result="QVariantMap")
    def get(self, row):
        if not 0 <= row < len(self.rows):
            return {}
        item = self.rows[row]
        out = {name: self._value(item, name) for name in self.ROLES}
        p = item.packet
        out.update(key=p.key, srcIp=p.fields.get("ip.src") or p.fields.get("ipv6.src", ""),
                   dstIp=p.fields.get("ip.dst") or p.fields.get("ipv6.dst", ""))
        return out

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()
        self.countChanged.emit()

    def extend(self, rows):
        if not rows:
            return
        start = len(self.rows)
        self.beginInsertRows(QModelIndex(), start, start + len(rows) - 1)
        self.rows.extend(rows)
        self.endInsertRows()
        self.countChanged.emit()

    def drop_before(self, num):
        """Toglie in cima le righe dei pacchetti usciti dalla memoria."""
        count = 0
        while count < len(self.rows) and self.rows[count].num < num:
            count += 1
        if count:
            self.beginRemoveRows(QModelIndex(), 0, count - 1)
            del self.rows[:count]
            self.endRemoveRows()
            self.countChanged.emit()
            self.shifted.emit(count)


class CaptureBackend(QObject):
    changed = Signal()
    detailChanged = Signal()
    interfacesChanged = Signal()
    message = Signal(str, str)              # testo, tono: per il toast della pagina
    exitDecided = Signal()                  # l'app si chiude (Riavvia come amministratore): Main.qml non chiede piu'

    def __init__(self, on_learn=None, on_clear=None, parent=None):
        super().__init__(parent)
        self._on_learn = on_learn or (lambda entries: None)
        self._on_clear = on_clear or (lambda: None)
        self._packets = PacketModel(self)
        self._store = deque()
        self._queue = deque()
        self._next = 1
        self.t0 = 0.0
        self._has_t0 = False
        self._generation = 0
        self._stop = threading.Event()
        self._running = self._loading = self._waiting = False
        self._error = ""
        self._source = ""
        self._dropped = 0
        self._stats = Counter()
        self._stat_names = {}
        self._filter = None
        self._filter_text = self._filter_error = ""
        self._filter_job = 0                # 7.18.4: il filtro su tutti i pacchetti gira in un thread
        self._filter_failures = 0
        self._interfaces = []
        self._engine = self._engine_text = ""
        self._selected = None
        self._detail = []
        self._revision = 0
        self.refreshInterfaces()
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._flush)
        self._timer.start()

    # ------------------------------------------------------------ proprieta'
    @Property(QObject, constant=True)
    def packets(self): return self._packets

    @Property(bool, notify=changed)
    def running(self): return self._running

    @Property(bool, notify=changed)
    def waitingPermission(self): return self._waiting

    @Property(bool, notify=changed)
    def loading(self): return self._loading

    @Property(int, notify=changed)
    def total(self): return len(self._store)

    @Property(int, notify=changed)
    def dropped(self): return self._dropped

    @Property(str, notify=changed)
    def error(self): return self._error

    @Property(str, notify=changed)
    def source(self): return self._source

    @Property(str, notify=changed)
    def filterText(self): return self._filter_text

    @Property(str, notify=changed)
    def filterError(self): return self._filter_error

    @Property("QVariantList", notify=changed)
    def stats(self):
        return [{"key": key, "name": self._stat_names.get(key, key), "count": count}
                for key, count in self._stats.most_common(10)]

    @Property("QVariantList", notify=interfacesChanged)
    def interfaces(self): return self._interfaces

    @Property(str, notify=interfacesChanged)
    def engine(self): return self._engine

    @Property(str, notify=interfacesChanged)
    def engineText(self): return self._engine_text

    @Property(bool, notify=interfacesChanged)
    def canCapture(self): return bool(self._engine)

    @Property(bool, constant=True)
    def isAdmin(self): return capture.is_admin()

    @Property(str, constant=True)
    def npcapUrl(self): return capture.NPCAP_URL

    @Property("QVariantList", notify=detailChanged)
    def detail(self): return self._detail

    @Property(int, notify=detailChanged)
    def detailRevision(self): return self._revision

    @Property(int, notify=detailChanged)
    def selectedNumber(self): return self._selected.num if self._selected else -1

    # ------------------------------------------------------------ schede
    @Slot()
    def refreshInterfaces(self):
        names = {}
        for iface in QNetworkInterface.allInterfaces():
            for entry in iface.addressEntries():
                if entry.ip().protocol() == QAbstractSocket.IPv4Protocol:
                    names[entry.ip().toString()] = iface.humanReadableName()
        rows, self._engine, self._engine_text = [], "", ""
        npcap = capture.Npcap.get()
        if npcap is not None:
            self._engine, self._engine_text = "npcap", npcap.version()
            try:
                devices = npcap.devices()
            except capture.CaptureError as exc:
                devices, self._error = [], str(exc)
            for device in devices:
                human = next((names[ip] for ip in device["ips"] if ip in names), "")
                label = tr("Loopback (questo PC)") if device["loopback"] else human or device["description"] or device["name"]
                if device["ips"]:
                    label += " · " + ", ".join(device["ips"])
                rows.append({"label": label, "id": device["name"], "ip": (device["ips"] or [""])[0], "kind": "npcap",
                             "detail": device["description"], "loopback": device["loopback"]})
            # prima le schede con un indirizzo, il loopback in fondo
            rows.sort(key=lambda r: (r["loopback"], not r["ip"]))
        elif capture.is_admin():
            self._engine, self._engine_text = "raw", (tr("socket raw di Windows, solo IPv4") if sys.platform == "win32" else tr("socket raw, solo IPv4"))
            for ip, human in names.items():
                if not ip.startswith("127."):
                    rows.append({"label": f"{human} · {ip}", "id": ip, "ip": ip, "kind": "raw", "detail": "",
                                 "loopback": False})
        self._interfaces = rows
        self.interfacesChanged.emit()

    # ------------------------------------------------------------ cattura
    @Slot(int)
    def start(self, index):
        if self._running or self._loading:
            return
        if not 0 <= index < len(self._interfaces):
            self._error = tr("Scegli una scheda di rete")
            self.changed.emit()
            return
        iface = self._interfaces[index]
        try:
            source = (capture.open_source(iface["id"]) if iface["kind"] == "npcap"
                      else capture.RawSource(iface["id"]))
        except capture.CaptureError as exc:
            self._error = str(exc)
            self.changed.emit()
            return
        dissect.object_text(8 << 22)                # nomi BACnet: la libreria si carica qui, non nel thread
        self._reset()
        self._generation += 1
        generation = self._generation
        self._stop = threading.Event()
        stop = self._stop
        self._running, self._error, self._source = True, "", iface["label"]
        # 7.33, Linux: la cattura parte quando il sistema ha avuto la password
        self._waiting = source.linktype is None
        if self._waiting:
            source.on_ready = lambda: self._queue.append(("ready", generation))

        def on_packet(ts, data, length):
            linktype = source.linktype
            self._queue.append(("packet", generation, ts, data, length, linktype, dissect.dissect(data, linktype)))

        def work():
            error = ""
            try:
                capture.capture_loop(source, stop, on_packet)
            except capture.CaptureError as exc:
                error = str(exc)
            except Exception as exc:                # la cattura non deve far cadere l'app
                error = f"{type(exc).__name__}: {exc}"
            self._queue.append(("end", generation, error))

        threading.Thread(target=work, daemon=True).start()
        # produttori delle schede (core/oui.py) per il dettaglio dei pacchetti: il file si legge
        # qui in un thread, non quando si sceglie un pacchetto (quello avviene nell'interfaccia)
        threading.Thread(target=oui.available, daemon=True).start()
        self.changed.emit()

    @Slot()
    def stop(self):
        self._stop.set()

    @Slot()
    def clear(self):
        """Svuota l'elenco; la cattura, se c'e', continua."""
        self._reset()
        self._on_clear()
        self.changed.emit()

    def _reset(self):
        self._store.clear()
        self._packets.set_rows([])
        self._stats.clear()
        self._dropped = 0
        self._has_t0 = False
        self._select(None)

    def _flush(self):
        new, end, loaded = [], None, False
        while self._queue:
            item = self._queue.popleft()
            if item[1] != self._generation:
                continue
            if item[0] == "packet":
                _kind, _gen, ts, data, length, linktype, packet = item
                new.append(self._captured(ts, data, length, linktype, packet))
            elif item[0] == "filtered":
                if new:                      # prima i pacchetti arrivati, poi il filtro
                    self._add(new)
                    new = []
                self._filtered(*item[2:])
                loaded = True
            elif item[0] == "ready":
                self._waiting = False
                loaded = True
            elif item[0] == "end":
                end = item[2]
            else:
                self._file_loaded(*item[2:])
                loaded = True
        if new:
            self._add(new)
        if end is not None:
            self._running = self._waiting = False
            if end:
                self._error = end
        if new or end is not None or loaded:
            self.changed.emit()

    def _captured(self, ts, data, length, linktype, packet):
        if not self._has_t0:
            self.t0, self._has_t0 = ts, True
        item = Captured(self._next, ts, data, length, linktype, packet)
        self._next += 1
        return item

    def _add(self, new, learn=True):
        """learn=False per i file: gli indirizzi di un'altra rete non sono dispositivi di questa."""
        self._store.extend(new)
        over = len(self._store) - MAX_KEPT
        if over > 0:
            for _ in range(over):
                self._store.popleft()
            self._dropped += over
            first = self._store[0].num
            self._packets.drop_before(first)
            if self._selected is not None and self._selected.num < first:
                self._select(None)
            kept = [item for item in new if item.num >= first]
        else:
            kept = new
        self._packets.extend([item for item in kept if self._matches(item)] if self._filter else kept)
        learned = []
        for item in new:
            p = item.packet
            key = p.key or p.protocol
            self._stats[key] += 1
            self._stat_names.setdefault(key, p.protocol)
            if learn:
                learned.extend(p.learn)
        if learned:
            self._on_learn(learned)

    def _matches(self, item):
        try:
            return self._filter(item.packet)
        except Exception:
            # 7.18.4: il pacchetto resta nascosto, ma lo si dice (prima spariva in silenzio)
            self._filter_failures += 1
            if self._filter_failures == 1:
                self.message.emit(tr("Filtro: alcuni pacchetti non si possono valutare e restano nascosti"), "warning")
            return False

    # ------------------------------------------------------------ filtro
    @Slot(str, result=str)
    def checkFilter(self, text):
        """"" se il filtro va bene, altrimenti il motivo (il campo si colora)."""
        try:
            compile_filter(text)
            return ""
        except ValueError as exc:
            return str(exc)

    @Slot(str)
    def setFilter(self, text):
        try:
            predicate = compile_filter(text)
        except ValueError as exc:
            self._filter_text, self._filter_error = text, str(exc)
            self.changed.emit()
            return
        self._filter, self._filter_text, self._filter_error = predicate, text.strip(), ""
        self._filter_failures = 0
        self._filter_job += 1
        if not predicate or len(self._store) <= FILTER_INLINE:
            self._packets.set_rows([item for item in self._store if self._matches(item)] if predicate else self._store)
            self._select(None)
            self.changed.emit()
            return
        # 7.18.4 (prestazioni): fino a 50000 pacchetti valutati sul thread dell'interfaccia
        # fermavano la finestra; ora in un thread, e il risultato torna dal _flush
        snapshot, job, generation = list(self._store), self._filter_job, self._generation
        last = snapshot[-1].num if snapshot else 0

        def work():
            failures, rows = 0, []
            for item in snapshot:
                try:
                    if predicate(item.packet):
                        rows.append(item)
                except Exception:
                    failures += 1
            self._queue.append(("filtered", generation, job, rows, last, failures))

        self._filter_pending = threading.Event()
        pending = self._filter_pending

        def run():
            try:
                work()
            finally:
                pending.set()

        threading.Thread(target=run, daemon=True).start()
        self.changed.emit()

    def _wait_filter(self):
        """Per chi usa i pacchetti mostrati (Salva): aspetta il filtro ancora in corso."""
        pending = getattr(self, "_filter_pending", None)
        if pending is not None and not pending.is_set():
            pending.wait(30)
            self._flush()

    def _filtered(self, job, rows, last, failures):
        if job != self._filter_job:
            return                           # un filtro piu' nuovo e' gia' partito
        first = self._store[0].num if self._store else 0
        later = [item for item in self._store if item.num > last and self._matches(item)]
        self._packets.set_rows([item for item in rows if item.num >= first] + later)
        self._select(None)
        self._filter_failures += failures
        if failures:
            self.message.emit(tr("Filtro: {0} pacchetti non si possono valutare e restano nascosti").format(failures),
                              "warning")

    # ------------------------------------------------------------ dettaglio
    @Slot(int)
    def select(self, row):
        rows = self._packets.rows
        self._select(rows[row] if 0 <= row < len(rows) else None)

    def _select(self, item):
        self._selected = item
        self._detail = [] if item is None else self._layers(item)
        self._revision += 1
        self.detailChanged.emit()

    def _layers(self, item):
        p = dissect.dissect(item.data, item.linktype, detail=True)
        when = datetime.fromtimestamp(item.ts).strftime("%d/%m/%Y %H:%M:%S.%f") if item.ts else "—"
        frame = {"title": tr("Pacchetto {0}: {1} byte sulla linea, {2} catturati").format(
                     item.num, item.length, len(item.data)),
                 "start": 0, "length": len(item.data), "fields": [
                     {"name": tr("Arrivato"), "value": when, "start": 0, "length": 0},
                     {"name": tr("Dall'inizio della cattura"), "value": f"{item.ts - self.t0:.6f} s", "start": 0,
                      "length": 0},
                     {"name": tr("Collegamento"), "value": LINK_NAMES.get(item.linktype, str(item.linktype)),
                      "start": 0, "length": 0}]}
        layers = [frame]
        for layer in p.tree:
            layers.append({"title": layer.title, "start": layer.start, "length": layer.length,
                           "fields": [{"name": name, "value": value, "start": start, "length": length}
                                      for name, value, start, length in layer.fields]})
        return layers

    @Slot(int, int, str, str, str, result=str)
    def hexHtml(self, start, length, highlight, text, faint):
        """L'esadecimale del pacchetto scelto, con i byte [start, start+length) evidenziati."""
        data = self._selected.data[:HEX_LIMIT] if self._selected else b""
        stop = start + length if length > 0 else -1

        def cell(content, marked):
            content = escape(content).replace(" ", "&nbsp;")
            return f'<span style="background-color:{highlight};color:{text}">{content}</span>' if marked else content

        lines = []
        for offset in range(0, len(data), 16):
            chunk = data[offset:offset + 16]
            hexes, chars = [], []
            for i in range(16):
                gap = "  " if i == 7 else " "
                if i >= len(chunk):
                    hexes.append(cell("  " + gap, False))
                    continue
                position = offset + i
                marked = start <= position < stop
                # lo spazio dopo il byte e' evidenziato solo se lo e' anche il byte dopo, sulla stessa riga
                joined = marked and position + 1 < stop and i + 1 < len(chunk)
                hexes.append(cell(f"{chunk[i]:02x}" + (gap if joined else ""), marked) + ("" if joined else cell(gap, False)))
                chars.append(cell(chr(chunk[i]) if 32 <= chunk[i] < 127 else ".", marked))
            lines.append(f'<span style="color:{faint}">{offset:04x}</span>&nbsp;&nbsp;' + "".join(hexes)
                         + "&nbsp;" + "".join(chars))
        if self._selected and len(self._selected.data) > HEX_LIMIT:
            lines.append(escape(tr("… altri {0} byte").format(len(self._selected.data) - HEX_LIMIT)))
        return "<br>".join(lines)

    # ------------------------------------------------------------ file
    @Slot("QUrl")
    def openFile(self, url):
        path = url.toLocalFile()
        if not path or self._loading:
            return
        self._stop.set()
        self._running = False
        self._generation += 1
        generation = self._generation
        self._loading, self._error = True, ""
        self.changed.emit()
        dissect.object_text(8 << 22)

        def work():
            oui.available()                         # produttori per il dettaglio (vedi start)
            try:
                packets, truncated = capture.read_capture(path, MAX_KEPT)
                result = ([(ts, data, length, link, dissect.dissect(data, link)) for ts, data, length, link in packets],
                          truncated, "")
            except (OSError, capture.CaptureError) as exc:
                result = ([], False, str(exc))
            except Exception as exc:  # noqa: BLE001 - senza risultato la pagina resterebbe in caricamento
                result = ([], False, tr("errore interno {0}: {1}").format(type(exc).__name__, exc))
            self._queue.append(("file", generation, path, *result))

        threading.Thread(target=work, daemon=True).start()

    def _file_loaded(self, path, packets, truncated, error):
        self._loading = False
        if error:
            self._error = tr("Il file non si apre: {0}").format(error)
            return
        self._reset()
        self._source = os.path.basename(path)
        self._add([self._captured(*item) for item in packets], learn=False)
        self.message.emit(tr("Aperti {0} pacchetti da {1}").format(len(packets), self._source)
                          + (" " + tr("(solo i primi {0})").format(MAX_KEPT) if truncated else ""),
                          "warning" if truncated else "success")

    @Slot("QUrl")
    def saveFile(self, url):
        """Salva i pacchetti mostrati (tutti, se il filtro e' vuoto)."""
        path = url.toLocalFile()
        if not path:
            return
        if not path.lower().endswith((".pcap", ".pcapng")):
            path += ".pcap"
        self._wait_filter()                 # 7.18.4: il filtro puo' essere ancora in corso
        rows = self._packets.rows
        try:
            capture.write_capture(path, [(item.ts, item.data, item.length, item.linktype) for item in rows])
        except OSError as exc:
            self._error = tr("Il file non si salva: {0}").format(exc)
            self.changed.emit()
            return
        self.message.emit(tr("Salvati {0} pacchetti in {1}").format(len(rows), os.path.basename(path)), "success")

    # ------------------------------------------------------------ amministratore
    @Slot()
    def restartAsAdmin(self):
        """Riapre l'app come amministratore (Windows chiede il permesso) e chiude questa."""
        if sys.platform != "win32":
            return
        args = sys.argv[1:] if getattr(sys, "frozen", False) else [os.path.abspath(sys.argv[0])] + sys.argv[1:]
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, subprocess.list2cmdline(args),
                                                     os.getcwd(), 1)
        if result > 32:
            self.exitDecided.emit()
            QGuiApplication.quit()
        else:
            self._error = tr("Avvio come amministratore annullato")
            self.changed.emit()

    def shutdown(self):
        self._stop.set()
        self._generation += 1
        self._timer.stop()
