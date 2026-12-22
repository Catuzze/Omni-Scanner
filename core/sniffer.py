"""Sniffer RS-485 passivo: ascolta un bus seriale su cui c'e' gia' un master
(PLC, supervisore) e dice cosa passa, SENZA MAI TRASMETTERE.

Mai un byte verso la linea: la sorgente seriale non ha un metodo per
scrivere, la porta si apre con RTS e DTR spenti (un adattatore che usa RTS
per accendere il trasmettitore resta in ricezione) e niente controllo di
flusso. Chi aggiunge una funzione qui non deve scrivere sulla porta: un byte
nostro su un bus con un master attivo rovina le sue domande.

Parti:
- sorgenti: SerialSource (porta vera, pyserial) e FakeSource (blocchi dati
  in anticipo, per le prove); tutte danno blocchi (istante, byte);
- BusSniffer: divide il flusso in frame (Modbus RTU e BACnet MS/TP),
  accoppia domande e risposte, tiene i frame recenti, i registri visti e le
  statistiche di salute del bus; un thread in sottofondo legge la sorgente e
  chiama le callback (chi usa Qt le rimanda al suo thread con _ui);
- detect_line: cerca velocita' e formato ascoltando (passivo);
- export_*_csv: CSV con ';' e utf-8-sig, come il resto dell'app.

Divisione in frame. Su Windows gli adattatori USB-RS485 consegnano i byte a
blocchi (1-16 ms), quindi i 3,5 caratteri di silenzio fra due frame non si
vedono: due frame arrivano nello stesso blocco, un frame arriva spezzato in
due. Il punto fermo e' il CRC: dalla posizione corrente si provano le
lunghezze che domanda e risposta di quel codice funzione possono avere, e si
accetta solo un frame con il CRC giusto; se nessuna va, si scarta un byte (e
si conta). Il silenzio si usa solo quando e' sicuro: nessun byte per tutto un
giro di lettura e da piu' di `silence_s` (allora quello che resta nel buffer
e' un frame troncato o rumore).
"""
import collections
import csv
import itertools
import threading
import time

from . import seriale
from . import sniffer_modbus as mb
from . import sniffer_mstp as ms
from .i18n import N_, tr

PROTOCOLS = ("auto", "modbus", "mstp")
PROTOCOL_NAMES = {"modbus": "Modbus RTU", "mstp": "BACnet MS/TP"}
MAX_FRAMES = 20000
MAX_REGISTERS = 5000        # registri osservati tenuti: oltre, si scarta quello visto meno di recente
RESPONSE_TIMES_KEPT = 500
RATE_WINDOW_S = 5.0
MAX_BUFFER = 4096              # piu' di qualsiasi frame: oltre si scarta senza aspettare
DEFAULT_RESPONSE_TIMEOUT_S = 1.0
RETRY_MARGIN_S = 0.1        # una copia di FC05/06 oltre 3x (e +100 ms) il tempo solito e' un ritentativo

KIND_TEXT = {
    mb.REQUEST: N_("domanda"),
    mb.RESPONSE: N_("risposta"),
    mb.EXCEPTION: N_("eccezione"),
    "timeout": N_("nessuna risposta"),
    "garbled": N_("risposta illeggibile"),
}


def char_bits(parity="N", stopbits=1, bytesize=8):
    """Bit sul filo per ogni byte: start, dati, parita' (se c'e'), stop."""
    return 1 + int(bytesize) + (0 if parity == "N" else 1) + int(stopbits)


def line_format(parity="N", stopbits=1, bytesize=8):
    """'8E1', '8N2'."""
    return f"{bytesize}{parity}{stopbits}"


# ----------------------------------------------------------------- sorgenti
class SerialSource:
    """Una porta seriale vera, in sola lettura di fatto.

    NON scrive mai: non c'e' un metodo write e la porta pyserial resta qui
    dentro. Si apre con RTS e DTR spenti (impostati prima dell'apertura,
    cosi' non si accendono nemmeno per un attimo) e senza controllo di
    flusso. read() aspetta al massimo `read_timeout` secondi e torna
    (istante, byte), con b"" se non e' arrivato niente."""

    def __init__(self, port, baudrate=9600, parity="N", stopbits=1, bytesize=8, read_timeout=0.02,
                 serial_factory=None):
        self.port = port
        self.baudrate = int(baudrate)
        self.parity = parity
        self.stopbits = int(stopbits)
        self.bytesize = int(bytesize)
        self.read_timeout = read_timeout
        self._factory = serial_factory
        self._serial = None

    def open(self):
        if self._factory is None:
            import serial
            factory = serial.Serial
        else:
            factory = self._factory
        port = factory()                    # senza porta: non si apre ancora
        port.port = self.port
        port.baudrate = self.baudrate
        port.bytesize = self.bytesize
        port.parity = self.parity
        port.stopbits = self.stopbits
        port.timeout = self.read_timeout
        port.xonxoff = False
        port.rtscts = False
        port.dsrdtr = False
        port.rts = False                    # trasmettitore spento sugli adattatori a RTS
        port.dtr = False
        port.open()
        self._serial = port

    def read(self):
        port = self._serial
        if port is None:
            return None
        data = port.read(1)
        if data:
            waiting = port.in_waiting
            if waiting:
                data += port.read(waiting)
        return time.monotonic(), bytes(data)

    def close(self):
        port, self._serial = self._serial, None
        if port is not None:
            try:
                port.close()
            except Exception:
                pass


