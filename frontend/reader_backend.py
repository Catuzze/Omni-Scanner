"""Lettura e scrittura dei registri Modbus. Stato e connessione condivisi con Backend."""
import csv
import json
import time
from datetime import datetime

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from core import decoding as dec
from core.i18n import N_, plural, tr
from core.modbus import ModbusError
from .modbus_common import TABLE_NAMES, fc_tag, registers_hex


class ReaderMixin:
    readerChanged = Signal()
    readerSpecChanged = Signal()
    interpretationChanged = Signal()
    writeFinished = Signal(bool, str)
    readerOriginChanged = Signal()
    directWriteChanged = Signal()
    directWriteFinished = Signal(bool, str)

    # =================================================================
    # lettura registri
    # =================================================================
    @Property(QObject, constant=True)
    def registers(self):
        return self._registers

    @Property(bool, notify=readerChanged)
    def readerPaused(self):
        return self._reader_paused

    @Slot()
    def pauseReader(self):
        if self._reader_running:
            self._reader_paused = True
            self._reader_pause_told = False
            self.stopReader()

    @Property("QVariantList", notify=readerSpecChanged)
    def readerColumns(self):
        return self._reader_columns

    @Property(float, notify=readerSpecChanged)
    def readerPaneWidth(self):
        try:
            return max(240, min(700, float(self._settings.value("reader/paneWidth", 300))))
        except (ValueError, TypeError):
            return 300

    @Slot(float)
    def setReaderPaneWidth(self, width):
        self._settings.setValue("reader/paneWidth", max(240, min(700, width)))
        self.readerSpecChanged.emit()

    @Slot(str, bool)
    def setReaderColumn(self, role, visible):
        if role not in ("mapLabel", "decimal", "hex", "binary", "int16", "uint16", "interpreted"):
            return
        self._reader_columns = [r for r in self._reader_columns if r != role]
        if visible:
            self._reader_columns.append(role)
        self._settings.setValue("reader/columns", json.dumps(self._reader_columns))
        self.readerSpecChanged.emit()

    @Property("QVariantList", notify=readerSpecChanged)
    def readerRecent(self):
        return self._reader_recent

    @Slot(int)
    def restoreReaderRecent(self, index):
        if not 0 <= index < len(self._reader_recent):
            return
        recent = dict(self._reader_recent[index])
        self.stopReader()
        self._reader_generation += 1
        self._reader_paused = False
        # Impostare prima tabella/notazione: questi campi convertono l'indirizzo.
        for key in ("regtype", "addrStyle", "slave", "address", "count", "kind", "order", "interval"):
            self.setReaderField(key, recent[key])
        self.readerChanged.emit()

    def _reader_map_label(self, offset):
        if not self._last_spec or self._last_spec["regtype"] in dec.BIT_TYPES:
            return ""
        for entry in self._decode_map:
            if entry["address"] <= offset < entry["address"] + dec.MAP_TYPE_REGS[entry["type"]]:
                return " · ".join(filter(None, (dec.map_display_label(entry["label"]), entry["unit"])))
        return ""

    @Property("QVariantMap", notify=readerSpecChanged)
    def readerFields(self):
        return self._reader_fields

    @Property(str, notify=readerSpecChanged)
    def readerError(self):
        return self._reader_error

    @Property(str, notify=readerSpecChanged)
    def addressHint(self):
        spec = self._reader_spec_or_none()
        if not spec:
            return ""
        first, last = spec["address"], spec["address"] + spec["count"] - 1
        plc = lambda o: dec.format_address(o, spec["regtype"], dec.ADDR_STYLE_PLC)  # noqa: E731
        span = lambda a, b: str(a) if a == b else f"{a}–{b}"  # noqa: E731
        return (tr("Offset di protocollo {0}   ·   1-based {1}   ·   PLC {2}   ·   {3} {4}").format(span(first, last), span(first + 1, last + 1), span(plc(first), plc(last)), spec['count'], 'bit' if spec['regtype'] in dec.BIT_TYPES else tr('registri')))

    @Property(bool, notify=readerChanged)
    def readerRunning(self):
        return self._reader_running

    @Property(str, notify=readerChanged)
    def shownRegtype(self):
        """Tabella dei dati mostrati (può differire dal campo mentre lo si modifica)."""
        return self._last_spec["regtype"] if self._last_spec else self._reader_fields["regtype"]

    @Property(int, notify=readerChanged)
    def shownSlave(self):
        return self._last_spec["slave"] if self._last_spec else -1

    @Property(str, notify=readerChanged)
    def lastReadAt(self):
        return self._last_read_at

    @Property(str, notify=readerChanged)
    def readerFailure(self):
        """Perche' l'ultima lettura dello slave nel campo non e' riuscita ("" se e' riuscita):
        con la tabella vuota lo dice al posto di "Nessuna lettura", con i valori di prima
        la pastiglia in alto diventa rossa."""
        return self._reader_failure

    @Property(float, notify=readerChanged)
    def lastReadMs(self):
        return self._last_read_ms

    @Property(str, notify=interpretationChanged)
    def interpretedValue(self):
        return self._interp_value

    @Property(str, notify=interpretationChanged)
    def interpretedInfo(self):
        return self._interp_info

    @Property("QVariantList", notify=interpretationChanged)
    def orderPreview(self):
        return self._order_preview

    @Property("QVariantList", notify=interpretationChanged)
    def byteWords(self):
        """Registri originali, prima del riordino per la decodifica."""
        if not self._order_preview:
            return []
        start = self._selected_row if 0 <= self._selected_row < len(self._last_values) else 0
        count = dec.registers_needed(self._reader_fields["kind"])
        prefix = "HR " if self._last_spec["regtype"] == "Holding Registers" else "IR "
        if self._reader_fields["addrStyle"] == dec.ADDR_STYLE_PLC:
            prefix = ""
        rows = (self._registers.get(i) for i in range(start, start + count))
        return [{"address": prefix + row["address"], "hex": row["hex"][2:]} for row in rows]

    @Property(str, notify=interpretationChanged)
    def selectedInfo(self):
        return self._selected_info

    @Property(int, notify=interpretationChanged)
    def selectedRow(self):
        return self._selected_row

    @Property("QVariantList", constant=True)
    def registerTypes(self):
        return dec.REGISTER_TYPES

    @Property("QVariantList", constant=True)
    def interpretOptions(self):
        return dec.INTERPRET_OPTIONS

    @Property("QVariantList", constant=True)
    def byteOrders(self):
        return dec.BYTE_ORDERS

    @Property("QVariantList", constant=True)
    def addressStyles(self):
        return dec.ADDR_STYLES

    @Slot(str, str)
    def setReaderField(self, key, value):
        if key not in self._reader_fields:
            return
        if self._reader_fields.get(key) == value:
            return
        if key in ("addrStyle", "regtype"):
            # stesso offset, nuova notazione o nuova tabella: in PLC il prefisso
            # cambia (40001 -> 00001), quindi il campo indirizzo deve seguire
            f = self._reader_fields
            new_style = value if key == "addrStyle" else f["addrStyle"]
            new_type = value if key == "regtype" else f["regtype"]
            try:
                offset = dec.parse_address(f["address"], f["regtype"], f["addrStyle"])
                f["address"] = dec.format_address(offset, new_type, new_style)
                self._settings.setValue("reader/address", f["address"])
            except ValueError:
                pass
            # anche il campo indirizzo della mappa segue la notazione della tabella
            try:
                offset = dec.parse_address(self._decode_fields["address"], f["regtype"], f["addrStyle"])
                self._decode_fields["address"] = dec.format_address(offset, new_type, new_style)
                self.decodeChanged.emit()
            except ValueError:
                pass
        self._reader_fields[key] = value
        self._settings.setValue(f"reader/{key}", value)
        spec = self._reader_spec_or_none()
        if spec is not None:
            self._reader_spec = spec
        self.readerSpecChanged.emit()
        if key == "slave":
            self._slave_changed()
        if key in ("kind", "order", "addrStyle"):
            self._render_registers()

    def _field_slave(self):
        """Lo slave scritto nel campo, None se non e' un numero da 0 a 255."""
        try:
            slave = int(str(self._reader_fields["slave"]).strip())
        except ValueError:
            return None
        return slave if 0 <= slave <= 255 else None

    def _slave_changed(self):
        """7.5: cambiando slave la tabella si svuota. Prima restavano i valori dello
        slave di prima e, se il nuovo non rispondeva, sembrava di leggerlo."""
        if self._reader_failure:
            self._reader_failure = ""
            self.readerChanged.emit()
        if self._last_spec is None or self._last_spec["slave"] == self._field_slave():
            return
        old = self._last_spec["slave"]
        self._last_spec, self._last_values = None, []
        self._last_read_at, self._last_read_ms = "", 0.0
        self._selected_row = -1
        self._registers.replace([])
        self._update_interpretation()
        self._render_decode_map()
        self.readerChanged.emit()
        self.log(tr("Lettura registri: slave cambiato, tabella svuotata (i valori erano dello slave {0})").format(old))

    def _reader_failed_now(self, spec, message, generation=None, request=None):
        """Una lettura non riuscita: conta solo se e' dello slave nel campo e del blocco di adesso."""
        self._sync_link()
        if generation is not None and generation != self._reader_generation:
            return
        if request is not None and request != self._reader_request:
            return
        if self._reader_spec_superseded(spec, generation, request):
            return          # il ciclo aveva in volo il blocco di prima (Pag Giu' durante la continua)
        if not self._reader_paused and spec["slave"] == self._field_slave() and message != self._reader_failure:
            self._reader_failure = message
            self.readerChanged.emit()

    def _parse_reader_spec(self):
        f = self._reader_fields
        regtype = f["regtype"] if f["regtype"] in dec.REGISTER_TYPES else "Holding Registers"
        try:
            slave = int(str(f["slave"]).strip())
        except ValueError:
            raise ValueError(tr("Slave non valido")) from None
        if not 0 <= slave <= 255:
            raise ValueError(tr("Slave: valori ammessi 0–255"))
        address = dec.parse_address(f["address"], regtype, f["addrStyle"])
        try:
            count = int(str(f["count"]).strip())
        except ValueError:
            raise ValueError(tr("Quantità non valida")) from None
        limit = dec.read_limit(regtype)
        if not 1 <= count <= limit:
            raise ValueError(tr("Quantità: 1–{0} per {1}").format(limit, regtype))
        if address + count > 65536:
            raise ValueError(tr("Il blocco supera l'indirizzo 65535"))
        try:
            interval = max(50, int(str(f["interval"]).strip()))
        except ValueError:
            interval = 500
        return {"slave": slave, "regtype": regtype, "address": address, "count": count, "interval": interval}

    def _reader_block(self):
        """(inizio, quantita') del blocco scritto nei campi, None se i campi non vanno."""
        try:
            spec = self._parse_reader_spec()
        except ValueError:
            return None
        return spec["address"], spec["count"]

    @Property(bool, notify=readerSpecChanged)
    def readerHasPrevBlock(self):
        block = self._reader_block()
        return block is not None and block[0] > 0

    @Property(bool, notify=readerSpecChanged)
    def readerHasNextBlock(self):
        block = self._reader_block()
        return block is not None and block[0] + block[1] < 65536

    @Slot(int)
    def stepReaderBlock(self, direction):
        """7.18.1: il blocco dopo (Pag Giu') o prima (Pag Su) della stessa quantita': da 0-9 a
        10-19. Ai bordi si ferma a 0 o all'ultimo blocco intero fino a 65535. Con la lettura continua
        il ciclo, svegliato, legge subito il blocco nuovo; se no si legge subito (se connesso).
        In pausa cambia solo l'indirizzo: la pausa resta, a video i valori acquisiti, e Riprendi
        legge il blocco nuovo (prima readOnce toglieva la pausa senza dirlo)."""
        if direction == 0:
            return
        try:
            spec = self._parse_reader_spec()
        except ValueError as exc:
            self._reader_error = str(exc)
            self.readerSpecChanged.emit()
            return
        address, count = spec["address"], spec["count"]
        start = min(address + count, 65536 - count) if direction > 0 else max(0, address - count)
        if (start <= address) if direction > 0 else (start >= address):
            return
        self.setReaderField("address", dec.format_address(start, spec["regtype"], self._reader_fields["addrStyle"]))
        if self._reader_paused:
            if not self._reader_pause_told:
                self._reader_pause_told = True
                self.toast.emit(tr("In pausa: indirizzo spostato, premi Riprendi per leggerlo"), "warning")
        elif self._reader_running:
            self._reader_wake.set()
        elif self._state == "connected":
            self.readOnce()

    def _reader_spec_or_none(self):
        try:
            spec = self._parse_reader_spec()
            self._reader_error = ""
            return spec
        except ValueError as exc:
            self._reader_error = str(exc)
            return None

    def _req(self, spec, count=None, offset=0):
        """La richiesta come la vede l'utente: indirizzi nella notazione scelta
        a video (0-based, 1-based o PLC)."""
        address = spec["address"] + offset
        count = spec["count"] if count is None else count
        style = self._reader_fields.get("addrStyle", dec.ADDR_STYLE_RAW)
        name, _, unit = TABLE_NAMES.get(spec["regtype"], (spec["regtype"], 0, N_("indirizzi")))
        unit = tr(unit)
        first = dec.format_address(address, spec["regtype"], style)
        if count <= 1:
            return f"slave {spec['slave']}, {name} {first}"
        last = dec.format_address(address + count - 1, spec["regtype"], style)
        return tr("slave {0}, {1} da {2} a {3} ({4} {5})").format(spec['slave'], name, first, last, count, unit)

    def _tag(self, spec, count=None, offset=0, fc=None, data=""):
        """Parte tecnica in fondo: function code, offset di protocollo se a video
        c'e' un'altra notazione, registri scritti in esadecimale."""
        address = spec["address"] + offset
        count = spec["count"] if count is None else count
        extra = ""
        if self._reader_fields.get("addrStyle", dec.ADDR_STYLE_RAW) != dec.ADDR_STYLE_RAW:
            extra = f", offset {address}" + (f"-{address + count - 1}" if count > 1 else "")
        if data:
            extra += f": {data}"
        return fc_tag(spec["regtype"], fc, extra)

    def _read_block(self, spec):
        readers = {"Holding Registers": self.engine.read_holding, "Input Registers": self.engine.read_input,
                   "Coils": self.engine.read_coils, "Discrete Inputs": self.engine.read_discrete_inputs}
        return [int(v) for v in readers[spec["regtype"]](spec["slave"], spec["address"], spec["count"])]

    @Slot()
    def readOnce(self):
        if self._state != "connected":
            self.log(tr("Lettura non eseguita: nessuna connessione"), "warning")
            return
        spec = self._reader_spec_or_none()
        self.readerSpecChanged.emit()
        if spec is None:
            self.log(tr("Lettura non eseguita: {0}").format(self._reader_error), "error")
            return

        self._reader_paused = False
        self.readerChanged.emit()
        # vale solo l'ultima richiesta: con Pag Giu' rapidi la risposta di 10-19 arrivava dopo
        # quella di 20-29 e la tabella restava indietro. Tenendo premuto il tasto non si
        # accodano decine di letture: una in volo, l'ultima richiesta parte quando finisce
        self._reader_request += 1
        if self._reader_once_busy:
            self._reader_once_again = True
            return
        self._reader_once_busy = True
        request = self._reader_request
        generation = self._reader_generation
        session = self._session

        def work():
            t0 = time.perf_counter()
            try:
                values = self._read_block(spec)
                elapsed = (time.perf_counter() - t0) * 1000
                self._ui(self._reader_result, spec, values, elapsed, generation, request, session)
                self._ui(self.log, tr("Lettura riuscita: {0}, risposta in {1:.1f} ms{2}").format(self._req(spec), elapsed, self._tag(spec)))
            except ModbusError as exc:
                self._ui(self._reader_failed_now, spec, tr("Slave {0}: {1}").format(spec["slave"], exc.message), generation, request)
                self._ui(self.log, tr("Lettura non riuscita: {0}: {1}{2}").format(self._req(spec), exc.message, self._tag(spec)), "error")
            except Exception as exc:
                self._ui(self._reader_failed_now, spec, tr("Slave {0}: errore interno ({1})").format(spec["slave"], type(exc).__name__), generation, request)
                self._ui(self.log, tr("Lettura non riuscita: {0}: errore interno ({1}: {2})").format(self._req(spec), type(exc).__name__, exc), "error")
            finally:
                self._ui(self._reader_once_done)

        self._thread(work)

    def _reader_once_done(self):
        """Finita una lettura singola: se intanto ne e' stata chiesta un'altra, parte ora con i
        campi di adesso (non con quelli di quando e' stata chiesta)."""
        self._reader_once_busy = False
        again, self._reader_once_again = self._reader_once_again, False
        if again and self._state == "connected" and not self._reader_running:
            self.readOnce()

    @Slot()
    def toggleReader(self):
        if self._reader_running:
            self.stopReader()
        else:
            self.startReader()

    @Slot()
    def startReader(self):
        if self._reader_running:
            return
        if self._state != "connected":
            self.log(tr("Lettura continua non avviata: nessuna connessione"), "warning")
            return
        spec = self._reader_spec_or_none()
        self.readerSpecChanged.emit()
        if spec is None:
            self.log(tr("Lettura continua non avviata: {0}").format(self._reader_error), "error")
            return
        self._reader_spec = spec
        self._reader_paused = False
        self._reader_cycles = 0
        self._reader_failed = 0
        self._reader_running = True
        self._reader_error_sig = None
        self._reader_generation += 1
        generation = self._reader_generation
        self.readerChanged.emit()
        self.log(tr("Lettura continua avviata: {0}, ogni {1} ms{2}").format(self._req(spec), spec['interval'], self._tag(spec)))
        self._thread(self._reader_loop, generation, self._session)

    @Slot()
    def stopReader(self):
        if not self._reader_running:
            return
        self._reader_running = False
        self._reader_generation += 1
        self.readerChanged.emit()
        cycles, failed = getattr(self, "_reader_cycles", 0), getattr(self, "_reader_failed", 0)
        self.log(tr("Lettura continua fermata: {0}, {1}").format(plural(cycles, 'lettura', 'letture'), plural(failed, 'non riuscita', 'non riuscite')))

    def _reader_loop(self, generation, session=None):
        def current():
            return self._reader_running and generation == self._reader_generation

        failures = 0
        while current():
            self._reader_wake.clear()       # prima di prendere il blocco: un Pag Giu' dopo sveglia l'attesa
            spec = self._reader_spec
            t0 = time.perf_counter()
            self._reader_cycles = getattr(self, "_reader_cycles", 0) + 1
            try:
                values = self._read_block(spec)
                if failures:
                    self._ui(self.log, tr("Lettura continua: {0} risponde di nuovo (dopo {1})").format(self._req(spec), plural(failures, 'lettura non riuscita', 'letture non riuscite')),
                             "success")
                failures = 0
                self._reader_error_sig = None
                self._ui(self._reader_result, spec, values, (time.perf_counter() - t0) * 1000, generation, None, session)
            except ModbusError as exc:
                failures += 1
                self._reader_failed = getattr(self, "_reader_failed", 0) + 1
                self._ui(self._reader_failed_now, spec, tr("Slave {0}: {1}").format(spec["slave"], exc.message), generation)
                self._log_reader_error_once(tr("Lettura continua non riuscita: {0}: {1}{2}").format(self._req(spec), exc.message, self._tag(spec)))
                if current() and exc.category == "connection" and self._on_connection_lost(failures):
                    if self._try_reconnect(failures, tr("la lettura continua"), current):
                        failures = 0
                        self._reader_error_sig = None
            except Exception as exc:
                failures += 1
                self._reader_failed = getattr(self, "_reader_failed", 0) + 1
                self._ui(self._reader_failed_now, spec, tr("Slave {0}: errore interno ({1})").format(spec["slave"], type(exc).__name__), generation)
                self._log_reader_error_once(tr("Lettura continua non riuscita: {0}: errore interno ({1}: {2})").format(self._req(spec), type(exc).__name__, exc))
            # attesa a passi brevi (Ferma risponde subito); Pag Giu' la interrompe
            remaining = spec["interval"] / 1000
            while remaining > 0 and current():
                if self._reader_wake.wait(min(0.05, remaining)):
                    break
                remaining -= 0.05

    def _log_reader_error_once(self, message):
        if message != self._reader_error_sig:
            self._reader_error_sig = message
            self._ui(self.log, message, "error")

    def _reader_spec_superseded(self, spec, generation, request):
        """Un esito del ciclo della lettura continua per un blocco che nei campi non c'e' piu'."""
        return (request is None and generation is not None and self._reader_running
                and bool(self._reader_spec)
                and any(spec[k] != self._reader_spec[k] for k in ("slave", "regtype", "address", "count")))

    def _reader_result(self, spec, values, elapsed_ms, generation=None, request=None, session=None):
        if generation is not None and generation != self._reader_generation:
            return
        if session is not None and session != self._session:
            return          # 7.18.2: risposta di una connessione che non c'e' piu' (BS-01)
        self._sync_link()
        self._note_answer(spec["slave"], elapsed_ms)
        if request is not None and request != self._reader_request:
            return          # una lettura singola chiesta prima di un'altra: vale l'ultima
        if self._reader_spec_superseded(spec, generation, request):
            return          # il ciclo aveva in volo il blocco di prima (Pag Giu' durante la continua)
        if self._reader_paused or spec["slave"] != self._field_slave():
            return          # una lettura partita prima di cambiare slave: non e' piu' quella in tabella
        self._reader_failure = ""
        self._last_values = values
        self._last_spec = spec
        self._last_origin = {"session": self._session if session is None else session,
                             "endpoint": self._endpoint, "demo": self._demo}
        self._last_read_at = datetime.now().strftime("%H:%M:%S")
        self._last_read_ms = round(elapsed_ms, 1)
        if self._reader_spec_or_none() == spec:
            recent = dict(self._reader_fields)
            recents = [recent] + [r for r in self._reader_recent if r != recent][:7]
            if recents != self._reader_recent:
                self._reader_recent = recents
                self._settings.setValue("reader/recent", json.dumps(self._reader_recent))
                self.readerSpecChanged.emit()
        self.readerChanged.emit()
        self._render_registers()

    def _render_registers(self):
        spec, values = self._last_spec, self._last_values
        if spec is None:
            return
        f = self._reader_fields
        is_bit = spec["regtype"] in dec.BIT_TYPES
        kind = "Raw" if is_bit else f["kind"]
        order = f["order"]
        # 7.18.1: a video 231.21, il valore pieno (231.205597) per Copia e CSV
        try:
            full, groups = dec.interpreted_column(values, kind, order)
            cells, _ = dec.interpreted_column(values, kind, order, text=dec.value_text)
        except Exception as exc:
            cells, groups = [tr("errore: {0}").format(exc)] * len(values), list(range(len(values)))
            full = cells
        rows = []
        for i, v in enumerate(values):
            offset = spec["address"] + i
            rows.append({
                "offset": offset,
                "address": dec.format_address(offset, spec["regtype"], f["addrStyle"]),
                "decimal": str(v),
                "hex": "ON" if is_bit and v else "OFF" if is_bit else f"0x{v:04X}",
                "binary": "" if is_bit else f"{v >> 8:08b} {v & 0xFF:08b}",
                "int16": "" if is_bit else str(v - 65536 if v > 32767 else v),
                "uint16": "" if is_bit else str(v),
                "interpreted": cells[i] if i < len(cells) else "",
                "interpretedFull": full[i] if i < len(full) else "",
                "group": groups[i] if i < len(groups) else i,
                "isBit": is_bit,
                "mapLabel": self._reader_map_label(offset),
            })
        self._registers.replace(rows)
        self._update_interpretation()
        self._render_decode_map()

    def _update_interpretation(self):
        spec, values = self._last_spec, self._last_values
        f = self._reader_fields
        kind, order = f["kind"], f["order"]
        self._interp_value, self._interp_info, self._order_preview, self._selected_info = "—", "", [], ""
        if spec is None or not values:
            self._interp_info = tr("Nessuna lettura.")
        elif spec["regtype"] in dec.BIT_TYPES:
            on = sum(1 for v in values if v)
            self._interp_value = f"{on} / {len(values)}"
            self._interp_info = tr("bit a 1 nel blocco letto")
        elif kind == "Raw":
            v = values[0]
            self._interp_value = str(v - 65536 if v > 32767 else v)
            self._interp_info = tr("Primo registro come INT16. Per combinare più registri: tipo a 32 o 64 bit.")
        else:
            start = self._selected_row if 0 <= self._selected_row < len(values) else 0
            n = dec.registers_needed(kind)
            try:
                if kind == "ASCII":
                    self._interp_value = dec.decode("ASCII", values)
                    self._interp_info = tr("{0} registri come testo ASCII").format(len(values))
                elif len(values) - start < n:
                    self._interp_info = tr("{0}: servono {1} registri da questa riga.").format(kind, n)
                else:
                    # il valore pieno, esatto per il tipo: riscritto da Scrivi da' gli stessi registri
                    self._interp_value = dec.exact_text(dec.decode(kind, values[start:start + n], order), kind)
                    addr = dec.format_address(spec["address"] + start, spec["regtype"], f["addrStyle"])
                    self._interp_info = tr("{0} · {1} · da indirizzo {2}").format(kind, order, addr)
                    # I codici a quattro lettere indicano anche gli ordini a 64 bit.
                    sequences = {"ABCD": "ABCDEFGH", "CDAB": "GHEFCDAB",
                                 "BADC": "BADCFEHG", "DCBA": "HGFEDCBA"} if n == 4 else {}
                    self._order_preview = [dict(p, active=p["order"] == order,
                                                sequence=sequences.get(p["order"], p["order"]))
                                           for p in dec.order_preview(values, start, kind)]
            except Exception as exc:
                self._interp_info = tr("Decodifica non riuscita: {0}").format(exc)
        self.interpretationChanged.emit()

    @Slot(int)
    def selectRow(self, row):
        self._selected_row = row
        self._update_interpretation()

    @Property(bool, notify=directWriteChanged)
    def directWriteBusy(self):
        return self._direct_write_busy

    @Slot(str, str, str, str)
    def writeRegisterDirect(self, slave_text, address_text, text, style):
        """FC06 da parametri espliciti, senza dipendere da una lettura ne' rileggere dopo."""
        if self._direct_write_busy:
            return  # un secondo clic non deve inviare di nuovo il comando
        if self._state != "connected":
            self.directWriteFinished.emit(False, tr("Non connesso"))
            return
        if self._reader_running or self._monitor_running:
            self.directWriteFinished.emit(False, tr("Ferma la lettura continua e il Monitor prima di scrivere senza letture"))
            return
        try:
            try:
                slave = int(str(slave_text).strip())
            except ValueError:
                raise ValueError(tr("Slave non valido")) from None
            if not 0 <= slave <= 255:
                raise ValueError(tr("Slave: valori ammessi 0–255"))
            if style not in dec.ADDR_STYLES:
                raise ValueError(tr("Notazione indirizzi non valida"))
            address = dec.parse_address(address_text, "Holding Registers", style)
            value = dec.encode_for_write("Raw", text, "ABCD", "Holding Registers")[0]
        except (ValueError, OverflowError) as exc:
            self.directWriteFinished.emit(False, str(exc))
            return
        shown_address = dec.format_address(address, "Holding Registers", style)
        req = f"slave {slave}, holding register {shown_address}"
        extra = f", offset {address}" if style != dec.ADDR_STYLE_RAW else ""
        tag = fc_tag(fc=6, extra=extra + f": 0x{value:04X}")
        shown = str(text).strip()
        engine, session, endpoint = self.engine, self._session, self._endpoint
        self._direct_write_busy = True
        self.directWriteChanged.emit()

        def work():
            t0 = time.perf_counter()
            try:
                with self._link_io:
                    # RI-01: la connessione e' ancora quella su cui si e' confermato?
                    if self._send_refusal(session, engine):
                        raise ModbusError("connection", tr("Connessione cambiata prima dell'invio: scrittura per {0} non inviata").format(endpoint))
                    engine.write_register(slave, address, value)
                elapsed = (time.perf_counter() - t0) * 1000
                self._ui(self._direct_write_done, True,
                         tr("Scrittura riuscita: {0} = {1}, in {2:.1f} ms{3}").format(req, shown, elapsed, tag),
                         tr("Scritto {0}").format(shown))
            except ModbusError as exc:
                self._ui(self._direct_write_done, False,
                         tr("Scrittura non riuscita: {0} = {1}: {2}{3}").format(req, shown, exc.message, tag), exc.message)
            except Exception as exc:
                detail = f"{type(exc).__name__}: {exc}"
                self._ui(self._direct_write_done, False,
                         tr("Scrittura non riuscita: {0} = {1}: errore interno ({2})").format(req, shown, detail), detail)

        self._thread(work)

    def _direct_write_done(self, ok, log_message, message):
        self._sync_link()
        self._direct_write_busy = False
        self.directWriteChanged.emit()
        self.log(log_message, "success" if ok else "error")
        self.directWriteFinished.emit(ok, message)

    # ---------------------------------------------------------- provenienza (7.18.2)
    # BS-01 e BS-09 del controllo della 7.18.1: la tabella tiene i valori dell'ultima lettura
    # anche cambiando campi o connessione (servono per confronto), ma deve dire da dove vengono,
    # e una scrittura nata da una riga va solo sul dispositivo da cui la riga e' stata letta.
    # Regola: la riga e' "viva" se e' stata letta nella connessione aperta adesso (la
    # riconnessione automatica resta la stessa connessione). Una connessione nuova, anche allo
    # stesso IP e porta (dietro puo' esserci un altro dispositivo), chiede prima una lettura.
    def _snapshot_state(self):
        if self._last_spec is None:
            return ""
        if self._state != "connected":
            return "offline"
        if self._last_origin.get("session") != self._session:
            return "session"
        try:
            fields = self._parse_reader_spec()
        except ValueError:
            fields = None
        if fields and any(fields[k] != self._last_spec[k] for k in ("slave", "regtype", "address", "count")):
            return "params"
        return "live"

    @Property(str, notify=readerOriginChanged)
    def readerSnapshotState(self):
        """'' senza dati; live = letti nella connessione di adesso con i campi di adesso;
        params = stessa connessione, ma i campi descrivono un'altra lettura; session = letti in
        una connessione precedente; offline = nessuna connessione aperta."""
        return self._snapshot_state()

    @Property(str, notify=readerOriginChanged)
    def readerOrigin(self):
        """Da dove vengono i valori a video: dispositivo, slave, tabella, blocco e ora."""
        if self._last_spec is None:
            return ""
        endpoint = self._last_origin.get("endpoint") or "—"
        return f"{endpoint} · {self._req(self._last_spec)} · {self._last_read_at}"

    @Property(str, notify=readerOriginChanged)
    def readerSnapshotNote(self):
        """Perche' i valori a video non sono quelli che la prossima lettura chiedera'."""
        state = self._snapshot_state()
        if state == "offline":
            return tr("Non connesso: sono i valori dell'ultima lettura")
        if state == "session":
            return tr("Letti da {0} in una connessione precedente: premi Leggi per leggere il dispositivo di adesso").format(
                self._last_origin.get("endpoint") or "—")
        if state == "params":
            try:
                fields = self._parse_reader_spec()
            except ValueError:
                return ""
            if self._reader_paused:
                return tr("In pausa: Riprendi legge {0}").format(self._req(fields))
            return tr("Campi cambiati: premi Leggi per leggere {0}").format(self._req(fields))
        return ""

    @Slot(int, result="QVariantMap")
    def writeTarget(self, row):
        """Il destinatario di una scrittura dalla riga `row` della tabella, fissato quando si
        apre il dialogo: connessione, slave, tabella e offset. `ok` falso con il motivo se la
        riga non si puo' scrivere (letta in un'altra connessione, non connesso...)."""
        spec = self._last_spec
        if spec is None or not 0 <= row < len(self._last_values):
            return {"ok": False, "reason": tr("Nessuna riga selezionata")}
        target = {"session": self._last_origin.get("session", -1), "endpoint": self._last_origin.get("endpoint", ""),
                  "slave": spec["slave"], "regtype": spec["regtype"], "offset": spec["address"] + row,
                  "at": self._last_read_at, "ok": True, "reason": ""}
        reason = self._write_refusal(target)
        if reason:
            target.update(ok=False, reason=reason)
        return target

    @Slot("QVariantMap", result=str)
    def writeRefusal(self, target):
        """Per il dialogo di scrittura: perche' non si puo' scrivere adesso ("" se si puo')."""
        return self._write_refusal(dict(target or {}))

    def _write_refusal(self, target):
        """Perche' la scrittura verso `target` non si fa ("" se si puo')."""
        spec = self._last_spec
        if self._reader_paused:
            return tr("Riprendi la lettura prima di scrivere")
        if self._state != "connected":
            return tr("Non connesso")
        if spec is None:
            return tr("Nessuna riga selezionata")
        if target.get("session") != self._session or self._last_origin.get("session") != self._session:
            return tr("I valori di questa riga sono stati letti da {0} in una connessione precedente: premi Leggi, poi riapri la scrittura").format(
                target.get("endpoint") or "—")
        offset = int(target.get("offset", -1))
        if (target.get("slave") != spec["slave"] or target.get("regtype") != spec["regtype"]
                or not spec["address"] <= offset < spec["address"] + len(self._last_values)):
            return tr("La tabella mostra ora un'altra lettura: riapri la scrittura dalla riga")
        if spec["regtype"] not in dec.WRITABLE_TYPES:
            return tr("{0} sono di sola lettura").format(spec['regtype'])
        return ""

    @Slot(int, str, str)
    def writeValue(self, row, text, kind):
        self.writeValueTo(self.writeTarget(row), text, kind)

    @Slot("QVariantMap", str, str)
    def writeValueTo(self, target, text, kind):
        """Scrive sul destinatario fissato all'apertura del dialogo (writeTarget): se intanto
        sono cambiate connessione o lettura in tabella non scrive (BS-01)."""
        target = dict(target or {})
        reason = self._write_refusal(target)
        if reason:
            if target.get("session") is not None and reason not in (tr("Non connesso"), tr("Riprendi la lettura prima di scrivere")):
                self.log(tr("Scrittura non eseguita: {0}").format(reason), "warning")
            self.writeFinished.emit(False, reason)
            return
        spec = self._last_spec
        row = int(target["offset"]) - spec["address"]
        try:
            values = dec.encode_for_write(kind, text, self._reader_fields["order"], spec["regtype"])
        except (ValueError, OverflowError, Exception) as exc:
            self.writeFinished.emit(False, str(exc))
            return
        slave, address = spec["slave"], spec["address"] + row
        coil = spec["regtype"] == "Coils"
        fc = 5 if coil else 6 if len(values) == 1 else 16
        span_count = 1 if coil else len(values)
        req = self._req(spec, count=span_count, offset=row)
        if coil:
            shown = "ON" if values[0] else "OFF"
        elif kind in ("Raw", "ASCII"):
            shown = str(text).strip() if kind == "Raw" else f'"{str(text).strip()}" (ASCII)'
        else:
            shown = f"{str(text).strip()} ({kind}, ordine {self._reader_fields['order']})"
        tag = self._tag(spec, count=span_count, offset=row, fc=fc, data="" if coil else registers_hex(values))
        # RI-01: la connessione su cui si e' confermato. Non basta il motore (`_real_engine` e'
        # lo stesso oggetto per tutte le connessioni reali): conta la sessione, ricontrollata
        # nel lavoro tenendo `_link_io` fino alla fine dell'invio
        engine, session, endpoint = self.engine, int(target["session"]), target.get("endpoint") or self._endpoint

        def work():
            t0 = time.perf_counter()
            try:
                with self._link_io:
                    if self._send_refusal(session, engine):
                        self._ui(self._write_not_sent, endpoint, req, shown)
                        return
                    if coil:
                        engine.write_coil(slave, address, bool(values[0]))
                    elif len(values) == 1:
                        engine.write_register(slave, address, values[0])
                    else:
                        engine.write_registers(slave, address, values)
                elapsed = (time.perf_counter() - t0) * 1000
                self._ui(self._write_done, True, tr("Scrittura riuscita: {0} = {1}, in {2:.1f} ms{3}").format(req, shown, elapsed, tag),
                         tr("Scritto {0}").format(shown), session, endpoint)
            except ModbusError as exc:
                self._ui(self._write_done, False, tr("Scrittura non riuscita: {0} = {1}: {2}{3}").format(req, shown, exc.message, tag),
                         exc.message, session, endpoint)
            except Exception as exc:
                detail = f"{type(exc).__name__}: {exc}"
                self._ui(self._write_done, False, tr("Scrittura non riuscita: {0} = {1}: errore interno ({2})").format(req, shown, detail),
                         detail, session, endpoint)

        self._thread(work)

    def _send_refusal(self, session, engine):
        """Nel lavoro di scrittura, tenendo `_link_io`: True se la connessione su cui si e'
        confermato non c'e' piu' (scollegati, o collegati di nuovo, anche allo stesso
        indirizzo). La riconnessione automatica resta la stessa connessione."""
        return self._state != "connected" or self._session != session or engine is not self.engine

    def _write_not_sent(self, endpoint, req, shown):
        reason = tr("Connessione cambiata prima dell'invio: scrittura per {0} non inviata").format(endpoint)
        self.log(tr("Scrittura non eseguita: {0} = {1}: connessione con {2} chiusa prima dell'invio").format(req, shown, endpoint),
                 "warning")
        self.writeFinished.emit(False, reason)

    def _write_done(self, ok, log_message, dialog_message, session=None, endpoint=""):
        self._sync_link()
        self.log(log_message, "success" if ok else "error")
        if session is not None and session != self._session:
            # inviata su A, conclusa dopo il cambio di connessione: l'esito e' di A, la tabella
            # (o il dispositivo nuovo) non si rilegge
            self.log(tr("La scrittura su {0} si è conclusa dopo il cambio di connessione: riguarda {0}, non il dispositivo di adesso").format(endpoint),
                     "warning")
            self.writeFinished.emit(ok, dialog_message)
            return
        self.writeFinished.emit(ok, dialog_message)
        if ok and not self._reader_running:
            self.readOnce()

    @Slot(int, result="QVariantList")
    def writeSnapshot(self, row):
        return list(self._last_values[row:]) if self._last_values and row >= 0 else []

    @Slot("QVariantList", str, str, str, result="QVariantMap")
    def writeComparison(self, snapshot, kind, text, order):
        from decimal import Decimal
        try:
            values = dec.encode_for_write(kind, text, order, "Holding Registers")
        except Exception as exc:
            return dict(error=str(exc), rows=[], before="—", after="—", delta="")
        rows = [dict(old=f"0x{snapshot[i]:04X}" if i < len(snapshot) else "—",
                     new=f"0x{v:04X}") for i, v in enumerate(values)]

        def display(words):
            if len(words) < len(values):
                return "—"
            if kind == "Raw":
                return str(words[0] - 65536 if words[0] >= 32768 and text.strip().startswith("-") else words[0])
            if kind == "ASCII":
                return dec.decode(kind, words[:len(values)], order)
            return dec.exact_text(dec.decode(kind, words[:len(values)], order), kind)

        before, after = display(snapshot), display(values)
        delta = ""
        if kind != "ASCII" and before != "—":
            a, b = Decimal(before), Decimal(after)
            if a.is_finite() and b.is_finite():
                delta = f"{b-a:+}"
        return dict(error="", rows=rows, before=before, after=after, delta=delta)

    @Slot(str, "QVariantList", result=str)
    def previewWrite(self, text, meta):
        """Anteprima dei registri che verrebbero scritti (per il dialogo)."""
        kind, regtype = meta[0], meta[1]
        try:
            values = dec.encode_for_write(kind, text, self._reader_fields["order"], regtype)
        except Exception as exc:
            return str(exc)
        if regtype == "Coils":
            return "Coil → " + ("ON" if values[0] else "OFF")
        return "  ".join(f"0x{v:04X}" for v in values)

    @Slot(bool, result=str)
    def tableAsText(self, header=True):
        cols = ("address", "decimal", "hex", "binary", "int16", "uint16", "interpretedFull")
        lines = ["\t".join((tr("Indirizzo"), tr("Decimale"), "Hex", tr("Binario"), "INT16", "UINT16",
                              tr("Interpretato")))] if header else []
        lines += ["\t".join(str(r.get(c, "")) for c in cols) for r in self._registers.items]
        return "\n".join(lines)

    @Slot(int, result=str)
    def rowAsText(self, row):
        r = self._registers.get(row)
        return "\t".join(str(r.get(c, "")) for c in ("address", "decimal", "hex", "binary", "int16", "uint16", "interpretedFull"))

    @Slot(QUrl)
    def exportCsv(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not self._registers.items:
            self.log(tr("CSV non salvato: nessuna lettura da esportare"), "warning")
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        spec = self._last_spec
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(["# slave", spec["slave"], "tipo", spec["regtype"],
                                 "interpretazione", self._reader_fields["kind"], "ordine", self._reader_fields["order"]])
                writer.writerow([tr("Indirizzo"), "Offset", tr("Decimale"), "Hex", tr("Binario"), "INT16", "UINT16",
                                 tr("Interpretato")])
                for r in self._registers.items:
                    writer.writerow([r["address"], r["offset"], r["decimal"], r["hex"], r["binary"],
                                     r["int16"], r["uint16"], r["interpretedFull"]])
            self.log(tr("CSV salvato: {0} righe ({1}) in {2}").format(len(self._registers.items), self._req(spec), path), "success")
        except OSError as exc:
            self.log(tr("CSV non salvato: {0} ({1})").format(path, exc), "error")

    @Slot(int)
    def openInReader(self, slave):
        self.setReaderField("slave", str(slave))

    @Slot(str, result=str)
    def monitorRowToReader(self, key):
        """7.18.2 (BS-06): "Apri in Lettura registri" da una riga del Monitor porta tutto il
        segnale (slave, tabella, indirizzo nella notazione della Lettura, quantita' dei registri,
        tipo e ordine), non solo lo slave. Non legge da solo e non cambia il Monitor; una lettura
        continua in corso si ferma (leggerebbe un altro blocco). Torna il testo per l'avviso."""
        with self._monitor_lock:
            conf = dict(self._monitor_conf.get(key) or {})
        if not conf:
            return ""
        running = self._reader_running
        self.stopReader()
        self._reader_generation += 1
        self._reader_paused = False
        regtype = conf["regtype"]
        width = self._monitor_width(regtype, conf["type"])
        kind = conf["type"] if conf["type"] in dec.INTERPRET_OPTIONS else "Raw"
        self.setReaderField("regtype", regtype)        # prima la tabella: converte l'indirizzo
        self.setReaderField("slave", str(conf["slave"]))
        self.setReaderField("address", dec.format_address(conf["address"], regtype, self._reader_fields["addrStyle"]))
        self.setReaderField("count", str(width))
        if regtype not in dec.BIT_TYPES:
            self.setReaderField("kind", kind)
            self.setReaderField("order", conf["order"] if width > 1 else self._reader_fields["order"])
        self.readerChanged.emit()
        name = conf.get("label") or ""
        what = self._req(self._reader_spec_or_none() or {"slave": conf["slave"], "regtype": regtype,
                                                         "address": conf["address"], "count": width})
        message = tr("In Lettura registri: {0}{1} ({2})").format(f"\"{name}\", " if name else "", what, conf["type"])
        notes = []
        if conf["scale"] != 1 or conf["offset"] != 0:
            notes.append(tr("scala e offset restano nel Monitor"))
        if running:
            notes.append(tr("lettura continua fermata"))
        notes.append(tr("premi Leggi"))
        return message + ": " + ", ".join(notes)
