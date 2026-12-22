"""BACnet MS/TP attivo (master) sulla seriale RS-485, senza Qt.

Il PC entra nell'anello dei master con un suo indirizzo MAC (TS, 0-127): riceve e passa il
token, cerca i master successivi (Poll For Master), manda le sue richieste quando ha il token e
risponde ai frame indirizzati a lui. La macchina a stati segue lo standard (Clause 9) nella forma
semplificata gia' collaudata da altri esploratori BACnet open source (licenza MIT): un thread
legge i frame e decide.

Sopra c'e' BACpypes3: `MstpLinkLayer` e' il livello di collegamento che l'applicazione BACnet
usa come quelli IP o virtuale (Address a un byte = MAC della stazione, LocalBroadcast = 255).

Diverso dall'Ascolto bus (core/sniffer_mstp.py), che non trasmette mai: qui si trasmette. Le
funzioni dei frame (intestazione, CRC, COBS) sono quelle dell'ascolto.

Tempi (millisecondi, Clause 9.5.3): T_no_token 500, T_reply_timeout 255 (qui 295, piu' largo per
gli adattatori USB), T_usage_timeout 95, T_reply_delay 250, T_frame_abort 80 (fra due byte).
"""
import asyncio
import threading
import time
from collections import deque

from . import sniffer_mstp as fr

T_FRAME_ABORT = 0.080
T_NO_TOKEN = 0.500
T_REPLY_TIMEOUT = 0.295
T_USAGE_TIMEOUT = 0.095
T_REPLY_DELAY = 0.250
T_SLOT = 0.010
N_POLL = 50
N_RETRY_TOKEN = 1
MAX_DATA = fr.MAX_DATA

BAUDS = (9600, 19200, 38400, 57600, 76800, 115200)


class MstpError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


# =====================================================================
# linee: la seriale vera e una finta in memoria (per le prove)
# =====================================================================
class SerialLine:
    """La seriale vera (pyserial), 8N1, senza controllo di flusso."""

    def __init__(self, port, baud):
        import serial
        try:
            self._port = serial.Serial(port=port, baudrate=int(baud), bytesize=8, parity="N", stopbits=1,
                                       timeout=T_FRAME_ABORT, write_timeout=1.0, rtscts=False, dsrdtr=False,
                                       xonxoff=False)
        except (serial.SerialException, ValueError, OSError) as exc:
            raise MstpError(str(exc)) from None
        self._timeout = T_FRAME_ABORT
        # T_turnaround (Clause 9.5.3): 40 tempi di bit fra l'ultimo byte ricevuto e la nostra
        # trasmissione, per lasciare all'altro nodo il tempo di liberare la linea RS-485
        self._turnaround = 40 / int(baud)
        self._heard = 0.0
        self.name = port

    def read(self, size, timeout):
        """Torna appena arriva qualcosa. pyserial con read(size) aspetta tutti i byte o tutto il
        tempo: fino alla 7.32.0 ogni frame si leggeva a tempo scaduto e il token si perdeva (7.32.1)."""
        if abs(timeout - self._timeout) > 0.001:
            self._port.timeout = timeout
            self._timeout = timeout
        first = self._port.read(1)
        if not first:
            return first
        waiting = min(self._port.in_waiting, size - 1)
        if waiting:
            first += self._port.read(waiting)
        self._heard = time.monotonic()
        return first

    def write(self, data):
        pause = self._heard + self._turnaround - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        self._port.write(data)
        self._port.flush()

    def close(self):
        try:
            self._port.close()
        except Exception:
            pass


class MemoryBus:
    """Un bus RS-485 finto: quello che una stazione scrive arriva a tutte le altre."""

    def __init__(self):
        self._lines = []
        self._lock = threading.Lock()

    def line(self, name="bus"):
        line = _MemoryLine(self, name)
        with self._lock:
            self._lines.append(line)
        return line

    def _send(self, sender, data):
        with self._lock:
            lines = [line for line in self._lines if line is not sender]
        for line in lines:
            line._feed(data)

    def _drop(self, line):
        with self._lock:
            if line in self._lines:
                self._lines.remove(line)


class _MemoryLine:
    def __init__(self, bus, name):
        self._bus = bus
        self._buffer = bytearray()
        self._cond = threading.Condition()
        self.name = name
        self.closed = False

    def _feed(self, data):
        with self._cond:
            self._buffer += data
            self._cond.notify_all()

    def read(self, size, timeout):
        end = time.monotonic() + timeout
        with self._cond:
            while not self._buffer and not self.closed:
                left = end - time.monotonic()
                if left <= 0:
                    return b""
                self._cond.wait(left)
            data = bytes(self._buffer[:size])
            del self._buffer[:size]
            return data

    def write(self, data):
        if not self.closed:
            self._bus._send(self, bytes(data))

    def close(self):
        self.closed = True
        self._bus._drop(self)
        with self._cond:
            self._cond.notify_all()