class FakeSource:
    """Sorgente finta: i blocchi (istante, byte) dati in anticipo (una lista o
    un iteratore). Dopo l'ultimo blocco da' una lettura vuota `tail_s` secondi
    dopo (il bus tace) e poi None (fine). `delay_s` aspetta davvero fra una
    lettura e l'altra (per le prove del thread). `written` raccoglie le
    scritture: lo sniffer non ne deve fare nessuna."""

    def __init__(self, chunks, tail_s=1.0, delay_s=0.0):
        self._chunks = iter(chunks)
        self.tail_s = tail_s
        self.delay_s = delay_s
        self.written = []
        self.opened = False
        self.closed = False
        self._last_t = 0.0
        self._tail_done = False

    def open(self):
        self.opened = True

    def read(self):
        if self.delay_s:
            time.sleep(self.delay_s)
        item = next(self._chunks, None)
        if item is not None:
            self._last_t = item[0]
            return item[0], bytes(item[1])
        if self.tail_s and not self._tail_done:
            self._tail_done = True
            return self._last_t + self.tail_s, b""
        return None

    def write(self, data):
        self.written.append(bytes(data))
        return len(data)

    def close(self):
        self.closed = True


def serial_source_factory(port, read_timeout=0.02):
    """Per detect_line su una porta vera: (baudrate, parity, stopbits) -> SerialSource."""
    def factory(baudrate, parity, stopbits):
        return SerialSource(port, baudrate, parity, stopbits, read_timeout=read_timeout)
    return factory


# ----------------------------------------------------------------- frame
def _new_frame(**fields):
    frame = {"index": 0, "t": 0.0, "t_end": 0.0, "wall": 0.0, "protocol": "", "kind": "", "src": None,
             "dst": None, "slave": None, "function": None, "name": "", "ok": True, "raw": b"", "hex": "",
             "text": "", "tone": "", "response_ms": None, "request": None, "exception": None,
             "address": None, "quantity": None, "table": None, "values": None, "service": "",
             "synthetic": False}
    frame.update(fields)
    frame["hex"] = bytes(frame["raw"]).hex(" ").upper()
    return frame


def _slave_stats():
    return {"requests": 0, "responses": 0, "exceptions": 0, "timeouts": 0, "garbled": 0, "unmatched": 0,
            "mismatched": 0,
            "exception_codes": {}, "last_t": None, "last_wall": None, "response_ms_last": None,
            "_times": collections.deque(maxlen=RESPONSE_TIMES_KEPT)}


