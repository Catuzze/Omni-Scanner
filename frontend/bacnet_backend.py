"""La sezione BACnet dell'app (7.0, versione di prova).

Un view-model separato da quello Modbus (frontend/backend.py), esposto al
QML come `bacnet`. Il log e' lo stesso dell'app: ogni riga passa da
Backend.log. Il protocollo lo fa core/bacnet.py; qui ci sono i campi, le
tabelle e i thread di lavoro, con la stessa regola del resto dell'app:
niente attese sul thread dell'interfaccia.
"""
import csv
import io
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QSettings, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface

from core import bacnet as bn
from core import bacnet_bvll as bvll
from core import bacnet_sim as sim_points
from core.bacnet_sim import COV_LOAD_PROFILE, CUSTOM_PROFILE, DEMO_ALL, PROFILES, SimulatedDevices
from core.ede import SETTABLE, build_ede
from core.edizione import DEMO_BRAND, ID as EDITION_ID, NAME
from core.version import VERSION

from .bacnet_sim_backend import SIM_FIELDS, SimulatorMixin
from .distech_backend import DistechMixin
from .viewmodel import ViewModel  # noqa: E402
from .models import ListModel
from core.i18n import N_, tr
from core.i18n import plural as i18n_plural

# 7.13.5: le opzioni del Who-Is (da istanza, a istanza, indirizzo) non si salvano: rimaste da un
# altro impianto, una ricerca che chiede solo a un'istanza sembra una rete con un solo dispositivo
WHO_IS_FILTERS = ("whoLow", "whoHigh", "whoAddress")
DEMO_NETWORK = f"{EDITION_ID}-scanner-demo"
PRIORITIES = [str(p) for p in range(1, 17)]


COV_HISTORY = 900                   # campioni per riga nel grafico del monitor COV
TRAFFIC_ROWS = 3000                 # righe mostrate nella vista del traffico
VALUES_MAX_AGE_S = 20               # riaprendo un dispositivo i valori si rileggono se piu' vecchi
GROUPS_OPEN_UP_TO = 40              # fino a tanti oggetti i gruppi di un dispositivo nascono aperti

# Esplora (7.0-beta4): i gruppi dell'albero, nell'ordine solito: (id, nome, tipi, icona)
ICON_NETWORK = "\ueb2f"            # lan
ICON_ROUTED = "\ue328"             # router
ICON_DEVICE = "\ue322"             # memory
ICON_ROUTER = "\ue328"
TREE_GROUPS = (
    ("ai", N_("Ingressi analogici"), ("analog-input",), "\ue890"),
    ("ao", N_("Uscite analogiche"), ("analog-output",), "\uebbe"),
    ("av", N_("Valori analogici"), ("analog-value", "large-analog-value", "integer-value", "positive-integer-value"),
     "\ue429"),
    ("bi", N_("Ingressi binari"), ("binary-input",), "\ue9f6"),
    ("bo", N_("Uscite binarie"), ("binary-output", "binary-lighting-output"), "\ue8ac"),
    ("bv", N_("Valori binari"), ("binary-value",), "\ue9f5"),
    ("msi", N_("Ingressi multistato"), ("multi-state-input",), "\ue896"),
    ("mso", N_("Uscite multistato"), ("multi-state-output",), "\ue241"),
    ("msv", N_("Valori multistato"), ("multi-state-value",), "\ue0ee"),
    ("values", N_("Altri valori"), ("character-string-value", "date-value", "time-value", "datetime-value",
                                "accumulator", "pulse-converter", "lighting-output", "timer", "staging"), "\ue574"),
    ("loop", N_("Regolatori (loop)"), ("loop",), "\ue863"),
    ("trend", N_("Registri"), ("trend-log", "trend-log-multiple"), "\ue6e1"),
    ("schedule", N_("Orari"), ("schedule",), "\ue8b5"),
    ("calendar", N_("Calendari"), ("calendar",), "\uebcc"),
    ("nc", N_("Classi di notifica"), ("notification-class",), "\ue7f4"),
    ("events", N_("Eventi"), ("event-enrollment", "notification-forwarder", "alert-enrollment"), "\ue153"),
    ("file", N_("File"), ("file",), "\ue873"),
    ("sv", N_("Viste strutturate"), ("structured-view",), "\ue97a"),
    ("program", N_("Programmi"), ("program", "command", "group", "global-group"), "\ue86f"),
    ("np", N_("Porte di rete"), ("network-port",), "\ue8be"),
    ("other", N_("Altri oggetti"), (), "\ue5d3"),
)
_GROUP_OF = {kind: group for group, _, kinds, _ in TREE_GROUPS for kind in kinds}
_GROUP_LABEL = {group: label for group, label, _, _ in TREE_GROUPS}
_GROUP_ICON = {group: icon for group, _, _, icon in TREE_GROUPS}


def type_icon(kind):
    """L'icona del gruppo di un tipo di oggetto (quella dell'albero)."""
    return _GROUP_ICON[_GROUP_OF.get(kind, "other")]


def plural(n, one, many):
    """'3 dispositivi': le parole nella lingua scelta (7.0)."""
    return i18n_plural(n, one, many)


def write_csv(path, text):
    """Il testo di csv.writer ha gia' i \r\n: newline="" evita che Windows li
    raddoppi (\r\r\n = una riga vuota ogni due in Excel)."""
    Path(path).write_text(text, encoding="utf-8-sig", newline="")


def numeric(value):
    """Un valore BACnet come numero per i grafici (active = 1, inactive = 0), None se non ha senso."""
    from bacpypes3.primitivedata import Boolean, Double, Enumerated, Integer, Real, Unsigned
    if isinstance(value, bn.RawValue):                  # oggetto o proprieta' proprietaria: se e' un numero solo
        value = value.single
    if isinstance(value, Boolean):
        return 1.0 if bool(value) else 0.0
    if isinstance(value, (Real, Double, Unsigned, Integer)):
        return float(value)
    if isinstance(value, Enumerated):
        return float(int(value))
    return None


def _reason(exc):
    """Il motivo di un lavoro non riuscito: il testo di BacnetError, o "errore interno" con il tipo
    per un'eccezione imprevista (7.18.4: prima il thread moriva e il dialogo restava occupato)."""
    if isinstance(exc, bn.BacnetError):
        return exc.message
    return tr("errore interno ({0}: {1})").format(type(exc).__name__, exc)


