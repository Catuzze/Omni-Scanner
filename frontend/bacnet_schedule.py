"""Orari e calendari BACnet. I dati modificabili appartengono a una sola lettura conclusa."""
from PySide6.QtCore import Property, Signal, Slot

from core import bacnet as bn
from core.i18n import plural, tr


class ScheduleMixin:
    scheduleChanged = Signal()
    scheduleSaved = Signal(bool, str)

    def _invalidate_schedule(self):
        if not self._sched_key:
            return
        self._sched_generation += 1
        self._sched_key = self._sched_phase = ""
        self._sched = {}
        self._sched_target = None
        self._sched_loading = False
        self.scheduleChanged.emit()

    @Property(bool, notify=scheduleChanged)
    def scheduleReady(self):
        return (self._state == "running" and self._sched_target is not None
                and self._sched_target == (self._device, self._sched_key, self._sched_generation))

    # =================================================================
    # orari e calendari
    # =================================================================
    @Property(str, notify=scheduleChanged)
    def scheduleKey(self):
        return self._sched_key

    @Property("QVariantMap", notify=scheduleChanged)
    def scheduleData(self):
        return self._sched

    @Property(bool, notify=scheduleChanged)
    def scheduleLoading(self):
        return self._sched_loading

    @Property(str, notify=scheduleChanged)
    def schedulePhase(self):
        return self._sched_phase

    @Slot(str)
    def openSchedule(self, key):
        if not key or not self._busy_guard(tr("orario non letto")):
            return
        instance = self._device
        self._sched_target = None
        self._sched = {}
        self._sched_key = key
        self._sched_generation += 1
        generation = self._sched_generation
        self._sched_loading = True
        self._sched_phase = tr("Lettura di {0}…").format(key)
        self.scheduleChanged.emit()

        def work():
            try:
                if key.startswith("calendar"):
                    data = dict(self.engine.calendar_read(instance, key), type="calendar")
                else:
                    data = dict(self.engine.schedule_read(instance, key), type="schedule")
            except bn.BacnetError as exc:
                self._ui(self._schedule_loaded, generation, instance, key, None, exc.message)
                return
            except Exception as exc:
                self._ui(self._schedule_loaded, generation, instance, key, None, tr("errore interno {0}: {1}").format(type(exc).__name__, exc))
                return
            self._ui(self._schedule_loaded, generation, instance, key, data, "")

        self._thread(work)

    def _schedule_loaded(self, generation, instance, key, data, error):
        if (instance, key, generation) != (self._device, self._sched_key, self._sched_generation):
            return
        self._sched_loading = False
        if data is None:
            self._sched = {}
            self._sched_phase = tr("Non letto: {0}").format(error)
            self.log(tr("BACnet: {0} di {1} non letto ({2})").format(key, self._who(self._device), error), "error")
        else:
            self._sched_target = (instance, key, generation)
            self._sched = dict(data, key=key)
            if data["type"] == "calendar":
                self._sched_phase = (tr("{0} · oggi {1} nel calendario").format(plural(len(data['entries']), 'voce', 'voci'), tr('è') if data['present'] else tr('non è')))
            else:
                self._sched_phase = (tr("Valore adesso: {0} · se niente è in orario: {1} · valori: {2}").format(data['present'], data['default'], data['kindText']))
        self.scheduleChanged.emit()

    def _schedule_write(self, what, fn, expected="schedule"):
        if (not self._busy_guard(tr("orario non scritto")) or not self.scheduleReady
                or self._sched.get("type") != expected):
            self.scheduleSaved.emit(False, tr("Nessun orario aperto"))
            return
        target = self._sched_target
        instance, key, _ = target
        device_name = self._who(instance)

        def work():
            try:
                fn(instance, key)
            except bn.BacnetError as exc:
                self._ui(self._schedule_written, target, False, tr("{0} non scritto in {1}: {2}").format(what, key, exc.message))
                return
            except Exception as exc:
                self._ui(self._schedule_written, target, False, tr("{0} non scritto: errore interno {1}").format(what, exc))
                return
            self._ui(self._schedule_written, target, True, tr("{0} scritto in {1} di {2}").format(what, key, device_name))

        self._thread(work)

    def _schedule_written(self, target, ok, message):
        self.log(f"BACnet: {message}", "success" if ok else "error")
        if target != self._sched_target or not self.scheduleReady:
            return
        self.scheduleSaved.emit(ok, message)
        if ok and target == self._sched_target:
            self.openSchedule(target[1])

    @Slot("QVariantList")
    def saveWeekly(self, days):
        kind = self._sched.get("kind", "real")
        days = [[{"time": str(e.get("time", "")), "value": str(e.get("value", ""))} for e in (day or [])]
                for day in days]
        self._schedule_write(tr("Orario settimanale"), lambda i, k: self.engine.schedule_write_weekly(i, k, days, kind))

    @Slot("QVariantList")
    def saveExceptions(self, items):
        kind = self._sched.get("kind", "real")
        items = [dict(item) for item in items]
        self._schedule_write(tr("Eccezioni"), lambda i, k: self.engine.schedule_write_exceptions(i, k, items, kind))

    @Slot(str)
    def saveScheduleDefault(self, text):
        kind = self._sched.get("kind", "real")
        self._schedule_write(tr("Valore predefinito"),
                             lambda i, k: self.engine.schedule_write_default(i, k, text, kind))

    @Slot("QVariantList")
    def saveCalendar(self, entries):
        entries = [dict(e) for e in entries]
        self._schedule_write(tr("Calendario"), lambda i, k: self.engine.calendar_write(i, k, entries), "calendar")
