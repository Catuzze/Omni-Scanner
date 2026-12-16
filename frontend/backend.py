"""View-model Qt dell'app.

Regole:
  * i worker (connessione, scansione, lettura, scrittura) girano su thread
    propri e NON toccano mai oggetti Qt: rimandano tutto al main thread con
    self._ui(funzione, *argomenti), come `_ui` della versione Tk;
  * ogni ciclo continuo ha una "generazione": uno Stop→Start rapido fa uscire
    il vecchio thread invece di affiancarlo al nuovo;
  * l'engine serializza già le richieste con il suo lock, quindi lettura e
    scansione non si pestano i piedi sul bus.
"""
import csv
import json
import math
import os
import sys
import tempfile
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Property, QSettings, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.modbus import (  # noqa: E402
    MODBUS_EXCEPTION_NAMES, MODBUS_EXCEPTION_TEXT, SERVER_TABLE_TAGS, BusMonitor, ModbusEngine, ModbusError,
    ModbusServerEngine, ModbusServerError, RtuPortError, autodetect_rtu_full, format_duration, new_slave_stats, plan_read_spans,
    record_stats,
)
from core import updates  # noqa: E402
from core.edizione import CURRENT as EDITION, EXE, NAME  # noqa: E402
from core.logfiles import DailyLog  # noqa: E402
from core.signals import CsvReplay, make_signal  # noqa: E402
from core.version import VERSION  # noqa: E402
from core import decoding as dec  # noqa: E402
from core import ebo  # noqa: E402
from core import automap  # noqa: E402
from core import clone as clones  # noqa: E402
from core import diagnosis as diag  # noqa: E402
from .bacnet_backend import BacnetBackend  # noqa: E402
from .network_backend import NetworkBackend
from .layout_prefs import LayoutPrefs  # noqa: E402
from .aiuto import HelpModel  # noqa: E402
from .sniffer_backend import SnifferModel  # noqa: E402
from .demo import DemoEngine  # noqa: E402
from .i18n import I18n  # noqa: E402
from .viewmodel import ViewModel  # noqa: E402
from .models import LevelFilter, ListModel  # noqa: E402
from core.i18n import LANGUAGES, N_, tr, translate  # noqa: E402
from core.i18n import plural as i18n_plural  # noqa: E402

LOG_LIMIT = 2000

# Nei log ogni richiesta Modbus si scrive allo stesso modo:
#   slave 1, holding register da 0 a 11 (12 registri) ... [FC03]
# prima la frase che capisce chiunque (slave, tabella, indirizzi, quantita'),
# poi fra parentesi quadre in fondo il dato per il tecnico: function code ed
# eventuali registri in esadecimale. Gli indirizzi sono offset di protocollo
# (0-based), salvo nella Lettura dove seguono la notazione scelta a video.
TABLE_NAMES = {"Holding Registers": ("holding register", 3, N_("registri")),
               "Input Registers": ("input register", 4, N_("registri")),
               "Coils": ("coil", 1, "coil"),
               "Discrete Inputs": ("discrete input", 2, N_("ingressi"))}


def span(address, count=1, unit=None):
    if count <= 1:
        return f"{address}"
    return tr("da {0} a {1}").format(address, address + count - 1) + (f" ({count} {tr(unit)})" if unit else "")


def request(slave, regtype, address, count=1):
    name, _, unit = TABLE_NAMES.get(regtype, (regtype, 0, N_("indirizzi")))
    return f"slave {slave}, {name} {span(address, count, unit)}"


def fc_tag(regtype=None, fc=None, extra=""):
    code = fc or TABLE_NAMES.get(regtype, ("", 0, ""))[1]
    return f" [FC{code:02d}{extra}]" if code else ""


def registers_hex(values):
    return " ".join(f"0x{int(v) & 0xFFFF:04X}" for v in values)


def describe_exception(code):
    """"04 SLAVE DEVICE FAILURE (errore interno del dispositivo)" per i log."""
    if code is None:
        return tr("sconosciuta")
    name = MODBUS_EXCEPTION_NAMES.get(code, "")
    text = tr(MODBUS_EXCEPTION_TEXT.get(code, ""))
    return f"{code:02d}" + (f" {name}" if name else "") + (f" ({text})" if text else "")


def plural(n, one, many):
    """'3 dispositivi': le parole nella lingua scelta (7.0)."""
    return i18n_plural(n, one, many)


def map_offset_tag(entry, style):
    """L'offset di protocollo fra [ ] in fondo, se a video c'e' un'altra notazione."""
    if style == dec.ADDR_STYLE_RAW:
        return ""
    words = dec.MAP_TYPE_REGS[entry["type"]]
    last = entry["address"] + words - 1
    return f" [offset {entry['address']}" + (f"-{last}" if words > 1 else "") + "]"


def map_entry_text(entry, regtype="Holding Registers", style=dec.ADDR_STYLE_RAW):
    """Voce della mappa nei log: tipo, ordine, indirizzi nella notazione a
    video (come la tabella dei registri) e scaling."""
    kind = entry["type"]
    words = dec.MAP_TYPE_REGS[kind]
    first = dec.format_address(entry["address"], regtype, style)
    last = dec.format_address(entry["address"] + words - 1, regtype, style)
    where = tr("registro {0}").format(first) if words == 1 else tr("registri da {0} a {1}").format(first, last)
    text = f"{kind}" + (f" {entry.get('order', 'ABCD')}" if words > 1 else "") + f", {where}"
    if kind == "BITFIELD":
        names = dec.map_bit_names(entry.get("label", ""))
        return text + (f", bit {', '.join(f'{b}={n}' for b, n in sorted(names.items()))}" if names else "")
    extra = []
    if entry.get("scale", 1.0) != 1.0:
        extra.append(f"gain {entry['scale']:g}")
    if entry.get("offset", 0.0) != 0.0:
        extra.append(f"offset {entry['offset']:g}")
    if entry.get("unit"):
        extra.append(tr("unità {0}").format(entry['unit']))
    return text + (", " + ", ".join(extra) if extra else "")

# Tabelle del server simulato -> nomi della Lettura (per la notazione PLC).
SERVER_REGTYPES = {"holding": "Holding Registers", "input": "Input Registers",
                   "coil": "Coils", "discrete": "Discrete Inputs"}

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