class BusSniffer:
    """Ascolto passivo di un bus RS-485.

    protocol: "auto" (Modbus RTU e MS/TP), "modbus" o "mstp".
    Callback (chiamate dal thread di lettura, mai sotto il lock):
      on_frames(lista di frame nuovi), on_error(testo), on_stopped(motivo:
      "stop" | "end" | "error").
    feed()/tick()/finish() fanno lo stesso lavoro senza thread (prove).
    frames(), registers(), stats() danno copie: si leggono da qualsiasi thread."""

    def __init__(self, protocol="auto", baudrate=9600, parity="N", stopbits=1, bytesize=8,
                 max_frames=MAX_FRAMES, silence_s=None, response_timeout_s=DEFAULT_RESPONSE_TIMEOUT_S,
                 rate_window_s=RATE_WINDOW_S, trust_gaps=False, on_frames=None, on_error=None,
                 on_stopped=None, clock=time.time):
        if protocol not in PROTOCOLS:
            raise ValueError(protocol)
        self.protocol = protocol
        self.max_frames = max_frames
        self.response_timeout_s = response_timeout_s
        self.rate_window_s = rate_window_s
        self.trust_gaps = trust_gaps
        self.on_frames = on_frames
        self.on_error = on_error
        self.on_stopped = on_stopped
        self._clock = clock
        self._silence_wanted = silence_s
        self._lock = threading.RLock()
        self._generation = 0
        self._thread = None
        self._stop_event = None
        self.set_line(baudrate, parity, stopbits, bytesize)
        self.reset()

    # ------------------------------------------------------------- impostazioni
    def set_line(self, baudrate, parity="N", stopbits=1, bytesize=8):
        """Velocita' e formato (servono per i tempi: carico del bus, silenzio)."""
        with self._lock:
            self.baudrate = int(baudrate)
            self.parity = parity
            self.stopbits = int(stopbits)
            self.bytesize = int(bytesize)
            self.char_bits = char_bits(parity, stopbits, bytesize)
            self.char_s = self.char_bits / self.baudrate
            wanted = self._silence_wanted
            self.silence_s = wanted if wanted is not None else max(0.05, 3.5 * self.char_s)

    def reset(self):
        """Toglie frame, registri e statistiche (le impostazioni restano)."""
        with self._lock:
            self._buf = bytearray()
            self._times = []
            self._last_data_t = None
            self._now = None
            self._t0 = None
            self._wall0 = None
            self._frames = collections.deque(maxlen=self.max_frames)
            self._next_index = 1
            self._run = None
            self._after_mstp = False
            self._pending = None
            self._registers = {}
            self._slaves = {}
            self._ring = ms.MstpRing()
            self._chunks = collections.deque()       # (t, byte) per le velocita'
            self._frame_times = collections.deque()
            self._last_frame_wall = None
            self._counts = dict.fromkeys(
                ("bytes", "frames", "valid_frames", "valid_bytes", "crc_errors", "truncated",
                 "discarded_bytes", "padding_bytes", "modbus_frames", "mstp_frames", "requests",
                 "responses", "exceptions", "timeouts", "garbled", "unmatched", "mismatched", "broadcasts"), 0)

    # ------------------------------------------------------------- ingresso
    def feed(self, t, data):
        """Byte arrivati all'istante t (secondi, base della sorgente). Torna i frame nuovi."""
        out = []
        with self._lock:
            self._clock_start(t)
            self._now = t
            if (self.trust_gaps and self._buf and self._last_data_t is not None
                    and (t - self._last_data_t) - len(data) * self.char_s >= self.silence_s):
                self._parse(out, final=True)
                self._expire_pending(out, t)
            self._buf += data
            self._times.extend([t] * len(data))
            self._last_data_t = t
            self._counts["bytes"] += len(data)
            self._chunks.append((t, len(data)))
            self._parse(out, final=False)
        return out

    def tick(self, t):
        """Nessun byte fino all'istante t: col bus fermo da piu' di silence_s il
        resto del buffer e' un frame troncato o rumore, e una domanda senza
        risposta da piu' di response_timeout_s e' scaduta."""
        out = []
        with self._lock:
            self._clock_start(t)
            self._now = t
            if self._buf and self._last_data_t is not None and t - self._last_data_t >= self.silence_s:
                self._parse(out, final=True)
            if not self._buf:
                self._expire_pending(out, t)
        return out

    def finish(self, t=None):
        """Fine dell'ascolto: si analizza tutto quello che resta nel buffer."""
        out = []
        with self._lock:
            if t is not None:
                self._now = t
            if self._buf:
                self._parse(out, final=True)
        return out

    def _clock_start(self, t):
        if self._t0 is None:
            self._t0 = t
            self._wall0 = self._clock()

    def _wall(self, t):
        return self._wall0 + (t - self._t0)

    # ------------------------------------------------------------- divisione in frame
    def _parse(self, out, final):
        buf = self._buf
        view = memoryview(buf)
        pos, n = 0, len(buf)
        try:
            while pos < n:
                result = self._try_at(view, pos, n, final)
                if result is None:                              # servono altri byte
                    skip = self._lookahead(view, pos, n)
                    if skip is None and n - pos > MAX_BUFFER:   # non succede: i frame sono piu' corti
                        skip = pos + 1
                    if skip is None:
                        break
                    self._discard(pos, skip - pos, "truncated")
                    pos = skip
                    continue
                if result[0] == "skip":
                    kind = result[1]
                    if kind == "pad":
                        self._counts["padding_bytes"] += 1
                        self._after_mstp = False
                    else:
                        self._discard(pos, 1, kind)
                    pos += 1
                    continue
                _, protocol, length, choice = result
                self._close_run()
                frame = bytes(view[pos:pos + length])
                t_first, t_last = self._times[pos], self._times[pos + length - 1]
                if protocol == "modbus":
                    self._emit_modbus(out, frame, choice, t_first, t_last)
                else:
                    self._emit_mstp(out, frame, t_first, t_last)
                pos += length
            if final and pos >= n:
                self._close_run()
        finally:
            view.release()
        if pos:
            del buf[:pos]
            del self._times[:pos]

    def _try_at(self, view, pos, n, final):
        """("frame", protocollo, lunghezza, scelta) | ("skip", tipo dello scarto) | None (aspetta)."""
        avail = n - pos
        first = view[pos]
        wait = False
        skip = "noise"
        if self._after_mstp and first == 0xFF:
            return "skip", "pad"
        self._after_mstp = False
        if self.protocol != "modbus" and first == 0x55:
            if avail < 2 or (view[pos + 1] == 0xFF and avail < ms.HEADER_LENGTH):
                wait = True
                skip = "truncated" if avail >= 2 else "noise"
            elif view[pos + 1] == 0xFF:
                if ms.header_ok(view[pos:pos + ms.HEADER_LENGTH]):
                    length = ms.frame_length(view[pos:pos + ms.HEADER_LENGTH])
                    if length and length <= avail:
                        return "frame", "mstp", length, None
                    if length:
                        wait = True
                        skip = "truncated"
                else:
                    skip = "crc"
        if self.protocol != "mstp":
            window = view[pos:pos + mb.MAX_RTU_FRAME]
            valid, incomplete, bad = [], False, False
            for kind, length in mb.candidates(window):
                if length is None or length > avail:
                    incomplete = True
                    continue
                frame = window[:length]
                if not mb.plausible(kind, frame):
                    continue
                if mb.crc_ok(frame):
                    valid.append((kind, length))
                else:
                    bad = True
            if valid:
                kind, length = self._choose(valid, window, self._times[pos])
                return "frame", "modbus", length, kind
            if incomplete:
                wait = True
            if bad and skip == "noise":
                skip = "crc"
            elif incomplete and skip == "noise":
                skip = "truncated"
        if wait and not final:
            return None
        return "skip", skip

    def _lookahead(self, view, pos, n):
        """Mentre si aspetta il resto di un frame che forse non e' un frame
        (rumore che sembra un'intestazione), se piu' avanti ci sono due frame
        validi uno dopo l'altro si riparte da li'."""
        if n - pos < 16:
            return None
        for start in range(pos + 1, n - 3):
            first = self._complete_at(view, start, n)
            if first and self._complete_at(view, start + first, n):
                return start
        return None

    def _complete_at(self, view, pos, n):
        """Lunghezza di un frame valido e completo in pos, o 0."""
        avail = n - pos
        if avail < 4:
            return 0
        if self.protocol != "modbus" and view[pos] == 0x55 and avail >= ms.HEADER_LENGTH \
                and view[pos + 1] == 0xFF and ms.header_ok(view[pos:pos + ms.HEADER_LENGTH]):
            length = ms.frame_length(view[pos:pos + ms.HEADER_LENGTH])
            return length if length and length <= avail else 0
        if self.protocol != "mstp":
            window = view[pos:pos + mb.MAX_RTU_FRAME]
            for kind, length in mb.candidates(window):
                if length is not None and length <= avail and mb.plausible(kind, window[:length]) \
                        and mb.crc_ok(window[:length]):
                    return length
        return 0

    def _choose(self, valid, window, t_first):
        """Fra piu' letture valide (stessi byte letti come domanda o come
        risposta) decide chi aspettava: se c'e' una domanda in sospeso a cui
        questa risposta si adatta, e' la risposta."""
        if len(valid) == 1:
            return valid[0]
        pending = self._pending
        if pending is not None and t_first - pending["t_end"] <= self.response_timeout_s:
            for kind, length in valid:
                if kind != mb.REQUEST and mb.fits(pending["info"], mb.parse(kind, window[:length])):
                    if self._retry(pending, bytes(window[:length]), t_first):
                        break
                    return kind, length
        for kind, length in valid:
            if kind == mb.REQUEST:
                return kind, length
        return valid[0]

    def _retry(self, pending, raw, t_first):
        """FC05/06/08 tornano uguali alla domanda: la stessa trama e' un ritentativo del master,
        non la risposta, se arriva molto piu' tardi di quanto quello slave ha sempre risposto.
        Senza tempi gia' visti non si puo' dire: resta la risposta."""
        if raw != pending.get("raw"):
            return False
        stats = self._slaves.get(pending["info"]["slave"])
        if not stats or not stats["_times"]:
            return False
        slowest = max(stats["_times"]) / 1000.0
        return t_first - pending["t_end"] > max(3 * slowest, slowest + RETRY_MARGIN_S)

    def _discard(self, pos, count, kind):
        self._counts["discarded_bytes"] += count
        if self._run is None:
            self._run = {"kind": kind, "bytes": 0, "t": self._times[pos]}
        self._run["bytes"] += count

    def _close_run(self):
        run, self._run = self._run, None
        if run is None:
            return
        if run["kind"] == "crc":
            self._counts["crc_errors"] += 1
        elif run["kind"] == "truncated":
            self._counts["truncated"] += 1
        pending = self._pending
        if run["kind"] in ("crc", "truncated") and pending is not None and run["t"] >= pending["t_end"]:
            pending["garbled"] = True       # lo slave ha risposto, ma la risposta non si legge

    # ------------------------------------------------------------- Modbus
    def _add(self, out, frame):
        frame["index"] = self._next_index
        self._next_index += 1
        self._frames.append(frame)
        out.append(frame)
        if not frame["synthetic"]:
            self._counts["frames"] += 1
            self._frame_times.append(frame["t_end"])
            self._last_frame_wall = frame["wall"]
            if frame["ok"]:
                self._counts["valid_frames"] += 1
                self._counts["valid_bytes"] += len(frame["raw"])
        return frame

    def _slave(self, slave):
        stats = self._slaves.get(slave)
        if stats is None:
            stats = self._slaves[slave] = _slave_stats()
        return stats

    def _expire_pending(self, out, t):
        pending = self._pending
        if pending is not None and t - pending["t_end"] >= self.response_timeout_s:
            self._timeout(out, pending, t)

    def _timeout(self, out, pending, t):
        """La domanda in sospeso non ha avuto risposta (o l'ha avuta illeggibile)."""
        self._pending = None
        info = pending["info"]
        waited = (t - pending["t_end"]) * 1000.0
        if pending.get("garbled"):
            kind, text, tone = "garbled", mb.describe_garbled(info), "error"
            self._counts["garbled"] += 1
            self._slave(info["slave"])["garbled"] += 1
        else:
            kind, text, tone = "timeout", mb.describe_timeout(info, waited), "warning"
            self._counts["timeouts"] += 1
            self._slave(info["slave"])["timeouts"] += 1
        self._add(out, _new_frame(
            t=t, t_end=t, wall=self._wall(t), protocol="modbus", kind=kind, dst=info["slave"],
            slave=info["slave"], function=info["function"], name=f"FC{info['function']:02d}", ok=False,
            text=text, tone=tone, request=pending["index"],
            address=info.get("address"), quantity=info.get("quantity"), table=info.get("table"),
            synthetic=True))

    def _emit_modbus(self, out, raw, kind, t_first, t_last):
        info = mb.parse(kind, raw)
        slave, fc = info["slave"], info["function"]
        self._counts["modbus_frames"] += 1
        wall = self._wall(t_last)
        common = dict(t=t_first, t_end=t_last, wall=wall, protocol="modbus", kind=kind, slave=slave,
                      function=fc, name=f"FC{fc:02d}", raw=raw, address=info.get("address"),
                      quantity=info.get("quantity"), table=info.get("table"), values=info.get("values"))
        if kind == mb.REQUEST:
            pending = self._pending
            if pending is not None:
                self._timeout(out, pending, t_first)
            self._counts["requests"] += 1
            if slave == mb.BROADCAST:
                self._counts["broadcasts"] += 1
            else:
                self._slave(slave)["requests"] += 1
            frame = self._add(out, _new_frame(dst=slave, text=mb.describe_request(info), **common))
            if slave == mb.BROADCAST:
                for table, address, value in mb.written_values(info):
                    self._learn(slave, table, address, value, "write", t_last, wall)
            else:
                self._pending = {"info": info, "index": frame["index"], "t_end": t_last, "raw": bytes(raw)}
            return
        pending = self._pending
        request, request_index, response_ms, mismatch = None, None, None, False
        if pending is not None and (pending["info"]["slave"], pending["info"]["function"]) == (slave, fc):
            # risponde chi era interrogato: e' la risposta, anche se non torna con la domanda
            request_index = pending["index"]
            # fino al primo byte della risposta: una risposta lunga non fa sembrare lento lo slave
            response_ms = max(0.0, (t_first - pending["t_end"]) * 1000.0)
            if mb.fits(pending["info"], info):
                request = pending["info"]
            else:
                mismatch = True
            self._pending = None
        stats = self._slave(slave)
        stats["last_t"], stats["last_wall"] = t_last, wall
        if mismatch:
            self._counts["mismatched"] += 1
            stats["mismatched"] += 1
        if request_index is None:
            self._counts["unmatched"] += 1
            stats["unmatched"] += 1
        else:
            stats["response_ms_last"] = response_ms
            stats["_times"].append(response_ms)
        if kind == mb.EXCEPTION:
            code = info["code"]
            self._counts["exceptions"] += 1
            stats["exceptions"] += 1
            stats["exception_codes"][code] = stats["exception_codes"].get(code, 0) + 1
            text = mb.describe_exception(info, request, response_ms)
            self._add(out, _new_frame(src=slave, text=text, tone="error", exception=code,
                                      response_ms=response_ms, request=request_index,
                                      **dict(common, address=(request or {}).get("address"),
                                             quantity=(request or {}).get("quantity"),
                                             table=(request or {}).get("table"))))
            return
        self._counts["responses"] += 1
        stats["responses"] += 1
        if request is not None:
            common.update(address=request.get("address"), quantity=request.get("quantity"),
                          table=request.get("table"))
            if fc in mb.READ_TABLES or fc == 23:
                common["values"] = info["values"][:request["quantity"]]
        text = mb.describe_response(info, request, response_ms, mismatch)
        self._add(out, _new_frame(src=slave, text=text, response_ms=response_ms, request=request_index,
                                  **common))
        if request is not None:
            for table, address, value in mb.read_values(request, info):
                self._learn(slave, table, address, value, "read", t_last, wall)
            for table, address, value in mb.written_values(request):
                self._learn(slave, table, address, value, "write", t_last, wall)

    def _learn(self, slave, table, address, value, how, t, wall):
        key = (slave, table, address)
        entry = self._registers.pop(key, None)
        if entry is not None:
            self._registers[key] = entry            # in coda: l'ordine e' dal meno recente
        else:
            if len(self._registers) >= MAX_REGISTERS:
                # un master che scorre migliaia di registri non fa crescere la memoria senza fine
                del self._registers[next(iter(self._registers))]
            entry = self._registers[key] = {"slave": slave, "table": table, "address": address, "value": None,
                                            "count": 0, "reads": 0, "writes": 0, "last_t": None,
                                            "last_wall": None, "last_access": ""}
        entry["value"] = value
        entry["count"] += 1
        entry["reads" if how == "read" else "writes"] += 1
        entry["last_t"], entry["last_wall"], entry["last_access"] = t, wall, how

    # ------------------------------------------------------------- MS/TP
    def _emit_mstp(self, out, raw, t_first, t_last):
        info = ms.decode(raw)
        wall = self._wall(t_last)
        self._counts["mstp_frames"] += 1
        if info["ok"] is False:
            self._counts["crc_errors"] += 1
        self._ring.add(info, t_last, wall)
        text, service, tone = ms.describe(info)
        self._add(out, _new_frame(
            t=t_first, t_end=t_last, wall=wall, protocol="mstp", kind=info["key"], src=info["src"],
            dst=info["dst"], function=info["type"], name=info["name"], ok=info["ok"] is not False,
            raw=raw, text=text, tone=tone, service=service))
        self._after_mstp = True

    # ------------------------------------------------------------- lettura dei risultati
    def frames(self, since=0, limit=None):
        """Copie dei frame tenuti con indice > since (al massimo gli ultimi `limit`)."""
        with self._lock:
            frames = self._frames
            if frames and since >= frames[0]["index"]:
                items = list(itertools.islice(frames, since - frames[0]["index"] + 1, None))
            else:
                items = list(frames)
        if limit is not None:
            items = items[-limit:]
        return [dict(f) for f in items]

    def registers(self):
        """I registri visti, ordinati per slave, tabella, indirizzo (copie)."""
        order = {"coil": 0, "discrete": 1, "holding": 2, "input": 3}
        with self._lock:
            items = [dict(entry) for entry in self._registers.values()]
        items.sort(key=lambda e: (e["slave"], order.get(e["table"], 9), e["address"]))
        return items

    def stats(self):
        """Salute del bus in questo momento, come dizionario di soli valori (copia)."""
        with self._lock:
            now = self._now
            counts = dict(self._counts)
            window = self.rate_window_s
            if now is not None:
                while self._chunks and self._chunks[0][0] < now - window:
                    self._chunks.popleft()
                while self._frame_times and self._frame_times[0] < now - window:
                    self._frame_times.popleft()
            span = min(window, now - self._t0) if now is not None and self._t0 is not None else 0.0
            recent_bytes = sum(n for _t, n in self._chunks)
            recent_frames = len(self._frame_times)
            slaves = {}
            for slave, s in self._slaves.items():
                times = list(s["_times"])
                item = {k: v for k, v in s.items() if not k.startswith("_")}
                item["exception_codes"] = dict(s["exception_codes"])
                item.update(slave=slave, answered=s["responses"] + s["exceptions"],
                            response_ms_avg=sum(times) / len(times) if times else None,
                            response_ms_min=min(times) if times else None,
                            response_ms_max=max(times) if times else None)
                slaves[slave] = item
            ring = self._ring.snapshot()
            baudrate, bits = self.baudrate, self.char_bits
            fmt = line_format(self.parity, self.stopbits, self.bytesize)
            elapsed = (now - self._t0) if now is not None and self._t0 is not None else 0.0
            last_wall = self._last_frame_wall
        errors = counts["crc_errors"] + counts["truncated"]
        seen = counts["valid_frames"] + errors
        rate = (lambda value: value / span) if span > 0 else (lambda value: 0.0)
        result = dict(counts)
        result.update(
            protocol=self.protocol, baudrate=baudrate, format=fmt, elapsed_s=elapsed,
            frames_per_s=rate(recent_frames), bytes_per_s=rate(recent_bytes),
            bus_load_pct=(rate(recent_bytes) * bits / baudrate * 100.0) if baudrate else 0.0,
            error_pct=(errors / seen * 100.0) if seen else 0.0,
            discarded_pct=(counts["discarded_bytes"] / counts["bytes"] * 100.0) if counts["bytes"] else 0.0,
            slaves=slaves, mstp=ring, last_frame_wall=last_wall,
            active_slaves=sorted(s for s, item in slaves.items() if item["answered"]))
        return result

    # ------------------------------------------------------------- thread
    @property
    def running(self):
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self, source):
        """Comincia ad ascoltare `source` in un thread in sottofondo. Un ascolto
        gia' in corso si ferma (il suo thread esce senza chiamare callback)."""
        with self._lock:
            if self._stop_event is not None:
                self._stop_event.set()
            self._generation += 1
            generation = self._generation
            stop_event = self._stop_event = threading.Event()
            thread = threading.Thread(target=self._loop, args=(source, generation, stop_event),
                                      name="sniffer-rs485", daemon=True)
            self._thread = thread
        thread.start()
        return generation

    def stop(self, timeout=2.0):
        """Ferma l'ascolto; aspetta il thread fino a `timeout` secondi. True se e' uscito."""
        with self._lock:
            event, thread = self._stop_event, self._thread
        if event is not None:
            event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
            return not thread.is_alive()
        return True

    def _current(self, generation):
        return generation == self._generation

    def _loop(self, source, generation, stop_event):
        reason = "stop"
        try:
            source.open()
        except Exception as exc:
            if self._current(generation):
                self._call(self.on_error, tr("Porta seriale non aperta: {0}").format(
                    seriale.explain(exc, getattr(source, "port", ""))))
                self._call(self.on_stopped, "error")
            return
        last_t = None
        try:
            while not stop_event.is_set() and self._current(generation):
                item = source.read()
                if item is None:
                    reason = "end"
                    break
                last_t, data = item
                frames = self.feed(last_t, data) if data else self.tick(last_t)
                if frames and self._current(generation):
                    self._call(self.on_frames, [dict(f) for f in frames])
            if reason == "end" and self._current(generation):
                frames = self.finish(last_t)
                if frames:
                    self._call(self.on_frames, [dict(f) for f in frames])
        except Exception as exc:
            reason = "error"
            if self._current(generation):
                self._call(self.on_error, tr("Ascolto interrotto: {0}").format(exc))
        finally:
            try:
                source.close()
            except Exception:
                pass
        if self._current(generation):
            self._call(self.on_stopped, reason)

    @staticmethod
    def _call(callback, *args):
        if callback is not None:
            callback(*args)


