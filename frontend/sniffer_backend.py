"""Ascolto bus (7.19): `backend.sniffer`, la pagina che ascolta un bus RS-485 senza trasmettere.

La logica sta in core/sniffer.py (frame, statistiche, ricerca di velocita' e formato) e in
core/sniffer_demo.py (il bus simulato della Demo). Qui:
- i campi (porta, protocollo, velocita', formato e le opzioni rare), salvati in `listen/*`;
- Avvia ascolto / Ferma e Rileva parametri, sempre in sottofondo (l'apertura della porta, la
  ricerca e la chiusura non si aspettano mai sul thread dell'interfaccia);
- l'aggiornamento della pagina a ritmo fisso (`REFRESH_MS`): il bus puo' fare centinaia di frame
  al secondo, la tabella si aggiorna 4 volte al secondo con quelli nuovi, non a ogni frame;
- filtro, pausa della vista (l'ascolto continua), Svuota, CSV di frame e registri nel lavoro;
- il log: avvio e fine, parametri trovati, il primo errore di una serie, la prima eccezione di
  ogni slave, gli slave che smettono di rispondere e tornano (mai un frame per riga).

La porta seriale e' una sola: la stessa porta non si puo' ascoltare mentre il collegamento
Modbus la usa, e viceversa (lo controllano `port_busy` dal Backend e `port_in_use` qui).
"""
import os
import time

from PySide6.QtCore import Property, QTimer, QUrl, Signal, Slot

from core import decoding as dec
from core import sniffer as sn
from core import sniffer_demo as demo_bus
from core import sniffer_modbus as mb
from core import sniffer_mstp as ms
from core.i18n import N_, plural, tr
from .platform_info import SERIAL_EXAMPLE
from frontend.models import ListModel
from frontend.viewmodel import ViewModel

REFRESH_MS = 250                # la pagina si aggiorna 4 volte al secondo
VIEW_MAX = 2000                 # righe nella tabella dei frame (il CSV ha tutti quelli tenuti)
ERROR_SERIES_S = 10.0           # errori a meno di 10 s l'uno dall'altro sono la stessa serie
SAVED = {"port": SERIAL_EXAMPLE, "protocol": "auto", "baud": "9600", "format": "8N1", "timeout": "1000",
         "keep": str(sn.MAX_FRAMES)}
FORMATS = ("8N1", "8E1", "8O1", "8N2")
KEEP_CHOICES = ("5000", "20000", "50000")
PROTOCOL_TEXT = {"auto": N_("Modbus RTU e BACnet MS/TP"), "modbus": "Modbus RTU", "mstp": "BACnet MS/TP"}
TABLE_REGTYPE = {"holding": "Holding Registers", "input": "Input Registers", "coil": "Coils",
                 "discrete": "Discrete Inputs"}
ROLE_TEXT = {"master": "master", "slave": "slave", "unknown": "?"}

FRAME_ROLES = ("index", "time", "src", "dst", "kind", "text", "ms", "hex", "tone", "protocol",
               "protocolName", "name", "crc", "service")
SLAVE_ROLES = ("slave", "requests", "responses", "exceptions", "exceptionCodes", "timeouts", "garbled",
               "avgMs", "maxMs", "lastSeen", "state")
REGISTER_ROLES = ("slave", "table", "tableName", "address", "addressText", "value", "hex", "reads",
                  "writes", "lastSeen", "lastAccess")
STATION_ROLES = ("address", "role", "frames", "tokens", "polls", "replies", "unanswered", "successor",
                 "lastSeen")


def parse_format(text):
    """'8E1' -> ('E', 1); un formato sconosciuto vale 8N1."""
    text = str(text).strip().upper()
    if len(text) == 3 and text[0] == "8" and text[1] in "NEO" and text[2] in "12":
        return text[1], int(text[2])
    return "N", 1


def _clock_text(wall, millis=True):
    if not wall:
        return ""
    text = time.strftime("%H:%M:%S", time.localtime(wall))
    return text + f".{int(wall * 1000) % 1000:03d}" if millis else text