# =====================================================================
# nodo master
# =====================================================================
class _Frame:
    __slots__ = ("kind", "dst", "data", "sent")

    def __init__(self, kind, dst, data=b""):
        self.kind, self.dst, self.data = kind, dst, bytes(data)
        self.sent = threading.Event()


class MstpNode:
    """Una stazione master sull'anello. on_receive(src, npdu) arriva dal thread del nodo."""

    def __init__(self, line, mac, max_master=127, max_info_frames=1, on_receive=None):
        if not 0 <= int(mac) <= 127:
            raise MstpError("MAC fuori da 0–127")
        if not int(mac) <= int(max_master) <= 127:
            raise MstpError("Max master fuori da MAC–127")
        self.line = line
        self.ts = int(mac)
        self.max_master = int(max_master)
        self.max_info_frames = max(1, int(max_info_frames))
        self.on_receive = on_receive or (lambda src, npdu: None)
        self._queue = deque()
        self._qlock = threading.Lock()
        self._buf = bytearray()
        self._running = False
        self._thread = None
        # stato della macchina
        self.ns = self.ps = self.ts
        self.token_count = N_POLL
        self.frame_count = 0
        self.sole_master = False
        self.reply_source = None
        # contatori (per lo stato a video)
        self.stats = {"tokens": 0, "sent": 0, "received": 0, "errors": 0, "masters": set()}
        self.last_token = 0.0

    # --- verso l'alto
    def send(self, dst, npdu, expecting_reply=None):
        """Mette in coda un NPDU per la stazione dst (255 = broadcast); parte al prossimo token."""
        npdu = bytes(npdu)
        if len(npdu) > MAX_DATA:
            raise MstpError("NPDU di {0} byte, oltre i {1} di MS/TP".format(len(npdu), MAX_DATA))
        if expecting_reply is None:
            expecting_reply = len(npdu) > 1 and bool(npdu[1] & 0x04)
        kind = fr.DATA_EXPECTING_REPLY if expecting_reply and dst != fr.BROADCAST else fr.DATA_NOT_EXPECTING_REPLY
        frame = _Frame(kind, int(dst), npdu)
        with self._qlock:
            self._queue.append(frame)
        return frame

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._run, name=f"mstp-{self.ts}", daemon=True)
        self._thread.start()

    def stop(self, wait=2.0):
        self._running = False
        try:
            self.line.close()
        except Exception:
            pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(wait)

    @property
    def has_token_recently(self):
        return time.monotonic() - self.last_token < 3 * T_NO_TOKEN + 1

    # --- frame
    def _write(self, kind, dst, data=b""):
        self.line.write(fr.build_frame(kind, dst, self.ts, data))
        if kind in fr.DATA_TYPES:
            self.stats["sent"] += 1

    def _read_some(self, size, timeout):
        try:
            return self.line.read(size, timeout)
        except Exception:
            self._running = False
            return b""

    def _sync(self):
        """Toglie dal buffer quello che sta prima di un preambolo 55 FF."""
        at = self._buf.find(fr.PREAMBLE)
        if at > 0:
            del self._buf[:at]
            self.stats["errors"] += 1
        elif at < 0:
            keep = 1 if self._buf[-1:] == b"\x55" else 0
            if len(self._buf) > keep:
                self.stats["errors"] += 1
            del self._buf[:len(self._buf) - keep]

    def _next(self, timeout):
        """Il prossimo frame valido: (tipo, dst, src, dati) | "timeout" | "invalid"."""
        end = time.monotonic() + timeout
        while self._running:
            self._sync()
            if len(self._buf) >= fr.HEADER_LENGTH:
                header = bytes(self._buf[:fr.HEADER_LENGTH])
                if not fr.header_ok(header):
                    del self._buf[:2]
                    self.stats["errors"] += 1
                    return "invalid"
                total = fr.frame_length(bytes(self._buf))
                if not total:
                    del self._buf[:2]
                    self.stats["errors"] += 1
                    return "invalid"
                while len(self._buf) < total and self._running:
                    more = self._read_some(total - len(self._buf), T_FRAME_ABORT)
                    if not more:
                        del self._buf[:2]
                        self.stats["errors"] += 1
                        return "invalid"
                    self._buf += more
                frame = bytes(self._buf[:total])
                del self._buf[:total]
                info = fr.decode(frame)
                if info is None or info.get("ok") is False:
                    self.stats["errors"] += 1
                    return "invalid"
                return info["type"], info["dst"], info["src"], info.get("data", b"")
            left = end - time.monotonic() if not self._buf else T_FRAME_ABORT
            if left <= 0:
                return "timeout"
            more = self._read_some(fr.HEADER_LENGTH - len(self._buf) if self._buf else 512, left)
            if not more:
                if self._buf:
                    self._buf.clear()
                    return "invalid"
                if time.monotonic() >= end:
                    return "timeout"
                continue
            self._buf += more
        return "timeout"

    def _deliver(self, src, data):
        self.stats["received"] += 1
        try:
            self.on_receive(src, data)
        except Exception:
            pass

    # --- stati
    def _run(self):
        state = "initialize"
        while self._running:
            try:
                state = getattr(self, "_" + state)()
            except Exception:
                if not self._running:
                    break
                time.sleep(0.05)
                state = "idle"

    def _initialize(self):
        self.ns = self.ps = self.ts
        self.token_count = N_POLL
        self.frame_count = 0
        self.sole_master = False
        return "idle"

    def _idle(self):
        while self._running:
            got = self._next(T_NO_TOKEN + T_SLOT * self.ts)
            if got == "timeout":
                # nessun token: lo genera il master con l'indirizzo piu' basso che si accorge
                self.ps = (self.ts + 1) % (self.max_master + 1)
                self.ns = self.ts
                self.token_count = 0
                return "poll_for_master"
            if got == "invalid":
                continue
            kind, dst, src, data = got
            if dst not in (self.ts, fr.BROADCAST):
                if kind == fr.TOKEN:
                    self.stats["masters"].add(src)
                continue
            if kind == fr.POLL_FOR_MASTER and dst == self.ts:
                self._write(fr.REPLY_TO_POLL_FOR_MASTER, src)
            elif kind == fr.TOKEN and dst == self.ts:
                self.stats["masters"].add(src)
                self.frame_count = 0
                self.sole_master = False
                return "use_token"
            elif kind == fr.TEST_REQUEST and dst == self.ts:
                self._write(fr.TEST_RESPONSE, src, data)
            elif kind in (fr.DATA_EXPECTING_REPLY, fr.DATA_NOT_EXPECTING_REPLY):
                self._deliver(src, data)
                if kind == fr.DATA_EXPECTING_REPLY and dst == self.ts:
                    self.reply_source = src
                    return "answer_data_request"
        return "idle"

    def _answer_data_request(self):
        """Una richiesta confermata per noi: la risposta deve partire entro T_reply_delay, se no
        si manda Reply Postponed e la risposta parte con il prossimo token."""
        end = time.monotonic() + T_REPLY_DELAY * 0.8
        while time.monotonic() < end:
            with self._qlock:
                reply = next((f for f in self._queue if f.dst == self.reply_source), None)
                if reply is not None:
                    self._queue.remove(reply)
            if reply is not None:
                reply.kind = fr.DATA_NOT_EXPECTING_REPLY if not reply.data or not reply.data[1] & 0x04 \
                    else fr.DATA_EXPECTING_REPLY
                self._write(reply.kind, reply.dst, reply.data)
                reply.sent.set()
                return "idle"
            time.sleep(0.002)
        self._write(fr.REPLY_POSTPONED, self.reply_source)
        return "idle"

    def _use_token(self):
        self.last_token = time.monotonic()
        self.stats["tokens"] += 1
        with self._qlock:
            frame = self._queue.popleft() if self._queue else None
        if frame is None:
            self.frame_count = self.max_info_frames
            return "done_with_token"
        self._write(frame.kind, frame.dst, frame.data)
        frame.sent.set()
        self.frame_count += 1
        if frame.kind == fr.DATA_EXPECTING_REPLY:
            return "wait_for_reply"
        return "done_with_token"

    def _wait_for_reply(self):
        got = self._next(T_REPLY_TIMEOUT)
        if got == "timeout":
            self.frame_count = self.max_info_frames
            return "done_with_token"
        if got == "invalid":
            return "done_with_token"
        kind, dst, src, data = got
        if kind in (fr.TOKEN, fr.REPLY_TO_POLL_FOR_MASTER, fr.TEST_REQUEST, fr.POLL_FOR_MASTER):
            return "idle"                          # frame inatteso: qualcun altro ha il token
        if kind == fr.REPLY_POSTPONED:
            return "done_with_token"
        if dst == self.ts and kind in (fr.DATA_NOT_EXPECTING_REPLY, fr.DATA_EXPECTING_REPLY):
            self._deliver(src, data)
            return "done_with_token"
        if dst == self.ts:
            return "done_with_token"
        return "idle"

    def _done_with_token(self):
        mod = self.max_master + 1
        if self.frame_count < self.max_info_frames:
            return "use_token"
        if not self.sole_master and self.ns == self.ts:
            self.ps = (self.ts + 1) % mod
            return "poll_for_master"
        if self.token_count < N_POLL - 1:
            self.token_count += 1
            if self.sole_master and self.ns != (self.ts + 1) % mod:
                self.frame_count = 0
                return "use_token"
            return "pass_token"
        if (self.ps + 1) % mod == self.ns:
            if not self.sole_master:
                self.ps = self.ts
                self.token_count = 1
                return "pass_token"
            self.ps = (self.ns + 1) % mod
            self.ns = self.ts
            self.token_count = 1
            return "poll_for_master"
        self.ps = (self.ps + 1) % mod
        return "poll_for_master"

    def _pass_token(self):
        for _ in range(N_RETRY_TOKEN + 1):
            self._write(fr.TOKEN, self.ns)
            got = self._next(T_USAGE_TIMEOUT)
            if got != "timeout":
                if isinstance(got, tuple):
                    # chi ha il token ha cominciato a usarlo: torniamo ad ascoltare. Il frame
                    # letto non si perde se era per noi
                    return self._handle_seen(got)
                return "idle"
        self.ps = (self.ns + 1) % (self.max_master + 1)
        self.ns = self.ts
        self.token_count = 0
        return "poll_for_master"

    def _handle_seen(self, got):
        kind, dst, src, data = got
        if dst in (self.ts, fr.BROADCAST) and kind in (fr.DATA_EXPECTING_REPLY, fr.DATA_NOT_EXPECTING_REPLY):
            self._deliver(src, data)
            if kind == fr.DATA_EXPECTING_REPLY and dst == self.ts:
                self.reply_source = src
                return "answer_data_request"
        if kind == fr.TOKEN and dst == self.ts:
            self.frame_count = 0
            return "use_token"
        if kind == fr.POLL_FOR_MASTER and dst == self.ts:
            self._write(fr.REPLY_TO_POLL_FOR_MASTER, src)
        return "idle"

    def _poll_for_master(self):
        mod = self.max_master + 1
        while self._running:
            if self.ps == self.ts:
                self.ps = (self.ps + 1) % mod
            self._write(fr.POLL_FOR_MASTER, self.ps)
            got = self._next(T_USAGE_TIMEOUT)
            if isinstance(got, tuple):
                kind, dst, src, _data = got
                if kind == fr.REPLY_TO_POLL_FOR_MASTER and dst == self.ts:
                    self.sole_master = False
                    self.ns = src
                    self.ps = self.ts
                    self.token_count = 0
                    self.stats["masters"].add(src)
                    return "pass_token"
                return self._handle_seen(got)
            if self.sole_master:
                self.frame_count = 0
                return "use_token"
            if self.ns != self.ts:
                return "pass_token"
            if (self.ps + 1) % mod == self.ts:
                self.sole_master = True
                self.frame_count = 0
                return "use_token"
            self.ps = (self.ps + 1) % mod
        return "idle"


