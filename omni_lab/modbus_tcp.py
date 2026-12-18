"""Server Modbus TCP multi-slave del Lab: un solo endpoint, nessun datastore proprio.

Ogni richiesta passa dal modello del contratto (sez. 7): bench.is_online / read / write.
Server scritto a mano sopra asyncio (parser MBAP): pymodbus risponde all'ID sconosciuto con l'eccezione 0x0B
e non permette di restare in silenzio per slave, che invece il contratto richiede (timeout lato client).
Solo libreria standard: nessuna dipendenza da pymodbus per il server."""
import asyncio
import errno
import logging
import struct
import threading

from omni_lab.errors import MODBUS_EXCEPTION, LabError

log = logging.getLogger("omni_lab.modbus")

MAX_REGISTERS = 125          # FC03/FC04 in lettura
MAX_BITS = 2000              # FC01/FC02
MAX_WRITE_REGISTERS = 123    # FC16
MAX_WRITE_COILS = 1968       # FC15
MAX_CLIENTS = 64
BODY_TIMEOUT_S = 5.0         # un frame iniziato e mai finito non tiene occupata la connessione

READ_TABLES = {1: "coil", 2: "discrete", 3: "holding", 4: "input"}


class ModbusStartError(RuntimeError):
    """La porta non si apre: il messaggio dice perche' (occupata, permesso negato, indirizzo sbagliato)."""

    def __init__(self, message, kind="bind"):
        super().__init__(message)
        self.message = message
        self.kind = kind          # "busy", "permission", "bind", "timeout"


class _Silence(Exception):
    """Nessuna risposta: il client va in timeout."""


def _exception(unit, fc, code):
    return struct.pack(">BBB", unit, fc | 0x80, code)


