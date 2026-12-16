"""Una finta linea Modbus TCP su 127.0.0.1 per le prove: byte veri su un
socket, come un gateway con piu' slave dietro. Si vede quali domande arrivano
davvero e si puo' spegnere o riaccendere uno slave durante la prova."""
import random
import socket
import struct
import threading
import time


class FakeLine:
    """devices: {slave: {"holding": {indirizzo: valore}, "input": ..., "coils": {indirizzo: 0/1},
    "discrete": ...}}. Uno slave che non c'e' (o in mute) non risponde; un
    indirizzo che lo slave non ha riceve l'eccezione 02, come dai dispositivi veri."""

    def __init__(self, devices, behavior=None):
        """behavior: {slave: {"garble": 0.1, "delays": [0.1, 0.4], "twin": {...},
        "busy": 2, "short": True}} per simulare una linea con problemi: risposte
        illeggibili (byte contati male), ritardi a giro, un secondo dispositivo
        con lo stesso ID che risponde a turno, eccezione 06 (occupato) alle prime
        `busy` domande (None: sempre), risposte con un registro in meno di
        quelli chiesti."""
        self.devices = devices
        self.behavior = behavior or {}
        self._rng = random.Random(1)
        self._turn = {}
        self.mute = set()
        self.requests = []              # (ora, slave, funzione, inizio, quantita')
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self.sock.close()

    def asked(self, slave=None):
        return [r[1:] for r in self.requests if slave is None or r[1] == slave]

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _answer(self, unit, pdu):
        fc = pdu[0]
        if fc not in (1, 2, 3, 4):              # FC43 e le altre: funzione non supportata
            self.requests.append((time.monotonic(), unit, fc, None, None))
            if unit in self.mute or unit not in self.devices:
                return None
            return bytes([fc | 0x80, 1])
        start, count = struct.unpack(">HH", pdu[1:5])
        self.requests.append((time.monotonic(), unit, fc, start, count))
        if unit in self.mute or unit not in self.devices:
            return None
        device = self.devices[unit]
        twin = self.behavior.get(unit, {}).get("twin")
        if twin is not None:                    # ID duplicato: rispondono a turno
            self._turn[unit] = not self._turn.get(unit, False)
            device = twin if self._turn[unit] else device
        table = device.get({1: "coils", 2: "discrete", 3: "holding", 4: "input"}.get(fc), {})
        behavior = self.behavior.get(unit, {})
        if "busy" in behavior and (behavior["busy"] is None or behavior["busy"] > 0):
            if behavior["busy"] is not None:
                behavior["busy"] -= 1
            return bytes([fc | 0x80, 6])        # occupato: riprovare piu' tardi
        if any(a not in table for a in range(start, start + count)):
            return bytes([fc | 0x80, 2])
        if fc in (3, 4):
            if self.behavior.get(unit, {}).get("short") and count > 1:
                count -= 1                      # risposta corta, fuori standard
            data = b"".join(struct.pack(">H", table[a] & 0xFFFF) for a in range(start, start + count))
        else:
            bits = sum(1 << i for i in range(count) if table[start + i])
            data = bits.to_bytes((count + 7) // 8, "little")
        return bytes([fc, len(data)]) + data

    def _client(self, conn):
        with conn:
            while True:
                try:
                    head = conn.recv(7)
                except OSError:
                    return
                if len(head) < 7:
                    return
                tid, _, length, unit = struct.unpack(">HHHB", head)
                body = self._answer(unit, conn.recv(length - 1))
                behavior = self.behavior.get(unit, {})
                delays = behavior.get("delays")
                if delays:
                    time.sleep(delays[len(self.requests) % len(delays)])
                if body is not None and self._rng.random() < behavior.get("garble", 0):
                    body = bytes([body[0], 200]) + body[2:]      # byte contati male: risposta illeggibile
                if body is not None:
                    conn.sendall(struct.pack(">HHHB", tid, 0, len(body) + 1, unit) + body)