# ----------------------------------------------------------------- velocita' e formato
AUTOBAUD_BAUDRATES = (9600, 19200, 38400, 57600, 115200, 4800, 2400)
AUTOBAUD_PARITIES = ("N", "E", "O")


def _trial(source_factory, baudrate, parity, stopbits, window_s, protocol, should_stop):
    """Ascolta una combinazione per window_s secondi (tempo della sorgente)."""
    sniffer = BusSniffer(protocol=protocol, baudrate=baudrate, parity=parity, stopbits=stopbits,
                         max_frames=2000)
    source = source_factory(baudrate, parity, stopbits)
    source.open()
    stopped = False
    try:
        start = last = None
        while True:
            if should_stop is not None and should_stop():
                stopped = True
                break
            item = source.read()
            if item is None:
                break
            last, data = item
            if start is None:
                start = last
            if data:
                sniffer.feed(last, data)
            else:
                sniffer.tick(last)
            if last - start >= window_s:
                break
        sniffer.finish(last)
    finally:
        source.close()
    s = sniffer.stats()
    frames = [f for f in sniffer.frames() if not f["synthetic"] and f["ok"]]
    modbus = sum(1 for f in frames if f["protocol"] == "modbus")
    mstp = len(frames) - modbus
    score = s["valid_bytes"] / s["bytes"] if s["bytes"] else 0.0
    return {"baudrate": baudrate, "parity": parity, "stopbits": stopbits,
            "format": line_format(parity, stopbits), "bytes": s["bytes"], "frames": len(frames),
            "valid_bytes": s["valid_bytes"], "score": score, "modbus": modbus, "mstp": mstp,
            "stopped": stopped}


