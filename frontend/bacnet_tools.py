"""Strumenti BACnet, comandi, BBMD e trasferimento dei file."""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from core import bacnet as bn
from core import bacnet_bvll as bvll
from core.i18n import plural, tr


def _duration(seconds):
    seconds = int(round(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600} h {seconds % 3600 // 60} min"
    if seconds >= 60:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds} s"


class ToolsMixin:
    toolsChanged = Signal()
    bbmdChanged = Signal()

    # =================================================================
    # strumenti: comandi al dispositivo, Who-Has, router, BBMD, file
    # =================================================================
    @Property("QVariantMap", notify=toolsChanged)
    def toolText(self):
        return self._tool_text

    @Property("QVariantList", notify=toolsChanged)
    def toolBusy(self):
        return sorted(self._tool_busy)

    @Property(QObject, constant=True)
    def whoHasResults(self):
        return self._who_has

    @Property(QObject, constant=True)
    def routers(self):
        return self._routers

    @Property(QObject, constant=True)
    def bdt(self):
        return self._bdt

    @Property(QObject, constant=True)
    def fdt(self):
        return self._fdt

    @Property("QVariantMap", notify=bbmdChanged)
    def bbmdInfo(self):
        return self._bbmd

    def _tool(self, name, text, fn, done=None, level_ok="success", need_running=True):
        """Lancia uno strumento in un thread; il risultato va in toolText[name] e nel log."""
        if need_running and self._state != "running":
            self._tool_text[name] = tr("Prima avvia BACnet dalla barra in alto")
            self.toolsChanged.emit()
            return
        if name in self._tool_busy:
            return
        self._tool_busy.add(name)
        self._tool_text[name] = text
        self.toolsChanged.emit()

        def work():
            try:
                result = fn()
            except (bn.BacnetError, bvll.BvllError) as exc:
                self._ui(self._tool_done, name, False, exc.message, None, done, level_ok)
                return
            except Exception as exc:
                self._ui(self._tool_done, name, False, tr("errore interno {0}: {1}").format(type(exc).__name__, exc), None, done,
                         level_ok)
                return
            self._ui(self._tool_done, name, True, "", result, done, level_ok)

        self._thread(work)

    def _tool_done(self, name, ok, error, result, done, level_ok):
        self._tool_busy.discard(name)
        if ok:
            message = done(result) if done else str(result)
            self._tool_text[name] = message
            self.log(f"BACnet: {message}", level_ok)
        else:
            self._tool_text[name] = tr("Non riuscito: {0}").format(error)
            self.log(tr("BACnet: {0}: non riuscito ({1})").format(name, error), "error")
        self.toolsChanged.emit()

    def _target(self, text):
        """L'istanza scritta nel campo dello strumento, o il dispositivo aperto."""
        raw = str(text or "").strip()
        if raw:
            return int(raw)
        if self._device >= 0:
            return self._device
        raise ValueError(tr("scrivi l'istanza del dispositivo, o aprine uno in Esplora"))

    def _target_or_log(self, name, text):
        try:
            return self._target(text)
        except ValueError as exc:
            self._tool_text[name] = tr("Non riuscito: {0}").format(exc)
            self.toolsChanged.emit()
            return None

    @Slot(str)
    def readDeviceTime(self, device):
        instance = self._target_or_log("time", device)
        if instance is None:
            return

        def done(result):
            text, diff = result
            if diff is None:
                return f"{self._who(instance)}: {text}"
            if abs(diff) < 2:
                return tr("{0}: {1} (allineato al PC)").format(self._who(instance), text)
            return tr("{0}: {1} ({2} di {3} rispetto al PC)").format(self._who(instance), text, tr('avanti') if diff > 0 else tr('indietro'), _duration(abs(diff)))

        self._tool("time", tr("Lettura dell'ora di {0}…").format(self._who(instance)), lambda: self.engine.device_time(instance), done)

    @Slot(str, bool, bool)
    def timeSync(self, device, utc, broadcast):
        instance = None if broadcast else self._target_or_log("time", device)
        if instance is None and not broadcast:
            return
        who = tr("tutti i dispositivi (broadcast)") if broadcast else self._who(instance)
        kind = "UTCTimeSynchronization" if utc else "TimeSynchronization"
        self._tool("time", f"{kind} a {who}…", lambda: self.engine.time_sync(instance, utc),
                   lambda _: tr("{0} mandata a {1} con l'ora del PC ({2:%d/%m/%Y %H:%M:%S})").format(kind, who, datetime.now()))

    @Slot(str, str, str)
    def reinitialize(self, device, state, password):
        instance = self._target_or_log("reinit", device)
        if instance is None:
            return
        names = {"coldstart": "riavvio a freddo", "warmstart": "riavvio a caldo"}
        self._tool("reinit", f"ReinitializeDevice ({state}) a {self._who(instance)}…",
                   lambda: self.engine.reinitialize(instance, state, password),
                   lambda _: tr("{0}: {1} accettato").format(self._who(instance), names.get(state, state)), "warning")

    # --- 7.13.4: cambiare il Device ID (object-identifier dell'oggetto Device)
    DEVICE_ID_MAX = 4194302                      # 4194303 e' il "qualunque" del Who-Is

    def _device_id_refused(self, text):
        self._tool_text["devid"] = tr("Non riuscito: {0}").format(text)
        self.toolsChanged.emit()

    @Slot(str, str)
    def changeDeviceId(self, device, new_id):
        """Il dispositivo prende il numero nuovo, se lo permette. Prima: numero valido e nessun altro
        dispositivo che risponde gia' con quel numero (in BACnet va unico). Dopo: lo si cerca con il
        numero nuovo, il vecchio esce dall'albero e il nuovo si apre."""
        instance = self._target_or_log("devid", device)
        if instance is None:
            return
        try:
            new = int(str(new_id).strip())
            if not 0 <= new <= self.DEVICE_ID_MAX:
                raise ValueError
        except ValueError:
            self._device_id_refused(tr("il Device ID è un numero da 0 a {0}").format(self.DEVICE_ID_MAX))
            return
        if new == instance:
            self._device_id_refused(tr("device,{0} ha già questo numero").format(new))
            return
        if any(d["instance"] == new for d in self._devices.items):
            self._device_id_refused(tr("device,{0} è già un dispositivo trovato: in BACnet il numero deve essere "
                                       "unico").format(new))
            return
        name = self._device_name(instance)
        try:
            wait = max(1.0, float(str(self._fields["whoWait"]).replace(",", ".")))
        except ValueError:
            wait = 3.0

        def work():
            if self.engine.who_is(new, new, None, wait):
                raise bn.BacnetError("value", tr("risponde già un dispositivo come device,{0}: in BACnet il numero "
                                                 "deve essere unico").format(new))
            try:
                self.engine.write(instance, f"device,{instance}", "object-identifier", f"device,{new}")
            except bn.BacnetError as exc:
                if exc.reason in ("write-access-denied", "service-request-denied", "password-failure"):
                    raise bn.BacnetError(exc.category, tr("il dispositivo non permette di cambiare il Device ID "
                                                          "dall'esterno ({0}); di solito si cambia con il suo programma "
                                                          "di configurazione").format(exc.message), exc.reason) from None
                raise
            found = []
            for _ in range(2):                   # alcuni ci mettono un attimo a prendere il numero
                found = self.engine.who_is(new, new, None, wait)
                if found:
                    break
            if not found:
                if self.engine.who_is(instance, instance, None, wait):
                    raise bn.BacnetError("value", tr("device,{0} ha accettato la scrittura ma risponde ancora con il "
                                                     "numero vecchio: forse serve un riavvio (qui sopra)").format(instance))
                raise bn.BacnetError("value", tr("dopo la scrittura device,{0} non risponde né come device,{1} né con "
                                                 "il numero vecchio: forse si sta riavviando, cercalo di nuovo fra "
                                                 "poco").format(instance, new))
            try:
                details = self.engine.device_details(new)
            except bn.BacnetError:
                details = None
            return found[0], details

        def done(result):
            device_found, details = result
            self.forgetDevice(instance)
            self._discovered(self._discovery_generation, [device_found], "")
            if details is not None:
                self._device_details(self._discovery_generation, new, details, "")
            self.selectNode(f"dev:{new}")
            return tr("Device ID cambiato: device,{0} → device,{1}{2}").format(
                instance, new, f" («{name}»)" if name else "")

        self._tool("devid", tr("Device ID di device,{0} → device,{1}: controllo che il numero sia libero…")
                   .format(instance, new), work, done, "warning")

    @Slot(str, str, str, str)
    def communicationControl(self, device, state, minutes, password):
        instance = self._target_or_log("dcc", device)
        if instance is None:
            return
        try:
            duration = int(minutes) if str(minutes).strip() else 0
            if not 0 <= duration <= 65535:
                raise ValueError
        except ValueError:
            self._tool_text["dcc"] = tr("Non riuscito: durata in minuti da 0 a 65535 (0 = finché non si riattiva)")
            self.toolsChanged.emit()
            return
        names = {"enable": tr("comunicazione riattivata"), "disable": tr("comunicazione disattivata"),
                 "disable-initiation": tr("iniziativa disattivata (risponde ma non manda niente da solo)")}
        span = tr(" per {0} min").format(duration) if duration and state != "enable" else ""
        self._tool("dcc", f"DeviceCommunicationControl ({state}) a {self._who(instance)}…",
                   lambda: self.engine.communication_control(instance, state, duration, password),
                   lambda _: f"{self._who(instance)}: {names.get(state, state)}{span}", "warning")

    @Slot()
    def whoHas(self):
        raw = self._fields["whoHasText"].strip()
        if not raw:
            self._tool_text["whohas"] = tr("Scrivi il nome dell'oggetto oppure tipo e istanza (per esempio AI 1)")
            self.toolsChanged.emit()
            return
        try:
            oid = bn.parse_object(raw)
            name = None
        except ValueError:
            oid, name = None, raw
        try:
            wait = float(str(self._fields["whoWait"]).replace(",", "."))
        except ValueError:
            wait = 3.0

        def done(rows):
            virtual = "mstp" if self.engine.mode == "mstp" else self.engine.mode == "virtual"
            self._who_has.replace([dict(r, address=self._address_text(r["address"], r["network"], virtual))
                                   for r in rows])
            target = f"\"{name}\"" if name else bn.object_text(oid)
            return f"Who-Has {target}: " + (plural(len(rows), "risposta", "risposte") if rows else tr("nessuno lo ha"))

        self._who_has.replace([])
        self._tool("whohas", tr("Who-Has in corso, attesa {0:g} s…").format(wait),
                   lambda: self.engine.who_has(name=name, oid=oid, wait_s=wait), done)

    @Slot()
    def findRouters(self):
        def done(rows):
            virtual = self.engine.mode == "virtual"
            self._routers.replace([{"address": (tr("MAC {0} (virtuale)").format(r['address']) if virtual
                                                else tr("MAC {0}").format(r['address']) if self.engine.mode == "mstp"
                                                else r["address"]),
                                    "networks": ", ".join(str(n) for n in r["networks"])} for r in rows])
            if not rows:
                return tr("Nessun router BACnet ha risposto (Who-Is-Router-To-Network)")
            nets = sorted({n for r in rows for n in r["networks"]})
            return tr("{0}, reti raggiungibili: {1}").format(plural(len(rows), 'router', 'router'),
                                                            ", ".join(str(n) for n in nets))

        self._routers.replace([])
        self._tool("routers", "Who-Is-Router-To-Network…", lambda: self.engine.routers(), done)

    # --- BBMD (7.5): le tabelle stanno insieme al BBMD da cui vengono. Si
    # leggono BDT e FDT ciascuna per conto suo; la BDT si cambia in una copia
    # (aggiungi, togli) e si scrive tutta insieme, solo sul BBMD appena letto.
    @staticmethod
    def _bbmd_empty():
        return {"target": "", "readAt": "", "bdt": "idle", "bdtText": "", "fdt": "idle", "fdtText": "",
                "editing": False, "changes": "", "busy": ""}

    def _bbmd_target(self):
        """L'indirizzo scritto nella pagina, altrimenti quello della barra: 'IP:porta', o "" se non valido."""
        text = self._fields["bbmdAddress"].strip() or self._fields["bbmd"].strip()
        try:
            return bvll.endpoint(text) if text else ""
        except bvll.BvllError:
            return ""

    def _bbmd_target_changed(self):
        if self._bbmd["target"] and self._bbmd["target"] != self._bbmd_target() and not self._bbmd["busy"]:
            self._bbmd_reset()

    def _bbmd_reset(self):
        self._bdt_read, self._bdt_draft, self._fdt_read = [], [], []
        self._bbmd = self._bbmd_empty()
        self._render_bbmd()

    def _bvll_fallback_port(self):
        """La 47808 per la seconda prova, se non la tiene gia' l'app (BACnet o simulatore)."""
        mine = []
        if self._state == "running" and self.engine.mode == "ip":
            mine.append(self._fields["port"].strip())
        mine += [d["port"].strip() for d in self._sim_devices if d["id"] in self._sims and d["kind"] != "routed"]
        return None if str(bn.BACNET_PORT) in mine else bn.BACNET_PORT

    def _own_endpoint(self):
        if self._state != "running" or self.engine.mode != "ip":
            return ""
        return f"{self._fields['interface'].split('/')[0]}:{self._fields['port'].strip()}"

    def _render_bbmd(self):
        info, target = self._bbmd, self._bbmd["target"]
        rows = self._bdt_draft if info["editing"] else self._bdt_read
        before = {(r["address"], r["mask"]) for r in self._bdt_read}
        items = []
        for r in rows:
            note = [tr("questo BBMD")] if r["address"] == target else []
            if info["editing"] and (r["address"], r["mask"]) not in before:
                note.append(tr("da scrivere"))
            items.append({"address": r["address"], "mask": r["mask"],
                          "forward": bvll.forwarding(r["address"], r["mask"]), "note": " · ".join(note)})
        self._bdt.replace(items)
        own = self._own_endpoint()
        self._fdt.replace([{"address": r["address"], "ttl": f"{r['ttl']} s",
                            "remaining": bvll.remaining_text(r["remaining"]),
                            "note": tr("questo PC") if r["address"] == own else ""} for r in self._fdt_read])
        if info["editing"]:
            after = {(r["address"], r["mask"]) for r in self._bdt_draft}
            added, removed = len(after - before), len(before - after)
            info["changes"] = (tr("Da scrivere nel BBMD: {0}, {1}").format(
                plural(added, "voce aggiunta", "voci aggiunte"), plural(removed, "voce tolta", "voci tolte"))
                if added or removed else tr("Nessuna modifica ancora"))
        else:
            info["changes"] = ""
        self._bbmd = dict(info)
        self.bbmdChanged.emit()

    def _bbmd_start(self, busy, text):
        """Un'operazione alla volta sul BBMD. False (con il motivo) se non si puo'."""
        if self._bbmd["busy"]:
            return False
        if not self._bbmd_target():
            raw = self._fields["bbmdAddress"].strip() or self._fields["bbmd"].strip()
            self._tool_text["bbmd"] = (tr("Non riuscito: indirizzo del BBMD \"{0}\" non valido: scrivi per esempio "
                                          "192.168.1.1 oppure 192.168.1.1:47808").format(raw) if raw else
                                       tr("Scrivi l'indirizzo del BBMD (per esempio 192.168.1.1)"))
            self.toolsChanged.emit()
            return False
        self._bbmd["busy"] = busy
        self._tool_text["bbmd"] = text
        self._render_bbmd()
        self.toolsChanged.emit()
        return True

    def _bbmd_finish(self, message, level):
        self._bbmd["busy"] = ""
        self._tool_text["bbmd"] = message
        self.log(f"BACnet: {message}", level)
        self._render_bbmd()
        self._bbmd_target_changed()           # l'indirizzo e' cambiato mentre lavorava
        self.toolsChanged.emit()

    def _bbmd_run(self, work, done, fail):
        """work() nel thread; done(risultato) o fail(BvllError) nel thread della UI."""
        def run():
            try:
                result = work()
            except bvll.BvllError as exc:
                self._ui(fail, exc)
                return
            except Exception as exc:
                self._ui(fail, bvll.BvllError(tr("errore interno {0}: {1}").format(type(exc).__name__, exc)))
                return
            self._ui(done, result)

        self._thread(run)

    @Slot()
    def readBbmd(self):
        target = self._bbmd_target()
        if not self._bbmd_start("read", tr("Lettura delle tabelle del BBMD {0}…").format(target)):
            return
        self._bdt_read, self._bdt_draft, self._fdt_read = [], [], []
        self._bbmd.update(target=target, readAt="", bdt="reading", bdtText="", fdt="reading", fdtText="",
                          editing=False)
        self._render_bbmd()
        timeout = max(1.0, self.engine.timeout_s * 2)
        fallback = self._bvll_fallback_port()

        def work():
            out = {}
            for name, reader in (("bdt", bvll.read_bdt), ("fdt", bvll.read_fdt)):
                silent = out.get("bdt") if isinstance(out.get("bdt"), bvll.BvllError) else None
                if silent is not None and silent.category in ("timeout", "connection"):
                    out[name] = silent            # se tace per la BDT, tace anche per la FDT
                    continue
                try:
                    out[name] = reader(target, timeout, fallback_port=fallback)
                except bvll.BvllError as exc:
                    out[name] = exc
            return out

        def done(out):
            if self._bbmd["target"] != target:
                return
            self._bbmd["readAt"] = f"{datetime.now():%H:%M:%S}"
            parts = []
            for name, label in (("bdt", "BDT"), ("fdt", "FDT")):
                value = out[name]
                if isinstance(value, bvll.BvllError):
                    self._bbmd[name], self._bbmd[name + "Text"] = "error", value.message
                    continue
                if name == "bdt":
                    self._bdt_read = value
                else:
                    self._fdt_read = value
                self._bbmd[name] = "ok"
                self._bbmd[name + "Text"] = plural(len(value), "voce", "voci")
                parts.append(f"{label} {plural(len(value), 'voce', 'voci')}")
            errors = [out[n] for n in ("bdt", "fdt") if isinstance(out[n], bvll.BvllError)]
            if len(errors) == 2 and errors[0] is errors[1]:
                message, level = tr("BBMD {0}: {1}").format(target, errors[0].message), "error"
            elif errors:
                parts += [tr("{0} rifiutata").format(n.upper()) for n in ("bdt", "fdt")
                          if isinstance(out[n], bvll.BvllError)]
                message, level = tr("BBMD {0}: {1}").format(target, ", ".join(parts)), "warning"
            else:
                message, level = tr("BBMD {0}: {1}").format(target, ", ".join(parts)), "success"
            self._bbmd_finish(message, level)

        def fail(exc):
            if self._bbmd["target"] != target:
                return
            self._bbmd.update(bdt="error", bdtText=exc.message, fdt="error", fdtText=exc.message)
            self._bbmd_finish(tr("BBMD {0}: {1}").format(target, exc.message), "error")

        self._bbmd_run(work, done, fail)

    @Slot()
    def editBdt(self):
        if self._bbmd["bdt"] != "ok" or self._bbmd["busy"] or self._bbmd["target"] != self._bbmd_target():
            return
        self._bdt_draft = [dict(r) for r in self._bdt_read]
        self._bbmd["editing"] = True
        self._render_bbmd()

    @Slot()
    def cancelBdt(self):
        if self._bbmd["editing"] and not self._bbmd["busy"]:
            self._bdt_draft = []
            self._bbmd["editing"] = False
            self._render_bbmd()

    @Slot(str, str, result=str)
    def addBdtEntry(self, address, mask):
        """Aggiunge una voce alla copia in modifica. Il motivo se non va, "" se e' aggiunta."""
        if not self._bbmd["editing"]:
            return tr("Prima premi Modifica")
        try:
            row = bvll.check_entry(address, mask)
        except bvll.BvllError as exc:
            return exc.message
        if any(r["address"] == row["address"] for r in self._bdt_draft):
            return tr("{0} è già nella tabella").format(row["address"])
        self._bdt_draft.append(row)
        self._render_bbmd()
        return ""

    @Slot(int)
    def removeBdtEntry(self, row):
        if self._bbmd["editing"] and 0 <= row < len(self._bdt_draft):
            del self._bdt_draft[row]
            self._render_bbmd()

    @Slot(result="QVariantMap")
    def bdtReview(self):
        """Per la conferma prima di scrivere: la tabella che il BBMD avra', e se manca lui stesso."""
        target = self._bbmd["target"]
        lines = "\n".join(f"{r['address']}  {r['mask']}" for r in self._bdt_draft) or tr("(tabella vuota)")
        missing = bool(self._bdt_draft) and not any(r["address"] == target for r in self._bdt_draft)
        return {"title": tr("Scrivere la BDT nel BBMD {0}?").format(target),
                "text": tr("La tabella diventa di {0}:").format(plural(len(self._bdt_draft), "voce", "voci"))
                + "\n" + lines
                + ("\n\n" + tr("Attenzione: manca questo BBMD ({0}). Di solito ogni BBMD ha nella BDT anche sé "
                                 "stesso, e le tabelle di tutti i BBMD dell'impianto sono uguali.").format(target)
                   if missing else "")
                + ("\n\n" + tr("Attenzione: con la tabella vuota il BBMD non inoltra più i broadcast alle altre "
                                 "sottoreti.") if not self._bdt_draft else "")
                + "\n\n" + tr("Molti BBMD accettano la BDT solo dal loro programma: in quel caso rispondono con un "
                                "rifiuto e non cambia niente.")}

    @Slot()
    def writeBdt(self):
        target = self._bbmd["target"]
        if not self._bbmd["editing"] or target != self._bbmd_target():
            return
        rows = [dict(r) for r in self._bdt_draft]
        if not self._bbmd_start("write", tr("Scrittura della BDT del BBMD {0}…").format(target)):
            return
        timeout = max(1.0, self.engine.timeout_s * 2)
        fallback = self._bvll_fallback_port()

        def work():
            bvll.write_bdt(target, rows, timeout, fallback_port=fallback)
            return bvll.read_bdt(target, timeout, fallback_port=fallback)

        def done(bdt):
            if self._bbmd["target"] != target:
                return
            self._bdt_read, self._bdt_draft = bdt, []
            self._bbmd.update(editing=False, bdt="ok", bdtText=plural(len(bdt), "voce", "voci"),
                              readAt=f"{datetime.now():%H:%M:%S}")
            self._bbmd_finish(tr("BBMD {0}: BDT scritta ({1})").format(target, plural(len(bdt), "voce", "voci")),
                              "warning")

        def fail(exc):
            if self._bbmd["target"] != target:
                return
            self._bbmd_finish(tr("Non riuscito: {0}").format(exc.message), "error")

        self._bbmd_run(work, done, fail)

    @Slot(int)
    def deleteFdtEntry(self, row):
        target = self._bbmd["target"]
        if not 0 <= row < len(self._fdt_read) or target != self._bbmd_target():
            return
        address = self._fdt_read[row]["address"]
        if not self._bbmd_start("delete", tr("Cancellazione di {0} dalla FDT…").format(address)):
            return
        timeout = max(1.0, self.engine.timeout_s * 2)
        fallback = self._bvll_fallback_port()

        def work():
            bvll.delete_fdt_entry(target, address, timeout, fallback_port=fallback)
            return bvll.read_fdt(target, timeout, fallback_port=fallback)

        def done(fdt):
            if self._bbmd["target"] != target:
                return
            self._fdt_read = fdt
            self._bbmd.update(fdt="ok", fdtText=plural(len(fdt), "voce", "voci"), readAt=f"{datetime.now():%H:%M:%S}")
            self._bbmd_finish(tr("BBMD {0}: {1} tolto dalla FDT").format(target, address), "warning")

        def fail(exc):
            if self._bbmd["target"] != target:
                return
            self._bbmd_finish(tr("Non riuscito: {0}").format(exc.message), "error")

        self._bbmd_run(work, done, fail)

    @Slot(str, QUrl)
    def downloadFile(self, key, url):
        if not key or not self._busy_guard(tr("file non scaricato")):
            return
        instance = self._device
        path = Path(url.toLocalFile() if isinstance(url, QUrl) else str(url))

        def read():
            data = self.engine.file_read(instance, key, progress=lambda done, total: self._ui(
                self._tool_progress, "file", tr("Scaricati {0} byte").format(done) + (" " + tr("di {0}").format(total) if total else "")))
            path.write_bytes(data)
            return len(data)

        self._tool("file", tr("Scaricamento di {0}…").format(key), read,
                   lambda size: tr("{0} {1}: {2} byte salvati in {3}").format(self._who(instance), key, size, path))

    @Slot(str, QUrl)
    def uploadFile(self, key, url):
        if not key or not self._busy_guard(tr("file non caricato")):
            return
        instance = self._device
        path = Path(url.toLocalFile() if isinstance(url, QUrl) else str(url))

        def write():
            data = path.read_bytes()
            self.engine.file_write(instance, key, data, progress=lambda done, total: self._ui(
                self._tool_progress, "file", tr("Caricati {0} byte di {1}").format(done, total)))
            return len(data)

        self._tool("file", tr("Caricamento di {0} in {1}…").format(path.name, key), write,
                   lambda size: tr("{0} {1}: caricati {2} byte da {3}").format(self._who(instance), key, size, path.name), "warning")

    def _tool_progress(self, name, text):
        if name in self._tool_busy:
            self._tool_text[name] = text
            self.toolsChanged.emit()
