"""Bus RS-485 simulato per la Demo dell'Ascolto bus (7.19, frontend/sniffer_backend.py).

Senza hardware la pagina deve mostrare un bus vero: qui c'e' un master che interroga gli slave
della Demo Modbus (frontend/demo.py: 1, 2, 5, 17), con qualche scrittura, un'eccezione, uno
slave assente che non risponde e i disturbi dell'inverter; oppure un piccolo anello BACnet MS/TP
(master 1, 3 e 7, uno slave MS/TP al 20) con token, Poll For Master e qualche frame dati.

La linea simulata ha velocita' e formato suoi (`DEMO_LINES`). Letta con gli stessi parametri i
byte arrivano come sono; letta con altri, una UART simulata bit per bit li legge come farebbe una
porta vera (byte sbagliati, frame illeggibili): cosi' Rileva parametri trova davvero la linea e un
ascolto alla velocita' sbagliata si vede come sul campo.

Tutto senza Qt e senza porte: `DemoStream` e' l'iteratore dei blocchi (istante, byte) per
`sniffer.FakeSource`, in tempo reale per l'ascolto o tutto subito per la ricerca dei parametri.
"""
import bisect
import collections
import math
import random
import struct
import time

from . import sniffer as sn
from . import sniffer_modbus as mb
from . import sniffer_mstp as ms

# protocollo -> (baud, parita', bit di stop) della linea simulata
DEMO_LINES = {"modbus": (19200, "E", 1), "mstp": (38400, "N", 1)}
USB_TICK = 0.016            # gli adattatori USB consegnano i byte a blocchi
WINDOW_S = 0.5              # traffico preparato alla volta


def demo_line(protocol):
    """(baud, parita', stop) della linea simulata per il protocollo scelto ("auto" = Modbus)."""
    return DEMO_LINES["mstp" if protocol == "mstp" else "modbus"]


# ----------------------------------------------------------------- Modbus
def _rtu(*parts):
    return mb.add_crc(b"".join(bytes(p) if not isinstance(p, int) else bytes((p,)) for p in parts))


def _u16(value):
    return int(value).to_bytes(2, "big")


def _float_registers(value):
    raw = struct.pack(">f", value)
    return [int.from_bytes(raw[:2], "big"), int.from_bytes(raw[2:], "big")]


