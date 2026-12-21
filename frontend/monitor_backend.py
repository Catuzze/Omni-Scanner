"""Acquisizione, storico, configurazione e stato del Monitor Modbus."""
import csv
import json
import math
import os
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from core import decoding as dec
from core import monitor
from core.documenti import save_json
from core.edizione import CURRENT as EDITION, NAME
from core.i18n import plural, tr
from core.modbus import ModbusError, plan_read_spans
from .modbus_common import TABLE_NAMES, fc_tag, finite, registers_hex, request, span


# Indirizzi non richiesti che accettiamo di leggere pur di non aprire una
# seconda transazione Modbus (stesso valore della versione Tk).
MONITOR_MAX_GAP = 8
# Per coil e ingressi discreti un bit in piu' costa poco: si fondono fino a 32.
MONITOR_BIT_GAP = 32
# Timeout di fila dopo i quali uno slave passa offline, e ogni quanto si riprova.
MONITOR_OFFLINE_AFTER = 3
MONITOR_RETRY_S = 10
# Righe al massimo nell'elenco: 247 slave x 4 valori ci stanno.
MONITOR_MAX_ROWS = 1000
# Elenco del Monitor salvato in .json.
MONITOR_FORMAT = EDITION.file_format("monitor")
MONITOR_TABLE_SHORT = {"Holding Registers": "HR", "Input Registers": "IR",
                       "Coils": "Coil", "Discrete Inputs": "DI"}
# Campioni tenuti per riga: alimentano il grafico e l'esportazione CSV.
MONITOR_HISTORY = 600