def detect_line(source_factory, window_s=2.0, baudrates=AUTOBAUD_BAUDRATES, parities=AUTOBAUD_PARITIES,
                protocol="auto", should_stop=None, on_progress=None, min_score=0.5, min_frames=2,
                quick=True):
    """Cerca velocita' e formato ascoltando, senza trasmettere.

    source_factory(baudrate, parity, stopbits) da' una sorgente non aperta
    (SerialSource o finta). Prima ogni velocita' in 8N1 (un flusso 8E1/8O1
    letto in 8N1 da' gli stessi byte), poi alla velocita' migliore le
    parita': un flusso 8N1 letto con la parita' si rovina (lo stop bit cade
    sul bit di start del byte dopo), uno con la parita' no. Pari e dispari
    danno gli stessi byte (la porta non dice quali byte hanno la parita'
    sbagliata): se vanno bene tutte e due, parity_certain e' False.

    Punteggio = byte dentro frame validi / byte ricevuti. Torna un
    dizionario: result ("ok" | "no_traffic" | "unknown" | "stopped" |
    "error"), baudrate, parity, stopbits, format, protocol ("modbus"/"mstp"),
    confidence (0-1), parity_certain, text (per il log), trials (ogni prova)."""
    trials = []
    total = len(baudrates) + max(0, len(parities) - 1)
    step = 0

    def run(baudrate, parity):
        nonlocal step
        step += 1
        if on_progress is not None:
            on_progress(step, total, baudrate, parity, 1)
        trial = _trial(source_factory, baudrate, parity, 1, window_s, protocol, should_stop)
        trials.append(trial)
        return trial

    def finish(result, text, **extra):
        out = {"result": result, "baudrate": None, "parity": None, "stopbits": None, "format": "",
               "protocol": None, "confidence": 0.0, "parity_certain": False, "text": text, "trials": trials}
        out.update(extra)
        return out

    try:
        for baudrate in baudrates:
            trial = run(baudrate, "N")
            if trial["stopped"]:
                return finish("stopped", tr("Ricerca dei parametri interrotta"))
            if quick and trial["score"] >= 0.95 and trial["frames"] >= 5:
                break
        best = max(trials, key=lambda tr_: (tr_["score"], tr_["valid_bytes"]))
        if sum(t["bytes"] for t in trials) < 8:
            return finish("no_traffic", tr("Nessun traffico sulla linea: controlla i fili A e B e che il "
                                           "master stia interrogando"))
        if best["score"] < min_score or best["frames"] < min_frames:
            return finish("unknown", tr("Traffico non riconosciuto: arrivano byte, ma a nessuna velocità "
                                        "formano frame Modbus RTU o BACnet MS/TP validi (A e B invertiti, "
                                        "disturbi o un altro protocollo)"))
        for parity in parities:
            if parity == "N":
                continue
            trial = run(best["baudrate"], parity)
            if trial["stopped"]:
                return finish("stopped", tr("Ricerca dei parametri interrotta"))
    except OSError as exc:                  # anche serial.SerialException
        return finish("error", tr("Porta seriale non aperta: {0}").format(seriale.explain(exc)))
    except Exception as exc:                # un errore nostro non e' una porta chiusa
        return finish("error", tr("Ricerca parametri: errore interno ({0}: {1})").format(type(exc).__name__, exc))
    same = [t for t in trials if t["baudrate"] == best["baudrate"]
            and t["score"] >= best["score"] * 0.9 and t["frames"] >= min_frames]
    widest = max(char_bits(t["parity"], t["stopbits"]) for t in same)
    chosen = [t for t in same if char_bits(t["parity"], t["stopbits"]) == widest]
    chosen.sort(key=lambda t: ("EON".index(t["parity"]) if t["parity"] in "EON" else 9, -t["score"]))
    pick = chosen[0]
    certain = len({t["parity"] for t in chosen}) == 1
    protocol_found = "mstp" if pick["mstp"] > pick["modbus"] else "modbus"
    text = tr("Linea trovata: {0} baud, {1}, {2} (affidabilità {3}%)").format(
        pick["baudrate"], pick["format"], PROTOCOL_NAMES[protocol_found], round(pick["score"] * 100))
    if not certain:
        text += " " + tr("(parità pari o dispari: dai byte ricevuti non si distinguono)")
    return finish("ok", text, baudrate=pick["baudrate"], parity=pick["parity"], stopbits=pick["stopbits"],
                  format=pick["format"], protocol=protocol_found, confidence=pick["score"],
                  parity_certain=certain)


