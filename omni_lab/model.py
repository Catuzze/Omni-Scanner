"""Modello del banco: dispositivi, valori, comportamenti ed eventi (contratto, sez. 5-8).

Nessun thread e nessun timer: le scadenze sono numeri confrontati con clock.now() in tick().
Tutte le operazioni pubbliche prendono `bench.lock` (RLock) e chiamano prima tick()."""
import copy
import threading
from collections import deque

from . import EVENTS_MAX
from .clock import MonotonicClock
from .errors import LabError
from .profile import TABLES, validate_bench, validate_profile


def _is_int(v) -> bool:
    return isinstance(v, int)  # i bool Python valgono 0/1


class Device:
    """Un dispositivo del banco: copia indipendente dei valori del profilo."""

    def __init__(self, unit_id: int, name: str, profile: dict):
        self.unit_id = unit_id
        self.name = name
        self.profile = profile
        self.points = {p["key"]: p for p in profile["points"]}
        self.by_addr = {(p["table"], p["offset"]): p["key"] for p in profile["points"]}
        self.faults = {f["key"]: f for f in profile.get("faults", [])}
        self.values = {}
        self.forced = {}
        self.armed = {}
        self.online = True
        self.requests = {"reads": 0, "writes": 0, "rejected": 0, "last_t": None}
        self.behavior = None  # lo mette Bench
        self.reset_state()

    def reset_state(self):
        self.values = {k: p.get("initial", 0) for k, p in self.points.items()}
        self.forced = {}
        self.armed = {k: False for k in self.faults}
        self.online = True
        # i contatori ripartono con il reset: ogni ripetizione della prova parte da zero
        self.requests = {"reads": 0, "writes": 0, "rejected": 0, "last_t": None}

    def limits(self, key):
        p = self.points[key]
        lim = 1 if p["type"] == "bool" else 65535
        return p.get("min", 0), p.get("max", lim)

    def visible(self, key):
        """Valore che legge il client: la forzatura vince sul modello."""
        return self.forced[key] if key in self.forced else self.values[key]


class PumpBehavior:
    """Pompa: fasi stopped / waiting / starting / running / failed (sez. 5)."""

    REQUIRED = ("run_cmd", "run_fb", "fault", "speed_sp", "speed_fb")

    def __init__(self, bench, dev):
        self.bench = bench
        self.dev = dev
        self.delay = float(dev.profile.get("parameters", {}).get("start_delay_s", 2.0))
        self.phase = "stopped"
        self.deadline = None

    # --- servizi ---
    def _emit(self, kind, **data):
        self.bench._emit(self.dev.unit_id, "sim", kind, data)

    def _outputs(self, run, speed):
        self.dev.values["run_fb"] = run
        self.dev.values["speed_fb"] = speed

    def _begin_start(self):
        self.phase = "starting"
        self.deadline = self.bench.clock.now() + self.delay
        self._emit("start_pending", delay_s=self.delay)

    def _cancel_delay(self):
        if self.phase == "starting":
            self.deadline = None
            self._emit("start_cancelled")

    # --- interfaccia dei comportamenti ---
    def reset(self):
        self.phase = "stopped"
        self.deadline = None

    def latched(self) -> bool:
        return self.dev.values["fault"] == 1

    def pending_s(self) -> float:
        if self.phase != "starting" or self.deadline is None:
            return 0.0
        return round(max(0.0, self.deadline - self.bench.clock.now()), 3)

    def point_written(self, key, old, new):
        v = self.dev.values
        if key == "run_cmd":
            if old == new:
                return
            if new == 1:
                self._outputs(0, 0)
                if self.latched():
                    self.phase = "failed"
                    self._emit("start_blocked")
                elif v["speed_sp"] == 0:
                    self.phase = "waiting"
                    self._emit("waiting")
                else:
                    self._begin_start()
            else:
                self._cancel_delay()
                self._outputs(0, 0)
                self.phase = "stopped"
                self.deadline = None
                self._emit("stopped")
        elif key == "speed_sp":
            if self.phase == "waiting" and new > 0:
                self._begin_start()
            elif self.phase in ("starting", "running") and new == 0:
                self._cancel_delay()
                self._outputs(0, 0)
                self.phase = "waiting"
                self.deadline = None
                self._emit("waiting")
            elif self.phase == "running" and new != v["speed_fb"]:
                v["speed_fb"] = new
                self._emit("speed_changed", key="speed_fb", values=[new])

    def fault_changed(self, fault_key, armed):
        pass  # «Mancata partenza» si valuta alla scadenza del ritardo

    def tick(self, now):
        if self.phase != "starting" or self.deadline is None or now < self.deadline:
            return
        self.deadline = None
        if self.dev.armed.get("fail_to_start"):
            self.phase = "failed"
            self._outputs(0, 0)
            self.dev.values["fault"] = 1
            self._emit("start_failed", fault="fail_to_start")
        else:
            self.phase = "running"
            self._outputs(1, self.dev.values["speed_sp"])
            self._emit("started")