class ModbusScript:
    """Il master della Demo: interroga a giro gli slave 1, 2, 5 e 17; ogni tanto scrive il
    setpoint del termostato e la frequenza dell'inverter, chiede un indirizzo che lo slave 1 non
    ha (eccezione 02) e lo slave 9, che non c'e' (nessuna risposta); l'inverter disturba la
    linea e qualche sua risposta arriva rovinata."""

    POLLS = ((1, 3, 0, 10), (2, 3, 0, 4), (5, 1, 0, 16), (17, 4, 0, 6), (5, 2, 0, 16), (1, 4, 0, 4))

    def __init__(self, rng):
        self.rng = rng
        self.n = 0
        self.setpoint = 210
        self.frequency = 480
        self.coils = 0b0000000010100101
        self.energy = 1_254_300

    def _values(self, slave, fc, address, count, t):
        r = self.rng
        if fc in (1, 2):
            if fc == 1:
                if r.random() < 0.05:
                    self.coils ^= 1 << r.randrange(8)
                word = self.coils
            else:
                word = 0b0011000000001101 ^ (1 << (int(t / 7) % 4))
            return [(word >> i) & 1 for i in range(address, address + count)]
        if slave == 1 and fc == 3:
            values = []
            for base in (230.4, 229.8, 231.1, 12.6, 50.0):
                wobble = 0.02 if base == 50.0 else 0.4
                values += _float_registers(round(base + wobble * math.sin(t / 3 + base) + r.uniform(-0.05, 0.05), 2))
            return values[address:address + count]
        if slave == 1 and fc == 4:
            self.energy += r.randrange(0, 3)
            return [self.energy >> 16, self.energy & 0xFFFF, 0, 1520 + r.randrange(-6, 7)][address:address + count]
        if slave == 2:
            temp = int(round(214 + 6 * math.sin(t / 40) + r.uniform(-1, 1)))
            return [temp, self.setpoint, 1, max(0, min(100, (self.setpoint - temp) * 8 + 30))][address:address + count]
        if slave == 17:
            current = 76 + r.randrange(-3, 4)
            return [self.frequency, current, self.frequency * current // 20, 8123, 0, 1][address:address + count]
        return [0] * count

    def cycle(self, t, char_s):
        """Una domanda con la sua risposta (o senza): (segmenti, istante dopo)."""
        r = self.rng
        n = self.n
        self.n += 1
        segments = []

        def send(at, frame):
            segments.append((at, frame))
            return at + len(frame) * char_s

        def turnaround(slave):
            return r.uniform(0.008, 0.018) + (0.025 if slave == 17 else 0.0)

        if n % 29 == 17:                            # indirizzo che lo slave 1 non ha
            end = send(t, _rtu(1, 3, _u16(60), _u16(2)))
            end = send(end + turnaround(1), _rtu(1, 0x83, 2))
        elif n % 37 == 30:                          # lo slave 9 non c'e': il master aspetta 300 ms
            end = send(t, _rtu(9, 3, _u16(0), _u16(2))) + 0.3
        elif n % 23 == 11:                          # setpoint del termostato
            self.setpoint = 220 if self.setpoint == 210 else 210
            request = _rtu(2, 6, _u16(1), _u16(self.setpoint))
            end = send(t, request)
            end = send(end + turnaround(2), request)
        elif n % 53 == 40:                          # frequenza dell'inverter (due registri)
            self.frequency = 450 if self.frequency == 480 else 480
            body = _u16(self.frequency) + _u16(1)
            end = send(t, _rtu(17, 16, _u16(10), _u16(2), 4, body))
            end = send(end + turnaround(17), _rtu(17, 16, _u16(10), _u16(2)))
        else:
            slave, fc, address, count = self.POLLS[n % len(self.POLLS)]
            end = send(t, _rtu(slave, fc, _u16(address), _u16(count)))
            values = self._values(slave, fc, address, count, t)
            if fc in (1, 2):
                data = bytearray((count + 7) // 8)
                for i, bit in enumerate(values):
                    data[i // 8] |= (bit & 1) << (i % 8)
            else:
                data = b"".join(_u16(v & 0xFFFF) for v in values)
            response = bytearray(_rtu(slave, fc, len(data), bytes(data)))
            if slave == 17 and r.random() < 0.04:  # disturbi dell'inverter: un byte rovinato
                response[3 + r.randrange(len(response) - 5)] ^= 0x10
            end = send(end + turnaround(slave), bytes(response))
        return segments, end + r.uniform(0.02, 0.045)


# ----------------------------------------------------------------- MS/TP
def _read_property(invoke, instance=1):
    return bytes.fromhex(f"0104 0004 {invoke:02X} 0C 0C {instance:08X} 1955".replace(" ", ""))


def _read_property_ack(invoke, value, instance=1):
    return (bytes.fromhex(f"0100 30 {invoke:02X} 0C 0C {instance:08X} 1955 3E 44".replace(" ", ""))
            + struct.pack(">f", value) + b"\x3F")


def _i_am(device):
    # I-Am: device, APDU massimo 480, nessuna segmentazione, costruttore 7
    return bytes.fromhex(f"0100 1000 C4 {(8 << 22) | device:08X} 2201E0 9103 2107".replace(" ", ""))


class MstpScript:
    """L'anello della Demo: i master 1, 3 e 7 si passano il token; l'1 legge un valore dallo
    slave MS/TP 20 (che a volte risponde con i dati rovinati), il 7 legge dal 3, il 3 si annuncia
    (I-Am); il 7 cerca nuovi master dopo di se' (8-11, nessuno risponde)."""

    MASTERS = (1, 3, 7)
    SLAVE = 20

    def __init__(self, rng):
        self.rng = rng
        self.n = 0
        self.invoke = 0

    def cycle(self, t, char_s):
        """Un giro del token: (segmenti, istante dopo)."""
        r = self.rng
        n = self.n
        self.n += 1
        segments = []

        def send(at, frame, pad=False):
            if pad:
                frame += b"\xFF"
            segments.append((at, frame))
            return at + len(frame) * char_s + r.uniform(0.0008, 0.0025)

        for i, master in enumerate(self.MASTERS):
            successor = self.MASTERS[(i + 1) % len(self.MASTERS)]
            if master == 1 and n % 2 == 0:
                self.invoke = (self.invoke + 1) % 256
                t = send(t, ms.build_frame(ms.DATA_EXPECTING_REPLY, self.SLAVE, 1, _read_property(self.invoke)))
                reply = bytearray(ms.build_frame(ms.DATA_NOT_EXPECTING_REPLY, 1, self.SLAVE, _read_property_ack(
                    self.invoke, round(21.0 + 1.5 * math.sin(n / 30) + r.uniform(-0.1, 0.1), 2))))
                if r.random() < 0.03:
                    reply[ms.HEADER_LENGTH + 4] ^= 0x01         # dati rovinati: CRC dei dati sbagliato
                t = send(t + r.uniform(0.002, 0.006), bytes(reply), pad=True)
            if master == 3 and n % 10 == 4:
                t = send(t, ms.build_frame(ms.DATA_NOT_EXPECTING_REPLY, ms.BROADCAST, 3, _i_am(3)))
            if master == 7 and n % 5 == 1:
                self.invoke = (self.invoke + 1) % 256
                t = send(t, ms.build_frame(ms.DATA_EXPECTING_REPLY, 3, 7, _read_property(self.invoke, 2)))
                t = send(t + r.uniform(0.002, 0.005), ms.build_frame(
                    ms.DATA_NOT_EXPECTING_REPLY, 7, 3, _read_property_ack(self.invoke, 48.5, 2)), pad=True)
            if master == 7 and n % 3 == 0:
                t = send(t, ms.build_frame(ms.POLL_FOR_MASTER, 8 + (n // 3) % 4, 7)) + 0.02   # nessuna risposta
            t = send(t, ms.build_frame(ms.TOKEN, successor, master))
        return segments, t


# ----------------------------------------------------------------- dalla linea alla porta
def _bits(byte, parity, stopbits):
    bits = [0] + [(byte >> i) & 1 for i in range(8)]
    ones = bin(byte).count("1")
    if parity == "E":
        bits.append(ones % 2)
    elif parity == "O":
        bits.append(1 - ones % 2)
    return bits + [1] * int(stopbits)


class Uart:
    """La linea come livelli nel tempo e una UART che la legge con le sue impostazioni: campiona a
    meta' di ogni bit dopo il fronte di discesa dello start; i byte con parita' o stop sbagliati li
    consegna lo stesso (come i driver), poi cerca il fronte di start dopo."""

    def __init__(self, segments, baudrate, parity, stopbits):
        bit = 1 / baudrate
        self.times, self.levels = [], []
        level = 1
        for start, data in segments:
            t = start
            for byte in data:
                for value in _bits(byte, parity, stopbits):
                    if value != level:
                        self.times.append(t)
                        self.levels.append(value)
                        level = value
                    t += bit

    def _level(self, t):
        i = bisect.bisect_right(self.times, t) - 1
        return self.levels[i] if i >= 0 else 1

    def receive(self, baudrate, parity):
        bit = 1 / baudrate
        out, t = [], -1.0
        i = 0
        while True:
            i = bisect.bisect_right(self.times, t)
            while i < len(self.times) and self.levels[i] != 0:
                i += 1
            if i >= len(self.times):
                return out
            fall = self.times[i]
            if self._level(fall + bit / 2):         # disturbo, non uno start
                t = fall + bit / 2
                continue
            value = sum(self._level(fall + (1.5 + k) * bit) << k for k in range(8))
            stop_at = fall + (9 + (parity != "N") + 0.5) * bit
            out.append((stop_at, value))
            t = stop_at


def _same_bytes(line, baudrate, parity, stopbits):
    """Con questi parametri la porta riceve gli stessi byte della linea? Una linea con la parita'
    letta senza (o con l'altra parita') da' gli stessi byte; una senza letta con la parita' no."""
    line_baud, line_parity, line_stop = line
    if int(baudrate) != line_baud:
        return False
    if parity == line_parity:
        return True
    return line_parity != "N"


def received(segments, line, baudrate, parity, stopbits, tick=USB_TICK):
    """I blocchi (istante, byte) che la porta impostata cosi' consegna per i segmenti della linea."""
    arrivals = []
    if _same_bytes(line, baudrate, parity, stopbits):
        char_s = sn.char_bits(line[1], line[2]) / line[0]
        for start, data in segments:
            arrivals += [(start + (i + 1) * char_s, byte) for i, byte in enumerate(data)]
    elif segments:
        arrivals = Uart(segments, *line).receive(int(baudrate), parity)
    chunks = collections.OrderedDict()
    for t, byte in arrivals:
        chunks.setdefault(math.ceil(round(t / tick, 9)), bytearray()).append(byte)
    return [(key * tick, bytes(data)) for key, data in chunks.items()]


class DemoStream:
    """Iteratore dei blocchi (istante, byte) di una porta impostata a (baudrate, parity,
    stopbits) attaccata al bus simulato. `realtime`: i blocchi arrivano quando e' la loro ora (fra
    un blocco e l'altro una lettura vuota ogni `idle_s`, come una porta vera senza byte);
    altrimenti tutti subito, con il tempo che parte da 0."""

    def __init__(self, protocol, baudrate, parity="N", stopbits=1, seed=None, realtime=True,
                 clock=time.monotonic, sleep=time.sleep, idle_s=0.02):
        self.protocol = "mstp" if protocol == "mstp" else "modbus"
        self.line = demo_line(self.protocol)
        rng = random.Random(seed)
        self.script = MstpScript(rng) if self.protocol == "mstp" else ModbusScript(rng)
        self.read = (int(baudrate), parity, int(stopbits))
        self.realtime = realtime
        self._clock, self._sleep, self._idle = clock, sleep, idle_s
        self._line_char = sn.char_bits(self.line[1], self.line[2]) / self.line[0]
        self._t = 0.02
        self._queue = collections.deque()
        self._start = None if realtime else 0.0

    def __iter__(self):
        return self

    def _fill(self):
        segments, until = [], self._t + WINDOW_S
        while self._t < until:
            cycle, self._t = self.script.cycle(self._t, self._line_char)
            segments += cycle
        self._queue.extend(received(segments, self.line, *self.read))

    def __next__(self):
        if self._start is None:
            self._start = self._clock()
        while not self._queue:
            self._fill()
        t_rel, data = self._queue[0]
        due = self._start + t_rel
        if self.realtime:
            now = self._clock()
            if now < due:
                self._sleep(min(due - now, self._idle))
                now = self._clock()
                if now < due:
                    return now, b""                 # il bus tace ancora
        self._queue.popleft()
        return due, data

    def take(self, seconds):
        """I blocchi dei primi `seconds` secondi (solo senza tempo reale)."""
        out = []
        while True:
            item = next(self)
            out.append(item)
            if item[0] >= seconds:
                return out


def demo_source(protocol, baudrate, parity="N", stopbits=1, seed=None, **options):
    """La sorgente finta dell'ascolto in Demo: non finisce mai (finche' non si ferma)."""
    return sn.FakeSource(DemoStream(protocol, baudrate, parity, stopbits, seed=seed, **options), tail_s=0)


def demo_factory(protocol, seconds=2.4, delay_s=0.0, seed=None):
    """Per sniffer.detect_line in Demo: (baudrate, parity, stopbits) -> sorgente finta con
    `seconds` secondi di bus letti con quei parametri. `delay_s` fra una lettura e l'altra: la
    ricerca dura un poco anche in Demo e l'avanzamento si vede."""
    def factory(baudrate, parity, stopbits):
        stream = DemoStream(protocol, baudrate, parity, stopbits, seed=seed, realtime=False)
        return sn.FakeSource(stream.take(seconds), tail_s=0.3, delay_s=delay_s)
    return factory
