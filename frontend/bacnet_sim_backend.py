"""Il simulatore BACnet dell'app (7.11-7.12), staccato da bacnet_backend.py nella 7.13.1.

Le voci del simulatore (dispositivi su un IP del PC, un router BACnet e i dispositivi dietro
di lui), il loro avvio in sottofondo, gli indirizzi IP che l'app aggiunge alla scheda di rete
e il profilo personalizzato. E' un mixin di BacnetBackend: i nomi verso il QML restano quelli
di prima (`bacnet.simDevices`, `bacnet.startAllSims`, ...), e il codice usa lo stato comune
del view-model (`_settings`, `log`, `_ui`, `_thread`, `_device`, ...).

PySide6 registra Property, Slot e Signal anche se stanno in una classe base che non e' un
QObject: contano per la classe finale, BacnetBackend(SimulatorMixin, ViewModel).
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface

from core import bacnet as bn
from core import bacnet_sim as sim_points
from core.documenti import save_json
from core import ip_alias, piattaforma
from core.bacnet_plant import BEHAVIOUR
from core.bacnet_sim import (
    COV_LOAD_MODES, COV_LOAD_POINTS, COV_LOAD_PROFILE, COV_LOAD_RATE, CUSTOM_PROFILE, DEVICE_FAULTS, OBJECT_FAULTS,
    PROFILES, SimulatedDevices,
)
from core.i18n import N_, tr
from core.i18n import plural

from .models import ListModel


# 7.11: le voci del simulatore
SIM_KINDS = {"ip": N_("Su un IP"), "router": N_("Router BACnet"), "routed": N_("Dietro il router"),
             "bbmd": N_("BBMD")}                 # 7.24
# 7.24: covRate/covPoints/covMode per il carico COV, peers (la BDT) per il BBMD
SIM_KEYS = ("interface", "port", "instance", "name", "profile", "network", "covRate", "covPoints", "covMode", "peers")
SIM_RANGE_MAX = 100          # 7.12: "Più dispositivi su IP consecutivi", al massimo
SIM_START_WORKERS = 8        # avvii in parallelo (Avvia tutti)
SIM_FIELDS = {"simInterface": "interface", "simPort": "port", "simInstance": "instance", "simName": "name",
              "simProfile": "profile", "simNetwork": "network", "simCovRate": "covRate", "simCovPoints": "covPoints",
              "simCovMode": "covMode", "simPeers": "peers"}
SIM_LIVE_FIELDS = ("simCovRate", "simCovMode")   # 7.24: si cambiano anche con il dispositivo in rete
# 7.16: problemi simulati di un dispositivo: lo stato breve nell'elenco e le righe del log
DEVICE_FAULT_STATE = {"offline": N_("Non risponde"), "slow": N_("Lento"), "readonly": N_("Sola lettura"),
                      "nocov": N_("Senza COV")}
DEVICE_FAULT_LOG = {
    "offline": (N_("non risponde più a niente, nemmeno al Who-Is (simulato)"), N_("risponde di nuovo")),
    "slow": (N_("risponde lento, {0} s per risposta (simulato)"), N_("risponde di nuovo alla velocità normale")),
    "readonly": (N_("rifiuta le scritture con accesso negato (simulato)"), N_("accetta di nuovo le scritture")),
    "nocov": (N_("non accetta più le iscrizioni COV (simulato)"), N_("accetta di nuovo le iscrizioni COV")),
}


def _cov_load(entry):
    """(cambi al secondo, punti, modo) della voce, se il profilo e' il carico COV."""
    if entry.get("profile") != COV_LOAD_PROFILE:
        return None
    return entry["covRate"], entry["covPoints"], entry["covMode"]


def _peers(text):
    """La BDT scritta dal tecnico (virgole, spazi o a capo) -> ['IP[:porta]']."""
    return [p for p in re.split(r"[\s,;]+", str(text or "")) if p]


def _ips_text(ips):
    """Pochi indirizzi per esteso, tanti in breve: "100 indirizzi, da 192.168.1.2 a 192.168.1.101"."""
    ips = list(ips)
    if len(ips) <= 3:
        return ", ".join(ips)
    return tr("{0} indirizzi, da {1} a {2}").format(len(ips), ips[0], ips[-1])