def _duration_text(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {seconds:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


def frame_row(frame):
    """La riga della tabella dei frame (testi gia' nella lingua scelta)."""
    src, dst = sn.frame_ends(frame)
    kind = sn.kind_text(frame)
    if frame["protocol"] == "mstp":
        kind = kind.replace("BACnet ", "")
    else:
        kind = kind[:1].upper() + kind[1:]
    crc = "" if frame["synthetic"] else ("ok" if frame["ok"] else tr("errato"))
    return {
        "index": frame["index"], "time": _clock_text(frame["wall"]), "src": src, "dst": dst, "kind": kind,
        "text": frame["text"], "ms": "" if frame["response_ms"] is None else f"{frame['response_ms']:.1f}",
        "hex": frame["hex"], "tone": frame["tone"], "protocol": frame["protocol"],
        "protocolName": sn.PROTOCOL_NAMES.get(frame["protocol"], ""), "name": frame["name"], "crc": crc,
        "service": frame.get("service") or "",
    }


def _matches(row, needle):
    if not needle:
        return True
    return any(needle in str(row[key]).lower() for key in ("time", "src", "dst", "kind", "text", "hex", "name"))


class SnifferModel(ViewModel):
    fieldsChanged = Signal()
    stateChanged = Signal()
    detectChanged = Signal()
    statsChanged = Signal()
    viewChanged = Signal()
    errorChanged = Signal()
    # "Usa nel collegamento": i parametri per i campi RTU della barra di connessione Modbus
    connectionParamsChosen = Signal("QVariantMap")
    ui_error_text = N_("Ascolto bus: errore interno: {0}: {1}")

    def __init__(self, settings, log, demo, port_busy=None, connection_locked=None, address_style=None,
                 add_to_monitor=None, copy_text=None, parent=None):
        """Dal Backend: log(testo, livello), demo() -> la Demo e' accesa, port_busy(porta) -> chi
        usa la porta ("" se libera), connection_locked() -> il collegamento Modbus e' aperto,
        address_style() -> la notazione degli indirizzi della Lettura registri,
        add_to_monitor(slave, tabella, indirizzo) -> testo dell'esito, copy_text(testo)."""
        super().__init__(parent)
        self._settings = settings
        self._sink = log
        self._demo_fn = demo
        self._port_busy = port_busy or (lambda port: "")
        self._connection_locked = connection_locked or (lambda: False)
        self._address_style = address_style or (lambda: dec.ADDR_STYLE_RAW)
        self._add_to_monitor = add_to_monitor
        self._copy = copy_text
        self._fields = {key: str(settings.value(f"listen/{key}", default)) for key, default in SAVED.items()}
        self._state = "idle"            # idle | listening | stopping
        self._sniffer = None
        self._generation = 0
        self._demo_active = False
        self._listen_port = ""
        self._started_at = 0.0
        self._error = ""
        self._error_action = ""
        self._line_warning = ""
        self._paused = False
        self._filter = ""
        self._stats = {}
        self._metrics = self._empty_metrics()
        self._ring_text = ""
        self._detecting = False
        self._detect_stopping = False
        self._detect_generation = 0
        self._detect_text = ""
        self._detect_progress = 0.0
        self._detect_port = ""
        self._detect_found = {}
        # i tempi della ricerca in Demo (le prove li mettono a 0)
        self.demo_detect_delay_s = 0.003
        self._frames = ListModel(FRAME_ROLES, parent=self)
        self._slaves = ListModel(SLAVE_ROLES, parent=self)
        self._registers = ListModel(REGISTER_ROLES, parent=self)
        self._stations = ListModel(STATION_ROLES, parent=self)
        self._reset_tracking()
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self._refresh)

    def log(self, message, level="info"):
        self._sink(message, level)

    def _reset_tracking(self):
        self._seen_index = 0            # ultimo frame passato dal log
        self._view_index = 0            # ultimo frame passato alla tabella
        self._ticks = 0
        self._slave_state = {}          # slave -> "ok" | "silent"
        self._exceptions_told = set()
        self._errors_seen = 0
        self._last_error_t = None
        self._warning_told = False
        self._ring_told = False
        self._modbus_seen = False
        self._mstp_seen = False

    # ------------------------------------------------------------------ campi
    @Property("QVariantMap", notify=fieldsChanged)
    def fields(self):
        return self._fields

    @Property("QVariantList", constant=True)
    def formats(self):
        return list(FORMATS)

    @Property("QVariantList", constant=True)
    def keepChoices(self):
        return list(KEEP_CHOICES)

    @Slot(str, str)
    def setField(self, key, value):
        if key not in self._fields:
            return
        value = str(value).strip()
        if key == "protocol" and value not in sn.PROTOCOLS:
            return
        if key == "format":
            value = value.upper()
        if self._fields[key] == value:
            return
        self._fields[key] = value
        self._settings.setValue(f"listen/{key}", value)
        self.fieldsChanged.emit()

    @Property(bool, notify=fieldsChanged)
    def optionsChanged(self):
        return self._fields["timeout"] != SAVED["timeout"] or self._fields["keep"] != SAVED["keep"]

    def _line(self):
        """I parametri dei campi, o ValueError con il motivo."""
        f = self._fields
        try:
            baud = int(f["baud"])
        except ValueError:
            raise ValueError(tr("velocità \"{0}\" non valida: scrivi i baud, per esempio 9600").format(f["baud"])) from None
        if not 300 <= baud <= 921600:
            raise ValueError(tr("velocità {0} fuori dai valori ammessi (300-921600 baud)").format(baud))
        if f["format"] not in FORMATS:
            raise ValueError(tr("formato \"{0}\" non valido").format(f["format"]))
        try:
            timeout_ms = int(f["timeout"])
        except ValueError:
            timeout_ms = 0
        if not 50 <= timeout_ms <= 10000:
            raise ValueError(tr("tempo di risposta: scrivi i millisecondi, da 50 a 10000"))
        try:
            keep = int(f["keep"])
        except ValueError:
            keep = int(SAVED["keep"])
        parity, stopbits = parse_format(f["format"])
        return {"baud": baud, "parity": parity, "stopbits": stopbits, "format": f["format"],
                "timeout_s": timeout_ms / 1000.0, "keep": max(1000, min(keep, 100000)),
                "protocol": f["protocol"], "port": f["port"].strip()}

    # ------------------------------------------------------------------ stato
    @Property(str, notify=stateChanged)
    def state(self):
        return self._state

    @Property(bool, notify=stateChanged)
    def running(self):
        return self._state != "idle"

    @Property(bool, notify=stateChanged)
    def listening(self):
        return self._state == "listening"

    @Property(bool, notify=stateChanged)
    def demoActive(self):
        """L'ascolto (o la ricerca) in corso usa il bus simulato della Demo."""
        return self._demo_active and (self._state != "idle" or self._detecting)

    @Property(str, notify=stateChanged)
    def demoLine(self):
        """'Modbus RTU 19200 8E1 · BACnet MS/TP 38400 8N1': la linea simulata della Demo."""
        parts = []
        for protocol in ("modbus", "mstp"):
            baud, parity, stop = demo_bus.DEMO_LINES[protocol]
            parts.append(f"{sn.PROTOCOL_NAMES[protocol]} {baud} {sn.line_format(parity, stop)}")
        return " · ".join(parts)

    @Slot(result=bool)
    def demoMode(self):
        return bool(self._demo_fn())

    @Property(str, notify=errorChanged)
    def error(self):
        return self._error

    @Property(str, notify=errorChanged)
    def errorAction(self):
        """'disconnect': l'errore si risolve scollegandosi (la pagina mostra Disconnetti)."""
        return self._error_action

    def _set_error(self, text, action=""):
        if (text, action) != (self._error, self._error_action):
            self._error, self._error_action = text, action
            self.errorChanged.emit()

    @Property(str, notify=statsChanged)
    def lineWarning(self):
        return self._line_warning

    def port_in_use(self, port):
        """True se l'ascolto o la ricerca dei parametri tengono aperta questa porta (non in Demo)."""
        port = str(port).strip().upper()
        if not port or self._demo_active:
            return False
        if self._state != "idle" and self._listen_port.upper() == port:
            return True
        return self._detecting and self._detect_port.upper() == port

    def _check_port(self, port):
        """Il motivo per cui la porta non si puo' usare ("" se si puo') e l'azione proposta."""
        if not port:
            return tr("Porta seriale non indicata: scrivi quella dell'adattatore, per esempio COM3").replace("COM3", SERIAL_EXAMPLE), ""
        busy = self._port_busy(port)
        if busy:
            return busy, "disconnect" if self._connection_locked() else ""
        return "", ""

    # ------------------------------------------------------------------ ascolto
    @Slot()
    def toggle(self):
        if self._state == "idle":
            self.start()
        else:
            self.stop()

    @Slot()
    def start(self):
        if self._state != "idle" or self._detecting:
            return
        try:
            line = self._line()
        except ValueError as exc:
            self._set_error(tr("Ascolto non avviato: {0}").format(exc))
            self.log(tr("Ascolto non avviato: {0}").format(exc), "warning")
            return
        demo = bool(self._demo_fn())
        if not demo:
            reason, action = self._check_port(line["port"])
            if reason:
                self._set_error(reason, action)
                self.log(reason, "warning")
                return
        self._set_error("")
        self._generation += 1
        generation = self._generation
        sniffer = sn.BusSniffer(
            protocol=line["protocol"], baudrate=line["baud"], parity=line["parity"], stopbits=line["stopbits"],
            max_frames=line["keep"], response_timeout_s=line["timeout_s"],
            on_error=lambda text: self._ui(self._on_error, generation, text),
            on_stopped=lambda reason: self._ui(self._on_stopped, generation, reason))
        self._sniffer = sniffer
        self._demo_active = demo
        self._listen_port = line["port"]
        self._line_warning = ""
        self._reset_tracking()
        self._stats = {}
        self._metrics = self._empty_metrics()
        self._ring_text = ""
        for model in (self._frames, self._slaves, self._registers, self._stations):
            model.clear()
        self._started_at = time.monotonic()
        self._set_state("listening")
        protocol = tr(PROTOCOL_TEXT[line["protocol"]])
        if demo:
            source = demo_bus.demo_source(line["protocol"], line["baud"], line["parity"], line["stopbits"])
            baud, parity, stop = demo_bus.demo_line(line["protocol"])
            self.log(tr("Ascolto avviato in Demo: bus simulato a {0} baud, {1}, letto a {2} baud, {3} ({4})").format(
                baud, sn.line_format(parity, stop), line["baud"], line["format"], protocol))
        else:
            source = sn.SerialSource(line["port"], line["baud"], line["parity"], line["stopbits"])
            self.log(tr("Ascolto avviato su {0}: {1} baud, {2}, {3}; la porta resta in sola ricezione e non "
                        "trasmette niente").format(line["port"], line["baud"], line["format"], protocol))
        # start() crea il thread che apre la porta: l'apertura non tiene ferma la finestra
        sniffer.start(source)
        self._timer.start()
        self.statsChanged.emit()

    @Slot()
    def stop(self):
        if self._state != "listening":
            return
        self._set_state("stopping")
        sniffer = self._sniffer
        if sniffer is not None:
            sniffer.stop(timeout=0)         # niente attesa qui: il thread chiude la porta e avvisa

    def _set_state(self, state):
        if state != self._state:
            self._state = state
            self.stateChanged.emit()

    def _on_error(self, generation, text):
        if generation != self._generation:
            return
        self._set_error(text)
        self.log(text, "error")

    def _on_stopped(self, generation, reason):
        if generation != self._generation:
            return
        self._timer.stop()
        self._refresh(final=True)
        stats = self._stats
        if reason != "error" or stats.get("bytes"):
            errors = stats.get("crc_errors", 0) + stats.get("truncated", 0) + stats.get("garbled", 0)
            self.log(tr("Ascolto fermato dopo {0}: {1}, {2} illeggibili, {3}, {4} senza risposta").format(
                _duration_text(time.monotonic() - self._started_at), plural(stats.get("frames", 0), "frame", "frame"),
                errors, plural(stats.get("exceptions", 0), "eccezione", "eccezioni"), stats.get("timeouts", 0)))
        self._set_state("idle")
        self.statsChanged.emit()

    # ------------------------------------------------------------------ aggiornamento della pagina
    @staticmethod
    def _empty_metrics():
        return {"framesPerS": "0", "busLoad": "0 %", "errorPct": "0 %", "active": "0", "activeLabel": "",
                "framesDetail": "", "loadDetail": "", "errorDetail": "", "activeDetail": "", "frames": 0,
                "elapsed": "", "loadTone": "", "errorTone": ""}

    def _refresh(self, final=False):
        sniffer = self._sniffer
        if sniffer is None:
            return
        self._ticks += 1
        stats = sniffer.stats()
        self._stats = stats
        new = sniffer.frames(since=self._seen_index)
        if new:
            self._seen_index = new[-1]["index"]
            self._watch(new)
        if not self._paused:
            self._append_view(new)
        self._watch_errors(stats)
        self._metrics = self._make_metrics(stats)
        self._update_slaves(stats)
        if final or self._ticks % 4 == 1:       # i registri una volta al secondo bastano
            self._update_registers(sniffer.registers())
        self._update_ring(stats)
        self.statsChanged.emit()

    def _append_view(self, new):
        if not new:
            return
        if new[0]["index"] > self._view_index + 1 and self._view_index:
            self._rebuild_view()                # mancano frame (pausa lunga): si rifa'
            return
        self._view_index = new[-1]["index"]
        needle = self._filter
        rows = [row for row in map(frame_row, new[-VIEW_MAX:]) if _matches(row, needle)]
        if rows:
            self._frames.extend(rows)
            self._frames.trim_front(VIEW_MAX)

    def _rebuild_view(self):
        sniffer = self._sniffer
        frames = sniffer.frames() if sniffer is not None else []
        self._view_index = frames[-1]["index"] if frames else 0
        needle = self._filter
        rows = []
        for frame in reversed(frames):          # dal piu' recente: bastano gli ultimi VIEW_MAX
            row = frame_row(frame)
            if _matches(row, needle):
                rows.append(row)
                if len(rows) >= VIEW_MAX:
                    break
        rows.reverse()
        self._frames.replace(rows)

    def _make_metrics(self, s):
        mstp = s.get("mstp") or {}
        masters = mstp.get("ring") or mstp.get("masters") or []
        bus_load = s.get("bus_load_pct", 0.0)
        error_pct = s.get("error_pct", 0.0)
        errors = s.get("crc_errors", 0) + s.get("truncated", 0)
        if self._mstp_seen and not self._modbus_seen:
            active, label = str(len(masters)), tr("Master nell'anello")
            detail = " → ".join(map(str, masters)) if masters else ""
        else:
            slaves = s.get("active_slaves") or []
            active, label = str(len(slaves)), tr("Slave attivi")
            detail = ", ".join(map(str, slaves[:12])) + (" …" if len(slaves) > 12 else "")
        return {
            "framesPerS": f"{s.get('frames_per_s', 0.0):.1f}",
            "framesDetail": tr("{0} in tutto · {1} byte/s").format(s.get("frames", 0), round(s.get("bytes_per_s", 0.0))),
            "busLoad": f"{bus_load:.0f} %" if bus_load >= 10 else f"{bus_load:.1f} %",
            "loadDetail": f"{s.get('baudrate', '')} baud · {s.get('format', '')}",
            "loadTone": "danger" if bus_load >= 80 else "warning" if bus_load >= 50 else "",
            "errorPct": f"{error_pct:.1f} %",
            "errorDetail": tr("{0} illeggibili · {1}% byte scartati").format(errors, round(s.get("discarded_pct", 0.0))),
            "errorTone": "danger" if error_pct >= 5 else "warning" if error_pct > 0 else "",
            "active": active, "activeLabel": label, "activeDetail": detail,
            "frames": s.get("frames", 0), "elapsed": _duration_text(s.get("elapsed_s", 0.0)),
        }

    def _update_slaves(self, s):
        rows = []
        for slave, item in sorted((s.get("slaves") or {}).items()):
            codes = item.get("exception_codes") or {}
            exceptions = str(item["exceptions"])
            if codes:
                exceptions += " (" + ", ".join(f"{code:02d}×{count}" for code, count in sorted(codes.items())) + ")"
            state = self._slave_state.get(slave, "")
            rows.append({
                "slave": slave, "requests": item["requests"], "responses": item["responses"],
                "exceptions": exceptions, "exceptionCodes": ", ".join(f"{c:02d}" for c in sorted(codes)),
                "timeouts": item["timeouts"], "garbled": item["garbled"],
                "avgMs": "" if item["response_ms_avg"] is None else f"{item['response_ms_avg']:.1f}",
                "maxMs": "" if item["response_ms_max"] is None else f"{item['response_ms_max']:.1f}",
                "lastSeen": _clock_text(item.get("last_wall"), millis=False),
                "state": state,
            })
        self._slaves.replace(rows)

    def _update_registers(self, registers):
        style = self._address_style()
        rows = []
        for entry in registers:
            table, value = entry["table"], entry["value"]
            bits = table in ("coil", "discrete")
            rows.append({
                "slave": entry["slave"], "table": table,
                "tableName": tr(mb.TABLE_WORDS.get(table, (table, ""))[0]),
                "address": entry["address"],
                "addressText": dec.format_address(entry["address"], TABLE_REGTYPE.get(table, "Holding Registers"), style),
                "value": "" if value is None else str(value),
                "hex": "" if value is None or bits else f"0x{value:04X}",
                "reads": entry["reads"], "writes": entry["writes"],
                "lastSeen": _clock_text(entry["last_wall"], millis=False),
                "lastAccess": tr("lettura") if entry["last_access"] == "read" else tr("scrittura"),
            })
        self._registers.replace(rows)

    def _update_ring(self, s):
        ring = s.get("mstp") or {}
        stations = ring.get("stations") or {}
        if not stations:
            if self._stations.count:
                self._stations.clear()
            self._ring_text = ""
            return
        self._ring_text = ms.ring_text(ring)
        rows = []
        for address, item in sorted(stations.items()):
            rows.append({
                "address": address, "role": ROLE_TEXT.get(item["role"], item["role"]), "frames": item["frames"],
                "tokens": item["tokens"], "polls": item["polls"], "replies": item["replies"],
                "unanswered": item["unanswered"],
                "successor": "" if item.get("successor") is None else str(item["successor"]),
                "lastSeen": _clock_text(item.get("last_wall"), millis=False),
            })
        self._stations.replace(rows)

    # ------------------------------------------------------------------ log (non un frame per riga)
    def _watch(self, frames):
        for frame in frames:
            if frame["protocol"] == "modbus":
                self._modbus_seen = True
                self._watch_modbus(frame)
            else:
                self._mstp_seen = True

    def _watch_modbus(self, frame):
        kind, slave = frame["kind"], frame["slave"]
        if kind == "timeout":
            if self._slave_state.get(slave) != "silent":
                self._slave_state[slave] = "silent"
                self.log(tr("Ascolto: {0}").format(frame["text"]), "warning")
        elif kind in (mb.RESPONSE, mb.EXCEPTION):
            if self._slave_state.get(slave) == "silent":
                self.log(tr("Ascolto: lo slave {0} risponde di nuovo al master").format(slave), "success")
            self._slave_state[slave] = "ok"
            if kind == mb.EXCEPTION:
                key = (slave, frame["function"], frame["exception"])
                if key not in self._exceptions_told:
                    self._exceptions_told.add(key)
                    self.log(tr("Ascolto: {0}").format(frame["text"]), "warning")

    def _watch_errors(self, s):
        now = time.monotonic()
        errors = s.get("crc_errors", 0) + s.get("truncated", 0) + s.get("garbled", 0)
        if errors > self._errors_seen:
            if self._last_error_t is None or now - self._last_error_t > ERROR_SERIES_S:
                self.log(tr("Ascolto: frame illeggibili sul bus (CRC sbagliato o frame troncati): controlla "
                            "velocità e formato, i fili A e B e i disturbi [{0} finora]").format(errors), "warning")
            self._last_error_t = now
            self._errors_seen = errors
        # byte che non formano frame: parametri sbagliati, A e B invertiti, un altro protocollo
        received, discarded = s.get("bytes", 0), s.get("discarded_pct", 0.0)
        wrong = received >= 200 and (discarded >= 40 or (received >= 400 and not s.get("valid_frames")))
        warning = tr("Arrivano byte ma quasi nessuno forma frame validi ({0}% scartati): velocità o formato "
                     "diversi da quelli della linea, A e B invertiti o un altro protocollo. Prova Rileva "
                     "parametri.").format(round(discarded)) if wrong else ""
        if warning and not self._warning_told:
            self._warning_told = True
            self.log(tr("Ascolto: arrivano byte ma quasi nessuno forma frame validi ({0}% scartati): controlla "
                        "velocità e formato [{1} baud, {2}]").format(round(discarded), s.get("baudrate"),
                                                                    s.get("format")), "warning")
        self._line_warning = warning
        ring = s.get("mstp") or {}
        if not self._ring_told and ring.get("tokens", 0) >= 3 * max(1, len(ring.get("ring") or [])) \
                and ring.get("token_cycle_avg_ms") is not None:
            self._ring_told = True
            self.log(tr("Ascolto: anello MS/TP visto: {0}").format(ms.ring_text(ring)))

    # ------------------------------------------------------------------ risultati per la pagina
    @Property("QVariantMap", notify=statsChanged)
    def metrics(self):
        return self._metrics

    @Property(str, notify=statsChanged)
    def ringText(self):
        return self._ring_text

    @Property(bool, notify=statsChanged)
    def modbusSeen(self):
        return self._modbus_seen

    @Property(bool, notify=statsChanged)
    def mstpSeen(self):
        return self._mstp_seen

    @Property(int, notify=statsChanged)
    def totalFrames(self):
        return int(self._stats.get("frames", 0)) if self._stats else 0

    @Property(bool, notify=statsChanged)
    def hasData(self):
        return bool(self._seen_index) or self._frames.count > 0

    @Property("QVariant", constant=True)
    def frames(self):
        return self._frames

    @Property("QVariant", constant=True)
    def slaves(self):
        return self._slaves

    @Property("QVariant", constant=True)
    def registers(self):
        return self._registers

    @Property("QVariant", constant=True)
    def stations(self):
        return self._stations

    # ------------------------------------------------------------------ vista
    @Property(bool, notify=viewChanged)
    def paused(self):
        return self._paused

    @Slot(bool)
    def setPaused(self, paused):
        paused = bool(paused)
        if paused == self._paused:
            return
        self._paused = paused
        if not paused and self._sniffer is not None:
            self._append_view(self._sniffer.frames(since=self._view_index))
        self.viewChanged.emit()

    @Property(str, notify=viewChanged)
    def filterText(self):
        return self._filter

    @Slot(str)
    def setFilter(self, text):
        text = str(text).strip().lower()
        if text == self._filter:
            return
        self._filter = text
        self._rebuild_view()
        self.viewChanged.emit()

    @Slot()
    def clear(self):
        """Toglie frame, registri e contatori; l'ascolto (se c'e') continua da qui."""
        if self._sniffer is not None:
            self._sniffer.reset()
        self._reset_tracking()
        self._stats = {}
        self._metrics = self._empty_metrics()
        self._ring_text = ""
        self._line_warning = ""
        for model in (self._frames, self._slaves, self._registers, self._stations):
            model.clear()
        self.statsChanged.emit()

    @Slot(int, result="QVariantMap")
    def frameAt(self, row):
        return self._frames.get(row)

    @Slot(int)
    def copyFrame(self, row):
        item = self._frames.get(row)
        if item and self._copy is not None:
            self._copy(f"{item['time']}\t{item['src']} → {item['dst']}\t{item['kind']}\t{item['text']}\t{item['hex']}")

    @Slot(int)
    def addRegisterToMonitor(self, row):
        item = self._registers.get(row)
        if not item or self._add_to_monitor is None:
            return
        self._add_to_monitor(int(item["slave"]), TABLE_REGTYPE[item["table"]], int(item["address"]))

    # ------------------------------------------------------------------ CSV (nel lavoro)
    def _export(self, url, rows_fn, writer, what, suffix=".csv", kind="CSV"):
        """Il CSV nel lavoro (copia, filtro, testo e file), su un file .part rinominato alla fine:
        compare solo intero, come il CSV del Monitor. 7.32: anche il pcap (suffix, kind)."""
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not path.lower().endswith(suffix):
            path += suffix

        def work():
            rows = rows_fn()
            if not rows:
                self._ui(self.log, tr("{0} non salvato: nessun dato da salvare").format(kind), "warning")
                return
            partial = path + ".part"
            try:
                count = writer(partial, rows)
                os.replace(partial, path)
            except OSError as exc:
                try:
                    os.remove(partial)
                except OSError:
                    pass
                self._ui(self.log, tr("{0} non salvato: {1} ({2})").format(kind, path, exc), "error")
                return
            self._ui(self.log, tr("{0} salvato: {1} in {2}").format(kind, plural(count, *what), path), "success")

        self._thread(work)

    @Slot(QUrl)
    def exportFrames(self, url):
        needle = self._filter
        sniffer = self._sniffer

        def rows():
            frames = sniffer.frames() if sniffer is not None else []
            return [f for f in frames if _matches(frame_row(f), needle)] if needle else frames
        self._export(url, rows, sn.export_frames_csv, (N_("frame"), N_("frame")))

    @Slot(QUrl)
    def exportPcap(self, url):
        """7.32: i frame MS/TP visti in un pcap (tutti, non solo quelli filtrati)."""
        sniffer = self._sniffer
        self._export(url, lambda: sn.mstp_frames(sniffer.frames() if sniffer is not None else []),
                     sn.export_frames_pcap, (N_("frame MS/TP"), N_("frame MS/TP")), ".pcap", "pcap")

    @Slot(QUrl)
    def exportRegisters(self, url):
        sniffer = self._sniffer
        self._export(url, lambda: sniffer.registers() if sniffer is not None else [], sn.export_registers_csv,
                     (N_("registro visto"), N_("registri visti")))

    # ------------------------------------------------------------------ Rileva parametri
    @Property(bool, notify=detectChanged)
    def detecting(self):
        return self._detecting

    @Property(str, notify=detectChanged)
    def detectText(self):
        return self._detect_text

    @Property(float, notify=detectChanged)
    def detectProgress(self):
        return self._detect_progress

    @Property("QVariantMap", notify=detectChanged)
    def detectFound(self):
        """I parametri dell'ultima ricerca riuscita (porta, baud, formato, protocollo), o vuoto."""
        return self._detect_found

    @Slot()
    def toggleDetect(self):
        if self._detecting:
            self.stopDetect()
        else:
            self.detect()

    @Slot()
    def detect(self):
        if self._detecting or self._state != "idle":
            return
        port = self._fields["port"].strip()
        protocol = self._fields["protocol"]
        demo = bool(self._demo_fn())
        if not demo:
            reason, action = self._check_port(port)
            if reason:
                self._set_error(reason, action)
                self.log(reason, "warning")
                return
        self._set_error("")
        self._detect_generation += 1
        generation = self._detect_generation
        self._detecting = True
        self._detect_stopping = False
        self._demo_active = demo
        self._detect_port = port
        self._detect_text = tr("avvio")
        self._detect_progress = 0.0
        self.detectChanged.emit()
        self.stateChanged.emit()
        if demo:
            factory = demo_bus.demo_factory(protocol, delay_s=self.demo_detect_delay_s)
            self.log(tr("Ricerca dei parametri avviata in Demo: si ascolta il bus simulato a ogni velocità e "
                        "formato, senza trasmettere"))
        else:
            factory = sn.serial_source_factory(port)
            self.log(tr("Ricerca dei parametri avviata su {0}: si ascolta a ogni velocità e formato, senza "
                        "trasmettere (fino a mezzo minuto)").format(port))

        def progress(step, total, baudrate, parity, stopbits):
            self._ui(self._detect_step, generation, step, total, baudrate, sn.line_format(parity, stopbits))

        def work():
            try:
                result = sn.detect_line(factory, window_s=2.0, protocol=protocol,
                                        should_stop=lambda: generation != self._detect_generation or self._detect_stopping,
                                        on_progress=progress)
            except OSError as exc:
                result = {"result": "error", "text": tr("Porta seriale non aperta: {0}").format(exc)}
            except Exception as exc:  # noqa: BLE001 - l'esito va sempre alla pagina
                result = {"result": "error", "text": tr("Ricerca parametri: errore interno ({0}: {1})").format(
                    type(exc).__name__, exc)}
            self._ui(self._detect_done, generation, result)

        self._thread(work)

    def _detect_step(self, generation, step, total, baudrate, fmt):
        if generation != self._detect_generation or self._detect_stopping:
            return
        self._detect_text = tr("prova {0} di {1}: {2} baud, {3}").format(step, total, baudrate, fmt)
        self._detect_progress = (step - 1) / max(1, total)
        self.detectChanged.emit()

    @Slot()
    def stopDetect(self):
        if not self._detecting or self._detect_stopping:
            return
        # La porta resta occupata finche' il lavoro non l'ha davvero chiusa: premere
        # Ferma e subito Avvia non deve aprire due lettori sullo stesso adattatore.
        self._detect_stopping = True
        self._detect_text = tr("Arresto…")
        self.detectChanged.emit()
        self.stateChanged.emit()
        self.log(tr("Ricerca dei parametri interrotta"))

    def _detect_done(self, generation, result):
        if generation != self._detect_generation:
            return
        self._detecting = False
        self._detect_text = ""
        self._detect_progress = 0.0
        kind = "stopped" if self._detect_stopping else result.get("result")
        self._detect_stopping = False
        if kind == "ok":
            self.setField("baud", str(result["baudrate"]))
            self.setField("format", result["format"])
            self._detect_found = {"port": self._detect_port, "baud": str(result["baudrate"]),
                                  "format": result["format"], "protocol": result["protocol"],
                                  "certain": bool(result.get("parity_certain"))}
            self.log(tr("{0}: velocità e formato messi nei campi [{1}]").format(
                result["text"], tr("Demo") if self._demo_active else self._detect_port), "success")
        elif kind == "stopped":
            pass
        else:
            self._set_error(result.get("text", ""))
            self.log(result.get("text", ""), "error" if kind == "error" else "warning")
        self.detectChanged.emit()
        self.stateChanged.emit()

    # ------------------------------------------------------------------ Usa nel collegamento
    @Slot()
    def useInConnection(self):
        """Porta, velocita' e formato nei campi RTU della barra di connessione Modbus (senza collegarsi)."""
        if self._connection_locked():
            self.log(tr("Parametri non copiati: il collegamento Modbus è aperto; scollegati prima con "
                        "Disconnetti"), "warning")
            return
        try:
            line = self._line()
        except ValueError as exc:
            self.log(tr("Parametri non copiati: {0}").format(exc), "warning")
            return
        params = {"mode": "RTU", "com": line["port"], "baud": str(line["baud"]), "parity": line["parity"],
                  "stopbits": str(line["stopbits"]), "bytesize": "8"}
        for key, value in params.items():
            self._settings.setValue(f"conn/{key}", value)
        self.connectionParamsChosen.emit(params)
        self.log(tr("Parametri dell'ascolto copiati nel collegamento Modbus: {0}, {1} baud, {2} (premi Connetti "
                    "quando vuoi interrogare)").format(line["port"], line["baud"], line["format"]), "success")

    # ------------------------------------------------------------------ fine
    def diagnostics(self):
        f = self._fields
        state = self._state + (" (Demo)" if self._demo_active and self._state != "idle" else "")
        return tr("Ascolto bus: ") + f"{state}, {f['port']} {f['baud']} {f['format']} {f['protocol']}"

    def shutdown(self):
        self._timer.stop()
        self._detect_generation += 1
        self._detecting = False
        self._generation += 1
        sniffer, self._sniffer = self._sniffer, None
        if sniffer is not None:
            sniffer.stop(timeout=1.0)