# =====================================================================
# livello di collegamento per BACpypes3
# =====================================================================
def _make_link_layer():
    from bacpypes3.comm import Server
    from bacpypes3.pdu import Address, PDU

    class MstpLinkLayer(Server):
        """Livello di collegamento MS/TP per l'applicazione BACpypes3."""

        def __init__(self, node, loop):
            Server.__init__(self)
            self.node = node
            self.loop = loop
            node.on_receive = self._received

        async def indication(self, pdu):
            dst = pdu.pduDestination
            if dst.addrType == Address.localBroadcastAddr or dst.addrType == Address.globalBroadcastAddr:
                mac = fr.BROADCAST
            else:
                mac = dst.addrAddr[0] if dst.addrAddr else fr.BROADCAST
            self.node.send(mac, pdu.pduData)

        def _received(self, src, data):
            pdu = PDU(bytes(data), source=Address(int(src)), destination=Address(self.node.ts))
            asyncio.run_coroutine_threadsafe(self.response(pdu), self.loop)

        def close(self):
            self.node.stop()

    return MstpLinkLayer


_LINK_CLASS = None


def link_layer(node, loop):
    global _LINK_CLASS
    if _LINK_CLASS is None:
        _LINK_CLASS = _make_link_layer()
    return _LINK_CLASS(node, loop)
