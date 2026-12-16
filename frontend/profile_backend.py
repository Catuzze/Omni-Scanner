"""Mappa di decodifica, persistenza dei profili e formati di esportazione."""
import csv
import json
import math

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from core import decoding as dec
from core import ebo
from core.documenti import save_json
from core.edizione import CURRENT as EDITION, NAME
from core.i18n import plural, tr
from .modbus_common import finite, map_entry_text, map_offset_tag


class ProfileMixin:
    decodeChanged = Signal()

    # =================================================================
    # mappa di decodifica multi-tipo e profili device
    # =================================================================
    def _decode_signature(self):
        return json.dumps([{k: v for k, v in e.items() if k != "id"}
                           for e in self._decode_map], sort_keys=True)

    @Property(bool, notify=decodeChanged)
    def decodeDirty(self):
        return self._decode_signature() != self._decode_saved

    @Property(QObject, constant=True)
    def decodeMap(self):
        return self._decode_model

    @Property("QVariantMap", notify=decodeChanged)
    def decodeFields(self):
        return self._decode_fields

    @Property(str, notify=decodeChanged)
    def decodeError(self):
        return self._decode_error

    @Property("QVariantList", constant=True)
    def mapTypes(self):
        return dec.MAP_TYPES

    @Slot(str, str)
    def setDecodeField(self, key, value):
        if self._decode_fields.get(key) == value:
            return
        self._decode_fields[key] = value
        self._decode_error = ""
        self.decodeChanged.emit()

    def _map_notation(self):
        """Tabella e notazione degli indirizzi della mappa: le stesse della
        tabella dei registri, cosi' l'indirizzo si scrive come lo si vede."""
        spec, f = self._last_spec, self._reader_fields
        regtype = spec["regtype"] if spec else f.get("regtype", "Holding Registers")
        return regtype, f.get("addrStyle", dec.ADDR_STYLE_RAW)

    @Slot()
    def addDecodeEntry(self):
        f = self._decode_fields
        regtype, style = self._map_notation()
        try:
            address = dec.parse_address(f["address"], regtype, style)
        except ValueError as exc:
            self._decode_error = tr("Indirizzo ({0}, come nella tabella): {1}").format(style, exc)
            self.decodeChanged.emit()
            return
        kind = f["type"] if f["type"] in dec.MAP_TYPES else "UINT16"
        bitfield = kind == "BITFIELD"
        scale, offset, unit = 1.0, 0.0, ""
        decimals = None if bitfield else dec.parse_decimals(f.get("decimals"))
        if not bitfield:
            try:
                scale = finite(str(f["scale"] or "1").replace(",", "."))
                offset = finite(str(f["offset"] or "0").replace(",", "."))
            except ValueError:
                self._decode_error = tr("Gain e offset: valori numerici richiesti (NaN e infinito non valgono)")
                self.decodeChanged.emit()
                return
            unit = str(f["unit"]).strip()
        self._decode_error = ""
        self._decode_seq += 1
        entry = {
            "id": f"dm{self._decode_seq}", "address": address, "type": kind,
            "order": f["order"] if dec.MAP_TYPE_REGS[kind] > 1 else "ABCD",
            "label": str(f["label"]).strip() or f"@{address} {kind}",
            "scale": scale, "offset": offset, "unit": unit,
        }
        if decimals is not None:            # solo se scelti: senza, automatici
            entry["decimals"] = decimals
        self._decode_map.append(entry)
        self._decode_fields["label"] = ""   # pronto per la voce successiva
        self.log(tr("Mappa: aggiunto \"{0}\" ({1}){2}").format(dec.map_display_label(entry['label']), map_entry_text(entry, regtype, style), map_offset_tag(entry, style)))
        self._render_decode_map()
        self.decodeChanged.emit()

    @Slot(int)
    def removeDecodeEntry(self, row):
        if not 0 <= row < len(self._decode_map):
            return
        removed = self._decode_map.pop(row)
        self._render_decode_map()
        regtype, style = self._map_notation()
        self.log(tr("Mappa: rimosso \"{0}\" ({1}){2}").format(dec.map_display_label(removed['label']), map_entry_text(removed, regtype, style), map_offset_tag(removed, style)))

    @Slot()
    def clearDecodeMap(self):
        if not self._decode_map:
            return
        removed = len(self._decode_map)
        self._decode_map = []
        self._render_decode_map()
        self.log(tr("Mappa svuotata ({0})").format(plural(removed, 'voce rimossa', 'voci rimosse')))

    @Slot(int)
    def addDecodeFromReader(self, row):
        """"Aggiungi alla mappa" dal menu contestuale della tabella registri."""
        item = self._registers.get(row)
        if not item:
            return
        self.setDecodeField("address", str(item.get("address", item.get("offset", 0))))   # come a video
        self.addDecodeEntry()
        self.toast.emit(tr("Aggiunto alla mappa: registro {0}").format(item.get('address')), "success")

    def _render_decode_map(self):
        spec = self._last_spec
        base = spec["address"] if spec else 0
        regtype, style = self._map_notation()
        self._decode_model.replace([{
            "id": entry["id"],
            "label": dec.map_display_label(entry["label"]),
            "addressText": dec.format_address(entry["address"], regtype, style) + (f" · {entry['order']}"
                                                    if dec.MAP_TYPE_REGS[entry["type"]] > 1 else ""),
            "typeName": entry["type"],
            "scalingText": self._map_scaling_note(entry),
            "valueText": dec.decode_map_value(entry, self._last_values, base, regtype),
            "valueFull": dec.decode_map_value(entry, self._last_values, base, regtype, full=True),
        } for entry in self._decode_map])
        for i, row in enumerate(self._registers.items):
            label = self._reader_map_label(row["offset"])
            if row.get("mapLabel") != label:
                self._registers.update(i, {"mapLabel": label})
        self.decodeChanged.emit()

    @staticmethod
    def _map_scaling_note(entry):
        """Scala e unita' sotto la voce, con i decimali se scelti: '×0.1 °C · 1 decimale'."""
        text = dec.map_scaling_text(entry)
        decimals = dec.parse_decimals(entry.get("decimals"))
        if decimals is None:
            return text
        digits = plural(decimals, "decimale", "decimali")
        return digits if text == "—" else f"{text} · {digits}"

    @Slot(QUrl)
    def saveDecodeProfile(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not self._decode_map:
            self.log(tr("Profilo non salvato: la mappa è vuota"), "warning")
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        profile = {"format": EDITION.file_format("device-profile"), "version": 1,
                   "entries": [dict(entry) for entry in self._decode_map]}
        try:
            save_json(path, profile)
            self._decode_saved = self._decode_signature()
            self.decodeChanged.emit()
            self.log(tr("Profilo salvato: {0} in {1}").format(plural(len(self._decode_map), 'voce', 'voci'), path), "success")
        except OSError as exc:
            self.log(tr("Profilo non salvato: {0} ({1})").format(path, exc), "error")

    @staticmethod
    def _profile_extras(raw):
        """7.18: i campi in piu' di una voce che viene dall'assistente (funzione, fonte nel manuale,
        accesso, range, categoria, nota): restano nel profilo salvato e ricaricato. Quelli di forma
        sbagliata si lasciano fuori in silenzio, la voce resta buona."""
        extras = {}
        if raw.get("function") in (3, 4):
            extras["function"] = raw["function"]
        source = raw.get("source")
        if isinstance(source, dict):
            page, reference = source.get("page"), source.get("reference")
            page = page if isinstance(page, int) and not isinstance(page, bool) else None
            reference = str(reference)[:120] if reference not in (None, "") else None
            if page is not None or reference:
                extras["source"] = {"page": page, "reference": reference}
        for key in ("original_address", "access", "category", "note"):
            if isinstance(raw.get(key), str) and raw[key]:
                extras[key] = raw[key][:300]
        for key in ("plausible_min", "plausible_max"):
            value = raw.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                extras[key] = value
        return extras

    @staticmethod
    def _read_profile_entries(path):
        """Le voci di un profilo .json -> (voci valide, quante scartate).
        ValueError, con il motivo, se il file non si legge o non e' un profilo."""
        try:
            with open(path, encoding="utf-8") as stream:
                profile = json.load(stream)
        except (OSError, ValueError) as exc:
            raise ValueError(tr("{0} non leggibile ({1})").format(path, exc)) from None
        entries = profile.get("entries") if isinstance(profile, dict) else None
        if not isinstance(entries, list):
            raise ValueError(tr("{0} non è un profilo di {app}").format(path, app=NAME))
        loaded, skipped = [], 0
        for raw in entries:
            try:
                kind = str(raw["type"])
                address = int(raw["address"])
                order = str(raw.get("order", "ABCD")).strip().upper()
                if kind not in dec.MAP_TYPES or not 0 <= address <= 65536 - dec.MAP_TYPE_REGS[kind]:
                    raise ValueError(kind)
                if order not in dec.BYTE_ORDERS:     # BUGFIX: "XXXX" passava e decodificava ERR
                    raise ValueError(order)
                entry = {
                    "address": address,
                    "type": kind,
                    "order": order,
                    "label": str(raw.get("label", "")) or f"@{address} {kind}",
                    "scale": finite(raw.get("scale", 1.0)),
                    "offset": finite(raw.get("offset", 0.0)),
                    "unit": str(raw.get("unit", "")),
                }
                decimals = dec.parse_decimals(raw.get("decimals"))
                if decimals is not None and kind != "BITFIELD":     # 7.18.1
                    entry["decimals"] = decimals
                entry.update(ProfileMixin._profile_extras(raw))
                loaded.append(entry)
            except (KeyError, TypeError, ValueError, OverflowError):
                skipped += 1
        return loaded, skipped

    @Slot(QUrl)
    def loadDecodeProfile(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        try:
            entries, skipped = self._read_profile_entries(path)
        except ValueError as exc:
            self.log(tr("Profilo non caricato: {0}").format(exc), "error")
            return
        if not entries:     # 7.18.2: come per il Monitor (BS-03), la mappa aperta non si perde
            self.log(tr("Profilo non caricato: in {0} non c'è nessuna voce valida; la mappa aperta resta com'era").format(path), "error")
            return
        loaded = []
        for entry in entries:
            self._decode_seq += 1
            loaded.append(dict(entry, id=f"dm{self._decode_seq}"))
        self._decode_map = loaded
        if not skipped:
            self._decode_saved = self._decode_signature()
        self._render_decode_map()
        message = tr("Profilo caricato: {0} da {1}").format(plural(len(loaded), 'voce', 'voci'), path)
        self.log(message + (tr(", {0} scartate perché non valide").format(skipped) if skipped else ""),
                 "warning" if skipped else "success")

    @Slot(QUrl)
    def exportDecodeCsv(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not self._decode_map:
            self.log(tr("CSV della mappa non salvato: la mappa è vuota"), "warning")
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(["Etichetta", tr("Indirizzo"), tr("Tipo"), "Ordine", "Scaling", tr("Valore")])
                for entry, row in zip(self._decode_map, self._decode_model.items):
                    # tutte le cifre: i decimali sono solo per la vista
                    writer.writerow([entry["label"], entry["address"], entry["type"],
                                     entry["order"], dec.map_scaling_text(entry), row["valueFull"]])
            self.log(tr("CSV della mappa salvato: {0} in {1}").format(plural(len(self._decode_map), 'voce', 'voci'), path), "success")
        except OSError as exc:
            self.log(tr("CSV della mappa non salvato: {0} ({1})").format(path, exc), "error")

    @Property(str, notify=decodeChanged)
    def lmManufacturer(self):
        return self._settings.value("lm/manufacturer", "")

    @Property(str, notify=decodeChanged)
    def lmTable(self):
        """Tabella proposta per il profilo: quella dei dati mostrati, se è di registri."""
        shown = self._last_spec["regtype"] if self._last_spec else self._reader_fields["regtype"]
        return shown if shown in dec.LM_TABLES else "Holding Registers"

    @Slot(QUrl, str, str, str)
    def exportLogicMachine(self, url, regtype, manufacturer, description):
        """Mappa di decodifica -> profilo Modbus LogicMachine (.json)."""
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not self._decode_map:
            self.log(tr("Profilo LogicMachine non salvato: la mappa è vuota"), "warning")
            return
        if regtype not in dec.LM_TABLES:
            self.log(tr("Profilo LogicMachine non salvato: tabella {0} non ammessa (solo Holding o Input Registers)").format(regtype), "error")
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        profile, downgraded = dec.logicmachine_profile(self._decode_map, regtype, manufacturer, description)
        try:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(profile, stream, ensure_ascii=False, indent=2)
        except OSError as exc:
            self.log(tr("Profilo LogicMachine non salvato: {0} ({1})").format(path, exc), "error")
            return
        self._settings.setValue("lm/manufacturer", manufacturer.strip())
        self.decodeChanged.emit()
        self.log(tr("Profilo LogicMachine salvato: {0} ({1}), produttore \"{2}\", modello \"{3}\", in {4}").format(plural(len(profile['mapping']), 'punto', 'punti'), regtype, profile['manufacturer'], profile['description'], path),
                 "success")
        if downgraded:
            verb = tr("esportato") if len(downgraded) == 1 else tr("esportati")
            self.log(tr("Profilo LogicMachine: {0} {1} come int64/float32, perché LogicMachine non gestisce uint64 e "
                        "float64").format(', '.join(downgraded), verb), "warning")

    # 7.22: esportazione per EBO (core/ebo.py). Versione, server e tipo di dispositivo si
    # ricordano; slave, IP e porta partono da quelli della connessione di adesso.
    @Property("QVariantMap", notify=decodeChanged)
    def eboSettings(self):
        mode = str(self._settings.value("conn/mode", "TCP"))
        slave = self._last_spec["slave"] if self._last_spec else self._reader_fields.get("slave", "1")
        return {
            "family": self._settings.value("ebo/family", "tcp" if mode == "TCP" else "rtu"),
            "version": self._settings.value("ebo/version", ebo.DEFAULT_VERSION),
            "server": self._settings.value("ebo/server", ""),
            "outputs": str(self._settings.value("ebo/outputs", "false")).lower() == "true",
            "slave": str(slave),
            "ip": str(self._settings.value("conn/host", "")),
            "port": str(self._settings.value("conn/port", "502")),
            "table": self.lmTable,
        }

    @Slot("QVariantMap", result=str)
    def checkEbo(self, settings):
        """Il primo campo che non va (per il dialogo, prima di chiedere il file), o ""."""
        return ebo.check_settings(dict(settings))

    @Slot(QUrl, str, "QVariantMap")
    def exportEbo(self, url, regtype, settings):
        """Mappa di decodifica -> file XML da importare in EBO."""
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        settings = dict(settings)
        if not self._decode_map:
            self.log(tr("File EBO non salvato: la mappa è vuota"), "warning")
            return
        try:
            text, skipped, count = ebo.export(self._decode_map, regtype, settings)
        except ValueError as exc:
            self.log(tr("File EBO non salvato: {0}").format(exc), "error")
            return
        if not count:
            self.log(tr("File EBO non salvato: nessuna voce si può esportare"), "error")
        else:
            if not path.lower().endswith(".xml"):
                path += ".xml"
            try:
                with open(path, "w", encoding="utf-8", newline="") as stream:
                    stream.write(text)
            except OSError as exc:
                self.log(tr("File EBO non salvato: {0} ({1})").format(path, exc), "error")
                return
            for key in ("family", "version", "server"):
                self._settings.setValue("ebo/" + key, str(settings[key]).strip())
            self._settings.setValue("ebo/outputs", "true" if settings.get("outputs") else "false")
            self.decodeChanged.emit()
            family = {"tcp": tr("Modbus TCP"), "rtu": tr("seriale"), "mpx": tr("seriale MPX")}[settings["family"]]
            self.log(tr("File EBO salvato: {0} ({1}), dispositivo \"{2}\" {3}, slave {4}, versione {5}, in {6}")
                     .format(plural(count, 'punto', 'punti'), regtype, settings["name"].strip(), family,
                             settings["slave"], settings["version"].strip(), path), "success")
        for label, reason in skipped:
            self.log(tr("File EBO: {0} non esportata, {1}").format(label, reason), "warning")
