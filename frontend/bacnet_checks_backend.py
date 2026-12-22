"""BACnet → Strumenti: controllo di messa in servizio e scritture in serie da file.

La logica senza Qt sta in core/bacnet_checks.py. Il controllo legge, non scrive; i rilasci di
priorita' e le scritture da file passano dalla conferma nella pagina e scrivono una riga alla
volta, con l'esito di ognuna nel log.
"""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from core import bacnet as bn
from core import bacnet_checks as bc
from core.i18n import plural, tr

from .models import ListModel

CHECK_ROLES = ("device", "object", "short", "name", "category", "problem", "detail", "level", "priority")


class ChecksMixin:
    checksChanged = Signal()
    writesChanged = Signal()

    def _init_checks(self):
        self._check_rows = ListModel(CHECK_ROLES, self)
        self._check_all = []                # tutti i risultati, il filtro sceglie cosa si vede
        self._check_filter = ""
        self._check = {"busy": False, "text": "", "counts": {c: 0 for c in bc.CATEGORIES}, "devices": 0,
                       "objects": 0, "at": ""}
        self._writes = ListModel(("line", "label", "state", "detail"), self)
        self._write_items = []
        self._write_info = {"busy": False, "text": "", "errors": [], "file": "", "ok": 0, "failed": 0}

    # ------------------------------------------------------------------ controllo
    @Property(QObject, constant=True)
    def checkRows(self):
        return self._check_rows

    @Property("QVariantMap", notify=checksChanged)
    def checkInfo(self):
        info = dict(self._check)
        info["filter"] = self._check_filter
        info["shown"] = self._check_rows.count
        info["total"] = len(self._check_all)
        info["categories"] = [[c, tr(bc.CATEGORY_TEXT[c])] for c in bc.CATEGORIES]
        return info

    def _check_render(self):
        rows = [dict(r) for r in self._check_all if not self._check_filter or r["category"] == self._check_filter]
        self._check_rows.replace(rows)
        self.checksChanged.emit()

    @Slot(str)
    def setCheckFilter(self, category):
        self._check_filter = category if category in bc.CATEGORIES else ""
        self._check_render()

    def _check_targets(self, text):
        raw = str(text or "").strip()
        if raw:
            targets = []
            for part in raw.replace(";", ",").split(","):
                part = part.strip()
                if not part:
                    continue
                low, _dash, high = part.partition("-")
                if not low.strip().isdigit() or (high and not high.strip().isdigit()):
                    raise ValueError(tr("dispositivi \"{0}\": scrivi per esempio 1001, 2001-2010").format(raw))
                low, high = int(low), int(high or low)
                targets += [d["instance"] for d in self._devices.items if low <= d["instance"] <= high]
            if not targets:
                raise ValueError(tr("nessun dispositivo trovato con quei numeri: prima cercali in Esplora"))
            return sorted(set(targets))
        targets = [d["instance"] for d in self._devices.items if d.get("state", "ok") == "ok"]
        if not targets:
            raise ValueError(tr("nessun dispositivo: prima cerca i dispositivi in Esplora"))
        return targets

    @Slot(str)
    def runCheck(self, devices_text):
        if self._check["busy"]:
            return
        if self._state != "running":
            self._check["text"] = tr("Prima avvia BACnet dalla barra in alto")
            self.checksChanged.emit()
            return
        try:
            targets = self._check_targets(devices_text)
        except ValueError as exc:
            self._check["text"] = tr("Non riuscito: {0}").format(exc)
            self.checksChanged.emit()
            return
        self._check.update(busy=True, text=tr("Controllo di {0}…").format(plural(len(targets), "dispositivo",
                                                                                   "dispositivi")))
        self.checksChanged.emit()
        engine = self.engine

        def work():
            found, failed, objects = [], [], 0
            for number, instance in enumerate(targets, start=1):
                def progress(done, total, instance=instance, number=number):
                    self._ui(self._check_progress, tr("Dispositivo {0} di {1} ({2}): {3} di {4} letture").format(
                        number, len(targets), instance, done, total))
                try:
                    oids = engine.object_list(instance)
                    rows = bc.scan(engine, instance, oids, progress)
                except bn.BacnetError as exc:
                    failed.append((instance, exc.message))
                    continue
                except Exception as exc:          # un dispositivo strano non ferma gli altri
                    failed.append((instance, f"{type(exc).__name__}: {exc}"))
                    continue
                objects += len(rows)
                found += bc.findings(instance, rows)
            return found, failed, objects

        def done(result):
            found, failed, objects = result
            self._check_all = found
            counts = bc.summary(found)
            text = tr("{0}, {1} controllati: {2}").format(
                plural(len(targets) - len(failed), "dispositivo", "dispositivi"),
                plural(objects, "oggetto", "oggetti"),
                plural(len(found), "cosa da guardare", "cose da guardare") if found else tr("tutto a posto"))
            if failed:
                text += " · " + tr("non letti: {0}").format(", ".join(f"{i} ({m})" for i, m in failed[:5]))
            self._check.update(busy=False, text=text, counts=counts, devices=len(targets) - len(failed),
                               objects=objects, at=datetime.now().strftime("%H:%M:%S"))
            self.log(tr("BACnet: controllo dell'impianto, {0}").format(text),
                     "warning" if found or failed else "success")
            self._check_render()

        def fail(exc):
            self._check.update(busy=False, text=tr("Non riuscito: {0}").format(exc))
            self.checksChanged.emit()

        def run():
            try:
                result = work()
            except Exception as exc:
                self._ui(fail, exc)
                return
            self._ui(done, result)

        self._thread(run)

    def _check_progress(self, text):
        if self._check["busy"]:
            self._check["text"] = text
            self.checksChanged.emit()

    @Slot(QUrl)
    def exportCheck(self, url):
        path = Path(url.toLocalFile() if isinstance(url, QUrl) else str(url))
        rows = list(self._check_rows.items)

        def work():
            try:
                bc.export_csv(path, rows)
            except OSError as exc:
                self._ui(self.log, tr("CSV non salvato: {0} ({1})").format(path, exc), "error")
                return
            self._ui(self.log, tr("CSV salvato: {0} in {1}").format(plural(len(rows), "riga", "righe"), path),
                     "success")

        self._thread(work)

    @Slot(int)
    def releaseCheckPriority(self, row):
        """Rilascia (scrive null) la priorita' occupata della riga; poi la riga sparisce."""
        if not 0 <= row < self._check_rows.count:
            return
        item = dict(self._check_rows.get(row))
        if item.get("category") != "priority" or not item.get("priority"):
            return
        engine = self.engine

        def run():
            try:
                engine.write(item["device"], item["object"], "present-value", "null", item["priority"])
            except bn.BacnetError as exc:
                self._ui(self.log, tr("BACnet: {0} {1}: priorità {2} non rilasciata ({3})").format(
                    self._who(item["device"]), item["short"], item["priority"], exc.message), "error")
                return
            except Exception as exc:
                self._ui(self.log, tr("BACnet: {0} {1}: priorità {2} non rilasciata ({3})").format(
                    self._who(item["device"]), item["short"], item["priority"], exc), "error")
                return
            self._ui(self._check_released, item)

        self._thread(run)

    def _check_released(self, item):
        self.log(tr("BACnet: {0} {1}: priorità {2} rilasciata").format(self._who(item["device"]), item["short"],
                                                                       item["priority"]), "warning")
        self._check_all = [r for r in self._check_all if not (
            r["device"] == item["device"] and r["object"] == item["object"] and r["category"] == "priority"
            and r["priority"] == item["priority"])]
        self._check["counts"] = bc.summary(self._check_all)
        self._check_render()

    # ------------------------------------------------------------------ scritture da file
    @Property(QObject, constant=True)
    def writeRows(self):
        return self._writes

    @Property("QVariantMap", notify=writesChanged)
    def writeInfo(self):
        info = dict(self._write_info)
        info["count"] = len(self._write_items)
        return info

    @Slot(QUrl)
    def loadWrites(self, url):
        if self._write_info["busy"]:
            return
        path = Path(url.toLocalFile() if isinstance(url, QUrl) else str(url))

        def run():
            try:
                if path.stat().st_size > 2_000_000:
                    raise OSError(tr("file più grande di 2 MB"))
                raw = path.read_bytes()
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = raw.decode("cp1252")                # il "CSV" di Excel su Windows
            except (OSError, UnicodeDecodeError) as exc:
                self._ui(self._writes_loaded, path, [], [tr("file non letto: {0}").format(exc)])
                return
            items, errors = bc.parse_writes(text)
            self._ui(self._writes_loaded, path, items, errors)

        self._thread(run)

    def _writes_loaded(self, path, items, errors):
        self._write_items = items if not errors else []
        self._writes.replace([{"line": i["line"], "label": bc.write_label(i), "state": "", "detail": ""}
                              for i in items])
        if errors:
            text = tr("Il file ha {0}: correggilo e ricaricalo, non scrivo niente").format(
                plural(len(errors), "errore", "errori"))
        else:
            text = tr("{0} da {1}: controlla e premi Scrivi").format(
                plural(len(items), "scrittura pronta", "scritture pronte"), path.name)
        self._write_info.update(text=text, errors=errors[:20], file=path.name, ok=0, failed=0)
        self.log(tr("BACnet: scritture da file, {0}").format(text), "warning" if errors else "info")
        self.writesChanged.emit()

    @Slot()
    def clearWrites(self):
        if self._write_info["busy"]:
            return
        self._write_items = []
        self._writes.replace([])
        self._write_info.update(text="", errors=[], file="", ok=0, failed=0)
        self.writesChanged.emit()

    @Slot()
    def runWrites(self):
        if self._write_info["busy"] or not self._write_items:
            return
        if self._state != "running":
            self._write_info["text"] = tr("Prima avvia BACnet dalla barra in alto")
            self.writesChanged.emit()
            return
        items = list(self._write_items)
        engine = self.engine
        self._write_info.update(busy=True, ok=0, failed=0, text=tr("Scrittura…"))
        self.writesChanged.emit()

        def run():
            for row, item in enumerate(items):
                try:
                    engine.write(item["device"], item["object"], item["prop"], item["value"], item["priority"],
                                 item["index"])
                except bn.BacnetError as exc:
                    self._ui(self._write_done, row, item, exc.message)
                    continue
                except Exception as exc:
                    self._ui(self._write_done, row, item, f"{type(exc).__name__}: {exc}")
                    continue
                self._ui(self._write_done, row, item, "")
            self._ui(self._writes_finished)

        self._thread(run)

    def _write_done(self, row, item, error):
        if error:
            self._write_info["failed"] += 1
            self._writes.update(row, {"state": "error", "detail": error})
            self.log(tr("BACnet: {0} non scritto ({1})").format(bc.write_label(item), error), "error")
        else:
            self._write_info["ok"] += 1
            self._writes.update(row, {"state": "ok", "detail": tr("scritto")})
            self.log(tr("BACnet: {0} scritto").format(bc.write_label(item)), "warning")
        self._write_info["text"] = tr("Scritte {0} di {1}").format(
            self._write_info["ok"] + self._write_info["failed"], len(self._write_items))
        self.writesChanged.emit()

    def _writes_finished(self):
        ok, failed = self._write_info["ok"], self._write_info["failed"]
        self._write_info.update(busy=False, text=tr("Fatto: {0} scritte, {1} non riuscite").format(ok, failed))
        self.writesChanged.emit()