# nuovi comportamenti: aggiungere qui una classe con la stessa interfaccia (e le chiavi in profile.py)
BEHAVIORS = {"pump": PumpBehavior}


class Bench:
    def __init__(self, bench: dict, profiles: dict, clock=None):
        self.clock = clock or MonotonicClock()
        self.lock = threading.RLock()
        self._bench = validate_bench(bench, profiles)
        self._t0 = self.clock.now()
        self._events = deque(maxlen=EVENTS_MAX)
        self._seq = 0
        self._last_event = {}  # unit_id -> ultimo evento (per fondere le letture uguali)
        self._devs = {}
        for d in self._bench["devices"]:
            prof = validate_profile(profiles[d["profile"]])
            dev = Device(d["unit_id"], d["name"], prof)
            dev.behavior = BEHAVIORS[prof["behavior"]](self, dev)
            self._devs[dev.unit_id] = dev

    # --- interni ---
    def _t(self) -> float:
        return round(self.clock.now() - self._t0, 3)

    def _emit(self, unit_id, source, kind, data):
        self._seq += 1
        ev = {"seq": self._seq, "t": self._t(), "unit_id": unit_id, "source": source,
              "kind": kind, "data": data}
        self._events.append(ev)
        self._last_event[unit_id] = ev
        return ev

    def _emit_read(self, dev, table, offset, count, values):
        last = self._last_event.get(dev.unit_id)
        data = {"table": table, "offset": offset, "count": count, "values": list(values)}
        if (last and self._events and last["seq"] >= self._events[0]["seq"] and last["kind"] == "read"
                and last["source"] == "client"
                and all(last["data"].get(k) == v for k, v in data.items())):
            last["data"]["repeat"] += 1
            last["t"] = self._t()
            return
        data["repeat"] = 1
        self._emit(dev.unit_id, "client", "read", data)

    def _dev(self, unit_id) -> Device:
        dev = self._devs.get(unit_id)
        if dev is None:
            raise LabError("unknown_device", f"Dispositivo con ID {unit_id} non presente nel banco")
        return dev

    def _tick(self):
        now = self.clock.now()
        for dev in self._devs.values():
            dev.behavior.tick(now)

    def _check_value(self, dev, key, value) -> int:
        p = dev.points[key]
        if not _is_int(value):
            raise LabError("illegal_value", f"Valore non valido per '{key}': serve un intero")
        value = int(value)
        lo, hi = dev.limits(key)
        if p["type"] == "bool" and value not in (0, 1):
            raise LabError("illegal_value", f"'{key}' accetta solo 0 o 1 (ricevuto {value})")
        if not lo <= value <= hi:
            raise LabError("illegal_value", f"Valore {value} fuori dai limiti di '{key}' ({lo}-{hi})")
        return value

    def _apply(self, dev, writes):
        """Scrive (chiave, valore) gia' controllati e lascia lavorare il comportamento."""
        for key, new in writes:
            old = dev.values[key]
            dev.values[key] = new
            dev.behavior.point_written(key, old, new)
        dev.behavior.tick(self.clock.now())  # ritardo a zero: parte subito

    def _write_keys(self, dev, keys_values, table, offset, source, extra):
        """Controlla tutto, poi scrive; un rifiuto registra l'evento reject e non cambia nulla."""
        vals = [v for _, v in keys_values]
        try:
            clean = []
            for key, v in keys_values:
                if dev.points[key]["access"] != "rw":
                    raise LabError("read_only", f"'{key}' e' in sola lettura")
                clean.append((key, self._check_value(dev, key, v)))
        except LabError as e:
            self._reject(dev, source, table, offset, vals, e, extra)
            raise
        if source == "client":
            dev.requests["writes"] += 1
            dev.requests["last_t"] = self._t()
        self._emit(dev.unit_id, source, "write",
                   dict(extra, table=table, offset=offset, values=[v for _, v in clean], count=len(clean)))
        self._apply(dev, clean)

    def _reject(self, dev, source, table, offset, values, err, extra=None):
        if source == "client":
            dev.requests["rejected"] += 1
            dev.requests["last_t"] = self._t()
        self._emit(dev.unit_id, source, "reject",
                   dict(extra or {}, table=table, offset=offset, values=list(values),
                        count=len(values), error=err.kind))

    # --- lato protocollo ---
    def unit_ids(self):
        return list(self._devs)

    def is_online(self, unit_id) -> bool:
        with self.lock:
            self._tick()
            dev = self._devs.get(unit_id)
            return bool(dev and dev.online)

    def read(self, unit_id, table, offset, count):
        with self.lock:
            self._tick()
            dev = self._dev(unit_id)
            if not dev.online:
                raise LabError("offline", f"Il dispositivo {unit_id} e' scollegato")
            if table not in TABLES:
                raise LabError("bad_request", f"Tabella sconosciuta: {table!r}")
            if not _is_int(count) or not _is_int(offset) or count < 1 or offset < 0:
                raise LabError("bad_request", "Indirizzo o quantita' non validi")
            keys = []
            for o in range(offset, offset + count):
                key = dev.by_addr.get((table, o))
                if key is None:
                    raise LabError("illegal_address", f"Indirizzo {o} non presente nella tabella '{table}'")
                keys.append(key)
            values = [int(dev.visible(k)) for k in keys]
            dev.requests["reads"] += 1
            dev.requests["last_t"] = self._t()
            self._emit_read(dev, table, offset, count, values)
            return values

    def write(self, unit_id, table, offset, values, source="client"):
        with self.lock:
            self._tick()
            dev = self._dev(unit_id)
            if source == "client" and not dev.online:
                raise LabError("offline", f"Il dispositivo {unit_id} e' scollegato")
            if table not in TABLES:
                raise LabError("bad_request", f"Tabella sconosciuta: {table!r}")
            if not isinstance(values, (list, tuple)) or not values or not _is_int(offset) or offset < 0:
                raise LabError("bad_request", "Indirizzo o valori non validi")
            pairs = []
            for i, v in enumerate(values):
                key = dev.by_addr.get((table, offset + i))
                if key is None:
                    err = LabError("illegal_address",
                                   f"Indirizzo {offset + i} non presente nella tabella '{table}'")
                    self._reject(dev, source, table, offset, values, err)
                    raise err
                pairs.append((key, v))
            self._write_keys(dev, pairs, table, offset, source, {})

    # --- lato pannello ---
    def set_point(self, unit_id, key, raw_value):
        with self.lock:
            self._tick()
            dev = self._dev(unit_id)
            if key not in dev.points:
                raise LabError("unknown_point", f"Punto sconosciuto: '{key}'")
            p = dev.points[key]
            self._write_keys(dev, [(key, raw_value)], p["table"], p["offset"], "panel", {"key": key})

    def force(self, unit_id, key, raw_value):
        with self.lock:
            self._tick()
            dev = self._dev(unit_id)
            if key not in dev.points:
                raise LabError("unknown_point", f"Punto sconosciuto: '{key}'")
            if dev.points[key].get("role", "status") not in ("feedback", "status"):
                raise LabError("bad_request", f"'{key}' e' un comando: si puo' forzare solo un feedback o uno stato")
            if raw_value is None:
                if key in dev.forced:
                    del dev.forced[key]
                    self._emit(unit_id, "panel", "unforced", {"key": key})
                return
            raw_value = self._check_value(dev, key, raw_value)
            dev.forced[key] = raw_value
            self._emit(unit_id, "panel", "forced", {"key": key, "values": [raw_value]})

    def arm_fault(self, unit_id, fault_key, armed):
        with self.lock:
            self._tick()
            dev = self._dev(unit_id)
            if fault_key not in dev.faults:
                raise LabError("unknown_fault", f"Guasto sconosciuto: '{fault_key}'")
            if not isinstance(armed, bool):
                raise LabError("bad_request", "'armed' deve essere vero o falso")
            if dev.armed[fault_key] == armed:
                return
            dev.armed[fault_key] = armed
            dev.behavior.fault_changed(fault_key, armed)
            self._emit(unit_id, "panel", "fault_armed" if armed else "fault_disarmed", {"fault": fault_key})

    def set_online(self, unit_id, online):
        with self.lock:
            self._tick()
            dev = self._dev(unit_id)
            if not isinstance(online, bool):
                raise LabError("bad_request", "'online' deve essere vero o falso")
            if dev.online != online:
                dev.online = online
                self._emit(unit_id, "panel", "online" if online else "offline", {})

    def reset(self, unit_id=None):
        with self.lock:
            self._tick()
            devs = list(self._devs.values()) if unit_id is None else [self._dev(unit_id)]
            for dev in devs:
                dev.reset_state()
                dev.behavior.reset()
                self._emit(dev.unit_id, "panel", "reset", {})

    def tick(self):
        with self.lock:
            self._tick()

    # --- stato ed eventi ---
    def snapshot(self) -> dict:
        with self.lock:
            self._tick()
            devices = []
            for dev in self._devs.values():
                points = []
                for key, p in dev.points.items():
                    lo, hi = dev.limits(key)
                    points.append({
                        "key": key, "table": p["table"], "offset": p["offset"], "type": p["type"],
                        "access": p["access"], "role": p.get("role", "status"),
                        "name": copy.deepcopy(p["name"]), "unit": p.get("unit", ""),
                        "scale": p.get("scale", 1), "decimals": p.get("decimals", 0),
                        "min": lo, "max": hi, "initial": p.get("initial", 0),
                        "model": dev.values[key], "value": dev.visible(key), "forced": key in dev.forced})
                devices.append({
                    "unit_id": dev.unit_id, "name": dev.name, "profile": dev.profile["id"],
                    "profile_name": copy.deepcopy(dev.profile["name"]), "online": dev.online,
                    "phase": dev.behavior.phase, "pending_s": dev.behavior.pending_s(),
                    "parameters": copy.deepcopy(dev.profile.get("parameters", {})),
                    "faults": [{"key": k, "name": copy.deepcopy(f["name"]),
                                "description": copy.deepcopy(f.get("description", {})), "armed": dev.armed[k]}
                               for k, f in dev.faults.items()],
                    "latched_fault": dev.behavior.latched(), "forced": list(dev.forced),
                    "requests": dict(dev.requests), "points": points})
            b = self._bench
            return {
                "session": {"started_t": 0.0, "t": self._t(), "events_max": EVENTS_MAX,
                            "last_seq": self._seq},
                "bench": {"name": copy.deepcopy(b["name"]),
                          "modbus": dict({"host": "127.0.0.1", "port": 5020}, **b.get("modbus", {}))},
                "devices": devices}

    def events(self, after=0) -> list:
        with self.lock:
            self._tick()
            return [copy.deepcopy(e) for e in self._events if e["seq"] > after]

    def export_bench(self) -> dict:
        with self.lock:
            return copy.deepcopy(self._bench)