def finite(value):
    """float(value), ma NaN e infinito (anche "1e400") sono un errore: scala, offset e soglie
    devono essere numeri veri (RI-02 del ricontrollo della 7.18.2)."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{value!r}")
    return number
# Righe del log che non sono di un protocollo: restano visibili con i filtri Modbus e BACnet.
# (in tutte e due le lingue: le traduzioni cominciano con la traduzione del prefisso)
APP_LOG_PREFIXES = (NAME, N_("Aggiornament"), N_("Errore interno UI"), N_("Diagnostica"))
# Scansione: sotto queste letture per ID la qualita' non si da' (una domanda per ID)
SCAN_QUALITY_MIN_REQUESTS = 5
# Eccezioni "occupato": un gateway che le usa per gli ID assenti si confonde con
# uno slave vero ma occupato, e quegli ID si riprovano (vedi toggleScan)
SCAN_BUSY_CODES = (5, 6)
MONITOR_TABLE_SHORT = {"Holding Registers": "HR", "Input Registers": "IR",
                       "Coils": "Coil", "Discrete Inputs": "DI"}
# Campioni tenuti per riga: alimentano il grafico e l'esportazione CSV.
MONITOR_HISTORY = 600
# Frame tenuti nella tabella del traffico bus.
BUS_MAX_ROWS = 2000


class Backend(ViewModel):

    # connessione
    connectionChanged = Signal()
    exitDecided = Signal()          # l'app sta per chiudersi (installer avviato): Main.qml non chiede piu'
    connectionErrorChanged = Signal()
    autoReconnectChanged = Signal()
    metricsChanged = Signal()
    errorCountChanged = Signal()
    statusChanged = Signal()
    # scansione
    scanChanged = Signal()
    deviceInfoReady = Signal(int, "QVariantMap")
    # lettura
    readerChanged = Signal()
    readerSpecChanged = Signal()
    interpretationChanged = Signal()
    writeFinished = Signal(bool, str)
    readerOriginChanged = Signal()
    unsavedChanged = Signal()
    directWriteChanged = Signal()
    directWriteFinished = Signal(bool, str)
    # monitor
    monitorChanged = Signal()
    monitorFieldsChanged = Signal()
    monitorSample = Signal(str, float, bool)
    monitorSlavesChanged = Signal()
    monitorStaleChanged = Signal()
    monitorHistoryReset = Signal(str)
    # esplora dispositivo (mappa automatica e clone)
    exploreChanged = Signal()
    exploreFieldsChanged = Signal()
    # diagnosi della linea
    diagnosisChanged = Signal()
    diagnosisFieldsChanged = Signal()
    # server simulato
    serverChanged = Signal()
    serverFieldsChanged = Signal()
    # mappa di decodifica
    decodeChanged = Signal()
    # traffico bus e rilevamento RTU
    busChanged = Signal()
    rtuDetectChanged = Signal()
    rtuParamsDetected = Signal("QVariantMap")
    # aggiornamenti
    updateChanged = Signal()
    toast = Signal(str, str)
    overviewChanged = Signal()

    def __init__(self, file_log=None):
        super().__init__()
        self._settings = QSettings()
        # 7.0: la lingua (italiano o inglese) prima di tutto il resto, cosi' i
        # testi fatti da qui in poi sono gia' nella lingua scelta
        self._i18n = I18n(self)
        # ogni riga del log anche su file, uno al giorno (core/logfiles.py);
        # main_qt passa il suo, cosi' errori di avvio e log dell'app stanno insieme
        self._file_log = file_log if file_log is not None else DailyLog()
        self._file_log_warned = False
        self._app_prefixes = None
        # la sezione BACnet (7.0): un view-model suo, lo stesso log
        self.bacnet = BacnetBackend(log=self.log, parent=self)
        self._network = NetworkBackend(parent=self, settings=self._settings)
        # 7.13: come l'utente ha sistemato pagine e schede (Personalizza)
        self._layout = LayoutPrefs(self._settings, parent=self)
        # 7.17: manuale, termini e licenze, "Segnala un problema" (frontend/aiuto.py); le lambda
        # leggono _open_url e _updates_repo al momento, cosi' le prove possono sostituirli
        self._aiuto = HelpModel(log=self.log, diagnostics=self.diagnostics,
                                log_folder=lambda: self._file_log.folder,
                                open_url=lambda url: self._open_url(url),
                                repo=lambda: self._updates_repo, parent=self)
        self._i18n.on_change(self._retranslate)
        # 7.18.2: la provenienza dei valori a video dipende da lettura, campi e connessione
        for signal in (self.readerChanged, self.readerSpecChanged, self.connectionChanged):
            signal.connect(self.readerOriginChanged)
        # 7.18.2 (BS-02): cio' che si perderebbe chiudendo la finestra
        for signal in (self.monitorChanged, self.decodeChanged):
            signal.connect(self.unsavedChanged)

        self._real_engine = ModbusEngine()
        self._demo_engine = DemoEngine()
        self.engine = self._real_engine
        # RI-01 (ricontrollo della 7.18.2): il motore cambia dispositivo (connessione,
        # disconnessione) solo tenendo questo lucchetto, e una scrittura lo tiene dal controllo
        # della connessione fino alla fine dell'invio. Cosi' un comando confermato su A che parte
        # tardi o non parte (connessione cambiata) o arriva ad A; mai al dispositivo collegato dopo.
        # Solo nei thread di lavoro, mai sul thread dell'interfaccia.
        self._link_io = threading.Lock()

        # --- connessione
        self._state = "disconnected"      # disconnected | connecting | connected | disconnecting
        self._connection_error = ""
        self._endpoint = ""
        self._demo = False
        self._user_disconnected = False
        self._auto_reconnect = self._settings.value("conn/autoReconnect", True, type=bool)
        self._status = tr("Pronto")
        self._metrics = {"requests": 0, "ok": 0, "errors": 0, "timeouts": 0}
        # 7.18.2 (BS-04): collegamento caduto (socket chiuso, adattatore tolto) mentre si e'
        # "connessi": lo dice il motore (link_lost), qui la copia per la barra e la riconnessione
        self._link_lost = False
        self._link_error = ""
        self._reconnecting = False
        self._error_count = 0
        self._unseen_errors = 0

        # --- log
        self._log = ListModel(("time", "level", "message", "source"), self)
        self._log_view = LevelFilter(self._log, self)

        # --- scansione
        self._devices = ListModel(("slave", "status", "response", "errorsText", "quality", "level"), self)
        self._scanning = False
        self._scan_stop = False
        self._scan_done = 0
        self._scan_total = 0
        self._scan_found = 0

        # --- lettura
        self._registers = ListModel(("offset", "address", "decimal", "hex", "binary", "int16", "uint16",
                                     "interpreted", "interpretedFull", "group", "isBit", "mapLabel"), self)
        self._reader_paused = False
        try:
            self._reader_recent = json.loads(self._settings.value("reader/recent", "[]"))
        except (ValueError, TypeError):
            self._reader_recent = []
        self._reader_recent = [r for r in self._reader_recent if isinstance(r, dict)
                               and set(r) == {"slave", "regtype", "address", "count", "kind", "order", "interval", "addrStyle"}
                               and all(isinstance(v, str) for v in r.values())][:8] if isinstance(self._reader_recent, list) else []
        try:
            self._reader_columns = json.loads(self._settings.value("reader/columns", '["mapLabel", "decimal", "hex", "binary", "int16", "uint16", "interpreted"]'))
        except (ValueError, TypeError):
            self._reader_columns = ["mapLabel", "decimal", "hex", "binary", "int16", "uint16", "interpreted"]
        if not isinstance(self._reader_columns, list):
            self._reader_columns = ["mapLabel", "decimal", "hex", "binary", "int16", "uint16", "interpreted"]
        self._reader_running = False
        self._reader_generation = 0
        # 7.18.1 (correzione): letture singole in ordine. Ogni richiesta ha il suo numero e vale
        # solo l'ultima; al massimo una in volo, la richiesta arrivata intanto parte dopo
        self._reader_request = 0
        self._reader_once_busy = False
        self._reader_once_again = False
        # 7.18.1 (correzione): Pag Giu' sveglia il ciclo della lettura continua, che se no con un
        # intervallo lungo leggeva il blocco nuovo solo al giro dopo (fino a tutto l'intervallo)
        self._reader_wake = threading.Event()
        self._reader_pause_told = False      # l'avviso "in pausa: indirizzo spostato", una volta per pausa
        self._reader_spec = None
        self._reader_error_sig = None
        self._last_values = []
        self._last_spec = None
        # 7.18.2 (BS-01): da quale connessione vengono i valori a video. `_session` cresce a ogni
        # connessione aperta o chiusa (la riconnessione automatica no: stesso destinatario), e una
        # scrittura nata da una riga letta va solo se la riga e' della connessione di adesso
        self._session = 0
        self._last_origin = {}
        self._last_read_at = ""
        self._last_read_ms = 0.0
        self._reader_failure = ""            # 7.5: l'ultima lettura dello slave nel campo non e' riuscita
        self._selected_row = -1
        self._interp_value = "—"
        self._interp_info = ""
        self._order_preview = []
        self._selected_info = ""
        self._reader_fields = {
            "slave": self._settings.value("reader/slave", "1"),
            "regtype": self._settings.value("reader/regtype", "Holding Registers"),
            "address": self._settings.value("reader/address", "0"),
            "count": self._settings.value("reader/count", "10"),
            "kind": self._settings.value("reader/kind", "Raw"),
            "order": self._settings.value("reader/order", "ABCD"),
            "interval": self._settings.value("reader/interval", "500"),
            "addrStyle": self._settings.value("reader/addrStyle", dec.ADDR_STYLE_RAW),
        }
        self._reader_error = ""

        self._direct_write_busy = False

        # --- monitor
        self._monitor_rows = ListModel(
            ("key", "slave", "regtype", "addressText", "name", "typeText", "title", "rawText",
             "valueText", "fullText", "decimals", "unit", "state", "limitsText", "low", "high",
             "errorDetail", "sampleAt"), self)
        self._monitor_slaves = ListModel(("slave", "state", "text", "detail"), self)
        self._monitor_health = {}       # slave -> risposte, errori, offline (thread del monitor)
        self._monitor_health_view = {}  # copia per la striscia degli slave
        self._monitor_slaves_text = ""
        self._monitor_split = set()     # (slave, tabella) che rifiutano le letture a blocchi
        self._monitor_pause_ms = 0
        self._monitor_specs = {}        # key -> (slave, regtype, address, registri), letto dal thread
        self._monitor_conf = {}         # key -> soglie e conversione, letto dal thread
        self._monitor_history = {}      # key -> deque di (ora, grezzo, convertito)
        self._monitor_index = {}        # key -> riga nel modello
        self._monitor_lock = threading.Lock()
        self._monitor_running = False
        self._monitor_generation = 0
        self._monitor_seq = 0
        self._monitor_interval_ms = 500
        self._monitor_error_sig = {}
        self._monitor_slow_warned = False
        self._monitor_transactions = 0
        self._monitor_error = ""
        self._monitor_fields = {
            "slave": self._settings.value("monitor/slave", "1"),
            "regtype": self._settings.value("monitor/regtype", "Holding Registers"),
            "address": self._settings.value("monitor/address", "0"),
            "addrStyle": self._settings.value("monitor/addrStyle", dec.ADDR_STYLE_RAW),
            "interval": self._settings.value("monitor/interval", "500"),
            "pause": self._settings.value("monitor/pause", "0"),
            # "sign" era il nome della 6.3 (solo UINT16/INT16)
            "type": self._settings.value("monitor/type", self._settings.value("monitor/sign", "UINT16")),
            "order": self._settings.value("monitor/order", "ABCD"),
            "label": "",
            "scale": self._settings.value("monitor/scale", "1"),
            "offset": self._settings.value("monitor/offset", "0"),
            "unit": self._settings.value("monitor/unit", ""),
            "decimals": self._settings.value("monitor/decimals", "auto"),   # 7.18.1
            "low": self._settings.value("monitor/low", ""),
            "high": self._settings.value("monitor/high", ""),
        }

        # --- esplora dispositivo
        self._explore_fields = {
            "slave": self._settings.value("explore/slave", "1"),
            "holding": self._settings.value("explore/holding", "1"),
            "input": self._settings.value("explore/input", "1"),
            "coil": self._settings.value("explore/coil", "0"),
            "discrete": self._settings.value("explore/discrete", "0"),
            "ranges": self._settings.value("explore/ranges", "0-1999"),
            "samples": self._settings.value("explore/samples", "10"),
            "interval": self._settings.value("explore/interval", "1000"),
            "level": self._settings.value("explore/level", "media"),
        }
        self._explore_rows = ListModel(
            ("key", "table", "regtype", "address", "addressText", "width", "type", "order", "typeText",
             "value", "trend", "level", "confidence", "name", "reason", "note", "unit"), self)
        self._explore_running = False
        self._explore_generation = 0
        self._explore_phase = ""
        self._explore_progress = 0.0
        self._explore_summary = ""
        self._explore_error = ""
        self._explore_result = None       # ultimo risultato: per mappa, Monitor, profilo e clone
        self._explore_last_ui = 0.0

        # --- diagnosi della linea
        self._link = {"mode": "", "timeout_s": 1.0, "baud": None, "bits_per_char": 10}
        self._diag_fields = {
            "slaves": self._settings.value("diag/slaves", "1-10"),
            "regtype": self._settings.value("diag/regtype", "Holding Registers"),
            "address": self._settings.value("diag/address", "0"),
            "count": self._settings.value("diag/count", "30"),
        }
        self._diag_source = "sessione"      # "sessione" | "prova"
        self._diag_findings = []
        self._diag_summary = ""
        self._diag_rows = ListModel(("slave", "requests", "answered", "timeouts", "crc", "exceptions", "times",
                                     "state", "verdict"), self)
        self._diag_running = False
        self._diag_generation = 0
        self._diag_phase = ""
        self._diag_progress = 0.0
        self._diag_error = ""
        self._diag_test = None              # ultima prova: {"stats", "duplicates", "when", "link"}
        self._diag_last_ui = 0.0

        # --- server simulato (il motore nasce al primo utilizzo)
        self._server_engine = None
        self._server_clone = None         # clone caricato: {"data": ..., "name": ..., "text": ...}
        self._server_device_id = self._settings.value("server/deviceId", 1, type=int)
        self._server_rows_model = ListModel(
            ("key", "tableLabel", "address", "formatLabel", "valueText", "valueFull", "simText", "state", "errorDetail"),
            self)
        self._server_rows = {}
        self._server_index = {}
        self._server_error_sig = {}
        self._server_error = ""
        self._server_seq = 0
        self._server_running_sig = (False, False, False)
        self._server_replay_sig = False
        self._csv_columns = []
        self._server_fields = {
            "slaveId": str(self._server_device_id),
            "tcpHost": self._settings.value("server/tcpHost", "0.0.0.0"),
            "tcpPort": self._settings.value("server/tcpPort", "5020"),
            "rtuPort": self._settings.value("server/rtuPort", ""),
            "rtuBaud": self._settings.value("server/rtuBaud", "9600"),
            "rtuParity": self._settings.value("server/rtuParity", "N"),
            "rtuStop": self._settings.value("server/rtuStop", "1"),
            "rtuBytesize": self._settings.value("server/rtuBytesize", "8"),
            "newTable": self._settings.value("server/newTable", "Holding Register"),
            "newAddress": self._settings.value("server/newAddress", "0"),
            "newValue": self._settings.value("server/newValue", "0"),
            "newFormat": self._settings.value("server/newFormat", dec.SERVER_RAW),
            "wordOrder": self._settings.value("server/wordOrder", "ABCD"),
            "simKind": self._settings.value("server/simKind", "Sinusoide"),
            "simLow": self._settings.value("server/simLow", "0"),
            "simHigh": self._settings.value("server/simHigh", "100"),
            "simPeriod": self._settings.value("server/simPeriod", "10"),
            "simPhase": self._settings.value("server/simPhase", "0"),
            "simDuty": self._settings.value("server/simDuty", "0.5"),
            "simNoise": self._settings.value("server/simNoise", "0"),
            "simInterval": self._settings.value("server/simInterval", "0.5"),
            "csvPath": "",
            "csvColumn": "",
            "csvLoop": "true",
        }
        self._server_timer = QTimer(self)
        self._server_timer.setInterval(500)
        self._server_timer.timeout.connect(self._server_poll)

        # --- mappa di decodifica multi-tipo (profilo del device)
        self._decode_map = []
        self._decode_model = ListModel(
            ("id", "label", "addressText", "typeName", "scalingText", "valueText", "valueFull"), self)
        self._decode_seq = 0
        self._decode_error = ""
        self._decode_fields = {
            "address": "0", "type": "FLOAT32", "order": "ABCD",
            "label": "", "scale": "1", "offset": "0", "unit": "", "decimals": "auto",
        }

        # --- traffico bus
        self._bus = BusMonitor()
        self._bus_frames = ListModel(("time", "src", "dir", "bytes", "info", "hex", "tone"), self)
        self._bus_timer = QTimer(self)
        self._bus_timer.setInterval(200)
        self._bus_timer.timeout.connect(self._bus_poll)

        # --- rilevamento automatico RTU
        self._rtu_detecting = False
        self._rtu_detect_generation = 0
        self._rtu_detect_status = ""
        self._rtu_detect_applied = False
        self._rtu_found = ListModel(("slave", "detail"), self)

        # --- aggiornamenti dalle release pubbliche su GitHub (core/updates.py)
        self._update = None                 # updates.Update della versione trovata
        self._update_state = ""             # checking | available | latest | downloading | installing | error
        self._update_message = ""
        self._update_progress = 0.0
        self._update_manual = False
        self._update_dismissed = False
        self._update_auto = self._settings.value("updates/auto", True, type=bool)
        # sostituibili nelle prove: nessuna prova deve andare davvero su GitHub
        self._updates_repo = updates.RELEASES_REPO
        self._updates_api = updates.API_URL
        self._update_folder = Path(tempfile.gettempdir()) / f"{EXE}-aggiornamento"
        self._update_delay_ms = 4000        # attesa del controllo all'avvio
        self._open_url = lambda url: QDesktopServices.openUrl(QUrl(url))
        self._quit_app = QGuiApplication.quit

        self._metrics_timer = QTimer(self)
        self._metrics_timer.setInterval(500)
        self._metrics_timer.timeout.connect(self._refresh_metrics)
        self._metrics_timer.start()
        self._decode_saved = self._decode_signature()
        self._monitor_saved = self._monitor_signature()
        self.monitorFieldsChanged.connect(self.monitorChanged)
        # 7.19: Ascolto bus (frontend/sniffer_backend.py): un bus RS-485 ascoltato senza trasmettere.
        # La porta seriale e' una sola: l'ascolto chiede chi la usa (_serial_port_user) e il
        # collegamento RTU, la ricerca RTU e il server RTU chiedono all'ascolto (_serial_port_refusal)
        self._link_port = ""
        self._rtu_detect_port = ""
        # la porta resta della ricerca RTU finche' il suo lavoro non l'ha chiusa davvero (anche
        # dopo Ferma: il generatore manda ancora sonde), e del server RTU gia' dal clic su Avvia
        self._rtu_detect_held = (None, "")      # (generazione, porta)
        self._server_rtu_starting = ""
        self._sniffer = SnifferModel(
            self._settings, log=self.log, demo=self._sniffer_demo, port_busy=self._serial_port_user,
            connection_locked=lambda: self._state != "disconnected",
            address_style=lambda: self._reader_fields.get("addrStyle", dec.ADDR_STYLE_RAW),
            add_to_monitor=self._add_sniffed_to_monitor, copy_text=self.copyText, parent=self)

        try:
            import pymodbus
            from PySide6.QtCore import qVersion
            libs = f" (pymodbus {pymodbus.__version__}, Qt {qVersion()})"
        except Exception:
            libs = ""
        for model in (self._devices, self.bacnet.devices):
            for signal in (model.modelReset, model.dataChanged, model.rowsInserted, model.rowsRemoved):
                signal.connect(self.overviewChanged)
        self._network.overviewChanged.connect(self.overviewChanged)
        self._i18n.changed.connect(self.overviewChanged)
        self.log(tr("{app} {0} avviato{1}").format(self.version, libs, app=NAME))

    # =================================================================
    # infrastruttura
    # =================================================================
    @Slot(str, str)
    def log(self, message, level="info", source=""):
        """source: "modbus", "bacnet" o "app" (avvio, aggiornamenti), per il
        filtro del log; se manca: "app" per le righe dell'app, "modbus" le altre."""
        self._file_log.write(message, level)
        # 7.18.4: il log su file che non si scrive piu' si dice una volta nel pannello (prima mai)
        broken = getattr(self._file_log, "error", "")
        if broken and not self._file_log_warned:
            self._file_log_warned = True
            self.log(tr("Il file di log non si scrive (disco pieno o cartella bloccata): si riprova fra un "
                        "minuto [{0}]").format(broken), "warning", "app")
        elif not broken:
            self._file_log_warned = False
        if not source:
            # 7.18.4: i prefissi (tutte le lingue) si calcolano una volta, non a ogni riga del log
            if self._app_prefixes is None:
                self._app_prefixes = tuple({translate(p, language) for p in APP_LOG_PREFIXES for language in LANGUAGES})
            source = "app" if message.startswith(self._app_prefixes) else "modbus"
        if source in ("modbus", "bacnet"):
            peer = self.bacnet.endpoint if source == "bacnet" else getattr(self, "_endpoint", "")
            self._network.record(source.upper(), peer, level, message)
        self._log.append({"time": datetime.now().strftime("%H:%M:%S"), "level": level, "message": message,
                          "source": source})
        self._log.trim_front(LOG_LIMIT)
        if level == "error":
            self._error_count += 1
            self._unseen_errors += 1
            self.errorCountChanged.emit()
        if level in ("error", "warning", "success") or self._status_is_ready():
            self._status_source, self._status_level = source, level      # 7.18.2 (P9)
            self._set_status(message)

    def _demo_endpoint(self):
        slaves = ", ".join(str(sid) for sid in sorted(self._demo_engine.SLAVES))
        return tr("Demo, slave simulati {0}").format(slaves)

    def _status_is_ready(self):
        return any(self._status == translate("Pronto", language) for language in LANGUAGES)

    def _retranslate(self):
        """La lingua e' cambiata (7.0): si rifanno i testi fatti qui che restano
        a video; i qsTr del QML li rifà il motore, le righe del log restano come sono."""
        if self._status_is_ready():
            self._set_status(tr("Pronto"))
        if self._demo and self._endpoint:
            self._endpoint = self._demo_endpoint()
        self.bacnet.retranslate()
        self._network.retranslate()
        for signal in (self.metricsChanged, self.readerSpecChanged, self.scanChanged, self.monitorChanged,
                       self.exploreChanged, self.diagnosisChanged, self.serverChanged, self.decodeChanged,
                       self.busChanged, self.updateChanged, self.connectionChanged):
            signal.emit()

    def _set_status(self, text):
        if text != self._status:
            self._status = text
            self.statusChanged.emit()

    @Property(str, notify=statusChanged)
    def statusSource(self):
        """7.18.2 (P9): da dove viene la riga del log chiuso (modbus, bacnet, app): la riga in
        fondo dice anche di che sezione e', anche guardando un'altra sezione."""
        return getattr(self, "_status_source", "")

    @Property(str, notify=statusChanged)
    def statusLevel(self):
        return getattr(self, "_status_level", "info")

    @Property(str, constant=True)
    def logFolder(self):
        return str(self._file_log.folder)

    @Slot()
    def openLogFolder(self):
        """La cartella dei log in Esplora file: il tecnico allega il file del
        giorno alla segnalazione."""
        folder = self._file_log.folder
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.log(tr("Cartella dei log non disponibile: {0} ({1})").format(folder, exc), "warning")
            return
        self._open_url(QUrl.fromLocalFile(str(folder)).toString())

    @Slot()
    def clearLog(self):
        self._log.clear()
        self._error_count = 0
        self._unseen_errors = 0
        self.errorCountChanged.emit()

    @Slot(str, result="QVariant")
    def setting(self, key):
        return self._settings.value(key)

    @Slot(str, "QVariant")
    def setSetting(self, key, value):
        self._settings.setValue(key, value)

    @Slot(str)
    def copyText(self, text):
        QGuiApplication.clipboard().setText(text)
        self.toast.emit(tr("Copiato negli appunti"), "success")

    @Property(QObject, constant=True)
    def logModel(self):
        return self._log_view

    @Property("QVariantList", notify=overviewChanged)
    def overviewDevices(self):
        rows = []
        for item in self._devices.items[:3]:
            rows.append({"section": "modbus", "key": str(item["slave"]),
                         "name": tr("Slave {0}").format(item["slave"]),
                         "detail": item.get("response", "") or item.get("status", ""),
                         "tone": item.get("level", "neutral")})
        for item in self.bacnet.devices.items[:3]:
            rows.append({"section": "bacnet", "key": str(item["instance"]),
                         "name": item.get("name") or tr("Dispositivo {0}").format(item["instance"]),
                         "detail": item.get("address", ""), "tone": "neutral"})
        for item in self._network.overviewHosts:
            rows.append({"section": "network", "key": item["ip"],
                         "name": item.get("name") or item["ip"],
                         "detail": item["ip"] + " · " + item.get("evidence", ""),
                         "tone": item.get("tone") or "neutral"})
        return rows

    @Property(QObject, constant=True)
    def network(self):
        return self._network

    @Property(QObject, constant=True)
    def aiuto(self):
        """7.17: backend.aiuto (frontend/aiuto.py): manuale, termini, licenze, segnalazione."""
        return self._aiuto

    @Property(QObject, constant=True)
    def sniffer(self):
        """7.19: backend.sniffer (frontend/sniffer_backend.py): pagina Ascolto bus."""
        return self._sniffer

    def _sniffer_demo(self):
        """L'Ascolto bus usa il bus simulato: con il collegamento aperto se e' in Demo, altrimenti
        se l'interruttore Demo della barra Modbus e' acceso."""
        if self._state != "disconnected":
            return bool(self._demo)
        return str(self._settings.value("conn/demo", "false")).lower() == "true"

    def _serial_port_user(self, port):
        """7.19: chi tiene aperta la porta seriale `port` in questa app ("" se nessuno), con la frase
        per l'Ascolto bus."""
        port = str(port).strip().upper()
        if self._state != "disconnected" and not self._demo and self._link_port.upper() == port:
            return tr("La porta {0} è usata dal collegamento Modbus (RTU): l'ascolto non parte. Scollegati con "
                      "Disconnetti nella barra in alto, poi avvia l'ascolto").format(self._link_port)
        held_port = self._rtu_detect_held[1]
        if held_port and held_port.upper() == port:
            return tr("La porta {0} è usata dalla ricerca dei parametri RTU della barra in alto: aspetta che "
                      "finisca o fermala").format(held_port)
        server_port = self._server_rtu_starting or str(self._server_fields.get("rtuPort", "")).strip()
        if (self.serverRtuRunning or self._server_rtu_starting) and server_port.upper() == port:
            return tr("La porta {0} è usata dal server simulato RTU: fermalo nella pagina Server, poi avvia "
                      "l'ascolto").format(server_port)
        return ""

    def _serial_port_refusal(self, port):
        """7.19: il testo del rifiuto se l'Ascolto bus tiene aperta la porta `port`, o ""."""
        if self._sniffer.port_in_use(port):
            return tr("la porta {0} è in ascolto nella pagina Ascolto bus: ferma l'ascolto prima di usarla "
                      "qui").format(str(port).strip())
        return ""

    def _add_sniffed_to_monitor(self, slave, regtype, address):
        """7.19: un registro visto dall'Ascolto bus come riga del Monitor (valore grezzo)."""
        bits = regtype in dec.BIT_TYPES
        conf = {"regtype": regtype, "address": int(address), "type": "BIT" if bits else "UINT16", "order": "ABCD",
                "label": "", "scale": 1.0, "offset": 0.0, "unit": "", "low": None, "high": None, "decimals": None}
        try:
            added, duplicates = self._add_monitor_rows([(int(slave), conf)])
        except ValueError as exc:
            self.log(tr("Monitor: {0}").format(exc), "warning")
            self.toast.emit(str(exc), "warning")
            return
        self._log_monitor_added(added, duplicates)
        if added:
            self.toast.emit(tr("Aggiunto al Monitor: slave {0}, {1}").format(
                slave, self._monitor_address_text(added[0])), "success")
        else:
            self.toast.emit(tr("Già nel Monitor"), "warning")

    @Property(QObject, constant=True)
    def layout(self):
        """7.13: backend.layout (frontend/layout_prefs.py): pagine e schede personalizzate."""
        return self._layout

    @Property(QObject, constant=True)
    def i18n(self):
        """La lingua (7.0): backend.i18n.lang, setLanguage("en"), toggle()."""
        return self._i18n

    @Property(int, notify=errorCountChanged)
    def errorCount(self):
        return self._error_count

    @Property(int, notify=errorCountChanged)
    def unseenErrors(self):
        """7.14: errori arrivati da quando il tecnico ha guardato il log l'ultima volta. La
        pastiglia del log mostra questi: prima restava "3 errori" per sempre, su ogni pagina."""
        return self._unseen_errors

    @Slot()
    def markErrorsSeen(self):
        if self._unseen_errors:
            self._unseen_errors = 0
            self.errorCountChanged.emit()

    @Property(str, notify=statusChanged)
    def status(self):
        return self._status

    @Property(str, constant=True)
    def version(self):
        return VERSION

    @Slot(result=str)
    def diagnostics(self):
        """Riepilogo da incollare in una segnalazione: versioni e stato."""
        from PySide6 import __version__ as pyside_version
        from PySide6.QtCore import qVersion
        try:
            import pymodbus
            pymodbus_version = pymodbus.__version__
        except Exception:
            pymodbus_version = tr("sconosciuta")
        try:
            import bacpypes3
            bacnet_version = bacpypes3.__version__
        except Exception:
            bacnet_version = tr("sconosciuta")
        lines = [
            f"{NAME} {self.version}",
            f"Python {sys.version.split()[0]} · PySide6 {pyside_version} · Qt {qVersion()} · pymodbus {pymodbus_version}"
            f" · bacpypes3 {bacnet_version}",
            f"Piattaforma: {sys.platform}",
            f"Connessione: {self._state}" + (f" · {self._endpoint}" if self._endpoint else ""),
            tr("Richieste {0} · ok {1} · errori {2} · timeout {3}").format(self._metrics['requests'], self._metrics['ok'], self._metrics['errors'], self._metrics['timeouts']),
            tr("Monitor: {0} righe").format(self._monitor_rows.count) + (tr(" (attivo)") if self._monitor_running else ""),
            tr("Log su file: {0}").format(self._file_log.current_path),
            tr("Certificati HTTPS: {0}").format(updates.certificate_check()),
            tr("Aggiornamenti: ") + (((tr("controllo all'avvio attivo") if self._update_auto else tr("controllo all'avvio spento"))
                                      + (f" · {self._update_message}" if self._update_message else ""))
                                     if self.updateConfigured else updates.unavailable_message()),
            tr("Server simulato: ") + (tr("non avviato") if self._server_engine is None else
                                    f"slave {self._server_engine.device_id}, "
                                    f"TCP {tr('sì') if self._server_engine.is_tcp_running() else 'no'}, "
                                    f"RTU {tr('sì') if self._server_engine.is_rtu_running() else 'no'}"),
            self.bacnet.diagnostics(),
            self._sniffer.diagnostics(),
        ]
        return "\n".join(lines)

    # =================================================================
    # connessione
    # =================================================================
    @Property(str, notify=connectionChanged)
    def connectionState(self):
        return self._state

    @Property(bool, notify=connectionChanged)
    def connected(self):
        return self._state == "connected"

    @Property(bool, notify=connectionChanged)
    def demo(self):
        return self._demo

    @Property(str, notify=connectionChanged)
    def endpoint(self):
        return self._endpoint

    @Property(str, notify=connectionErrorChanged)
    def connectionError(self):
        return self._connection_error

    @Property(bool, notify=autoReconnectChanged)
    def autoReconnect(self):
        return self._auto_reconnect

    @autoReconnect.setter
    def autoReconnect(self, value):
        if bool(value) != self._auto_reconnect:
            self._auto_reconnect = bool(value)
            self._settings.setValue("conn/autoReconnect", self._auto_reconnect)
            self.autoReconnectChanged.emit()

    def _set_state(self, state):
        self._state = state
        self.connectionChanged.emit()
        self._sync_link()

    def _set_connection_error(self, text):
        self._connection_error = text
        self.connectionErrorChanged.emit()

    @staticmethod
    def _validate_connection(cfg):
        mode = str(cfg.get("mode", "TCP")).upper()

        def number(key, cast, low, high, label):
            try:
                value = cast(str(cfg.get(key, "")).replace(",", "."))
            except ValueError:
                raise ValueError(tr("{0} non valido").format(label)) from None
            if not low <= value <= high:
                raise ValueError(tr("{0}: valori ammessi {1}–{2}").format(label, low, high))
            return value

        if mode == "RTU":
            com = str(cfg.get("com", "")).strip()
            if not com:
                raise ValueError(tr("Porta seriale non indicata"))
            return {"mode": "rtu", "com": com,
                    "baud": number("baud", int, 300, 921600, "Baud rate"),
                    "parity": str(cfg.get("parity", "N")),
                    "stopbits": float(cfg.get("stopbits", 1)),
                    "bytesize": int(cfg.get("bytesize", 8)),
                    "timeout": number("timeout", float, 0.05, 60, "Timeout")}
        host = str(cfg.get("host", "")).strip()
        if not host:
            raise ValueError(tr("Indirizzo IP o host non indicato"))
        return {"mode": "tcp", "ip": host,
                "port": number("port", int, 1, 65535, tr("Porta")),
                "timeout": number("timeout", float, 0.05, 60, "Timeout")}

    @Slot("QVariantMap")
    def toggleConnection(self, cfg):
        if self._state == "connected":
            self.disconnectDevice()
            return
        if self._state != "disconnected":
            return
        try:
            params = self._validate_connection(cfg)
        except ValueError as exc:
            self._set_connection_error(str(exc))
            self.log(tr("Connessione non riuscita: parametri non validi ({0})").format(exc), "error")
            return
        refusal = "" if bool(cfg.get("demo", False)) or params["mode"] != "rtu" else             self._serial_port_refusal(params["com"])
        if refusal:
            # 7.19: la porta e' dell'Ascolto bus; due programmi sulla stessa porta non vanno
            self._set_connection_error(tr("Connessione non avviata: {0}").format(refusal))
            self.log(tr("Connessione non avviata: {0}").format(refusal), "error")
            return
        self._set_connection_error("")
        self._demo = bool(cfg.get("demo", False))
        self.engine = self._demo_engine if self._demo else self._real_engine
        # l'hook della cattura sta sul motore, non sul backend: passando da Demo
        # a reale (o viceversa) va riagganciato, o i frame del client spariscono
        if self._bus.is_capturing():
            self._set_frame_hook(self._bus.wrap_client)
        self._user_disconnected = False
        if params["mode"] == "tcp":
            self._endpoint = f"TCP {params['ip']}:{params['port']}"
        else:
            self._endpoint = f"RTU {params['com']} {params['baud']} {params['bytesize']}{params['parity']}{params['stopbits']:g}"
        # per la diagnosi della linea: modo, velocita' e tempo di un carattere
        self._link = {"mode": "Demo" if self._demo else params["mode"].upper(), "timeout_s": params["timeout"],
                      "baud": params.get("baud"),
                      "bits_per_char": 1 + int(params.get("bytesize", 8) or 8) + (0 if params.get("parity", "N") == "N" else 1)
                      + int(params.get("stopbits", 1) or 1)}
        if self._demo:
            self._endpoint = self._demo_endpoint()
        self._link_port = params["com"] if params["mode"] == "rtu" else ""
        self._set_state("connecting")
        self._set_status(tr("Connessione…"))
        self.log(tr("Connessione in corso: {0} (timeout {1:g} s)").format(self._endpoint, params['timeout']))

        def work():
            t0 = time.perf_counter()
            try:
                with self._link_io:     # RI-01: aspetta una scrittura ancora in invio
                    if params["mode"] == "tcp":
                        ok = self.engine.connect_tcp(params["ip"], params["port"], params["timeout"])
                    else:
                        ok = self.engine.connect_rtu(params["com"], params["baud"], params["parity"],
                                                     params["stopbits"], params["bytesize"], params["timeout"])
                message = self.engine.last_error or (tr("Connesso") if ok else tr("Connessione fallita"))
            except Exception as exc:
                ok, message = False, f"{type(exc).__name__}: {exc}"
            self._ui(self._connect_done, bool(ok), message, (time.perf_counter() - t0) * 1000)

        self._thread(work)

    def _connect_done(self, ok, message, elapsed_ms):
        if ok:
            self._session += 1
        self._set_state("connected" if ok else "disconnected")
        if ok:
            self.log(tr("Connesso: {0} (in {1:.0f} ms)").format(self._endpoint, elapsed_ms), "success")
        else:
            self._set_connection_error(message)
            self.log(tr("Connessione non riuscita: {0}").format(message), "error")

    @Slot()
    def disconnectDevice(self):
        if self._state not in ("connected", "connecting"):
            return
        self._user_disconnected = True
        self._scan_stop = True
        self.stopReader()
        self.stopMonitor()
        # BUGFIX: anche le due funzioni della 6.5 (restavano "in corso" su una
        # connessione chiusa); i risultati parziali arrivano come per Ferma
        self.stopExplore()
        self.stopLineTest()
        self._session += 1          # le letture ancora in volo non entrano piu' in tabella
        self._set_state("disconnecting")

        def work():
            try:
                with self._link_io:     # RI-01: un comando gia' sul filo finisce prima su A
                    # 7.18.4: user_disconnect ferma anche una riconnessione automatica in corso
                    getattr(self.engine, "user_disconnect", self.engine.disconnect)()
            except Exception:
                pass
            self._ui(self._disconnect_done)

        self._thread(work)

    def _disconnect_done(self):
        self._set_state("disconnected")
        self.log(tr("Disconnesso da {0}").format(self._endpoint))

    def _sync_link(self):
        """Il collegamento come lo vede il motore: se e' caduto la barra non dice "Connesso" in
        verde (BS-04). Torna a posto alla prima risposta, anche di un altro comando."""
        lost = self._state == "connected" and bool(getattr(self.engine, "link_lost", False))
        error = getattr(self.engine, "link_error", "") if lost else ""
        if (lost, error) != (self._link_lost, self._link_error):
            was = self._link_lost
            self._link_lost, self._link_error = lost, error
            self.connectionChanged.emit()
            if was and not lost and self._state == "connected":
                self.log(tr("Collegamento di nuovo attivo: {0} risponde").format(self._endpoint), "success")

    @Property(bool, notify=connectionChanged)
    def linkLost(self):
        return self._link_lost

    @Property(str, notify=connectionChanged)
    def linkError(self):
        return self._link_error

    @Property(bool, notify=connectionChanged)
    def reconnecting(self):
        return self._reconnecting

    def _set_reconnecting(self, on):
        if on != self._reconnecting:
            self._reconnecting = on
            self.connectionChanged.emit()
        if not on:
            self._sync_link()

    @Slot()
    def reconnectNow(self):
        """Riconnetti (dalla barra, a collegamento perso): stessi parametri, un tentativo."""
        if self._state != "connected" or self._reconnecting:
            return
        self._set_reconnecting(True)
        self.log(tr("Riconnessione a {0}…").format(self._endpoint))

        def work():
            ok = self.engine.reconnect(retries=1, backoff=0)
            detail = "" if ok else (self.engine.last_error or tr("nessun dettaglio dal driver"))
            self._ui(self._reconnect_now_done, ok, detail)

        self._thread(work)

    def _reconnect_now_done(self, ok, detail):
        if ok:
            self.log(tr("Riconnesso a {0}").format(self._endpoint), "success")
        else:
            self.log(tr("Riconnessione non riuscita: {0}").format(detail), "error")
        self._set_reconnecting(False)

    def _refresh_metrics(self):
        self._sync_link()
        self._refresh_monitor_stale()
        totals = {"requests": 0, "ok": 0, "errors": 0, "timeouts": 0}
        for slave in list(self.engine.slave_stats):
            stats = self.engine.get_slave_stats(slave) or {}
            for key in totals:
                totals[key] += stats.get(key, 0)
        if totals != self._metrics:
            self._metrics = totals
            self.metricsChanged.emit()

    @Property(int, notify=metricsChanged)
    def requestCount(self):
        return self._metrics["requests"]

    @Property(int, notify=metricsChanged)
    def okCount(self):
        return self._metrics["ok"]

    @Property(int, notify=metricsChanged)
    def failureCount(self):
        return self._metrics["errors"] + self._metrics["timeouts"]

    @Property(int, notify=metricsChanged)
    def timeoutCount(self):
        return self._metrics["timeouts"]

    def _on_connection_lost(self, failures):
        """Chiamato dai worker (via _ui) dopo errori di connessione ripetuti."""
        return self._auto_reconnect and not self._user_disconnected and failures >= 2

    def _try_reconnect(self, failures, who):
        """Riconnessione dal thread di lettura o del monitor; True se riuscita."""
        self._ui(self.log, tr("Connessione persa ({0} errori di fila durante {1}): riconnessione a {2}, fino a 3 tentativi").format(failures, who, self._endpoint), "warning")
        self._ui(self._set_reconnecting, True)
        try:
            if self.engine.reconnect(retries=3, backoff=1.0):
                self._ui(self.log, tr("Riconnesso a {0}").format(self._endpoint), "success")
                return True
            detail = self.engine.last_error or tr("nessun dettaglio dal driver")
            self._ui(self.log, tr("Riconnessione non riuscita ({0}): nuovo tentativo al prossimo ciclo").format(detail),
                     "error")
            return False
        finally:
            self._ui(self._set_reconnecting, False)

    # =================================================================
    # scansione
    # =================================================================
    @Property(QObject, constant=True)
    def devices(self):
        return self._devices

    @Property(bool, notify=scanChanged)
    def scanning(self):
        return self._scanning

    @Property(int, notify=scanChanged)
    def scanDone(self):
        return self._scan_done

    @Property(int, notify=scanChanged)
    def scanTotal(self):
        return self._scan_total

    @Property(int, notify=scanChanged)
    def scanFound(self):
        return self._scan_found

    @Slot(str, str)
    def toggleScan(self, start_text, end_text):
        if self._scanning:
            self._scan_stop = True
            self.log(tr("Scansione: interruzione richiesta"), "warning")
            return
        if self._state != "connected":
            self.log(tr("Scansione non avviata: nessuna connessione"), "warning")
            return
        try:
            start, end = int(start_text), int(end_text)
        except ValueError:
            self.log(tr("Scansione non avviata: intervallo di ID non valido ({0}-{1})").format(start_text, end_text), "error")
            return
        low, high = min(start, end), max(start, end)
        if high < 0 or low > 247:
            # BUGFIX: prima 300-400 diventava "0 dispositivi trovati su -52 ID"
            self.log(tr("Scansione non avviata: intervallo di ID fuori da 0–247 ({0}-{1})").format(start_text, end_text), "error")
            return
        start, end = max(0, low), min(247, high)
        self._scan_stop = False
        self._scanning = True
        self._scan_done, self._scan_total, self._scan_found = 0, end - start + 1, 0
        self._devices.clear()
        self.engine.reset_stats()
        self.scanChanged.emit()
        self._scan_t0 = time.monotonic()
        timeout = getattr(self.engine, "_last_params", {}).get("timeout")
        self.log(tr("Scansione avviata: ID da {0} a {1} ({2} ID), una lettura di prova per ID").format(start, end, end - start + 1) + (tr(", attesa massima {0:g} s per risposta").format(timeout) if timeout else "")
                 + " [FC03, holding register 0]")

        def work():
            found = 0
            stopped = False
            ignored = []            # ID a cui ha risposto il gateway, non uno slave
            uncertain = []          # "occupato" anche alla seconda prova, come il gateway per gli assenti
            answers = {}            # eccezione -> quanti ID l'hanno data (per il riepilogo)

            def gateway_answer(probe):
                return (probe["present"] and absent is not None and probe["kind"] == "exception"
                        and probe["code"] == absent["code"])

            def add(slave, elapsed, probe):
                nonlocal found
                found += 1
                if probe["kind"] == "exception":
                    answers[probe["code"]] = answers.get(probe["code"], 0) + 1
                self._ui(self._add_device, slave, elapsed, probe)

            try:
                absent = self._absent_answer()
                for index, slave in enumerate(range(start, end + 1), start=1):
                    if self._scan_stop:
                        stopped = True
                        break
                    t0 = time.perf_counter()
                    probe = self.engine.probe_slave(slave)
                    elapsed = (time.perf_counter() - t0) * 1000
                    if gateway_answer(probe):
                        ignored.append(slave)
                    elif probe["present"]:
                        add(slave, elapsed, probe)
                    self._ui(self._scan_progress, index, found)
                # BUGFIX (slave occupato sparito): se il gateway dice "occupato"
                # (05/06) per gli ID assenti, uno slave vero ma occupato in
                # quell'istante risponde allo stesso modo e spariva. Quegli ID
                # si riprovano alla fine, quando l'occupazione e' passata: chi
                # risponde diversamente c'e', gli altri restano incerti.
                if ignored and absent["code"] in SCAN_BUSY_CODES and not stopped:
                    self._ui(self.log, tr("Scansione: seconda prova su {0} che {1} risposto «occupato» come il gateway per gli assenti "
                                          "[FC03, holding register 0]").format(plural(len(ignored), 'ID', 'ID'), tr('ha' if len(ignored) == 1 else 'hanno')))
                    retry, ignored = ignored, []
                    for slave in retry:
                        if self._scan_stop:
                            stopped = True
                            uncertain.extend(retry[retry.index(slave):])
                            break
                        t0 = time.perf_counter()
                        probe = self.engine.probe_slave(slave)
                        elapsed = (time.perf_counter() - t0) * 1000
                        if gateway_answer(probe):
                            uncertain.append(slave)
                        elif probe["present"]:
                            add(slave, elapsed, probe)
                            self._ui(self._scan_progress, end - start + 1, found)
            except Exception as exc:
                self._ui(self.log, tr("Scansione: errore interno ({0}: {1})").format(type(exc).__name__, exc), "error")
                absent = None
            self._ui(self._scan_finished, found, stopped, end - start + 1, ignored, absent, answers, uncertain)

        self._thread(work)

    def _absent_answer(self):
        """Via TCP (di solito un gateway verso RS-485) prima della scansione si
        interroga l'ID riservato 250, che nessuno slave puo' avere: la risposta
        e' il modo in cui QUEL gateway dice "non c'e' nessuno". Molti non usano
        le eccezioni standard 10/11 ma per esempio la 04, e allora ogni ID
        sembrava presente. Ritorna la risposta se e' un'eccezione da
        confrontare con gli altri ID, altrimenti None. Gira nel thread della
        scansione."""
        if getattr(self.engine, "_last_mode", None) != "tcp":
            return None
        probe_id = ModbusEngine.PROBE_ABSENT_ID
        probe = self.engine.probe_slave(probe_id)
        self.engine.forget_stats(probe_id)
        if probe["kind"] == "exception":
            self._ui(self.log, tr("Scansione: l'ID {0}, che nessuno slave può avere, riceve l'eccezione {1}: è il modo in cui il "
                                  "gateway risponde per gli slave assenti. Gli ID che ricevono la stessa risposta non contano come "
                                  "trovati [FC03, holding register 0]").format(probe_id, describe_exception(probe['code'])), "warning")
            return probe
        if probe["kind"] == "data":
            self._ui(self.log, tr("Scansione: anche l'ID {0}, che nessuno slave può avere, risponde con dei dati: il dispositivo a "
                                  "questo indirizzo IP risponde a qualsiasi ID. È un dispositivo Modbus TCP che ignora lo Slave "
                                  "ID, oppure un gateway che risponde lui stesso invece di passare la domanda sulla linea RS-485 "
                                  "(controllare la modalità del gateway)").format(probe_id),
                     "warning")
        return None

    def _device_row(self, slave, elapsed, probe=None):
        stats = self.engine.get_slave_stats(slave) or {"requests": 1, "errors": 0, "timeouts": 0}
        failures = stats.get("errors", 0) + stats.get("timeouts", 0)
        requests = max(stats.get("requests", 1), 1)
        rate = failures / requests
        level = "ok" if rate == 0 else "low" if rate < 0.1 else "mid" if rate < 0.3 else "high" if rate < 0.6 else "critical"
        quality = tr({"ok": N_("Ottima"), "low": N_("Buona"), "mid": N_("Instabile"), "high": N_("Scarsa"),
                      "critical": N_("Critica")}[level])
        if requests < SCAN_QUALITY_MIN_REQUESTS:
            # BUGFIX: la scansione fa una domanda per ID, e "0 / 1" dava sempre
            # "Ottima". Con cosi' poche letture la qualita' non e' misurata: la
            # misura la Diagnosi linea (clic destro › Prova la linea).
            level, quality = "none", tr("Da misurare")
        # ha risposto con un'eccezione: e' vivo, ma il registro 0 non glielo si puo' leggere
        exception = probe is not None and probe.get("kind") == "exception"
        status = tr("Online · ecc. {0:02d}").format(probe['code']) if exception else "Online"
        return {"slave": slave, "status": status, "answer": "exception" if exception else "data",
                "response": f"{elapsed:.1f} ms",
                "errorsText": f"{failures} / {requests}  ({rate:.0%})", "quality": quality, "level": level}

    def _add_device(self, slave, elapsed, probe=None):
        row = self._device_row(slave, elapsed, probe)
        items = self._devices.items
        if items and items[-1]["slave"] > slave:        # dalla seconda prova: in ordine di ID
            self._devices.replace(sorted(items + [row], key=lambda d: d["slave"]))
        else:
            self._devices.append(row)
        how = ""
        if probe is not None and probe.get("kind") == "exception":
            how = tr(", con l'eccezione {0}").format(describe_exception(probe['code']))
        self.log(tr("Scansione: trovato slave {0} (risposta in {1:.1f} ms{2})").format(slave, elapsed, how))

    def _scan_progress(self, done, found):
        self._scan_done, self._scan_found = done, found
        self.scanChanged.emit()

    def _scan_finished(self, found, stopped, total, ignored=(), absent=None, answers=None, uncertain=()):
        self._scanning = False
        self.scanChanged.emit()
        ids = ", ".join(str(d["slave"]) for d in self._devices.items)
        duration = time.monotonic() - getattr(self, "_scan_t0", time.monotonic())
        listed = f" (slave {ids})" if found and found <= 32 else ""
        devices = plural(found, "dispositivo trovato", "dispositivi trovati")
        if ignored:
            self.log(tr("Scansione: {0} ricevuto dal gateway l'eccezione {1:02d}, la stessa dell'ID {2}: non ci sono "
                        "slave, non contano come trovati").format(plural(len(ignored), 'ID ha', 'ID hanno'), absent['code'], ModbusEngine.PROBE_ABSENT_ID))
        if uncertain:
            which = f" ({dec.slaves_text(uncertain)})" if len(uncertain) <= 32 else ""
            self.log(tr("Scansione: {0}{1}: «occupato» (eccezione {2:02d}) anche alla seconda prova, come il gateway "
                        "risponde per gli ID assenti. Quasi certamente non c'è nessuno, ma uno slave occupato a lungo "
                        "non si distingue: in dubbio, provarli con la Lettura registri").format(plural(len(uncertain), 'ID incerto', 'ID incerti'), which, absent['code']), "warning")
        if stopped:
            self.log(tr("Scansione interrotta dopo {0} ID su {1} ({2:.1f} s): {3}{4}").format(self._scan_done, total, duration, devices, listed), "warning")
            return
        self.log(tr("Scansione completata in {0:.1f} s: {1} su {2} ID{3}").format(duration, devices, total, listed),
                 "success")
        # Rete di sicurezza: se quasi tutti gli ID rispondono con la stessa
        # eccezione, anche senza la prova all'ID 250 (o se il gateway li
        # distingue) e' quasi certo che risponda il gateway al posto loro.
        code, same = max((answers or {}).items(), key=lambda item: item[1], default=(None, 0))
        if total >= 10 and same >= 0.8 * total:
            self.log(tr("Scansione: {0} ID su {1} hanno risposto con la stessa eccezione {2}. Probabilmente non sono "
                        "slave veri ma il gateway che risponde al posto di quelli assenti: controlla con una lettura "
                        "di un registro noto").format(same, total, describe_exception(code)), "warning")
        elif total >= 5 and found == total:
            self.log(tr("Scansione: rispondono tutti gli ID. Probabilmente è un solo dispositivo che ignora lo "
                     "Slave ID: un dispositivo Modbus TCP, oppure un gateway che risponde lui stesso invece di "
                     "passare la domanda sulla linea RS-485"), "warning")

    @Slot()
    def scanToDiagnosis(self):
        """Gli slave trovati nella Diagnosi linea: li' se ne misura la qualita'."""
        slaves = [d["slave"] for d in self._devices.items]
        if not slaves:
            return
        self.setDiagnosisField("slaves", dec.slaves_text(slaves))
        self.log(tr("Diagnosi: slave {0} dalla scansione, pronti per Prova la linea").format(dec.slaves_text(slaves)))

    @Slot(int)
    def identifyDevice(self, slave):
        if self._state != "connected":
            self.log(tr("Identificazione non avviata: nessuna connessione"), "warning")
            return
        self.log(tr("Identificazione in corso: slave {0} [FC43]").format(slave))

        def work():
            try:
                info = self.engine.read_device_identification(slave)
                self._ui(self.deviceInfoReady.emit, slave, info)
                fields = ", ".join(f"{tr(k)}: {v}" for k, v in info.items()) or tr("il dispositivo non ha restituito dati")
                self._ui(self.log, tr("Identificazione slave {0}: {1}").format(slave, fields), "success")
            except ModbusError as exc:
                self._ui(self.log, tr("Identificazione slave {0} non riuscita: {1} [FC43]").format(slave, exc.message), "error")
            except Exception as exc:
                self._ui(self.log, tr("Identificazione slave {0} non riuscita: errore {1}: {2} [FC43]").format(slave, type(exc).__name__, exc), "error")

        self._thread(work)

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
                if exc.category == "connection" and self._on_connection_lost(failures):
                    if self._try_reconnect(failures, tr("la lettura continua")):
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
                    self._order_preview = [dict(p, active=p["order"] == order)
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
        low = self._optional_float(f["low"], tr("Soglia minima"))
        high = self._optional_float(f["high"], tr("Soglia massima"))
        if low is not None and high is not None and low > high:
            raise ValueError(tr("Soglia minima maggiore della massima"))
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
            parts.append(f"scala {conf['scale']:g}")
        if conf["offset"] != 0.0:
            parts.append(f"offset {conf['offset']:+g}")
        if conf["unit"]:
            parts.append(tr("unità {0}").format(conf['unit']))
        if conf.get("decimals") is not None:
            parts.append(plural(conf["decimals"], "decimale", "decimali"))
        if conf["low"] is not None:
            parts.append(f"min {conf['low']:g}")
        if conf["high"] is not None:
            parts.append(f"max {conf['high']:g}")
        return ", ".join(parts)

    @staticmethod
    def _monitor_limits_text(conf):
        parts = []
        if conf["scale"] != 1.0 or conf["offset"] != 0.0:
            parts.append(f"×{conf['scale']:g}" + (f" {conf['offset']:+g}" if conf["offset"] else ""))
        if conf["low"] is not None:
            parts.append(f"min {conf['low']:g}")
        if conf["high"] is not None:
            parts.append(f"max {conf['high']:g}")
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
            "unit": conf["unit"], "state": "idle", "limitsText": self._monitor_limits_text(conf),
            "low": conf["low"], "high": conf["high"],
            "sampleAt": "",         # 7.18.2 (BS-05): l'ora dell'ultimo campione
        }

    def _add_monitor_rows(self, items):
        """items: [(slave, conf)]. Ritorna (aggiunte, doppioni). Una riga uguale a
        una gia' presente (stesso slave, tabella, indirizzo, tipo e ordine) si salta."""
        added, duplicates = [], 0
        with self._monitor_lock:
            existing = {self._monitor_identity(c) for c in self._monitor_conf.values()}
        if self._monitor_rows.count + len(items) > MONITOR_MAX_ROWS:
            raise ValueError(tr("al massimo {0} righe: se ne aggiungerebbero {1} alle {2} presenti").format(MONITOR_MAX_ROWS, len(items), self._monitor_rows.count))
        for slave, template in items:
            conf = dict(template, slave=slave)
            identity = self._monitor_identity(conf)
            if identity in existing:
                duplicates += 1
                continue
            existing.add(identity)
            self._monitor_seq += 1
            key = f"m{self._monitor_seq}"
            self._monitor_index[key] = self._monitor_rows.count
            self._monitor_rows.append(self._monitor_row_item(key, conf))
            width = self._monitor_width(conf["regtype"], conf["type"])
            with self._monitor_lock:
                self._monitor_specs[key] = (slave, conf["regtype"], conf["address"], width)
                self._monitor_conf[key] = conf
                self._monitor_history[key] = deque(maxlen=MONITOR_HISTORY)
            added.append(conf)
        if added:
            self._refresh_monitor_plan()
        return added, duplicates

    @staticmethod
    def _monitor_identity(conf):
        return conf["slave"], conf["regtype"], conf["address"], conf["type"], conf["order"]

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
        number = lambda v: "" if v is None else f"{v:g}"  # noqa: E731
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
        if not reset and last is not None and row is not None:
            current = self._monitor_rows.get(row)
            value = last[2]
            number = float(f"{float(value):.10g}") if isinstance(value, (int, float)) else None
            alarm = number is not None and ((conf["low"] is not None and number < conf["low"])
                                            or (conf["high"] is not None and number > conf["high"]))
            item.update({"rawText": current.get("rawText", "—"), "fullText": current.get("fullText", "—"),
                         "valueText": (dec.value_text(value, *dec.entry_digits(conf))
                                       if number is not None and conf["type"] not in ("BIT", "BITFIELD")
                                       else current.get("valueText", "—")),
                         "state": current.get("state") if current.get("state") not in ("ok", "alarm")
                         else ("alarm" if alarm else "ok"),
                         "sampleAt": current.get("sampleAt", "")})
        if row is not None:
            self._monitor_rows.update(row, item)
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
                        if exc.category == "connection" and self._on_connection_lost(failures):
                            if self._try_reconnect(failures, tr("il monitor")):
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
                self._monitor_rows.update(row, {"rawText": registers_hex(chunk), "valueText": "ERR",
                                                "fullText": "ERR", "state": "error", "errorDetail": str(exc)})
                self._log_monitor_error_once(key, tr("Monitor: {0} non decodificabile come {1} ({2})").format(self._monitor_where(conf), conf['type'], exc))
                return
            raw_text = registers_hex(chunk) if len(chunk) > 1 else str(chunk[0])
            # 7.18.1: a video con i decimali della riga, nel log e in Copia valore tutte le
            # cifre (con 0 decimali 230.4 si vede 230 ma supera il massimo 230: il log lo spiega)
            full = text if conf["type"] == "BITFIELD" else dec.full_number_text(value, conf)
        # soglie e grafico su 10 cifre significative: 222 x 0.1 fa 22.200000000000003,
        # che a video e' 22.2 e non deve superare la soglia massima 22.2. Nello
        # storico (e nel CSV) resta il valore intero: un UINT64 non perde cifre
        number = float(f"{float(value):.10g}")
        if not math.isfinite(number):
            self._apply_monitor_invalid(key, row, conf, chunk, raw_text, text, full, number)
            return
        alarm = ((conf["low"] is not None and number < conf["low"])
                 or (conf["high"] is not None and number > conf["high"]))
        when = datetime.now()
        self._monitor_history[key].append((when.strftime("%H:%M:%S"), raw_text, value))
        self._monitor_last_sample = when
        self._monitor_samples = getattr(self, "_monitor_samples", 0) + 1
        states = getattr(self, "_monitor_alarm", None)
        if states is None:
            states = self._monitor_alarm = {}
        # stato della soglia: None nei limiti, "low" o "high" fuori; si annota
        # ogni cambio, anche il salto diretto da sopra il max a sotto il min
        state = ("low" if conf["low"] is not None and number < conf["low"]
                 else "high" if conf["high"] is not None and number > conf["high"] else None)
        if state != states.get(key):
            states[key] = state
            where = self._monitor_where(conf)
            shown = f"{full}{(' ' + conf['unit']) if conf['unit'] else ''}"
            raw_note = tr("valore grezzo {0}").format(raw_text) if len(chunk) == 1 else tr("registri {0}").format(raw_text)
            if state == "low":
                self.log(tr("Monitor: {0} = {1}, sotto il minimo {2:g} ({3})").format(where, shown, conf['low'], raw_note), "warning")
            elif state == "high":
                self.log(tr("Monitor: {0} = {1}, sopra il massimo {2:g} ({3})").format(where, shown, conf['high'], raw_note), "warning")
            else:
                self.log(tr("Monitor: {0} = {1}, di nuovo nei limiti ({2})").format(where, shown, raw_note))
        self._monitor_rows.update(row, {
            "rawText": raw_text, "valueText": text, "fullText": full, "state": "alarm" if alarm else "ok",
            "errorDetail": "", "sampleAt": when.strftime("%H:%M:%S"),
        })
        self.monitorSample.emit(key, number, alarm)

    def _apply_monitor_invalid(self, key, row, conf, chunk, raw_text, text, full, number):
        """RI-02: il campione e' NaN o infinito (FLOAT dal dispositivo, o conversione fuori
        scala). Non e' 0 e non e' "nei limiti": la riga dice che il valore non si puo' valutare,
        le soglie non si controllano e il grafico non disegna il punto."""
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

    @Slot(QUrl)
    def exportMonitorCsv(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not path.lower().endswith(".csv"):
            path += ".csv"
        samples = sum(len(h) for h in self._monitor_history.values())
        if not samples:
            self.log(tr("CSV del monitor non salvato: nessun valore letto"), "warning")
            return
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
        count = self._monitor_rows.count

        def work():
            partial = path + ".part"
            try:
                with open(partial, "w", newline="", encoding="utf-8-sig") as stream:
                    writer = csv.writer(stream, delimiter=";")
                    writer.writerow(header)
                    for item, conf, history in snapshot:
                        for when, raw, value in history:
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
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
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
                optional = lambda v: None if v is None or v == "" else finite(v)  # noqa: E731
                items.append((slave, {
                    "regtype": regtype, "address": address, "type": kind,
                    "order": str(raw.get("order", "ABCD")) if str(raw.get("order", "ABCD")) in dec.BYTE_ORDERS else "ABCD",
                    "label": str(raw.get("label", "")),
                    "scale": finite(raw.get("scale", 1.0)), "offset": finite(raw.get("offset", 0.0)),
                    "unit": str(raw.get("unit", "")), "low": optional(raw.get("low")), "high": optional(raw.get("high")),
                    "decimals": None if kind in ("BIT", "BITFIELD") else dec.parse_decimals(raw.get("decimals")),
                }))
            except (KeyError, TypeError, ValueError):
                skipped += 1
        # 7.18.2 (BS-03): tutti i controlli prima di toccare l'elenco aperto. Prima si fermava e
        # svuotava e poi si scopriva il file oltre il limite: l'elenco di prima era perso
        unique = {self._monitor_identity(dict(conf, slave=slave)) for slave, conf in items}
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
        try:
            added, _ = self._add_monitor_rows(items)
        except ValueError as exc:       # non dovrebbe piu' capitare: il limite e' controllato sopra
            self.log(tr("Elenco del monitor non aperto: {0}").format(exc), "error")
            return
        slaves = dec.slaves_text(c["slave"] for c in added)
        message = tr("Elenco del monitor aperto: {0} (slave {1}) da {2}").format(plural(len(added), 'riga', 'righe'), slaves or '—', path)
        if not skipped:
            self._monitor_saved = self._monitor_signature()
        self.monitorChanged.emit()
        self.log(message + (tr(", {0} scartate perché non valide").format(skipped) if skipped else ""),
                 "warning" if skipped else "success")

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

    # =================================================================
    # esplora dispositivo: mappa automatica e clone (6.5, versione di prova)
    # =================================================================
    # Si esplora uno slave (quali indirizzi esistono, core/automap.py), se ne
    # rileggono i valori per un po' e si propone una mappa: tipo, ordine e
    # affidabilita' per ogni valore. Il risultato va nella mappa di
    # decodifica, nel Monitor, in un profilo o in un clone per il server
    # simulato (core/clone.py).
    EXPLORE_TABLES = (("holding", "Holding Registers"), ("input", "Input Registers"),
                      ("coil", "Coils"), ("discrete", "Discrete Inputs"))

    @Property(QObject, constant=True)
    def exploreRows(self):
        return self._explore_rows

    @Property("QVariantMap", notify=exploreFieldsChanged)
    def exploreFields(self):
        return self._explore_fields

    @Property(str, notify=exploreFieldsChanged)
    def exploreError(self):
        return self._explore_error

    @Property(bool, notify=exploreChanged)
    def exploreRunning(self):
        return self._explore_running

    @Property(str, notify=exploreChanged)
    def explorePhase(self):
        return self._explore_phase

    @Property(float, notify=exploreChanged)
    def exploreProgress(self):
        return self._explore_progress

    @Property(str, notify=exploreChanged)
    def exploreSummary(self):
        return self._explore_summary

    @Property(bool, notify=exploreChanged)
    def exploreHasResult(self):
        return self._explore_result is not None

    @Property(str, notify=exploreFieldsChanged)
    def exploreHint(self):
        f = self._explore_fields
        try:
            ranges = automap.parse_ranges(f["ranges"])
            samples = max(1, int(str(f["samples"]).strip()))
            interval = max(100, int(str(f["interval"]).strip()))
        except ValueError:
            return tr("Indirizzi come offset di protocollo (0-based): 0-1999, oppure 0-99, 3000-3100.")
        total = sum(b - a + 1 for a, b in ranges)
        tables = sum(f[key] == "1" for key, _ in self.EXPLORE_TABLES) or 1
        record = (samples - 1) * interval / 1000
        return (tr("{0} indirizzi per tabella (offset di protocollo), poi {1} letture di quelli trovati in {2}. Le "
                   "zone che il dispositivo rifiuta si scartano a metà per volta: il tempo dipende dai buchi, non "
                   "da quanto è largo l'intervallo.").format(total, samples, format_duration(record)) if tables else "")

    @Slot(str, str)
    def setExploreField(self, key, value):
        if self._explore_fields.get(key) == value:
            return
        self._explore_fields[key] = value
        self._settings.setValue(f"explore/{key}", value)
        self._explore_error = ""
        if key == "level" and self._explore_result is not None:
            self._render_explore_rows()
        self.exploreFieldsChanged.emit()

    def _explore_spec(self):
        f = self._explore_fields
        try:
            slave = int(str(f["slave"]).strip())
        except ValueError:
            raise ValueError("Slave: numero intero richiesto") from None
        if not 1 <= slave <= 247:
            raise ValueError(tr("Slave: valori ammessi 1–247"))
        tables = [regtype for key, regtype in self.EXPLORE_TABLES if f[key] == "1"]
        if not tables:
            raise ValueError(tr("scegli almeno una tabella"))
        try:
            ranges = automap.parse_ranges(f["ranges"])
        except ValueError as exc:
            raise ValueError(tr("Indirizzi: {0}").format(exc)) from None
        try:
            samples = int(str(f["samples"]).strip())
            interval = int(str(f["interval"]).strip())
        except ValueError:
            raise ValueError(tr("Letture e intervallo: numeri interi richiesti")) from None
        if not 1 <= samples <= 3600:
            raise ValueError(tr("Letture: da 1 a 3600 (con 1 si vede la mappa ma non cosa cambia)"))
        if not 100 <= interval <= 60000:
            raise ValueError(tr("Intervallo: da 100 a 60000 ms"))
        return {"slave": slave, "tables": tables, "ranges": ranges, "samples": samples,
                "interval_s": interval / 1000}

    def _explore_fail(self, message):
        self._explore_error = message
        self.exploreFieldsChanged.emit()
        self.log(f"Esplora: {message}", "error")

    @Slot()
    def toggleExplore(self):
        if self._explore_running:
            self.stopExplore()
        else:
            self.startExplore()

    @Slot()
    def startExplore(self):
        if self._explore_running:
            return
        if self._state != "connected":
            self.log(tr("Esplorazione non avviata: nessuna connessione"), "warning")
            return
        if self._scanning:
            self.log(tr("Esplorazione non avviata: scansione in corso"), "warning")
            return
        try:
            spec = self._explore_spec()
        except ValueError as exc:
            self._explore_fail(str(exc))
            return
        self._explore_error = ""
        self.exploreFieldsChanged.emit()
        self._explore_running = True
        self._explore_generation += 1
        self._explore_result = None
        self._explore_rows.clear()
        self._explore_progress = 0.0
        self._explore_summary = ""
        self._explore_phase = tr("Identificazione del dispositivo (FC43)…")
        self.exploreChanged.emit()
        tables = ", ".join(TABLE_NAMES[r][0] for r in spec["tables"])
        where = ", ".join(f"{a}–{b}" if a != b else str(a) for a, b in spec["ranges"])
        self.log(tr("Esplora: slave {0}, {1}, indirizzi {2}, poi {3} letture ogni {4:g} s (versione di prova)").format(spec['slave'], tables, where, spec['samples'], spec['interval_s']))
        self._thread(self._explore_worker, self._explore_generation, spec)

    @Slot()
    def stopExplore(self):
        if not self._explore_running:
            return
        # BUGFIX (risultati parziali persi): lo stop non cambia la generazione,
        # altrimenti la mappa gia' trovata, consegnata dal worker subito dopo,
        # veniva scartata come vecchia. Cambia solo un nuovo avvio.
        self._explore_running = False
        self._explore_phase = tr("Fermata: si raccolgono i risultati parziali…")
        self.exploreChanged.emit()
        self.log(tr("Esplora: fermata a mano"))

    def _explore_set(self, phase, progress, force=False):
        """Avanzamento verso la UI, al massimo 5 volte al secondo."""
        now = time.monotonic()
        if not force and now - self._explore_last_ui < 0.2:
            return
        self._explore_last_ui = now
        self._ui(self._explore_show, phase, progress)

    def _explore_show(self, phase, progress):
        if not self._explore_running:
            return
        self._explore_phase = phase
        self._explore_progress = max(0.0, min(1.0, progress))
        self.exploreChanged.emit()

    def _explore_worker(self, generation, spec):
        def stop():
            return not self._explore_running or generation != self._explore_generation

        engine, slave = self.engine, spec["slave"]
        started = time.monotonic()

        def read(regtype, address, count):
            return engine.read_table_once(regtype, slave, address, count)

        identity = {}
        try:
            identity = dict(engine.read_device_identification(slave) or {})
        except Exception:
            pass                      # molti dispositivi non hanno la FC43
        explored, series, times, interrupted = {}, {}, [], ""
        total_tables = len(spec["tables"])
        try:
            for index, regtype in enumerate(spec["tables"]):
                name = TABLE_NAMES[regtype][0]

                def progress(done, total, found, index=index, name=name):
                    share = (index + done / max(total, 1)) / total_tables
                    self._explore_set(tr("Esplorazione {0}: {1}/{2} indirizzi, {3} trovati").format(name, done, total, found), 0.6 * share)
                result = automap.explore_table(read, regtype, spec["ranges"], stop=stop, progress=progress)
                explored[regtype] = result
                self._ui(self._log_explored, slave, result, spec["ranges"])
                if stop():
                    break
            found = {r: sorted(e.values) for r, e in explored.items() if e.values}
            if found and not stop():
                def sampled(done, total):
                    self._explore_set(tr("Lettura dei valori trovati: {0} di {1}").format(done, total), 0.6 + 0.35 * done / total,
                                      force=done == total)
                series, times = automap.sample_tables(read, found, spec["samples"], spec["interval_s"],
                                                      stop=stop, progress=sampled)
        except ModbusError as exc:
            # connessione persa (o chiusa con Disconnetti): quello che si e'
            # trovato fin qui resta, se c'e'
            if not any(e.values for e in explored.values()):
                self._ui(self._explore_finished, generation, None, tr("interrotta: {0}").format(exc.message))
                return
            interrupted, series, times = exc.message, {}, []
        except Exception as exc:
            self._ui(self._explore_finished, generation, None, tr("errore interno {0}: {1}").format(type(exc).__name__, exc))
            return
        try:
            if not times:                 # fermata prima: i valori dell'esplorazione
                series = {r: {a: [v] for a, v in e.values.items()} for r, e in explored.items() if e.values}
                times = [0.0] if series else []
            proposals = {}
            for regtype, by_address in series.items():
                proposals[regtype] = (automap.infer_bits(by_address) if regtype in dec.BIT_TYPES
                                      else automap.infer_registers(by_address))
        except Exception as exc:
            self._ui(self._explore_finished, generation, None, tr("errore interno {0}: {1}").format(type(exc).__name__, exc))
            return
        result = {"slave": slave, "identity": identity, "explored": explored, "series": series, "times": times,
                  "interval_s": spec["interval_s"], "proposals": proposals, "endpoint": self._endpoint,
                  "seconds": time.monotonic() - started, "stopped": stop() or bool(interrupted),
                  "interrupted": interrupted}
        self._ui(self._explore_finished, generation, result, "")

    def _log_explored(self, slave, result, ranges):
        name = TABLE_NAMES[result.regtype][0]
        total = sum(b - a + 1 for a, b in ranges)
        if result.unsupported:
            self.log(tr("Esplora: slave {0}, {1}: tabella non disponibile ({2})").format(slave, name, result.unsupported), "warning")
            return
        text = (tr("Esplora: slave {0}, {1}: {2} indirizzi trovati su {3}").format(slave, name, result.found, total)
                + (f" ({automap.ranges_text(result.values)})" if result.values else "")
                + " " + tr("con {0}").format(plural(result.requests, 'richiesta', 'richieste')))
        if result.absent:
            text += "; " + tr("{0} rifiutati").format(len(result.absent))
        if result.silent:
            text += tr("; {0} senza risposta ({1})").format(len(result.silent), automap.ranges_text(result.silent))
        if result.busy:
            text += (tr("; {0} non verificati, dispositivo occupato ({1})").format(len(result.busy), automap.ranges_text(result.busy)))
        if result.stopped:
            text += "; " + tr("esplorazione interrotta: {0}").format(result.stopped)
        self.log(text + fc_tag(result.regtype), "warning" if result.stopped else "info")

    def _explore_finished(self, generation, result, error):
        if generation != self._explore_generation:
            return
        self._explore_running = False
        if result is None:
            self._explore_phase = tr("Esplorazione {0}").format(error)
            self.exploreChanged.emit()
            self.log(f"Esplora: {error}", "error")
            return
        self._explore_result = result
        self._render_explore_rows()
        all_proposals = [p for items in result["proposals"].values() for p in items]
        found = sum(e.found for e in result["explored"].values())
        identity = result["identity"]
        model = identity.get("Modello") or identity.get("Nome prodotto") or identity.get("Codice prodotto")
        self._explore_summary = (f"Slave {result['slave']}" + (f" · {identity.get('Vendor', '')} {model}".rstrip()
                                                                if model else "")
                                 + " · " + tr("{0} indirizzi").format(found) + f" · {automap.summary(all_proposals)}")
        self._explore_progress = 1.0
        interrupted = result.get("interrupted", "")
        self._explore_phase = ((tr("Interrotta ({0}), risultati parziali: ").format(interrupted) if interrupted
                                else tr("Fermata, risultati parziali: ") if result["stopped"] else tr("Fatto in "))
                               + format_duration(result["seconds"])
                               + (tr(", {0} letture").format(len(result['times'])) if result["times"] else ""))
        self.exploreChanged.emit()
        self.log(tr("Esplora: slave {0} in {1}").format(result['slave'], format_duration(result['seconds']))
                 + (" (" + tr("interrotta: {0}").format(interrupted) + ")" if interrupted
                    else tr(" (fermata)") if result["stopped"] else "")
                 + ": " + tr("{0} indirizzi").format(found) + f", {automap.summary(all_proposals)}"
                 + (f" [{identity.get('Vendor', '')} {model}]" if model else ""),
                 "warning" if interrupted else "success")

    def _render_explore_rows(self):
        """La tabella mostra le proposte del livello scelto: le stesse che
        vanno nella mappa, nel Monitor e nel profilo."""
        items = []
        for regtype, proposals in self._explore_selection().items():
            short = MONITOR_TABLE_SHORT[regtype]
            for p in proposals:
                plc = dec.format_address(p.address, regtype, dec.ADDR_STYLE_PLC)
                last = p.address + p.width - 1
                address = f"{p.address}" if p.width == 1 else f"{p.address}–{last}"
                type_text = (f"ASCII · {p.width} reg." if p.type == "ASCII"
                             else p.type + (f" · {p.order}" if p.width > 1 else ""))
                items.append({
                    "key": f"{regtype}:{p.address}", "table": short, "regtype": regtype, "address": p.address,
                    "addressText": f"{address}  ·  {plc}", "width": p.width, "type": p.type, "order": p.order,
                    "typeText": type_text, "value": p.value + (f" {p.unit}" if p.unit else ""), "trend": p.trend,
                    "level": p.level, "confidence": int(round(p.confidence * 100)), "name": p.name,
                    "reason": p.reason, "note": f"{p.name}  ·  {p.reason}" if p.name else p.reason, "unit": p.unit,
                })
        self._explore_rows.replace(items)

    def _explore_selection(self):
        """Le proposte del livello scelto (alta; media e alta; tutte), per tabella."""
        minimum = self._explore_fields.get("level", "media")
        keep = {"alta": ("alta",), "media": ("alta", "media")}.get(minimum, ("alta", "media", "bassa"))
        result = self._explore_result or {}
        return {r: [p for p in items if p.level in keep] for r, items in result.get("proposals", {}).items()}

    def _explore_need_result(self, what):
        if self._explore_result is None:
            self.log(tr("Esplora: {0}: prima serve un'esplorazione").format(what), "warning")
            return False
        return True

    @Slot()
    def exploreToMap(self):
        """Le proposte di holding (o input) nella mappa di decodifica, con la
        Lettura registri puntata sullo stesso slave e tabella."""
        if not self._explore_need_result(tr("niente da mettere nella mappa")):
            return
        selection = self._explore_selection()
        regtype = next((r for r in ("Holding Registers", "Input Registers") if selection.get(r)), None)
        if regtype is None:
            self.log(tr("Esplora: nessuna proposta di registri al livello scelto"), "warning")
            return
        entries = automap.to_map_entries(selection[regtype], minimum="bassa")
        self.setReaderField("slave", str(self._explore_result["slave"]))
        self.setReaderField("regtype", regtype)
        existing = {(e["address"], e["type"]) for e in self._decode_map}
        added = 0
        for entry in entries:
            if (entry["address"], entry["type"]) in existing:
                continue
            self._decode_seq += 1
            self._decode_map.append(dict(entry, id=f"dm{self._decode_seq}"))
            added += 1
        self._decode_map.sort(key=lambda e: e["address"])
        self._render_decode_map()
        self.log(tr("Esplora: {0} alla mappa di decodifica ({1}, slave {2}); i testi restano fuori").format(plural(added, 'voce aggiunta', 'voci aggiunte'), TABLE_NAMES[regtype][0], self._explore_result['slave']),
                 "success")
        self.toast.emit(tr("Mappa di decodifica: {0}").format(plural(added, 'voce aggiunta', 'voci aggiunte')), "success")

    @Slot()
    def exploreToMonitor(self):
        if not self._explore_need_result(tr("niente da mettere nel Monitor")):
            return
        slave = self._explore_result["slave"]
        items = []
        for regtype, proposals in self._explore_selection().items():
            for p in proposals:
                if p.type == "ASCII":
                    continue
                items.append((slave, {
                    "regtype": regtype, "address": p.address, "type": "BIT" if p.type == "BIT" else p.type,
                    "order": p.order if p.width > 1 else "ABCD", "label": p.name.rstrip("?") if p.name else "",
                    "scale": p.scale if p.type not in ("BIT", "BITFIELD") else 1.0, "offset": 0.0,
                    "unit": p.unit, "low": None, "high": None,
                }))
        if not items:
            self.log(tr("Esplora: nessuna proposta al livello scelto da mettere nel Monitor"), "warning")
            return
        try:
            added, duplicates = self._add_monitor_rows(items)
        except ValueError as exc:
            self._monitor_fail(str(exc))
            return
        self._log_monitor_added(added, duplicates, " dall'esplorazione")
        self.toast.emit(tr("Monitor: {0}").format(plural(len(added), 'riga aggiunta', 'righe aggiunte')), "success")

    @Slot(QUrl)
    def saveExploreProfile(self, url):
        if not self._explore_need_result(tr("profilo non salvato")):
            return
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not path.lower().endswith(".json"):
            path += ".json"
        selection = self._explore_selection()
        regtype = next((r for r in ("Holding Registers", "Input Registers") if selection.get(r)), None)
        entries = automap.to_map_entries(selection.get(regtype, []), minimum="bassa") if regtype else []
        if not entries:
            self.log(tr("Esplora: profilo non salvato, nessuna proposta di registri al livello scelto"), "warning")
            return
        profile = {"format": EDITION.file_format("device-profile"), "version": 1, "table": regtype,
                   "source": tr("mappa automatica (da verificare)"), "entries": entries}
        try:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(profile, stream, ensure_ascii=False, indent=2)
            self.log(tr("Esplora: profilo salvato, {0} ({1}) in {2}").format(plural(len(entries), 'voce', 'voci'), TABLE_NAMES[regtype][0], path), "success")
        except OSError as exc:
            self.log(tr("Esplora: profilo non salvato: {0} ({1})").format(path, exc), "error")

    @Slot(QUrl)
    def saveClone(self, url):
        """Il dispositivo esplorato in un .json che il server simulato riproduce."""
        if not self._explore_need_result(tr("clone non salvato")):
            return
        result = self._explore_result
        if not result["series"]:
            self.log(tr("Esplora: clone non salvato, nessun indirizzo trovato"), "warning")
            return
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not path.lower().endswith(".json"):
            path += ".json"
        proposals = [{"table": clones.TABLE_KEYS[r], "address": p.address, "type": p.type, "order": p.order,
                      "label": p.label(), "unit": p.unit, "scale": p.scale, "confidence": round(p.confidence, 2)}
                     for r, items in result["proposals"].items() for p in items]
        absent = {r: e.absent for r, e in result["explored"].items()}
        data = clones.build_clone(result["slave"], result["series"], result["times"], result["interval_s"],
                                  absent=absent, identity=result["identity"], connection=result["endpoint"],
                                  proposals=proposals, app=self.version)
        try:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, separators=(",", ":"))
            self.log(tr("Esplora: clone salvato ({0}) in {1}").format(clones.describe(data), path), "success")
        except OSError as exc:
            self.log(tr("Esplora: clone non salvato: {0} ({1})").format(path, exc), "error")

    @Slot(int)
    def exploreRowToReader(self, row):
        """Una proposta nella Lettura registri, con il tipo proposto."""
        item = self._explore_rows.get(row)
        if not item.get("regtype") or self._explore_result is None:
            return
        kind = {"FLOAT32": "FLOAT32", "FLOAT64": "FLOAT64", "INT32": "INT32", "UINT32": "UINT32",
                "INT64": "INT64", "UINT64": "UINT64", "ASCII": "ASCII"}.get(item["type"], "Raw")
        self.setReaderField("slave", str(self._explore_result["slave"]))
        self.setReaderField("regtype", item["regtype"])
        self.setReaderField("addrStyle", dec.ADDR_STYLE_RAW)
        self.setReaderField("address", str(item["address"]))
        self.setReaderField("count", str(max(1, item["width"])))
        if item["regtype"] not in dec.BIT_TYPES:
            self.setReaderField("kind", kind)
            self.setReaderField("order", item["order"])

    # =================================================================
    # diagnosi della linea (6.5, versione di prova)
    # =================================================================
    # Dai sintomi alle cause (core/diagnosis.py): sulle letture della sessione
    # (scansione, Lettura, Monitor, Esplora) oppure su una prova attiva, che
    # interroga gli slave scelti molte volte di fila e cerca anche gli ID
    # duplicati.
    @Property("QVariantList", notify=diagnosisChanged)
    def diagnosisFindings(self):
        return self._diag_findings

    @Property(QObject, constant=True)
    def diagnosisRows(self):
        return self._diag_rows

    @Property(str, notify=diagnosisChanged)
    def diagnosisSummary(self):
        return self._diag_summary

    @Property(str, notify=diagnosisChanged)
    def diagnosisSource(self):
        return self._diag_source

    @Property(bool, notify=diagnosisChanged)
    def diagnosisHasTest(self):
        return self._diag_test is not None

    @Property(bool, notify=diagnosisChanged)
    def diagnosisRunning(self):
        return self._diag_running

    @Property(str, notify=diagnosisChanged)
    def diagnosisPhase(self):
        return self._diag_phase

    @Property(float, notify=diagnosisChanged)
    def diagnosisProgress(self):
        return self._diag_progress

    @Property("QVariantMap", notify=diagnosisFieldsChanged)
    def diagnosisFields(self):
        return self._diag_fields

    @Property(str, notify=diagnosisFieldsChanged)
    def diagnosisError(self):
        return self._diag_error

    @Slot(str, str)
    def setDiagnosisField(self, key, value):
        if self._diag_fields.get(key) == value:
            return
        self._diag_fields[key] = value
        self._settings.setValue(f"diag/{key}", value)
        self._diag_error = ""
        self.diagnosisFieldsChanged.emit()

    @Slot(str)
    def setDiagnosisSource(self, source):
        if source not in ("sessione", "prova") or source == self._diag_source:
            return
        self._diag_source = source
        self.refreshDiagnosis()

    @Slot()
    def refreshDiagnosis(self):
        """Ricalcola la diagnosi dalla fonte scelta (la pagina la chiama ogni
        2 secondi mentre e' aperta)."""
        if self._diag_source == "prova" and self._diag_test is not None:
            stats, link, duplicates = self._diag_test["stats"], self._diag_test["link"], self._diag_test["duplicates"]
        else:
            if self._diag_source == "prova":
                self._diag_source = "sessione"
            stats = self.engine.all_stats() if hasattr(self.engine, "all_stats") else {}
            stats.pop(ModbusEngine.PROBE_ABSENT_ID, None)
            link, duplicates = self._link, {}
        findings, rows = diag.diagnose(stats, link, duplicates)
        self._diag_findings = [f.as_dict() for f in findings]
        self._diag_summary = diag.summary(findings)
        items = []
        for row in rows:
            times = "—" if row["median"] is None else f"{row['median']:.0f}/{row['p95']:.0f} ms"
            items.append({"slave": row["slave"], "requests": row["requests"],
                          "answered": diag._fmt_pct(row["answered"]), "timeouts": diag._fmt_pct(row["timeouts"]),
                          "crc": diag._fmt_pct(row["crc"]), "exceptions": row["exceptions"], "times": times,
                          "state": row["state"], "verdict": row["verdict"]})
        self._diag_rows.replace(items)
        self.diagnosisChanged.emit()

    @Slot()
    def resetDiagnosisStats(self):
        """Azzera i contatori della sessione: si riparte da una linea "pulita"
        dopo aver sistemato qualcosa."""
        self.engine.reset_stats()
        self.log(tr("Diagnosi: contatori della sessione azzerati"))
        self.refreshDiagnosis()

    @Slot()
    def copyDiagnosis(self):
        """Il referto in testo, da incollare in una mail o in un rapporto."""
        source = tr("ultima prova attiva") if self._diag_source == "prova" and self._diag_test else tr("letture della sessione")
        lines = [tr("{app} {0} - Diagnosi della linea ({1})").format(self.version, source, app=NAME),
                 tr("Connessione: {0}").format(self._endpoint or tr('nessuna')),
                 tr("Indizi dai sintomi, non misure elettriche."), ""]
        for f in self._diag_findings:
            mark = {"error": "[PROBLEMA]", "warning": "[AVVISO]", "info": "[INFO]", "ok": "[OK]"}[f["severity"]]
            lines.append(f"{mark} {f['title']}")
            lines.append(f"  {f['detail']}")
            if f["causes"]:
                lines.append(tr("  Cause probabili: ") + "; ".join(f["causes"]))
            if f["checks"]:
                lines.append(tr("  Da controllare: ") + "; ".join(f["checks"]))
            lines.append("")
        lines.append(tr("Slave  richieste  risposte  illeggibili  silenzi  eccezioni  tempo tipico/p95  esito"))
        for row in self._diag_rows.items:
            lines.append(f"{row['slave']:>5}  {row['requests']:>9}  {row['answered']:>8}  {row['crc']:>11}  "
                         f"{row['timeouts']:>7}  {row['exceptions']:>9}  {row['times']:>16}  {row['verdict']}")
        self.copyText("\n".join(lines))
        self.toast.emit(tr("Referto della diagnosi copiato"), "success")

    def _diag_spec(self):
        f = self._diag_fields
        try:
            slaves = dec.parse_slaves(f["slaves"])
        except ValueError as exc:
            raise ValueError(tr("Slave: {0}").format(exc)) from None
        regtype = f["regtype"] if f["regtype"] in ("Holding Registers", "Input Registers") else "Holding Registers"
        try:
            address = int(str(f["address"]).strip())
            count = int(str(f["count"]).strip())
        except ValueError:
            raise ValueError(tr("Indirizzo e letture: numeri interi richiesti")) from None
        if not 0 <= address <= 65532:
            raise ValueError(tr("Indirizzo: da 0 a 65532 (offset di protocollo)"))
        if not 5 <= count <= 1000:
            raise ValueError(tr("Letture per slave: da 5 a 1000"))
        return {"slaves": slaves, "regtype": regtype, "address": address, "count": count}

    @Slot()
    def toggleLineTest(self):
        if self._diag_running:
            self.stopLineTest()
        else:
            self.startLineTest()

    @Slot()
    def startLineTest(self):
        if self._diag_running:
            return
        if self._state != "connected":
            self.log(tr("Prova della linea non avviata: nessuna connessione"), "warning")
            return
        if self._scanning:
            self.log(tr("Prova della linea non avviata: scansione in corso"), "warning")
            return
        try:
            spec = self._diag_spec()
        except ValueError as exc:
            self._diag_error = str(exc)
            self.diagnosisFieldsChanged.emit()
            self.log(f"Diagnosi: {exc}", "error")
            return
        self._diag_error = ""
        self.diagnosisFieldsChanged.emit()
        self._diag_running = True
        self._diag_generation += 1
        self._diag_progress = 0.0
        self._diag_phase = tr("Prova in corso…")
        self.diagnosisChanged.emit()
        self.log(tr("Diagnosi: prova della linea su slave {0}, {1} letture per slave di {2} da {3} (4 registri)").format(dec.slaves_text(spec['slaves']), spec['count'], TABLE_NAMES[spec['regtype']][0], spec['address']))
        self._thread(self._diag_worker, self._diag_generation, spec, dict(self._link))

    @Slot()
    def stopLineTest(self):
        if not self._diag_running:
            return
        # come per Esplora: le letture fatte fin qui arrivano e si diagnosticano
        self._diag_running = False
        self._diag_phase = tr("Prova fermata: si raccolgono le letture fatte…")
        self.diagnosisChanged.emit()
        self.log(tr("Diagnosi: prova fermata a mano"))

    def _diag_set(self, phase, progress):
        now = time.monotonic()
        if now - self._diag_last_ui < 0.2:
            return
        self._diag_last_ui = now
        self._ui(self._diag_show, phase, progress)

    def _diag_show(self, phase, progress):
        if self._diag_running:
            self._diag_phase, self._diag_progress = phase, progress
            self.diagnosisChanged.emit()

    def _diag_worker(self, generation, spec, link):
        def stop():
            return not self._diag_running or generation != self._diag_generation

        engine = self.engine
        stats, outcomes = {}, {}
        total = len(spec["slaves"]) * spec["count"]
        done = 0
        try:
            for slave in spec["slaves"]:
                st, out = new_slave_stats(), []
                stats[slave], outcomes[slave] = st, out
                for i in range(spec["count"]):
                    if stop():
                        break
                    t0 = time.perf_counter()
                    try:
                        values = engine.read_table_once(spec["regtype"], slave, spec["address"], 4)
                        record_stats(st, True, elapsed_ms=(time.perf_counter() - t0) * 1000)
                        out.append(("ok", [int(v) for v in values]))
                    except ModbusError as exc:
                        elapsed = (time.perf_counter() - t0) * 1000
                        if exc.category == "connection":
                            raise
                        category = exc.category
                        if category == "modbus" and exc.code in (10, 11):
                            category = "timeout"          # dal gateway: dietro nessuno ha risposto
                        record_stats(st, False, category, exc.code, elapsed)
                        out.append(("exception", exc.code) if category == "modbus"
                                   else ("timeout",) if category == "timeout" else ("crc",))
                    done += 1
                    self._diag_set(tr("Slave {0}: lettura {1} di {2}").format(slave, i + 1, spec['count']), done / total)
                    # uno slave che non risponde alle prime 3 non si insiste: costerebbe
                    # un timeout a lettura
                    if i == 2 and all(o[0] == "timeout" for o in out):
                        done += spec["count"] - 3
                        break
                if stop():
                    break
        except ModbusError as exc:
            if not stop():
                self._ui(self._diag_finished, generation, None, None, link, tr("interrotta: {0}").format(exc.message))
                return
        except Exception as exc:
            self._ui(self._diag_finished, generation, None, None, link, tr("errore interno {0}: {1}").format(type(exc).__name__, exc))
            return
        # uno slave appena iniziato quando la prova e' stata fermata non conta
        stats = {s: st for s, st in stats.items() if st["requests"]}
        outcomes = {s: o for s, o in outcomes.items() if s in stats}
        duplicates = {s: reason for s, o in outcomes.items() if (reason := diag.duplicate_signs(o))}
        self._ui(self._diag_finished, generation, stats, duplicates, link, "", stop())

    def _diag_finished(self, generation, stats, duplicates, link, error, stopped=False):
        if generation != self._diag_generation:
            return
        self._diag_running = False
        if stats is None:
            self._diag_phase = tr("Prova {0}").format(error)
            self.diagnosisChanged.emit()
            self.log(tr("Diagnosi: prova {0}").format(error), "error")
            return
        self._diag_test = {"stats": stats, "duplicates": duplicates, "link": link,
                           "when": datetime.now().strftime("%H:%M:%S")}
        self._diag_source = "prova"
        self._diag_progress = 1.0
        self._diag_phase = (tr("Prova {0} {1}: {2} letture").format(tr('fermata alle') if stopped else tr('delle'), self._diag_test['when'], sum(s['requests'] for s in stats.values())))
        self.refreshDiagnosis()
        findings = [f for f in self._diag_findings if f["severity"] in ("error", "warning")]
        level = "error" if any(f["severity"] == "error" for f in findings) else "warning" if findings else "success"
        self.log(tr("Diagnosi: prova {0}, {1}").format(tr('fermata') if stopped else tr('finita'), self._diag_summary.lower() if findings else tr('linea in ordine'))
                 + ("; " + "; ".join(f["title"] for f in findings) if findings else ""), level)

    # =================================================================
    # server simulato
    # =================================================================
    @Property(QObject, constant=True)
    def serverRows(self):
        return self._server_rows_model

    @Property("QVariantMap", notify=serverFieldsChanged)
    def serverFields(self):
        return self._server_fields

    @Property(str, notify=serverFieldsChanged)
    def serverError(self):
        return self._server_error

    @Property("QVariantList", constant=True)
    def serverFormats(self):
        return list(dec.SERVER_FORMATS)

    @Property("QVariantList", constant=True)
    def serverTables(self):
        return list(dec.SERVER_TABLES)

    @Property("QVariantList", constant=True)
    def signalKinds(self):
        return dec.SIGNAL_KINDS

    @Property("QVariantList", notify=serverFieldsChanged)
    def csvColumns(self):
        return self._csv_columns

    @Property(bool, notify=serverChanged)
    def serverTcpRunning(self):
        return bool(self._server_engine and self._server_engine.is_tcp_running())

    @Property(bool, notify=serverChanged)
    def serverRtuRunning(self):
        return bool(self._server_engine and self._server_engine.is_rtu_running())

    @Property(bool, notify=serverChanged)
    def serverSimRunning(self):
        return bool(self._server_engine and self._server_engine.is_simulation_running())

    @Property(int, notify=serverChanged)
    def serverDeviceId(self):
        return self._server_engine.device_id if self._server_engine else 0

    # ------------------------------------------------------------ clone
    @Property(bool, notify=serverChanged)
    def serverCloneLoaded(self):
        return self._server_clone is not None

    @Property(str, notify=serverChanged)
    def serverCloneText(self):
        return self._server_clone["text"] if self._server_clone else ""

    @Property(str, notify=serverChanged)
    def serverCloneName(self):
        return self._server_clone["name"] if self._server_clone else ""

    @Property(bool, notify=serverChanged)
    def serverReplayRunning(self):
        return bool(self._server_engine and self._server_engine.is_replay_running())

    @Property(bool, notify=serverChanged)
    def serverCloneCanReplay(self):
        return bool(self._server_clone and len(self._server_clone["frames"]) > 1)

    def _servers_busy(self, what):
        engine = self._server_engine
        if engine and (engine.is_tcp_running() or engine.is_rtu_running()):
            self.log(tr("Server: fermare TCP e RTU prima di {0}").format(what), "warning")
            return True
        return False

    def _reset_server_rows(self):
        had = len(self._server_rows)
        self._server_rows.clear()
        self._server_index = {}
        self._server_rows_model.clear()
        return had

    @Slot(QUrl)
    def loadServerClone(self, url):
        """Il server simulato diventa il dispositivo clonato (Esplora
        dispositivo › Salva clone): stessi indirizzi e buchi, stessa
        identificazione FC43, valori registrati che si ripetono."""
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        try:
            with open(path, encoding="utf-8") as stream:
                data = clones.validate(json.load(stream))
            layout = clones.layout(data)
            frames = clones.frames(data)
        except (OSError, ValueError) as exc:
            self.log(tr("Server: clone non caricato: {0} ({1})").format(path, exc), "error")
            return
        except Exception as exc:          # un file costruito a mano: mai un'eccezione nella UI
            self.log(tr("Server: clone non caricato: {0} (file non valido: {1}: {2})").format(path, type(exc).__name__, exc), "error")
            return
        if self._servers_busy(tr("carica un clone (lo slave e gli indirizzi cambiano)")):
            return
        if self._server_engine is not None:
            self._server_engine.shutdown()
            self._server_engine = None
        removed = self._reset_server_rows()
        slave = int(data["source"]["slave"])
        try:
            self._server_engine = ModbusServerEngine(device_id=slave, layout=layout,
                                                     identity=data["source"].get("identity"))
        except Exception as exc:
            self.log(tr("Server: clone non caricato: {0} (errore interno {1}: {2})").format(path, type(exc).__name__, exc), "error")
            self._server_engine = None
            self._server_clone = None
            self.serverChanged.emit()
            return
        self._server_device_id = slave
        self._server_fields["slaveId"] = str(slave)
        self._server_clone = {"data": data, "name": Path(path).name, "text": clones.describe(data),
                              "frames": frames}
        self._server_timer.start()
        if len(frames) > 1:
            self._server_engine.start_replay(frames, float(data.get("interval_s") or 1.0))
        self.serverFieldsChanged.emit()
        self._sync_server_running()
        self.log(tr("Server: clone caricato da {0}: {1}").format(path, clones.describe(data))
                 + (tr("; {0} righe del server tolte").format(removed) if removed else "")
                 + tr(". Avvia TCP o RTU per esporlo"), "success")

    @Slot()
    def toggleCloneReplay(self):
        if not self._server_clone or not self._server_engine:
            return
        if self._server_engine.is_replay_running():
            self._server_engine.stop_replay()
        else:
            self._server_engine.start_replay(self._server_clone["frames"],
                                             float(self._server_clone["data"].get("interval_s") or 1.0))
        self._sync_server_running()

    @Slot()
    def unloadServerClone(self):
        """Toglie il clone: si torna al server con 200 indirizzi per tabella."""
        if not self._server_clone:
            return
        if self._servers_busy(tr("togli il clone")):
            return
        name = self._server_clone["name"]
        self._server_engine.shutdown()
        self._server_engine = None
        self._server_clone = None
        self._reset_server_rows()
        self._server()
        self.log(tr("Server: clone {0} tolto, di nuovo il dispositivo simulato con 200 indirizzi per tabella").format(name))

    @Property(str, notify=serverChanged)
    def serverRangeHint(self):
        """Come la Lettura e il Monitor: gli indirizzi del server sono offset di
        protocollo, e accanto si vede lo stesso intervallo in notazione PLC."""
        first = ModbusServerEngine.FIRST_ADDRESS
        if not self._server_engine:
            return (tr("Datastore non ancora creato: 200 indirizzi per tabella, da {0} a {1} (offset di protocollo).").format(first, first + 199))
        table = dec.SERVER_TABLES.get(self._server_fields["newTable"], "holding")
        if self._server_engine.layout is not None:
            blocks = self._server_engine.blocks(table)
            where = ", ".join(f"{s}–{s + n - 1}" if n > 1 else str(s) for s, n in blocks) or tr("nessuno")
            return (tr("Clone, slave {0}  ·  {1}: indirizzi {2} (offset di protocollo)").format(self._server_engine.device_id, self._server_fields['newTable'], where))
        last = first + self._server_engine.table_size(table) - 1
        regtype = SERVER_REGTYPES[table]
        plc = lambda o: dec.format_address(o, regtype, dec.ADDR_STYLE_PLC)  # noqa: E731
        return (tr("Slave ID {0}  ·  {1}: indirizzi {2}–{3} (offset di protocollo, in PLC {4}–{5})").format(self._server_engine.device_id, self._server_fields['newTable'], first, last, plc(first), plc(last)))

    def _server(self):
        """Il motore del server nasce al primo utilizzo: avviarlo all'apertura
        dell'app terrebbe in piedi un server pymodbus che di solito non serve."""
        if self._server_engine is None:
            try:
                typed = int(str(self._server_fields["slaveId"]).strip())
                if 1 <= typed <= 247:
                    self._server_device_id = typed
            except ValueError:
                pass
            self._server_engine = ModbusServerEngine(device_id=self._server_device_id)
            self._server_timer.start()
            first = ModbusServerEngine.FIRST_ADDRESS
            last = first + self._server_engine.table_size("holding") - 1
            self.log(tr("Server: dati del dispositivo simulato pronti (slave {0}, indirizzi da {1} a {2} per tabella, "
                        "offset di protocollo)").format(self._server_device_id, first, last))
            self.serverChanged.emit()
        return self._server_engine

    @Slot(str, str)
    def setServerField(self, key, value):
        if self._server_fields.get(key) == value:
            return
        self._server_fields[key] = value
        self._settings.setValue(f"server/{key}", value)
        self._server_error = ""
        self.serverFieldsChanged.emit()
        if key == "newTable":
            self.serverChanged.emit()   # cambia l'intervallo di indirizzi valido

    def _server_field_number(self, key, label, cast=float, default=0.0):
        text = str(self._server_fields.get(key, "")).strip().replace(",", ".")
        if not text:
            return default
        try:
            return cast(text)
        except ValueError:
            raise ValueError(tr("{0}: '{1}' non è un numero").format(label, text)) from None

    # ----------------------------------------------------------- righe
    @Slot()
    def addServerRow(self):
        f = self._server_fields
        engine = self._server()
        table = dec.SERVER_TABLES.get(f["newTable"], "holding")
        is_register = table in dec.SERVER_REGISTER_TABLES
        fmt = f["newFormat"] if is_register else dec.SERVER_RAW
        order = f["wordOrder"]
        try:
            address = int(str(f["newAddress"]).strip())
        except ValueError:
            self._set_server_error(tr("indirizzo '{0}' non valido").format(f['newAddress']))
            return
        try:
            if is_register:
                registers = dec.encode_server_value(fmt, order, f["newValue"])
            else:
                text = str(f["newValue"]).strip().lower()
                if text not in ("0", "1", "on", "off"):
                    raise ValueError(tr("Coil/DI: valori ammessi 0, 1, ON, OFF"))
                registers = [1 if text in ("1", "on") else 0]
            engine.check_range(table, address, len(registers))
            writers = {"holding": engine.write_holding, "input": engine.write_input,
                       "coil": engine.write_coils, "discrete": engine.write_discrete}
            writers[table](address, [bool(registers[0])] if not is_register else registers)
        except (ValueError, ModbusServerError) as exc:
            self._set_server_error(getattr(exc, "message", str(exc)))
            return
        self._server_error = ""
        self.serverFieldsChanged.emit()

        if any(r["table"] == table and r["address"] == address for r in self._server_rows.values()):
            self.log(tr("Server: {0} {1} è già nell'elenco").format(SERVER_TABLE_TAGS.get(table, table), address), "warning")
            return

        self._server_seq += 1
        key = f"s{self._server_seq}"
        conf = {"table": table, "address": address, "format": fmt, "order": order,
                "count": len(registers)}
        self._server_rows[key] = conf
        self._server_index[key] = self._server_rows_model.count
        shown, full = self._server_row_value(conf)
        self._server_rows_model.append({
            "key": key, "tableLabel": f["newTable"], "address": address,
            "formatLabel": self._server_format_label(conf, is_register),
            "valueText": shown, "valueFull": full, "simText": "", "state": "ok",
        })
        fmt = self._server_log_format(conf)
        self.log(tr("Server: aggiunto {0} {1}{2}, valore {3}").format(SERVER_TABLE_TAGS.get(table, table), span(address, len(registers)), ', ' + fmt if fmt else '', full))

    @staticmethod
    def _server_log_format(conf):
        if conf["table"] not in dec.SERVER_REGISTER_TABLES:
            return ""
        if conf["format"] == dec.SERVER_RAW:
            return "raw 16 bit"
        if conf["format"] == dec.SERVER_ASCII:
            return tr("ASCII {0} registri").format(conf['count'])
        return f"{conf['format']} {conf['order']}"

    @staticmethod
    def _server_format_label(conf, is_register):
        if not is_register:
            return "—"
        if conf["format"] == dec.SERVER_RAW:
            return "Raw 16 bit"
        if conf["format"] == dec.SERVER_ASCII:
            return f"ASCII · {conf['count']} word"
        return f"{conf['format']} · {conf['order']}"

    def _server_row_value(self, conf):
        """(a video, pieno) di una riga del datastore: 229.71 nella tabella, 229.71446183824344
        per il dialogo di scrittura e il log (7.18.1, correzione: a video c'era il pieno)."""
        engine = self._server()
        table = conf["table"]
        if table in dec.SERVER_REGISTER_TABLES:
            reader = engine.read_holding if table == "holding" else engine.read_input
            registers = reader(conf["address"], conf["count"])
            return (dec.decode_server_registers(conf["format"], conf["order"], registers),
                    dec.decode_server_registers(conf["format"], conf["order"], registers, full=True))
        reader = engine.read_coils if table == "coil" else engine.read_discrete
        state = "ON" if int(reader(conf["address"], 1)[0]) else "OFF"
        return state, state

    def _set_server_error(self, text):
        self._server_error = text
        self.serverFieldsChanged.emit()
        self.log(f"Server: {text}", "error")

    def _clear_server_error(self):
        """Un'azione riuscita: l'errore di prima (una riga non aggiunta, un avvio) non vale piu'.
        7.18-beta1: senza, restava nella riga di riepilogo e nel pannello del segnale."""
        if self._server_error:
            self._server_error = ""
            self.serverFieldsChanged.emit()

    @Slot(int)
    def removeServerRow(self, row):
        item = self._server_rows_model.get(row)
        key = item.get("key")
        if not key:
            return
        conf = self._server_rows.pop(key, None)
        if conf and self._server_engine:
            self._server_engine.clear_simulation(conf["address"], conf["table"])
        self._server_rows_model.remove(row)
        self._server_index = {r["key"]: i for i, r in enumerate(self._server_rows_model.items)}
        self._server_error_sig.pop(key, None)
        tag = SERVER_TABLE_TAGS.get(conf["table"], conf["table"]) if conf else item.get("tableLabel", "")
        self.log(tr("Server: tolto dall'elenco {0} {1} (nel datastore resta l'ultimo valore)").format(tag, item.get('address', '')))

    @Slot(int)
    def resetServerRow(self, row):
        """7.18.2: "Togli e azzera". Togliere una riga la toglie solo dall'elenco: il datastore e'
        preallocato (tutti gli indirizzi rispondono) e l'indirizzo resta con l'ultimo valore. Per
        rimetterlo a 0 c'e' questa azione a parte, esplicita."""
        item = self._server_rows_model.get(row)
        conf = self._server_rows.get(item.get("key"))
        if conf is None:
            return
        engine = self._server()
        table = conf["table"]
        count = max(1, int(conf.get("count") or 1))
        try:
            if table in dec.SERVER_REGISTER_TABLES:
                (engine.write_holding if table == "holding" else engine.write_input)(conf["address"], [0] * count)
            else:
                (engine.write_coils if table == "coil" else engine.write_discrete)(conf["address"], [False])
        except ModbusServerError as exc:
            self.log(tr("Server: {0} {1} non azzerato ({2})").format(SERVER_TABLE_TAGS.get(table, table), item.get('address', ''), exc.message), "error")
            return
        self.removeServerRow(row)
        self.log(tr("Server: {0} {1} azzerato nel datastore").format(SERVER_TABLE_TAGS.get(table, table), item.get('address', '')))

    @Property(str, notify=serverChanged)
    def serverStoreText(self):
        """Cosa risponde il server senza righe nell'elenco: tutti gli indirizzi del datastore."""
        if not self._server_engine or self._server_engine.layout is not None:
            return ""
        last = ModbusServerEngine.FIRST_ADDRESS + self._server_engine.table_size("holding") - 1
        return tr("Il server risponde comunque su tutti gli indirizzi da {0} a {1} di ogni tabella, con 0 o con l'ultimo valore scritto.").format(
            ModbusServerEngine.FIRST_ADDRESS, last)

    @Slot()
    def clearServerRows(self):
        if not self._server_rows_model.count:
            return
        for conf in self._server_rows.values():
            if self._server_engine:
                self._server_engine.clear_simulation(conf["address"], conf["table"])
        removed = self._server_rows_model.count
        self._server_rows.clear()
        self._server_index = {}
        self._server_error_sig = {}
        self._server_rows_model.clear()
        self.log(tr("Server: elenco svuotato ({0} righe); nel datastore restano gli ultimi valori").format(removed))

    @Slot(int, str)
    def writeServerRow(self, row, text):
        """Scrittura manuale sul datastore (doppio clic su una riga)."""
        item = self._server_rows_model.get(row)
        conf = self._server_rows.get(item.get("key"))
        if conf is None:
            return
        engine = self._server()
        table = conf["table"]
        try:
            if table in dec.SERVER_REGISTER_TABLES:
                registers = dec.encode_server_value(conf["format"], conf["order"], text)
                engine.check_range(table, conf["address"], len(registers))
                (engine.write_holding if table == "holding" else engine.write_input)(conf["address"], registers)
                conf["count"] = len(registers)
            else:
                lowered = str(text).strip().lower()
                if lowered not in ("0", "1", "on", "off"):
                    raise ValueError(tr("Coil/DI: valori ammessi 0, 1, ON, OFF"))
                value = lowered in ("1", "on")
                (engine.write_coils if table == "coil" else engine.write_discrete)(conf["address"], [value])
        except (ValueError, ModbusServerError) as exc:
            self.writeFinished.emit(False, getattr(exc, "message", str(exc)))
            return
        self._server_poll()
        self.writeFinished.emit(True, tr("Scritto {0}").format(text))

    @Slot(int, result="QVariantMap")
    def serverRowInfo(self, row):
        """Dati che servono al dialogo di scrittura del Server."""
        item = self._server_rows_model.get(row)
        conf = self._server_rows.get(item.get("key"), {})
        return {"label": f"{item.get('tableLabel', '')} @ {item.get('address', '')}",
                "format": conf.get("format", dec.SERVER_RAW),
                "isBit": conf.get("table") in ("coil", "discrete"),
                "value": item.get("valueFull") or item.get("valueText", "")}     # il pieno: confermando non cambia

    # ------------------------------------------------------- TCP / RTU
    @Slot()
    def applyServerSlaveId(self):
        """Il device_id è fissato alla creazione dell'engine: cambiarlo
        significa ricrearlo, quindi il datastore riparte da zero."""
        try:
            new_id = int(str(self._server_fields["slaveId"]).strip())
        except ValueError:
            self._set_server_error(tr("ID slave '{0}' non valido").format(self._server_fields['slaveId']))
            return
        if not 1 <= new_id <= 247:
            self._set_server_error(tr("ID slave {0} non valido (ammessi 1-247)").format(new_id))
            return
        self._settings.setValue("server/deviceId", new_id)
        if self._server_engine is None:
            self._server_device_id = new_id
            self._server()
            return
        if new_id == self._server_engine.device_id:
            return
        if self._server_engine.is_tcp_running() or self._server_engine.is_rtu_running():
            self.log(tr("Server: fermare TCP e RTU prima di cambiare l'ID slave (i dati simulati vengono ricreati)"),
                     "warning")
            return
        had_rows = len(self._server_rows)
        old_id = self._server_engine.device_id
        self._server_engine.shutdown()
        self._server_engine = None
        if self._server_clone:
            self.log(tr("Server: clone {0} tolto (cambio di ID slave)").format(self._server_clone['name']))
            self._server_clone = None
        self._server_device_id = new_id
        self._server_rows.clear()
        self._server_index = {}
        self._server_rows_model.clear()
        self._server()
        message = tr("Server: ID slave cambiato da {0} a {1}, dati simulati ricreati").format(old_id, new_id)
        if had_rows:
            message += tr(", {0} righe rimosse").format(had_rows)
        self.log(message, "warning")

    def _sync_server_running(self):
        """Allinea lo stato noto senza passare dal poll: uno stop voluto non
        deve poi essere segnalato come caduta imprevista."""
        engine = self._server_engine
        self._server_running_sig = (bool(engine and engine.is_tcp_running()),
                                    bool(engine and engine.is_rtu_running()),
                                    bool(engine and engine.is_simulation_running()))
        self._server_replay_sig = bool(engine and engine.is_replay_running())
        self.serverChanged.emit()

    @Slot()
    def toggleServerTcp(self):
        engine = self._server()
        if engine.is_tcp_running():
            engine.stop_tcp()
            self._sync_server_running()
            return
        self.applyServerSlaveId()
        engine = self._server()
        host = str(self._server_fields["tcpHost"]).strip() or "0.0.0.0"
        try:
            port = int(str(self._server_fields["tcpPort"]).strip())
        except ValueError:
            self._set_server_error(tr("porta TCP '{0}' non valida").format(self._server_fields['tcpPort']))
            return
        endpoint = f"{host}:{port}"

        def work():
            try:
                engine.start_tcp(host=host, port=port)
                self._ui(self._server_started, "TCP", endpoint, "")
            except ModbusServerError as exc:
                self._ui(self._server_started, "TCP", endpoint, exc.message)
            except Exception as exc:
                self._ui(self._server_started, "TCP", endpoint, f"{type(exc).__name__}: {exc}")

        self._thread(work)

    @Slot()
    def toggleServerRtu(self):
        engine = self._server()
        if engine.is_rtu_running():
            engine.stop_rtu()
            self._sync_server_running()
            return
        self.applyServerSlaveId()
        engine = self._server()
        f = self._server_fields
        port = str(f["rtuPort"]).strip()
        if not port:
            self._set_server_error(tr("server RTU: porta seriale non indicata"))
            return
        refusal = self._serial_port_refusal(port)
        if refusal:
            self._set_server_error(tr("server RTU non avviato: {0}").format(refusal))
            return
        try:
            baud = int(str(f["rtuBaud"]).strip())
        except ValueError:
            self._set_server_error(tr("server RTU: velocità '{0}' non valida").format(f['rtuBaud']))
            return
        endpoint = f"{port} {baud} {int(f['rtuBytesize'])}{f['rtuParity']}{float(f['rtuStop']):g}"
        if self._server_rtu_starting:
            return
        self._server_rtu_starting = port

        def work():
            try:
                engine.start_rtu(port, baudrate=baud, parity=f["rtuParity"],
                                 stopbits=float(f["rtuStop"]), bytesize=int(f["rtuBytesize"]))
                self._ui(self._server_started, "RTU", endpoint, "")
            except ModbusServerError as exc:
                self._ui(self._server_started, "RTU", endpoint, exc.message)
            except Exception as exc:
                self._ui(self._server_started, "RTU", endpoint, f"{type(exc).__name__}: {exc}")

        self._thread(work)

    def _server_started(self, kind, endpoint, error):
        if kind == "RTU":
            self._server_rtu_starting = ""
        if error:
            self._set_server_error(tr("server {0} non avviato su {1}: {2}").format(kind, endpoint, error))
        else:
            self._clear_server_error()
            self.log(tr("Server {0} in ascolto su {1} (slave {2})").format(kind, endpoint, self._server_engine.device_id),
                     "success")
        self._sync_server_running()

    # ---------------------------------------------------- simulazione
    @Slot(QUrl, result="QVariantList")
    def loadCsvColumns(self, url):
        """Legge l'intestazione del CSV: le colonne si scelgono da un elenco,
        non si digitano a memoria."""
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        try:
            # BUGFIX: lo stesso separatore del replay (CsvReplay). Con il lettore
            # predefinito (virgola) un CSV "ts;v", come quelli che esporta l'app,
            # dava una sola colonna "ts;v" e il replay non partiva.
            delimiter = CsvReplay._sniff_delimiter(path)
            with open(path, newline="", encoding="utf-8-sig") as stream:
                header = next(csv.reader(stream, delimiter=delimiter), [])
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            self.log(tr("Server: CSV non leggibile ({0}: {1})").format(path, exc), "error")
            return []
        columns = [h.strip() for h in header if h and h.strip()]
        if not columns:
            self.log(tr("Server: il CSV {0} non ha una riga di intestazione").format(path), "error")
            return []
        self._csv_columns = columns
        self.setServerField("csvPath", path)
        self.setServerField("csvColumn", columns[-1])
        self.serverFieldsChanged.emit()
        self.log(tr("Server: CSV {0} caricato, {1} colonne ({2})").format(Path(path).name, len(columns), ', '.join(columns)))
        return columns

    def _build_signal(self):
        f = self._server_fields
        kind = f["simKind"]
        low = self._server_field_number("simLow", "Min")
        high = self._server_field_number("simHigh", "Max")
        period = self._server_field_number("simPeriod", tr("Periodo"), default=10.0)
        if kind in ("Random", "Sinusoide", "Rampa", "Triangolo", "Gradino") and low > high:
            raise ValueError(tr("il Min deve essere ≤ del Max"))
        if kind in ("Sinusoide", "Rampa", "Triangolo", "Gradino") and period <= 0:
            raise ValueError(tr("il Periodo deve essere > 0"))
        return make_signal(
            kind, low=low, high=high, period=period,
            phase=self._server_field_number("simPhase", tr("Fase")),
            duty=self._server_field_number("simDuty", "Duty", default=0.5),
            noise=self._server_field_number("simNoise", tr("Rumore")),
            csv_path=str(f["csvPath"]).strip() or None,
            csv_column=str(f["csvColumn"]).strip() or None,
            csv_loop=str(f["csvLoop"]) not in ("false", "0", ""),
        )

    @Slot(int)
    def enableSimulation(self, row):
        item = self._server_rows_model.get(row)
        conf = self._server_rows.get(item.get("key"))
        if conf is None:
            self.log(tr("Server: seleziona la riga da simulare"), "warning")
            return
        if conf["table"] in dec.SERVER_REGISTER_TABLES and conf["format"] == dec.SERVER_ASCII:
            self.log(tr("Server: la simulazione non si applica alle stringhe ASCII"), "warning")
            return
        try:
            signal = self._build_signal()
            interval = self._server_field_number("simInterval", tr("Intervallo"), default=1.0)
        except (ValueError, OSError) as exc:
            self._set_server_error(tr("simulazione non valida: {0}").format(exc))
            return
        engine = self._server()
        engine.set_simulation_interval(interval)
        engine.set_simulation(conf["address"], conf["table"], signal,
                              fmt=conf["format"], word_order=conf["order"], word_count=conf["count"])
        engine.start_simulation()
        self._server_rows_model.update(row, {"simText": f"{signal.label()} · {interval:g} s"})
        self._clear_server_error()
        self._sync_server_running()
        tag = SERVER_TABLE_TAGS.get(conf["table"], conf["table"])
        fmt = self._server_log_format(conf)
        self.log(tr("Server: simulazione {0} su {1} {2}{3}, aggiornata ogni {4:g} s").format(signal.label(), tag, conf['address'], f' ({fmt})' if fmt else '', interval), "success")

    @Slot(int)
    def disableSimulation(self, row):
        item = self._server_rows_model.get(row)
        conf = self._server_rows.get(item.get("key"))
        if conf is None or self._server_engine is None:
            return
        self._server_engine.clear_simulation(conf["address"], conf["table"])
        self._server_rows_model.update(row, {"simText": ""})
        self._sync_server_running()
        self.log(tr("Server: simulazione tolta da {0} {1}").format(SERVER_TABLE_TAGS.get(conf['table'], conf['table']), conf['address']))

    @Slot()
    def stopSimulation(self):
        if self._server_engine:
            self._server_engine.stop_simulation()
            self._sync_server_running()

    # ------------------------------------------------------------ poll
    def _server_poll(self):
        """Rilegge il datastore: riflette sia le scritture nostre sia quelle
        arrivate da un client esterno via TCP o RTU."""
        engine = self._server_engine
        if engine is None:
            return
        for row, item in enumerate(self._server_rows_model.items):
            conf = self._server_rows.get(item["key"])
            if conf is None:
                continue
            try:
                value, full = self._server_row_value(conf)
            except Exception as exc:
                message = (f"Server: impossibile rileggere {SERVER_TABLE_TAGS.get(conf['table'], conf['table'])} "
                           f"{conf['address']} ({type(exc).__name__}: {exc})")
                if self._server_error_sig.get(item["key"]) != message:
                    self._server_error_sig[item["key"]] = message
                    self.log(message, "error")
                self._server_rows_model.update(row, {"state": "error", "errorDetail": message})
                continue
            self._server_error_sig.pop(item["key"], None)
            if full != item.get("valueFull") or value != item["valueText"] or item["state"] != "ok":
                self._server_rows_model.update(row, {"valueText": value, "valueFull": full, "state": "ok",
                                                     "errorDetail": ""})
        for line in engine.pop_log_lines():
            self.log(line)
        running = (engine.is_tcp_running(), engine.is_rtu_running(), engine.is_simulation_running())
        replay = engine.is_replay_running()
        if replay != self._server_replay_sig:
            self._server_replay_sig = replay
            self.serverChanged.emit()
        if running != self._server_running_sig:
            for was, now, name in zip(self._server_running_sig, running, ("TCP", "RTU", "Simulazione")):
                if was and not now and name != "Simulazione":
                    self.log(tr("Server {0} si è fermato inaspettatamente").format(name), "error")
            self._server_running_sig = running
            self.serverChanged.emit()

    # =================================================================
    # mappa di decodifica multi-tipo e profili device
    # =================================================================
    def _decode_signature(self):
        return json.dumps([{k: v for k, v in e.items() if k != "id"}
                           for e in self._decode_map], sort_keys=True)

    def _monitor_signature(self):
        with self._monitor_lock:
            rows = [dict(self._monitor_conf[r["key"]]) for r in self._monitor_rows.items
                    if r["key"] in self._monitor_conf]
        return json.dumps({"rows": rows, "interval": self._monitor_fields["interval"],
                           "pause": self._monitor_fields["pause"],
                           "addrStyle": self._monitor_fields["addrStyle"]}, sort_keys=True)

    @Property(bool, notify=decodeChanged)
    def decodeDirty(self):
        return self._decode_signature() != self._decode_saved

    @Property(bool, notify=monitorChanged)
    def monitorDirty(self):
        return self._monitor_signature() != self._monitor_saved

    @Property("QVariantList", notify=unsavedChanged)
    def unsavedDocuments(self):
        """7.18.2 (BS-02): i documenti con modifiche non salvate, per la domanda alla chiusura:
        l'elenco del Monitor e la mappa di decodifica (le altre impostazioni si ricordano da
        sole). Un elenco o una mappa vuoti non sono lavoro da perdere."""
        docs = []
        if self._monitor_rows.count and self.monitorDirty:
            docs.append({"id": "monitor", "title": tr("Elenco del Monitor"),
                         "detail": plural(self._monitor_rows.count, "riga", "righe")})
        if self._decode_map and self.decodeDirty:
            docs.append({"id": "map", "title": tr("Mappa di decodifica"),
                         "detail": plural(len(self._decode_map), "voce", "voci")})
        return docs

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
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(profile, stream, ensure_ascii=False, indent=2)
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
                entry.update(Backend._profile_extras(raw))
                loaded.append(entry)
            except (KeyError, TypeError, ValueError):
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

    # =================================================================
    # traffico bus
    # =================================================================
    @Property(QObject, constant=True)
    def busFrames(self):
        return self._bus_frames

    @Property(bool, notify=busChanged)
    def busCapturing(self):
        return self._bus.is_capturing()

    @Slot()
    def toggleBusCapture(self):
        if self._bus.is_capturing():
            self._bus.stop()
            self._set_frame_hook(None)
            self._bus_timer.stop()
            self._bus_poll()
            self.busChanged.emit()
            self.log(tr("Cattura del traffico fermata: {0}").format(plural(len(self._bus_frames.items), 'messaggio registrato', 'messaggi registrati')))
            return
        # l'hook avvolge il client già connesso e ogni client creato da una
        # riconnessione; va agganciato prima di far partire la cattura
        self._set_frame_hook(self._bus.wrap_client)
        self._bus.start()
        self._bus_timer.start()
        self.busChanged.emit()
        where = self._endpoint if self._state == "connected" else tr("nessuna connessione aperta")
        self.log(tr("Cattura del traffico avviata ({0})").format(where))
        if self._demo and self._state == "connected":
            self.log(tr("La Demo non produce traffico reale: per vedere i messaggi collegarsi a un dispositivo o al server simulato"), "warning")

    def _set_frame_hook(self, hook):
        """set_frame_hook prende lo stesso lock che serializza le richieste:
        chiamarlo dal thread della UI la congelerebbe per tutto un timeout."""
        engine = self.engine
        self._thread(lambda: engine.set_frame_hook(hook))

    @Slot()
    def clearBus(self):
        self._bus.clear()
        self._bus_frames.clear()

    def _bus_poll(self):
        frames = self._bus.pop_frames()
        if not frames:
            return
        # 7.18.4 (prestazioni): tutti i frame arrivati in un solo inserimento (prima uno per frame)
        self._bus_frames.extend([{
            "time": frame["time"], "src": frame["src"], "dir": frame["dir"],
            "bytes": frame["bytes"], "info": frame["info"], "hex": frame["hex"],
            "tone": "exc" if "EXC" in frame["info"] else frame["dir"].lower(),
        } for frame in frames])
        self._bus_frames.trim_front(BUS_MAX_ROWS)

    @Slot(QUrl)
    def exportBusCsv(self, url):
        path = url.toLocalFile() if isinstance(url, QUrl) else str(url)
        if not path.lower().endswith(".csv"):
            path += ".csv"
        if not self._bus_frames.items:
            self.log(tr("CSV del traffico non salvato: nessun messaggio catturato"), "warning")
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow([tr("Ora"), "Origine", tr("Direzione"), "Byte", tr("Descrizione"), "Frame"])
                for frame in self._bus_frames.items:
                    writer.writerow([frame["time"], frame["src"], frame["dir"],
                                     frame["bytes"], frame["info"], frame["hex"]])
            self.log(tr("CSV del traffico salvato: {0} in {1}").format(plural(len(self._bus_frames.items), 'messaggio', 'messaggi'), path), "success")
        except OSError as exc:
            self.log(tr("CSV del traffico non salvato: {0} ({1})").format(path, exc), "error")

    @Slot(int, result=str)
    def busFrameAsText(self, row):
        frame = self._bus_frames.get(row)
        return "\t".join(str(frame.get(c, "")) for c in ("time", "src", "dir", "bytes", "info", "hex"))

    # =================================================================
    # rilevamento automatico dei parametri RTU
    # =================================================================
    @Property(bool, notify=rtuDetectChanged)
    def rtuDetecting(self):
        return self._rtu_detecting

    @Property(str, notify=rtuDetectChanged)
    def rtuDetectStatus(self):
        return self._rtu_detect_status

    @Property(QObject, constant=True)
    def rtuFound(self):
        return self._rtu_found

    @Slot(result="QVariantList")
    def serialPorts(self):
        """Porte seriali presenti sul PC: evita di dover indovinare il COM.
        È uno slot e non una proprietà: la UI la richiama a ogni apertura del
        menu, perché gli adattatori USB-RS485 si collegano ad app già aperta."""
        try:
            from serial.tools import list_ports
        except ImportError:
            return []
        ports = sorted(list_ports.comports(),
                       key=lambda p: (int(p.device[3:]) if p.device[3:].isdigit() else 0, p.device))
        detail = lambda p: p.description if p.description and p.description != "n/a" else ""
        return [{"port": p.device, "detail": detail(p).replace(f" ({p.device})", "")} for p in ports]

    @Slot(str, str)
    def detectRtu(self, port, slaves_text):
        """Cerca parametri seriali e ID slave facendo rispondere il device.
        Fermare = smettere di iterare: il generatore chiude la porta da solo."""
        if self._rtu_detecting:
            self.stopRtuDetect()
            return
        port = str(port).strip()
        if not port:
            self.log(tr("Ricerca parametri non avviata: porta seriale non indicata"), "warning")
            return
        if self._state != "disconnected":
            self.log(tr("Ricerca parametri non avviata: chiudere prima la connessione"), "warning")
            return
        refusal = self._serial_port_refusal(port)
        if refusal:
            self.log(tr("Ricerca parametri non avviata: {0}").format(refusal), "warning")
            return
        self._rtu_detect_port = port
        slaves = []
        for piece in str(slaves_text).replace(";", ",").split(","):
            piece = piece.strip()
            if piece.isdigit():
                slaves.append(int(piece))
        self._rtu_found.clear()
        self._rtu_detect_applied = False
        self._rtu_detecting = True
        self._rtu_detect_generation += 1
        self._rtu_detect_held = (self._rtu_detect_generation, port)
        self._rtu_detect_status = tr("avvio")
        self._rtu_detect_t0 = time.monotonic()
        self._rtu_fail_detail = ""
        self._rtu_found_ids = []
        self.rtuDetectChanged.emit()
        self.log(tr("Ricerca parametri seriali avviata su {0}").format(port) + (f" (slave {', '.join(str(s) for s in slaves)})" if slaves else ""))
        self._thread(self._rtu_detect_loop, self._rtu_detect_generation, port, slaves)

    @Slot()
    def stopRtuDetect(self):
        if not self._rtu_detecting:
            return
        self._rtu_detecting = False
        self._rtu_detect_generation += 1
        self._rtu_detect_status = ""
        self.rtuDetectChanged.emit()
        self.log(tr("Ricerca parametri interrotta"), "warning")

    def _rtu_detect_loop(self, generation, port, slaves):
        def current():
            return self._rtu_detecting and generation == self._rtu_detect_generation

        found = 0
        last_progress = 0.0
        events = None
        try:
            events = autodetect_rtu_full(port, slaves=slaves or None, confirmations=3)
            for event in events:
                if not current():
                    return
                kind = event.get("kind")
                if kind == "progress":
                    now = time.monotonic()
                    if now - last_progress >= 0.3:
                        last_progress = now
                        self._ui(self._rtu_detect_status_set, event.get("detail", ""))
                    continue
                if kind == "phase":
                    self._ui(self._rtu_detect_phase, event)
                    continue
                if kind == "device":
                    found += 1
                    self._ui(self._rtu_detect_device, event)
                    continue
                if event.get("state") == "found":
                    self._ui(self.log, tr("Ricerca parametri: {0}, slave {1} {2}").format(self._framing(event), event['slave'], event.get('detail', '')), "success")
                elif event.get("state") == "partial":
                    self._ui(self.log, tr("Ricerca parametri: {0}, slave {1}: {2}").format(self._framing(event), event['slave'], event.get('detail', '')), "warning")
        except RtuPortError as exc:
            # 7.18.4: prima finiva come "nessun dispositivo trovato" anche con l'adattatore staccato
            self._ui(self.log, tr("Ricerca parametri interrotta: la porta {0} non risponde più (adattatore "
                                  "scollegato o porta chiusa da un altro programma) [{1}]").format(port, exc), "error")
        except Exception as exc:
            self._ui(self.log, tr("Ricerca parametri: errore interno ({0}: {1})").format(type(exc).__name__, exc), "error")
        finally:
            # il generatore chiude la porta qui: solo dopo l'ascolto e gli altri possono aprirla
            if events is not None:
                try:
                    events.close()
                except Exception:
                    pass
            self._ui(self._rtu_detect_released, generation)
        self._ui(self._rtu_detect_done, generation, found)

    def _rtu_detect_released(self, generation):
        if self._rtu_detect_held[0] == generation:
            self._rtu_detect_held = (None, "")

    @staticmethod
    def _framing(event):
        return f"{event['baudrate']} 8{event['parity']}{int(event['stopbits'])}"

    def _rtu_detect_status_set(self, text):
        self._rtu_detect_status = text
        self.rtuDetectChanged.emit()

    def _rtu_detect_phase(self, event):
        detail = event.get("detail", "")
        phase = event.get("phase")
        eta = format_duration(event.get("eta", 0))
        if phase == "hunt":
            self.log(tr("Ricerca parametri: {0} (durata massima {1})").format(detail, eta))
            self._rtu_detect_status_set(detail)
        elif phase == "deep":
            self.log(tr("Ricerca parametri: {0} (durata massima {1})").format(detail, eta), "warning")
            self._rtu_detect_status_set(tr("ricerca estesa, durata massima {0}").format(eta))
        elif phase == "sweep":
            self.log(tr("Ricerca parametri: {0} (durata massima {1})").format(detail, eta))
            self._rtu_detect_status_set(detail)
        elif phase == "failed":
            self._rtu_fail_detail = detail

    def _rtu_detect_device(self, event):
        self.log(tr("Ricerca parametri: {0}").format(event.get('detail', '')), "success")
        self._rtu_found_ids = getattr(self, "_rtu_found_ids", []) + [event["slave"]]
        self._rtu_last_framing = self._framing(event)
        self._rtu_found.append({"slave": event["slave"], "detail": self._framing(event)})
        # i parametri sono certi già al primo device: il setaccio del bus serve
        # solo a elencare gli altri, non c'è motivo di far aspettare
        if not self._rtu_detect_applied:
            self._rtu_detect_applied = True
            params = {"com": "", "baud": str(event["baudrate"]), "parity": event["parity"],
                      "stopbits": str(int(event["stopbits"])), "bytesize": "8",
                      "slave": str(event["slave"])}
            self.rtuParamsDetected.emit(params)
            self.setReaderField("slave", str(event["slave"]))
            self.toast.emit(tr("Parametri trovati: {0}, slave {1}").format(self._framing(event), event['slave']), "success")

    def _rtu_detect_done(self, generation, found):
        if generation != self._rtu_detect_generation:
            return
        self._rtu_detecting = False
        self._rtu_detect_status = ""
        self.rtuDetectChanged.emit()
        duration = format_duration(time.monotonic() - getattr(self, "_rtu_detect_t0", time.monotonic()))
        if found:
            ids = ", ".join(str(i) for i in getattr(self, "_rtu_found_ids", []))
            self.log(tr("Ricerca parametri conclusa in {0}: {1} a {2} (slave {3})").format(duration, plural(found, 'dispositivo trovato', 'dispositivi trovati'), getattr(self, '_rtu_last_framing', ''), ids), "success")
        else:
            detail = getattr(self, "_rtu_fail_detail", "") or tr("nessun dispositivo ha risposto")
            self.log(tr("Ricerca parametri conclusa in {0}: {1}").format(duration, detail), "error")

    # =================================================================
    # aggiornamenti
    # =================================================================
    @Property(str, notify=updateChanged)
    def updateState(self):
        return self._update_state

    @Property(str, notify=updateChanged)
    def updateVersion(self):
        return self._update.version if self._update else ""

    @Property(bool, notify=updateChanged)
    def updateConfigured(self):
        """L'edizione ha un canale di aggiornamento (voce aggiornamenti di
        edizione.ini)? Senza, niente controlli, barra e pulsanti."""
        return updates.configured(self._updates_repo)

    @Property(str, notify=updateChanged)
    def updateMessage(self):
        return self._update_message if self.updateConfigured else updates.unavailable_message()

    @Property(float, notify=updateChanged)
    def updateProgress(self):
        return self._update_progress

    @Property(bool, notify=updateChanged)
    def updateBanner(self):
        """La barra in alto: solo quando c'e' una versione nuova (o il suo
        download e' fallito), finche' il tecnico non la chiude."""
        if self._update is None or self._update_dismissed:
            return False
        return self._update_state in ("available", "downloading", "installing", "error")

    @Property(bool, notify=updateChanged)
    def updateAuto(self):
        return self.updateConfigured and self._update_auto

    @updateAuto.setter
    def updateAuto(self, value):
        if bool(value) != self._update_auto:
            self._update_auto = bool(value)
            self._settings.setValue("updates/auto", self._update_auto)
            self.updateChanged.emit()

    def _set_update(self, state, message):
        self._update_state = state
        self._update_message = message
        self.updateChanged.emit()

    @Slot()
    def startUpdateCheck(self):
        """All'avvio (da main_qt): controllo silenzioso qualche secondo dopo,
        per non rallentare l'apertura. Senza internet non dice niente."""
        if not self.updateConfigured:
            self._set_update("disabled", updates.unavailable_message())
            return
        QTimer.singleShot(self._update_delay_ms, self, self._clean_update_folder)
        if self._update_auto:
            QTimer.singleShot(self._update_delay_ms, self, lambda: self.checkUpdates(False))

    def _clean_update_folder(self):
        """L'installer dell'ultimo aggiornamento non serve piu' (~24 MB in
        %TEMP%). Se sta ancora finendo e' bloccato: si riprova al prossimo avvio."""
        if self._update_state in ("downloading", "installing"):
            return
        for item in self._update_folder.glob(f"{EXE}-*"):
            try:
                item.unlink()
            except OSError:
                pass

    @Slot(bool)
    def checkUpdates(self, manual=True):
        if self._update_state in ("checking", "downloading", "installing"):
            return
        if not self.updateConfigured:
            self._set_update("disabled", updates.unavailable_message())
            if manual:
                self.log(self._update_message)
            return
        self._update_manual = manual
        self._set_update("checking", tr("Controllo della versione più recente…"))
        if manual:
            self.log(tr("Aggiornamenti: controllo dell'ultima versione pubblicata"))
        repo, api = self._updates_repo, self._updates_api

        def work():
            try:
                self._ui(self._update_checked, updates.check(VERSION, repo, api), "")
            except updates.UpdateError as exc:
                self._ui(self._update_checked, None, exc.message)
            except Exception as exc:
                self._ui(self._update_checked, None, tr("errore interno ({0}: {1})").format(type(exc).__name__, exc))

        self._thread(work)

    def _update_checked(self, update, error):
        if error:
            if self._update is not None:
                # una versione nuova e' gia' stata trovata: l'avviso resta com'e'
                self._set_update("available", tr("È disponibile {app} {0} (installata {1})").format(self._update.version, VERSION, app=NAME))
            else:
                self._set_update("", tr("Controllo non riuscito: {0}").format(error))
            if self._update_manual:
                self.log(tr("Aggiornamenti: controllo non riuscito ({0})").format(error), "warning")
            return
        if update is None:
            self._set_update("latest", tr("{app} {0} è l'ultima versione").format(VERSION, app=NAME))
            if self._update_manual:
                self.log(tr("Aggiornamenti: {app} {0} è l'ultima versione").format(VERSION, app=NAME), "success")
            return
        self._update = update
        self._update_dismissed = False
        self._set_update("available", tr("È disponibile {app} {0} (installata {1})").format(update.version, VERSION, app=NAME))
        self.log(tr("Aggiornamento disponibile: {app} {0} (installata {1})").format(update.version, VERSION, app=NAME),
                 "success")

    @Slot()
    def installUpdate(self):
        update = self._update
        if update is None or self._update_state in ("checking", "downloading", "installing"):
            return
        if not self.updateConfigured:
            self._set_update("disabled", updates.unavailable_message())
            return
        if not updates.can_self_update():
            self._open_url(update.page_url)
            self.log(tr("Aggiornamento: l'app non è stata installata con l'installer (avviata dai sorgenti o fuori da "
                        "Windows), si apre la pagina della versione {0}").format(update.version), "warning")
            return
        size = f", {update.size / 2**20:.0f} MB" if update.size else ""
        self._update_progress = 0.0
        self._set_update("downloading", tr("Download di {app} {0}…").format(update.version, app=NAME))
        self.log(tr("Aggiornamento: download di {app} {0}{1}").format(update.version, size, app=NAME))
        folder = self._update_folder

        def progress(done, total):
            if total:
                self._ui(self._update_progress_set, done / total)

        def work():
            try:
                self._ui(self._update_downloaded, updates.download(update, folder, progress), "")
            except updates.UpdateError as exc:
                self._ui(self._update_downloaded, None, exc.message)
            except Exception as exc:
                self._ui(self._update_downloaded, None, tr("errore interno ({0}: {1})").format(type(exc).__name__, exc))

        self._thread(work)

    def _update_progress_set(self, value):
        self._update_progress = value
        self._update_message = tr("Download di {app} {0}: {1:.0%}").format(self.updateVersion, value, app=NAME)
        self.updateChanged.emit()

    def _update_downloaded(self, path, error):
        version = self.updateVersion
        if error:
            self._set_update("error", tr("Aggiornamento non riuscito: {0}").format(error))
            self.log(tr("Aggiornamento non riuscito: {0}").format(error), "error")
            return
        try:
            updates.launch_installer(path)
        except (OSError, updates.UpdateError) as exc:
            self._set_update("error", tr("Aggiornamento non riuscito: installer non avviato ({0})").format(exc))
            self.log(tr("Aggiornamento non riuscito: installer non avviato ({0})").format(exc), "error")
            return
        self._set_update("installing", tr("Installazione di {app} {0}: l'app si riapre da sola").format(version, app=NAME))
        self.log(tr("Aggiornamento: installer verificato (SHA-256), installazione di {app} {0}; l'app si "
                    "chiude e si riapre da sola").format(version, app=NAME), "success")
        self.exitDecided.emit()
        QTimer.singleShot(800, self, self._quit_app)

    @Slot()
    def dismissUpdate(self):
        self._update_dismissed = True
        self.updateChanged.emit()

    @Slot()
    def openUpdatePage(self):
        if not self.updateConfigured:
            self._set_update("disabled", updates.unavailable_message())
            return
        self._open_url(self._update.page_url if self._update
                       else f"https://github.com/{self._updates_repo}/releases/latest")

    # =================================================================
    def shutdown(self):
        self._sniffer.shutdown()
        self._network.shutdown()
        try:
            self.bacnet.shutdown()
        except Exception:
            pass
        self._reader_running = False
        self._reader_generation += 1
        self._monitor_running = False
        self._monitor_generation += 1
        self._explore_running = False
        self._explore_generation += 1
        self._diag_running = False
        self._diag_generation += 1
        self._scan_stop = True
        self._rtu_detecting = False
        self._rtu_detect_generation += 1
        self._metrics_timer.stop()
        self._bus_timer.stop()
        self._bus.stop()
        self._server_timer.stop()
        if self._server_engine is not None:
            try:
                self._server_engine.shutdown()
            except Exception:
                pass
        try:
            self.engine.disconnect()
        except Exception:
            pass
        self._file_log.close()
