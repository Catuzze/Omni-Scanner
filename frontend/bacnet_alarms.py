"""Allarmi, conferme e notifiche BACnet."""
from datetime import datetime

from PySide6.QtCore import Property, QObject, Signal, Slot

from core import bacnet as bn
from core.edizione import NAME
from core.i18n import plural, tr


class AlarmMixin:
    alarmsChanged = Signal()
    notificationsChanged = Signal()

    # =================================================================
    # allarmi ed eventi
    # =================================================================
    @Property(QObject, constant=True)
    def alarms(self):
        return self._alarms

    @Property(bool, notify=alarmsChanged)
    def alarmsLoading(self):
        return self._alarms_loading

    @Property(str, notify=alarmsChanged)
    def alarmsPhase(self):
        return self._alarms_phase

    @Property(int, notify=alarmsChanged)
    def alarmCount(self):
        return sum(1 for r in self._alarms.items if r["state"] != "normal")

    @Property(int, notify=alarmsChanged)
    def unackedCount(self):
        return sum(1 for r in self._alarms.items if r["needsAck"])

    @Property(QObject, constant=True)
    def notifications(self):
        return self._notifications

    @Property(int, notify=notificationsChanged)
    def unreadNotifications(self):
        return self._unread

    @Slot()
    def markNotificationsRead(self):
        if self._unread:
            self._unread = 0
            self.notificationsChanged.emit()

    @Slot()
    def clearNotifications(self):
        self._notifications.replace([])
        self._unread = 0
        self.notificationsChanged.emit()

    @Property("QVariantMap", notify=alarmsChanged)
    def subscriptions(self):
        return {str(k): ", ".join(str(n) for n in v) for k, v in self._subscriptions.items() if v}

    def _alarm_devices(self):
        if self._fields["alarmScope"] == "dispositivo aperto" and self._device >= 0:
            return [self._device]
        return [d["instance"] for d in self._devices.items] or ([self._device] if self._device >= 0 else [])

    @Slot()
    def refreshAlarms(self):
        """Allarmi attivi o da riconoscere dei dispositivi trovati (o di quello aperto)."""
        if self._state != "running" or self._alarms_loading:
            return
        devices = self._alarm_devices()
        if not devices:
            self._alarms_phase = tr("Nessun dispositivo: prima cercarli (Who-Is) in Esplora")
            self.alarmsChanged.emit()
            return
        self._alarms_generation += 1
        generation = self._alarms_generation
        self._alarms_loading = True
        self._alarms_phase = tr("Lettura degli allarmi di {0}…").format(plural(len(devices), 'dispositivo', 'dispositivi'))
        self.alarmsChanged.emit()

        def work():
            rows, notes, failed = [], [], []
            for index, instance in enumerate(devices, start=1):
                if generation != self._alarms_generation:
                    return
                self._ui(self._alarms_progress, generation, tr("Allarmi: dispositivo {0} di {1} (device,{2})").format(index, len(devices), instance))
                try:
                    result = self.engine.events(instance)
                except bn.BacnetError as exc:
                    if exc.category == "reject":
                        continue                              # niente servizi di allarme: normale
                    notes.append(f"device,{instance}: {exc.message}")
                    failed.append(instance)
                    continue
                for row in result["rows"]:
                    rows.append(self._alarm_row(instance, row))
            self._ui(self._alarms_loaded, generation, rows, notes, len(devices), failed)

        self._thread(work)

    def _alarms_progress(self, generation, text):
        if generation == self._alarms_generation:
            self._alarms_phase = text
            self.alarmsChanged.emit()

    @staticmethod
    def _alarm_row(instance, row):
        state = row["state"]
        transition = bn.transition_of(state)
        index = bn.TRANSITIONS.index(transition)
        missing = [tr(bn.TRANSITION_NAMES[t]) for i, t in enumerate(bn.TRANSITIONS) if not row["acked"][i]]
        needs = bool(missing)
        if needs and row["acked"][index]:
            transition = bn.TRANSITIONS[row["acked"].index(False)]      # c'e' un'altra transizione da riconoscere
        times = [t for t in row["times"] if t]
        return {
            "device": instance, "object": row["object"], "short": row["short"], "name": row.get("name", ""),
            "state": state, "stateText": tr(bn.EVENT_STATES.get(state, state)),
            "ackText": (tr("da riconoscere: ") + ", ".join(missing)) if needs else "riconosciuto",
            "needsAck": needs,
            "time": row["times"][bn.TRANSITIONS.index(transition)] or (times[0] if times else ""),
            "value": row.get("value", ""), "priority": str(row["priorities"][index]) if len(row["priorities"]) > index else "",
            "notifyType": {"alarm": tr("allarme"), "event": tr("evento")}.get(row["notifyType"], row["notifyType"]),
        }

    def _alarms_loaded(self, generation, rows, notes, count, failed=()):
        """7.18.2 (BS-08): l'esito dice quanti dispositivi sono stati letti. Nessuno letto =
        esito sconosciuto (non "0 allarmi"); la lista di prima resta, segnata come non aggiornata.
        Letti in parte = lettura incompleta: per i dispositivi non letti restano gli allarmi di prima."""
        if generation != self._alarms_generation:
            return
        self._alarms_loading = False
        failed = set(failed)
        read = count - len(failed)
        now = datetime.now()
        if failed:
            # quello che si sapeva dei dispositivi che non hanno risposto non si butta: e' segnato
            for old in self._alarms.items:
                if old["device"] in failed:
                    rows.append(dict(old, stale=True))
        rows = [dict(r, stale=r.get("stale", False)) for r in rows]
        rows.sort(key=lambda r: (not r["needsAck"], r["state"] == "normal", r["device"], r["object"]))
        self._alarms.replace(rows)
        active = sum(1 for r in rows if r["state"] != "normal")
        unacked = sum(1 for r in rows if r["needsAck"])
        reasons = (tr(" · non risponde: ") + "; ".join(notes[:3]) + ("; …" if len(notes) > 3 else "")) if notes else ""
        if read == 0 and failed:
            self._alarms_status = "failed"
            self._alarms_phase = tr("Allarmi non letti: nessuno dei {0} ha risposto, esito sconosciuto ({1:%H:%M:%S}){2}").format(
                plural(count, 'dispositivo', 'dispositivi'), now, reasons)
            level = "error"
        elif failed:
            self._alarms_status = "partial"
            self._alarms_phase = tr("Lettura incompleta: {0} di {1} letti alle {2:%H:%M:%S}; {3}, {4} da riconoscere{5}").format(
                read, plural(count, 'dispositivo', 'dispositivi'), now, plural(active, 'allarme attivo', 'allarmi attivi'), unacked, reasons)
            level = "warning"
        else:
            self._alarms_status = "ok"
            self._alarms_phase = tr("{0}, {1} da riconoscere, su {2} alle {3:%H:%M:%S}").format(
                plural(active, 'allarme attivo', 'allarmi attivi'), unacked, plural(count, 'dispositivo', 'dispositivi'), now)
            level = "warning" if active or unacked else "success"
        self._alarms_read, self._alarms_total = read, count
        self.alarmsChanged.emit()
        self.log(f"BACnet: {self._alarms_phase}", level)

    @Property(str, notify=alarmsChanged)
    def alarmsStatus(self):
        """Esito dell'ultima lettura degli allarmi: '' (mai letti), ok, partial, failed."""
        return getattr(self, "_alarms_status", "")

    @Property(str, notify=alarmsChanged)
    def alarmsCoverage(self):
        """'8/8 letti' (o '0/8 letti'): quanti dispositivi hanno risposto all'ultima lettura."""
        if not getattr(self, "_alarms_status", ""):
            return ""
        return tr("{0}/{1} letti").format(self._alarms_read, self._alarms_total)

    @Slot(int)
    def acknowledgeAlarm(self, row):
        if not 0 <= row < self._alarms.count or self._state != "running":
            return
        item = self._alarms.items[row]
        self._acknowledge([item])

    @Slot()
    def acknowledgeAll(self):
        items = [r for r in self._alarms.items if r["needsAck"]]
        if items and self._state == "running":
            self._acknowledge(items)

    @Slot()
    def acknowledgeObject(self):
        """Riconosce l'allarme dell'oggetto aperto in Esplora."""
        if self._state == "running" and self._device >= 0 and self._object_key:
            self._acknowledge([{"device": self._device, "object": self._object_key,
                                "short": bn.object_short(bn.parse_object(self._object_key))}], toast=True)

    def _acknowledge(self, items, toast=False):
        def work():
            ok, errors = 0, []
            for item in items:
                try:
                    self.engine.acknowledge(item["device"], item["object"])
                    ok += 1
                except bn.BacnetError as exc:
                    errors.append(f"device,{item['device']} {item['short']}: {exc.message}")
            self._ui(self._acknowledged, items, ok, errors, toast)

        self._thread(work)

    def _acknowledged(self, items, ok, errors, toast):
        if ok:
            self.log(f"BACnet: {plural(ok, 'allarme riconosciuto', 'allarmi riconosciuti')}", "success")
        for error in errors:
            self.log(tr("BACnet: riconoscimento non riuscito: {0}").format(error), "error")
        if toast:                                    # il messaggio in Esplora, come per le scritture
            self.writeFinished.emit(not errors, tr("Riconoscimento non riuscito: {0}").format(errors[0]) if errors
                                    else tr("Allarme riconosciuto"))
        if any((i["device"], i["object"]) == (self._device, self._object_key) for i in items):
            self.reloadObject()
        if self.alarmsStatus:                        # la pagina Allarmi, se e' gia' stata letta
            self.refreshAlarms()

    @Slot(bool)
    def subscribeAlarms(self, on):
        """Aggiunge (o toglie) l'app fra i destinatari delle notification
        class del dispositivo aperto: da li' in poi le notifiche arrivano qui."""
        if not self._busy_guard(tr("iscrizione agli allarmi non fatta")):
            return
        instance = self._device
        classes = [r["instance"] for r in self._object_cache.get(instance, []) if r["type"] == "notification-class"]

        def work():
            nonlocal classes
            try:
                if not classes:
                    classes = [int(o[1]) for o in self.engine.object_list(instance) if str(o[0]) == "notification-class"]
                if not classes:
                    self._ui(self._subscribed, instance, [], on, tr("il dispositivo non ha notification class"))
                    return
                changed = self.engine.alarm_subscribe(instance, classes, on)
            except bn.BacnetError as exc:
                self._ui(self._subscribed, instance, classes, on, exc.message)
                return
            self._ui(self._subscribed, instance, classes, on, "", changed)

        self._thread(work)

    def _subscribed(self, instance, classes, on, error, changed=0):
        if error:
            self.log(tr("BACnet: iscrizione agli allarmi di {0} non riuscita ({1})").format(self._who(instance), error), "error")
            return
        if on:
            self._subscriptions[instance] = classes
            self.log(tr("BACnet: {app} riceve le notifiche di {0} (notification class {1})").format(self._who(instance), ', '.join(str(c) for c in classes), app=NAME), "success")
        else:
            self._subscriptions.pop(instance, None)
            self.log(tr("BACnet: {app} non riceve più le notifiche di {0}").format(self._who(instance), app=NAME), "success")
        self.alarmsChanged.emit()

    def _on_event(self, event):
        """Notifica di allarme o di evento arrivata (dal thread del loop, via _ui)."""
        if event.get("undecodable"):
            # 7.18.4: una notifica che la libreria non decodifica non sparisce piu'
            row = {"time": datetime.now().strftime("%H:%M:%S"), "device": "", "object": "", "name": "",
                   "change": tr("notifica non decodificata"), "tone": "warning", "message": event["error"],
                   "values": "", "notifyType": tr("notifica")}
            self._notifications.insert(0, row)
            if self._notifications.count > 500:
                self._notifications.remove(self._notifications.count - 1)
            self._unread += 1
            self.notificationsChanged.emit()
            self.log(tr("BACnet: notifica di allarme o evento ricevuta da {0} ma non decodificata: controlla "
                        "l'allarme sul dispositivo [{1}]").format(event["address"] or "?", event["error"]), "warning")
            return
        name = ""
        for row in self._object_cache.get(event["device"], []):
            if row["key"] == event["object"]:
                name = row["name"]
                break
        from_text = tr(bn.EVENT_STATES.get(event["fromState"], event["fromState"]))
        to_text = tr(bn.EVENT_STATES.get(event["toState"], event["toState"]))
        change = f"{from_text} → {to_text}" if from_text else to_text
        tone = "success" if event["toState"] == "normal" else "danger" if event["notifyType"] == "alarm" else "warning"
        row = {"time": event["time"] or datetime.now().strftime("%H:%M:%S"), "device": event["device"],
               "object": event["short"], "name": name, "change": change, "tone": tone, "message": event["message"],
               "values": event["values"], "notifyType": {"alarm": tr("allarme"), "event": tr("evento"),
                                                        "ack-notification": "riconoscimento"}.get(event["notifyType"],
                                                                                                  event["notifyType"])}
        self._notifications.insert(0, row)
        if self._notifications.count > 500:
            self._notifications.remove(self._notifications.count - 1)
        self._unread += 1
        self.notificationsChanged.emit()
        what = f"device,{event['device']} {event['short']}" + (f" {name}" if name else "")
        detail = f" ({event['values']})" if event["values"] else ""
        self.log(f"BACnet: {row['notifyType']} {what}: {change}{detail}",
                 "success" if tone == "success" else "warning")
        if self._alarms.count or self._alarms_phase:
            self.refreshAlarms()