def _pack_bits(bits):
    out = bytearray((len(bits) + 7) // 8)
    for i, bit in enumerate(bits):
        if bit:
            out[i // 8] |= 1 << (i % 8)
    return bytes(out)


def _lab_code(exc):
    """Codice d'eccezione Modbus di un LabError; None = silenzio."""
    return MODBUS_EXCEPTION.get(exc.kind, 4)


class ModbusTcpAdapter:
    def __init__(self, bench, host="127.0.0.1", port=5020):
        self.bench, self.host, self.port = bench, host, int(port)
        self._loop = None
        self._thread = None
        self._server = None
        self._writers = set()
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- ciclo di vita
    def start(self, timeout=5.0):
        with self._lock:
            if self._thread is not None:
                return
            ready = threading.Event()
            box = {}

            def run():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop

                async def main():
                    try:
                        self._server = await asyncio.start_server(self._client, self.host, self.port)
                        self.port = self._server.sockets[0].getsockname()[1]
                    except OSError as exc:
                        box["error"] = self._bind_error(exc)
                        return
                    except Exception as exc:     # noqa: BLE001
                        box["error"] = ModbusStartError(f"server Modbus TCP non avviato: {type(exc).__name__}: {exc}")
                        return
                    finally:
                        ready.set()
                    async with self._server:
                        try:
                            await self._server.serve_forever()
                        except asyncio.CancelledError:
                            pass

                try:
                    loop.run_until_complete(main())
                finally:
                    try:
                        loop.run_until_complete(loop.shutdown_asyncgens())
                    except Exception:            # noqa: BLE001
                        pass
                    loop.close()

            self._thread = threading.Thread(target=run, name="omni-lab-modbus", daemon=True)
            self._thread.start()
            if not ready.wait(timeout):
                self._abandon()
                raise ModbusStartError("timeout in attesa dell'avvio del server Modbus TCP", "timeout")
            if "error" in box:
                self._thread.join(timeout=3)
                self._thread = self._loop = self._server = None
                raise box["error"]

    def _bind_error(self, exc):
        where = f"{self.host}:{self.port}"
        if isinstance(exc, PermissionError) or exc.errno == errno.EACCES:
            return ModbusStartError(f"porta TCP {self.port}: permesso negato. Sotto la 1024 serve root: usa una porta piu' alta",
                                    "permission")
        if exc.errno == errno.EADDRINUSE:
            return ModbusStartError(f"la porta TCP {self.port} su {self.host} e' gia' usata da un altro programma", "busy")
        return ModbusStartError(f"porta TCP {self.port} su {self.host} non utilizzabile ({where}): {exc.strerror or exc}")

    def _abandon(self):
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(loop.stop)
        self._thread = self._loop = self._server = None

    def stop(self):
        with self._lock:
            thread, loop = self._thread, self._loop
            if thread is None:
                return
            if loop is not None and not loop.is_closed():
                async def shutdown():
                    if self._server is not None:
                        self._server.close()
                    for writer in list(self._writers):
                        writer.close()
                    for task in asyncio.all_tasks():
                        if task is not asyncio.current_task():
                            task.cancel()
                try:
                    asyncio.run_coroutine_threadsafe(shutdown(), loop).result(timeout=5)
                except Exception:                # noqa: BLE001
                    pass
            thread.join(timeout=5)
            self._thread = self._loop = self._server = None
            self._writers.clear()

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    # ---------------------------------------------------------------- connessioni
    async def _client(self, reader, writer):
        if len(self._writers) >= MAX_CLIENTS:
            writer.close()
            return
        self._writers.add(writer)
        try:
            while True:
                head = await reader.readexactly(7)
                tid, pid, length, unit = struct.unpack(">HHHB", head)
                # protocollo diverso o lunghezza impossibile: non si puo' riallinearsi, si chiude questa connessione
                if pid != 0 or not 2 <= length <= 254:
                    break
                pdu = await asyncio.wait_for(reader.readexactly(length - 1), BODY_TIMEOUT_S)
                try:
                    reply = self._handle(unit, pdu)
                except _Silence:
                    continue
                except Exception:                # noqa: BLE001 - un errore nostro non butta giu' il server
                    log.exception("errore nel gestire FC%d dello slave %d", pdu[0], unit)
                    reply = _exception(unit, pdu[0], 4)
                body = reply[1:]
                writer.write(struct.pack(">HHHB", tid, 0, len(reply), unit) + body)
                await writer.drain()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, asyncio.CancelledError):
            pass
        except Exception:                        # noqa: BLE001
            log.exception("connessione chiusa per errore")
        finally:
            self._writers.discard(writer)
            writer.close()

    # ---------------------------------------------------------------- richieste
    def _handle(self, unit, pdu):
        """Ritorna unit + PDU di risposta; _Silence = niente risposta."""
        fc = pdu[0]
        if not self.bench.is_online(unit):
            raise _Silence
        if fc not in (1, 2, 3, 4, 5, 6, 15, 16):
            return _exception(unit, fc, 1)
        try:
            return self._execute(unit, fc, pdu)
        except LabError as exc:
            code = _lab_code(exc)
            if code is None:
                raise _Silence from None
            return _exception(unit, fc, code)

    def _execute(self, unit, fc, pdu):
        bad = _exception(unit, fc, 3)
        if fc in READ_TABLES:
            if len(pdu) != 5:
                return bad
            addr, count = struct.unpack(">HH", pdu[1:])
            if not 1 <= count <= (MAX_BITS if fc <= 2 else MAX_REGISTERS):
                return bad
            self._range(addr, count)
            values = self.bench.read(unit, READ_TABLES[fc], addr, count)
            if fc <= 2:
                data = _pack_bits(values)
            else:
                data = b"".join(struct.pack(">H", v & 0xFFFF) for v in values)
            return bytes([unit, fc, len(data)]) + data
        if fc in (5, 6):
            if len(pdu) != 5:
                return bad
            addr, raw = struct.unpack(">HH", pdu[1:])
            if fc == 5:
                if raw not in (0x0000, 0xFF00):
                    return bad
                self.bench.write(unit, "coil", addr, [1 if raw else 0])
            else:
                self.bench.write(unit, "holding", addr, [raw])
            return bytes([unit]) + pdu                       # eco della richiesta
        # FC15 / FC16
        if len(pdu) < 6:
            return bad
        addr, count, nbytes = struct.unpack(">HHB", pdu[1:6])
        data = pdu[6:]
        if fc == 15:
            if not 1 <= count <= MAX_WRITE_COILS or nbytes != (count + 7) // 8 or len(data) != nbytes:
                return bad
            values = [(data[i // 8] >> (i % 8)) & 1 for i in range(count)]
            table = "coil"
        else:
            if not 1 <= count <= MAX_WRITE_REGISTERS or nbytes != 2 * count or len(data) != nbytes:
                return bad
            values = list(struct.unpack(f">{count}H", data))
            table = "holding"
        self._range(addr, count)
        self.bench.write(unit, table, addr, values)
        return bytes([unit]) + pdu[:1] + struct.pack(">HH", addr, count)

    @staticmethod
    def _range(addr, count):
        if addr + count > 0x10000:
            raise LabError("illegal_address", "oltre l'ultimo indirizzo")