# ----------------------------------------------------------------- CSV
def _when(wall):
    if not wall:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(wall)) + f".{int(wall * 1000) % 1000:03d}"


def _station(address):
    if address is None:
        return ""
    return tr("tutti") if address == ms.BROADCAST else str(address)


def frame_ends(frame):
    """(da, a) di un frame come testo: 'master' -> '7', '3' -> 'tutti'."""
    if frame["protocol"] == "modbus":
        if frame["kind"] in (mb.REQUEST, "timeout", "garbled"):
            return "master", str(frame["slave"]) if frame["slave"] else tr("tutti")
        return str(frame["slave"]), "master"
    return _station(frame["src"]), _station(frame["dst"])


def kind_text(frame):
    if frame["protocol"] == "modbus":
        return tr(KIND_TEXT.get(frame["kind"], frame["kind"]))
    return frame["name"]


def export_frames_csv(path, frames):
    """Scrive i frame (come da BusSniffer.frames()) in un CSV; torna le righe scritte."""
    with open(path, "w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["#", tr("Ora"), tr("Protocollo"), tr("Tipo"), tr("Da"), tr("A"), tr("Funzione"),
                         "CRC", tr("Tempo di risposta (ms)"), tr("Descrizione"), tr("Byte (hex)")])
        rows = 0
        for frame in frames:
            src, dst = frame_ends(frame)
            crc = "" if frame["synthetic"] else ("ok" if frame["ok"] else tr("errato"))
            ms_text = "" if frame["response_ms"] is None else f"{frame['response_ms']:.1f}"
            writer.writerow([frame["index"], _when(frame["wall"]), PROTOCOL_NAMES.get(frame["protocol"], ""),
                             kind_text(frame), src, dst, frame["name"], crc, ms_text, frame["text"], frame["hex"]])
            rows += 1
    return rows