class SimulatorMixin:
    simChanged = Signal()

    def _init_simulator(self):
        """Lo stato del simulatore; BacnetBackend.__init__ lo chiama dopo i suoi campi e le impostazioni."""
        # simulatore (7.11: piu' voci, ognuna si avvia e si ferma da sola: dispositivi su un IP
        # del PC, un router BACnet e i dispositivi dietro di lui)
        self._sims = {}                          # id della voce -> SimulatedDevices in rete
        self._sim_errors = {}                    # id della voce -> perche' non e' partita
        self._sim_list = ListModel(("row", "state", "tone", "faults", "kind", "kindText", "instance", "name",
                                    "address", "profile", "running", "error"), self)
        # 7.12: gli indirizzi IP che l'app ha aggiunto alla scheda (fino al riavvio del PC)
        self._sim_busy = ""
        self._sim_starting = set()               # 7.12: voci in avvio in sottofondo
        self._sim_render_timer = QTimer(self)
        self._sim_render_timer.setSingleShot(True)
        self._sim_render_timer.setInterval(250)
        self._sim_render_timer.timeout.connect(self._sim_changed)
        try:
            self._added_ips = [str(ip) for ip in json.loads(str(self._settings.value("bacnet/simAddedIps", "[]") or "[]"))]
        except ValueError:
            self._added_ips = []
        self._sim_rows = ListModel(("device", "object", "name", "value", "commanded", "key", "io", "fault",
                                    "isFault", "isFrozen", "isOos"), self)
        self._sim_timer = QTimer(self)
        self._sim_timer.setInterval(1000)
        self._sim_timer.timeout.connect(self._refresh_sim)
        self._sim_events = ListModel(("time", "device", "text"), self)
        # 7.24: carico COV (contatori della voce scelta e il totale) e tabelle del BBMD
        self._cov_view = {}
        self._cov_prev = {}                      # id della voce -> (ora, contatori) dell'ultima lettura
        self._cov_total_rate = 0.0
        self._cov_reading = False
        self._cov_error = ""
        self._bbmd_bdt = ListModel(("address", "role"), self)
        self._bbmd_fdt = ListModel(("address", "ttl", "remaining"), self)
        # le voci del simulatore, ognuna con il suo profilo personalizzato (7.1: i punti scelti dal tecnico)
        self._sim_next_id = 0
        self._sim_devices = self._load_sim_devices()
        try:
            self._sim_sel = int(self._settings.value("bacnet/simSelected", 0) or 0)
        except (TypeError, ValueError):
            self._sim_sel = 0
        self._sim_sel = min(max(0, self._sim_sel), len(self._sim_devices) - 1)
        self._sim_sync_fields()
        self._render_sim_list()
        self._custom_rows = ListModel(("object", "type", "instance", "name", "value", "behaviour"), self)
        self._custom_error = ""
        self._render_custom()

    # =================================================================
    # simulatore
    # =================================================================
    # --- 7.11: le voci del simulatore
    def _sim_entry(self, kind="ip", **values):
        self._sim_next_id += 1
        entry = {"id": self._sim_next_id, "kind": kind, "interface": "", "port": str(bn.BACNET_PORT),
                 "instance": "1234", "name": "", "profile": "Regolatore ambiente", "network": "100",
                 "covRate": str(COV_LOAD_RATE), "covPoints": str(COV_LOAD_POINTS), "covMode": "steady", "peers": "",
                 "points": []}
        entry.update({k: v for k, v in values.items() if k in entry and k != "id"})
        return entry

    def _load_sim_devices(self):
        """Le voci salvate; la prima volta (o dalla 7.10) il simulatore di prima, con i suoi punti."""
        devices = []
        try:
            saved = json.loads(str(self._settings.value("bacnet/simDevices", "") or "[]"))
        except ValueError:
            saved = []
        for item in saved if isinstance(saved, list) else []:
            if not isinstance(item, dict) or item.get("kind") not in SIM_KINDS:
                continue
            try:
                points = sim_points.points_from_json(json.dumps(item.get("points") or []))
            except ValueError:
                points = []
            devices.append(self._sim_entry(item["kind"], **{k: str(item[k]) for k in SIM_KEYS if k in item},
                                           points=points))
        if not devices:
            f = self._fields
            devices.append(self._sim_entry("ip", interface=f["simInterface"], port=f["simPort"],
                                           instance=f["simInstance"], name=f["simName"], profile=f["simProfile"],
                                           points=self._load_custom_points()))
        return devices

    def _save_sim_devices(self):
        self._settings.setValue("bacnet/simDevices", json.dumps(
            [{**{k: d[k] for k in ("kind",) + SIM_KEYS}, "points": d["points"]} for d in self._sim_devices],
            ensure_ascii=False))
        self._settings.setValue("bacnet/simSelected", self._sim_sel)

    @property
    def _sim_current(self):
        return self._sim_devices[self._sim_sel]

    @property
    def _sim(self):
        """Il simulatore in rete della voce scelta (None se ferma)."""
        return self._sims.get(self._sim_current["id"])

    # il profilo personalizzato e' della voce scelta
    @property
    def _custom_points(self):
        return self._sim_current["points"]

    @_custom_points.setter
    def _custom_points(self, points):
        self._sim_current["points"] = points

    def _sim_sync_fields(self):
        entry = self._sim_current
        for field, key in SIM_FIELDS.items():
            self._fields[field] = entry[key]

    def _set_sim_field(self, field, value):
        entry = self._sim_current
        if entry["id"] in self._sims:            # in rete: si cambia da ferma, tranne il ritmo del carico COV
            if field in SIM_LIVE_FIELDS:
                self._set_cov_live(field, value)
            return
        entry[SIM_FIELDS[field]] = value
        self._fields[field] = value
        self._sim_errors.pop(entry["id"], None)
        self._save_sim_devices()
        self._render_sim_list()
        self.fieldsChanged.emit()
        self.simChanged.emit()

    def _sim_router_index(self):
        return next((i for i, d in enumerate(self._sim_devices) if d["kind"] == "router"), -1)

    def _sim_mac(self, index):
        """Il MAC sulla rete del router: le voci dietro il router, in ordine, dal 2."""
        routed = [i for i, d in enumerate(self._sim_devices) if d["kind"] == "routed"]
        return sim_points.ROUTER_MAC + 1 + routed.index(index)

    def _sim_address(self, index):
        entry = self._sim_devices[index]
        sim = self._sims.get(entry["id"])
        if entry["kind"] == "routed":
            if sim is not None:
                return sim.endpoint
            router = self._sim_router_index()
            network = self._sim_devices[router]["network"] if router >= 0 else "?"
            return tr("rete {0} · MAC {1}").format(network, self._sim_mac(index))
        return f"{entry['interface'].split('/')[0]}:{entry['port']}"

    def _render_sim_list(self):
        rows = []
        for i, d in enumerate(self._sim_devices):
            running = d["id"] in self._sims
            starting = d["id"] in self._sim_starting
            error = self._sim_errors.get(d["id"], "")
            faults = sorted(self._sims[d["id"]].device_faults) if running else []
            state = (tr("In rete") if not faults else tr(DEVICE_FAULT_STATE[faults[0]]) if len(faults) == 1
                     else tr("{0} problemi").format(len(faults))) if running \
                else tr("Avvio…") if starting else tr("Non partito") if error else tr("Fermo")
            tone = ("danger" if "offline" in faults else "warning" if faults else "success") if running \
                else "info" if starting else "danger" if error else "neutral"
            rows.append({"row": i, "state": state, "tone": tone, "faults": faults,
                         "kind": d["kind"], "kindText": tr(SIM_KINDS[d["kind"]]), "instance": d["instance"],
                         "name": d["name"], "address": self._sim_address(i),
                         "profile": self._sim_profile_text(d),
                         "running": running, "error": error})
        self._sim_list.replace(rows)

    def _sim_start(self, index):
        """Mette in rete la voce index (per un dispositivo dietro il router, prima il router)."""
        entry = self._sim_devices[index]
        if entry["id"] in self._sims:
            return True
        name = entry["name"].strip()
        try:
            clash = next((d for d in self._sim_devices if d is not entry and d["id"] in self._sims
                          and d["instance"].strip() == entry["instance"].strip()), None)
            if clash is not None:
                raise bn.BacnetError("value", tr("l'istanza {0} è già in rete con «{1}»: ogni dispositivo BACnet "
                                                 "ne vuole una sua").format(entry["instance"].strip(), clash["name"]))
            sim = SimulatedDevices(quick=True)
            if entry["kind"] == "router":
                sim.start_router(entry["interface"], entry["port"], entry["instance"], name, entry["network"])
            elif entry["kind"] == "bbmd":
                sim.start_bbmd(entry["interface"], entry["port"], entry["instance"], name, _peers(entry["peers"]))
            elif entry["kind"] == "routed":
                router_index = self._sim_router_index()
                if router_index < 0:
                    raise bn.BacnetError("value", tr("aggiungi prima un router BACnet (Nuovo › Router BACnet)"))
                if not self._sim_start(router_index):
                    raise bn.BacnetError("connection", tr("il router non è partito: {0}").format(
                        self._sim_errors.get(self._sim_devices[router_index]["id"], "")))
                sim.start_routed(self._sims[self._sim_devices[router_index]["id"]], self._sim_mac(index),
                                 entry["instance"], name, entry["profile"], entry["points"], _cov_load(entry))
            else:
                sim.start_ip(entry["interface"], entry["port"], entry["instance"], name, entry["profile"],
                             entry["points"], _cov_load(entry))
        except bn.BacnetError as exc:
            self._sim_errors[entry["id"]] = exc.message
            self.log(tr("BACnet: simulatore «{0}» non avviato ({1})").format(name, exc.message), "error")
            return False
        self._sims[entry["id"]] = sim
        self._sim_errors.pop(entry["id"], None)
        self._sim_timer.start()
        if entry["kind"] == "router":
            self.log(tr("BACnet: router simulato in rete su {0}: device,{1} \"{2}\", dietro di lui la rete {3}").format(
                sim.endpoint, entry["instance"], name, entry["network"]), "success")
        elif entry["kind"] == "bbmd":
            self._log_bbmd_started(entry, sim)
        else:
            self.log(tr("BACnet: simulatore avviato su {0}: device,{1} \"{2}\" ({3})").format(
                sim.endpoint, entry["instance"], name, tr(entry["profile"])), "success")
        return True

    # --- 7.12: tante voci in una volta, in sottofondo (Avvia tutti, dopo l'aggiunta degli IP).
    # Ogni avvio aspetta un quarto di secondo: 100 dispositivi uno dopo l'altro fermavano la
    # finestra per quasi un minuto. Prima il router, poi gli altri a gruppi in parallelo.
    def _sim_start_many(self, indexes, fresh=()):
        plan, instances = [], {d["instance"].strip(): d["name"] for d in self._sim_devices if d["id"] in self._sims}
        router_index = self._sim_router_index()
        router_id = self._sim_devices[router_index]["id"] if router_index >= 0 else None
        for i in sorted(indexes, key=lambda i: {"router": 0, "bbmd": 0, "ip": 1, "routed": 2}[self._sim_devices[i]["kind"]]):
            entry = self._sim_devices[i]
            if entry["id"] in self._sims or entry["id"] in self._sim_starting:
                continue
            instance = entry["instance"].strip()
            error = ""
            if instance in instances:
                error = tr("l'istanza {0} è già in rete con «{1}»: ogni dispositivo BACnet ne vuole una sua").format(
                    instance, instances[instance])
            elif entry["kind"] == "routed" and router_id is None:
                error = tr("aggiungi prima un router BACnet (Nuovo › Router BACnet)")
            if error:
                self._sim_errors[entry["id"]] = error
                self.log(tr("BACnet: simulatore «{0}» non avviato ({1})").format(entry["name"].strip(), error), "error")
                continue
            instances[instance] = entry["name"]
            job = dict(entry, mac=self._sim_mac(i) if entry["kind"] == "routed" else 0,
                       fresh=entry["kind"] != "routed" and entry["interface"].split("/")[0] in fresh)
            plan.append(job)
            self._sim_starting.add(entry["id"])
        if any(job["kind"] == "routed" for job in plan) and router_id not in self._sims \
                and not any(job["id"] == router_id for job in plan):
            router = self._sim_devices[router_index]          # i dispositivi dietro vogliono il router
            plan.insert(0, dict(router, mac=0))
            self._sim_starting.add(router_id)
        if plan:
            self._thread(self._sim_start_worker, plan, router_id)
        self._sim_changed()

    def _sim_start_worker(self, plan, router_id):
        def start(job):
            sim = SimulatedDevices(quick=True)
            name = job["name"].strip()
            if job.get("fresh"):                     # appena aggiunto: Windows lo controlla ancora
                ip_alias.wait_usable(job["interface"].split("/")[0])
            try:
                if job["kind"] == "router":
                    sim.start_router(job["interface"], job["port"], job["instance"], name, job["network"])
                elif job["kind"] == "bbmd":
                    sim.start_bbmd(job["interface"], job["port"], job["instance"], name, _peers(job["peers"]))
                elif job["kind"] == "routed":
                    router = started.get(router_id) or self._sims.get(router_id)
                    sim.start_routed(router, job["mac"], job["instance"], name, job["profile"], job["points"],
                                     _cov_load(job))
                else:
                    sim.start_ip(job["interface"], job["port"], job["instance"], name, job["profile"], job["points"],
                                 _cov_load(job))
            except bn.BacnetError as exc:
                self._ui(self._sim_registered, job["id"], None, exc.message)
                return
            except Exception as exc:                      # noqa: BLE001 - una voce non ferma le altre
                self._ui(self._sim_registered, job["id"], None, str(exc))
                return
            started[job["id"]] = sim
            self._ui(self._sim_registered, job["id"], sim, "")

        started = {}
        for job in [j for j in plan if j["kind"] == "router"]:
            start(job)
        others = [j for j in plan if j["kind"] != "router"]
        if others:
            with ThreadPoolExecutor(max_workers=SIM_START_WORKERS) as pool:
                list(pool.map(start, others))
        self._ui(self._sim_batch_done, len(started), len(plan))

    def _sim_registered(self, entry_id, sim, error):
        wanted = entry_id in self._sim_starting      # non fermata (Ferma, Ferma tutti) nel frattempo
        self._sim_starting.discard(entry_id)
        entry = next((d for d in self._sim_devices if d["id"] == entry_id), None)
        if entry is None or not wanted or entry_id in self._sims:   # tolta o fermata, o gia' in rete
            if sim is not None:
                self._thread(sim.stop)
        elif error:
            self._sim_errors[entry_id] = error
            self.log(tr("BACnet: simulatore «{0}» non avviato ({1})").format(entry["name"].strip(), error), "error")
        else:
            self._sims[entry_id] = sim
            self._sim_errors.pop(entry_id, None)
            self._sim_timer.start()
        if not self._sim_starting:                   # l'ultimo avvio: l'elenco subito
            self._sim_render_timer.stop()
            self._sim_changed()
        elif not self._sim_render_timer.isActive():  # con tanti avvii insieme al massimo 4 volte al secondo
            self._sim_render_timer.start()

    def _sim_batch_done(self, started, planned):
        if planned > 1:
            self.log(tr("BACnet: simulatore: in rete {0} su {1}").format(started, planned),
                     "success" if started == planned else "warning")

    @Property(int, notify=simChanged)
    def simStarting(self):
        return len(self._sim_starting)

    def _sim_stop(self, index, wait=False):
        entry = self._sim_devices[index]
        self._sim_starting.discard(entry["id"])  # ancora in avvio: quando arriva si ferma
        if entry["kind"] == "router":            # prima chi sta dietro: usa il suo loop
            for i, d in enumerate(self._sim_devices):
                if d["kind"] == "routed":
                    self._sim_stop(i, wait=True)
        sim = self._sims.pop(entry["id"], None)
        if sim is None:
            return
        if wait or entry["kind"] == "routed":
            sim.stop()
        else:
            self._thread(sim.stop)
        self.log(tr("BACnet: simulatore «{0}» fermato").format(entry["name"].strip()))

    def _stop_all_sims(self, wait=False):
        for i in sorted(range(len(self._sim_devices)), key=lambda i: self._sim_devices[i]["kind"] != "routed"):
            self._sim_stop(i, wait=wait)
        self._sim_timer.stop()

    def _sim_changed(self):
        if not self._sims:
            self._sim_timer.stop()
            self._sim_rows.replace([])
            self._sim_events.replace([])
            self._bbmd_bdt.replace([])
            self._bbmd_fdt.replace([])
        self._render_sim_list()
        self._refresh_sim()
        self.simChanged.emit()

    @Property(QObject, constant=True)
    def simDevices(self):
        return self._sim_list

    @Property(int, notify=simChanged)
    def simSelected(self):
        return self._sim_sel

    @Property(str, notify=simChanged)
    def simKind(self):
        return self._sim_current["kind"]

    @Property(int, notify=simChanged)
    def simActive(self):
        return len(self._sims)

    @Property(bool, notify=simChanged)
    def simHasRouter(self):
        return self._sim_router_index() >= 0

    @Property(str, notify=simChanged)
    def simRouterNetwork(self):
        index = self._sim_router_index()
        return self._sim_devices[index]["network"] if index >= 0 else ""

    @Property(str, notify=simChanged)
    def simMac(self):
        return str(self._sim_mac(self._sim_sel)) if self._sim_current["kind"] == "routed" else ""

    @Property(bool, notify=simChanged)
    def simRunning(self):
        return self._sim is not None

    @Property(str, notify=simChanged)
    def simError(self):
        return self._sim_errors.get(self._sim_current["id"], "")

    @Property(str, notify=simChanged)
    def simEndpoint(self):
        sim = self._sim
        return sim.endpoint if sim is not None else ""

    @Property(str, notify=simChanged)
    def simSummary(self):
        """Per la barra laterale: l'indirizzo se ce n'e' uno solo in rete, se no quanti."""
        if len(self._sims) == 1:
            return next(iter(self._sims.values())).endpoint
        return tr("{0} simulati").format(len(self._sims)) if self._sims else ""

    @Property(QObject, constant=True)
    def simRows(self):
        return self._sim_rows

    @Slot(int)
    def selectSimDevice(self, row):
        if not 0 <= row < len(self._sim_devices) or row == self._sim_sel:
            return
        self._sim_sel = row
        self._settings.setValue("bacnet/simSelected", row)
        self._sim_sync_fields()
        self._render_custom()
        self._set_custom_error("")
        self._sim_rows.replace([])
        self._sim_events.replace([])
        self._bbmd_bdt.replace([])
        self._bbmd_fdt.replace([])
        self._cov_error = ""
        self._refresh_sim()
        self.fieldsChanged.emit()
        self.simChanged.emit()

    def _free_instance(self):
        used = {d["instance"].strip() for d in self._sim_devices}
        number = max([int(u) for u in used if u.isdigit()] + [1233]) + 1
        while str(number) in used:
            number += 1
        return str(number)

    def _free_interface(self):
        """Un indirizzo del PC che le altre voci in IP non usano ancora; se li usano tutti
        (7.12) l'indirizzo dopo l'ultimo usato, nella stessa rete: Avvia lo aggiunge alla scheda."""
        used = [d["interface"] for d in self._sim_devices if d["kind"] != "routed"]
        used_ips = {u.split("/")[0] for u in used}
        values = [i["value"] for i in self._interfaces]
        free = next((v for v in values if v.split("/")[0] not in used_ips), "")
        if free or not used:
            return free or (values[0] if values else "")
        try:
            ip, prefix = ip_alias.split_address(used[-1])
            prefix = prefix or 24
            candidate = ip_alias.consecutive(ip, 2, prefix)[1]
            while candidate in used_ips:
                candidate = ip_alias.consecutive(candidate, 2, prefix)[1]
            return f"{candidate}/{prefix}"
        except ValueError:
            return values[0] if values else ""

    # --- 7.12: indirizzi IP aggiunti dall'app alla scheda di rete
    def _adapters(self):
        """Le schede IPv4 del PC con i loro indirizzi (anche quelli in piu'): indice, nome, IP, prefisso."""
        out = []
        for iface in QNetworkInterface.allInterfaces():
            flags = iface.flags()
            if not flags & QNetworkInterface.IsUp:
                continue
            for entry in iface.addressEntries():
                ip = entry.ip()
                if ip.protocol() != QAbstractSocket.IPv4Protocol:
                    continue
                out.append({"index": iface.index(), "name": iface.humanReadableName(), "ip": ip.toString(),
                            "prefix": entry.prefixLength() if entry.prefixLength() > 0 else 24,
                            "loopback": bool(flags & QNetworkInterface.IsLoopBack)})
        return out

    def _pc_ips(self):
        return {a["ip"] for a in self._adapters()}

    def _sim_missing(self, indexes):
        """Gli indirizzi delle voci ferme (su un IP o router) che il PC non ha: {ip: [indici]}."""
        present = self._pc_ips()
        missing = {}
        for i in indexes:
            entry = self._sim_devices[i]
            if entry["kind"] == "routed" or entry["id"] in self._sims:
                continue
            try:
                ip, _ = ip_alias.split_address(entry["interface"])
            except ValueError:
                continue
            if ip not in present:
                missing.setdefault(ip, []).append(i)
        return missing

    def _sim_rows_of(self, row):
        return [row] if 0 <= row < len(self._sim_devices) else list(range(len(self._sim_devices)))

    @Slot(int, result="QVariantList")
    def simMissingIps(self, row):
        """Gli IP che mancano al PC per avviare la voce row (-1: tutte le voci)."""
        return sorted(self._sim_missing(self._sim_rows_of(row)), key=lambda ip: tuple(int(part) for part in ip.split(".")))

    @Property(str, notify=simChanged)
    def simMissingIp(self):
        """L'IP della voce scelta, se il PC non ce l'ha ancora (Avvia lo aggiunge)."""
        missing = self._sim_missing([self._sim_sel])
        return next(iter(missing), "")

    @Property(str, notify=simChanged)
    def simMissingAdapter(self):
        ip = self.simMissingIp
        adapter = ip_alias.adapter_for(ip, self._adapters()) if ip else None
        return adapter["name"] if adapter else ""

    @Property(str, notify=simChanged)
    def simBusy(self):
        return self._sim_busy

    @Property("QVariantList", notify=simChanged)
    def simAddedIps(self):
        return list(self._added_ips)

    def _save_added_ips(self):
        self._settings.setValue("bacnet/simAddedIps", json.dumps(self._added_ips))

    @Slot(int)
    def startSimsAddingIps(self, row):
        """Aggiunge alla scheda gli IP che mancano alle voci (row, o tutte con -1), con un solo
        permesso di Windows, poi le avvia. Gli IP gia' usati da un altro dispositivo no."""
        if self._sim_busy:
            return
        indexes = self._sim_rows_of(row)
        missing = self._sim_missing(indexes)
        if missing and not piattaforma.supports("ip_alias"):
            # 7.32: su Linux l'app non cambia gli indirizzi del PC: la voce non parte e dice come fare
            errors = {ip: tr("{0} non è un indirizzo di questo PC: su Linux l'app non lo aggiunge alla scheda. "
                             "Aggiungilo tu (per esempio con «ip addr add») oppure scegli un indirizzo del PC").format(ip)
                      for ip in missing}
            self._sim_ips_done(row, indexes, [], errors)
            return
        adapters = self._adapters()
        items, errors = [], {}
        for ip, rows in missing.items():
            _, prefix = ip_alias.split_address(self._sim_devices[rows[0]]["interface"])
            adapter = ip_alias.adapter_for(ip, adapters)
            if adapter is None:
                errors[ip] = tr("{0} non è nella rete di nessuna scheda del PC: scegli un indirizzo libero della "
                                "rete dell'impianto").format(ip)
            else:
                items.append((ip, prefix or adapter["prefix"], adapter["index"], adapter["name"]))
        self._sim_busy = tr("Controllo di {0} e aggiunta alla scheda di rete: confermare la richiesta di Windows…").format(
            _ips_text([ip for ip, *_ in items])) if items else ""
        self.simChanged.emit()
        if not items:
            self._sim_ips_done(row, indexes, [], errors)
            return
        self._thread(self._sim_add_worker, row, indexes, items, errors)

    def _sim_add_worker(self, row, indexes, items, errors):
        free = []
        busy = ip_alias.in_use_many([ip for ip, *_ in items])
        dhcp = ip_alias.dhcp_states()            # senza risposta decide lo script (aggiunge solo se Disabled)
        for ip, prefix, index, name in items:
            if ip in busy:
                errors[ip] = tr("{0} risponde già: è di un altro dispositivo della rete, sceglierne uno libero").format(ip)
            elif dhcp.get(index, "Disabled") != "Disabled":
                errors[ip] = tr("{0} non aggiunto: {1}").format(ip, ip_alias.dhcp_refused())
            else:
                free.append((ip, prefix, index, name))
        added = []
        if free:
            try:
                results = ip_alias.add_addresses([(ip, prefix, index) for ip, prefix, index, _ in free],
                                                 lambda done, total: self._ui(self._sim_ip_progress, "add", done, total))
            except ip_alias.IpAliasError as exc:
                results = {ip: (False, str(exc)) for ip, *_ in free}
            for ip, prefix, index, name in free:
                ok, message = results.get(ip, (False, tr("Windows non ha dato l'esito")))
                if ok:
                    added.append((ip, prefix, name))
                else:
                    errors[ip] = tr("{0} non aggiunto: {1}").format(ip, ip_alias.explain(message))
            if added:
                ip_alias.wait_for([ip for ip, *_ in added], self._pc_ips)
        self._ui(self._sim_ips_done, row, indexes, added, errors)

    def _sim_ip_progress(self, action, done, total):
        """Avanzamento dello script di Windows (con 100 indirizzi ci vuole un po')."""
        if not self._sim_busy:
            return
        text = tr("Aggiunta degli IP alla scheda di rete: {0} di {1}…") if action == "add" \
            else tr("Rimozione degli IP dalla scheda di rete: {0} di {1}…")
        self._sim_busy = text.format(done, total)
        self.simChanged.emit()

    def _sim_ips_done(self, row, indexes, added, errors):
        self._sim_busy = ""
        for ip, prefix, name in added:
            if ip not in self._added_ips:
                self._added_ips.append(ip)
            for entry in self._sim_devices:              # l'IP con il prefisso della sua rete
                if entry["kind"] != "routed" and entry["interface"].split("/")[0] == ip:
                    entry["interface"] = f"{ip}/{prefix}"
        if added:
            self._save_added_ips()
            self._save_sim_devices()
            self._sim_sync_fields()
            self._interfaces = self._list_interfaces()
            self.fieldsChanged.emit()
            by_adapter = {}
            for ip, _prefix, name in added:
                by_adapter.setdefault(name, []).append(ip)
            for name, ips in by_adapter.items():
                self.log(tr("BACnet: aggiunti alla scheda «{0}»: {1} (fino al riavvio del PC)").format(
                    name, _ips_text(ips)), "success")
        failed, groups = set(), {}
        for ip, message in errors.items():
            for i in indexes:
                entry = self._sim_devices[i]
                if entry["kind"] != "routed" and entry["interface"].split("/")[0] == ip:
                    self._sim_errors[entry["id"]] = message
                    failed.add(i)
            groups.setdefault(message.replace(ip, "\0"), []).append((ip, message))
        for key, group in groups.items():        # con 100 indirizzi e lo stesso motivo: una riga
            if len(group) == 1:
                self.log(tr("BACnet: simulatore: {0}").format(group[0][1]), "error")
            else:
                self.log(tr("BACnet: simulatore: {0}: {1}").format(
                    _ips_text([ip for ip, _ in group]), key.replace("\0", tr("l'indirizzo"))), "error")
        self._sim_start_many([i for i in indexes if i not in failed], fresh={ip for ip, *_ in added})

    @Slot()
    def removeAddedIps(self):
        """Toglie dalla scheda gli IP aggiunti dall'app (un solo permesso di Windows); prima
        si fermano le voci che li usano."""
        if self._sim_busy or not self._added_ips:
            return
        ips = list(self._added_ips)
        for i, entry in enumerate(self._sim_devices):
            if entry["kind"] != "routed" and entry["interface"].split("/")[0] in ips:
                self._sim_stop(i, wait=True)
        self._sim_busy = tr("Rimozione di {0} dalla scheda di rete: confermare la richiesta di Windows…").format(_ips_text(ips))
        self._sim_changed()
        self._thread(self._sim_remove_worker, ips)

    def _sim_remove_worker(self, ips):
        present = self._pc_ips()
        still = [ip for ip in ips if ip in present]
        error = ""
        results = {}
        if still:
            try:
                results = ip_alias.remove_addresses(
                    still, lambda done, total: self._ui(self._sim_ip_progress, "remove", done, total))
            except ip_alias.IpAliasError as exc:
                error = str(exc)
        self._ui(self._sim_removed, ips, still, results, error)

    def _sim_removed(self, ips, still, results, error):
        self._sim_busy = ""
        if error:
            self.log(tr("BACnet: indirizzi IP non tolti: {0}").format(error), "error")
        else:
            gone = [ip for ip in ips if ip not in still or results.get(ip, (False, ""))[0]]
            kept = {ip: results[ip][1] for ip in still if ip in results and not results[ip][0]}
            self._added_ips = [ip for ip in self._added_ips if ip not in gone]
            self._save_added_ips()
            self._interfaces = self._list_interfaces()
            self.fieldsChanged.emit()
            if gone:
                self.log(tr("BACnet: tolti dalla scheda di rete: {0}").format(", ".join(gone)), "success")
            for ip, message in kept.items():
                self.log(tr("BACnet: {0} non tolto: {1}").format(ip, message), "error")
        self._sim_changed()

    @Property(str, notify=simChanged)
    def simNextIp(self):
        """Il primo IP proposto per "Più dispositivi su IP consecutivi": quello dopo il piu' alto
        delle voci, se no l'IP del PC."""
        used = []
        for entry in self._sim_devices:
            if entry["kind"] == "routed":
                continue
            try:
                ip, prefix = ip_alias.split_address(entry["interface"])
            except ValueError:
                continue
            used.append((tuple(int(p) for p in ip.split(".")), ip, prefix or 24))
        if used:
            _, ip, prefix = max(used)
            try:
                return ip_alias.consecutive(ip, 2, prefix)[1]
            except ValueError:
                pass
        adapter = next((a for a in self._adapters() if not a["loopback"]), None)
        return adapter["ip"] if adapter else ""

    @Slot(str, str, str, result=str)
    def addSimRange(self, first, count, profile):
        """Più voci "su un IP" con indirizzi consecutivi da first; '' o il motivo per cui no.
        Gli IP si aggiungono alla scheda con Avvia (o Avvia tutti)."""
        try:
            ip, prefix = ip_alias.split_address(first)
            try:
                number = int(str(count).strip())
            except ValueError:
                raise ValueError(tr("quanti dispositivi: scrivi un numero da 1 a {0}").format(SIM_RANGE_MAX)) from None
            if not 1 <= number <= SIM_RANGE_MAX:
                raise ValueError(tr("quanti dispositivi: da 1 a {0}").format(SIM_RANGE_MAX))
            if profile not in list(PROFILES) + [CUSTOM_PROFILE, COV_LOAD_PROFILE]:
                raise ValueError(tr("profilo sconosciuto: {0}").format(profile))
            if prefix is None:
                adapter = ip_alias.adapter_for(ip, self._adapters())
                if adapter is None:
                    raise ValueError(tr("{0} non è nella rete di nessuna scheda del PC: scegli un indirizzo della "
                                        "rete dell'impianto").format(ip))
                prefix = adapter["prefix"]
            ips = ip_alias.consecutive(ip, number, prefix)
            used = {d["interface"].split("/")[0] for d in self._sim_devices if d["kind"] != "routed"}
            clash = [a for a in ips if a in used]
            if clash:
                raise ValueError(tr("{0} è già di un'altra voce dell'elenco").format(", ".join(clash)))
        except ValueError as exc:
            return str(exc)
        first_new = len(self._sim_devices)
        for address in ips:
            instance = self._free_instance()
            self._sim_devices.append(self._sim_entry("ip", interface=f"{address}/{prefix}", instance=instance,
                                                     name=f"{tr(profile)} {instance}", profile=profile))
        self._save_sim_devices()
        self._render_sim_list()
        self.selectSimDevice(first_new)
        self.simChanged.emit()
        self.log(tr("BACnet: simulatore: {0} da {1} a {2}").format(
            plural(number, "dispositivo nuovo", "dispositivi nuovi"), ips[0], ips[-1]))
        return ""

    @Slot(str)
    def addSimDevice(self, kind):
        """Nuova voce: "ip" (dispositivo su un IP del PC), "router" (uno solo) o "routed"."""
        if kind not in SIM_KINDS:
            return
        if kind == "router" and self._sim_router_index() >= 0:
            self.selectSimDevice(self._sim_router_index())
            return
        self._interfaces = self._list_interfaces()
        values = {"instance": self._free_instance()}
        if kind == "router":
            values.update(interface=self._free_interface(), name=tr("Router BACnet"), profile="")
        elif kind == "bbmd":
            values.update(interface=self._free_interface(), name=tr("BBMD"), profile="")
        else:
            values.update(name=f"{tr('Regolatore ambiente')} {values['instance']}")
            if kind == "ip":
                values.update(interface=self._free_interface())
        self._sim_devices.append(self._sim_entry(kind, **values))
        self._save_sim_devices()
        self._render_sim_list()
        self.selectSimDevice(len(self._sim_devices) - 1)
        self.simChanged.emit()

    @Slot(int)
    def duplicateSimDevice(self, row):
        if not 0 <= row < len(self._sim_devices) or self._sim_devices[row]["kind"] == "router":
            return
        source = self._sim_devices[row]
        copy = self._sim_entry(source["kind"], **{k: source[k] for k in SIM_KEYS},
                               points=[dict(p) for p in source["points"]])
        copy["instance"] = self._free_instance()
        if copy["kind"] in ("ip", "bbmd"):
            copy["interface"] = self._free_interface()
        self._sim_devices.append(copy)
        self._save_sim_devices()
        self._render_sim_list()
        self.selectSimDevice(len(self._sim_devices) - 1)

    @Slot(int)
    def removeSimDevice(self, row):
        if not 0 <= row < len(self._sim_devices) or len(self._sim_devices) == 1:
            return
        self._sim_stop(row)
        entry = self._sim_devices.pop(row)
        self._sim_errors.pop(entry["id"], None)
        # resta scelta la stessa voce; se era quella tolta, quella che ne prende il posto
        selected = self._sim_sel - 1 if row < self._sim_sel else min(self._sim_sel, len(self._sim_devices) - 1)
        self._sim_sel = -1
        self._save_sim_devices()
        self.selectSimDevice(selected)
        self._sim_changed()

    @Slot()
    def removeAllSimDevices(self):
        """7.12: toglie tutte le voci (si fermano, anche quelle ancora in avvio). Ne resta una
        nuova "su un IP" con l'IP del PC, come al primo avvio: la pagina ne vuole sempre una.
        Gli IP aggiunti alla scheda restano (Togli gli IP aggiunti, o il riavvio del PC)."""
        if self._sim_busy:                       # gli IP in aggiunta vanno ancora alle voci di adesso
            return
        removed = len(self._sim_devices)
        self._stop_all_sims()
        self._sim_starting.clear()
        self._sim_errors.clear()
        self._interfaces = self._list_interfaces()
        own = [i["value"] for i in self._interfaces if i["value"].split("/")[0] not in self._added_ips]
        self._sim_devices = []
        interface = own[0] if own else self._free_interface()
        instance = self._free_instance()
        self._sim_devices = [self._sim_entry("ip", interface=interface, instance=instance,
                                             name=f"{tr('Regolatore ambiente')} {instance}")]
        self._sim_sel = -1
        self._save_sim_devices()
        self.selectSimDevice(0)
        self._sim_changed()
        self.log(tr("BACnet: simulatore: tolti {0} dispositivi").format(removed))

    @Slot(int)
    def toggleSimDevice(self, row):
        if not 0 <= row < len(self._sim_devices) or self._sim_devices[row]["id"] in self._sim_starting:
            return
        if self._sim_devices[row]["id"] in self._sims:
            self._sim_stop(row)
        else:
            self._sim_start(row)
        self._sim_changed()

    @Slot()
    def toggleSimulator(self):
        """Avvia o ferma la voce scelta."""
        self.toggleSimDevice(self._sim_sel)

    @Slot()
    def startAllSims(self):
        self._sim_start_many(range(len(self._sim_devices)))

    @Slot()
    def stopAllSims(self):
        self._stop_all_sims()
        self._sim_changed()

    # =================================================================
    # simulatore: profilo personalizzato (7.1)
    # =================================================================
    def _load_custom_points(self):
        """I punti del simulatore di prima della 7.11 (una voce sola)."""
        text = str(self._settings.value("bacnet/simPoints", "") or "")
        if not text:
            return []
        try:
            return sim_points.points_from_json(text)
        except ValueError:
            return []

    def _save_custom_points(self):
        self._save_sim_devices()
        self._render_sim_list()

    @staticmethod
    def _point_value_text(point):
        family = sim_points.point_family(point["type"])
        value = point["value"]
        if family == "analog":
            return f"{value:g} {bn.format_units(point['units'])}".strip()
        states = point.get("states") or []
        if family == "binary":
            label = states[1 if value == "active" else 0] if states else ""
            return f"{label} ({value})" if label else value
        return f"{states[value - 1]} ({value})"

    @staticmethod
    def _point_behaviour_text(point):
        behaviour = point["behaviour"]
        if behaviour == "fisso":
            return tr("fisso")
        if "min" in point:
            unit = bn.format_units(point["units"])
            return tr("{0} {1:g}–{2:g}{3}, ogni {4:g} s").format(tr(behaviour), point["min"], point["max"],
                                                               f" {unit}" if unit else "", point["period"])
        return tr("{0}, ogni {1:g} s").format(tr(behaviour), point["period"])

    def _render_custom(self):
        self._custom_rows.replace([{
            "object": bn.object_short((p["type"], p["instance"])), "type": p["type"], "instance": p["instance"],
            "name": p["name"], "value": self._point_value_text(p), "behaviour": self._point_behaviour_text(p),
        } for p in self._custom_points])

    def _set_custom_error(self, text):
        self._custom_error = text
        self.simChanged.emit()

    @Property(QObject, constant=True)
    def customPoints(self):
        return self._custom_rows

    @Property(str, notify=simChanged)
    def customError(self):
        return self._custom_error

    @Property(str, constant=True)
    def customProfile(self):
        return CUSTOM_PROFILE

    @Property("QVariantList", constant=True)
    def pointTypes(self):
        return list(sim_points.POINT_KINDS)

    @Property("QVariantMap", constant=True)
    def pointBehaviours(self):
        return {family: list(values) for family, values in sim_points.BEHAVIOURS.items()}

    @Property("QVariantList", constant=True)
    def unitChoices(self):
        """Le unita' piu' usate per i punti analogici (si puo' scriverne un'altra)."""
        return list(bn.UNIT_SYMBOLS)

    @Slot(str, result=str)
    def unitSymbol(self, units):
        return bn.format_units(units) if units else ""

    @Slot(str, result=str)
    def pointFamily(self, kind):
        return sim_points.point_family(kind) if kind in sim_points.POINT_KINDS else ""

    @Slot(str, result=int)
    def nextPointInstance(self, kind):
        used = {p["instance"] for p in self._custom_points if p["type"] == kind}
        number = 1
        while number in used:
            number += 1
        return number

    @Slot(int, result="QVariantMap")
    def customPoint(self, row):
        """Il punto nei campi della pagina (per modificarlo)."""
        if not 0 <= row < len(self._custom_points):
            return {}
        point = self._custom_points[row]
        out = {"type": point["type"], "instance": str(point["instance"]), "name": point["name"],
               "behaviour": point["behaviour"], "units": point.get("units", ""),
               "states": ", ".join(point.get("states") or []), "value": str(point["value"]),
               "min": "", "max": "", "period": ""}
        if isinstance(point["value"], float):
            out["value"] = f"{point['value']:g}"
        for key in ("min", "max", "period"):
            if key in point:
                out[key] = f"{point[key]:g}"
        return out

    @Slot("QVariantMap", int, result=bool)
    def saveCustomPoint(self, fields, row):
        """Aggiunge il punto (row -1) o sostituisce quello della riga row."""
        try:
            point = sim_points.normalize_point(dict(fields))
        except ValueError as exc:
            self._set_custom_error(str(exc))
            return False
        key = (point["type"], point["instance"])
        if any(i != row and (p["type"], p["instance"]) == key for i, p in enumerate(self._custom_points)):
            self._set_custom_error(tr("{0} c'è già: cambiare l'istanza").format(bn.object_short(key)))
            return False
        points = list(self._custom_points)
        if 0 <= row < len(points):
            points[row] = point
        elif len(points) >= sim_points.MAX_POINTS:
            self._set_custom_error(tr("al massimo {0} punti").format(sim_points.MAX_POINTS))
            return False
        else:
            points.append(point)
        self._custom_points = points
        self._save_custom_points()
        self._render_custom()
        self._set_custom_error("")
        return True

    @Slot(int)
    def removeCustomPoint(self, row):
        if 0 <= row < len(self._custom_points):
            del self._custom_points[row]
            self._save_custom_points()
            self._render_custom()
            self._set_custom_error("")

    @Slot()
    def clearCustomPoints(self):
        self._custom_points = []
        self._save_custom_points()
        self._render_custom()
        self._set_custom_error("")

    @Slot("QVariant")
    def saveCustomPointsFile(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            save_json(path, sim_points.points_document(self._custom_points), indent=1)
        except OSError as exc:
            self.log(tr("BACnet: punti del simulatore non salvati: {0} ({1})").format(path, exc), "error")
            return
        self.log(tr("BACnet: punti del simulatore salvati: {0} in {1}").format(
            plural(len(self._custom_points), "punto", "punti"), path), "success")

    @Slot("QVariant")
    def openCustomPointsFile(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        try:
            with open(path, encoding="utf-8-sig") as handle:
                points = sim_points.points_from_json(handle.read())
        except (OSError, ValueError) as exc:
            self._set_custom_error(tr("{0} non aperto: {1}").format(Path(path).name, exc))
            self.log(tr("BACnet: punti del simulatore non aperti: {0} ({1})").format(path, exc), "error")
            return
        self._custom_points = points
        self._save_custom_points()
        self._render_custom()
        self._set_custom_error("")
        self.log(tr("BACnet: punti del simulatore aperti: {0} da {1}").format(
            plural(len(points), "punto", "punti"), path), "success")

    def _refresh_sim(self):
        self._refresh_cov()
        sim = self._sim
        if (sim is None or sim.bbmd_peers is None) and self._bbmd_bdt.count:
            self._bbmd_bdt.replace([])
            self._bbmd_fdt.replace([])
        if sim is None or not sim.running:
            return
        if sim.bbmd_peers is not None:
            self._refresh_bbmd(sim)
            return
        try:
            rows = sim.snapshot()
        except bn.BacnetError:
            return
        self._sim_rows.replace([{**{k: r[k] for k in ("device", "object", "name", "value", "commanded", "key", "io",
                                                        "fault")},
                                 "isFault": "fault" in r["faults"], "isFrozen": "frozen" in r["faults"],
                                 "isOos": "oos" in r["faults"]} for r in rows])
        events = [{"time": t, "device": d, "text": x} for t, d, x in reversed(sim.events)]
        if len(events) != self._sim_events.count:
            self._sim_events.replace(events)

    @Property(QObject, constant=True)
    def simEvents(self):
        return self._sim_events

    # =================================================================
    # 7.24: carico COV e BBMD
    # =================================================================
    def _sim_profile_text(self, entry):
        """La colonna PROFILO dell'elenco: il profilo, la rete del router, la BDT del BBMD,
        il ritmo del carico COV."""
        if entry["kind"] == "router":
            return tr("rete {0}").format(entry["network"])
        if entry["kind"] == "bbmd":
            peers = len(_peers(entry["peers"]))
            return tr("BDT: solo lui") if not peers else tr("BDT: lui e altri {0}").format(peers)
        if entry["profile"] == COV_LOAD_PROFILE:
            return tr("Carico COV, {0}/s").format(entry["covRate"])
        return tr(entry["profile"])

    def _set_cov_live(self, field, value):
        """Ritmo o modo del carico COV della voce in rete: vale subito."""
        entry = self._sim_current
        sim = self._sims.get(entry["id"])
        if sim is None or not sim.cov_load:
            return
        rate = value if field == "simCovRate" else entry["covRate"]
        mode = value if field == "simCovMode" else entry["covMode"]
        try:
            sim.set_cov_load(rate, mode)
        except ValueError as exc:
            self._cov_error = str(exc)
            self.simChanged.emit()
            return
        self._cov_error = ""
        entry[SIM_FIELDS[field]] = value
        self._fields[field] = value
        self._save_sim_devices()
        self._render_sim_list()
        self.log(tr("BACnet: carico COV di «{0}»: {1} cambi al secondo, {2}").format(
            entry["name"].strip(), sim.cov_rate if sim.cov_rate % 1 else int(sim.cov_rate),
            tr(COV_LOAD_MODES[sim.cov_mode])))
        self.fieldsChanged.emit()
        self.simChanged.emit()

    @Slot()
    def applyCovRateToAll(self):
        """Il ritmo e il modo della voce scelta a tutte le voci con il carico COV (anche in rete)."""
        source = self._sim_current
        if source["profile"] != COV_LOAD_PROFILE:
            return
        changed = 0
        for entry in self._sim_devices:
            if entry is source or entry["kind"] in ("router", "bbmd") or entry["profile"] != COV_LOAD_PROFILE:
                continue
            sim = self._sims.get(entry["id"])
            if sim is not None and sim.cov_load:
                try:
                    sim.set_cov_load(source["covRate"], source["covMode"])
                except ValueError as exc:
                    self._cov_error = str(exc)
                    self.simChanged.emit()
                    return
            entry["covRate"], entry["covMode"] = source["covRate"], source["covMode"]
            changed += 1
        self._save_sim_devices()
        self._render_sim_list()
        self.simChanged.emit()
        self.log(tr("BACnet: carico COV: {0} a {1} cambi al secondo, {2}").format(
            plural(changed, "altro dispositivo", "altri dispositivi"), source["covRate"],
            tr(COV_LOAD_MODES.get(source["covMode"], "steady"))))

    def _refresh_cov(self):
        """I contatori COV di tutte le voci in rete, letti in un lavoro (con 100 dispositivi
        sono 100 passaggi fra thread: sul thread dell'interfaccia la pagina si fermerebbe)."""
        sims = [(entry_id, sim) for entry_id, sim in self._sims.items() if sim.running and sim.bbmd_peers is None]
        if not sims:
            if self._cov_view or self._cov_total_rate:
                self._cov_view, self._cov_total_rate, self._cov_prev = {}, 0.0, {}
                self.simChanged.emit()
            return
        if self._cov_reading:
            return
        self._cov_reading = True
        self._thread(self._cov_worker, sims)

    def _cov_worker(self, sims):
        results = {}
        for entry_id, sim in sims:
            try:
                status = sim.cov_status()
            except Exception:                         # noqa: BLE001 - fermato nel frattempo
                continue
            if status is not None:
                results[entry_id] = (time.monotonic(), status, sim.cov_load, sim.cov_rate, sim.cov_mode)
        self._ui(self._cov_read, results)

    def _cov_read(self, results):
        self._cov_reading = False
        total, views = 0.0, {}
        # una voce fermata mentre il lavoro leggeva non ricompare
        results = {k: v for k, v in results.items() if k in self._sims}
        for entry_id, (now, status, load, target, mode) in results.items():
            prev = self._cov_prev.get(entry_id)
            view = {"load": load, "target": target, "mode": mode, "subscriptions": status["subscriptions"],
                    "confirmedSubscriptions": status["confirmed_subscriptions"],
                    "subscribers": status["subscribers"], "pending": status["pending"],
                    "failed": status["failed"], "skipped": status["skipped"], "sentTotal": status["sent"],
                    "changeRate": 0.0, "sentRate": 0.0, "ackMs": -1.0, "measured": False}
            if prev is not None and now > prev[0]:
                dt = now - prev[0]
                old = prev[1]
                view["changeRate"] = (status["changes"] - old["changes"]) / dt
                view["sentRate"] = (status["sent"] - old["sent"]) / dt
                acked = status["acked"] - old["acked"]
                if acked > 0:
                    view["ackMs"] = (status["ack_s"] - old["ack_s"]) / acked * 1000
                view["measured"] = True
                total += view["sentRate"]
            self._cov_prev[entry_id] = (now, status)
            views[entry_id] = view
        for entry_id in list(self._cov_prev):
            if entry_id not in results:
                del self._cov_prev[entry_id]
        self._cov_view, self._cov_total_rate = views, total
        self.simChanged.emit()

    @Property("QVariantMap", notify=simChanged)
    def simCov(self):
        """Le notifiche COV della voce scelta: ritmo voluto e misurato, iscrizioni, risposte."""
        view = self._cov_view.get(self._sim_current["id"])
        if view is None:
            return {"running": False}
        out = dict(view, running=True)
        try:
            points = int(self._sim_current["covPoints"])
        except ValueError:
            points = 0
        # in un giro al massimo un cambio per punto: 50 giri al secondo costante, uno a raffica
        out["maxRate"] = points * (50 if view["mode"] == "steady" else 1)
        expected = min(view["target"], out["maxRate"])
        out["capped"] = bool(view["load"] and view["target"] > out["maxRate"])
        out["slow"] = bool(view["load"] and view["measured"] and expected >= 1 and view["changeRate"] < expected * 0.9)
        return out

    @Property(float, notify=simChanged)
    def simCovTotal(self):
        """Le notifiche COV al secondo di tutti i dispositivi simulati insieme."""
        return self._cov_total_rate

    @Property(str, notify=simChanged)
    def simCovError(self):
        return self._cov_error

    @Property("QVariantList", constant=True)
    def covModes(self):
        return [{"value": key, "label": tr(text)} for key, text in COV_LOAD_MODES.items()]

    @Property(str, constant=True)
    def covLoadProfile(self):
        return COV_LOAD_PROFILE

    # --- BBMD
    def _log_bbmd_started(self, entry, sim):
        peers = sim.bbmd_peers or []
        self.log(tr("BACnet: BBMD simulato in rete su {0}: device,{1} \"{2}\", {3} BBMD nella BDT (lui compreso), "
                    "accetta i Foreign Device").format(sim.endpoint, entry["instance"], entry["name"].strip(),
                                                       len(peers) + 1), "success")

    def _refresh_bbmd(self, sim):
        try:
            status = sim.bbmd_status()
        except bn.BacnetError:
            return
        if status is None:
            return
        own = status["bdt"][0] if status["bdt"] else ""
        self._bbmd_bdt.replace([{"address": a, "role": tr("questo BBMD") if a == own else tr("altro BBMD")}
                                for a in status["bdt"]])
        self._bbmd_fdt.replace([{"address": e["address"], "ttl": tr("{0} s").format(e["ttl"]),
                                 "remaining": tr("{0} s").format(e["remaining"])} for e in status["fdt"]])

    @Property(QObject, constant=True)
    def simBdt(self):
        return self._bbmd_bdt

    @Property(QObject, constant=True)
    def simFdt(self):
        return self._bbmd_fdt

    # --- 7.16: comportamento dei profili e problemi simulati (tasto destro nella pagina)
    @Property(str, notify=simChanged)
    def simBehaviour(self):
        """Come si comporta il profilo della voce scelta (vuoto per il router e il personalizzato)."""
        entry = self._sim_current
        text = BEHAVIOUR.get(entry["profile"]) if entry["kind"] not in ("router", "bbmd") else None
        return tr(text) if text else ""

    @Slot(int, str, bool)
    def simDeviceFault(self, row, fault, on):
        """Accende o spegne un problema del dispositivo (DEVICE_FAULTS) della voce row, che deve essere in rete."""
        if not 0 <= row < len(self._sim_devices) or fault not in DEVICE_FAULTS:
            return
        entry = self._sim_devices[row]
        sim = self._sims.get(entry["id"])
        if sim is None:
            self.log(tr("BACnet: avvia il simulatore «{0}» prima di simularne un problema").format(entry["name"].strip()),
                     "warning")
            return
        sim.set_device_fault(fault, on)
        message = DEVICE_FAULT_LOG[fault][0 if on else 1]
        self.log(tr("BACnet: simulatore «{0}»: {1}").format(
            entry["name"].strip(), tr(message).format(str(sim_points.SLOW_S).replace(".", ","))),
            "warning" if on else "success")
        self._render_sim_list()
        self.simChanged.emit()

    @Slot(int, str, bool)
    def simObjectFault(self, row, fault, on):
        """Guasto, blocco o fuori servizio (OBJECT_FAULTS) dell'oggetto alla riga row di simRows."""
        sim = self._sim
        if sim is None or not 0 <= row < self._sim_rows.count or fault not in OBJECT_FAULTS:
            return
        item = self._sim_rows.get(row)
        self._thread(self._sim_fault_worker, sim, item["device"], item["key"], fault, bool(on))

    def _sim_fault_worker(self, sim, instance, key, fault, on):
        try:
            short = sim.set_object_fault(instance, key, fault, on)
            error = ""
        except bn.BacnetError as exc:
            short, error = key, str(exc)
        self._ui(self._sim_fault_done, instance, short, fault, on, error)

    def _sim_fault_done(self, instance, short, fault, on, error):
        # 7.17: il dispositivo con il suo nome, come nel resto del log
        name = next((d["name"].strip() for d in self._sim_devices if str(d["instance"]) == str(instance)), "")
        who = f"«{name}» (device,{instance})" if name else f"device,{instance}"
        if error:
            self.log(tr("BACnet: simulatore, {0} {1}: {2}").format(who, short, error), "error")
        else:
            text = tr(OBJECT_FAULTS[fault])
            self.log((tr("BACnet: simulatore, {0} {1} ora è {2}") if on
                      else tr("BACnet: simulatore, {0} {1} non è più {2}")).format(who, short, text),
                     "warning" if on else "success")
        self._refresh_sim()