def _duration(seconds):
    seconds = int(round(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600} h {seconds % 3600 // 60} min"
    if seconds >= 60:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds} s"


class BacnetBackend(DistechMixin, SimulatorMixin, ViewModel):
    ui_error_text = N_("BACnet: errore interno UI: {0}: {1}")
    stateChanged = Signal()
    fieldsChanged = Signal()
    devicesChanged = Signal()
    objectsChanged = Signal()
    propertiesChanged = Signal()
    covChanged = Signal()
    covFocus = Signal(int)          # 7.18.2 (BS-07): la riga da mostrare (aggiunta o ripresa)
    # simChanged sta in SimulatorMixin: ridichiararlo qui ne fa due (bug dalla 7.13.1 alla 7.16)
    writeFinished = Signal(bool, str)
    renameFinished = Signal(int, bool, str)     # 7.13.3: dispositivo, riuscita, testo per il dialogo
    # 7.0-beta2
    trendChanged = Signal()
    scheduleChanged = Signal()
    alarmsChanged = Signal()
    notificationsChanged = Signal()
    toolsChanged = Signal()
    bbmdChanged = Signal()
    trafficChanged = Signal()
    treeChanged = Signal()
    covHistoryChanged = Signal()
    scheduleSaved = Signal(bool, str)
    navigate = Signal(str)                      # "trend" | "schedule" | "alarms" | "tools": la UI apre la pagina
    # 7.0-beta4: Esplora
    explorerChanged = Signal()
    selectionChanged = Signal()

    def __init__(self, log=None, parent=None):
        super().__init__(parent)
        self._log_fn = log or (lambda message, level="info": None)
        self._settings = QSettings()
        self.engine = bn.BacnetEngine()
        self._demo_sim = None
        self._state = "stopped"                  # stopped | starting | running | stopping
        self._error = ""
        self._interfaces = self._list_interfaces()
        default_if = self._interfaces[0]["value"] if self._interfaces else ""
        value = lambda key, default: str(self._settings.value(f"bacnet/{key}", default))  # noqa: E731
        self._fields = {
            "interface": value("interface", default_if), "port": value("port", "47808"),
            "bbmd": value("bbmd", ""), "timeout": value("timeout", "2"), "demo": value("demo", "false"),
            "sharePort": value("sharePort", "false"),
            # 7.13.5: i filtri del Who-Is valgono finche' l'app e' aperta (vedi WHO_IS_FILTERS)
            "whoLow": "", "whoHigh": "", "whoAddress": "",
            "whoWait": value("whoWait", "3"), "filter": "", "priority": value("priority", "16"),
            "covPoll": value("covPoll", "5"),
            "simInterface": value("simInterface", default_if), "simPort": value("simPort", "47808"),
            "simInstance": value("simInstance", "1234"), "simName": value("simName", f"{DEMO_BRAND} Simulatore"),
            "simProfile": value("simProfile", "Regolatore ambiente"), "simNetwork": "100",
            "simCovRate": "10", "simCovPoints": "50", "simCovMode": "steady", "simPeers": "",
            "bbmdAddress": value("bbmdAddress", ""), "toolDevice": "", "whoHasText": value("whoHasText", ""),
            "trafficFilter": "", "objectsView": value("objectsView", "Elenco"), "alarmScope": value("alarmScope", "tutti"),
            "trendLimit": value("trendLimit", "2000"),
            "treeFilter": "", "autoRefresh": value("autoRefresh", "0"),
        }
        if self._fields["interface"] not in [i["value"] for i in self._interfaces] and default_if:
            self._fields["interface"] = default_if
        for key in WHO_IS_FILTERS:               # quelli salvati dalle versioni prima della 7.13.5
            self._settings.remove(f"bacnet/{key}")
        # dispositivi (Who-Is)
        # niente ruolo "model": nei delegate QML e' il nome della riga intera
        self._devices = ListModel(("instance", "name", "address", "vendor", "modelName", "firmware", "apdu",
                                   "location", "state"), self)
        self._discovering = False
        self._discovery_phase = ""
        self._discovery_warning = False
        self._discovery_generation = 0
        # oggetti del dispositivo scelto
        self._objects = ListModel(("key", "short", "type", "instance", "name", "value", "units", "flags",
                                   "description", "settable", "alarm", "watchable"), self)
        self._object_cache = {}                  # istanza -> [righe complete] (anche per l'EDE)
        self._device = -1                        # il dispositivo aperto (dettaglio, comandi)
        self._loading = {}                       # istanza -> fase: oggetti in lettura
        self._refreshing = set()                 # istanze con i valori in rilettura silenziosa
        self._load_gen = {}                      # istanza -> generazione dell'ultima lettura
        self._load_errors = {}                   # istanza -> errore dell'ultima lettura
        self._phases = {}                        # istanza -> esito dell'ultima lettura
        self._values_at = {}                     # istanza -> quando si sono letti i valori
        self._refresh_failed = set()             # istanze con la rilettura dei valori che fallisce
        self._group_filter = None                # gruppo scelto nell'albero (elenco degli oggetti)
        # proprieta' dell'oggetto scelto
        # name: da mostrare ("proprietaria 512"); prop: l'identificatore vero, per scrivere;
        # full: il valore intero (elenchi un elemento per riga); kind: "" | "error" | "proprietary"
        self._properties = ListModel(("name", "value", "prop", "full", "kind"), self)
        self._object_key = ""
        self._object_detail = {}
        self._properties_loading = False
        self._properties_generation = 0
        # monitor COV
        self._cov = ListModel(("covKey", "device", "object", "name", "value", "units", "flags", "mode",
                               "updated", "count", "error"), self)
        self._cov_active = set()                 # chiavi del motore delle righe attive
        self._init_simulator()        # frontend/bacnet_sim_backend.py (7.13.1)
        self._init_distech()          # frontend/distech_backend.py (7.22): EC-gfxProgram
        # --- 7.0-beta2: registri (trend log)
        self._trend_key = ""
        self._trend_info = {}
        self._trend_series = []
        self._trend_records = []
        self._trend_rows = ListModel(("time", "value", "flags", "kind"), self)
        self._trend_loading = False
        self._trend_phase = ""
        self._trend_generation = 0
        # orari e calendari
        self._sched_key = ""
        self._sched = {}
        self._sched_loading = False
        self._sched_phase = ""
        self._sched_generation = 0
        # allarmi e notifiche
        self._alarms = ListModel(("device", "object", "short", "name", "state", "stateText", "ackText", "needsAck",
                                  "transition", "time", "value", "priority", "notifyType", "stale"), self)
        self._alarms_loading = False
        self._alarms_phase = ""
        self._alarms_generation = 0
        self._notifications = ListModel(("time", "device", "object", "name", "change", "tone", "message", "values",
                                         "notifyType"), self)
        self._unread = 0
        self._subscriptions = {}                 # istanza -> [notification class]
        # strumenti
        self._tool_text = {}
        self._tool_busy = set()
        self._who_has = ListModel(("device", "address", "object", "short", "name"), self)
        self._routers = ListModel(("address", "networks"), self)
        # BBMD (7.5): le tabelle mostrate sono sempre quelle del BBMD in _bbmd["target"]
        self._bdt = ListModel(("address", "mask", "forward", "note"), self)
        self._fdt = ListModel(("address", "ttl", "remaining", "note"), self)
        self._bdt_read = []                      # la BDT come l'ha data il BBMD
        self._bdt_draft = []                     # la BDT in modifica, non ancora scritta
        self._fdt_read = []
        self._bbmd = self._bbmd_empty()
        self._fd_code = None                     # iscrizione al BBMD della barra: None, 0, -1 o il rifiuto
        self._fd_poll_app = None
        self._fd_timer = QTimer(self)
        self._fd_timer.setInterval(5000)
        self._fd_timer.timeout.connect(self._poll_foreign)
        self._fd_timer.start()
        # traffico
        self._traffic = ListModel(("time", "dir", "peer", "service", "invoke", "kind", "detail"), self)
        self._traffic_all = deque(maxlen=20000)
        self._traffic_pending = deque()
        self._traffic_on = False
        self._traffic_timer = QTimer(self)
        self._traffic_timer.setInterval(300)
        self._traffic_timer.timeout.connect(self._flush_traffic)
        # albero delle viste strutturate
        self._tree = ListModel(("depth", "kind", "key", "label"), self)
        self._tree_loading = False
        self._tree_phase = ""
        self._tree_device = -1
        # Esplora: l'albero di reti, dispositivi, gruppi e oggetti
        self._explorer = ListModel(("id", "depth", "kind", "label", "sub", "value", "units", "tone", "icon",
                                    "expanded", "expandable", "device", "key", "type", "busy", "alarms"), self)
        self._net_devices = ListModel(("instance", "name", "address", "vendor", "modelName", "firmware", "apdu",
                                       "location", "state", "objects"), self)
        self._node_open = {}                     # nodo -> aperto (scelto a mano; altrimenti il predefinito)
        self._selected = ""                      # nodo scelto: net:local, dev:1001, grp:1001:ai, obj:1001:analog-input,1
        self._pending_reveal = None              # (istanza, oggetto) da mostrare quando arrivano gli oggetti
        self._tree_timer = QTimer(self)
        self._tree_timer.setSingleShot(True)
        self._tree_timer.setInterval(40)
        self._tree_timer.timeout.connect(self._render_explorer)
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(1000)
        self._auto_timer.timeout.connect(self._auto_refresh_tick)
        self._auto_timer.start()
        # grafico del monitor COV
        self._cov_history = {}
        self._cov_history_dirty = False
        self._cov_history_timer = QTimer(self)
        self._cov_history_timer.setInterval(500)
        self._cov_history_timer.timeout.connect(self._flush_cov_history)
        self._cov_history_timer.start()
        self.engine.event_callback = lambda event: self._ui(self._on_event, event)

    # =================================================================
    # infrastruttura
    # =================================================================
    def log(self, message, level="info"):
        try:
            self._log_fn(message, level, "bacnet")
        except TypeError:                         # un log senza protocollo (prove)
            self._log_fn(message, level)

    def diagnostics(self):
        """Una riga per Copia diagnostica."""
        state = {"stopped": tr("fermo"), "starting": tr("in avvio"), "running": tr("attivo"), "stopping": tr("in arresto")}
        text = f"BACnet: {state.get(self._state, self._state)}" + (f" · {self.engine.endpoint}" if self.engine.endpoint else "")
        text += (tr(" · {0} dispositivi · {1} aperti · COV {2} · allarmi {3} · notifiche {4}").format(self._devices.count, len(self._object_cache), len(self._cov_active), self.alarmCount, self._notifications.count))
        if self._traffic_on:
            text += " · " + tr("traffico in cattura ({0})").format(len(self._traffic_all))
        if self._sims:
            text += " · " + tr("simulatore: {0}").format(", ".join(sim.endpoint for sim in self._sims.values()))
        if self.foreignStatus:
            text += " · " + self.foreignStatus
        return text

    @staticmethod
    def _list_interfaces():
        """Schede di rete IPv4 attive: '192.168.1.10/24' con il nome della scheda."""
        out, loopback = [], []
        for iface in QNetworkInterface.allInterfaces():
            flags = iface.flags()
            if not flags & QNetworkInterface.IsUp:
                continue
            for entry in iface.addressEntries():
                ip = entry.ip()
                if ip.protocol() != QAbstractSocket.IPv4Protocol:
                    continue
                prefix = entry.prefixLength() if entry.prefixLength() > 0 else 24
                value = f"{ip.toString()}/{prefix}"
                item = {"value": value, "label": f"{value}  ·  {iface.humanReadableName()}"}
                (loopback if flags & QNetworkInterface.IsLoopBack else out).append(item)
        return out + loopback

    # =================================================================
    # stato e campi
    # =================================================================
    @Property(str, notify=stateChanged)
    def state(self):
        return self._state

    @Property(bool, notify=stateChanged)
    def running(self):
        return self._state == "running"

    @Property(str, notify=stateChanged)
    def endpoint(self):
        return self.engine.endpoint

    @Property(str, notify=stateChanged)
    def error(self):
        return self._error

    @Property(bool, notify=stateChanged)
    def demo(self):
        return self.engine.mode == "virtual"

    @Property(str, notify=stateChanged)
    def endpointShort(self):
        """Per la barra: con la porta condivisa quella e la porta dell'app, che non
        stanno nei 170 px insieme all'indirizzo."""
        if self.engine.shared_port and not self.engine.bbmd:
            return tr("{0} condivisa · :{1}").format(self.engine.shared_port, self.engine.local_port)
        return self.engine.endpoint

    @Property(str, notify=stateChanged)
    def foreignStatus(self):
        """Entrati via BBMD: 'iscritto', 'nessuna risposta' o il rifiuto; vuoto senza BBMD."""
        if self._state != "running" or not self.engine.bbmd:
            return ""
        return {None: tr("Iscrizione al BBMD…"), 0: tr("Iscritto al BBMD"),
                -1: tr("BBMD: nessuna risposta")}.get(self._fd_code, tr("BBMD: iscrizione rifiutata"))

    @Property(str, notify=stateChanged)
    def foreignTone(self):
        if self._state != "running" or not self.engine.bbmd:
            return ""
        return {None: "neutral", 0: "success", -1: "warning"}.get(self._fd_code, "danger")

    @Property(str, notify=stateChanged)
    def foreignDetail(self):
        if self._state != "running" or not self.engine.bbmd:
            return tr("Inserisci il BBMD e avvia BACnet: l'app si registra come Foreign Device per ricevere i broadcast della rete remota.")
        if self._fd_code is None:
            return tr("In attesa della risposta alla registrazione. Il BBMD deve consentire i Foreign Device.")
        if self._fd_code == 0:
            return tr("Il BBMD ha accettato la registrazione. Il rinnovo è automatico. Cerca i dispositivi per verificare anche le risposte BACnet.")
        if self._fd_code == -1:
            return tr("Registrazione non confermata. Controlla IP e porta del BBMD, routing e firewall UDP in entrambe le direzioni. L'app continua a controllare lo stato.")
        return bvll.result_text(self._fd_code)

    @Slot()
    def _poll_foreign(self, wait=0.0):
        """Osserva anche scadenza e rinnovo; una sola richiesta in volo per sessione."""
        app, bbmd = self.engine.app, self.engine.bbmd
        if self._state != "running" or not bbmd or app is None or self._fd_poll_app is app:
            return
        self._fd_poll_app = app

        def work():
            try:
                code = self.engine.foreign_registration(wait)
            except bn.BacnetError:
                code = -1
            self._ui(self._foreign_polled, app, bbmd, code)

        self._thread(work)

    def _foreign_polled(self, app, bbmd, code):
        if self._fd_poll_app is app:
            self._fd_poll_app = None
        if self.engine.app is not app or self._state != "running" or self.engine.bbmd != bbmd:
            return
        if code != self._fd_code:
            self._foreign_checked(bbmd, code)

    def _foreign_checked(self, bbmd, code):
        if self._state != "running" or self.engine.bbmd != bbmd:
            return
        self._fd_code = code
        if code is None:
            self.stateChanged.emit()
            return
        if code == 0:
            self.log(tr("BACnet: iscritto come Foreign Device al BBMD {0}: i Who-Is passano dal BBMD").format(bbmd),
                     "success")
        elif code == -1:
            self.log(tr("BACnet: il BBMD {0} non risponde all'iscrizione come Foreign Device, quindi i Who-Is in "
                        "broadcast non partono. Controlla indirizzo e porta del BBMD e il firewall; nella pagina "
                        "Strumenti si possono leggere le sue tabelle").format(bbmd), "warning")
        else:
            self.log(tr("BACnet: il BBMD {0} ha rifiutato l'iscrizione come Foreign Device ({1}), quindi i Who-Is in "
                        "broadcast non partono").format(bbmd, bvll.result_text(code)), "error")
        self.stateChanged.emit()

    @Property("QVariantMap", notify=fieldsChanged)
    def fields(self):
        return self._fields

    @Property("QVariantList", notify=fieldsChanged)
    def interfaces(self):
        return self._interfaces

    @Property("QVariantList", constant=True)
    def profiles(self):
        return list(PROFILES) + [CUSTOM_PROFILE, COV_LOAD_PROFILE]

    @Property("QVariantList", constant=True)
    def priorities(self):
        return PRIORITIES

    @Property(int, constant=True)
    def demoDevices(self):
        return len(DEMO_ALL)

    @Slot(str, str)
    def setField(self, key, value):
        if key not in self._fields or self._fields[key] == value:
            return
        if key in SIM_FIELDS:
            self._set_sim_field(key, value)
            return
        self._fields[key] = value
        if key not in ("filter", "trafficFilter", "toolDevice", "treeFilter") + WHO_IS_FILTERS:
            self._settings.setValue(f"bacnet/{key}", value)
        if key == "filter":
            self._render_objects()
        if key == "trafficFilter":
            self._render_traffic()
        if key == "treeFilter":
            self._render_explorer()
        if key in ("bbmdAddress", "bbmd"):
            self._bbmd_target_changed()
        self.fieldsChanged.emit()

    @Slot()
    def refreshInterfaces(self):
        self._interfaces = self._list_interfaces()
        self.fieldsChanged.emit()

    def _set_state(self, state, error=None):
        self._state = state
        if error is not None:
            self._error = error
        self.stateChanged.emit()

    # =================================================================
    # avvio e arresto
    # =================================================================
    @Slot()
    def toggle(self):
        if self._state == "running":
            self.stop()
        elif self._state == "stopped":
            self.start()

    @Slot()
    def start(self):
        if self._state != "stopped":
            return
        f = self._fields
        demo = f["demo"] == "true"
        try:
            timeout = float(str(f["timeout"]).replace(",", "."))
            if not 0.2 <= timeout <= 30:
                raise ValueError
        except ValueError:
            self._set_state("stopped", tr("Timeout: da 0,2 a 30 secondi"))
            self.log(tr("BACnet non avviato: timeout non valido (da 0,2 a 30 s)"), "error")
            return
        self._set_state("starting", "")

        def work():
            try:
                if demo:
                    self._demo_sim = SimulatedDevices()
                    self._demo_sim.start_virtual(DEMO_NETWORK)
                    self.engine.start_virtual(DEMO_NETWORK, loop_thread=self._demo_sim.loop_thread,
                                              timeout_s=timeout)
                else:
                    self.engine.start_ip(f["interface"], f["port"], bbmd=f["bbmd"].strip() or None,
                                         timeout_s=timeout, share_port=f["sharePort"] == "true")
            except bn.BacnetError as exc:
                self._stop_demo()
                self._ui(self._started, False, exc.message)
                return
            except Exception as exc:
                self._stop_demo()
                self._ui(self._started, False, tr("errore interno {0}: {1}").format(type(exc).__name__, exc))
                return
            self._ui(self._started, True, "")

        self._thread(work)

    def _started(self, ok, message):
        if not ok:
            self._set_state("stopped", message)
            self.log(tr("BACnet non avviato: {0}").format(message), "error")
            return
        self._set_state("running", "")
        if self.engine.mode == "virtual":
            self.log(tr("BACnet avviato in Demo: rete virtuale con {0} simulati, di cui due dietro un router sulla rete "
                        "2001 (nessuna porta di rete aperta)").format(plural(len(DEMO_ALL), 'dispositivo', 'dispositivi')), "success")
        else:
            self.log(tr("BACnet avviato su {0}").format(self.engine.endpoint), "success")
            if self.engine.shared_port and not self.engine.bbmd:
                self.log(tr("BACnet: porta {0} condivisa con gli altri programmi: l'app riceve lì i broadcast "
                            "e parla con i dispositivi dalla porta {1}").format(
                    self.engine.shared_port, self.engine.local_port))
            if self.engine.shared_warning:
                self.log(tr("BACnet: {0}").format(self.engine.shared_warning), "warning")
        self._fd_code = None
        if self.engine.bbmd:
            self._poll_foreign(4.0)
        self.stateChanged.emit()

    def _stop_demo(self):
        if self._demo_sim is not None:
            try:
                self._demo_sim.stop()
            except Exception:
                pass
            self._demo_sim = None

    @Slot()
    def stop(self):
        if self._state != "running":
            return
        self._set_state("stopping")
        self._discovery_generation += 1
        for instance in list(self._load_gen):
            self._load_gen[instance] += 1
        self._loading.clear()
        self._refreshing.clear()
        self._pending_reveal = None
        self._properties_generation += 1
        self._discovering = False
        self._properties_loading = False
        self._cov_active = set()
        for item in self._cov.items:
            item["mode"], item["error"] = tr("fermo"), ""
        self._cov.replace(self._cov.items)
        self._trend_generation += 1
        self._sched_generation += 1
        self._alarms_generation += 1
        self._trend_loading = self._sched_loading = self._alarms_loading = self._tree_loading = False
        self._tool_busy = set()
        self._subscriptions = {}

        def work():
            try:
                self.engine.stop()
            finally:
                self._stop_demo()
            self._ui(self._stopped)

        self._thread(work)

    def _stopped(self):
        self._set_state("stopped", "")
        self.devicesChanged.emit()
        self.objectsChanged.emit()
        self.covChanged.emit()
        for signal in (self.trendChanged, self.scheduleChanged, self.alarmsChanged, self.toolsChanged, self.treeChanged):
            signal.emit()
        self._render_explorer()
        self.log(tr("BACnet fermato"))

    # =================================================================
    # dispositivi (Who-Is)
    # =================================================================
    @Property(QObject, constant=True)
    def devices(self):
        return self._devices

    @Property(bool, notify=devicesChanged)
    def discovering(self):
        return self._discovering

    @Property(str, notify=devicesChanged)
    def discoveryPhase(self):
        return self._discovery_phase

    @Property(bool, notify=devicesChanged)
    def discoveryWarning(self):
        """La ricerca non e' andata (errore, nessuna risposta): la riga in giallo."""
        return self._discovery_warning

    @Slot()
    def discoverViaBbmd(self):
        if self.engine.bbmd and self._fd_code == 0:
            self.discover(via_bbmd=True)

    @Slot(int)
    def discoverDevice(self, instance):
        """7.13.5: "Chiedi di nuovo solo a lui": un Who-Is per quell'istanza, una volta sola. Prima
        scriveva l'istanza nelle opzioni, che restavano: ogni ricerca dopo chiedeva solo a lui."""
        self.discover(only=int(instance))

    @Slot()
    def discover(self, via_bbmd=False, only=None):
        if self._state != "running" or self._discovering:
            return
        f = dict(self._fields)
        if via_bbmd:
            # La prova guidata cerca in broadcast senza i filtri dell'ultima ricerca manuale.
            f.update(whoAddress="", whoLow="", whoHigh="")
        if only is not None:                     # un dispositivo solo, senza toccare le opzioni
            f.update(whoAddress="", whoLow=str(only), whoHigh=str(only))
        try:
            low = int(f["whoLow"]) if f["whoLow"].strip() else None
            high = int(f["whoHigh"]) if f["whoHigh"].strip() else None
            for v in (low, high):
                if v is not None and not 0 <= v <= 4194303:
                    raise ValueError(tr("istanza fuori da 0–4194303"))
            if low is not None and high is not None and low > high:
                low, high = high, low
            wait = float(str(f["whoWait"]).replace(",", "."))
            if not 0.5 <= wait <= 60:
                raise ValueError(tr("attesa da 0,5 a 60 secondi"))
            address = f["whoAddress"].strip() or None
            if address:
                bn.parse_address(address)
        except ValueError as exc:
            self._discovery_warning = True
            self._discovery_phase = tr("Who-Is non inviato: {0}").format(exc)
            self.devicesChanged.emit()
            self.log(tr("BACnet: Who-Is non inviato ({0})").format(exc), "error")
            return
        self._discovery_generation += 1
        generation = self._discovery_generation
        self._discovering = True
        where = tr("all'indirizzo {0}").format(address) if address else tr("in broadcast")
        span = (f", istanze {low if low is not None else 0}–{high if high is not None else 4194303}"
                if low is not None or high is not None else "")
        self._discovery_warning = False
        self._discovery_phase = tr("Who-Is {0}{1}: attesa delle risposte per {2:g} s…").format(where, span, wait)
        self.devicesChanged.emit()
        self.log(f"BACnet: Who-Is {where}{span}, attesa {wait:g} s")

        def work():
            try:
                found = self.engine.who_is(low, high, address, wait)
            except bn.BacnetError as exc:
                self._ui(self._discovered, generation, None, exc.message)
                return
            # 7.18.4: lo stato dell'iscrizione al BBMD si chiede qui, nel lavoro: prima lo chiedeva
            # _discovered sul thread dell'interfaccia, che aspettava il loop BACnet fino a 2 s
            foreign = self._foreign_read() if not found else None
            self._ui(self._discovered, generation, found, "", foreign)
            for index, device in enumerate(found, start=1):
                if generation != self._discovery_generation:
                    return
                self._ui(self._set_discovery_phase, generation,
                         tr("Lettura dei dati dei dispositivi: {0} di {1}").format(index, len(found)))
                try:
                    details = self.engine.device_details(device["instance"])
                    self._ui(self._device_details, generation, device["instance"], details, "")
                except bn.BacnetError as exc:
                    self._ui(self._device_details, generation, device["instance"], None, exc.message)
            self._ui(self._discovery_done, generation, len(found))

        self._thread(work)

    def _set_discovery_phase(self, generation, text):
        if generation == self._discovery_generation:
            self._discovery_warning = False
            self._discovery_phase = text
            self.devicesChanged.emit()

    def _discovered(self, generation, found, error, foreign=None):
        if generation != self._discovery_generation:
            return
        if found is None:
            self._discovering = False
            self._discovery_warning = True
            self._discovery_phase = tr("Who-Is non riuscito: {0}").format(error)
            self.devicesChanged.emit()
            self.log(tr("BACnet: Who-Is non riuscito ({0})").format(error), "error")
            return
        known = {d["instance"]: d for d in self._devices.items}
        virtual = self.engine.mode == "virtual"
        for device in found:
            old = known.get(device["instance"], {})
            address = self._address_text(device["address"], device.get("network"), virtual)
            known[device["instance"]] = {
                "instance": device["instance"], "name": old.get("name", ""), "address": address,
                "vendor": old.get("vendor", f"vendor {device['vendorId']}"), "modelName": old.get("modelName", ""),
                "firmware": old.get("firmware", ""),
                "apdu": f"{device['maxApdu']} · {self._segmentation_text(device['segmentation'])}",
                "location": old.get("location", ""), "state": "ok",
                # i dati da cui vengono address e apdu (rifatti se cambia la lingua)
                "network": device.get("network"), "rawAddress": device["address"], "virtual": virtual,
                "vendorId": device["vendorId"],          # 7.22: per riconoscere i controller Distech
                "maxApdu": device["maxApdu"], "segmentation": device["segmentation"],
            }
        self._devices.replace([known[i] for i in sorted(known)])
        self._schedule_tree()
        text = plural(len(found), "dispositivo ha risposto", "dispositivi hanno risposto")
        self.log(tr("BACnet: {0} al Who-Is").format(text) + (f" ({', '.join(str(d['instance']) for d in found[:20])}"
                                                + (", …" if len(found) > 20 else "") + ")" if found else ""),
                 "success" if found else "warning")
        if not found:
            self._discovery_warning = True
            self._discovery_phase = (tr("Nessuna risposta: controlla scheda di rete e sottorete, il firewall di "
                                     "Windows (porta UDP ") + self._fields["port"] + tr(") o prova con l'indirizzo "
                                     "del dispositivo"))
            code = self._foreign_apply(foreign)
            if code not in (None, 0):
                reason = tr("non risponde") if code == -1 else bvll.result_text(code)
                self._discovery_phase = tr("Nessuna risposta: l'iscrizione al BBMD {0} non è riuscita ({1}), e senza "
                                           "il Who-Is in broadcast non parte. Controlla il BBMD nella barra in alto, "
                                           "o prova con l'indirizzo del dispositivo").format(self.engine.bbmd, reason)
        self.devicesChanged.emit()

    def _foreign_read(self):
        """Nel lavoro: lo stato dell'iscrizione al BBMD adesso (BACpypes3 riprova ogni 5 s).
        None senza BBMD; ("ok", codice) o ("error", None) se la domanda non e' riuscita."""
        if not self.engine.bbmd:
            return None
        try:
            return ("ok", self.engine.foreign_registration(0))
        except bn.BacnetError:
            return ("error", None)

    def _foreign_apply(self, foreign):
        """Sul thread dell'interfaccia: aggiorna lo stato con il risultato di _foreign_read."""
        if foreign is None:
            return None
        state, code = foreign
        if state != "ok":
            return self._fd_code
        if code != self._fd_code:
            self._fd_code = code
            self.stateChanged.emit()
        return code

    @staticmethod
    def _address_text(address, network, virtual):
        """'1' -> 'MAC 1 (virtuale)'; '2001:5' -> 'rete 2001 · MAC 5' (dietro un router)."""
        if network is not None:
            mac = address.split(":", 1)[1] if ":" in address else address
            return tr("rete {0} · MAC {1}").format(network, mac)
        return tr("MAC {0} (virtuale)").format(address) if virtual else address

    @staticmethod
    def _segmentation_text(value):
        return {"segmented-both": tr("segm. sì"), "no-segmentation": tr("segm. no"),
                "segmented-transmit": tr("segm. in invio"), "segmented-receive": tr("segm. in ricezione")}.get(value, value)

    def _device_details(self, generation, instance, details, error):
        if generation != self._discovery_generation:
            return
        for row, item in enumerate(self._devices.items):
            if item["instance"] != instance:
                continue
            if details is None:
                self._devices.update(row, {"state": tr("non risponde"), "name": tr("(non risponde: {0})").format(error)})
            else:
                self._devices.update(row, {
                    "name": details.get("object-name", ""), "vendor": details.get("vendor-name") or item["vendor"],
                    "modelName": details.get("model-name", ""), "firmware": details.get("firmware-revision", ""),
                    "location": details.get("location", ""), "state": "ok"})
            break
        self._schedule_tree()

    def _discovery_done(self, generation, count):
        if generation != self._discovery_generation:
            return
        self._discovering = False
        if count:
            self._discovery_warning = False
            self._discovery_phase = tr("{0} alle {1}").format(plural(count, 'dispositivo', 'dispositivi'),
                                                             f"{datetime.now():%H:%M:%S}")
        self.devicesChanged.emit()

    @Slot()
    def clearDevices(self):
        self._devices.replace([])
        if self._selected:
            self._selected = ""
            self.selectionChanged.emit()
        self.devicesChanged.emit()
        self._render_explorer()

    # =================================================================
    # oggetti dei dispositivi (7.0-beta4: ogni dispositivo si legge per
    # conto suo, cosi' nell'albero di Esplora se ne aprono piu' insieme)
    # =================================================================
    @Property(QObject, constant=True)
    def objects(self):
        return self._objects

    @Property(int, notify=objectsChanged)
    def device(self):
        return self._device

    @Property(str, notify=objectsChanged)
    def deviceTitle(self):
        for item in self._devices.items:
            if item["instance"] == self._device:
                name = item["name"] or f"device,{self._device}"
                return f"{name}  ·  device,{self._device}  ·  {item['address']}"
        return f"device,{self._device}" if self._device >= 0 else ""

    @Property("QVariantMap", notify=objectsChanged)
    def deviceInfo(self):
        """Il dispositivo aperto, per la testata del dettaglio in Esplora."""
        if self._device < 0:
            return {}
        item = next((d for d in self._devices.items if d["instance"] == self._device), {})
        rows = self._object_cache.get(self._device)
        objects = [r for r in rows or [] if r["type"] != "device"]
        return {
            "instance": self._device, "name": item.get("name", ""), "address": item.get("address", ""),
            "vendor": item.get("vendor", ""), "modelName": item.get("modelName", ""),
            "firmware": item.get("firmware", ""), "apdu": item.get("apdu", ""),
            "location": item.get("location", ""), "state": item.get("state", ""),
            "loaded": rows is not None, "objects": len(objects),
            "alarms": sum(1 for r in objects if r["alarm"]),
            "views": any(r["type"] == "structured-view" for r in objects),
            "error": self._load_errors.get(self._device, ""),
            # 7.22: controller Distech e l'IP con cui aprire EC-gfxProgram ("" se non si puo')
            "distech": self.isDistech(self._device), "gfxHost": self._gfx_host(item),
        }

    @Property(bool, notify=objectsChanged)
    def objectsLoading(self):
        return self._device in self._loading

    @Property(str, notify=objectsChanged)
    def objectsPhase(self):
        return self._loading.get(self._device) or self._phases.get(self._device, "")

    @Property(int, notify=objectsChanged)
    def objectsTotal(self):
        return len(self._object_cache.get(self._device, []))

    @Property(str, notify=objectsChanged)
    def objectsGroup(self):
        """Il gruppo scelto nell'albero ("" = tutti gli oggetti del dispositivo)."""
        return self._group_filter or ""

    def _set_device(self, instance):
        """Il dispositivo di cui si mostrano gli oggetti e a cui vanno i comandi."""
        instance = int(instance)
        if instance == self._device:
            return False
        if instance != self._tree_device:
            self._tree.replace([])
            self._tree_phase = ""
            self._tree_device = -1
            self.treeChanged.emit()
        self._device = instance
        self._group_filter = None
        self._clear_object()
        self._render_objects()
        self.objectsChanged.emit()
        return True

    def _clear_object(self):
        if not self._object_key and not self._properties.count:
            return
        self._object_key = ""
        self._object_detail = {}
        self._properties_generation += 1
        self._properties_loading = False
        self._properties.replace([])
        self.propertiesChanged.emit()

    @Slot(int)
    def openDevice(self, instance):
        """Apre un dispositivo (anche dalle altre pagine): lo sceglie nell'albero
        di Esplora e legge gli oggetti, dalla memoria se gia' letti."""
        self._open_device(int(instance))
        self._select(f"dev:{int(instance)}")

    def _open_device(self, instance):
        if not self._set_device(instance) and self._group_filter:
            self._group_filter = None                # dal gruppo al dispositivo: tutti gli oggetti
            self._render_objects()
            self.objectsChanged.emit()
        self._clear_object()
        self._node_open[self._net_node(instance)] = True
        self._node_open[f"dev:{instance}"] = True
        if self._state == "running":
            if instance in self._object_cache:
                if time.monotonic() - self._values_at.get(instance, 0) > VALUES_MAX_AGE_S:
                    self._refresh_values(instance, quiet=False)
            elif instance not in self._loading:
                self._load_objects(instance)
        self._schedule_tree()

    @Slot()
    def reloadObjects(self):
        if self._device >= 0 and self._state == "running":
            self._object_cache.pop(self._device, None)
            self._render_objects()
            self._load_objects(self._device)

    @Slot(int)
    def reloadDevice(self, instance):
        """Rilegge da capo l'elenco degli oggetti di un dispositivo dell'albero."""
        instance = int(instance)
        if self._state != "running" or instance in self._loading:
            return
        self._object_cache.pop(instance, None)
        self._node_open[f"dev:{instance}"] = True
        if instance == self._device:
            self._render_objects()
        self._load_objects(instance)

    def _next_load(self, instance, phase):
        generation = self._load_gen.get(instance, 0) + 1
        self._load_gen[instance] = generation
        self._loading[instance] = phase
        self._refreshing.discard(instance)
        self._load_errors.pop(instance, None)
        if instance == self._device:
            self.objectsChanged.emit()
        self._schedule_tree()
        return generation

    def _load_objects(self, instance):
        generation = self._next_load(instance, tr("Lettura dell'elenco degli oggetti di {0}…").format(self._who(instance)))
        self._thread(self._objects_work, instance, generation)

    @Slot()
    def loadAllObjects(self):
        """Legge gli oggetti di tutti i dispositivi trovati, uno dopo l'altro: poi
        la ricerca dell'albero e l'EDE valgono per tutta la rete."""
        if self._state != "running":
            return
        todo = [d["instance"] for d in self._devices.items
                if d["instance"] not in self._object_cache and d["instance"] not in self._loading
                and d.get("state") == "ok"]
        if not todo:
            self.log(tr("BACnet: gli oggetti di tutti i dispositivi sono già letti"))
            return
        jobs = [(instance, self._next_load(instance, tr("In coda per la lettura degli oggetti…"))) for instance in todo]
        self.log(tr("BACnet: lettura degli oggetti di {0}, uno alla volta").format(plural(len(todo), 'dispositivo', 'dispositivi')))

        def work():
            for instance, generation in jobs:
                if self._load_gen.get(instance) != generation or self._state != "running":
                    continue
                self._ui(self._objects_progress, instance, generation,
                         tr("Lettura dell'elenco degli oggetti di {0}…").format(self._who(instance)))
                self._objects_work(instance, generation)

        self._thread(work)

    def _objects_work(self, instance, generation):
        """Nel thread di lavoro: elenco, nomi e valori degli oggetti di un dispositivo."""
        started = time.monotonic()
        try:
            oids = self.engine.object_list(
                instance, progress=lambda done, total: self._ui(
                    self._objects_progress, instance, generation,
                    tr("Elenco degli oggetti: {0} di {1} (uno alla volta, il dispositivo non manda l'elenco intero)").format(done, total)))
            self._ui(self._objects_progress, instance, generation,
                     tr("{0}: lettura di nomi e valori…").format(plural(len(oids), 'oggetto', 'oggetti')))
            rows = self.engine.objects_summary(
                instance, oids, progress=lambda done, total: self._ui(
                    self._objects_progress, instance, generation, tr("Nomi e valori: {0} di {1}").format(done, total)))
        except bn.BacnetError as exc:
            self._ui(self._objects_loaded, instance, generation, None, exc.message, 0)
            return
        except Exception as exc:
            self._ui(self._objects_loaded, instance, generation, None,
                     tr("errore interno {0}: {1}").format(type(exc).__name__, exc), 0)
            return
        self._ui(self._objects_loaded, instance, generation, [self._object_row(r) for r in rows], "",
                 time.monotonic() - started)

    def _objects_progress(self, instance, generation, text):
        if self._load_gen.get(instance) == generation and instance in self._loading:
            self._loading[instance] = text
            if instance == self._device:
                self.objectsChanged.emit()
            self._schedule_tree()

    @staticmethod
    def _object_row(summary):
        oid = summary["oid"]
        values = summary["values"]
        kind = str(oid[0])
        present = values.get("present-value")
        value = bn.format_value(present) if "present-value" in values and present is not None else ""
        states = []
        if kind.startswith("binary"):
            inactive, active = values.get("inactive-text"), values.get("active-text")
            if inactive is not None or active is not None:
                states = [bn.format_value(inactive) if inactive is not None else "inactive",
                          bn.format_value(active) if active is not None else "active"]
                if value in ("active", "inactive"):
                    label = states[1] if value == "active" else states[0]
                    value = f"{label} ({value})" if label != value else value
        elif kind.startswith("multi-state"):
            texts = values.get("state-text")
            if texts:
                states = [bn.format_value(t) for t in texts]
                if present is not None and 1 <= int(present) <= len(states):
                    value = f"{states[int(present) - 1]} ({int(present)})"
        extra = bn.EXTRA_VALUE.get(kind)
        if extra and values.get(extra) is not None:
            raw = values.get(extra)
            value = {"record-count": tr("{0} record").format(bn.format_value(raw)),
                     "file-size": f"{bn.format_value(raw)} byte",
                     "notification-class": tr("classe {0}").format(bn.format_value(raw))}.get(extra, bn.format_value(raw))
            if kind == "calendar":
                value = tr("oggi sì") if bn.format_value(raw) == tr("sì") else tr("oggi no")
        flags = bn.format_value(values.get("status-flags")) if values.get("status-flags") is not None else ""
        flags = "" if flags == "—" else flags
        units_raw = values.get("units")
        name = values.get("object-name")
        description = values.get("description")
        return {
            "key": bn.object_text(oid), "short": bn.object_short(oid), "type": kind, "instance": int(oid[1]),
            "name": bn.format_value(name) if name is not None else "", "value": value,
            "units": bn.format_units(units_raw), "unitsRaw": str(units_raw) if units_raw is not None else "",
            "flags": flags, "description": bn.format_value(description) if description is not None else "",
            "settable": kind in SETTABLE, "alarm": bool(flags), "states": states, "watchable": kind in bn.VALUE_TYPES,
            "raw": bn.format_value(present) if present is not None else "",
        }

    @staticmethod
    def _display_value(row, text):
        """Il valore come nell'elenco: per binari e multistato anche il testo dello stato."""
        kind, states = row["type"], row.get("states") or []
        if kind.startswith("binary") and len(states) == 2 and text in ("active", "inactive"):
            label = states[1] if text == "active" else states[0]
            return f"{label} ({text})" if label != text else text
        if kind.startswith("multi-state") and states:
            try:
                number = int(float(text))
            except ValueError:
                return text
            if 1 <= number <= len(states):
                return f"{states[number - 1]} ({number})"
        return text

    def _cache_row(self, instance, key):
        return next((r for r in self._object_cache.get(instance, []) if r["key"] == key), None)

    def _apply_present(self, instance, key, text=None, flags=None):
        """Un valore nuovo di un oggetto (COV, proprieta' rilette): nell'elenco e nell'albero."""
        row = self._cache_row(instance, key)
        if row is None or row["type"] not in bn.VALUE_TYPES:
            return
        patch = {}
        if text is not None and text != row["raw"]:
            patch["raw"] = text
            patch["value"] = self._display_value(row, text)
        if flags is not None:
            flags = "" if flags == "—" else flags
            if flags != row["flags"]:
                patch.update(flags=flags, alarm=bool(flags))
        if not patch:
            return
        row.update(patch)
        if instance == self._device:
            for index, item in enumerate(self._objects.items):
                if item["key"] == key:
                    self._objects.update(index, patch)
                    break
        self._schedule_tree()

    def _objects_loaded(self, instance, generation, rows, error, seconds, refresh=False):
        if refresh:
            self._refreshing.discard(instance)
        if generation != self._load_gen.get(instance):
            return
        self._loading.pop(instance, None)
        self._values_at[instance] = time.monotonic()
        if rows is None:
            if refresh:
                self._phases[instance] = tr("Valori non riletti: {0}").format(error)
                if instance not in self._refresh_failed:             # una volta sola finche' non torna
                    self._refresh_failed.add(instance)
                    self.log(tr("BACnet: valori di {0} non riletti ({1})").format(self._who(instance), error), "warning")
            else:
                self._load_errors[instance] = error
                self._phases[instance] = tr("Oggetti non letti: {0}").format(error)
                self.log(tr("BACnet: oggetti di {0} non letti ({1})").format(self._who(instance), error), "error")
        else:
            if instance in self._refresh_failed:
                self._refresh_failed.discard(instance)
                self.log(tr("BACnet: valori di {0} di nuovo letti").format(self._who(instance)), "success")
            self._object_cache[instance] = rows
            count = plural(len(rows), 'oggetto', 'oggetti')
            if refresh:
                self._phases[instance] = tr("{0}, valori letti alle {1:%H:%M:%S}").format(count, datetime.now())
            else:
                # 7.18.4: corto, accanto ai pulsanti si troncava ("22 oggetti, letti in 0.0…")
                self._phases[instance] = tr("{0} · {1:.1f} s").format(count, seconds)
                self.log(f"BACnet: {self._who(instance)}: {count} in {seconds:.1f} s", "success")
        if instance == self._device:
            self._render_objects()
            self.objectsChanged.emit()
            self.propertiesChanged.emit()            # il valore in testata del dettaglio
        pending = self._pending_reveal
        if rows is not None and pending and pending[0] == instance:
            self._pending_reveal = None
            self.revealObject(instance, pending[1])
        self._schedule_tree()

    def _render_objects(self):
        rows = self._object_cache.get(self._device, [])
        if self._group_filter:
            rows = [r for r in rows if _GROUP_OF.get(r["type"], "other") == self._group_filter]
        needle = self._fields.get("filter", "").strip().lower()
        if needle:
            rows = [r for r in rows if self._object_matches(r, needle)]
        self._objects.replace(rows)

    @staticmethod
    def _object_matches(row, needle):
        short = row["short"].lower()
        return (needle in row["name"].lower() or needle in short or needle in row["type"]
                or needle in row["description"].lower() or needle in row["key"]
                or needle.replace(" ", "") in short.replace(" ", ""))

    @Slot()
    def refreshValues(self):
        """Rilegge valori e stato degli oggetti del dispositivo aperto."""
        self._refresh_values(self._device, quiet=False)

    def _refresh_values(self, instance, quiet, force=False):
        rows = self._object_cache.get(instance)
        if self._state != "running" or not rows or instance in self._loading:
            return
        if instance in self._refreshing and not force:
            return
        generation = self._load_gen.get(instance, 0) + 1
        self._load_gen[instance] = generation
        if quiet:
            self._refreshing.add(instance)
        else:
            self._refreshing.discard(instance)
            self._loading[instance] = tr("Rilettura dei valori…")
        if instance == self._device:
            self.objectsChanged.emit()
        self._schedule_tree()
        oids = [bn.parse_object(r["key"]) for r in rows]

        def work():
            try:
                summary = self.engine.objects_summary(instance, oids)
            except bn.BacnetError as exc:
                self._ui(self._objects_loaded, instance, generation, None, exc.message, 0, True)
                return
            except Exception as exc:
                self._ui(self._objects_loaded, instance, generation, None,
                         tr("errore interno {0}: {1}").format(type(exc).__name__, exc), 0, True)
                return
            self._ui(self._objects_loaded, instance, generation, [self._object_row(r) for r in summary], "",
                     0.0, True)

        self._thread(work)

    def _auto_refresh_tick(self):
        """Aggiornamento automatico dei valori del dispositivo aperto (Esplora)."""
        try:
            every = float(str(self._fields.get("autoRefresh") or "0").replace(",", "."))
        except ValueError:
            every = 0
        if every <= 0 or self._state != "running" or self._device < 0:
            return
        if time.monotonic() - self._values_at.get(self._device, 0) >= every:
            self._refresh_values(self._device, quiet=True)

    # =================================================================
    # proprieta' e scrittura
    # =================================================================
    @Property(QObject, constant=True)
    def properties(self):
        return self._properties

    @Property(str, notify=propertiesChanged)
    def objectKey(self):
        return self._object_key

    @Property("QVariantMap", notify=propertiesChanged)
    def objectInfo(self):
        row = self._cache_row(self._device, self._object_key)
        if not row:
            return {"icon": type_icon(self._object_key.split(",")[0])} if self._object_key else {}
        return dict({k: v for k, v in row.items() if k != "states"}, icon=type_icon(row["type"]))

    @Property("QVariantMap", notify=propertiesChanged)
    def objectDetail(self):
        """Per il pannello del valore: array delle priorita' (16 testi, "" = libera),
        priorita' che comanda, relinquish-default e testi degli stati."""
        detail = dict(self._object_detail)
        row = self._cache_row(self._device, self._object_key)
        detail["states"] = list(row.get("states") or []) if row else []
        return detail

    @Property(bool, notify=propertiesChanged)
    def propertiesLoading(self):
        return self._properties_loading

    @Slot(str)
    def openObject(self, key):
        if self._state != "running" or self._device < 0 or not key:
            return
        self._object_key = key
        self._properties_generation += 1
        generation = self._properties_generation
        self._properties_loading = True
        self._properties.replace([])
        self.propertiesChanged.emit()
        instance = self._device

        def work():
            try:
                values = self.engine.read_all(instance, key)
            except bn.BacnetError as exc:
                self._ui(self._object_opened, generation, instance, key, None, exc.message)
                return
            self._ui(self._object_opened, generation, instance, key, values, "")

        self._thread(work)

    @Slot()
    def reloadObject(self):
        if self._object_key:
            self.openObject(self._object_key)

    def _object_opened(self, generation, instance, key, values, error):
        if generation != self._properties_generation:
            return
        self._properties_loading = False
        self._opened = (instance, key, values, error)   # per rifare i testi se cambia la lingua
        if values is None:
            self._object_detail = {}
            self._properties.replace([{"name": tr("errore"), "value": error, "prop": "", "full": error, "kind": "error"}])
            self.log(tr("BACnet: proprietà di {0} non lette ({1})").format(key, error), "error")
        else:
            self._object_detail = self._detail_of(values)
            self._properties.replace([self._property_row(name, value) for name, value in values])
            by_name = dict(values)
            present, flags = by_name.get("present-value"), by_name.get("status-flags")
            present = None if isinstance(present, bn.ErrorType) else present
            flags = None if isinstance(flags, bn.ErrorType) else flags
            self._apply_present(instance, key, bn.format_value(present) if present is not None else None,
                                bn.format_value(flags) if flags is not None else None)
        self.propertiesChanged.emit()

    @staticmethod
    def _property_row(name, value):
        """Una riga della tabella delle proprieta'. Nella colonna il valore con al
        massimo 40 elementi per elenco; intero in "full" (Copia, Vedi il valore intero)."""
        name = str(name)
        kind = "error" if isinstance(value, bn.ErrorType) else "proprietary" if name.isdigit() else ""
        return {"name": bn.property_label(name), "prop": name, "value": bn.format_value(value, limit=40),
                "full": bn.format_full(value), "kind": kind}

    @staticmethod
    def _detail_of(values):
        # le proprieta' in errore non contano: come se non ci fossero
        by_name = {k: v for k, v in values if not isinstance(v, bn.ErrorType)}
        detail = {}
        slots = bn.priority_slots(by_name.get("priority-array"))     # 7.22: anche grezzo
        if slots:
            detail["priorities"] = slots
            detail["active"] = next((i for i, text in enumerate(slots, start=1) if text), 0)
        if by_name.get("relinquish-default") is not None:
            detail["relinquish"] = bn.format_value(by_name["relinquish-default"])
        if by_name.get("present-value") is not None:
            detail["present"] = bn.format_value(by_name["present-value"])
        if by_name.get("out-of-service") is not None and not isinstance(by_name["out-of-service"], bn.RawValue):
            detail["outOfService"] = bool(by_name["out-of-service"])
        return detail

    @Slot(str, str, str, str)
    def write(self, key, prop, text, priority):
        """Scrive una proprieta'; priority "" = senza priorita'."""
        self._write(key, prop, text, priority, release=False)

    @Slot(str, str)
    def release(self, key, priority):
        """Rilascia la priorita' (scrive null): comanda la priorita' successiva
        o il relinquish-default."""
        self._write(key, "present-value", "", priority, release=True)

    def _write(self, key, prop, text, priority, release, index=None):
        if self._state != "running" or self._device < 0:
            self.writeFinished.emit(False, tr("BACnet non avviato"))
            return
        instance = self._device
        prop = (prop or "present-value").strip()
        try:
            level = int(priority) if str(priority).strip() else None
            if level is not None and not 1 <= level <= 16:
                raise ValueError
        except ValueError:
            self.writeFinished.emit(False, tr("Priorità: da 1 a 16"))
            return
        if release and level is None:
            self.writeFinished.emit(False, tr("Per rilasciare serve la priorità da liberare"))
            return
        what = f"device,{instance} {key} {prop}" + (f"[{index}]" if index is not None else "")
        at = tr(" con priorità {0}").format(level) if level is not None else ""

        def work():
            try:
                self.engine.write(instance, key, prop, "" if release else text, level, index)
            except Exception as exc:  # noqa: BLE001 - 7.18.4: anche un errore imprevisto chiude il dialogo
                self._ui(self._written, False, instance, key,
                         tr("{0} non riuscita: {1}{2}: {3}").format(tr('Rilascio') if release else tr('Scrittura'), what, at,
                                                                     _reason(exc)))
                return
            message = (tr("Rilasciata la priorità {0} di {1}").format(level, what) if release
                       else tr("Scritto {0} in {1}{2}").format(text, what, at))
            self._ui(self._written, True, instance, key, message)

        self._thread(work)

    def _written(self, ok, instance, key, message):
        self.log(f"BACnet: {message}", "success" if ok else "error")
        self.writeFinished.emit(ok, message)
        if ok:
            if key and key == self._object_key and instance == self._device:
                self.openObject(key)
            self._refresh_values(instance, quiet=True, force=True)
            if key == f"device,{instance}":          # 7.13.3: luogo, descrizione... anche nell'elenco
                self._thread(self._reread_device, instance)

    def _reread_device(self, instance):
        """Dal thread: i dati del dispositivo (nome, luogo...) di nuovo, per elenco, albero e titolo."""
        try:
            details = self.engine.device_details(instance)
        except bn.BacnetError:
            return
        self._ui(self._device_details, self._discovery_generation, instance, details, "")
        self._ui(self.objectsChanged.emit)

    # --- 7.13.3: rinominare un dispositivo (object-name dell'oggetto Device)
    @staticmethod
    def _real_name(item):
        """Il nome del dispositivo, "" se non si conosce. 7.22: per un dispositivo che non risponde
        la colonna Nome dice "(non risponde: ...)", e il log lo scriveva come se fosse il nome
        («(non risponde: il dispositivo non ha risposto)» (device,62), log dell'utente)."""
        if item.get("state") == tr("non risponde"):
            return ""
        return str(item.get("name") or "")

    def _device_name(self, instance):
        item = next((d for d in self._devices.items if d["instance"] == instance), {})
        return self._real_name(item)

    def _who(self, instance):
        """7.17: il dispositivo nel log e nei messaggi: «nome» (device,N), o solo device,N finche'
        il nome non si conosce. Prima c'era solo il numero: il tecnico doveva cercarlo nell'elenco."""
        name = self._device_name(instance)
        return f"«{name}» (device,{instance})" if name else f"device,{instance}"

    def _name_owner(self, instance, name):
        """Un altro dispositivo trovato con lo stesso nome: in BACnet il nome va unico in tutta la rete."""
        wanted = name.strip().casefold()
        for item in self._devices.items:
            if item["instance"] != instance and self._real_name(item).strip().casefold() == wanted:
                return item["instance"]
        return None

    @Slot(int, str, result=str)
    def renameDevice(self, instance, name):
        """Scrive il nome nuovo del dispositivo; "" se la scrittura e' partita, altrimenti il perche' no.
        L'esito arriva con renameFinished e nel log."""
        instance, name = int(instance), str(name or "").strip()
        if self._state != "running":
            return tr("BACnet non avviato")
        if not name:
            return tr("Scrivi il nome nuovo")
        old = self._device_name(instance)
        if name == old:
            return tr("È già il nome del dispositivo")
        owner = self._name_owner(instance, name)
        if owner is not None:
            return tr("Il nome è già di device,{0}: in BACnet ogni dispositivo deve avere un nome diverso").format(owner)
        self.log(tr("BACnet: {0}: scrittura del nome nuovo «{1}»").format(self._who(instance), name))

        def work():
            try:
                self.engine.write(instance, f"device,{instance}", "object-name", name)
                now = str(self.engine.read(instance, f"device,{instance}", "object-name"))   # come l'ha preso
                details = self.engine.device_details(instance)
            except bn.BacnetError as exc:
                self._ui(self._renamed, instance, old, name, None, None, exc)
                return
            self._ui(self._renamed, instance, old, name, now, details, None)

        self._thread(work)
        return ""

    def _renamed(self, instance, old, name, now, details, error):
        where = f"device,{instance}"
        if error is not None:
            if error.reason in ("write-access-denied", "service-request-denied", "password-failure"):
                text = tr("{0} non rinominato: il dispositivo non permette di cambiare il nome dall'esterno "
                          "({1}); di solito si cambia con il suo programma di configurazione").format(where, error.message)
            else:
                text = tr("{0} non rinominato: {1}").format(where, error.message)
            self.log(f"BACnet: {text}", "error")
            self.renameFinished.emit(instance, False, text)
            return
        if details is not None:
            self._device_details(self._discovery_generation, instance, details, "")
        for row in self._object_cache.get(instance) or []:      # la riga del Device fra gli oggetti
            if row.get("key") == where:
                row["name"] = now
        if instance == self._device:
            self._render_objects()
            if self._object_key == where:
                self.openObject(where)
        self.objectsChanged.emit()
        self.devicesChanged.emit()
        self._render_explorer()
        if now == name:
            text = tr("{0} rinominato: «{1}» → «{2}»").format(where, old or "—", now)
            self.log(f"BACnet: {text}", "success")
        else:
            text = tr("{0}: il dispositivo ha accettato, ma il nome ora è «{1}» (non «{2}»)").format(where, now, name)
            self.log(f"BACnet: {text}", "warning")
        self.renameFinished.emit(instance, True, text)

    # =================================================================
    # Esplora (7.0-beta4): l'albero della rete, con i valori dal vivo.
    # Reti > dispositivi > gruppi per tipo > oggetti, in un elenco piatto
    # (ListModel) che si apre e si chiude senza tornare in cima.
    # =================================================================
    @Property(QObject, constant=True)
    def explorer(self):
        return self._explorer

    @Property(str, notify=selectionChanged)
    def selectedNode(self):
        return self._selected

    @Property(int, notify=explorerChanged)
    def selectedRow(self):
        return next((i for i, r in enumerate(self._explorer.items) if r["id"] == self._selected), -1)

    @Property("QVariantMap", notify=selectionChanged)
    def selection(self):
        """Il nodo scelto: {kind: network|device|group|object, device, key, group, network}."""
        kind, _, rest = self._selected.partition(":")
        out = {"kind": {"net": "network", "dev": "device", "grp": "group", "obj": "object"}.get(kind, ""),
               "device": -1, "key": "", "group": "", "groupLabel": "", "groupIcon": "", "network": ""}
        if kind == "net":
            out["network"] = rest
        elif kind == "dev":
            out["device"] = int(rest)
        elif kind == "grp":
            instance, _, group = rest.partition(":")
            out.update(device=int(instance), group=group, groupLabel=_GROUP_LABEL.get(group, group),
                       groupIcon=_GROUP_ICON.get(group, _GROUP_ICON["other"]))
        elif kind == "obj":
            instance, _, key = rest.partition(":")
            out.update(device=int(instance), key=key)
        return out

    @Property("QVariantMap", notify=explorerChanged)
    def explorerSummary(self):
        loaded = sum(1 for d in self._devices.items if d["instance"] in self._object_cache)
        points = sum(len([r for r in rows if r["type"] != "device"]) for rows in self._object_cache.values())
        return {"devices": self._devices.count, "loaded": loaded, "points": points,
                "loading": len(self._loading), "rows": self._explorer.count}

    @Property(QObject, constant=True)
    def networkDevices(self):
        """I dispositivi della rete scelta nell'albero (dettaglio della rete)."""
        return self._net_devices

    def _net_node(self, instance):
        item = next((d for d in self._devices.items if d["instance"] == instance), None)
        network = self._network_of(item) if item else None
        return "net:local" if network is None else f"net:{network}"

    @staticmethod
    def _network_of(item):
        if not item:
            return None
        if "network" in item:
            return item["network"]
        # 'rete 2001 · MAC 5' / 'network 2001 · MAC 5'
        match = re.match(r"\w+ (\d+) ·", item.get("address", ""))
        return int(match.group(1)) if match else None

    def retranslate(self):
        """La lingua e' cambiata (7.0): si rifanno i testi costruiti qui
        (indirizzi, albero di Esplora, proprieta' dell'oggetto aperto); quelli
        del QML li rifà il motore."""
        devices = []
        for item in self._devices.items:
            if "rawAddress" in item:
                item = dict(item, address=self._address_text(item["rawAddress"], item.get("network"),
                                                             item.get("virtual", False)),
                            apdu=f"{item['maxApdu']} · {self._segmentation_text(item['segmentation'])}")
            devices.append(item)
        self._devices.replace(devices)
        opened = getattr(self, "_opened", None)
        if opened and opened[:2] == (self._device, self._object_key) and not self._properties_loading:
            _instance, _key, values, error = opened
            if values is None:
                self._properties.replace([{"name": tr("errore"), "value": error, "prop": "", "full": error,
                                           "kind": "error"}])
            else:
                self._object_detail = self._detail_of(values)
                self._properties.replace([self._property_row(name, value) for name, value in values])
        self._render_explorer()
        self._render_custom()
        # niente selectionChanged/stateChanged: la vista rileggerebbe il dispositivo
        for signal in (self.devicesChanged, self.propertiesChanged, self.explorerChanged, self.simChanged):
            signal.emit()

    def _node(self, **values):
        row = {"id": "", "depth": 0, "kind": "", "label": "", "sub": "", "value": "", "units": "", "tone": "",
               "icon": "", "expanded": False, "expandable": False, "device": -1, "key": "", "type": "",
               "busy": False, "alarms": 0}
        row.update(values)
        return row

    def _schedule_tree(self):
        if not self._tree_timer.isActive():
            self._tree_timer.start()

    def _render_explorer(self):
        self._tree_timer.stop()
        self._explorer.sync(self._explorer_rows(), "id")
        self._render_net_devices()
        self.explorerChanged.emit()

    def _explorer_rows(self):
        needle = self._fields.get("treeFilter", "").strip().lower()
        networks = {}
        for item in self._devices.items:
            networks.setdefault(self._network_of(item), []).append(item)
        rows = []
        for network in sorted(networks, key=lambda n: -1 if n is None else n):
            devices = networks[network]
            node = "net:local" if network is None else f"net:{network}"
            children = []
            for item in devices:
                children.extend(self._device_rows(item, needle))
            if needle and not children:
                continue
            if network is None:
                virtual = self.engine.mode == "virtual" or (not self.engine.endpoint and self._fields["demo"] == "true")
                label = tr("Rete della Demo") if virtual else "BACnet/IP"
                sub = "" if virtual else (self.engine.endpoint or f"{self._fields['interface'].split('/')[0]}:"
                                                                   f"{self._fields['port']}")
            else:
                label, sub = tr("Rete {0}").format(network), tr("dietro un router")
            is_open = True if needle else self._node_open.get(node, True)
            rows.append(self._node(id=node, kind="network", label=label, sub=sub,
                                   value=plural(len(devices), "dispositivo", "dispositivi"),
                                   icon=ICON_NETWORK if network is None else ICON_ROUTED, expandable=True,
                                   expanded=is_open,
                                   alarms=sum(1 for d in devices for r in self._object_cache.get(d["instance"], [])
                                              if r["alarm"] and r["type"] != "device")))
            if is_open:
                rows.extend(children)
        return rows

    def _device_rows(self, item, needle):
        instance = item["instance"]
        node = f"dev:{instance}"
        cached = self._object_cache.get(instance)
        name = item["name"] or f"device,{instance}"
        device_match = not needle or any(needle in str(v).lower() for v in (
            name, instance, item["address"], item["vendor"], item["modelName"], f"device,{instance}"))
        objects = [r for r in cached or [] if r["type"] != "device"]
        children, matched = [], False
        if cached is not None:
            many = len(objects) > GROUPS_OPEN_UP_TO
            groups = {}
            for row in objects:
                groups.setdefault(_GROUP_OF.get(row["type"], "other"), []).append(row)
            for group, label, _types, icon in TREE_GROUPS:
                items = groups.get(group)
                if not items:
                    continue
                shown = items if device_match else [r for r in items if self._object_matches(r, needle)]
                if not shown:
                    continue
                matched = matched or not device_match
                group_node = f"grp:{instance}:{group}"
                group_open = True if (needle and not device_match) else self._node_open.get(group_node, not many)
                count = str(len(items)) if len(shown) == len(items) else tr("{0} di {1}").format(len(shown), len(items))
                children.append(self._node(id=group_node, depth=2, kind="group", label=tr(label), value=count,
                                           icon=icon, expandable=True, expanded=group_open, device=instance,
                                           key=group, alarms=sum(1 for r in items if r["alarm"])))
                if group_open:
                    for row in sorted(shown, key=lambda r: r["instance"]):
                        children.append(self._object_node(instance, row, icon))
        if needle and not device_match and not matched:
            return []
        is_open = bool(needle and matched) or self._node_open.get(node, False)
        tone = "error" if item.get("state") not in ("ok", None) else ""
        out = [self._node(id=node, depth=1, kind="device", label=name, sub=str(instance),
                          value=plural(len(objects), "oggetto", "oggetti") if cached is not None else "",
                          icon=ICON_ROUTER if item.get("modelName", "").lower().startswith("router")
                          or "router" in name.lower() else ICON_DEVICE,
                          tone=tone, expandable=True, expanded=is_open, device=instance,
                          busy=instance in self._loading or instance in self._refreshing,
                          alarms=sum(1 for r in objects if r["alarm"]))]
        if not is_open:
            return out
        if instance in self._loading and cached is None:
            out.append(self._node(id=f"msg:{instance}", depth=2, kind="info", label=self._loading[instance],
                                  busy=True, device=instance))
        elif cached is None:
            error = self._load_errors.get(instance)
            out.append(self._node(id=f"msg:{instance}", depth=2, kind="error" if error else "info", device=instance,
                                  label=tr("Oggetti non letti: {0}").format(error) if error
                                  else tr("Oggetti non ancora letti: scegli il dispositivo per leggerli")))
        elif not children:
            out.append(self._node(id=f"msg:{instance}", depth=2, kind="info", device=instance,
                                  label=tr("Nessun oggetto oltre al dispositivo")))
        else:
            out.extend(children)
        return out

    def _object_node(self, instance, row, icon):
        flags = row.get("flags", "")
        tone = ("alarm" if "in-alarm" in flags else "fault" if "fault" in flags
                else "oos" if "out-of-service" in flags else "overridden" if "overridden" in flags else "")
        return self._node(id=f"obj:{instance}:{row['key']}", depth=3, kind="object", label=row["name"] or row["short"],
                          sub=row["short"], value=self._tree_value(row), units=row["units"], tone=tone, icon=icon,
                          device=instance, key=row["key"], type=row["type"])

    @staticmethod
    def _tree_value(row):
        """Il valore corto per l'albero: 21.58 invece di 21.57687, Aperta invece
        di Aperta (active). Il valore intero resta nel dettaglio e nell'elenco."""
        value = row["value"]
        if row["type"].startswith(("binary", "multi-state")) and value.endswith(")") and " (" in value:
            return value.rsplit(" (", 1)[0]
        try:
            number = float(value)
        except ValueError:
            return value
        if number != number or abs(number) >= 1e7 or number == int(number):
            return value
        text = f"{number:.2f}" if abs(number) >= 1 else f"{number:.3g}"
        return text.rstrip("0").rstrip(".") if "." in text else text

    def _render_net_devices(self):
        kind, _, rest = self._selected.partition(":")
        if kind != "net":
            if self._net_devices.count:
                self._net_devices.replace([])
            return
        wanted = None if rest == "local" else int(rest)
        rows = []
        for item in self._devices.items:
            if self._network_of(item) != wanted:
                continue
            cached = self._object_cache.get(item["instance"])
            rows.append(dict(item, objects=str(len([r for r in cached if r["type"] != "device"])) if cached is not None
                             else (tr("lettura…") if item["instance"] in self._loading else "—")))
        self._net_devices.replace(rows)

    def _select(self, node):
        if node != self._selected:
            self._selected = node
            self.selectionChanged.emit()
        self._render_explorer()

    @Slot(str)
    def selectNode(self, node):
        """Clic su una riga dell'albero: il dettaglio a destra cambia."""
        kind, _, rest = node.partition(":")
        if kind == "net":
            self._select(node)
        elif kind == "dev":
            self._open_device(int(rest))
            self._select(node)
        elif kind == "grp":
            instance, _, group = rest.partition(":")
            instance = int(instance)
            self._node_open[self._net_node(instance)] = True
            self._node_open[f"dev:{instance}"] = True
            self._set_device(instance)
            self._clear_object()
            self._group_filter = group
            self._render_objects()
            self.objectsChanged.emit()
            self._select(node)
        elif kind == "obj":
            instance, _, key = rest.partition(":")
            instance = int(instance)
            self._node_open[self._net_node(instance)] = True
            self._node_open[f"dev:{instance}"] = True
            row = self._cache_row(instance, key)
            if row is not None:
                self._node_open[f"grp:{instance}:{_GROUP_OF.get(row['type'], 'other')}"] = True
            self._set_device(instance)
            self._select(node)
            if self._state == "running":
                if key != self._object_key or not self._properties.count:
                    self.openObject(key)
            elif key != self._object_key:
                # BACnet fermo: il dettaglio mostra quello che si era letto
                self._clear_object()
                self._object_key = key
                self.propertiesChanged.emit()

    @Slot(str)
    def toggleNode(self, node):
        row = next((r for r in self._explorer.items if r["id"] == node), None)
        if row is None or not row["expandable"]:
            return
        self.setNodeOpen(node, not row["expanded"])

    @Slot(str, bool)
    def setNodeOpen(self, node, on):
        self._node_open[node] = bool(on)
        if on and node.startswith("dev:"):
            instance = int(node[4:])
            if self._state == "running" and instance not in self._object_cache and instance not in self._loading:
                self._load_objects(instance)
        self._render_explorer()

    @Slot(bool)
    def expandAll(self, on):
        """Apre (o chiude) tutti i dispositivi gia' letti e i loro gruppi."""
        for item in self._devices.items:
            instance = item["instance"]
            if on and instance not in self._object_cache:
                continue
            self._node_open[f"dev:{instance}"] = on
            for group, *_ in TREE_GROUPS:
                self._node_open[f"grp:{instance}:{group}"] = on
        if on:
            for node in [k for k in self._node_open if k.startswith("net:")]:
                self._node_open[node] = True
        self._render_explorer()

    @Slot(int, str)
    def revealObject(self, instance, key):
        """Mostra un oggetto nell'albero (dal monitor, dagli allarmi, dal Who-Has)."""
        instance = int(instance)
        if key and key != f"device,{instance}":
            row = self._cache_row(instance, key)
            if row is not None:
                self._node_open[self._net_node(instance)] = True
                self._node_open[f"dev:{instance}"] = True
                self._node_open[f"grp:{instance}:{_GROUP_OF.get(row['type'], 'other')}"] = True
                self.selectNode(f"obj:{instance}:{key}")
                return
            self._pending_reveal = (instance, key)
        self.openDevice(instance)

    @Slot(int)
    def forgetDevice(self, instance):
        """Toglie un dispositivo dall'elenco (e dall'albero) e dimentica i suoi oggetti."""
        instance = int(instance)
        self._devices.replace([d for d in self._devices.items if d["instance"] != instance])
        self._object_cache.pop(instance, None)
        self._load_gen[instance] = self._load_gen.get(instance, 0) + 1
        self._loading.pop(instance, None)
        if self._device == instance:
            self._device = -1
            self._clear_object()
            self._render_objects()
            self.objectsChanged.emit()
        if self._selected.split(":")[1:2] == [str(instance)] or self._selected.startswith(f"obj:{instance}:"):
            self._selected = ""
            self.selectionChanged.emit()
        self.devicesChanged.emit()
        self._render_explorer()

    # =================================================================
    # monitor COV
    # =================================================================
    @Property(QObject, constant=True)
    def cov(self):
        return self._cov

    @Property(int, notify=covChanged)
    def covActive(self):
        return len(self._cov_active)

    @Slot(str)
    def watch(self, key):
        self.watchMany([key])

    @Slot("QVariantList")
    def watchMany(self, keys):
        if self._state != "running" or self._device < 0:
            return
        instance = self._device
        rows = {r["key"]: r for r in self._object_cache.get(instance, [])}
        try:
            poll = max(1.0, float(str(self._fields["covPoll"]).replace(",", ".")))
        except ValueError:
            poll = 5.0
        added, resumed, focus = 0, 0, -1
        for key in keys:
            key = str(key)
            existing = next((i for i, item in enumerate(self._cov.items)
                             if item["device"] == instance and item.get("key") == key), None)
            if existing is not None:
                # 7.18.2 (BS-07): lo stesso oggetto non fa una seconda riga. Attivo: niente da fare;
                # fermo (BACnet fermato e riavviato): si riprende quella riga, con il suo storico
                if self._cov.items[existing]["covKey"] not in self._cov_active and self._resume_cov_row(existing, poll):
                    resumed += 1
                focus = existing
                continue
            row = rows.get(key, {"short": key, "name": "", "units": ""})
            try:
                cov_key = self.engine.cov_start(instance, key, self._cov_callback, poll_s=poll)
            except bn.BacnetError as exc:
                self.log(tr("BACnet: {0} non aggiunto al monitor ({1})").format(key, exc.message), "error")
                continue
            self._cov_active.add(cov_key)
            self._cov.append({"covKey": cov_key, "device": instance, "object": row["short"], "name": row["name"],
                              "value": "…", "units": row["units"], "flags": "", "mode": tr("iscrizione…"),
                              "updated": "", "count": 0, "error": "", "key": key,
                              "stepped": bn.is_discrete(key)})      # 7.13.2: grafico a gradini
            added += 1
            focus = self._cov.count - 1
        if added:
            self.log(tr("BACnet: {0} di {1} nel monitor COV").format(plural(added, 'oggetto', 'oggetti'), self._who(instance)))
        if resumed:
            self.log(tr("BACnet: {0} di {1} di nuovo nel monitor COV (stessa riga, storico conservato)").format(plural(resumed, 'oggetto ripreso', 'oggetti ripresi'), self._who(instance)))
        self.covChanged.emit()
        if focus >= 0:
            self.covFocus.emit(focus)

    def _cov_poll(self):
        try:
            return max(1.0, float(str(self._fields["covPoll"]).replace(",", ".")))
        except ValueError:
            return 5.0

    def _resume_cov_row(self, row, poll=None):
        """Una riga ferma torna attiva: iscrizione nuova, stessa riga e stesso storico (il
        grafico ha un vuoto per il tempo in cui era fermo). False se il dispositivo non c'e'."""
        item = self._cov.items[row]
        old_key = item["covKey"]
        try:
            cov_key = self.engine.cov_start(item["device"], item["key"], self._cov_callback,
                                            poll_s=poll or self._cov_poll())
        except bn.BacnetError as exc:
            self._cov.update(row, {"error": tr("non ripreso: {0}").format(exc.message)})
            self.log(tr("BACnet: {0} {1} non ripreso nel monitor ({2})").format(self._who(item['device']), item['object'], exc.message), "error")
            return False
        if old_key in self._cov_history:
            self._cov_history[cov_key] = self._cov_history.pop(old_key)
        self._cov_active.add(cov_key)
        self._cov.update(row, {"covKey": cov_key, "mode": tr("iscrizione…"), "error": ""})
        self._cov_revision += 1         # RI-04: i grafici rileggono lo storico con la chiave nuova
        self.covHistoryChanged.emit()
        return True

    @Property(int, notify=covChanged)
    def covStopped(self):
        """Righe del monitor COV ferme (BACnet fermato, o non riprese)."""
        return sum(1 for item in self._cov.items if item["covKey"] not in self._cov_active)

    @Slot(int)
    def resumeCov(self, row):
        if self._state != "running" or not 0 <= row < self._cov.count:
            return
        if self._cov.items[row]["covKey"] in self._cov_active:
            return
        if self._resume_cov_row(row):
            item = self._cov.items[row]
            self.log(tr("BACnet: {0} {1} di nuovo nel monitor COV").format(self._who(item['device']), item['object']))
        self.covChanged.emit()
        self.covFocus.emit(row)

    @Slot()
    def resumeAllCov(self):
        """Riprendi tutte le righe ferme: lo sceglie il tecnico (dopo Ferma BACnet non riparte
        niente da solo). Chi non si riprende resta fermo con il motivo."""
        if self._state != "running":
            return
        stopped = [i for i, item in enumerate(self._cov.items) if item["covKey"] not in self._cov_active]
        ok = sum(1 for row in stopped if self._resume_cov_row(row))
        if stopped:
            failed = len(stopped) - ok
            self.log(tr("BACnet: monitor COV ripreso: {0}{1}").format(plural(ok, 'oggetto', 'oggetti'),
                                                                        tr(", {0} non ripresi (cerca prima i dispositivi)").format(failed) if failed else ""),
                     "warning" if failed else "info")
        self.covChanged.emit()

    def _cov_callback(self, cov_key, event, data):
        """Dal thread del loop BACnet: si passa alla UI."""
        if event == "value":
            prop, value = data
            data = (prop, bn.format_value(value), numeric(value))
        self._ui(self._cov_event, cov_key, event, data)

    def _cov_event(self, cov_key, event, data):
        if cov_key not in self._cov_active:
            return
        row = next((i for i, item in enumerate(self._cov.items) if item["covKey"] == cov_key), None)
        if row is None:
            return
        item = self._cov.items[row]
        if event == "mode":
            mode, reason = data
            text = "COV" if mode == "cov" else tr("lettura ogni {0} s").format(self._fields['covPoll'])
            if mode == "silent":        # 7.6.1: accettata, ma le notifiche non arrivano
                self._cov.update(row, {"mode": text, "error": tr("COV senza notifiche: {0}").format(reason)})
                self.log(tr("BACnet: {0} {1}: nessuna notifica COV ({2}), si legge il valore ogni {3} s").format(self._who(item['device']), item['object'], reason, self._fields['covPoll']), "warning")
                return
            self._cov.update(row, {"mode": text, "error": "" if mode == "cov" else tr("COV non accettato: {0}").format(reason)})
            if mode != "cov":
                self.log(tr("BACnet: {0} {1}: COV non accettato ({2}), si legge il valore ogni {3} s").format(self._who(item['device']), item['object'], reason, self._fields['covPoll']), "warning")
        elif event == "value":
            prop, text, number = data
            now = datetime.now().strftime("%H:%M:%S")
            if prop == "present-value":
                self._cov.update(row, {"value": text, "updated": now, "count": item["count"] + 1, "error": ""})
                self._apply_present(item["device"], item.get("key", ""), text)
                if number is not None:
                    history = self._cov_history.setdefault(cov_key, deque(maxlen=COV_HISTORY))
                    history.append((time.time(), number))
                    self._cov_history_dirty = True
            elif prop == "status-flags":
                self._cov.update(row, {"flags": "" if text == "—" else text})
                self._apply_present(item["device"], item.get("key", ""), flags=text)
        elif event == "error":
            self._cov.update(row, {"error": data})

    @Slot(int)
    def unwatch(self, row):
        if not 0 <= row < len(self._cov.items):
            return
        cov_key = self._cov.items[row]["covKey"]
        self._cov_active.discard(cov_key)
        self._cov_history.pop(cov_key, None)
        self._thread(self.engine.cov_stop, cov_key)
        self._cov.remove(row)
        self.covChanged.emit()
        self.covHistoryChanged.emit()

    @Slot()
    def clearCov(self):
        keys = [item["covKey"] for item in self._cov.items if item["covKey"] in self._cov_active]
        self._cov_active = set()
        self._cov_history = {}
        self._cov.replace([])
        self.covHistoryChanged.emit()
        for key in keys:
            self._thread(self.engine.cov_stop, key)
        self.covChanged.emit()

    # =================================================================
    # export EDE
    # =================================================================
    @Slot(QUrl)
    def exportEde(self, url):
        path = Path(url.toLocalFile() if isinstance(url, QUrl) else str(url))
        devices = []
        names = {d["instance"]: d["name"] for d in self._devices.items}
        for instance in sorted(self._object_cache):
            objects = [{"type": r["type"], "instance": r["instance"], "name": r["name"],
                        "description": r["description"], "value": r["raw"], "units": r["unitsRaw"],
                        "states": r["states"]}
                       for r in self._object_cache[instance] if r["type"] not in ("device", "network-port")]
            devices.append({"instance": instance, "name": names.get(instance, ""), "objects": objects})
        if not devices:
            self.log(tr("BACnet: EDE non esportato: prima apri gli oggetti di almeno un dispositivo"), "warning")
            return
        stem = path.with_suffix("")
        if stem.name.lower().endswith("_ede"):
            stem = stem.with_name(stem.name[:-4])
        ede_path = stem.with_name(stem.name + "_EDE.csv")
        states_path = stem.with_name(stem.name + "_StateTexts.csv")
        ede, states = build_ede(stem.name, f"{NAME} {VERSION}", devices)
        try:
            ede_path.write_text(ede, encoding="utf-8-sig")
            states_path.write_text(states, encoding="utf-8-sig")
        except OSError as exc:
            self.log(tr("BACnet: EDE non salvato: {0} ({1})").format(ede_path, exc), "error")
            return
        points = sum(len(d["objects"]) for d in devices)
        self.log(tr("BACnet: EDE salvato: {0} di {1} in {2} (e {3})").format(plural(points, 'punto', 'punti'), plural(len(devices), 'dispositivo', 'dispositivi'), ede_path, states_path.name),
                 "success")

    # =================================================================
    # Esplora -> simulatore: il dispositivo aperto nel profilo personalizzato
    # =================================================================
    @Property(str, notify=explorerChanged)
    def copyableDevice(self):
        """'device,1001 "Nome" (22 oggetti)' se in Esplora c'e' un dispositivo
        letto da copiare nel profilo personalizzato, altrimenti ''."""
        rows = self._object_cache.get(self._device) if self._device >= 0 else None
        if not rows:
            return ""
        item = next((d for d in self._devices.items if d["instance"] == self._device), {})
        name = item.get("name") or f"device,{self._device}"
        return f"device,{self._device} \"{name}\""

    @Slot()
    def copyDeviceToCustom(self):
        """I punti del dispositivo aperto in Esplora nel profilo personalizzato:
        stessi tipi, istanze, nomi, unita', testi e valori (fissi)."""
        rows = self._object_cache.get(self._device) if self._device >= 0 else None
        if not rows:
            self._set_custom_error(tr("Apri prima un dispositivo in Esplora e leggine gli oggetti"))
            return
        points, skipped, unread = [], 0, 0
        for row in rows:
            if row["type"] == "device":
                continue
            point = sim_points.point_from_row(row)
            if point is None:
                skipped += 1
            else:
                points.append(point)
                unread += sim_points.row_value_unread(row)
        self._custom_points = sim_points.check_points(points[:sim_points.MAX_POINTS])
        self._save_custom_points()
        self._render_custom()
        self._set_custom_error("")
        item = next((d for d in self._devices.items if d["instance"] == self._device), {})
        if item.get("name"):
            self.setField("simName", item["name"])
        self.setField("simProfile", CUSTOM_PROFILE)
        self.log(tr("BACnet: copiati nel simulatore {0} di {1}{2}").format(
            plural(len(self._custom_points), "punto", "punti"), self._who(self._device),
            tr(" ({0} di altri tipi non si simulano)").format(skipped) if skipped else ""), "success")
        if unread:
            # 7.18.4: un valore non letto diventava 0 o "inactive" senza dirlo, plausibile ma inventato
            self.log(tr("BACnet: {0} senza valore letto partono da 0, inactive o stato 1: controllali nel "
                        "profilo prima di usarli").format(plural(unread, "punto", "punti")), "warning")

    # =================================================================
    # 7.0-beta2: oggetti per tipo, del dispositivo aperto
    # =================================================================
    def _objects_of(self, *kinds):
        rows = self._object_cache.get(self._device, [])
        return [{"key": r["key"], "label": f"{r['short']}  ·  {r['name']}" if r["name"] else r["short"],
                 "type": r["type"]} for r in rows if r["type"] in kinds]

    @Property("QVariantList", notify=objectsChanged)
    def trendObjects(self):
        return self._objects_of("trend-log", "trend-log-multiple")

    @Property("QVariantList", notify=objectsChanged)
    def scheduleObjects(self):
        return self._objects_of("schedule", "calendar")

    @Property("QVariantList", notify=objectsChanged)
    def fileObjects(self):
        return self._objects_of("file")

    @Property("QVariantList", notify=objectsChanged)
    def notificationClasses(self):
        return self._objects_of("notification-class")

    @Property("QVariantList", notify=objectsChanged)
    def calendarNumbers(self):
        return [str(r["instance"]) for r in self._object_cache.get(self._device, []) if r["type"] == "calendar"]

    def _busy_guard(self, what):
        if self._state != "running":
            self.log(tr("BACnet: {0}: prima avvia BACnet").format(what), "warning")
            return False
        if self._device < 0:
            self.log(tr("BACnet: {0}: prima apri un dispositivo in Esplora").format(what), "warning")
            return False
        return True

    # =================================================================
    # registri (trend log)
    # =================================================================
    @Property(str, notify=trendChanged)
    def trendKey(self):
        return self._trend_key

    @Property("QVariantMap", notify=trendChanged)
    def trendInfo(self):
        return self._trend_info

    @Property("QVariantList", notify=trendChanged)
    def trendSeries(self):
        return self._trend_series

    @Property(QObject, constant=True)
    def trendRows(self):
        return self._trend_rows

    @Property(bool, notify=trendChanged)
    def trendLoading(self):
        return self._trend_loading

    @Property(str, notify=trendChanged)
    def trendPhase(self):
        return self._trend_phase

    @Slot(str)
    def openTrend(self, key):
        """Legge le proprieta' e i record del registro (ReadRange)."""
        if not key or not self._busy_guard(tr("registro non letto")):
            return
        instance = self._device
        try:
            limit = max(10, min(100000, int(self._fields["trendLimit"])))
        except ValueError:
            limit = 2000
        self._trend_key = key
        self._trend_generation += 1
        generation = self._trend_generation
        self._trend_loading = True
        self._trend_phase = tr("Lettura di {0}…").format(key)
        self.trendChanged.emit()
        started = time.monotonic()

        def work():
            try:
                info = self.engine.trend_info(instance, key)
                data = self.engine.trend_records(instance, key, limit, progress=lambda done, total: self._ui(
                    self._trend_progress, generation, tr("Record letti: {0} di {1}").format(done, total)))
            except bn.BacnetError as exc:
                self._ui(self._trend_loaded, generation, instance, key, None, None, exc.message, 0)
                return
            except Exception as exc:
                self._ui(self._trend_loaded, generation, instance, key, None, None,
                         tr("errore interno {0}: {1}").format(type(exc).__name__, exc), 0)
                return
            self._ui(self._trend_loaded, generation, instance, key, info, data, "", time.monotonic() - started)

        self._thread(work)

    @Slot()
    def refreshTrend(self):
        if self._trend_key:
            self.openTrend(self._trend_key)

    def _trend_progress(self, generation, text):
        if generation == self._trend_generation:
            self._trend_phase = text
            self.trendChanged.emit()

    def _trend_loaded(self, generation, instance, key, info, data, error, seconds):
        if generation != self._trend_generation:
            return
        self._trend_loading = False
        if info is None:
            self._trend_phase = tr("Registro non letto: {0}").format(error)
            self._trend_series, self._trend_records = [], []
            self._trend_rows.replace([])
            self.trendChanged.emit()
            self.log(tr("BACnet: registro {0} di {1} non letto ({2})").format(key, self._who(instance), error), "error")
            return
        records = data["records"]
        self._trend_records = records
        series = info["series"] or [{"label": tr("valore"), "units": "", "name": ""}]
        if info["multiple"]:
            out = []
            for index, meta in enumerate(series):
                points = [[r["t"], r["values"][index]] for r in records
                          if r["kind"] == "value" and r["t"] is not None and index < len(r["values"])
                          and r["values"][index] is not None]
                out.append({"label": meta["name"] or meta["label"], "units": meta["units"], "points": points,
                            "stepped": bool(meta.get("discrete"))})
            rows = [{"time": r["time"], "value": "  ".join(r["texts"]), "flags": "", "kind": r["kind"]}
                    for r in reversed(records)]
        else:
            meta = series[0]
            points = [[r["t"], r["value"]] for r in records if r["value"] is not None and r["t"] is not None]
            out = [{"label": meta["name"] or meta["label"], "units": meta["units"], "points": points,
                    "stepped": bool(meta.get("discrete"))}]
            units = f" {meta['units']}" if meta["units"] else ""
            rows = [{"time": r["time"], "value": r["text"] + (units if r["kind"] == "value" and r["value"] is not None else ""),
                     "flags": r["flags"], "kind": r["kind"]} for r in reversed(records)]
        self._trend_info = dict(info, method=data["method"], shown=len(records), key=key, device=instance,
                                seriesText=", ".join(f"{s['label']}" for s in out))
        self._trend_series = out
        self._trend_rows.replace(rows)
        first = records[0]["time"] if records else "—"
        last = records[-1]["time"] if records else "—"
        self._trend_phase = (tr("{0} di {1} ({2}) · dal {3} al {4} · letti in {5:.1f} s").format(plural(len(records), 'record', 'record'), data['count'], data['method'], first, last, seconds))
        self.trendChanged.emit()
        self.log(tr("BACnet: registro {0} di {1}: {2} con {3} in {4:.1f} s").format(key, self._who(instance), plural(len(records), 'record', 'record'), data['method'], seconds), "success")

    @Slot(QUrl)
    def exportTrendCsv(self, url):
        path = Path(url.toLocalFile() if isinstance(url, QUrl) else str(url))
        if not self._trend_records:
            self.log(tr("BACnet: registro non esportato: prima leggerlo"), "warning")
            return
        info = self._trend_info
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        if info.get("multiple"):
            writer.writerow([tr("data e ora")] + [s["label"] + (f" [{s['units']}]" if s["units"] else "")
                                              for s in self._trend_series])
            for r in self._trend_records:
                writer.writerow([r["time"]] + [str(v).replace(".", ",") if v is not None else t
                                               for v, t in zip(r["values"], r["texts"])] if r["kind"] == "value"
                                else [r["time"]] + r["texts"])
        else:
            units = self._trend_series[0]["units"] if self._trend_series else ""
            writer.writerow([tr("data e ora"), tr("valore [{0}]").format(units) if units else tr("valore"), tr("stato")])
            for r in self._trend_records:
                value = str(r["value"]).replace(".", ",") if r["value"] is not None else r["text"]
                writer.writerow([r["time"], value, r["flags"]])
        try:
            write_csv(path, out.getvalue())
        except OSError as exc:
            self.log(tr("BACnet: registro non salvato: {0} ({1})").format(path, exc), "error")
            return
        self.log(tr("BACnet: registro {0} salvato in {1} ({2})").format(info.get('key', ''), path, plural(len(self._trend_records), 'riga', 'righe')), "success")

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
                self._ui(self._schedule_loaded, generation, key, None, exc.message)
                return
            except Exception as exc:
                self._ui(self._schedule_loaded, generation, key, None, tr("errore interno {0}: {1}").format(type(exc).__name__, exc))
                return
            self._ui(self._schedule_loaded, generation, key, data, "")

        self._thread(work)

    def _schedule_loaded(self, generation, key, data, error):
        if generation != self._sched_generation:
            return
        self._sched_loading = False
        if data is None:
            self._sched = {}
            self._sched_phase = tr("Non letto: {0}").format(error)
            self.log(tr("BACnet: {0} di {1} non letto ({2})").format(key, self._who(self._device), error), "error")
        else:
            self._sched = dict(data, key=key)
            if data["type"] == "calendar":
                self._sched_phase = (tr("{0} · oggi {1} nel calendario").format(plural(len(data['entries']), 'voce', 'voci'), tr('è') if data['present'] else tr('non è')))
            else:
                self._sched_phase = (tr("Valore adesso: {0} · se niente è in orario: {1} · valori: {2}").format(data['present'], data['default'], data['kindText']))
        self.scheduleChanged.emit()

    def _schedule_write(self, what, fn):
        if not self._sched_key or not self._busy_guard(tr("orario non scritto")):
            self.scheduleSaved.emit(False, tr("Nessun orario aperto"))
            return
        instance, key = self._device, self._sched_key

        def work():
            try:
                fn(instance, key)
            except bn.BacnetError as exc:
                self._ui(self._schedule_written, key, False, tr("{0} non scritto in {1}: {2}").format(what, key, exc.message))
                return
            except Exception as exc:
                self._ui(self._schedule_written, key, False, tr("{0} non scritto: errore interno {1}").format(what, exc))
                return
            self._ui(self._schedule_written, key, True, tr("{0} scritto in {1} di {2}").format(what, key, self._who(instance)))

        self._thread(work)

    def _schedule_written(self, key, ok, message):
        self.log(f"BACnet: {message}", "success" if ok else "error")
        self.scheduleSaved.emit(ok, message)
        if ok and key == self._sched_key:
            self.openSchedule(key)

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
        self._schedule_write(tr("Calendario"), lambda i, k: self.engine.calendar_write(i, k, entries))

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
            "needsAck": needs, "transition": transition,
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

    def _acknowledge(self, items):
        def work():
            ok, errors = 0, []
            for item in items:
                try:
                    self.engine.acknowledge(item["device"], item["object"], item["transition"])
                    ok += 1
                except bn.BacnetError as exc:
                    errors.append(f"device,{item['device']} {item['short']}: {exc.message}")
            self._ui(self._acknowledged, ok, errors)

        self._thread(work)

    def _acknowledged(self, ok, errors):
        if ok:
            self.log(f"BACnet: {plural(ok, 'allarme riconosciuto', 'allarmi riconosciuti')}", "success")
        for error in errors:
            self.log(tr("BACnet: riconoscimento non riuscito: {0}").format(error), "error")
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
            virtual = self.engine.mode == "virtual"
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
            self._routers.replace([{"address": (tr("MAC {0} (virtuale)").format(r['address']) if virtual else r["address"]),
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

    # =================================================================
    # traffico
    # =================================================================
    @Property(QObject, constant=True)
    def traffic(self):
        return self._traffic

    @Property(bool, notify=trafficChanged)
    def trafficOn(self):
        return self._traffic_on

    @Property(int, notify=trafficChanged)
    def trafficTotal(self):
        return len(self._traffic_all)

    @Slot()
    def toggleTraffic(self):
        self._traffic_on = not self._traffic_on
        self.engine.set_traffic(self._traffic_pending.append if self._traffic_on else None)
        if self._traffic_on:
            self._traffic_timer.start()
        else:
            self._traffic_timer.stop()
            self._flush_traffic()
        self.trafficChanged.emit()
        self.log(tr("BACnet: cattura del traffico ") + (tr("avviata") if self._traffic_on else tr("fermata")))

    @Slot()
    def clearTraffic(self):
        self._traffic_pending.clear()
        self._traffic_all.clear()
        self._traffic.replace([])
        self.trafficChanged.emit()

    @staticmethod
    def _traffic_row(entry):
        stamp = datetime.fromtimestamp(entry["t"])
        return {"time": stamp.strftime("%H:%M:%S.") + f"{stamp.microsecond // 1000:03d}",
                "dir": "→" if entry["dir"] == "out" else "←", "peer": entry["peer"], "service": entry["service"],
                "invoke": entry["invoke"], "kind": entry["kind"], "detail": entry["detail"],
                # 7.18.4 (prestazioni): il testo in cui cerca il filtro, fatto una volta per riga
                # (prima a ogni tasto, per 20000 righe). \x1f separa i campi
                "search": "\x1f".join(str(entry[k]).lower() for k in ("peer", "service", "detail", "kind"))
                          + "\x1f" + tr(str(entry["kind"])).lower()}

    def _traffic_match(self, row, needle=None):
        if needle is None:
            needle = self._fields["trafficFilter"].strip().lower()
        return not needle or needle in row["search"]

    def _flush_traffic(self):
        if not self._traffic_pending:
            return
        rows = []
        while self._traffic_pending:
            row = self._traffic_row(self._traffic_pending.popleft())
            self._traffic_all.append(row)
            if self._traffic_match(row):
                rows.append(row)
        if rows:
            self._traffic.extend(rows[-TRAFFIC_ROWS:])
            self._traffic.trim_front(TRAFFIC_ROWS)
        self.trafficChanged.emit()

    def _render_traffic(self):
        needle = self._fields["trafficFilter"].strip().lower()
        self._traffic.replace([r for r in self._traffic_all if self._traffic_match(r, needle)][-TRAFFIC_ROWS:])
        self.trafficChanged.emit()

    @Slot(QUrl)
    def exportTraffic(self, url):
        path = Path(url.toLocalFile() if isinstance(url, QUrl) else str(url))
        if not self._traffic_all:
            self.log(tr("BACnet: traffico non esportato: la cattura è vuota"), "warning")
            return
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow([tr("ora"), tr("direzione"), tr("indirizzo"), tr("servizio"), "invoke id", tr("tipo"),
                         tr("dettaglio")])
        for r in self._traffic_all:
            writer.writerow([r["time"], tr("uscita") if r["dir"] == "→" else tr("entrata"), r["peer"], r["service"],
                             r["invoke"], tr(r["kind"]), r["detail"]])
        try:
            write_csv(path, out.getvalue())
        except OSError as exc:
            self.log(tr("BACnet: traffico non salvato: {0} ({1})").format(path, exc), "error")
            return
        self.log(tr("BACnet: traffico salvato in {0} ({1})").format(path, plural(len(self._traffic_all), 'pacchetto', 'pacchetti')),
                 "success")

    # =================================================================
    # oggetti: albero, creazione, eliminazione, scrittura multipla
    # =================================================================
    @Property(QObject, constant=True)
    def tree(self):
        return self._tree

    @Property(bool, notify=treeChanged)
    def treeLoading(self):
        return self._tree_loading

    @Property(str, notify=treeChanged)
    def treePhase(self):
        return self._tree_phase

    @Slot()
    def loadTree(self):
        if self._state != "running" or self._device < 0 or self._tree_loading:
            return
        instance = self._device
        rows = self._object_cache.get(instance, [])
        oids = [bn.parse_object(r["key"]) for r in rows]
        names = {r["key"]: r["name"] for r in rows}
        self._tree_loading = True
        self._tree_phase = tr("Lettura delle viste strutturate…")
        self.treeChanged.emit()

        def work():
            try:
                nodes = self.engine.structured_view(instance, oids, names)
            except bn.BacnetError as exc:
                self._ui(self._tree_loaded, instance, None, exc.message)
                return
            self._ui(self._tree_loaded, instance, nodes, "")

        self._thread(work)

    def _tree_loaded(self, instance, nodes, error):
        self._tree_loading = False
        self._tree_device = instance
        if nodes is None:
            self._tree.replace([])
            self._tree_phase = tr("Viste non lette: {0}").format(error)
        elif not nodes:
            self._tree.replace([])
            self._tree_phase = tr("Il dispositivo non ha Structured View: si vede solo l'elenco")
        else:
            self._tree.replace(nodes)
            views = sum(1 for n in nodes if n["kind"] == "view")
            self._tree_phase = f"{plural(views, 'vista', 'viste')}, {plural(len(nodes) - views, 'elemento', 'elementi')}"
        self.treeChanged.emit()

    @Slot(str, str, str)
    def createObject(self, kind, number, name):
        if not self._busy_guard(tr("oggetto non creato")):
            return
        instance = self._device

        def work():
            try:
                key = self.engine.create_object(instance, kind, number.strip() or None, name.strip())
            except Exception as exc:  # noqa: BLE001 - 7.18.4: anche un errore imprevisto chiude il dialogo
                self._ui(self._object_changed, False, tr("Oggetto non creato in {0}: {1}").format(self._who(instance), _reason(exc)))
                return
            self._ui(self._object_changed, True, tr("Creato {0}").format(key)
                     + (f" \"{name.strip()}\"" if name.strip() else "") + " " + tr("in {0}").format(self._who(instance)))

        self._thread(work)

    @Slot(str)
    def deleteObject(self, key):
        if not key or not self._busy_guard(tr("oggetto non eliminato")):
            return
        instance = self._device

        def work():
            try:
                self.engine.delete_object(instance, key)
            except Exception as exc:  # noqa: BLE001 - 7.18.4: anche un errore imprevisto chiude il dialogo
                self._ui(self._object_changed, False, tr("{0} non eliminato da {1}: {2}").format(key, self._who(instance), _reason(exc)))
                return
            self._ui(self._object_changed, True, tr("Eliminato {0} da {1}").format(key, self._who(instance)))

        self._thread(work)

    def _object_changed(self, ok, message):
        self.log(f"BACnet: {message}", "success" if ok else "error")
        self.writeFinished.emit(ok, message)
        if ok:
            self.reloadObjects()

    @Slot("QVariantList", str, str, str)
    def writeMultiple(self, keys, prop, text, priority):
        """La stessa scrittura su piu' oggetti in una richiesta (WritePropertyMultiple)."""
        if not self._busy_guard(tr("scrittura non fatta")):
            self.writeFinished.emit(False, tr("BACnet non avviato o nessun dispositivo aperto"))
            return
        keys = [str(k) for k in keys]
        if not keys:
            self.writeFinished.emit(False, tr("Nessun oggetto scelto"))
            return
        try:
            level = int(priority) if str(priority).strip() else None
            if level is not None and not 1 <= level <= 16:
                raise ValueError
        except ValueError:
            self.writeFinished.emit(False, tr("Priorità: da 1 a 16"))
            return
        instance = self._device
        prop = (prop or "present-value").strip()
        at = tr(" con priorità {0}").format(level) if level is not None else ""

        def work():
            try:
                method = self.engine.write_multiple(instance, [(k, prop, text, level, None) for k in keys])
            except Exception as exc:  # noqa: BLE001 - 7.18.4: anche un errore imprevisto chiude il dialogo
                self._ui(self._written, False, instance, "", tr("Scrittura multipla non riuscita in {0}: {1}").format(self._who(instance), _reason(exc)))
                return
            how = "WritePropertyMultiple" if method == "WPM" else tr("una WriteProperty per oggetto (il dispositivo non ha WPM)")
            self._ui(self._written, True, instance, "", tr("Scritto {0} in {1} di device,{2} ({3}{4}, con {5})").format(text, plural(len(keys), 'oggetto', 'oggetti'), instance, prop, at, how))

        self._thread(work)

    @Slot(str, str, str, str, str)
    def writeIndexed(self, key, prop, text, priority, index):
        """Come write, con l'indice di un array (vuoto = la proprieta' intera)."""
        raw = str(index).strip()
        if not raw:
            self._write(key, prop, text, priority, release=False)
            return
        try:
            position = int(raw)
            if position < 0:
                raise ValueError
        except ValueError:
            self.writeFinished.emit(False, tr("Indice: un numero da 0 (0 = quanti elementi)"))
            return
        self._write(key, prop, text, priority, release=False, index=position)

    # =================================================================
    # grafico del monitor COV
    # =================================================================
    @Property(int, notify=covHistoryChanged)
    def covHistoryRevision(self):
        return self._cov_revision

    _cov_revision = 0

    def _flush_cov_history(self):
        if self._cov_history_dirty:
            self._cov_history_dirty = False
            self._cov_revision += 1
            self.covHistoryChanged.emit()

    @Slot(int, result="QVariantList")
    def covHistory(self, cov_key):
        return [[t, v] for t, v in self._cov_history.get(int(cov_key), ())]

    # =================================================================
    def shutdown(self):
        self._fd_timer.stop()
        self._sim_timer.stop()
        self._traffic_timer.stop()
        self._cov_history_timer.stop()
        self.engine.set_traffic(None)
        self.engine.event_callback = None
        self._trend_generation += 1
        self._sched_generation += 1
        self._alarms_generation += 1
        self._discovery_generation += 1
        self._tree_timer.stop()
        self._auto_timer.stop()
        for instance in list(self._load_gen):
            self._load_gen[instance] += 1
        self._properties_generation += 1
        for fn in (self.engine.stop, self._stop_demo, lambda: self._stop_all_sims(wait=True)):
            try:
                fn()
            except Exception:
                pass
