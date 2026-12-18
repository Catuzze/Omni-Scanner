#!/usr/bin/env python3
"""Client Modbus TCP minimo e indipendente dal modello del Lab.

Usa solo socket e struct della libreria standard: non importa omni_lab ne' pymodbus, cosi' le prove
guardano il banco dall'esterno, come farebbe un programma vero.

    python3 tools/lab_client.py --host 127.0.0.1 --port 5020 --unit 1 read holding 0 1
    python3 tools/lab_client.py --unit 1 write coil 0 1
"""
import argparse
import socket
import struct
import sys

TIMEOUT_S = 2.0


class ModbusTimeout(Exception):
    """Nessuna risposta entro il tempo: l'ID non esiste o il dispositivo e' scollegato."""


class ModbusException(Exception):
    """Risposta d'eccezione Modbus (codice 1..11)."""

    def __init__(self, code, function):
        super().__init__(f"eccezione Modbus {code:02d} sulla funzione {function}")
        self.code = code
        self.function = function


def _recv_exact(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("connessione chiusa dal server")
        data += chunk
    return data


def _request(host, port, unit, pdu, timeout=TIMEOUT_S, tid=1):
    """Manda un PDU in un frame MBAP e restituisce il PDU di risposta (controllando eccezioni)."""
    frame = struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(frame)
            head = _recv_exact(sock, 7)
            rtid, proto, length, runit = struct.unpack(">HHHB", head)
            if proto != 0 or length < 2:
                raise ConnectionError("intestazione MBAP non valida")
            body = _recv_exact(sock, length - 1)
    except (socket.timeout, TimeoutError) as exc:
        raise ModbusTimeout(f"nessuna risposta entro {timeout} s (ID {unit})") from exc
    if rtid != tid or runit != unit:
        raise ConnectionError("risposta non corrispondente alla richiesta")
    function = pdu[0]
    if body[0] == function | 0x80:
        raise ModbusException(body[1], function)
    if body[0] != function:
        raise ConnectionError(f"funzione inattesa nella risposta: {body[0]}")
    return body


def _read_bits(function, host, port, unit, address, count, timeout):
    body = _request(host, port, unit, struct.pack(">BHH", function, address, count), timeout)
    data = body[2:2 + body[1]]
    return [(data[i // 8] >> (i % 8)) & 1 for i in range(count)]


def _read_words(function, host, port, unit, address, count, timeout):
    body = _request(host, port, unit, struct.pack(">BHH", function, address, count), timeout)
    return list(struct.unpack(">" + "H" * (body[1] // 2), body[2:2 + body[1]]))


def read_coils(host, port, unit, address, count=1, timeout=TIMEOUT_S):
    return _read_bits(1, host, port, unit, address, count, timeout)


def read_discrete(host, port, unit, address, count=1, timeout=TIMEOUT_S):
    return _read_bits(2, host, port, unit, address, count, timeout)


def read_holding(host, port, unit, address, count=1, timeout=TIMEOUT_S):
    return _read_words(3, host, port, unit, address, count, timeout)


def read_input(host, port, unit, address, count=1, timeout=TIMEOUT_S):
    return _read_words(4, host, port, unit, address, count, timeout)


def write_coil(host, port, unit, address, value, timeout=TIMEOUT_S):
    raw = 0xFF00 if value else 0x0000
    _request(host, port, unit, struct.pack(">BHH", 5, address, raw), timeout)


def write_register(host, port, unit, address, value, timeout=TIMEOUT_S):
    _request(host, port, unit, struct.pack(">BHH", 6, address, value & 0xFFFF), timeout)


def raw_request(host, port, unit, pdu, timeout=TIMEOUT_S):
    """PDU a piacere (per le prove di funzioni non permesse)."""
    return _request(host, port, unit, pdu, timeout)


READERS = {"coil": read_coils, "discrete": read_discrete, "holding": read_holding, "input": read_input}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Client Modbus TCP minimo del Lab")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5020)
    parser.add_argument("--unit", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=TIMEOUT_S)
    sub = parser.add_subparsers(dest="cmd", required=True)
    rd = sub.add_parser("read")
    rd.add_argument("table", choices=sorted(READERS))
    rd.add_argument("address", type=int)
    rd.add_argument("count", type=int, nargs="?", default=1)
    wr = sub.add_parser("write")
    wr.add_argument("table", choices=["coil", "holding"])
    wr.add_argument("address", type=int)
    wr.add_argument("value", type=int)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "read":
            values = READERS[args.table](args.host, args.port, args.unit, args.address, args.count, args.timeout)
            print(" ".join(str(v) for v in values))
        elif args.table == "coil":
            write_coil(args.host, args.port, args.unit, args.address, args.value, args.timeout)
            print("ok")
        else:
            write_register(args.host, args.port, args.unit, args.address, args.value, args.timeout)
            print("ok")
    except ModbusException as exc:
        print(f"errore: {exc}", file=sys.stderr)
        return 2
    except (ModbusTimeout, OSError) as exc:
        print(f"errore: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