class MonitorMixin:
    monitorChanged = Signal()
    monitorFieldsChanged = Signal()
    monitorSample = Signal(str, float, bool)
    monitorSlavesChanged = Signal()
    monitorAlertsChanged = Signal()
    monitorStaleChanged = Signal()
    monitorHistoryReset = Signal(str)

    def _monitor_signature(self):
        with self._monitor_lock:
            rows = [dict(self._monitor_conf[r["key"]]) for r in self._monitor_rows.items
                    if r["key"] in self._monitor_conf]
        return json.dumps({"rows": rows, "interval": self._monitor_fields["interval"],
                           "pause": self._monitor_fields["pause"],
                           "addrStyle": self._monitor_fields["addrStyle"]}, sort_keys=True)

    @Property(bool, notify=monitorChanged)
    def monitorDirty(self):
        return self._monitor_signature() != self._monitor_saved

    # =================================================================
    # monitor
    # =================================================================
    # Polling multislave. Ogni riga e' un valore di uno slave: una delle quattro
    # tabelle, un tipo (16/32/64 bit, float, bitfield, o il bit di un coil),
    # ordine dei byte, scala, offset, unita', soglie e un nome. Le righe di uno
    # stesso slave e tabella si leggono insieme (plan_read_spans), senza mai
    # spezzare un valore fra due letture. Una domanda per blocco a ogni ciclo:
    # uno slave che non risponde passa "offline" e viene riprovato ogni
    # MONITOR_RETRY_S secondi, cosi' gli altri tengono il loro ritmo.
    # =================================================================
    @Property(QObject, constant=True)
    def monitorRows(self):
        return self._monitor_rows

    @Property(QObject, constant=True)
    def monitorSlaves(self):
        """Una riga per slave: in linea, offline, errori, tempo di risposta."""
        return self._monitor_slaves

    @Property("QVariantMap", notify=monitorFieldsChanged)
    def monitorFields(self):
        return self._monitor_fields

    @Property(int, notify=monitorAlertsChanged)
    def monitorAlertCount(self):
        return len(self._monitor_alerts)

    def _set_monitor_alert(self, key, alarm):
        # Il conteggio cambia solo sulle transizioni, non si riscansionano 1.000 righe a campione.
        if (key in self._monitor_alerts) == alarm:
            return
        if alarm:
            self._monitor_alerts.add(key)
        else:
            self._monitor_alerts.discard(key)
        self.monitorAlertsChanged.emit()

    @Slot(int, result=int)
    def nextMonitorAlert(self, current):
        rows = sorted(self._monitor_index[k] for k in self._monitor_alerts if k in self._monitor_index)
        return next((row for row in rows if row > current), rows[0] if rows else -1)

    @Property(str, notify=monitorSlavesChanged)
    def monitorSlavesText(self):
        """Riepilogo sopra la striscia: '12 slave · 10 in linea · offline 4, 9'."""
        return self._monitor_slaves_text

    @Property(str, notify=monitorFieldsChanged)
    def monitorError(self):
        return self._monitor_error

    @Property(str, notify=monitorFieldsChanged)
    def monitorAddressHint(self):
        """Come la Lettura: lo stesso indirizzo nelle tre notazioni, con quanti
        registri occupa il tipo scelto."""
        f = self._monitor_fields
        regtype, style = f["regtype"], f["addrStyle"]
        try:
            offset = dec.parse_address(f["address"], regtype, style)
        except ValueError:
            return tr("Indirizzo in notazione {0}, come nella Lettura registri.").format(style)
        width = self._monitor_width(regtype, f["type"])
        last = offset + width - 1
        rng = lambda a, b: str(a) if a == b else f"{a}–{b}"  # noqa: E731
        plc = lambda o: dec.format_address(o, regtype, dec.ADDR_STYLE_PLC)  # noqa: E731
        what = "1 bit" if regtype in dec.BIT_TYPES else f"{f['type']} = {plural(width, 'registro', 'registri')}"
        return (tr("Offset di protocollo {0}   ·   1-based {1}   ·   PLC {2}   ·   {3}").format(rng(offset, last), rng(offset + 1, last + 1), rng(plc(offset), plc(last)), what))

    @Property(bool, notify=monitorChanged)
    def monitorRunning(self):
        return self._monitor_running

    @Property(int, notify=monitorChanged)
    def monitorTransactions(self):
        """Transazioni Modbus per ciclo: mostra il guadagno del raggruppamento."""
        return self._monitor_transactions

    @Property("QVariantList", constant=True)
    def monitorTypes(self):
        """Le tabelle (il nome e' rimasto quello della 6.x, quando erano due)."""
        return list(dec.REGISTER_TYPES)

    @Property("QVariantList", constant=True)
    def monitorSigns(self):
        """I tipi di valore di un registro, gli stessi della mappa di decodifica."""
        return list(dec.MAP_TYPES)

    @Property("QVariantList", constant=True)
    def decimalChoices(self):
        """7.18.1: le scelte di Decimali nel Monitor e nella mappa ("auto", "0"... "6")."""
        return list(dec.DECIMALS_CHOICES)

    @Slot(int, str)
    def setMonitorDecimals(self, row, value):
        """Decimali di una riga gia' nell'elenco (menu della riga). Il valore a video si riscrive
        subito dall'ultimo campione, senza aspettare la lettura dopo."""
        item = self._monitor_rows.get(row)
        key = item.get("key")
        if not key:
            return
        decimals = dec.parse_decimals(value)
        with self._monitor_lock:
            conf = self._monitor_conf.get(key)
            if conf is None or conf["type"] in ("BIT", "BITFIELD") or conf.get("decimals") == decimals:
                return
            conf = self._monitor_conf[key] = dict(conf, decimals=decimals)
            history = self._monitor_history.get(key)
            last = history[-1][2] if history else None
        update = {"decimals": "auto" if decimals is None else str(decimals)}
        if last is not None and item.get("state") in ("ok", "alarm"):
            update["valueText"] = dec.value_text(last, *dec.entry_digits(conf))
        self._monitor_rows.update(row, update)
        what = tr("decimali automatici") if decimals is None else plural(decimals, "decimale", "decimali")
        self.log(tr("Monitor: {0} ora con {1}").format(self._monitor_where(conf), what))
        self.monitorChanged.emit()

    @Slot(str, float, result=str)
    def monitorValueText(self, key, number):
        """Il campione sotto il mouse nel grafico, con i decimali della riga (7.18.1)."""
        with self._monitor_lock:
            conf = self._monitor_conf.get(key)
        return dec.value_text(number, *dec.entry_digits(conf)) if conf else dec.value_text(number)

    @Slot(str, str)
    def setMonitorField(self, key, value):
        if key == "sign":                     # nome della 6.x: era solo UINT16/INT16
            key = "type"
        f = self._monitor_fields
        if f.get(key) == value:
            return
        # cambiando tabella o notazione, l'indirizzo scritto resta lo stesso
        # registro (come nella Lettura): 40001 -> 0 -> 1
        if key in ("regtype", "addrStyle"):
            try:
                offset = dec.parse_address(f["address"], f["regtype"], f["addrStyle"])
                new_type = value if key == "regtype" else f["regtype"]
                new_style = value if key == "addrStyle" else f["addrStyle"]
                f["address"] = dec.format_address(offset, new_type, new_style)
                self._settings.setValue("monitor/address", f["address"])
            except ValueError:
                pass
        f[key] = value
        self._settings.setValue(f"monitor/{key}", value)
        self._monitor_error = ""
        if key == "addrStyle":
            self._render_monitor_addresses()
        if key == "pause":
            self._sync_monitor_pause()
        self.monitorFieldsChanged.emit()

    @staticmethod
    def _optional_float(text, label):
        """'' -> None (soglia disattivata); altrimenti numero."""
        text = str(text or "").strip().replace(",", ".")
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            raise ValueError(tr("{0}: valore numerico richiesto (vuoto = disattivata)").format(label)) from None
        if not math.isfinite(number):       # RI-02: "nan", "inf", "1e400"
            raise ValueError(tr("{0}: NaN e infinito non sono ammessi, scrivi un numero").format(label))
        return number

    @staticmethod
    def _monitor_width(regtype, kind):
        return 1 if regtype in dec.BIT_TYPES else dec.MAP_TYPE_REGS.get(kind, 1)

    def _parse_monitor_row(self):
        """I campi del modulo -> (elenco di slave, configurazione della riga)."""
        f = self._monitor_fields
        regtype = f["regtype"] if f["regtype"] in dec.REGISTER_TYPES else "Holding Registers"
        try:
            slaves = dec.parse_slaves(f["slave"])
        except ValueError as exc:
            raise ValueError(tr("Slave: {0}").format(exc)) from None
        style = f["addrStyle"] if f["addrStyle"] in dec.ADDR_STYLES else dec.ADDR_STYLE_RAW
        try:
            address = dec.parse_address(f["address"], regtype, style)
        except ValueError as exc:
            raise ValueError(tr("Indirizzo ({0}): {1}").format(style, exc)) from None
        bits = regtype in dec.BIT_TYPES
        kind = "BIT" if bits else (f["type"] if f["type"] in dec.MAP_TYPES else "UINT16")
        if address + self._monitor_width(regtype, kind) > 65536:
            raise ValueError(tr("Indirizzo: il valore uscirebbe dall'ultimo registro (65535)"))
        scale = self._optional_float(f["scale"], tr("Scala"))
        offset = self._optional_float(f["offset"], "Offset")
        low, high = monitor.limits(f["low"], f["high"])
        numeric = not bits and kind != "BITFIELD"
        return slaves, {
            "regtype": regtype, "address": address, "type": kind,
            "order": f["order"] if f["order"] in dec.BYTE_ORDERS and self._monitor_width(regtype, kind) > 1 else "ABCD",
            "label": str(f["label"]).strip(),
            "scale": (1.0 if scale is None else scale) if numeric else 1.0,
            "offset": (0.0 if offset is None else offset) if numeric else 0.0,
            "unit": str(f["unit"]).strip() if numeric else "",
            "decimals": dec.parse_decimals(f.get("decimals")) if numeric else None,
            "low": low, "high": high,
        }

    @staticmethod
    def _monitor_conf_text(conf):
        """Configurazione di una riga come compare nei log."""
        parts = [conf["type"] + (f" {conf['order']}" if dec.MAP_TYPE_REGS.get(conf["type"], 1) > 1 else "")]
        if conf["scale"] != 1.0:
            parts.append(f"scala {dec.exact_text(conf['scale'])}")
        if conf["offset"] != 0.0:
            parts.append(f"offset {'+' if conf['offset'] > 0 else ''}{dec.exact_text(conf['offset'])}")
        if conf["unit"]:
            parts.append(tr("unità {0}").format(conf['unit']))
        if conf.get("decimals") is not None:
            parts.append(plural(conf["decimals"], "decimale", "decimali"))
        if conf["low"] is not None:
            parts.append(f"min {dec.exact_text(conf['low'])}")
        if conf["high"] is not None:
            parts.append(f"max {dec.exact_text(conf['high'])}")
        return ", ".join(parts)

    @staticmethod
    def _monitor_limits_text(conf):
        parts = []
        if conf["scale"] != 1.0 or conf["offset"] != 0.0:
            parts.append(f"×{dec.exact_text(conf['scale'])}" + (f" {'+' if conf['offset'] > 0 else ''}{dec.exact_text(conf['offset'])}" if conf["offset"] else ""))
        if conf["low"] is not None:
            parts.append(f"min {dec.exact_text(conf['low'])}")
        if conf["high"] is not None:
            parts.append(f"max {dec.exact_text(conf['high'])}")
        return "  ·  ".join(parts)

    def _monitor_address_text(self, conf):
        """'HR 0', 'Coil 5' oppure, in notazione PLC, '40001': la tabella c'e' gia'."""
        style = self._monitor_fields.get("addrStyle", dec.ADDR_STYLE_RAW)
        text = dec.format_address(conf["address"], conf["regtype"], style)
        return text if style == dec.ADDR_STYLE_PLC else f"{MONITOR_TABLE_SHORT[conf['regtype']]} {text}"

    def _monitor_where(self, conf):
        """Per i log: 'Tensione L1 (slave 1, holding register 0)' o solo la richiesta."""
        where = request(conf["slave"], conf["regtype"], conf["address"],
                        self._monitor_width(conf["regtype"], conf["type"]))
        label = dec.map_display_label(conf["label"]) if conf["label"] else ""
        return f"{label} ({where})" if label else where

    def _monitor_row_item(self, key, conf):
        name = dec.map_display_label(conf["label"]) if conf["label"] else ""
        address = self._monitor_address_text(conf)
        width = self._monitor_width(conf["regtype"], conf["type"])
        return {
            "key": key, "slave": conf["slave"], "regtype": conf["regtype"],
            "addressText": address, "name": name,
            "typeText": conf["type"] + (f" · {conf['order']}" if width > 1 else ""),
            "title": f"Slave {conf['slave']} · {name or address}",
            "rawText": "—", "valueText": "—", "fullText": "—",
            # "" = la riga non ha decimali (bobine, bit): il menu Decimali e' spento
            "decimals": "" if conf["type"] in ("BIT", "BITFIELD")
                        else "auto" if conf.get("decimals") is None else str(conf["decimals"]),
            "unit": conf["unit"], "state": "idle", "errorDetail": "", "limitsText": self._monitor_limits_text(conf),
            # Il grafico Qt usa double. I confronti usano gli originali in _monitor_conf.
            "low": None if conf["low"] is None else float(conf["low"]),
            "high": None if conf["high"] is None else float(conf["high"]),
            "sampleAt": "",         # 7.18.2 (BS-05): l'ora dell'ultimo campione
        }

    def _add_monitor_rows(self, items):
        """items: [(slave, conf)]. Ritorna (aggiunte, doppioni). Una riga uguale a
        una gia' presente (stesso slave, tabella, indirizzo, tipo e ordine) si salta."""
        with self._monitor_lock:
            added = monitor.unique_rows(items, self._monitor_conf.values())
        if self._monitor_rows.count + len(added) > MONITOR_MAX_ROWS:
            raise ValueError(tr("al massimo {0} righe: se ne aggiungerebbero {1} alle {2} presenti").format(MONITOR_MAX_ROWS, len(added), self._monitor_rows.count))
        self._insert_monitor_rows(added)
        return added, len(items) - len(added)

    def _insert_monitor_rows(self, added):
        """Riceve soltanto righe già convalidate, uniche ed entro il limite."""
        for conf in added:
            slave = conf["slave"]
            self._monitor_seq += 1
            key = f"m{self._monitor_seq}"
            self._monitor_index[key] = self._monitor_rows.count
            self._monitor_rows.append(self._monitor_row_item(key, conf))
            width = self._monitor_width(conf["regtype"], conf["type"])
            with self._monitor_lock:
                self._monitor_specs[key] = (slave, conf["regtype"], conf["address"], width)
                self._monitor_conf[key] = conf
                self._monitor_history[key] = deque(maxlen=MONITOR_HISTORY)
        if added:
            self._refresh_monitor_plan()

    @staticmethod
    def _monitor_identity(conf):
        return monitor.identity(conf)

    def _log_monitor_added(self, added, duplicates, source=""):
        skipped = f", {plural(duplicates, 'riga già presente saltata', 'righe già presenti saltate')}" \
            if duplicates else ""
        if len(added) == 1:
            conf = added[0]
            self.log(tr("Monitor: aggiunto {0} ({1}){2}").format(self._monitor_where(conf), self._monitor_conf_text(conf), skipped))
        elif added:
            slaves = dec.slaves_text(c["slave"] for c in added)
            self.log(tr("Monitor: aggiunte {0} righe{1} sugli slave {2}{3}").format(len(added), source, slaves, skipped))
        elif duplicates:
            self.log(tr("Monitor: {0} nell'elenco").format(plural(duplicates, 'riga era già', 'righe erano già')), "warning")

    def _monitor_fail(self, message):
        self._monitor_error = message
        self.monitorFieldsChanged.emit()
        self.log(tr("Monitor: {0}").format(message), "error")

    # ---------------------------------------------- modifica di una riga (7.18.2, P5)
    # "Modifica…" dal menu della riga: lo stesso modulo di Aggiungi riga, compilato con la riga.
    # Lo storico (grafico, CSV) resta se cambiano solo nome, unita', decimali o soglie; si azzera
    # se cambia cosa si legge (slave, tabella, indirizzo, tipo, ordine) o come si converte (scala,
    # offset): i campioni di prima non sarebbero confrontabili con i nuovi.
    @Property(str, notify=monitorFieldsChanged)
    def monitorChartMode(self):
        """7.18.2 (P2): grafici del Monitor "Riga scelta", "Tutte" o "Nessuno" (ricordato)."""
        mode = str(self._settings.value("monitor/chartMode", "Tutte"))
        return mode if mode in ("Riga scelta", "Tutte", "Nessuno") else "Tutte"

    @Slot(str)
    def setMonitorChartMode(self, mode):
        if mode in ("Riga scelta", "Tutte", "Nessuno"):
            self._settings.setValue("monitor/chartMode", mode)
            self.monitorFieldsChanged.emit()

    @Property(bool, notify=monitorFieldsChanged)
    def monitorFormExpanded(self):
        """7.18.2 (P7): nel modulo della riga, "Conversione e soglie" aperta o chiusa (ricordato)."""
        return self._settings.value("monitor/formExpanded", False, type=bool)

    @Slot(bool)
    def setMonitorFormExpanded(self, on):
        self._settings.setValue("monitor/formExpanded", bool(on))
        self.monitorFieldsChanged.emit()

    @Property(str, notify=monitorFieldsChanged)
    def monitorEditing(self):
        return getattr(self, "_monitor_editing", "")

    @Property(str, notify=monitorFieldsChanged)
    def monitorEditingTitle(self):
        key = getattr(self, "_monitor_editing", "")
        with self._monitor_lock:
            conf = self._monitor_conf.get(key)
        return self._monitor_where(conf) if conf else ""

    @Slot(str)
    def editMonitorRow(self, key):
        with self._monitor_lock:
            conf = dict(self._monitor_conf.get(key) or {})
        if not conf:
            return
        number = lambda v: "" if v is None else dec.exact_text(v)  # noqa: E731
        style = self._monitor_fields["addrStyle"]
        fields = {"slave": str(conf["slave"]), "regtype": conf["regtype"],
                  "address": dec.format_address(conf["address"], conf["regtype"], style),
                  "label": conf["label"], "scale": number(conf["scale"]), "offset": number(conf["offset"]),
                  "unit": conf["unit"], "low": number(conf["low"]), "high": number(conf["high"]),
                  "decimals": "auto" if conf.get("decimals") is None else str(conf["decimals"])}
        if conf["type"] != "BIT":
            fields["type"] = conf["type"]
            fields["order"] = conf["order"]
        self._monitor_fields.update(fields)
        self._monitor_editing = key
        self._monitor_error = ""
        self.monitorFieldsChanged.emit()

    @Slot()
    def cancelMonitorEdit(self):
        if getattr(self, "_monitor_editing", ""):
            self._monitor_editing = ""
            self._monitor_error = ""
            self._monitor_fields["label"] = ""
            self.monitorFieldsChanged.emit()

    def _save_monitor_edit(self, key):
        try:
            slaves, conf = self._parse_monitor_row()
        except ValueError as exc:
            self._monitor_fail(str(exc))
            return
        if len(slaves) != 1:
            self._monitor_fail(tr("una riga ha un solo slave: per lo stesso valore su altri slave usa Aggiungi riga"))
            return
        conf["slave"] = slaves[0]
        with self._monitor_lock:
            old = dict(self._monitor_conf.get(key) or {})
            others = {self._monitor_identity(c) for k, c in self._monitor_conf.items() if k != key}
        if not old:
            self.cancelMonitorEdit()
            return
        if self._monitor_identity(conf) in others:
            self._monitor_fail(tr("questo valore è già nell'elenco"))
            return
        identity = self._monitor_identity(conf) != self._monitor_identity(old)
        conversion = (conf["scale"], conf["offset"]) != (old["scale"], old["offset"])
        reset = identity or conversion
        width = self._monitor_width(conf["regtype"], conf["type"])
        with self._monitor_lock:
            self._monitor_conf[key] = conf
            self._monitor_specs[key] = (conf["slave"], conf["regtype"], conf["address"], width)
            if reset:
                self._monitor_history[key] = deque(maxlen=MONITOR_HISTORY)
                self._monitor_error_sig.pop(key, None)
            history = self._monitor_history.get(key)
            last = history[-1] if history else None
        row = self._monitor_index.get(key)
        item = self._monitor_row_item(key, conf)
        if not reset and row is not None:
            current = self._monitor_rows.get(row)
            # Un errore o uno slave offline possono seguire un campione valido.
            # Rinominando la riga non ripresentare il vecchio valore come attuale.
            for field in ("rawText", "fullText", "valueText", "state", "sampleAt", "errorDetail"):
                item[field] = current[field]
            if last is not None and current["state"] in ("ok", "alarm"):
                value = last[2]
                if conf["type"] not in ("BIT", "BITFIELD"):
                    item["valueText"] = dec.value_text(value, *dec.entry_digits(conf))
                item["state"] = "alarm" if monitor.alarm_state(value, conf) else "ok"
        if row is not None:
            self._monitor_rows.update(row, item)
            self._set_monitor_alert(key, self._monitor_running and item["state"] == "alarm")
        if identity:
            self._refresh_monitor_plan()
        if reset:
            self.monitorHistoryReset.emit(key)
        self._monitor_editing = ""
        self._monitor_error = ""
        self._monitor_fields["label"] = ""
        self.monitorFieldsChanged.emit()
        self.monitorChanged.emit()
        note = tr(", storico azzerato") if reset and old != conf else ""
        self.log(tr("Monitor: modificato {0} ({1}){2}").format(self._monitor_where(conf), self._monitor_conf_text(conf), note))

    @Slot()
    def addMonitorRow(self):
        """Il valore del modulo su ogni slave dell'elenco ("1-10, 12")."""
        if getattr(self, "_monitor_editing", ""):
            self._save_monitor_edit(self._monitor_editing)
            return
        try:
            slaves, conf = self._parse_monitor_row()
            added, duplicates = self._add_monitor_rows([(slave, conf) for slave in slaves])
        except ValueError as exc:
            self._monitor_fail(str(exc))
            return
        self._monitor_error = ""
        self._monitor_fields["label"] = ""        # pronto per il valore successivo
        self.monitorFieldsChanged.emit()
        self._log_monitor_added(added, duplicates)

    def _monitor_entries_rows(self, entries, regtype, source):
        """Le voci di una mappa/profilo su ogni slave del campo Slave."""
        if regtype in dec.BIT_TYPES:
            self._monitor_fail(tr("le voci {0} sono registri: scegli Holding o Input nella Tabella").format(source))
            return
        try:
            slaves = dec.parse_slaves(self._monitor_fields["slave"])
        except ValueError as exc:
            self._monitor_fail(f"Slave: {exc}")
            return
        items = []
        for slave in slaves:
            for entry in entries:
                items.append((slave, {
                    "regtype": regtype, "address": int(entry["address"]), "type": entry["type"],
                    "order": entry.get("order", "ABCD") if dec.MAP_TYPE_REGS[entry["type"]] > 1 else "ABCD",
                    "label": str(entry.get("label", "")),
                    "scale": finite(entry.get("scale", 1.0)), "offset": finite(entry.get("offset", 0.0)),
                    "unit": str(entry.get("unit", "")), "low": None, "high": None,
                    "decimals": dec.parse_decimals(entry.get("decimals")),
                }))
        try:
            added, duplicates = self._add_monitor_rows(items)
        except ValueError as exc:
            self._monitor_fail(str(exc))
            return
        self._monitor_error = ""
        self.monitorFieldsChanged.emit()
        self._log_monitor_added(added, duplicates, f" {source} ({plural(len(entries), 'voce', 'voci')})")

    @Slot()
    def addMonitorFromMap(self):
        """Le voci della mappa di decodifica (Lettura registri) su ogni slave:
        un modello di strumento descritto una volta, in polling su tutta la linea."""
        if not self._decode_map:
            self._monitor_fail(tr("la mappa di decodifica è vuota (si compila nella Lettura registri)"))
            return
        regtype, _ = self._map_notation()
        self._monitor_entries_rows(self._decode_map, regtype, tr("dalla mappa"))

    @Slot(QUrl)
    def addMonitorFromProfile(self, url):
        """Come addMonitorFromMap, da un profilo .json salvato (tabella: quella del modulo)."""
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        try:
            entries, skipped = self._read_profile_entries(path)
        except ValueError as exc:
            self._monitor_fail(tr("profilo non caricato: {0}").format(exc))
            return
        if skipped:
            self.log(tr("Monitor: {0} dal profilo perché non valide").format(plural(skipped, 'voce scartata', 'voci scartate')),
                     "warning")
        if not entries:
            self._monitor_fail(tr("il profilo {0} non contiene voci").format(path))
            return
        self._monitor_entries_rows(entries, self._monitor_fields["regtype"], tr("dal profilo {0}").format(Path(path).name))

    @Slot(int)
    def removeMonitorRow(self, row):
        item = self._monitor_rows.get(row)
        key = item.get("key")
        if not key:
            return
        if key == getattr(self, "_monitor_editing", ""):
            self.cancelMonitorEdit()
        self._set_monitor_alert(key, False)
        self._monitor_rows.remove(row)
        self._monitor_index = {r["key"]: i for i, r in enumerate(self._monitor_rows.items)}
        with self._monitor_lock:
            self._monitor_specs.pop(key, None)
            conf = self._monitor_conf.pop(key, None)
            self._monitor_history.pop(key, None)
            self._monitor_error_sig.pop(key, None)
        self._refresh_monitor_plan()
        if conf:
            self.log(tr("Monitor: rimosso {0}").format(self._monitor_where(conf)))
        if not self._monitor_rows.count and self._monitor_running:
            self.stopMonitor()

    @Slot()
    def clearMonitorRows(self):
        if not self._monitor_rows.count:
            return
        self.stopMonitor()
        removed = self._monitor_rows.count
        self._clear_monitor()
        self.log(tr("Monitor: rimosse {0} righe").format(removed))

    def _clear_monitor(self):
        self.cancelMonitorEdit()
        self._monitor_rows.clear()
        self._monitor_index = {}
        with self._monitor_lock:
            self._monitor_specs.clear()
            self._monitor_conf.clear()
            self._monitor_history.clear()
            self._monitor_error_sig.clear()
        self._refresh_monitor_plan()

    def _render_monitor_addresses(self):
        """Cambio di notazione: gli indirizzi a video seguono, i registri no."""
        with self._monitor_lock:
            confs = dict(self._monitor_conf)
        for key, row in self._monitor_index.items():
            conf = confs.get(key)
            if conf:
                item = self._monitor_row_item(key, conf)
                self._monitor_rows.update(row, {"addressText": item["addressText"], "title": item["title"]})

    def _refresh_monitor_plan(self):
        """Quante transazioni Modbus servono per un ciclo, con il raggruppamento
        per (slave, tabella) e la fusione degli indirizzi vicini."""
        with self._monitor_lock:
            rows = dict(self._monitor_specs)
        self._monitor_transactions = sum(
            len(self._monitor_blocks(regtype, spans, (slave, regtype) in self._monitor_split))
            for (slave, regtype), spans in self._group_monitor_rows(rows).items()
        )
        self._render_monitor_slaves()
        self.monitorChanged.emit()

    @staticmethod
    def _group_monitor_rows(rows):
        """Raggruppa per (slave, tabella) e, dentro ogni gruppo, per valore.
        Funzione pura: {(slave, regtype): {(address, width): [key, ...]}}."""
        groups = {}
        for key, spec in rows.items():
            slave, regtype, address = spec[0], spec[1], spec[2]
            width = spec[3] if len(spec) > 3 else 1
            groups.setdefault((slave, regtype), {}).setdefault((address, width), []).append(key)
        return dict(sorted(groups.items()))

    @staticmethod
    def _monitor_blocks(regtype, spans, split=False):
        """Le letture per un gruppo (slave, tabella). split: il dispositivo ha
        rifiutato un blocco, si legge un valore per domanda."""
        if split:
            return sorted(spans)
        bits = regtype in dec.BIT_TYPES
        return plan_read_spans(spans.keys(), max_gap=MONITOR_BIT_GAP if bits else MONITOR_MAX_GAP,
                               max_count=dec.read_limit(regtype))

    @Slot()
    def toggleMonitor(self):
        if self._monitor_running:
            self.stopMonitor()
        else:
            self.startMonitor()

    @Slot()
    def startMonitor(self):
        if self._monitor_running:
            return
        if self._state != "connected":
            self.log(tr("Monitor non avviato: nessuna connessione"), "warning")
            return
        if self._scanning:
            self.log(tr("Monitor non avviato: scansione in corso"), "warning")
            return
        if not self._monitor_rows.count:
            self.log(tr("Monitor non avviato: l'elenco è vuoto"), "warning")
            return
        self._sync_monitor_interval()
        self._sync_monitor_pause()
        with self._monitor_lock:
            self._monitor_error_sig = {}
            self._monitor_health = {}
        self._monitor_health_view = {}
        self._monitor_split = set()     # si riprova a leggere a blocchi a ogni avvio
        self._monitor_slow_warned = False
        self._monitor_cycles = 0
        self._monitor_samples = 0
        self._monitor_alarm = {}
        self._monitor_running = True
        self._monitor_generation += 1
        self._refresh_monitor_stale()
        self._refresh_monitor_plan()
        with self._monitor_lock:
            rows = dict(self._monitor_specs)
        groups = self._group_monitor_rows(rows)
        slaves = sorted({slave for slave, _ in groups})
        plan = "; ".join(f"slave {slave}, {TABLE_NAMES.get(regtype, (regtype,))[0]} {span(start, count)}"
                         for (slave, regtype), spans in groups.items()
                         for start, count in self._monitor_blocks(regtype, spans))
        if len(plan) > 600:
            plan = plan[:600].rsplit(";", 1)[0] + "; …"
        pause = tr(", pausa {0} ms fra le letture").format(self._monitor_pause_ms) if self._monitor_pause_ms else ""
        self.log(tr("Monitor avviato: {0} di {1} ({2}) con {3} per ciclo, ogni {4} ms{5}: {6}").format(plural(self._monitor_rows.count, 'valore', 'valori'), plural(len(slaves), 'slave', 'slave'), dec.slaves_text(slaves), plural(self._monitor_transactions, 'lettura', 'letture'), self._monitor_interval_ms, pause, plan))
        self._thread(self._monitor_loop, self._monitor_generation)

    # ---------------------------------------------- monitor fermo (7.18.2, BS-05)
    # Fermato il Monitor, righe e grafici tengono l'ultimo campione (servono per confronto):
    # la pagina deve dire che sono fermi e da quanto, perche' non sembrino misure di adesso.
    @staticmethod
    def _age_text(seconds):
        seconds = max(0, int(seconds))
        if seconds < 60:
            return plural(seconds, "secondo", "secondi")
        if seconds < 3600:
            return plural(seconds // 60, "minuto", "minuti")
        return f"{seconds // 3600} h"      # "ora" nel dizionario e' gia' l'ora del giorno (time)

    def _refresh_monitor_stale(self):
        text = ""
        last = getattr(self, "_monitor_last_sample", None)
        if not self._monitor_running and last is not None and self._monitor_rows.count \
                and any(r.get("sampleAt") for r in self._monitor_rows.items):
            text = tr("Monitor fermo: valori e grafici sono dell'ultimo campione, alle {0} ({1} fa)").format(
                last.strftime("%H:%M:%S"), self._age_text((datetime.now() - last).total_seconds()))
        if text != getattr(self, "_monitor_stale_text", ""):
            self._monitor_stale_text = text
            self.monitorStaleChanged.emit()

    @Property(str, notify=monitorStaleChanged)
    def monitorStaleText(self):
        """'' se il Monitor gira (o non ha campioni); se no, da quando i valori sono fermi."""
        return getattr(self, "_monitor_stale_text", "")

    @Slot()
    def stopMonitor(self):
        if not self._monitor_running:
            return
        self._monitor_running = False
        self._monitor_generation += 1
        self._monitor_alerts.clear()
        self.monitorAlertsChanged.emit()
        self._monitor_stopped_at = datetime.now()
        self._render_monitor_slaves()
        self.monitorChanged.emit()
        self._refresh_monitor_stale()
        self.log(tr("Monitor fermato: {0}, {1}").format(plural(getattr(self, '_monitor_cycles', 0), 'ciclo', 'cicli'), plural(getattr(self, '_monitor_samples', 0), 'valore letto', 'valori letti')))

    def _sync_monitor_interval(self):
        try:
            self._monitor_interval_ms = max(50, int(str(self._monitor_fields["interval"]).strip()))
        except ValueError:
            pass

    def _sync_monitor_pause(self):
        """Pausa fra una lettura e la successiva: certi gateway e dispositivi
        lenti non reggono domande una dietro l'altra."""
        try:
            self._monitor_pause_ms = min(5000, max(0, int(str(self._monitor_fields.get("pause", "0")).strip() or 0)))
        except ValueError:
            self._monitor_pause_ms = 0

    def _monitor_loop(self, generation):
        def current():
            return self._monitor_running and generation == self._monitor_generation

        failures = 0            # errori di connessione di fila, per la riconnessione
        published = time.monotonic()
        while current():
            cycle_start = time.monotonic()
            self._monitor_cycles = getattr(self, "_monitor_cycles", 0) + 1
            with self._monitor_lock:
                rows = dict(self._monitor_specs)
                conf = dict(self._monitor_conf)
                health = self._monitor_health

            for (slave, regtype), spans in self._group_monitor_rows(rows).items():
                if not current():
                    break
                # con tanti slave (o qualcuno offline) un ciclo dura: la striscia
                # degli slave si aggiorna anche a meta'
                if time.monotonic() - published > 1:
                    published = time.monotonic()
                    self._ui(self._publish_monitor_health, {s: dict(h) for s, h in health.items()})
                state = health.setdefault(slave, {"fails": 0, "offline": False, "retry_at": 0.0,
                                                  "ms": None, "requests": 0, "errors": 0, "exception": False})
                if state["offline"] and time.monotonic() < state["retry_at"]:
                    continue            # riprovato ogni MONITOR_RETRY_S secondi
                blocks = self._monitor_blocks(regtype, spans, (slave, regtype) in self._monitor_split)
                while blocks:
                    start, count = blocks.pop(0)
                    if not current():
                        break
                    t0 = time.perf_counter()
                    try:
                        data = self.engine.read_table_once(regtype, slave, start, count)
                        elapsed = (time.perf_counter() - t0) * 1000
                        failures = 0
                        state["last"] = "ok"
                        self._monitor_slave_answered(slave, state, elapsed)
                        block = (slave, regtype, start, count)
                        with self._monitor_lock:
                            recovered = self._monitor_error_sig.pop(block, None) is not None
                        if recovered:
                            self._ui(self.log, tr("Monitor: {0} risponde di nuovo").format(request(slave, regtype, start, count)),
                                     "success")
                        # un blocco letto aggiorna tutte le righe che serviva. 7.18.4: tutte con un
                        # solo passaggio sul thread dell'interfaccia (prima uno per riga)
                        samples = []
                        for (address, width), keys in spans.items():
                            index = address - start
                            if not (0 <= index and index + width <= len(data)):
                                continue
                            chunk = [int(v) for v in data[index:index + width]]
                            for key in keys:
                                with self._monitor_lock:
                                    self._monitor_error_sig.pop(key, None)
                                samples.append((key, chunk, conf.get(key)))
                        if samples:
                            self._ui(self._apply_monitor_samples, samples, generation)
                    except ModbusError as exc:
                        state["requests"] += 1
                        state["errors"] += 1
                        # 0A/0B vengono dal gateway: lo slave dietro non ha risposto
                        silent = exc.category == "timeout" or (exc.category == "modbus" and exc.code in (10, 11))
                        # 7.18.2 (BS-04): lo stato dello slave e' quello dell'ultimo esito, non
                        # dell'ultima risposta buona (prima con il collegamento caduto restava "in linea")
                        state["last"] = ("timeout" if silent else "connection" if exc.category == "connection"
                                         else "exception" if exc.category == "modbus" else "error")
                        if exc.category == "modbus" and not silent:
                            # ha risposto, con un'eccezione: e' vivo, il blocco no
                            state["fails"], state["exception"] = 0, True
                            served = sorted(s for s in spans if start <= s[0] and s[0] + s[1] <= start + count)
                            if exc.code in (2, 3) and (len(served) > 1 or (served and served[0][1] < count)):
                                # blocco rifiutato: spesso per i registri in mezzo che il
                                # dispositivo non ha (02) o per la lunghezza (03). Da qui in
                                # poi questo slave si legge valore per valore, a partire da ora
                                self._split_monitor_group(slave, regtype, start, count, exc)
                                blocks[:0] = served
                                if self._monitor_pause_ms and current():
                                    time.sleep(self._monitor_pause_ms / 1000)
                                continue
                        elif exc.category == "connection":
                            failures += 1
                        self._monitor_block_error(spans, start, count, slave, regtype, exc.message, exc.category)
                        if current() and exc.category == "connection" and self._on_connection_lost(failures):
                            if self._try_reconnect(failures, tr("il monitor"), current):
                                failures = 0
                            break
                        if silent and self._monitor_slave_silent(slave, state, spans):
                            break       # appena passato offline: il resto dello slave aspetta
                    except Exception as exc:
                        state["requests"] += 1
                        state["errors"] += 1
                        self._monitor_block_error(spans, start, count, slave, regtype,
                                                  tr("errore interno {0}: {1}").format(type(exc).__name__, exc), "internal")
                    if self._monitor_pause_ms and current():
                        time.sleep(self._monitor_pause_ms / 1000)

            if not current():
                break           # fermato durante il ciclo: niente da pubblicare
            published = time.monotonic()
            self._ui(self._publish_monitor_health, {s: dict(h) for s, h in health.items()})
            self._ui(self._sync_monitor_interval)
            interval = self._monitor_interval_ms
            elapsed_ms = (time.monotonic() - cycle_start) * 1000
            self._warn_if_cycle_too_slow(elapsed_ms, interval)
            # il tempo speso a leggere viene scontato dall'attesa, così il periodo
            # fra un campione e il successivo è quello richiesto
            remaining = max(interval - elapsed_ms, 0) / 1000 or 0.05
            while remaining > 0 and current():
                time.sleep(min(0.05, remaining))
                remaining -= 0.05

    def _split_monitor_group(self, slave, regtype, start, count, exc):
        if (slave, regtype) in self._monitor_split:
            return
        self._monitor_split.add((slave, regtype))
        self._ui(self.log, tr("Monitor: {0} rifiutata in blocco ({1}): per lo slave {2} leggo i valori uno per uno").format(request(slave, regtype, start, count), exc.message, slave), "warning")
        self._ui(self._refresh_monitor_plan)

    def _monitor_slave_answered(self, slave, state, elapsed_ms):
        state["requests"] += 1
        state["fails"] = 0
        state["ms"] = elapsed_ms if state["ms"] is None else state["ms"] * 0.7 + elapsed_ms * 0.3
        if state["offline"]:
            state["offline"] = False
            self._ui(self.log, tr("Monitor: slave {0} risponde di nuovo, torna nel ciclo").format(slave), "success")

    def _monitor_slave_silent(self, slave, state, spans):
        """Un timeout in piu' per lo slave. True se e' appena passato offline (o
        se lo era e il tentativo e' fallito): le sue righe aspettano."""
        state["fails"] += 1
        state["retry_at"] = time.monotonic() + MONITOR_RETRY_S
        if state["offline"]:
            return True
        if state["fails"] < MONITOR_OFFLINE_AFTER:
            return False
        state["offline"] = True
        self._ui(self.log, tr("Monitor: slave {0} non risponde ({1} letture di fila senza risposta): lo riprovo ogni {2} s, "
                              "gli altri continuano").format(slave, state['fails'], MONITOR_RETRY_S), "warning")
        for keys in spans.values():
            for key in keys:
                self._ui(self._apply_monitor_error, key, "offline")
        return True

    def _publish_monitor_health(self, health):
        self._sync_link()           # barra e striscia degli slave dicono la stessa cosa
        self._monitor_health_view = health
        self._render_monitor_slaves()

    def _render_monitor_slaves(self):
        """La striscia degli slave: uno per slave presente nell'elenco."""
        health = getattr(self, "_monitor_health_view", {}) if self._monitor_running else {}
        with self._monitor_lock:
            specs = list(self._monitor_specs.values())
        counts = {}
        for spec in specs:
            counts[spec[0]] = counts.get(spec[0], 0) + 1
        items = []
        for slave in sorted(counts):
            h = health.get(slave)
            last = (h or {}).get("last")
            if not h or not h.get("requests"):
                state, text = "idle", tr("in attesa") if self._monitor_running else "—"
            elif last == "connection" or (last != "ok" and self._link_lost):
                state, text = "nolink", tr("collegamento perso")
            elif h["offline"]:
                state, text = "offline", "offline"
            elif last in ("timeout", "error"):
                state, text = "silent", tr("nessuna risposta")
            elif h["errors"] and h["exception"]:
                state, text = "warn", f"{h['ms']:.0f} ms" if h.get("ms") is not None else tr("eccezioni")
            else:
                state, text = "ok", f"{h['ms']:.0f} ms" if h.get("ms") is not None else "—"
            detail = plural(counts[slave], "valore", "valori")
            if h and h.get("requests"):
                detail += tr(" · {0} errori su {1} letture").format(h['errors'], h['requests'])
            items.append({"slave": slave, "state": state, "text": text, "detail": detail})
        # 7.18.4: prima gli slave con un problema, poi gli altri (ognuno in ordine di numero). Alla
        # finestra minima la fila scorre di lato e proprio lo slave offline finiva fuori vista
        problem = {"nolink": 0, "offline": 1, "silent": 2, "warn": 3}
        items.sort(key=lambda i: (problem.get(i["state"], 9), i["slave"]))
        self._monitor_slaves.replace(items)
        offline = [i["slave"] for i in items if i["state"] == "offline"]
        answering = sum(1 for i in items if i["state"] in ("ok", "warn"))
        summary = plural(len(items), "slave", "slave")
        if self._monitor_running:
            if any(i["state"] == "nolink" for i in items):
                summary += " · " + tr("collegamento perso")
            else:
                summary += " · " + tr("{0} in linea").format(answering)
            if offline:
                summary += f" · offline {dec.slaves_text(offline)}"
        elif items:
            summary += f" ({dec.slaves_text(i['slave'] for i in items)})"
        if summary != self._monitor_slaves_text:
            self._monitor_slaves_text = summary
            self.monitorSlavesChanged.emit()

    def _monitor_block_error(self, spans, start, count, slave, regtype, message, category):
        """Un blocco fallito riguarda tutte le righe che quel blocco serviva:
        nel log compare una volta, con gli indirizzi delle righe coinvolte."""
        rows = []
        for (address, width), keys in spans.items():
            if not start <= address < start + count:
                continue
            rows.append(address)
            for key in keys:
                self._ui(self._apply_monitor_error, key, category, message)
        served = "" if rows == [start] and count == 1 else \
            tr(" (valori agli indirizzi {0})").format(', '.join(str(a) for a in sorted(rows)))
        self._log_monitor_error_once((slave, regtype, start, count),
                                     tr("Monitor, lettura non riuscita: {0}{1}: {2}{3}").format(request(slave, regtype, start, count), served, message, fc_tag(regtype)))

    def _log_monitor_error_once(self, key, message):
        """In polling continuo lo stesso errore si ripeterebbe a ogni ciclo: lo
        registriamo solo quando cambia. La chiave e' il blocco letto; una
        lettura riuscita dello stesso blocco azzera la firma e lo annota."""
        with self._monitor_lock:
            if self._monitor_error_sig.get(key) == message:
                return
            self._monitor_error_sig[key] = message
        self._ui(self.log, message, "error")

    def _warn_if_cycle_too_slow(self, elapsed_ms, interval_ms):
        if elapsed_ms <= interval_ms * 1.2:
            self._monitor_slow_warned = False
            return
        if self._monitor_slow_warned:
            return
        self._monitor_slow_warned = True
        self._ui(self.log,
                 tr("Monitor: un ciclo richiede {0:.0f} ms ma l'intervallo impostato è {1} ms ({2} per ciclo): i "
                    "valori si aggiornano più lentamente").format(elapsed_ms, interval_ms, plural(self._monitor_transactions, 'lettura', 'letture')), "warning")

    def _apply_monitor_samples(self, samples, generation):
        for key, chunk, conf in samples:
            # come prima, un errore su una riga non ferma le altre (lo registra _run_on_ui)
            self._run_on_ui(lambda key=key, chunk=chunk, conf=conf: self._apply_monitor_sample(key, chunk, conf, generation))

    def _apply_monitor_sample(self, key, chunk, conf, generation=None):
        if generation is not None and generation != self._monitor_generation:
            return          # 7.18.2 (BS-05): un campione letto prima di Ferma, arrivato dopo
        row = self._monitor_index.get(key)
        read_with = conf
        with self._monitor_lock:
            conf = self._monitor_conf.get(key, conf)     # i decimali cambiati dal menu valgono subito
        if row is None or conf is None:
            return
        # 7.18.4: un campione letto con indirizzo, tipo o conversione di prima (la riga e' stata
        # modificata mentre era in coda) non entra nello storico nuovo
        if read_with is not None and (self._monitor_identity(read_with) != self._monitor_identity(conf)
                                      or (read_with["scale"], read_with["offset"]) != (conf["scale"], conf["offset"])):
            return
        if conf["regtype"] in dec.BIT_TYPES:
            value = 1 if chunk[0] else 0
            raw_text, text = str(value), "ON" if value else "OFF"
            full = text
        else:
            try:
                value, text = dec.decode_entry(conf, chunk)
            except Exception as exc:
                self._set_monitor_alert(key, False)
                self._monitor_rows.update(row, {"rawText": registers_hex(chunk), "valueText": "ERR",
                                                "fullText": "ERR", "state": "error", "errorDetail": str(exc)})
                self._log_monitor_error_once(key, tr("Monitor: {0} non decodificabile come {1} ({2})").format(self._monitor_where(conf), conf['type'], exc))
                return
            raw_text = registers_hex(chunk) if len(chunk) > 1 else str(chunk[0])
            # 7.18.1: a video con i decimali della riga, nel log e in Copia valore tutte le
            # cifre (con 0 decimali 230.4 si vede 230 ma supera il massimo 230: il log lo spiega)
            full = text if conf["type"] == "BITFIELD" else dec.full_number_text(value, conf)
        self._note_answer(conf.get("slave"))
        number = float(value)  # solo per il grafico
        if not math.isfinite(number):
            self._apply_monitor_invalid(key, row, conf, chunk, raw_text, text, full, number)
            return
        state = monitor.alarm_state(value, conf)
        alarm = state is not None
        when = datetime.now()
        # Grafico e CSV hanno risoluzione di un secondo. Condividi le due
        # rappresentazioni fra le righe lette nello stesso secondo.
        second = when.replace(microsecond=0)
        if second != getattr(self, "_sample_second", None):
            self._sample_second = second
            self._sample_time = second.strftime("%H:%M:%S")
        self._monitor_history[key].append((self._sample_time, raw_text, value, self._sample_second))
        self._monitor_last_sample = when
        self._monitor_samples = getattr(self, "_monitor_samples", 0) + 1
        states = getattr(self, "_monitor_alarm", None)
        if states is None:
            states = self._monitor_alarm = {}
        # stato della soglia: None nei limiti, "low" o "high" fuori; si annota
        # ogni cambio, anche il salto diretto da sopra il max a sotto il min
        if state != states.get(key):
            states[key] = state
            where = self._monitor_where(conf)
            shown = f"{full}{(' ' + conf['unit']) if conf['unit'] else ''}"
            raw_note = tr("valore grezzo {0}").format(raw_text) if len(chunk) == 1 else tr("registri {0}").format(raw_text)
            if state == "low":
                self.log(tr("Monitor: {0} = {1}, sotto il minimo {2} ({3})").format(where, shown, dec.exact_text(conf['low']), raw_note), "warning")
            elif state == "high":
                self.log(tr("Monitor: {0} = {1}, sopra il massimo {2} ({3})").format(where, shown, dec.exact_text(conf['high']), raw_note), "warning")
            else:
                self.log(tr("Monitor: {0} = {1}, di nuovo nei limiti ({2})").format(where, shown, raw_note))
        self._monitor_rows.update(row, {
            "rawText": raw_text, "valueText": text, "fullText": full, "state": "alarm" if alarm else "ok",
            "errorDetail": "", "sampleAt": self._sample_time,
        })
        self._set_monitor_alert(key, self._monitor_running and alarm)
        self.monitorSample.emit(key, number, alarm)

    def _apply_monitor_invalid(self, key, row, conf, chunk, raw_text, text, full, number):
        """RI-02: il campione e' NaN o infinito (FLOAT dal dispositivo, o conversione fuori
        scala). Non e' 0 e non e' "nei limiti": la riga dice che il valore non si puo' valutare,
        le soglie non si controllano e il grafico non disegna il punto."""
        self._set_monitor_alert(key, False)
        reason = (tr("valore non numerico (NaN): soglie non valutabili") if math.isnan(number)
                  else tr("valore infinito: soglie non valutabili"))
        when = datetime.now()
        self._monitor_last_sample = when
        states = getattr(self, "_monitor_alarm", None)
        if states is None:
            states = self._monitor_alarm = {}
        state = "nan" if math.isnan(number) else "inf"
        if states.get(key) != state:
            states[key] = state
            raw_note = tr("valore grezzo {0}").format(raw_text) if len(chunk) == 1 else tr("registri {0}").format(raw_text)
            self.log(tr("Monitor: {0} = {1}: {2} ({3})").format(self._monitor_where(conf), full, reason, raw_note), "warning")
        self._monitor_rows.update(row, {
            "rawText": raw_text, "valueText": text, "fullText": full, "state": "error",
            "errorDetail": reason[0].upper() + reason[1:], "sampleAt": when.strftime("%H:%M:%S"),
        })

    def _apply_monitor_error(self, key, category, message=""):
        row = self._monitor_index.get(key)
        if row is None:
            return
        self._set_monitor_alert(key, False)
        offline = category == "offline"
        self._monitor_rows.update(row, {
            "rawText": "offline" if offline else "ERR", "valueText": "—", "fullText": "—",
            "state": "offline" if offline else "error",
            "errorDetail": message or (tr("Nessuna risposta") if offline else category),
        })

    @Slot(str, result="QVariantList")
    def monitorSeries(self, key):
        """Storico già acquisito: serve al grafico appena viene creato."""
        return [float(point[2]) for point in self._monitor_history.get(key, ())]

    @Slot(str, result="QVariantList")
    def monitorTimes(self, key):
        """L'ora di ogni campione dello storico, nello stesso ordine di monitorSeries (7.14.2:
        l'etichetta sotto il mouse nel grafico)."""
        return [point[0] for point in self._monitor_history.get(key, ())]

    def _csv_snapshot(self):
        # 7.18.4 (prestazioni): fino a 600 campioni x 1000 righe formattati e scritti sul thread
        # dell'interfaccia fermavano la finestra per secondi. Qui si copiano solo i dati (veloce);
        # testo e file nel lavoro, su un file a parte rinominato alla fine (compare solo intero)
        header = [tr("Ora"), "Slave", tr("Nome"), tr("Tabella"), tr("Indirizzo"), tr("Tipo"), tr("Grezzo"), tr("Valore"), tr("Unità")]
        snapshot = []
        for item in self._monitor_rows.items:
            key = item["key"]
            with self._monitor_lock:
                conf = self._monitor_conf.get(key)
            snapshot.append((dict(item), conf, list(self._monitor_history.get(key, ()))))
        return header, snapshot

    @Slot(result=str)
    def prepareMonitorCsv(self):
        self._csv_pending = self._csv_snapshot()
        histories = [rows for _, _, rows in self._csv_pending[1] if rows]
        if not histories:
            self.cancelMonitorCsv()
            self.log(tr("CSV del monitor non salvato: nessun valore letto"), "warning")
            return ""
        first = min(rows[0][3] for rows in histories)
        last = max(rows[-1][3] for rows in histories)
        return tr("Campioni disponibili: {0}. Dal {1} al {2}. Il CSV include solo gli ultimi {3} campioni per riga.").format(
            sum(map(len, histories)), first.isoformat(" ", "seconds"), last.isoformat(" ", "seconds"), MONITOR_HISTORY)

    @Slot()
    def cancelMonitorCsv(self):
        self._csv_pending = None

    @Slot(QUrl)
    def exportMonitorCsv(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not path.lower().endswith(".csv"):
            path += ".csv"
        header, snapshot = getattr(self, "_csv_pending", None) or self._csv_snapshot()
        self.cancelMonitorCsv()
        count = len(snapshot)
        samples = sum(len(rows) for _, _, rows in snapshot)
        if not samples:
            self.log(tr("CSV del monitor non salvato: nessun valore letto"), "warning")
            return

        def work():
            partial = path + ".part"
            try:
                with open(partial, "w", newline="", encoding="utf-8-sig") as stream:
                    writer = csv.writer(stream, delimiter=";")
                    writer.writerow(header)
                    for item, conf, history in snapshot:
                        for when, raw, value, _ in history:
                            # virgola decimale: il separatore di campo è ';' perché il
                            # foglio di calcolo è italiano, e il numero deve seguirlo
                            writer.writerow([when, item["slave"], item["name"], item["regtype"], item["addressText"],
                                             item["typeText"], raw, dec.full_number_text(value, conf).replace(".", ","),
                                             item["unit"]])
                os.replace(partial, path)
            except OSError as exc:
                try:
                    os.remove(partial)
                except OSError:
                    pass
                self._ui(self.log, tr("CSV del monitor non salvato: {0} ({1})").format(path, exc), "error")
                return
            self._ui(self.log, tr("CSV del monitor salvato: {0} di {1} in {2}").format(
                plural(samples, 'valore', 'valori'), plural(count, 'riga', 'righe'), path), "success")

        self._thread(work)

    # ---------------------------------------------- elenco salvato in .json
    @Slot(QUrl)
    def saveMonitorConfig(self, url):
        """L'elenco del Monitor (slave, valori, soglie, intervallo) in un .json,
        da riaprire in campo con Apri elenco."""
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not self._monitor_rows.count:
            self.log(tr("Elenco del monitor non salvato: è vuoto"), "warning")
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        self._sync_monitor_interval()
        self._sync_monitor_pause()
        with self._monitor_lock:
            confs = [self._monitor_conf[item["key"]] for item in self._monitor_rows.items
                     if item["key"] in self._monitor_conf]
        data = {"format": MONITOR_FORMAT, "version": 1,
                "interval": self._monitor_interval_ms, "pause": self._monitor_pause_ms,
                "addrStyle": self._monitor_fields["addrStyle"],
                "rows": [self._monitor_saved_row(c) for c in confs]}
        try:
            save_json(path, data)
            self._monitor_saved = self._monitor_signature()
            self.monitorChanged.emit()
            slaves = dec.slaves_text(c["slave"] for c in confs)
            self.log(tr("Elenco del monitor salvato: {0} (slave {1}) in {2}").format(plural(len(confs), 'riga', 'righe'), slaves, path),
                     "success")
        except OSError as exc:
            self.log(tr("Elenco del monitor non salvato: {0} ({1})").format(path, exc), "error")

    @staticmethod
    def _monitor_saved_row(conf):
        """Una riga nel .json dell'elenco. "decimals" solo se scelti: senza, automatici (e un
        elenco salvato cosi' si apre uguale anche nelle versioni prima della 7.18)."""
        row = {"slave": conf["slave"], "table": conf["regtype"], "address": conf["address"],
               "type": conf["type"], "order": conf["order"], "label": conf["label"],
               "scale": conf["scale"], "offset": conf["offset"], "unit": conf["unit"],
               "low": conf["low"], "high": conf["high"]}
        if conf.get("decimals") is not None:
            row["decimals"] = conf["decimals"]
        return row

    @Slot(QUrl)
    def loadMonitorConfig(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        try:
            with open(path, encoding="utf-8") as stream:
                data = json.load(stream)
        except (OSError, ValueError) as exc:
            self.log(tr("Elenco del monitor non aperto: {0} non leggibile ({1})").format(path, exc), "error")
            return
        if (not isinstance(data, dict) or not EDITION.reads_format(data.get("format"), "monitor")
                or not isinstance(data.get("rows"), list)):
            self.log(tr("Elenco del monitor non aperto: {0} non è un elenco del Monitor di {app}").format(path, app=NAME), "error")
            return
        items, skipped = [], 0
        for raw in data["rows"]:
            try:
                regtype = str(raw["table"])
                if regtype not in dec.REGISTER_TYPES:
                    raise ValueError(regtype)
                kind = "BIT" if regtype in dec.BIT_TYPES else str(raw.get("type", "UINT16"))
                if kind != "BIT" and kind not in dec.MAP_TYPES:
                    raise ValueError(kind)
                slave, address = int(raw["slave"]), int(raw["address"])
                if not 1 <= slave <= 247 or not 0 <= address <= 65535:
                    raise ValueError(slave)
                # BUGFIX: lo stesso controllo del modulo (un FLOAT64 a 65535
                # uscirebbe dall'ultimo registro)
                if address + self._monitor_width(regtype, kind) > 65536:
                    raise ValueError(address)
                low, high = monitor.limits(raw.get("low"), raw.get("high"))
                items.append((slave, {
                    "regtype": regtype, "address": address, "type": kind,
                    "order": str(raw.get("order", "ABCD")) if str(raw.get("order", "ABCD")) in dec.BYTE_ORDERS else "ABCD",
                    "label": str(raw.get("label", "")),
                    "scale": finite(raw.get("scale", 1.0)), "offset": finite(raw.get("offset", 0.0)),
                    "unit": str(raw.get("unit", "")), "low": low, "high": high,
                    "decimals": None if kind in ("BIT", "BITFIELD") else dec.parse_decimals(raw.get("decimals")),
                }))
            except (KeyError, TypeError, ValueError, OverflowError):
                skipped += 1
        # 7.18.2 (BS-03): tutti i controlli prima di toccare l'elenco aperto. Prima si fermava e
        # svuotava e poi si scopriva il file oltre il limite: l'elenco di prima era perso
        unique = monitor.unique_rows(items)
        duplicates = len(items) - len(unique)
        if not unique:
            self.log(tr("Elenco del monitor non aperto: in {0} non c'è nessuna riga valida ({1} nel file); l'elenco aperto resta com'era").format(
                path, len(data["rows"])), "error")
            return
        if len(unique) > MONITOR_MAX_ROWS:
            self.log(tr("Elenco del monitor non aperto: al massimo {0} righe, nel file ce ne sono {1}; l'elenco aperto resta com'era").format(
                MONITOR_MAX_ROWS, len(unique)), "error")
            return
        self.stopMonitor()
        self._clear_monitor()
        for key, value in (("interval", data.get("interval")), ("pause", data.get("pause")),
                           ("addrStyle", data.get("addrStyle"))):
            if value is not None and (key != "addrStyle" or value in dec.ADDR_STYLES):
                self.setMonitorField(key, str(value))
        self._sync_monitor_interval()
        self._insert_monitor_rows(unique)
        slaves = dec.slaves_text(c["slave"] for c in unique)
        message = tr("Elenco del monitor aperto: {0} (slave {1}) da {2}").format(plural(len(unique), 'riga', 'righe'), slaves or '—', path)
        if duplicates:
            message += ", " + plural(duplicates, "riga già presente saltata", "righe già presenti saltate")
        if not skipped and not duplicates:
            self._monitor_saved = self._monitor_signature()
        self.monitorChanged.emit()
        self.log(message + (tr(", {0} scartate perché non valide").format(skipped) if skipped else ""),
                 "warning" if skipped or duplicates else "success")

    @Slot(int, int, str)
    def addMonitorFromReader(self, slave, address, regtype):
        """"Aggiungi al Monitor" dalla Lettura registri: stessa tabella e, se la
        Lettura interpreta i registri (FLOAT32…), stesso tipo e ordine."""
        kind = self._reader_fields.get("kind", "Raw")
        self.setMonitorField("slave", str(slave))
        self.setMonitorField("regtype", regtype)
        self.setMonitorField("address", dec.format_address(address, regtype, self._monitor_fields["addrStyle"]))
        if regtype not in dec.BIT_TYPES:
            self.setMonitorField("type", kind if kind in dec.MAP_TYPES else "UINT16")
            self.setMonitorField("order", self._reader_fields.get("order", "ABCD"))
        before = self._monitor_rows.count
        self.addMonitorRow()
        if self._monitor_rows.count > before:
            self.toast.emit(tr("Aggiunto al Monitor: {0}").format(request(slave, regtype, address)), "success")