PCAP_LINKTYPE_MSTP = 165        # DLT_BACNET_MS_TP: il frame intero, dal preambolo 55 FF


def mstp_frames(frames):
    """I frame MS/TP veri (non quelli ricostruiti), da esportare in pcap."""
    return [f for f in frames if f["protocol"] == "mstp" and not f["synthetic"] and f["raw"]]


def export_frames_pcap(path, frames):
    """7.32: i frame MS/TP in un file pcap (link type 165, BACnet MS/TP), da aprire con un analizzatore
    di pacchetti. I frame Modbus RTU non hanno un tipo pcap standard e restano fuori. Torna i frame scritti."""
    import struct
    rows = mstp_frames(frames)
    with open(path, "wb") as stream:
        stream.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, PCAP_LINKTYPE_MSTP))
        for frame in rows:
            raw = bytes(frame["raw"])
            if not raw.startswith(b"\x55\xFF"):
                raw = b"\x55\xFF" + raw
            wall = float(frame["wall"] or 0.0)
            seconds = int(wall)
            stream.write(struct.pack("<IIII", seconds, int(round((wall - seconds) * 1e6)) % 1000000, len(raw), len(raw)))
            stream.write(raw)
    return len(rows)


def export_registers_csv(path, registers):
    """Scrive i registri visti (come da BusSniffer.registers()); torna le righe scritte."""
    with open(path, "w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["Slave", tr("Tabella"), tr("Indirizzo"), tr("Valore"), "Hex", tr("Letture"),
                         tr("Scritture"), tr("Ultima volta"), tr("Ultimo accesso")])
        rows = 0
        for entry in registers:
            name = mb.TABLE_WORDS.get(entry["table"], (entry["table"], ""))[0]
            value = entry["value"]
            bits = entry["table"] in ("coil", "discrete")
            writer.writerow([entry["slave"], name, entry["address"], value,
                             "" if value is None or bits else f"0x{value:04X}", entry["reads"], entry["writes"],
                             _when(entry["last_wall"]),
                             tr("lettura") if entry["last_access"] == "read" else tr("scrittura")])
            rows += 1
    return rows
