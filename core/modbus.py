import contextvars
import struct
import threading
import time
from collections import deque

from pymodbus.client import ModbusTcpClient
from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusException, ConnectionException, ModbusIOException
from . import network, seriale
from .i18n import N_, tr


class ModbusError(Exception):
    """Errore Modbus generico con categoria, per messaggi di log chiari."""

    def __init__(self, category, message, code=None):
        self.category = category  # "timeout" | "connection" | "crc" | "exception" | "modbus" | "value"
        self.message = message
        self.code = code          # exception code Modbus (1..11) se il device ha risposto con un'eccezione
        super().__init__(message)


# Codici di eccezione Modbus standard (risposta ricevuta correttamente, ma
# lo slave rifiuta la richiesta). Vedi Modbus Application Protocol V1.1b3,
# sezione 7. Diversi da un errore di trasporto/CRC: qui il device ha
# risposto, solo non è d'accordo sulla richiesta.
MODBUS_EXCEPTION_CODES = {
    1: N_("Illegal Function - il device non supporta questa funzione Modbus"),
    2: N_("Illegal Data Address - indirizzo/registro non esistente su questo device"),
    3: N_("Illegal Data Value - valore fuori dal range accettato dal device"),
    4: N_("Slave Device Failure - errore interno del device nell'eseguire la richiesta"),
    5: N_("Acknowledge - richiesta accettata, il device la sta ancora elaborando"),
    6: N_("Slave Device Busy - il dispositivo è occupato, riprova più tardi"),
    7: N_("Negative Acknowledge - il device non può eseguire la funzione richiesta"),
    8: N_("Memory Parity Error - errore di parità nella memoria del device"),
    10: N_("Gateway Path Unavailable - gateway non configurato per questo percorso"),
    11: N_("Gateway Target Device Failed to Respond - il device dietro il gateway non risponde"),
}


MODBUS_EXCEPTION_NAMES = {
    1: "ILLEGAL FUNCTION",
    2: "ILLEGAL DATA ADDRESS",
    3: "ILLEGAL DATA VALUE",
    4: "SLAVE DEVICE FAILURE",
    5: "ACKNOWLEDGE",
    6: "SLAVE DEVICE BUSY",
    7: "NEGATIVE ACKNOWLEDGE",
    8: "MEMORY PARITY ERROR",
    10: "GATEWAY PATH UNAVAILABLE",
    11: "GATEWAY TARGET DEVICE FAILED TO RESPOND",
}


# Cosa significa ogni eccezione, detto in modo che lo capisca anche chi non
# conosce il protocollo. Il nome standard resta accanto, per chi lo cerca.
MODBUS_EXCEPTION_TEXT = {
    1: N_("funzione non supportata dal dispositivo"),
    2: N_("indirizzo non presente nel dispositivo"),
    3: N_("valore non accettato dal dispositivo"),
    4: N_("errore interno del dispositivo"),
    5: N_("richiesta accettata, elaborazione in corso"),
    6: N_("dispositivo occupato"),
    7: N_("richiesta rifiutata dal dispositivo"),
    8: N_("errore di memoria del dispositivo"),
    10: N_("il gateway non raggiunge il dispositivo"),
    11: N_("il dispositivo dietro il gateway non risponde"),
}


def _describe_error_response(rr):
    """
    Costruisce un messaggio leggibile a partire da una risposta Modbus con
    isError()==True. Distingue il caso "ExceptionResponse" (il device ha
    risposto ma ha rifiutato la richiesta, con un exception_code standard)
    dal caso in cui pymodbus restituisce solo un oggetto errore generico.
    """

    exception_code = getattr(rr, "exception_code", None)

    if exception_code is not None:
        text = tr(MODBUS_EXCEPTION_TEXT.get(exception_code, N_("risposta di errore non standard")))
        name = MODBUS_EXCEPTION_NAMES.get(exception_code, "")
        return tr("{0} (eccezione {1:02d}{2})").format(text, exception_code, ' ' + name if name else '')

    return tr("risposta di errore dal dispositivo ({0})").format(rr)


# ------------------------------------------------------------------
# Statistiche per slave (anche della Demo): contatori e tempi di risposta,
# per la diagnosi della linea (core/diagnosis.py).
STATS_TIMES_KEPT = 500          # tempi di risposta tenuti per slave


def new_slave_stats():
    return {"requests": 0, "ok": 0, "errors": 0, "timeouts": 0,
            "crc": 0, "exceptions": 0, "connection": 0, "codes": {}, "times": []}


def record_stats(stats, success, category=None, code=None, elapsed_ms=None):
    """Un esito nelle statistiche di uno slave. "errors" resta la somma di
    tutto cio' che non e' ne' riuscito ne' timeout, come prima della 6.5."""
    stats["requests"] += 1
    if success:
        stats["ok"] += 1
    elif category == "timeout":
        stats["timeouts"] += 1
    else:
        stats["errors"] += 1
        if category == "crc":
            stats["crc"] += 1
        elif category == "modbus":
            stats["exceptions"] += 1
            if code is not None:
                stats["codes"][int(code)] = stats["codes"].get(int(code), 0) + 1
        elif category == "connection":
            stats["connection"] += 1
    # tempo di risposta solo quando il dispositivo ha risposto (dati o eccezione)
    if elapsed_ms is not None and (success or category == "modbus"):
        times = stats["times"]
        times.append(round(elapsed_ms, 1))
        if len(times) > STATS_TIMES_KEPT:
            del times[:len(times) - STATS_TIMES_KEPT]


def copy_stats(stats):
    copy = dict(stats)
    copy["codes"] = dict(stats.get("codes", {}))
    copy["times"] = list(stats.get("times", []))
    return copy


def _synchronized(method):
    """
    BUGFIX (thread-safety): serializza l'accesso al client pymodbus.
    Applicato a tutti i metodi di ModbusEngine che toccano self.client:
    il client sincrono non e' thread-safe e l'app lo usa da piu' thread
    (monitor, scan, main thread). RLock perche' reconnect() chiama a sua
    volta connect_tcp/connect_rtu/disconnect, anch'essi sincronizzati.
    """

    def wrapper(self, *args, **kwargs):
        with self._lock:
            # inizio della richiesta, per il tempo di risposta (_record_result):
            # dopo il lock, cosi' non conta l'attesa degli altri thread
            self._request_clock.t0 = time.perf_counter()
            return method(self, *args, **kwargs)

    wrapper.__name__ = method.__name__
    wrapper.__doc__ = method.__doc__
    return wrapper


class ModbusEngine:

    def __init__(self):

        self.client = None
        self.connected = False

        # BUGFIX (thread-safety): il client pymodbus sincrono NON e'
        # thread-safe, ma viene usato da piu' thread contemporaneamente
        # (monitor thread, scan thread, main thread per read/write manuali).
        # Senza serializzazione, due richieste concorrenti sullo stesso
        # socket/porta seriale producono transazioni interlacciate, risposte
        # attribuite alla richiesta sbagliata ed errori CRC fantasma su RTU.
        # Questo lock serializza OGNI operazione sul client (richieste,
        # connect, disconnect, reconnect).
        self._lock = threading.RLock()

        # Lock dedicato al solo reconnect(): impedisce che due thread (es.
        # monitor e reader, che rilevano entrambi gli errori "connection")
        # avviino due sequenze disconnect/connect intrecciate. Chi non lo
        # ottiene non riprova: attende l'esito dell'altro e lo riusa.
        self._reconnect_lock = threading.Lock()
        self._cancel_retry = threading.Event()

        # Messaggio testuale dell'ultimo errore di connessione, utile alla
        # GUI per loggare il motivo esatto di un connect_tcp/connect_rtu
        # fallito (che altrimenti ritornano solo True/False).
        self.last_error = None

        # Parametri dell'ultima connessione riuscita, usati per il reconnect
        self._last_mode = None      # "tcp" | "rtu"
        self._last_params = {}

        # Statistiche richieste/errori per slave, utili per diagnosticare
        # bus rumorosi o cablaggi ballerini (specialmente su RTU).
        # slave -> {"requests": int, "ok": int, "errors": int, "timeouts": int}
        self.slave_stats = {}
        self._stats_lock = threading.Lock()
        self._request_clock = threading.local()

        # Hook opzionale invocato su ogni nuovo client appena creato (connect
        # e reconnect), usato dal Bus Monitor per avvolgere send()/recv() e
        # catturare i frame grezzi. Firma: hook(client). None = nessun hook.
        self._frame_hook = None

        # 7.18.2 (BS-04): il collegamento e' caduto? Vero dopo un errore di categoria
        # "connection" (socket chiuso o reimpostato, adattatore seriale tolto), falso di nuovo a
        # una risposta qualsiasi (dati, eccezione Modbus, anche illeggibile: qualcosa e'
        # arrivato) o a una connessione riuscita. Un timeout non lo cambia: su TCP il socket puo'
        # essere aperto con uno slave che tace, e non si sa. La GUI lo usa per non mostrare
        # "Connesso" in verde su una connessione persa.
        self.link_lost = False
        self.link_error = ""

    def _note_link(self, success, category=None, message=""):
        if category == "connection":
            self.link_lost, self.link_error = True, message or self.link_error
        elif success or category in ("modbus", "crc"):
            self.link_lost, self.link_error = False, ""

    @_synchronized
    def set_frame_hook(self, hook):
        """Registra (o rimuove, con None) un hook chiamato su ogni nuovo
        client. Se un client e' gia' aperto, viene avvolto subito."""

        self._frame_hook = hook

        if hook is not None and self.client is not None:
            hook(self.client)

    # ==========================================================
    # STATISTICHE PER SLAVE
    # ==========================================================

    def _stats_for(self, slave):

        if slave not in self.slave_stats:
            self.slave_stats[slave] = new_slave_stats()

        return self.slave_stats[slave]

    # ------------------------------------------------------------

    def _record_result(self, slave, success, category=None, code=None):
        # Un lock breve, separato dall'I/O, rende atomico l'intero risultato.
        t0 = getattr(self._request_clock, "t0", None)
        elapsed_ms = (time.perf_counter() - t0) * 1000 if t0 is not None else None
        with self._stats_lock:
            record_stats(self._stats_for(slave), success, category, code, elapsed_ms)
        self._note_link(success, category)

    def _complete_response(self, slave, values, count, unit):
        """BUGFIX (risposte corte accettate): un dispositivo o un gateway fuori
        standard puo' rispondere a una richiesta di 3 registri con 1 solo, e
        pymodbus la accetta. Prima la lettura risultava riuscita: la
        scansione e l'esplorazione perdevano in silenzio gli indirizzi
        mancanti, il Monitor decodificava valori sfasati. E' una risposta non
        valida, come una illeggibile. (I bit arrivano a gruppi di 8: una
        risposta a 3 bit ne porta 8, quindi si guarda solo se ne mancano.)"""
        values = list(values or [])
        if len(values) < count:
            self._record_result(slave, False, category="crc")
            raise ModbusError("crc", tr("risposta incompleta: {0} {1} invece di {2} (dispositivo o gateway fuori standard)").format(len(values), unit, count))
        self._record_result(slave, True)
        return values[:count]

    # ------------------------------------------------------------

    def all_stats(self):
        """{slave: statistiche} di tutta la sessione, per la diagnosi della linea."""
        with self._stats_lock:
            return {slave: copy_stats(stats) for slave, stats in self.slave_stats.items()}

    def get_slave_stats(self, slave):
        """Snapshot coerente, senza attendere il lock delle richieste di rete.

        La sola copia non basta: potrebbe cadere fra l'incremento di requests
        e quello di ok/errors/timeouts. Il lock dedicato protegge entrambi.
        """

        with self._stats_lock:
            stats = self.slave_stats.get(slave)
            return copy_stats(stats) if stats is not None else None

    # ------------------------------------------------------------

    def reset_stats(self):
        with self._stats_lock:
            self.slave_stats = {}

    def forget_stats(self, slave):
        """Toglie dai contatori una domanda di servizio (la prova all'ID
        riservato della scansione), che non riguarda nessuno slave vero."""
        with self._stats_lock:
            self.slave_stats.pop(slave, None)

    def _validate_request(self, slave, address, count, limit):
        """Reject invalid PDUs before touching the transport or its counters."""
        maximum = 247 if self._last_mode == "rtu" else 255
        minimum = 1 if self._last_mode == "rtu" else 0
        if type(slave) is not int or not minimum <= slave <= maximum:
            raise ModbusError("value", tr("ID slave {0} non valido (ammessi {1}-{2})").format(slave, minimum, maximum))
        if type(address) is not int or not 0 <= address <= 65535:
            raise ModbusError("value", tr("indirizzo {0} non valido (ammessi 0-65535)").format(address))
        if type(count) is not int or not 1 <= count <= limit:
            raise ModbusError("value", tr("quantità {0} non valida (ammessa 1-{1})").format(count, limit))
        if address + count > 65536:
            raise ModbusError("value", tr("gli indirizzi da {0} a {1} superano l'ultimo possibile (65535)").format(address, address + count - 1))

    @staticmethod
    def _validate_register_values(values):
        if any(type(v) is not int or not 0 <= v <= 65535 for v in values):
            raise ModbusError("value", tr("valore del registro fuori dai limiti (0-65535)"))

    @staticmethod
    def _validate_coil_values(values):
        if any(type(v) not in (bool, int) or v not in (0, 1) for v in values):
            raise ModbusError("value", tr("una coil accetta solo 0 o 1"))

    # ==========================================================
    # TCP
    # ==========================================================

    @_synchronized
    def connect_tcp(self, ip, port=502, timeout=1):

        self.last_error = None

        try:

            # Chiude sempre il client precedente prima di aprirne uno nuovo:
            # altrimenti, dopo un tentativo fallito/interrotto, il socket
            # vecchio puo' restare aperto e far fallire subito il tentativo
            # successivo (es. "Address already in use" o simili).
            if self.client is not None:
                try:
                    self.client.close()
                except Exception:
                    pass

            self.client = ModbusTcpClient(
                host=ip,
                port=port,
                timeout=timeout
            )

            if self._frame_hook is not None:
                self._frame_hook(self.client)

            self.connected = self.client.connect()

            if self.connected:

                self._note_link(True)
                self._last_mode = "tcp"

                self._last_params = {
                    "ip": ip,
                    "port": port,
                    "timeout": timeout
                }

            else:
                self.last_error = (
                    tr("{0}:{1} non risponde entro {2:g} s (dispositivo spento, IP o porta errati, rete o firewall)").format(ip, port, timeout)
                )

            return self.connected

        except Exception as exc:

            if self.client is not None:
                try:
                    self.client.close()
                except Exception:
                    pass

            self.connected = False
            self.last_error = tr("{0}:{1}: errore {2}: {3}").format(ip, port, type(exc).__name__, exc)
            return False

    # ==========================================================
    # RTU
    # ==========================================================

    @_synchronized
    def connect_rtu(
        self,
        port,
        baudrate=9600,
        parity="N",
        stopbits=1,
        bytesize=8,
        timeout=1
    ):

        self.last_error = None

        problem = seriale.access_problem(port)      # Linux: manca il gruppo dialout
        if problem:
            self.connected = False
            self.last_error = problem
            return False

        try:

            # Stesso motivo del connect_tcp: se la porta seriale del
            # tentativo precedente non viene chiusa, il nuovo open()
            # sulla stessa COM port fallisce immediatamente.
            if self.client is not None:
                try:
                    self.client.close()
                except Exception:
                    pass

            self.client = ModbusSerialClient(
                port=port,
                baudrate=baudrate,
                parity=parity,
                stopbits=stopbits,
                bytesize=bytesize,
                timeout=timeout
            )

            if self._frame_hook is not None:
                self._frame_hook(self.client)

            self.connected = self.client.connect()

            if self.connected:

                self._note_link(True)
                self._last_mode = "rtu"

                self._last_params = {
                    "port": port,
                    "baudrate": baudrate,
                    "parity": parity,
                    "stopbits": stopbits,
                    "bytesize": bytesize,
                    "timeout": timeout
                }

            else:
                self.last_error = (
                    tr("impossibile aprire {0} (porta inesistente o già usata da un altro programma)").format(port)
                )

            return self.connected

        except Exception as exc:

            if self.client is not None:
                try:
                    self.client.close()
                except Exception:
                    pass

            self.connected = False
            if seriale.is_linux() and seriale.is_permission_error(exc):
                self.last_error = seriale.permission_message(port)
            else:
                self.last_error = tr("{0}: errore {1}: {2}").format(port, type(exc).__name__, exc)
            return False

    # ==========================================================

    @_synchronized
    def disconnect(self):

        if self.client:

            try:
                self.client.close()
            except Exception:
                pass

        # BUGFIX: prima questa riga stava DENTRO l'if. Se il client era None
        # (es. connect fallito a meta', o disconnect chiamato due volte),
        # self.connected poteva restare True pur senza alcun client aperto:
        # ogni successiva read_*/write_* superava il check "se non connesso"
        # e finiva su AttributeError invece che su un ModbusError pulito.
        self.connected = False

    # ==========================================================
    # RECONNECT
    # ==========================================================

    def reconnect(self, retries=3, backoff=1.0, *, current=None):
        """
        Tenta di riconnettersi usando gli ultimi parametri validi.
        backoff: secondi di attesa, raddoppia ad ogni tentativo fallito.
        Ritorna True se riconnesso, False altrimenti.

        Nota thread-safety: NON e' decorato con @_synchronized di proposito.
        connect_tcp/connect_rtu/disconnect (chiamati qui dentro) sono gia'
        sincronizzati singolarmente; tenere il lock anche durante gli sleep
        di backoff (fino a diversi secondi) bloccherebbe inutilmente gli
        altri thread, incluso il main thread della GUI su un eventuale
        Disconnect manuale.
        """

        cancel = self._cancel_retry
        if self._last_mode is None or cancel.is_set() or (current and not current()):
            return False

        # BUGFIX (reconnect concorrenti): se un altro thread sta gia'
        # riconnettendo, non ne avviamo un secondo (produrrebbe connect e
        # disconnect intrecciati sullo stesso client). Aspettiamo che finisca
        # e restituiamo lo stato risultante.
        if not self._reconnect_lock.acquire(blocking=False):
            with self._reconnect_lock:
                return not cancel.is_set() and self.connected

        try:
            return self._reconnect_locked(retries, backoff, cancel, current)
        finally:
            self._reconnect_lock.release()

    def user_disconnect(self):
        """Disconnetti del tecnico (7.18.4): ferma anche una riconnessione automatica in corso,
        che prima fra un tentativo e l'altro riapriva il socket dopo "Disconnetti"."""
        self._cancel_retry.set()
        with self._lock:
            self.disconnect()
            self._cancel_retry = threading.Event()

    def _reconnect_locked(self, retries, backoff, cancel, current):
        for attempt in range(retries):
            # Controllo e tentativo devono appartenere alla stessa sessione.
            # Il lock non viene mai trattenuto durante l'attesa.
            with self._lock:
                if cancel.is_set() or (current and not current()):
                    return False
                if attempt == 0:
                    self.disconnect()
                params = self._last_params
                if self._last_mode == "tcp":
                    ok = self.connect_tcp(params["ip"], params["port"], params["timeout"])
                else:
                    ok = self.connect_rtu(params["port"], params["baudrate"], params["parity"],
                                          params["stopbits"], params["bytesize"], params["timeout"])
                if ok:
                    return not cancel.is_set()
            if attempt + 1 < retries and cancel.wait(backoff):
                return False
            backoff *= 2

        return False

    # ==========================================================
    # ERROR CLASSIFICATION HELPER
    # ==========================================================

    # Frammenti che, nel messaggio di un'eccezione pymodbus, identificano una
    # mancata risposta entro il timeout (e non un frame corrotto).
    _TIMEOUT_HINTS = (
        "timeout",
        "timed out",
        "no response",
        "no reply",
        "incomplete message",
    )

    def _connection_error(self, exc):
        """BUGFIX (log incomprensibile): il messaggio riportava a meta' frase il
        testo inglese di pymodbus ("Connection unexpectedly closed 0.000
        seconds into read of unbounded read bytes..."). Il tecnico deve
        leggere cosa e' successo, in italiano; il dettaglio del socket non gli
        serve a niente."""

        text = str(exc).lower()
        serial = self._last_mode == "rtu"

        # Chiusura normale (FIN) o brusca (RST): Windows chiude spesso con un
        # reset, e il testo dell'errore e' tradotto nella lingua del sistema,
        # quindi il reset si riconosce dal tipo, non dalle parole.
        if "unexpectedly closed" in text or isinstance(
                exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            reason = tr("il dispositivo ha chiuso la connessione")
        elif "failed to connect" in text or "cannot connect" in text:
            reason = (tr("la porta seriale non si riapre: adattatore scollegato o porta usata da un altro programma")
                      if serial else tr("il dispositivo non accetta la connessione: spento, cavo o rete"))
        elif serial:
            reason = tr("la porta seriale non risponde più, adattatore scollegato?")
        else:
            reason = tr("interrotta dalla rete o dal dispositivo")

        self.link_error = f"connessione persa ({reason})"
        return ModbusError("connection", f"connessione persa ({reason})")

    def _classify_exception(self, exc):

        message = str(exc).lower()

        if isinstance(exc, ConnectionException):
            return self._connection_error(exc)

        # BUGFIX (categoria "timeout" mai prodotta): in pymodbus 3.x un timeout
        # NON e' un'eccezione a se' — il TransactionManager lo riporta come
        # ModbusIOException ("No response received..."). Siccome il check
        # isinstance(exc, ModbusIOException) veniva PRIMA di quello testuale,
        # ogni timeout finiva in categoria "crc": la statistica "timeouts"
        # restava a zero per sempre, e a un device semplicemente assente la GUI
        # rispondeva "verifica baud rate, parity... errore di CRC", messaggio
        # completamente fuorviante. Il riconoscimento del timeout va quindi
        # fatto per primo, sul testo, indipendentemente dalla classe.
        if any(hint in message for hint in self._TIMEOUT_HINTS):
            timeout = (self._last_params or {}).get("timeout")
            # pymodbus ripete la domanda `retries` volte prima di arrendersi:
            # l'attesa vera e' tentativi x timeout, e il log deve dirlo
            retries = getattr(getattr(self.client, "transaction", None), "retries", 0) or 0
            if timeout and retries:
                return ModbusError("timeout", tr("il dispositivo non ha risposto ({0} tentativi da {1:g} s)").format(retries + 1, timeout))
            within = f" entro {timeout:g} s" if timeout else ""
            return ModbusError("timeout", tr("il dispositivo non ha risposto{0}").format(within))

        if isinstance(exc, ModbusIOException):
            # Risposta ricevuta ma non decodificabile: frame corrotto,
            # CRC/checksum non valido su RTU, byte mancanti. Il device puo'
            # essere presente ma il collegamento e' rumoroso, o il baud
            # rate/parity non corrispondono.
            return ModbusError("crc", tr("risposta illeggibile: disturbi sulla linea o parametri seriali diversi dal dispositivo (CRC)"))

        if isinstance(exc, ModbusException):
            return ModbusError("modbus", tr("errore di protocollo ({0})").format(exc))

        # socket interrotto, adattatore USB-RS485 scollegato (SerialException
        # e' un OSError): stessa frase di una connessione caduta
        if isinstance(exc, OSError):
            return self._connection_error(exc)

        return ModbusError("connection", tr("errore di comunicazione ({0}: {1})").format(type(exc).__name__, exc))

    # ==========================================================

    # Eccezioni generate dal GATEWAY, non dal device interrogato: significano
    # che il device dietro il gateway NON ha risposto. Contarle come "presente"
    # produce un falso positivo per ogni slave assente quando si scansiona
    # attraverso un convertitore TCP->RTU in modalita' gateway.
    GATEWAY_EXCEPTION_CODES = frozenset({10, 11})

    # ID riservato (248-255): nessuno slave puo' averlo. Via TCP la risposta a
    # questo ID e' il modo in cui il gateway dice "qui non c'e' nessuno"; la
    # scansione (frontend/backend.py) la confronta con quella degli altri ID.
    PROBE_ABSENT_ID = 250

    def scan_slave(self, slave):
        return self.probe_slave(slave)["present"]

    @_synchronized
    def probe_slave(self, slave):
        """Una lettura di prova (FC03, holding register 0) per sapere se l'ID
        c'e' e COME ha risposto. Ritorna un dict:
          present  True se qualcuno ha risposto per quell'ID
          kind     "data" (ha mandato dati), "exception" (ha risposto con
                   un'eccezione: e' vivo ma rifiuta la domanda), "gateway"
                   (eccezione 10/11 del gateway: assente), "none" (nessuna
                   risposta), "other" (risposta non sua o errore di protocollo)
          code     codice dell'eccezione, value il valore del registro 0
        """
        result = {"present": False, "kind": "none", "code": None, "value": None}

        if not self.connected:
            return result

        # BUGFIX (scansione 4 volte piu' lenta del dichiarato): pymodbus ripete
        # ogni richiesta senza risposta 3 volte, quindi un ID assente costava 4
        # timeout invece di uno ("attesa massima 1 s" nel log, 4 s in realta':
        # 247 ID vuoti = 16 minuti invece di 4). Per sapere se un ID c'e' basta
        # una domanda; letture e scritture normali tengono i tentativi.
        transaction = getattr(self.client, "transaction", None)
        saved_retries = getattr(transaction, "retries", None)
        if saved_retries is not None:
            transaction.retries = 0

        try:

            rr = self.client.read_holding_registers(
                address=0,
                count=1,
                device_id=slave
            )

            # BUGFIX (falsi positivi, risposte in ritardo su RTU): se la
            # risposta porta un dev_id diverso da quello richiesto e' il frame
            # tardivo di uno slave precedente rimasto nel buffer seriale, non
            # una risposta di QUESTO slave. Le pymodbus recenti scartano da
            # sole i frame con id sbagliato, le vecchie no: il controllo
            # esplicito copre entrambe.
            response_id = getattr(rr, "dev_id", None)
            if response_id is not None and response_id != slave:
                self._record_result(slave, False, category="modbus")
                result["kind"] = "other"
                return result

            # BUGFIX (falsi negativi): un device che risponde con una
            # Modbus exception (es. "Illegal Data Address" perche' il
            # registro 0 non esiste su quel device) HA risposto: e' presente
            # sul bus, semplicemente non gradisce la richiesta di prova.
            # Prima veniva riportato come assente. Solo l'assenza totale di
            # risposta valida (timeout/errore di trasporto, gestiti nel
            # ramo except) indica che lo slave non c'e'.
            if not rr.isError():
                self._record_result(slave, True)
                registers = getattr(rr, "registers", None) or [None]
                result.update(present=True, kind="data", value=registers[0])
                return result

            exception_code = getattr(rr, "exception_code", None)

            if exception_code in self.GATEWAY_EXCEPTION_CODES:
                # BUGFIX (falsi positivi via gateway): i codici 10 e 11 li
                # genera il gateway per dire "il target non risponde". Il
                # device quindi NON c'e': categoria "timeout", perche' di
                # fatto e' un mancato riscontro del target, non un errore
                # di protocollo del device.
                self._record_result(slave, False, category="timeout")
                result.update(kind="gateway", code=exception_code)
                return result

            if exception_code is not None:
                # eccezione emessa dal device stesso = device vivo. Ma molti
                # gateway rispondono per gli assenti con un'eccezione diversa
                # da 10/11 (spesso 04): lo riconosce la scansione confrontando
                # con la risposta all'ID riservato PROBE_ABSENT_ID.
                self._record_result(slave, True)
                result.update(present=True, kind="exception", code=exception_code)
                return result

            self._record_result(slave, False, category="modbus")
            result["kind"] = "other"
            return result

        except Exception as exc:

            category = self._classify_exception(exc).category
            self._record_result(slave, False, category=category)
            result["kind"] = "none" if category == "timeout" else "other"
            return result

        finally:

            if saved_retries is not None:
                transaction.retries = saved_retries

    def read_table(self, regtype, slave, address, count):
        """Lettura di una delle quattro tabelle per nome."""
        reader = {"Holding Registers": self.read_holding, "Input Registers": self.read_input,
                  "Coils": self.read_coils, "Discrete Inputs": self.read_discrete_inputs}[regtype]
        return reader(slave, address, count)

    @_synchronized
    def read_table_once(self, regtype, slave, address, count):
        """Come read_table ma con una sola domanda: pymodbus ne farebbe 4 prima
        di arrendersi. Per il Monitor, che rilegge comunque a ogni ciclo: uno
        slave spento costa un timeout per ciclo invece di quattro."""
        transaction = getattr(self.client, "transaction", None)
        saved_retries = getattr(transaction, "retries", None)
        if saved_retries is not None:
            transaction.retries = 0
        try:
            return self.read_table(regtype, slave, address, count)
        finally:
            if saved_retries is not None:
                transaction.retries = saved_retries

    # ==========================================================
    # HOLDING REGISTERS
    # ==========================================================

    @_synchronized
    def read_holding(self, slave, address, count):
        self._validate_request(slave, address, count, 125)

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        try:

            rr = self.client.read_holding_registers(
                address=address,
                count=count,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            return self._complete_response(slave, rr.registers, count, "registri")

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # DEVICE IDENTIFICATION (FC43 / MEI 0x0E)
    # ==========================================================
    #
    # La FC43 "Read Device Identification" restituisce metadati testuali del
    # device (vendor, codice prodotto, revisione firmware, nome, ...). Non tutti
    # i device la implementano, e i campi oltre i primi tre sono opzionali:
    # per questo distinguiamo "basic" (obbligatori) da "regular" (best-effort).

    DEVICE_ID_OBJECTS = {
        0: "Vendor",
        1: N_("Codice prodotto"),
        2: N_("Revisione firmware"),
        3: N_("URL vendor"),
        4: N_("Nome prodotto"),
        5: N_("Modello"),
        6: N_("Applicazione"),
    }

    @_synchronized
    def read_device_identification(self, slave):
        """FC43/MEI: legge l'identificazione del device. Ritorna un dict
        {etichetta: valore}. Solleva ModbusError se non connesso, se il device
        rifiuta la FC43, o se la libreria non la espone."""

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        if not hasattr(self.client, "read_device_information"):
            raise ModbusError("modbus", tr("identificazione (FC43) non disponibile con la versione di pymodbus installata"))

        # basic (object id 0-2, obbligatori)
        try:
            basic = self.client.read_device_information(read_code=1, device_id=slave)
        except Exception as exc:
            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)
            raise error

        if basic.isError():
            self._record_result(slave, False, category="modbus", code=getattr(basic, "exception_code", None))
            raise ModbusError("modbus", _describe_error_response(basic),
                                  code=getattr(basic, "exception_code", None))

        info = self._extract_device_info(basic)

        # regular (object id 3-6, opzionali): best-effort, l'errore si ignora
        try:
            regular = self.client.read_device_information(read_code=2, device_id=slave)
            if not regular.isError():
                info.update(self._extract_device_info(regular))
        except Exception:
            pass

        self._record_result(slave, True)

        return info

    @classmethod
    def _extract_device_info(cls, response):
        """Estrae {etichetta: valore} da una risposta FC43, decodificando i byte
        in stringa e mappando gli object id noti a un'etichetta leggibile."""

        raw = getattr(response, "information", {}) or {}
        out = {}

        for object_id, value in raw.items():

            if isinstance(value, (bytes, bytearray)):
                text = bytes(value).decode("latin-1", errors="replace").strip()
            elif isinstance(value, (list, tuple)):
                text = "".join(
                    v.decode("latin-1", errors="replace") if isinstance(v, (bytes, bytearray)) else str(v)
                    for v in value
                ).strip()
            else:
                text = str(value).strip()

            label = cls.DEVICE_ID_OBJECTS.get(object_id, f"Oggetto {object_id}")
            out[label] = text

        return out

    # ==========================================================
    # INPUT REGISTERS
    # ==========================================================

    @_synchronized
    def read_input(self, slave, address, count):
        self._validate_request(slave, address, count, 125)

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        try:

            rr = self.client.read_input_registers(
                address=address,
                count=count,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            return self._complete_response(slave, rr.registers, count, "registri")

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # WRITE SINGLE REGISTER
    # ==========================================================

    @_synchronized
    def write_register(self, slave, address, value):
        self._validate_request(slave, address, 1, 1)
        self._validate_register_values([value])

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        try:

            rr = self.client.write_register(
                address=address,
                value=value,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            self._record_result(slave, True)

            return True

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # WRITE SINGLE COIL
    # ==========================================================

    @_synchronized
    def write_coil(self, slave, address, value):
        self._validate_request(slave, address, 1, 1)
        self._validate_coil_values([value])

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        try:

            rr = self.client.write_coil(
                address=address,
                value=value,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            self._record_result(slave, True)

            return True

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # WRITE MULTIPLE REGISTERS (FC16)
    # ==========================================================

    @_synchronized
    def write_registers(self, slave, address, values):
        """Scrive più registri consecutivi in un'unica transazione (FC16).
        Serve per i valori tipizzati a 32/64 bit e le stringhe ASCII, che
        occupano 2 o più registri e vanno scritti atomicamente."""

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        values = list(values)
        self._validate_request(slave, address, len(values), 123)
        self._validate_register_values(values)

        try:

            rr = self.client.write_registers(
                address=address,
                values=values,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            self._record_result(slave, True)

            return True

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # WRITE MULTIPLE COILS (FC15)
    # ==========================================================

    @_synchronized
    def write_coils(self, slave, address, values):
        """Scrive più coil consecutive in un'unica transazione (FC15)."""

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        values = list(values)
        self._validate_request(slave, address, len(values), 1968)
        self._validate_coil_values(values)
        values = [bool(v) for v in values]

        try:

            rr = self.client.write_coils(
                address=address,
                values=values,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            self._record_result(slave, True)

            return True

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # READ COILS
    # ==========================================================

    @_synchronized
    def read_coils(self, slave, address, count):
        self._validate_request(slave, address, count, 2000)

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        try:

            rr = self.client.read_coils(
                address=address,
                count=count,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            return self._complete_response(slave, rr.bits, count, "bit")

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # READ DISCRETE INPUTS
    # ==========================================================

    @_synchronized
    def read_discrete_inputs(self, slave, address, count):
        self._validate_request(slave, address, count, 2000)

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        try:

            rr = self.client.read_discrete_inputs(
                address=address,
                count=count,
                device_id=slave
            )

            if rr.isError():
                self._record_result(slave, False, category="modbus", code=getattr(rr, "exception_code", None))
                raise ModbusError("modbus", _describe_error_response(rr),
                                  code=getattr(rr, "exception_code", None))

            return self._complete_response(slave, rr.bits, count, "bit")

        except ModbusError:

            raise

        except Exception as exc:

            error = self._classify_exception(exc)
            self._record_result(slave, False, category=error.category)

            raise error

    # ==========================================================
    # SCAN DEI REGISTRI (mappatura + dump)
    # ==========================================================
    #
    # Lo scan degli slave (scan_slave) risponde a "chi c'e' sul bus?".
    # Questo risponde a "cosa c'e' DENTRO un device?", che e' la domanda che
    # ci si fa quando il manuale non c'e', e' sbagliato, o descrive una
    # famiglia di prodotti invece del modello che hai davanti.
    #
    # STRATEGIA. Provare un indirizzo alla volta e' impraticabile: 65536
    # indirizzi x ~20 ms = 22 minuti PER TABELLA. Quindi si legge a BLOCCHI:
    #
    #   - il blocco risponde  -> tutti i suoi indirizzi sono leggibili, e in
    #     piu' abbiamo gia' i valori (il "dump" viene gratis insieme alla
    #     mappatura: e' lo stesso identico traffico sul bus).
    #
    #   - il blocco viene rifiutato -> da qualche parte dentro c'e' un buco,
    #     ma non sappiamo dove. SOLO ALLORA si ricade alla lettura singola
    #     dentro quel blocco, per trovare il confine esatto.
    #
    # Il costo cosi' e' proporzionale ai buchi, non al range: su un device
    # con una mappa compatta lo scan di 1000 indirizzi costa 10 richieste.
    #
    # PERCHE' NON E' @_synchronized. Gli altri metodi tengono il lock per una
    # singola transazione. Uno scan dura minuti: tenere il lock per tutta la
    # durata bloccherebbe monitor e reader fino alla fine. Prendiamo invece il
    # lock una richiesta alla volta, chiamando i read_* gia' sincronizzati:
    # lo scan si INTERLACCIA con gli altri thread invece di congelarli.
    #
    # E' un GENERATORE: produce un risultato per indirizzo, appena lo sa. La
    # GUI puo' riempire la tabella mentre lo scan procede, e per fermarlo
    # basta smettere di iterare (break) — nessun flag di stop da gestire.

    # Dimensione di default del blocco di lettura. Per i registri il limite di
    # protocollo e' 125 (MAX_REGISTERS_PER_READ), ma molti device accettano di
    # meno: 100 e' il compromesso che quasi tutti digeriscono. Per i bit il
    # limite e' 2000, ma un blocco enorme rende la ricerca del buco piu' cara,
    # quindi restiamo su 512.
    SCAN_BLOCK_REGISTERS = 100
    SCAN_BLOCK_BITS = 512

    # Errori di trasporto consecutivi dopo i quali lo scan si arrende. Se il
    # device ha smesso di rispondere (staccato, andato in blocco, bus caduto),
    # insistere per altri 60000 indirizzi e' solo tempo perso: molto meglio
    # dirlo subito a chi guarda.
    SCAN_MAX_CONSECUTIVE_FAILURES = 5
    # BUGFIX (slave occupato o gateway dati per indirizzi assenti): 05/06
    # (dispositivo occupato) e 0A/0B (dal gateway: dietro non risponde
    # nessuno) non dicono niente dell'indirizzo. Si trattano come un
    # silenzio ("error"), non come un rifiuto ("absent").
    SCAN_INCONCLUSIVE_CODES = (5, 6, 10, 11)

    # Le 4 tabelle Modbus, con: metodo di lettura, se contiene bit, e il
    # blocco di default. "reader" e' il NOME del metodo, risolto a runtime.
    SCAN_TABLES = {
        "holding":  {"reader": "read_holding",         "bits": False},
        "input":    {"reader": "read_input",           "bits": False},
        "coil":     {"reader": "read_coils",           "bits": True},
        "discrete": {"reader": "read_discrete_inputs", "bits": True},
    }

    def scan_registers(self, slave, table, start, end, block=None):
        """
        Scansiona gli indirizzi da `start` a `end` (inclusi) della tabella
        `table` ("holding" | "input" | "coil" | "discrete") sullo slave dato.

        Generatore: produce un dict per indirizzo, man mano.

            {
              "address": int,
              "state":   "ok" | "doubt" | "absent" | "error",
              "value":   int | bool | None,
              "detail":  str,     # spiegazione leggibile dello stato
            }

        GLI STATI, e perche' sono quattro e non due:

          "ok"      il device ha risposto con un valore non nullo. L'indirizzo
                    esiste, quasi certamente. E' l'unico stato di cui fidarsi.

          "doubt"   il device ha risposto, ma il valore e' 0. Uno zero e'
                    ambiguo: puo' essere un registro vero che in questo momento
                    vale zero, oppure un device fuori standard che invece di
                    rifiutare un indirizzo inesistente restituisce zero e tira
                    avanti. Da qui non si puo' distinguere, e spacciare l'uno
                    per l'altro sarebbe una bugia: lo diciamo e basta.
                    (Sulle tabelle di BIT non si applica: un coil a False e'
                    del tutto normale, marcarli tutti "dubbi" sarebbe rumore.
                    Li' uno zero e' "ok".)

          "absent"  il device ha risposto con Illegal Data Address: l'indirizzo
                    non esiste. E' una risposta ESPLICITA, quindi affidabile.

          "error"   timeout o errore di trasporto: non lo sappiamo. Diverso da
                    "absent", che e' un "no" del device; questo e' un silenzio.

        Il valore letto viene restituito anche in mappatura: leggere a blocchi
        ci consegna gia' i dati, quindi mappa e dump sono lo stesso scan.
        """

        spec = self.SCAN_TABLES.get(table)

        if spec is None:
            raise ModbusError(
                "value",
                tr("Tabella sconosciuta: {0!r}. Attese: {1}").format(table, ', '.join(sorted(self.SCAN_TABLES)))
            )

        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))

        start = max(0, int(start))
        end = min(65535, int(end))

        if start > end:
            raise ModbusError("value", tr("Range vuoto: start ({0}) > end ({1})").format(start, end))

        is_bits = spec["bits"]

        hard_max = MAX_BITS_PER_READ if is_bits else MAX_REGISTERS_PER_READ
        default_block = self.SCAN_BLOCK_BITS if is_bits else self.SCAN_BLOCK_REGISTERS

        block = int(block or default_block)
        block = max(1, min(block, hard_max))

        read = getattr(self, spec["reader"])

        failures = 0   # errori di trasporto CONSECUTIVI

        address = start

        while address <= end:

            count = min(block, end - address + 1)

            try:
                values = read(slave, address, count)
                failures = 0

            except ModbusError as exc:

                if exc.category == "modbus" and exc.code not in self.SCAN_INCONCLUSIVE_CODES:
                    # Il device ha RIFIUTATO il blocco: dentro c'e' un buco, ma
                    # non sappiamo dove. Ora — e solo ora — paghiamo la lettura
                    # indirizzo per indirizzo, per trovarne i confini.
                    failures = 0

                    for result in self._scan_one_by_one(read, slave, address, count, is_bits):

                        if result["state"] == "error":
                            failures += 1
                            if failures >= self.SCAN_MAX_CONSECUTIVE_FAILURES:
                                yield result
                                raise ModbusError(
                                    "timeout",
                                    tr("Scan interrotto all'indirizzo {0}: {1} letture consecutive senza risposta. Il device non "
                                       "risponde piu'.").format(result['address'], failures)
                                )
                        else:
                            failures = 0

                        yield result

                    address += count
                    continue

                # Timeout / connessione / CRC: NON e' un "no" del device, e'
                # un silenzio. Non abbiamo il diritto di dichiarare assenti
                # 100 indirizzi solo perche' il bus ha singhiozzato: li
                # marchiamo "error" e tiriamo avanti.
                failures += 1

                for offset in range(count):
                    yield {
                        "address": address + offset,
                        "state": "error",
                        "value": None,
                        "detail": exc.message,
                    }

                if failures >= self.SCAN_MAX_CONSECUTIVE_FAILURES:
                    raise ModbusError(
                        "timeout",
                        tr("Scan interrotto all'indirizzo {0}: {1} blocchi consecutivi senza risposta. Il device non "
                           "risponde piu'.").format(address, failures)
                    )

                address += count
                continue

            for offset, value in enumerate(values):
                yield self._classify_scan_value(address + offset, value, is_bits)

            address += count

    # ------------------------------------------------------------

    def _scan_one_by_one(self, read, slave, start, count, is_bits):
        """Lettura indirizzo per indirizzo dentro un blocco che il device ha
        rifiutato in massa. E' la parte cara dello scan, per questo ci si
        arriva solo dopo un rifiuto: qui distinguiamo i buchi veri dai
        registri validi che gli stavano accanto."""

        for address in range(start, start + count):

            try:
                values = read(slave, address, 1)

            except ModbusError as exc:

                if exc.category == "modbus" and exc.code not in self.SCAN_INCONCLUSIVE_CODES:
                    # Rifiuto su UN SINGOLO indirizzo: questa volta il colpevole
                    # e' certo. Il device dice che non esiste, e gli crediamo.
                    yield {
                        "address": address,
                        "state": "absent",
                        "value": None,
                        "detail": tr("Il device rifiuta l'indirizzo (Illegal Data Address)"),
                    }
                else:
                    yield {
                        "address": address,
                        "state": "error",
                        "value": None,
                        "detail": exc.message,
                    }

                continue

            yield self._classify_scan_value(address, values[0], is_bits)

    # ------------------------------------------------------------

    @staticmethod
    def _classify_scan_value(address, value, is_bits):
        """Traduce un valore letto con successo in uno stato. L'unica sottigliezza
        e' lo zero sui registri (vedi la docstring di scan_registers)."""

        if is_bits:
            return {
                "address": address,
                "state": "ok",
                "value": bool(value),
                "detail": tr("Coil/input leggibile"),
            }

        numeric = int(value)

        if numeric == 0:
            return {
                "address": address,
                "state": "doubt",
                "value": 0,
                "detail": (
                    tr("Risponde 0: puo' essere un registro valido che vale zero, "
                    "oppure un device che non segnala gli indirizzi inesistenti")
                ),
            }

        return {
            "address": address,
            "state": "ok",
            "value": numeric,
            "detail": tr("Registro leggibile"),
        }


# ==================================================================
# SINTESI DI UNO SCAN (dall'elenco di indirizzi alla mappa a blocchi)
# ==================================================================

def summarize_scan(results):
    """
    Comprime l'esito di uno scan in intervalli contigui dello stesso stato.

    Una lista di 1000 righe non e' una mappa: e' un elenco. Quello che serve
    all'occhio e' "0-11 leggibili, 12-99 assenti, 100-108 leggibili", cioe' la
    forma della memoria del device. Questa funzione produce quella forma.

        [{"start": 0, "end": 11, "state": "ok", "count": 12}, ...]

    Va bene sia sulla lista completa sia su un generatore ancora in corso.
    """

    blocks = []

    for result in results:

        address = result["address"]
        state = result["state"]

        if blocks and blocks[-1]["state"] == state and blocks[-1]["end"] == address - 1:
            blocks[-1]["end"] = address
            blocks[-1]["count"] += 1
            continue

        blocks.append({"start": address, "end": address, "state": state, "count": 1})

    return blocks


def format_scan_summary(blocks):
    """Rende leggibile l'uscita di summarize_scan, per il log della GUI."""

    labels = {
        "ok": "leggibili",
        "doubt": "dubbi (rispondono 0)",
        "absent": "assenti",
        "error": tr("nessuna risposta"),
    }

    lines = []

    for block in blocks:

        label = labels.get(block["state"], block["state"])

        if block["start"] == block["end"]:
            lines.append(f"{block['start']}: {label}")
        else:
            lines.append(f"{block['start']}-{block['end']} ({block['count']}): {label}")

    return lines


# ==================================================================
# AUTODETECT DEI PARAMETRI RTU
# ==================================================================
#
# Su RTU, se non sai a che velocita' e con che parita' parla il device, non
# hai nessun modo di parlargli: non c'e' un "handshake" e non c'e' niente da
# leggere finche' non indovini. E' la situazione in cui ci si trova ogni volta
# che si mette le mani su un impianto altrui senza manuale.
#
# Si puo' pero' cercare a forza bruta, perche' lo spazio e' piccolo:
#
#   - i DATA BITS non si cercano: Modbus RTU RICHIEDE 8 bit di dati (7 e'
#     ASCII mode, un altro protocollo). Un parametro in meno, gratis.
#   - i BAUD realistici sono 8.
#   - parita'/stop bit: la specifica vuole un frame da 11 bit, cioe' 8E1, 8O1
#     o 8N2. In pratica mezzo mondo usa 8N1 (fuori specifica ma ovunque).
#     Quattro combinazioni, non sei.
#
# 8 x 4 = 32 tentativi, ordinati per frequenza d'uso: il caso tipico (9600 o
# 19200, 8N1 o 8E1) si risolve in pochi secondi.
#
# LA VERIFICA E' GRATIS. Il CRC fa il lavoro: la probabilita' che dei byte
# raccolti a parametri sbagliati formino una risposta con CRC valido e'
# ~1/65536. Se una risposta torna integra, quei parametri sono giusti.
#
# E come in scan_slave, un'eccezione Modbus (es. Illegal Data Address) e' una
# DETECTION RIUSCITA, non un fallimento: il device ha risposto, e ha risposto
# con un frame valido. Che sia arrabbiato non ci interessa.

# Ordinati per frequenza d'uso reale, non per valore: il tempo medio di
# ricerca dipende quasi tutto da questo ordine.
RTU_BAUDRATES = [9600, 19200, 38400, 115200, 57600, 4800, 2400, 1200]

# (parity, stopbits). 8N1 per primo perche' e' il piu' diffuso, anche se e'
# l'unico dei quattro a NON essere conforme alla specifica Modbus.
RTU_FRAMINGS = [("N", 1), ("E", 1), ("O", 1), ("N", 2)]

# I frame da 11 bit previsti dalla specifica (start + 8 dati + parita'/stop).
# Usati solo per rompere la parita' di punteggio: a pari merito si preferisce
# la combinazione conforme.
RTU_CONFORMANT_FRAMINGS = {("E", 1), ("O", 1), ("N", 2)}


def _rtu_char_bits(parity, stopbits):
    """Bit trasmessi per ogni byte: 1 start + 8 dati + 1 parita' (se c'e') +
    gli stop bit."""

    return 1 + 8 + (0 if parity == "N" else 1) + int(stopbits)


def rtu_probe_timeout(baudrate, parity, stopbits, floor=0.12):
    """
    Timeout adatto a QUESTO baud, non un valore fisso.

    Una transazione di prova sono ~15 byte fra domanda e risposta. A 115200
    baud volano via in un lampo; a 1200 baud ci mettono 140 ms solo di
    trasmissione. Un timeout fisso corto scarterebbe sistematicamente i baud
    bassi — che sono proprio quelli dei device vecchi, cioe' quelli di cui non
    hai il manuale e per cui l'autodetect serve.
    """

    char_bits = _rtu_char_bits(parity, stopbits)

    transmission = 15 * char_bits / float(baudrate)

    # + margine fisso per il tempo di risposta del device (che non e' istantaneo)
    return max(floor, transmission * 2 + 0.08)


def autodetect_rtu(port, slaves=(1,), bauds=None, framings=None,
                   confirmations=3, probe_address=0, stop_on_full=True):
    """
    Cerca i parametri seriali giusti provando a far RISPONDERE un device.

    Generatore: produce un dict per tentativo, cosi' la GUI puo' mostrare la
    ricerca in diretta e fermarla smettendo di iterare.

        {
          "baudrate": int, "parity": str, "stopbits": int, "slave": int,
          "ok": int,           # risposte valide ottenute
          "tries": int,        # tentativi fatti
          "state": "found" | "partial" | "silent" | "unsupported",
          "detail": str,
        }

    PERCHE' `confirmations` E' > 1, ED E' LA COSA PIU' IMPORTANTE QUI.

    Un parametro sbagliato puo' funzionare A VOLTE. Se il device parla 8E1 e
    noi ascoltiamo 8N1, la UART legge il bit di parita' al posto dello stop
    bit: quando quel bit vale 1 il frame passa lo stesso, quando vale 0 e'
    errore di framing. Dipende dai DATI, cioe' dal caso. Un singolo tentativo
    riuscito quindi NON dimostra niente.

    Senza conferme multiple l'autodetect direbbe "trovato 19200 8N1!", con
    grande soddisfazione di tutti, e poi l'utente si beccherebbe errori CRC
    casuali per sempre senza capire perche' — dando la colpa al cavo. Sarebbe
    peggio che non avere l'autodetect. Per questo un candidato viene dichiarato
    "found" solo se risponde a TUTTE le prove, e i parziali vengono mostrati
    come tali invece di essere nascosti.

    NOTA: `slaves` va indicato. Non si puo' cercare insieme i parametri E
    l'ID: 32 combinazioni x 247 ID = ~7900 tentativi con timeout, cioe' ore.
    L'ID e' quasi sempre noto (etichetta, dip-switch): e' l'unico dato che si
    ha anche quando manca il manuale.
    """

    bauds = list(bauds or RTU_BAUDRATES)
    framings = list(framings or RTU_FRAMINGS)
    slaves = list(slaves)

    confirmations = max(1, int(confirmations))

    winner_baud = None   # baud del primo candidato pieno (vedi in fondo)

    for baudrate in bauds:

        # Un candidato pieno e' stato trovato a un ALTRO baud: abbiamo finito.
        # (Non usciamo subito: prima finiamo le altre parita' dello stesso baud,
        # vedi la nota in fondo al ciclo.)
        if winner_baud is not None and baudrate != winner_baud:
            return

        for parity, stopbits in framings:

            timeout = rtu_probe_timeout(baudrate, parity, stopbits)

            client = None

            try:

                client = ModbusSerialClient(
                    port=port,
                    baudrate=baudrate,
                    parity=parity,
                    stopbits=stopbits,
                    bytesize=8,          # Modbus RTU: sempre 8, non si cerca
                    timeout=timeout,
                    retries=0,           # vedi _open_rtu_probe_client
                )

                if not client.connect():
                    yield {
                        "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                        "slave": None, "ok": 0, "tries": 0,
                        "state": "unsupported",
                        "detail": seriale.access_problem(port) or tr("Porta {0} non apribile con questi parametri").format(port),
                    }
                    continue

                for slave in slaves:

                    ok = 0

                    for _ in range(confirmations):

                        if _rtu_responded(client, slave, probe_address):
                            ok += 1
                        else:
                            # Un solo silenzio basta a bocciare il candidato:
                            # se i parametri fossero giusti risponderebbe sempre.
                            # Inutile spendere gli altri timeout.
                            break

                    if ok == confirmations:
                        state = "found"
                        detail = tr("Risposta valida {0}/{1}: parametri corretti").format(ok, confirmations)
                        winner_baud = baudrate

                    elif ok > 0:
                        state = "partial"
                        detail = (
                            tr("Risponde solo {0}/{1} volte: parametri quasi certamente sbagliati (frame che passa per caso)").format(ok, confirmations)
                        )

                    else:
                        state = "silent"
                        detail = tr("Nessuna risposta")

                    yield {
                        "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                        "slave": slave, "ok": ok, "tries": confirmations,
                        "state": state, "detail": detail,
                    }

            except RtuPortError:
                raise                 # la porta non c'e' piu': la ricerca si ferma (7.18.4)

            except Exception as exc:

                yield {
                    "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                    "slave": None, "ok": 0, "tries": 0,
                    "state": "unsupported",
                    "detail": f"{type(exc).__name__}: {exc}",
                }

            finally:

                if client is not None:
                    try:
                        client.close()
                    except Exception:
                        pass

        # Fine di un baud. Se qui dentro abbiamo trovato un candidato pieno,
        # NON usciamo subito: abbiamo appena finito di provare anche le altre
        # parita' DELLO STESSO BAUD, ed e' esattamente quello che serve.
        # L'aliasing parita'/stop bit avviene solo fra framing allo stesso
        # baud (a baud diverso i byte sono spazzatura e il CRC non torna mai).
        # Provarle tutte e' l'unico modo di accorgersi che due configurazioni
        # rispondono entrambe — e di dirlo, invece di scegliere in silenzio.
        if winner_baud is not None and stop_on_full:
            return


class RtuPortError(Exception):
    """La porta seriale non funziona piu' durante la ricerca dei parametri (adattatore USB
    scollegato, porta chiusa): non e' "nessuna risposta" e la ricerca si ferma (7.18.4)."""


def _rtu_responded(client, slave, address):
    """True se il device ha risposto con un FRAME VALIDO, qualunque cosa dica.

    Anche un'eccezione Modbus e' una risposta: significa che il device ha
    ricevuto, decodificato e risposto con CRC corretto. I parametri seriali
    sono giusti — e' l'unica cosa che stiamo cercando di sapere qui.

    Revisione 7.18.4: un errore della porta (OSError, SerialException, ConnectionException)
    contava come "slave muto" e la ricerca finiva con "nessun dispositivo trovato" anche con
    il convertitore staccato; ora e' RtuPortError."""

    try:
        rr = client.read_holding_registers(address=address, count=1, device_id=slave)

    except ModbusIOException:
        return False          # nessuna risposta (o incompleta) entro il timeout

    except (OSError, ConnectionException) as exc:
        raise RtuPortError(f"{type(exc).__name__}: {exc}") from None

    except Exception:
        return False

    if rr is None:
        return False

    if not rr.isError():
        return True

    # Eccezione Modbus = frame valido = device vivo con i parametri giusti.
    return getattr(rr, "exception_code", None) is not None


def rank_rtu_candidates(attempts):
    """
    Dalla sequenza dei tentativi alla classifica dei candidati.

    L'uscita giusta non e' UNA risposta ma un ORDINAMENTO: piu' configurazioni
    possono rispondere davvero (8N2 trasmesso si legge benissimo anche come
    8N1), e se il device e' al limite l'utente deve poterlo vedere invece di
    trovarsi dei campi riempiti in silenzio.

    Ordine: prima chi risponde piu' spesso; a pari merito, la combinazione
    conforme alla specifica; poi il baud piu' comune.
    """

    candidates = [a for a in attempts if a.get("ok", 0) > 0]

    def sort_key(a):

        ratio = a["ok"] / max(1, a["tries"])
        conformant = (a["parity"], a["stopbits"]) in RTU_CONFORMANT_FRAMINGS

        try:
            baud_rank = RTU_BAUDRATES.index(a["baudrate"])
        except ValueError:
            baud_rank = len(RTU_BAUDRATES)

        return (-ratio, not conformant, baud_rank)

    return sorted(candidates, key=sort_key)


# ==================================================================
# AUTODETECT COMPLETO: PARAMETRI **E** ID SLAVE
# ==================================================================
#
# autodetect_rtu (sopra) chiede l'ID. Quando l'ID NON si conosce — device
# senza etichetta, dip-switch inaccessibili, impianto altrui — lo spazio di
# ricerca diventa 32 combinazioni x 247 indirizzi = 7904 sonde. A un timeout
# di 120 ms sono ~16 minuti: fattibile ma sgradevole, e soprattutto INUTILE
# nella stragrande maggioranza dei casi.
#
# La chiave per stare "in tempi umani" e' che le due incognite si possono
# separare, perche' UNA SOLA RISPOSTA — anche un'eccezione Modbus — conferma
# CONTEMPORANEAMENTE baud, parita', stop bit e ID. Non serve trovare la
# risposta "giusta": ne basta una qualsiasi. Da qui le tre fasi:
#
#   FASE 1 - CACCIA (hunt).  Per ogni combinazione seriale si provano pochi ID
#            PROBABILI (RTU_HUNT_SLAVES). Costo: 32 x 12 = 384 sonde, ~45 s nel
#            caso peggiore, tipicamente 2-5 s perche' le combinazioni sono
#            ordinate per frequenza d'uso reale. Copre il 95% dei casi veri:
#            un device di fabbrica ha quasi sempre ID 1.
#
#   FASE 2 - SETACCIO (sweep).  Trovata la combinazione, si spazzano TUTTI gli
#            ID 1..247 con i parametri ormai noti. Costo: 247 sonde, ~30 s, e
#            trova anche gli ALTRI device presenti sul bus (che e' informazione
#            che nessuno ha chiesto ma tutti vogliono).
#
#   FASE 3 - SCAVO (deep), solo se la fase 1 non ha trovato niente. Si spazzano
#            gli ID rimanenti per ogni combinazione, in ordine di probabilita'.
#            E' il caso peggiore da ~15 minuti: si paga solo quando l'ID e'
#            insolito, e appena qualcosa risponde si salta subito alla fase 2.
#
# LE CONFERME RESTANO OBBLIGATORIE. Vedi la docstring di autodetect_rtu: un
# frame 8E1 letto come 8N1 passa il CRC "a volte", a seconda dei dati. Qui la
# prima risposta viene usata solo come INDIZIO: prima di dichiarare trovata la
# combinazione la si conferma N volte di fila. Senza questo, la ricerca
# dell'ID amplificherebbe l'errore invece di trovarlo (247 occasioni di
# beccare un falso positivo invece di una).

# ID provati per primi, in ordine di probabilita' reale:
#   1        default di fabbrica di quasi tutto
#   2..8     bus piccoli, numerati a mano in ordine
#   10,11,16,20,32  scelte "a scaglioni" tipiche degli impiantisti
#   247      ultimo indirizzo valido, usato da alcuni device come default
RTU_HUNT_SLAVES = [1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 16, 20, 32, 247]

# Intervallo completo degli ID slave Modbus. Lo 0 e' il broadcast (nessuno
# risponde, quindi e' inutile sondarlo); 248..255 sono riservati.
RTU_SLAVE_MIN = 1
RTU_SLAVE_MAX = 247


def rtu_slave_range(low=RTU_SLAVE_MIN, high=RTU_SLAVE_MAX):
    """Lista di ID validi, con gli estremi tagliati sul range legale."""

    low = max(RTU_SLAVE_MIN, int(low))
    high = min(RTU_SLAVE_MAX, int(high))

    return list(range(low, high + 1)) if low <= high else []


def estimate_rtu_search_seconds(n_slaves, bauds=None, framings=None,
                                timeout_floor=0.12):
    """
    Stima (grossolana, ma onesta) del caso PEGGIORE di una fase di ricerca:
    tutte le combinazioni x tutti gli ID, tutti silenziosi.

    Serve alla GUI per dire in anticipo "ci vorranno ~15 minuti" invece di
    piantare l'utente davanti a una barra che non finisce mai. Il tempo e'
    dominato dai SILENZI (ogni ID sbagliato costa un timeout pieno), quindi
    sommare i timeout e' una stima buona.
    """

    bauds = list(bauds or RTU_BAUDRATES)
    framings = list(framings or RTU_FRAMINGS)

    total = 0.0

    for baudrate in bauds:
        for parity, stopbits in framings:
            total += n_slaves * rtu_probe_timeout(
                baudrate, parity, stopbits, floor=timeout_floor
            )

    # + ~30 ms di apertura porta per combinazione
    return total + 0.03 * len(bauds) * len(framings)


def format_duration(seconds):
    """'3 min 20 s' invece di '200.0'. Per i messaggi della GUI."""

    seconds = int(round(seconds))

    if seconds < 60:
        return f"{seconds} s"

    minutes, seconds = divmod(seconds, 60)

    if minutes < 60:
        return f"{minutes} min {seconds:02d} s"

    hours, minutes = divmod(minutes, 60)

    return f"{hours} h {minutes:02d} min"


def _open_rtu_probe_client(port, baudrate, parity, stopbits, timeout_floor):
    """Apre un client seriale di prova. Ritorna (client, timeout) oppure
    (None, timeout) se la porta non si apre con questi parametri."""

    timeout = rtu_probe_timeout(baudrate, parity, stopbits, floor=timeout_floor)

    client = ModbusSerialClient(
        port=port,
        baudrate=baudrate,
        parity=parity,
        stopbits=stopbits,
        bytesize=8,            # Modbus RTU: sempre 8 bit di dati, non si cerca
        timeout=timeout,
        # BUGFIX (ricerca 4 volte piu' lunga della stima): pymodbus ripete 3
        # volte ogni domanda senza risposta. Qui un silenzio deve costare UN
        # timeout: le conferme le conta _confirm_rtu, e la durata annunciata
        # all'utente (estimate_rtu_search_seconds) conta un timeout per sonda.
        retries=0,
    )

    if not client.connect():
        try:
            client.close()
        except Exception:
            pass
        return None, timeout

    return client, timeout


def _confirm_rtu(client, slave, probe_address, confirmations):
    """Ripete la sonda su un candidato gia' 'sentito' una volta.

    Ritorna il numero di risposte valide. Si ferma al primo silenzio: se i
    parametri fossero giusti il device risponderebbe SEMPRE, quindi appena
    tace il candidato e' gia' bocciato e gli altri timeout sarebbero tempo
    buttato."""

    ok = 1   # la risposta che ci ha portati qui conta come prima conferma

    for _ in range(max(0, confirmations - 1)):

        if not _rtu_responded(client, slave, probe_address):
            break

        ok += 1

    return ok


def autodetect_rtu_full(port, slaves=None, hunt_slaves=None,
                        slave_low=RTU_SLAVE_MIN, slave_high=RTU_SLAVE_MAX,
                        bauds=None, framings=None, confirmations=3,
                        probe_address=0, timeout_floor=0.12,
                        deep=True, sweep_bus=True):
    """
    Trova da solo PARAMETRI SERIALI **e** ID SLAVE su una porta RTU.

    Generatore: produce un evento alla volta, cosi' la GUI mostra la ricerca in
    diretta e la ferma smettendo di iterare (nessun flag di stop da gestire).

    Ogni evento e' un dict con almeno:

        {
          "kind":  "phase" | "attempt" | "device" | "progress",
          "phase": "hunt" | "deep" | "sweep",
          "detail": str,          # testo pronto da mostrare
          ... campi specifici del kind ...
        }

      kind="phase"     inizio di una fase. Porta "eta" (secondi, caso peggiore)
                       e "total" (sonde previste): serve a dire all'utente
                       QUANTO durera' prima che se ne accorga da solo.

      kind="attempt"   esito di una combinazione seriale (stessa forma degli
                       eventi di autodetect_rtu: baudrate/parity/stopbits/
                       slave/ok/tries/state). Compatibile con
                       rank_rtu_candidates.

      kind="device"    device confermato sul bus: {"slave": int}. In fase
                       "sweep" ne arriva uno per ogni device trovato.

      kind="progress"  avanzamento: "done"/"total" sonde della fase corrente.
                       Nessun dato utile, solo per la barra e il testo di stato.

    PARAMETRI CHE CONTANO:

      slaves      se l'ID e' NOTO, passalo qui (lista): si salta la caccia e la
                  ricerca dura pochi secondi. E' sempre il caso migliore, quindi
                  la GUI deve continuare a chiederlo — solo, non pretenderlo.

      hunt_slaves ID provati nella fase di caccia (default RTU_HUNT_SLAVES).

      deep        se False, la ricerca si arrende dopo la caccia invece di
                  spazzare tutti gli ID per ogni combinazione. Utile per una
                  "ricerca rapida" da 30 secondi.

      sweep_bus   dopo aver trovato la combinazione, spazza comunque TUTTI gli
                  ID per elencare ogni device presente. Costa ~30 s e non e'
                  quello che l'utente ha chiesto, ma e' quello che gli serve:
                  su un bus che non conosci, sapere che ci sono altri tre
                  device cambia tutto.
    """

    bauds = list(bauds or RTU_BAUDRATES)
    framings = list(framings or RTU_FRAMINGS)

    confirmations = max(1, int(confirmations))

    all_slaves = rtu_slave_range(slave_low, slave_high)

    if not all_slaves:
        raise ModbusError("value", tr("Range di slave id vuoto"))

    known = [s for s in (slaves or []) if s in all_slaves]

    # Chi cacciamo nella fase 1: gli ID noti se ci sono, altrimenti i probabili.
    if known:
        hunt = list(known)
    else:
        hunt = [s for s in (hunt_slaves or RTU_HUNT_SLAVES) if s in all_slaves]
        hunt = hunt or all_slaves[:1]

    # ---------------------------------------------------------------
    # FASE 1 — CACCIA: pochi ID, tutte le combinazioni
    # ---------------------------------------------------------------

    yield {
        "kind": "phase",
        "phase": "hunt",
        "total": len(bauds) * len(framings) * len(hunt),
        "eta": estimate_rtu_search_seconds(len(hunt), bauds, framings, timeout_floor),
        "detail": (
            tr("provo {0} velocità x {1} formati ({2} combinazioni) ").format(len(bauds), len(framings), len(bauds) * len(framings))
            + (f"sullo slave {', '.join(str(s) for s in known)}" if known
               else tr("sugli ID più comuni ({0})").format(', '.join(str(s) for s in hunt)))
            + tr("; ogni risposta va confermata {0} volte").format(confirmations)
        ),
    }

    found = None          # (baudrate, parity, stopbits, slave) confermato
    attempts = []         # per rank_rtu_candidates
    done = 0

    # tried[(baud, parity, stopbits)] = set di ID gia' sondati (e silenziosi):
    # la fase 3 e la fase 2 non li risondano. Sono poche centinaia di sonde
    # risparmiate, cioe' decine di secondi.
    tried = {}

    for baudrate in bauds:

        for parity, stopbits in framings:

            if found:
                break

            combo = (baudrate, parity, stopbits)
            silent = tried.setdefault(combo, set())

            client, timeout = _open_rtu_probe_client(
                port, baudrate, parity, stopbits, timeout_floor
            )

            if client is None:
                yield {
                    "kind": "attempt", "phase": "hunt",
                    "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                    "slave": None, "ok": 0, "tries": 0,
                    "state": "unsupported",
                    "detail": tr("{0} non si apre a {1} 8{2}{3}").format(port, baudrate, parity, stopbits),
                }
                done += len(hunt)
                continue

            try:

                for slave in hunt:

                    done += 1

                    yield {
                        "kind": "progress", "phase": "hunt",
                        "done": done, "baudrate": baudrate, "parity": parity,
                        "stopbits": stopbits, "slave": slave,
                        "detail": f"{baudrate} 8{parity}{stopbits}, slave {slave}",
                    }

                    if not _rtu_responded(client, slave, probe_address):
                        silent.add(slave)
                        continue

                    # Qualcosa ha risposto. NON e' ancora una scoperta: potrebbe
                    # essere un frame passato per caso (parita' letta come stop
                    # bit). Si conferma prima di crederci.
                    ok = _confirm_rtu(client, slave, probe_address, confirmations)

                    attempt = {
                        "kind": "attempt", "phase": "hunt",
                        "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                        "slave": slave, "ok": ok, "tries": confirmations,
                        "state": "found" if ok == confirmations else "partial",
                        "detail": (
                            tr("risponde ({0} risposte su {1})").format(ok, confirmations)
                            if ok == confirmations else
                            tr("risposte incerte ({0} su {1}), parametri probabilmente errati").format(ok, confirmations)
                        ),
                    }

                    attempts.append(attempt)
                    yield attempt

                    if ok == confirmations:
                        found = combo + (slave,)
                        break

            except RtuPortError:
                raise                 # la porta non c'e' piu': la ricerca si ferma (7.18.4)

            except Exception as exc:

                yield {
                    "kind": "attempt", "phase": "hunt",
                    "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                    "slave": None, "ok": 0, "tries": 0,
                    "state": "unsupported",
                    "detail": f"{type(exc).__name__}: {exc}",
                }

            finally:

                try:
                    client.close()
                except Exception:
                    pass

        if found:
            break

    # ---------------------------------------------------------------
    # FASE 3 — SCAVO: la caccia non ha trovato niente (ID insolito)
    # ---------------------------------------------------------------

    if not found and not known and deep:

        rest = [s for s in all_slaves if s not in hunt]

        yield {
            "kind": "phase",
            "phase": "deep",
            "total": len(bauds) * len(framings) * len(rest),
            "eta": estimate_rtu_search_seconds(len(rest), bauds, framings, timeout_floor),
            "detail": (
                tr("nessuno degli ID più comuni risponde: provo tutti gli altri ({0} ID x {1} combinazioni)").format(len(rest), len(bauds) * len(framings))
            ),
        }

        done = 0

        for baudrate in bauds:

            for parity, stopbits in framings:

                if found:
                    break

                combo = (baudrate, parity, stopbits)
                silent = tried.setdefault(combo, set())

                client, timeout = _open_rtu_probe_client(
                    port, baudrate, parity, stopbits, timeout_floor
                )

                if client is None:
                    done += len(rest)
                    continue

                try:

                    for slave in rest:

                        done += 1

                        if slave in silent:
                            continue

                        yield {
                            "kind": "progress", "phase": "deep",
                            "done": done, "baudrate": baudrate, "parity": parity,
                            "stopbits": stopbits, "slave": slave,
                            "detail": f"{baudrate} 8{parity}{stopbits}, slave {slave}",
                        }

                        if not _rtu_responded(client, slave, probe_address):
                            silent.add(slave)
                            continue

                        ok = _confirm_rtu(client, slave, probe_address, confirmations)

                        attempt = {
                            "kind": "attempt", "phase": "deep",
                            "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                            "slave": slave, "ok": ok, "tries": confirmations,
                            "state": "found" if ok == confirmations else "partial",
                            "detail": (
                                tr("risponde ({0} risposte su {1})").format(ok, confirmations)
                                if ok == confirmations else
                                tr("risposte incerte ({0} su {1}), parametri probabilmente errati").format(ok, confirmations)
                            ),
                        }

                        attempts.append(attempt)
                        yield attempt

                        if ok == confirmations:
                            found = combo + (slave,)
                            break

                except RtuPortError:
                    raise             # la porta non c'e' piu': la ricerca si ferma (7.18.4)

                except Exception as exc:
                    # 7.18.4: prima "pass", e la combinazione spariva senza traccia
                    yield {
                        "kind": "attempt", "phase": "deep",
                        "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                        "slave": None, "ok": 0, "tries": 0,
                        "state": "unsupported",
                        "detail": f"{type(exc).__name__}: {exc}",
                    }

                finally:

                    try:
                        client.close()
                    except Exception:
                        pass

            if found:
                break

    # ---------------------------------------------------------------

    if not found:

        yield {
            "kind": "phase",
            "phase": "failed",
            "total": 0,
            "eta": 0,
            "detail": (
                tr("nessun dispositivo ha risposto. Controlla i fili A e B (anche invertiti), "
                "la resistenza di terminazione, l'alimentazione del dispositivo e la porta COM")
            ),
            "attempts": attempts,
        }

        return

    baudrate, parity, stopbits, first_slave = found

    yield {
        "kind": "device", "phase": "hunt",
        "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
        "slave": first_slave, "ok": confirmations, "tries": confirmations,
        "state": "found",
        "detail": tr("trovato lo slave {0} a {1} 8{2}{3}").format(first_slave, baudrate, parity, stopbits),
    }

    # ---------------------------------------------------------------
    # FASE 2 — SETACCIO: parametri noti, spazziamo TUTTI gli ID
    # ---------------------------------------------------------------
    #
    # Ora ogni sonda costa un timeout solo se l'ID e' assente, e i parametri
    # sono certi: e' un banale "chi c'e' sul bus?" da ~30 secondi. Lo facciamo
    # anche quando l'ID era gia' noto in partenza, perche' e' l'unico momento in
    # cui scoprire gli ALTRI device costa poco.

    if not sweep_bus:
        return

    combo = (baudrate, parity, stopbits)
    silent = tried.setdefault(combo, set())

    sweep = [s for s in all_slaves if s != first_slave and s not in silent]

    yield {
        "kind": "phase",
        "phase": "sweep",
        "total": len(sweep),
        "eta": len(sweep) * rtu_probe_timeout(baudrate, parity, stopbits, floor=timeout_floor),
        "detail": tr("parametri trovati: controllo gli altri {0} ID sulla linea").format(len(sweep)),
    }

    client, timeout = _open_rtu_probe_client(
        port, baudrate, parity, stopbits, timeout_floor
    )

    if client is None:
        return

    try:

        for done, slave in enumerate(sweep, start=1):

            yield {
                "kind": "progress", "phase": "sweep",
                "done": done, "baudrate": baudrate, "parity": parity,
                "stopbits": stopbits, "slave": slave,
                "detail": tr("controllo slave {0}").format(slave),
            }

            if not _rtu_responded(client, slave, probe_address):
                continue

            # Coi parametri ormai certi un falso positivo e' praticamente
            # impossibile (ci vorrebbe un CRC valido per caso, ~1/65536), ma
            # una seconda prova costa un attimo e taglia anche quel caso.
            ok = _confirm_rtu(client, slave, probe_address, min(2, confirmations))

            if ok < min(2, confirmations):
                continue

            yield {
                "kind": "device", "phase": "sweep",
                "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
                "slave": slave, "ok": ok, "tries": min(2, confirmations),
                "state": "found",
                "detail": tr("trovato anche lo slave {0}").format(slave),
            }

    except RtuPortError:
        raise                         # la porta non c'e' piu': la ricerca si ferma (7.18.4)

    except Exception as exc:
        # 7.18.4: prima "pass", e la ricerca degli altri slave finiva senza dirlo
        yield {
            "kind": "attempt", "phase": "sweep",
            "baudrate": baudrate, "parity": parity, "stopbits": stopbits,
            "slave": None, "ok": 0, "tries": 0,
            "state": "unsupported",
            "detail": f"{type(exc).__name__}: {exc}",
        }

    finally:

        try:
            client.close()
        except Exception:
            pass


# ==================================================================
# SERVER (simulazione slave TCP / RTU)
# ==================================================================
#
# Espone un datastore Modbus in memoria (holding/input registers, coils,
# discrete inputs) come server TCP e/o RTU, così l'app può fungere da
# device simulato oltre che da client/scanner verso device reali.
# TCP e RTU possono girare insieme (condividono lo stesso datastore) e
# possono girare in parallelo a scan/reader/monitor, che restano client
# verso *altri* device.
#
# Nota implementativa: dalla 3.13 pymodbus sta deprecando il vecchio
# datastore (ModbusSlaveContext/ModbusSequentialDataBlock) a favore di
# SimData/SimDevice. Usiamo direttamente SimData/SimDevice perché è il
# pattern moderno destinato a restare supportato oltre la v4.0.
#
# Ogni server (TCP e RTU) gira nel proprio thread con un proprio event
# loop asyncio, dato che serve_forever()/shutdown() sono coroutine.
#
# Per poter leggere/scrivere il datastore anche quando né TCP né RTU sono
# avviati (es. per popolare la tabella prima di avviare qualcosa), teniamo
# sempre attivo un piccolo server TCP "headless" bindato su localhost con
# porta scelta dal sistema operativo (address=("127.0.0.1", 0)), mai
# esposto all'utente: serve solo come instradatore verso async_getValues/
# async_setValues sullo stesso SimDevice condiviso con TCP e RTU pubblici.

import asyncio
import io
import logging

# Solo RandomSignal serve qui (set_random_simulation): make_signal era
# importato e mai usato, e "import random" era rimasto da una versione in cui
# la simulazione generava i valori casuali direttamente in questo modulo.
try:
    from .signals import Random as RandomSignal
except ImportError:  # compatibilità con l'import diretto della versione legacy
    from signals import Random as RandomSignal

from bisect import bisect_right

from pymodbus.constants import ExcCodes
from pymodbus.exceptions import NoSuchIdException
from pymodbus.simulator import SimData, SimDevice, DataType


# Function code standard usati per indirizzare le 4 tabelle dati Modbus
# nelle chiamate async_getValues/async_setValues del server.
FC_READ_COILS = 1
FC_READ_DISCRETE_INPUTS = 2
FC_READ_HOLDING_REGISTERS = 3
FC_READ_INPUT_REGISTERS = 4

# Mappa "tabella logica" -> function code di lettura canonico, usata quando
# dobbiamo ri-scrivere un valore su un server (fan-out) indipendentemente
# da quale function code specifico (es. write single/multiple) abbia usato
# il client originale.
TABLE_TO_FUNC_CODE = {
    "coil": FC_READ_COILS,
    "discrete": FC_READ_DISCRETE_INPUTS,
    "holding": FC_READ_HOLDING_REGISTERS,
    "input": FC_READ_INPUT_REGISTERS,
}

# Mappa inversa: qualunque function code Modbus che tocchi una tabella,
# verso la tabella logica corrispondente. Coerente con la mappa interna di
# pymodbus (SimRuntime._fx_mapper): coils={1,5,15}, discrete={2},
# holding={3,6,16,22,23}, input={4}.
FUNC_CODE_TO_TABLE = {
    1: "coil", 5: "coil", 15: "coil",
    2: "discrete",
    3: "holding", 6: "holding", 16: "holding", 22: "holding", 23: "holding",
    4: "input",
}


SERVER_TABLE_TAGS = {"holding": "holding register", "input": "input register",
                     "coil": "coil", "discrete": "discrete input"}


def _server_span(table, address, values):
    """'holding register da 1 a 2 = 0x4148 0x0000' / 'coil 3 = ON': tabella,
    indirizzi e valori come passano sul bus, in esadecimale per i registri."""
    values = list(values or [])
    tag = SERVER_TABLE_TAGS.get(table, table)
    span = f"{address}" if len(values) <= 1 else tr("da {0} a {1}").format(address, address + len(values) - 1)
    if table in ("coil", "discrete"):
        shown = " ".join("ON" if v else "OFF" for v in values)
    else:
        shown = " ".join(f"0x{int(v) & 0xFFFF:04X}" for v in values)
    return f"{tag} {span} = {shown}"


class ModbusServerError(Exception):
    """Errore nell'avvio o nell'uso del server Modbus simulato."""

    def __init__(self, message):
        self.message = message
        super().__init__(message)


class _OnlyOwnDevice:
    """
    BUGFIX (il server rispondeva a QUALSIASI ID slave): con pymodbus 3.15 una
    richiesta per un ID che il server non ha finisce in un KeyError dentro il
    datastore e torna al client come eccezione 04 SLAVE DEVICE FAILURE. Chi
    scansionava il server simulato trovava tutti i 247 ID, la ricerca
    automatica RTU trovava lo slave 1 qualunque fosse l'ID configurato e, su
    un bus RS-485 condiviso, il server rispondeva sopra i dispositivi veri.

    Il datastore del server viene avvolto: per un ID che non e' il nostro si
    solleva NoSuchIdException, che pymodbus gestisce come vuole il protocollo:
      * RTU (ignore_missing_devices=True): nessuna risposta, come fa un
        dispositivo vero quando la domanda e' per un altro;
      * TCP: eccezione 0x0B "il dispositivo dietro il gateway non risponde",
        che la scansione conta come assente.
    Su TCP gli ID 0 e 255 vogliono dire "il dispositivo a questo indirizzo IP"
    (guida Modbus TCP): valgono come il nostro ID.

    BUGFIX (buchi dei bit nel clone): per coil e ingressi pymodbus non ammette
    buchi e riempie gli indirizzi in mezzo con OFF, quindi il clone
    rispondeva OFF dove il dispositivo vero dava l'eccezione 02. bit_spans
    ({"coil"|"discrete": [(inizio, quanti)]}, dal layout del clone): una
    richiesta che tocca un indirizzo fuori dai blocchi riceve l'eccezione 02.
    """

    BIT_FUNCTIONS = {1: "coil", 5: "coil", 15: "coil", 2: "discrete"}

    def __init__(self, inner, device_id, tcp, bit_spans=None):
        self._inner = inner
        self._device_id = device_id
        self._aliases = {0, 255} if tcp else set()
        self._bit_spans = {}
        for table, spans in (bit_spans or {}).items():
            merged = []
            for start, count in sorted((int(a), int(n)) for a, n in spans if n > 0):
                if merged and start <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], start + count)
                else:
                    merged.append([start, start + count])
            self._bit_spans[table] = ([a for a, _ in merged], [b for _, b in merged])

    def _outside(self, func_code, address, count):
        """True se [address, address+count) esce dai blocchi del clone."""
        table = self.BIT_FUNCTIONS.get(func_code)
        if table not in self._bit_spans:
            return False
        starts, ends = self._bit_spans[table]
        i = bisect_right(starts, address) - 1
        return i < 0 or address + count > ends[i]

    def _resolve(self, device_id):
        if device_id == self._device_id:
            return device_id
        if device_id in self._aliases:
            return self._device_id
        raise NoSuchIdException(tr("ID slave {0}: il server simulato è lo slave {1}").format(device_id, self._device_id))

    async def async_getValues(self, device_id, func_code, address, count=1):
        device_id = self._resolve(device_id)
        if self._outside(func_code, address, count):
            return ExcCodes.ILLEGAL_ADDRESS
        return await self._inner.async_getValues(device_id, func_code, address, count)

    async def async_setValues(self, device_id, func_code, address, values):
        device_id = self._resolve(device_id)
        if self._outside(func_code, address, len(values) if isinstance(values, (list, tuple)) else 1):
            return ExcCodes.ILLEGAL_ADDRESS
        return await self._inner.async_setValues(device_id, func_code, address, values)

    def __getattr__(self, name):
        # device_ids() e il resto passano al datastore di pymodbus invariati
        return getattr(self._inner, name)


class _ServerRuntime:
    """
    Tiene insieme un server pymodbus (headless, TCP pubblico, o RTU) col
    thread e l'event loop asyncio dedicati che lo fanno girare in
    background.
    """

    def __init__(self, kind):
        self.kind = kind  # "headless" | "tcp" | "rtu"
        self.server = None
        self.loop = None
        self.thread = None
        self.running = False
        self.start_error = None

    def is_running(self):
        return self.running and self.thread is not None and self.thread.is_alive()


class ModbusServerEngine:
    """
    Simulatore di slave Modbus: espone un datastore condiviso (coils,
    discrete inputs, holding registers, input registers) via TCP e/o RTU
    contemporaneamente, più un generatore opzionale di valori casuali per
    simulare un device "vivo" senza intervento manuale.
    """

    # Etichette dell'identificazione FC43 (come le scrive ModbusEngine) ->
    # object id: un clone risponde con i dati del dispositivo vero.
    IDENTITY_OBJECTS = {"Vendor": 0, "Codice prodotto": 1, "Revisione firmware": 2, "URL vendor": 3,
                        "Nome prodotto": 4, "Modello": 5, "Applicazione": 6}

    def __init__(self, device_id=1, holding_size=200, input_size=200, coil_size=200, discrete_size=200,
                 layout=None, identity=None):
        """layout (clone di un dispositivo, 6.5): {tabella: [(inizio, [valori]), ...]}
        al posto dei 200 indirizzi per tabella. Solo gli indirizzi dei blocchi
        esistono: gli altri rispondono con l'eccezione 02, come il dispositivo
        clonato. (Per coil e ingressi pymodbus non ammette buchi: li
        rifiuta _OnlyOwnDevice.) identity: {etichetta FC43: testo}."""

        self.device_id = device_id
        self.layout = None
        self._identity = dict(identity or {})

        self.holding_size = holding_size
        self.input_size = input_size
        self.coil_size = coil_size
        self.discrete_size = discrete_size

        # Flag di rientro: quando ModbusServerEngine sta esso stesso
        # propagando una scrittura verso un server (fan-out), non vogliamo
        # che l'hook 'action' di QUEL server ri-scateni un altro fan-out
        # (loop infinito).
        #
        # BUGFIX (asyncio task-safety): prima era un threading.local(). Ogni
        # server gira sul proprio thread OS, ma sullo STESSO loop possono
        # convivere piu' task concorrenti (una nostra guarded_write e, in
        # parallelo, la richiesta di un client esterno gestita da pymodbus).
        # Con un flag thread-local i due task condividono lo stesso valore:
        # una scrittura esterna legittima poteva finire soppressa perche' un
        # nostro fan-out concorrente aveva impostato active=True sullo stesso
        # thread. Un ContextVar viene copiato per-task da asyncio, quindi ogni
        # task vede il proprio valore e l'isolamento e' corretto. L'hook
        # 'action' di pymodbus e' awaitato inline nella stessa task che chiama
        # async_setValues (vedi SimRuntime.__check_block), quindi vede
        # correttamente il True impostato subito prima dall'await.
        self._suppress_action = contextvars.ContextVar("suppress_action", default=False)

        # Un blocco SimData per tabella, indirizzi 0..size-1: l'indirizzo
        # della riga e' l'offset di protocollo, come nella Lettura in 0-based.
        # BUGFIX: prima i blocchi partivano da 1 (come l'esempio di pymodbus),
        # quindi l'offset 0 (40001 in PLC, la prima lettura di qualunque
        # tecnico) rispondeva "indirizzo non presente" e la riga "1" del
        # server corrispondeva a 40002.
        first = self.FIRST_ADDRESS
        if layout:
            co_block, di_block, hr_block, ir_block = self._layout_blocks(layout)
        else:
            co_block = [SimData(first, count=coil_size, values=False, datatype=DataType.BITS)]
            di_block = [SimData(first, count=discrete_size, values=False, datatype=DataType.BITS)]
            hr_block = [SimData(first, count=holding_size, values=0, datatype=DataType.REGISTERS)]
            ir_block = [SimData(first, count=input_size, values=0, datatype=DataType.REGISTERS)]

        self.device = SimDevice(
            device_id,
            simdata=(co_block, di_block, hr_block, ir_block),
            action=self._on_datastore_access
        )

        self._headless = _ServerRuntime("headless")
        self._tcp = _ServerRuntime("tcp")
        self._rtu = _ServerRuntime("rtu")

        # Log testuale (richieste servite, avvii/arresti, errori) che la
        # GUI puo' leggere periodicamente per aggiornare la propria vista.
        self._log_lock = threading.Lock()
        self._log = []

        # Simulazione automatica: indirizzi -> parametri di generazione
        # casuale, applicati periodicamente da un thread dedicato quando
        # attivo. addr -> {"table": "holding"|"input"|"coil"|"discrete",
        #                    "low": int, "high": int}
        self._sim_lock = threading.Lock()
        # (table, address) -> {"signal", "fmt", "word_order", "word_count"}
        self._sim_addresses = {}
        self._sim_running = False
        self._sim_thread = None
        self._sim_interval_s = 1.0

        # Istante di avvio della simulazione: e' il t=0 di TUTTI i segnali.
        self._sim_t0 = 0.0

        # BUGFIX (race stop->start): come per il monitor della GUI, il loop di
        # simulazione dorme a step di 100 ms. Uno Stop seguito subito da uno
        # Start poteva lasciare il vecchio thread vivo accanto al nuovo (non
        # aveva ancora riletto il flag, che nel frattempo era tornato True):
        # due thread a scrivere sugli stessi indirizzi. Ogni thread cattura la
        # generazione corrente all'avvio e prosegue solo finche' coincide;
        # start e stop la incrementano.
        self._sim_generation = 0

        # Riproduzione di un clone: fotogrammi registrati, riscritti in giro.
        self._replay_running = False
        self._replay_generation = 0
        self._replay_frame = 0

        self._start_headless()

    def _layout_blocks(self, layout):
        """Blocchi SimData di un clone, uno per gruppo di indirizzi contigui."""
        self.layout = {}
        tables = []
        for table in ("coil", "discrete", "holding", "input"):
            bits = table in ("coil", "discrete")
            blocks = []
            spans = []
            for start, values in sorted(layout.get(table) or [], key=lambda b: int(b[0])):
                values = [bool(v) for v in values] if bits else [int(v) & 0xFFFF for v in values]
                if not values:
                    continue
                spans.append((int(start), len(values)))
                blocks.append(SimData(int(start), values=values,
                                      datatype=DataType.BITS if bits else DataType.REGISTERS))
            self.layout[table] = spans
            if not blocks:
                # pymodbus vuole almeno un blocco per tabella: per i registri un
                # indirizzo "non valido", per i bit (che non lo ammettono) 16 OFF
                blocks = [SimData(0, count=16, values=False, datatype=DataType.BITS)] if bits else \
                    [SimData(0, count=1, datatype=DataType.INVALID)]
            tables.append(blocks)
        size = {t: sum(n for _, n in spans) for t, spans in self.layout.items()}
        self.holding_size, self.input_size = size["holding"], size["input"]
        self.coil_size, self.discrete_size = size["coil"], size["discrete"]
        return tables

    def _identity_object(self):
        """Identificazione FC43 del clone per pymodbus, o None."""
        if not self._identity:
            return None
        from pymodbus.pdu.device import ModbusDeviceIdentification
        identity = ModbusDeviceIdentification()
        # stat_data in pymodbus e' condiviso fra tutte le istanze: una copia nostra
        identity.stat_data = {key: "" for key in range(9)}
        for label, text in self._identity.items():
            if label in self.IDENTITY_OBJECTS:
                identity.stat_data[self.IDENTITY_OBJECTS[label]] = str(text)
        return identity

    def blocks(self, table):
        """[(inizio, quanti)] degli indirizzi che esistono in una tabella."""
        if self.layout is not None:
            return list(self.layout.get(table, []))
        return [(self.FIRST_ADDRESS, self.table_size(table))]

    # ==========================================================
    # HOOK: intercetta ogni lettura/scrittura sul datastore di UN server
    # (headless, TCP o RTU). Usato per propagare le scritture ricevute da
    # un client esterno (via TCP o RTU) verso gli altri server attivi,
    # cosi' restano tutti sincronizzati e la GUI vede i valori aggiornati
    # anche quando a scrivere e' stato un client Modbus di terzi, non la
    # GUI stessa.
    # ==========================================================

    async def _on_datastore_access(self, func_code, start_address, address, count, registers, values):

        # values is None => e' una lettura, non ci interessa propagarla.
        # Se siamo gia' dentro una propagazione avviata da noi stessi
        # (fan-out), non rilanciamo un altro fan-out: eviterebbe un loop,
        # oltre ad essere semplicemente ridondante.
        if values is None or self._suppress_action.get():
            return None

        table = FUNC_CODE_TO_TABLE.get(func_code)

        if table is None:
            return None

        self._log_event(tr("Server: un client ha scritto {0} [FC{1:02d}]").format(_server_span(table, address, values), func_code))

        # L'hook gira sul thread OS del runtime che ha ricevuto la
        # richiesta: lo identifichiamo confrontando il thread corrente,
        # cosi' possiamo escluderlo dal fan-out (applichera' comunque il
        # valore da solo, subito dopo che questo hook ritorna None).
        current = threading.current_thread()
        source_runtime = None

        for runtime in (self._headless, self._tcp, self._rtu):
            if runtime.thread is current:
                source_runtime = runtime
                break

        self._propagate_external_write(table, address, values, exclude=source_runtime)

        return None  # None = procedi con la scrittura normale su questo server

    def _propagate_external_write(self, table, address, values, exclude=None):

        func_code = TABLE_TO_FUNC_CODE[table]

        for runtime in self._active_runtimes():

            if runtime is exclude:
                continue

            if not runtime.is_running():
                continue

            # La propagazione deve avvenire SUL thread/loop di quel runtime
            # (async_setValues è una coroutine). Impostiamo il ContextVar di
            # soppressione dentro una piccola coroutine wrapper schedulata su
            # quello stesso loop: il valore resta isolato a questa sola task.
            async def guarded_write(runtime=runtime):
                token = self._suppress_action.set(True)
                try:
                    await runtime.server.async_setValues(self.device_id, func_code, address, values)
                finally:
                    self._suppress_action.reset(token)

            # BUGFIX (stallo incrociato): questo metodo e' invocato DENTRO
            # l'hook 'action', che gira sull'event loop del runtime che ha
            # ricevuto la scrittura. Attendere qui il risultato (fut.result())
            # blocca quel loop finche' l'altro loop non ha finito: con due
            # client esterni che scrivono contemporaneamente su TCP e RTU,
            # ciascun loop finiva ad aspettare l'altro (niente deadlock
            # permanente grazie al timeout, ma ~2s di server congelati e
            # propagazioni perse). Ora la scrittura viene schedulata e basta:
            # l'esito si raccoglie in una callback, senza mai bloccare il loop
            # chiamante.
            try:
                fut = asyncio.run_coroutine_threadsafe(guarded_write(), runtime.loop)
            except Exception as exc:
                self._log_event(
                    tr("Server: copia della scrittura verso {0} non avviata ({1}: {2})").format(runtime.kind, type(exc).__name__, exc)
                )
                continue

            def report(done_fut, kind=runtime.kind):
                exc = None
                try:
                    exc = done_fut.exception()
                except Exception as cancel_exc:  # future cancellato
                    exc = cancel_exc
                if exc is not None:
                    self._log_event(
                        tr("Server: copia della scrittura verso {0} non riuscita ({1}: {2})").format(kind, type(exc).__name__, exc)
                    )

            fut.add_done_callback(report)

    # ==========================================================
    # LOG (consultabile dalla GUI)
    # ==========================================================

    def _log_event(self, text):
        # BUGFIX (doppio timestamp): qui si anteponeva "[HH:MM:SS] ", ma la GUI
        # passa ogni riga ad add_log(), che aggiunge il PROPRIO timestamp — il
        # log finiva pieno di "[10:04:11] [10:04:11] Server TCP avviato".
        # Il testo resta grezzo: a marcare l'ora pensa un solo posto, la GUI.

        with self._log_lock:
            self._log.append(text)

    def pop_log_lines(self):
        """Ritorna e svuota le righe di log accumulate dall'ultima chiamata."""

        with self._log_lock:
            lines = self._log
            self._log = []

        return lines

    # ==========================================================
    # SERVER HEADLESS (sempre attivo, instrada le get/setValues)
    # ==========================================================

    def _start_headless(self):

        self._run_blocking(self._headless, host="127.0.0.1", port=0)

    # ==========================================================
    # TCP PUBBLICO
    # ==========================================================

    def start_tcp(self, host="0.0.0.0", port=502):

        if self._tcp.is_running():
            raise ModbusServerError(tr("Il server TCP è già in esecuzione"))

        self._run_blocking(self._tcp, host=host, port=port)
        self._sync_runtime_from_headless(self._tcp)

    def stop_tcp(self):

        if self._tcp.is_running():
            self._stop(self._tcp)
            self._log_event(tr("Server TCP fermato"))

    def is_tcp_running(self):
        return self._tcp.is_running()

    # ==========================================================
    # RTU
    # ==========================================================

    def start_rtu(self, port, baudrate=9600, parity="N", stopbits=1, bytesize=8):

        if self._rtu.is_running():
            raise ModbusServerError(tr("Il server RTU è già in esecuzione"))

        self._run_blocking(
            self._rtu,
            serial_port=port,
            baudrate=baudrate,
            parity=parity,
            stopbits=stopbits,
            bytesize=bytesize
        )
        self._sync_runtime_from_headless(self._rtu)

    def stop_rtu(self):

        if self._rtu.is_running():
            self._stop(self._rtu)
            self._log_event(tr("Server RTU fermato"))

    def is_rtu_running(self):
        return self._rtu.is_running()

    # ==========================================================

    def stop_all(self):
        self.stop_tcp()
        self.stop_rtu()
        self.stop_simulation()
        self.stop_replay()

    # ==========================================================
    # RIPRODUZIONE DI UN CLONE
    # ==========================================================

    def start_replay(self, frames, interval_s=1.0):
        """frames: [[(tabella, inizio, valori), ...], ...], un fotogramma per
        istante registrato. Si riscrivono in ordine ogni interval_s secondi e,
        finiti, si ricomincia: il clone "vive" come il dispositivo vero."""
        self.stop_replay()
        if not frames:
            return
        self._replay_running = True
        self._replay_generation += 1
        self._replay_frame = 0
        generation = self._replay_generation
        threading.Thread(target=self._replay_loop, args=(generation, list(frames), max(0.05, float(interval_s))),
                         daemon=True).start()
        self._log_event(tr("Server: riproduzione del clone avviata ({0} campioni, uno ogni {1:g} s, poi da capo)").format(len(frames), interval_s))

    def stop_replay(self):
        if not self._replay_running:
            return
        self._replay_running = False
        self._replay_generation += 1
        self._log_event(tr("Server: riproduzione del clone fermata"))

    def is_replay_running(self):
        return self._replay_running

    def replay_position(self):
        return self._replay_frame

    def _replay_loop(self, generation, frames, interval_s):
        def current():
            return self._replay_running and generation == self._replay_generation

        index = 0
        while current():
            tick = time.monotonic()
            self._replay_frame = index % len(frames)
            for table, start, values in frames[self._replay_frame]:
                if not current():
                    return
                try:
                    self._write(TABLE_TO_FUNC_CODE[table], start, values)
                except ModbusServerError as exc:
                    self._log_event(tr("Server: riproduzione del clone interrotta ({0})").format(exc.message))
                    self._replay_running = False
                    return
            index += 1
            wait = interval_s - (time.monotonic() - tick)
            while wait > 0 and current():
                time.sleep(min(0.1, wait))
                wait -= 0.1

    def shutdown(self):
        """Ferma tutto, incluso il server headless, per una chiusura pulita
        dell'applicazione (evita thread pymodbus rimasti appesi in
        background dopo la chiusura della finestra)."""

        self.stop_all()

        if self._headless.is_running():
            self._stop(self._headless)

    # ==========================================================
    # AVVIO / ARRESTO GENERICO (comune a headless, TCP e RTU)
    # ==========================================================

    def _run_blocking(self, runtime, **kwargs):
        """Avvia runtime.thread e attende che il server sia effettivamente
        in ascolto (o fallito) prima di ritornare, così il chiamante ha un
        esito immediato invece di scoprire un fallimento più tardi.

        Nota: la creazione dell'oggetto server (ModbusTcpServer/
        ModbusSerialServer) NON fallisce se la porta è occupata o non
        esiste — il bind vero avviene dentro listen()/serve_forever().
        Per questo chiamiamo esplicitamente listen() e controlliamo il suo
        esito booleano prima di considerare l'avvio riuscito, invece di
        fidarci del solo fatto che il costruttore non abbia sollevato
        eccezioni."""

        ready = threading.Event()
        runtime.start_error = None

        def thread_target():

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            runtime.loop = loop
            async def main():

                try:

                    # Il server importa anche il simulatore HTTP. Caricalo solo al primo avvio.
                    from pymodbus.server import ModbusTcpServer, ModbusSerialServer
                    if runtime.kind == "rtu":

                        problem = seriale.access_problem(kwargs["serial_port"])
                        if problem:
                            raise PermissionError(problem)
                        server = ModbusSerialServer(
                            [self.device],
                            identity=self._identity_object(),
                            port=kwargs["serial_port"],
                            baudrate=kwargs["baudrate"],
                            parity=kwargs["parity"],
                            stopbits=kwargs["stopbits"],
                            bytesize=kwargs["bytesize"],
                            ignore_missing_devices=True,   # zitto se la domanda e' per un altro slave
                        )

                    else:  # "tcp" o "headless": stessa classe, cambia solo l'indirizzo

                        problem = network.privileged_port_problem(kwargs["port"])
                        if problem:
                            raise PermissionError(problem)
                        server = ModbusTcpServer(
                            [self.device],
                            identity=self._identity_object(),
                            address=(kwargs["host"], kwargs["port"])
                        )

                    bit_spans = ({t: self.layout.get(t, []) for t in ("coil", "discrete")}
                                 if self.layout is not None else None)
                    server.context = _OnlyOwnDevice(server.context, self.device_id,
                                                    tcp=runtime.kind != "rtu", bit_spans=bit_spans)
                    runtime.server = server

                except PermissionError as exc:      # Linux: dialout o porta sotto la 1024, con il consiglio

                    runtime.start_error = tr("Impossibile avviare il server {0}: {1}").format(runtime.kind, exc)
                    runtime.running = False
                    ready.set()
                    return

                except Exception as exc:

                    runtime.start_error = (
                        tr("Impossibile creare il server {0}: {1}: {2}").format(runtime.kind, type(exc).__name__, exc)
                    )
                    runtime.running = False
                    ready.set()
                    return

                # Bind/apertura effettiva (porta TCP o porta seriale): qui
                # è dove un indirizzo occupato, una porta seriale
                # inesistente o già in uso emergono davvero. pymodbus
                # cattura l'OSError internamente e si limita a loggarlo
                # (listen() ritorna solo un booleano), quindi intercettiamo
                # temporaneamente il suo logger per recuperare il motivo
                # esatto del fallimento invece di un messaggio generico.
                log_capture = io.StringIO()
                log_handler = logging.StreamHandler(log_capture)
                log_handler.setLevel(logging.WARNING)
                pymodbus_logger = logging.getLogger("pymodbus")
                pymodbus_logger.addHandler(log_handler)

                try:
                    listen_ok = await server.listen()
                except Exception as exc:
                    listen_ok = False
                    runtime.start_error = (
                        tr("Impossibile avviare il server {0}: {1}: {2}").format(runtime.kind, type(exc).__name__, exc)
                    )
                finally:
                    pymodbus_logger.removeHandler(log_handler)

                if not listen_ok:

                    if runtime.start_error is None:

                        detail = log_capture.getvalue().strip()

                        if detail:
                            runtime.start_error = (
                                tr("Impossibile avviare il server {0}: {1}").format(runtime.kind, detail)
                            )
                        else:
                            runtime.start_error = (
                                tr("Impossibile avviare il server {0}: bind/apertura della porta fallita (motivo non disponibile)").format(runtime.kind)
                            )

                    runtime.running = False
                    ready.set()

                    try:
                        await server.shutdown()
                    except Exception:
                        pass

                    return

                runtime.running = True
                ready.set()

                try:
                    # listen() e' gia' stato chiamato con successo sopra
                    # (self.transport e' quindi gia' impostato): non
                    # richiamiamo serve_forever(), che solleverebbe
                    # RuntimeError("already running server object") in
                    # questo caso. Attendiamo direttamente il Future
                    # 'serving' che serve_forever() attenderebbe al posto
                    # nostro quando background=False.
                    await server.serving
                except Exception as exc:
                    # Il server e' caduto durante l'esecuzione (es. porta
                    # seriale scollegata a runtime): non deve morire in
                    # silenzio, la GUI puo' notare is_running()==False e
                    # leggere start_error dopo un poll periodico.
                    runtime.start_error = (
                        tr("Server {0} interrotto inaspettatamente: {1}: {2}").format(
                            runtime.kind, type(exc).__name__, exc)
                    )
                    self._log_event(runtime.start_error)
                finally:
                    runtime.running = False

            # BUGFIX (leak dell'event loop): run_until_complete non chiude il
            # loop. A ogni ciclo Start/Stop di un server (TCP o RTU) restava
            # vivo un event loop con i suoi selector/pipe interni: risorse OS
            # che si accumulavano per tutta la sessione. Il close va nel
            # finally; un run_coroutine_threadsafe arrivato tardi su un loop
            # chiuso solleva, ed e' gia' gestito dai try dei chiamanti.
            try:
                loop.run_until_complete(main())
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

        runtime.thread = threading.Thread(target=thread_target, daemon=True)
        runtime.thread.start()

        if not ready.wait(timeout=5):
            raise ModbusServerError(
                tr("Timeout in attesa dell'avvio del server {0}").format(runtime.kind)
            )

        if runtime.start_error:
            raise ModbusServerError(runtime.start_error)

    def _stop(self, runtime):

        if not runtime.is_running():
            runtime.running = False
            return

        server = runtime.server
        loop = runtime.loop

        try:
            fut = asyncio.run_coroutine_threadsafe(server.shutdown(), loop)
            fut.result(timeout=5)
        except Exception:
            # Se lo shutdown pulito fallisce (es. loop gia' morto), non
            # bloccare l'utente: il thread e' comunque daemon e verra'
            # rilasciato alla chiusura dell'app.
            pass

        if runtime.thread is not None:
            runtime.thread.join(timeout=2)

        runtime.running = False

    def _sync_runtime_from_headless(self, runtime):
        """
        Copia lo stato corrente (letto dall'headless, sempre attivo dalla
        creazione dell'engine) verso un server appena avviato, che altrimenti
        partirebbe con un datastore vuoto/di default ignorando eventuali
        valori già impostati dalla GUI prima dell'avvio.
        """

        try:

            # tutte e quattro le tabelle (BUGFIX: prima mancavano i discrete
            # input), blocco per blocco: un clone ha indirizzi a gruppi
            copies = []
            for table in ("holding", "input", "coil", "discrete"):
                func_code = TABLE_TO_FUNC_CODE[table]
                for start, count in self.blocks(table):
                    if count:
                        copies.append((func_code, start, self._read(func_code, start, count)))

            async def guarded_sync():
                token = self._suppress_action.set(True)
                try:
                    for func_code, start, values in copies:
                        await runtime.server.async_setValues(self.device_id, func_code, start, values)
                finally:
                    self._suppress_action.reset(token)

            fut = asyncio.run_coroutine_threadsafe(guarded_sync(), runtime.loop)
            fut.result(timeout=5)

        except Exception as exc:

            self._log_event(
                tr("Server: copia iniziale dei dati verso {0} non riuscita ({1}: {2}); i valori esposti possono "
                   "differire da quelli mostrati").format(runtime.kind, type(exc).__name__, exc)
            )

    # ==========================================================
    # LETTURA / SCRITTURA DATASTORE
    # (usate dalla GUI per popolare/leggere la tabella, indipendentemente
    # da TCP/RTU pubblici avviati o meno: instradate sempre attraverso il
    # server headless, sempre vivo dalla creazione del ModbusServerEngine)
    # ==========================================================

    # Il datastore e' costruito con SimData(0, count=size): gli indirizzi validi
    # vanno quindi da 0 a size-1, come offset di protocollo. Esposto perche' la
    # GUI possa validare PRIMA di scrivere, invece di far fallire (o peggio:
    # fallire in silenzio) la async_setValues su un indirizzo inesistente.
    FIRST_ADDRESS = 0

    def table_size(self, table):
        """Numero di indirizzi disponibili nella tabella logica indicata
        ("holding" | "input" | "coil" | "discrete"). Per un clone, la somma
        dei suoi blocchi."""

        return {
            "holding": self.holding_size,
            "input": self.input_size,
            "coil": self.coil_size,
            "discrete": self.discrete_size,
        }[table]

    def check_range(self, table, address, count=1):
        """Solleva ModbusServerError se [address, address+count-1] esce dal
        blocco allocato per quella tabella."""

        if count < 1:
            raise ModbusServerError(tr("Il numero di registri deve essere >= 1"))

        if self.layout is not None:
            if not any(start <= address and address + count <= start + n for start, n in self.layout[table]):
                where = ", ".join(f"{s}–{s + n - 1}" for s, n in self.layout[table]) or tr("nessuno")
                raise ModbusServerError(tr("Indirizzo {0} fuori dal clone: in questa tabella il dispositivo clonato ha gli indirizzi {1}").format(address, where))
            return

        size = self.table_size(table)
        last = self.FIRST_ADDRESS + size - 1

        if address < self.FIRST_ADDRESS or address + count - 1 > last:
            raise ModbusServerError(
                tr("Indirizzo {0}").format(address)
                + (f" (+{count - 1} word)" if count > 1 else "")
                + tr(" fuori dal datastore: gli indirizzi validi per questa tabella vanno da {0} a {1}").format(self.FIRST_ADDRESS, last)
            )

    def read_holding(self, address, count=1):
        return self._read(FC_READ_HOLDING_REGISTERS, address, count)

    def read_input(self, address, count=1):
        return self._read(FC_READ_INPUT_REGISTERS, address, count)

    def read_coils(self, address, count=1):
        return self._read(FC_READ_COILS, address, count)

    def read_discrete(self, address, count=1):
        return self._read(FC_READ_DISCRETE_INPUTS, address, count)

    def write_holding(self, address, values):
        self._write(FC_READ_HOLDING_REGISTERS, address, values)
        self._log_event(tr("Server: impostato a mano {0}").format(_server_span('holding', address, values)))

    def write_input(self, address, values):
        self._write(FC_READ_INPUT_REGISTERS, address, values)
        self._log_event(tr("Server: impostato a mano {0}").format(_server_span('input', address, values)))

    def write_coils(self, address, values):
        self._write(FC_READ_COILS, address, values)
        self._log_event(tr("Server: impostato a mano {0}").format(_server_span('coil', address, values)))

    def write_discrete(self, address, values):
        """
        BUGFIX: mancava del tutto. I Discrete Input non sono scrivibili da un
        client Modbus (per specifica sono di sola lettura), ma NOI siamo il
        device simulato: e' proprio il "device" a doverli impostare. Senza
        questo metodo la GUI non riusciva a scriverli nel datastore, il poll
        periodico li rileggeva a 0 e il valore inserito dall'utente spariva
        dopo mezzo secondo. Il loop di simulazione casuale, che passa
        direttamente da _write(), invece funzionava: incoerenza evidente.
        """
        self._write(FC_READ_DISCRETE_INPUTS, address, values)
        self._log_event(tr("Server: impostato a mano {0}").format(_server_span('discrete', address, values)))

    # ------------------------------------------------------------
    # NOTA IMPORTANTE: pymodbus (dalla 3.13) non condivide lo storage tra
    # più istanze server anche passando lo stesso oggetto SimDevice — ogni
    # server materializza la propria copia dei registri al momento in cui
    # viene avviato (SimRuntime.build_device()). Per questo ogni scrittura
    # va "fan-out"-ata esplicitamente su TUTTI i server correnti (headless
    # sempre presente, più TCP/RTU se avviati), ciascuna schedulata sul
    # proprio event loop. Le letture invece bastano dal solo headless, che
    # essendo sempre presente e sempre aggiornato dal fan-out resta
    # equivalente agli altri.
    # ------------------------------------------------------------

    def _active_runtimes(self):

        runtimes = []

        if self._headless.is_running():
            runtimes.append(self._headless)

        if self._tcp.is_running():
            runtimes.append(self._tcp)

        if self._rtu.is_running():
            runtimes.append(self._rtu)

        return runtimes

    def _read(self, func_code, address, count):

        fut = asyncio.run_coroutine_threadsafe(
            self._headless.server.async_getValues(self.device_id, func_code, address, count),
            self._headless.loop
        )
        return fut.result(timeout=2)

    def _write(self, func_code, address, values):
        """
        BUGFIX (freeze GUI): prima questo metodo attendeva il risultato della
        scrittura su OGNI runtime attivo (headless + TCP + RTU), fino a 2s
        ciascuno. Essendo chiamato dal main thread (doppio click sulla tabella
        server, "Aggiungi alla tabella"), nel caso peggiore la finestra
        restava bloccata diversi secondi se un loop era occupato a servire un
        client esterno.

        Ora attende SOLO l'headless, che e' in-process, sempre vivo e non
        serve client esterni: e' quindi rapido e prevedibile, ed e' anche la
        sorgente di verita' delle letture (_read passa sempre da li'). La
        propagazione verso TCP/RTU viene schedulata e lasciata correre in
        background; un suo eventuale fallimento finisce nel log del server
        invece di bloccare o far fallire la scrittura locale.
        """

        if not self._headless.is_running():
            raise ModbusServerError(
                tr("Datastore non disponibile: il server interno non e' in esecuzione")
            )

        def schedule(runtime):

            async def guarded_write():
                token = self._suppress_action.set(True)
                try:
                    await runtime.server.async_setValues(self.device_id, func_code, address, values)
                finally:
                    self._suppress_action.reset(token)

            return asyncio.run_coroutine_threadsafe(guarded_write(), runtime.loop)

        # 1) headless: sincrono, e' quello che la GUI rileggera' subito dopo
        try:
            schedule(self._headless).result(timeout=2)
        except Exception as exc:
            raise ModbusServerError(
                tr("Scrittura sul datastore fallita: {0}: {1}").format(type(exc).__name__, exc)
            )

        # 2) TCP/RTU pubblici: fire-and-forget, esito solo a log
        for runtime in self._active_runtimes():

            if runtime is self._headless:
                continue

            try:
                fut = schedule(runtime)
            except Exception as exc:
                self._log_event(
                    tr("Server: scrittura non copiata su {0} ({1}: {2})").format(runtime.kind, type(exc).__name__, exc)
                )
                continue

            def report(done_fut, kind=runtime.kind):
                exc = None
                try:
                    exc = done_fut.exception()
                except Exception as cancel_exc:
                    exc = cancel_exc
                if exc is not None:
                    self._log_event(
                        tr("Server: scrittura non copiata su {0} ({1}: {2})").format(kind, type(exc).__name__, exc)
                    )

            fut.add_done_callback(report)

    # ==========================================================
    # SIMULAZIONE (forme d'onda)
    # ==========================================================

    def set_simulation(self, address, table, signal,
                       fmt="Raw (INT16/UINT16)", word_order="ABCD", word_count=1):
        """
        Marca un indirizzo (holding/input/coil/discrete) per la generazione
        automatica di valori, pilotata da un oggetto Signal (vedi signals.py:
        Random, Sine, Ramp, Step, Constant, CsvReplay, Noisy).

        Registri: il valore del segnale viene codificato secondo il FORMATO
        della riga (fmt/word_order/word_count). Per i tipi a 16 bit (Raw) e'
        arrotondato e saturato al range del singolo registro; per i tipi a
        32/64 bit (INT/UINT/FLOAT) viene impacchettato in 2 o 4 word con lo
        stesso ordine byte/word con cui verra' riletto, cosi' "cio' che simuli
        qui e' interpretabile la' in modo speculare". Coils/discrete: il
        segnale viene interpretato come booleano (> 0.5 -> True), cosi' un
        Gradino diventa un contatto che commuta e una Sinusoide un contatto
        che lampeggia con duty del 50%.

        BUGFIX (gestione Float/uint): prima il loop di simulazione scriveva
        SEMPRE un singolo registro a 16 bit, qualunque fosse il tipo della
        riga. Un registro FLOAT32/UINT32/... marcato per la simulazione o non
        veniva aggiornato affatto (la GUI lo saltava) o avrebbe ricevuto solo
        la prima word, dando un valore incoerente col formato. Memorizzando
        qui fmt/word_order/word_count il loop puo' scrivere TUTTE le word nel
        formato giusto.
        """

        with self._sim_lock:
            self._sim_addresses[(table, address)] = {
                "signal": signal,
                "fmt": fmt,
                "word_order": word_order,
                "word_count": max(1, int(word_count)),
            }

    def set_random_simulation(self, address, table, low, high):
        """Retrocompatibilita': e' semplicemente set_simulation() con un
        segnale Random. Il vecchio codice chiamante continua a funzionare."""

        self.set_simulation(address, table, RandomSignal(low, high))

    def clear_simulation(self, address, table):

        with self._sim_lock:
            self._sim_addresses.pop((table, address), None)
            empty = not self._sim_addresses

        # MIGLIORIA: tolto l'ultimo indirizzo marcato, il thread di
        # simulazione restava vivo a girare a vuoto (svegliandosi ogni N
        # secondi per non fare nulla) finche' non si chiudeva l'app. Ora si
        # ferma da solo, e ripartira' al prossimo set_simulation().
        if empty:
            self.stop_simulation()

    # vecchio nome, mantenuto per i chiamanti esistenti
    clear_random_simulation = clear_simulation

    def get_simulation(self, address, table):
        """Il Signal associato a un indirizzo, o None. La GUI lo usa per
        mostrare signal.label() nella colonna Simulazione."""

        with self._sim_lock:
            record = self._sim_addresses.get((table, address))

        return record["signal"] if record else None

    def has_simulation_targets(self):
        """True se almeno un indirizzo e' marcato per la simulazione."""

        with self._sim_lock:
            return bool(self._sim_addresses)

    def set_simulation_interval(self, seconds):
        # 50 ms di minimo (era 100): una sinusoide con periodo breve ha bisogno
        # di piu' campioni per non degenerare in una scalinata.
        self._sim_interval_s = max(0.05, float(seconds))

    def start_simulation(self):

        if self._sim_running:
            return

        self._sim_running = True
        self._sim_generation += 1
        generation = self._sim_generation

        # t=0 comune. Va preso QUI e non alla prima iterazione del loop: fasi e
        # periodi di indirizzi diversi devono condividere la stessa origine dei
        # tempi, altrimenti tre sinusoidi sfasate di 0/120/240 gradi non
        # risulterebbero davvero in quadratura fra loro.
        self._sim_t0 = time.monotonic()

        self._sim_thread = threading.Thread(
            target=self._simulation_loop, args=(generation,), daemon=True
        )
        self._sim_thread.start()
        self._log_event(tr("Server: simulazione avviata, aggiornamento ogni {0:g} s").format(self._sim_interval_s))

    def stop_simulation(self):

        if not self._sim_running:
            return

        self._sim_running = False
        self._sim_generation += 1
        self._log_event(tr("Server: simulazione fermata"))

    def is_simulation_running(self):
        return self._sim_running

    @staticmethod
    def _to_register(value):
        """Valore del segnale -> registro a 16 bit valido.

        La saturazione e' voluta: una sinusoide 0..70000 su un registro a 16
        bit deve dare 65535, non un'eccezione che ferma tutta la simulazione.
        I negativi vengono mappati in complemento a due, cosi' un segnale
        -100..100 e' leggibile come INT16 dal client."""

        v = int(round(value))

        if v < 0:
            v = max(v, -32768) & 0xFFFF
        else:
            v = min(v, 65535)

        return v

    @staticmethod
    def _sim_registers(fmt, word_order, value):
        """Valore del segnale (float) -> lista di registri nel formato della
        riga, con lo stesso ordine byte/word con cui verra' riletto.

        Come _to_register, i tipi interi SATURANO al loro range invece di
        sollevare un'eccezione: un segnale che sfora (es. una sinusoide
        0..5e9 su un UINT32) deve dare il valore saturato, non fermare tutta
        la simulazione. Anche il FLOAT32 satura a ±3.4e38 (BUGFIX: un Max di
        1e40 faceva sollevare OverflowError nel thread della simulazione).

        Nota: gli helper *_to_registers sono definiti a livello di modulo piu'
        sotto; qui vengono risolti al momento della chiamata (runtime), quindi
        sono gia' disponibili.
        """

        if fmt == "FLOAT32":
            value = float(value)
            if value == value:          # NaN resta NaN
                value = max(-FLOAT32_MAX, min(value, FLOAT32_MAX))
            return float32_to_registers(value, word_order)
        if fmt == "FLOAT64":
            return float64_to_registers(float(value), word_order)

        v = int(round(value))

        if fmt == "INT32":
            v = max(-0x80000000, min(v, 0x7FFFFFFF))
            return int32_to_registers(v, word_order)
        if fmt == "UINT32":
            v = max(0, min(v, 0xFFFFFFFF))
            return uint32_to_registers(v, word_order)
        if fmt == "INT64":
            v = max(-0x8000000000000000, min(v, 0x7FFFFFFFFFFFFFFF))
            return int64_to_registers(v, word_order)
        if fmt == "UINT64":
            v = max(0, min(v, 0xFFFFFFFFFFFFFFFF))
            return uint64_to_registers(v, word_order)

        # fallback difensivo: Raw 16 bit (non dovrebbe arrivarci, il loop
        # gestisce word_count == 1 separatamente con _to_register)
        return [ModbusServerEngine._to_register(value)]

    def _simulation_loop(self, generation):

        def still_current():
            return self._sim_running and generation == self._sim_generation

        while still_current():

            # t calcolato UNA volta per giro: se lo ricalcolassimo dentro il
            # for, gli indirizzi in fondo alla lista vedrebbero un tempo
            # leggermente piu' avanti di quelli in testa, e due segnali che
            # dovrebbero essere in fase non lo sarebbero piu'.
            t = time.monotonic() - self._sim_t0

            with self._sim_lock:
                targets = list(self._sim_addresses.items())

            for (table, address), record in targets:

                if not still_current():
                    break

                try:

                    signal = record["signal"]
                    raw = signal.value(t)

                    if table in ("holding", "input"):

                        func = (FC_READ_HOLDING_REGISTERS if table == "holding"
                                else FC_READ_INPUT_REGISTERS)

                        # BUGFIX (gestione Float/uint): il valore viene ora
                        # codificato secondo il FORMATO della riga. Per Raw
                        # 16 bit resta la singola word saturata di prima; per
                        # INT/UINT/FLOAT a 32/64 bit vengono scritte TUTTE le
                        # word (2 o 4) con l'ordine byte/word giusto, cosi' il
                        # client (o il poll della GUI) le rilegge coerenti.
                        if record.get("word_count", 1) > 1:
                            registers = self._sim_registers(
                                record.get("fmt", "Raw (INT16/UINT16)"),
                                record.get("word_order", "ABCD"),
                                raw,
                            )
                        else:
                            registers = [self._to_register(raw)]

                        self._write(func, address, registers)

                    elif table == "coil":
                        self._write(FC_READ_COILS, address, [bool(raw > 0.5)])

                    # BUGFIX: la tabella "discrete" era promessa dalla docstring
                    # ma non gestita qui: un indirizzo discrete marcato per la
                    # simulazione non veniva mai aggiornato, in silenzio.
                    elif table == "discrete":
                        self._write(FC_READ_DISCRETE_INPUTS, address, [bool(raw > 0.5)])

                except Exception as exc:
                    self._log_event(
                        tr("Simulazione: errore aggiornando {0} @{1}: {2}: {3}").format(table, address, type(exc).__name__, exc)
                    )

            remaining = self._sim_interval_s
            while remaining > 0 and still_current():
                step = min(0.1, remaining)
                time.sleep(step)
                remaining -= step


# ==================================================================
# BUS MONITOR (traffico Modbus grezzo TX/RX)
# ==================================================================
#
# pymodbus, a livello DEBUG, logga ogni frame inviato e ricevuto dal
# transport sul logger "pymodbus.logging":
#     send: 0x0 0x1 0x0 0x0 0x0 0x6 0x1 0x3 0x0 0x0 0x0 0xa
#     recv: 0x0 0x1 ... extra data:
# Attivando la cattura alziamo quel logger a DEBUG e gli agganciamo un
# handler dedicato che accumula i frame in un buffer thread-safe; la GUI
# li preleva col suo poll periodico (stesso pattern di pop_log_lines()).
# La cattura vale sia per il client (scan/read/write/monitor) sia per i
# server simulati: e' una vista unica di TUTTO il traffico dell'app.
#
# Nota: pymodbus collassa frame identici consecutivi in "Repeating....";
# quelle righe non sono frame e vengono ignorate qui.


class _BusMonitorHandler(logging.Handler):
    """Handler sul logger 'pymodbus.logging': inoltra ogni messaggio a un
    sink (thread-safe) senza mai toccare la UI. Gira sul thread che ha
    prodotto il frame (client sincrono, loop del server, thread worker)."""

    def __init__(self, sink):
        super().__init__(level=logging.DEBUG)
        self._sink = sink

    def emit(self, record):
        try:
            self._sink(record.getMessage())
        except Exception:
            # un handler di logging non deve mai propagare eccezioni
            pass


class BusMonitor:
    """
    Cattura il traffico Modbus grezzo (frame TX/RX in esadecimale) leggendo
    il logging DEBUG di pymodbus. start() alza il logger 'pymodbus.logging'
    a DEBUG e aggancia l'handler; stop() rimuove l'handler e ripristina il
    livello precedente (cosi' fuori dalla cattura non c'e' overhead).
    """

    _LOGGER_NAME = "pymodbus.logging"

    def __init__(self, max_frames=5000):
        self._lock = threading.Lock()
        self._frames = deque(maxlen=max_frames)
        self._logger = logging.getLogger(self._LOGGER_NAME)
        self._handler = None
        self._prev_level = None
        self._prev_propagate = None
        self._capturing = False

        # Accumulatore per coalescere i chunk di recv del client sincrono in
        # un unico frame RX: il client puo' leggere una risposta in piu'
        # letture socket successive; le uniamo e le emettiamo come un frame
        # solo (flush alla prossima send o al prossimo pop_frames).
        self._rx_accum = bytearray()

    # ----------------------------------------------------------

    def start(self):

        if self._capturing:
            return

        # salva e forza DEBUG: transport_dump() di pymodbus logga i frame
        # solo se il logger e' abilitato per DEBUG.
        self._prev_level = self._logger.level
        self._logger.setLevel(logging.DEBUG)

        # BUGFIX (spam su stderr): alzando il logger a DEBUG, ogni frame veniva
        # propagato anche al root logger. Se l'applicazione (o una qualsiasi
        # libreria importata) ha un handler sul root, avviare la cattura
        # riversava TUTTO il traffico Modbus anche sulla console. Durante la
        # cattura i frame interessano solo a noi: sospendiamo la propagazione e
        # la ripristiniamo esattamente com'era allo stop.
        self._prev_propagate = self._logger.propagate
        self._logger.propagate = False

        self._handler = _BusMonitorHandler(self._ingest)
        self._logger.addHandler(self._handler)
        self._capturing = True

    def stop(self):

        if not self._capturing:
            return

        if self._handler is not None:
            self._logger.removeHandler(self._handler)
            self._handler = None

        if self._prev_level is not None:
            self._logger.setLevel(self._prev_level)
            self._prev_level = None

        if self._prev_propagate is not None:
            self._logger.propagate = self._prev_propagate
            self._prev_propagate = None

        self._capturing = False

    def is_capturing(self):
        return self._capturing

    # ----------------------------------------------------------

    def _ingest(self, message):
        # Sorgente: server asincrono (pymodbus logga i frame del transport).
        # Prospettiva "server": recv = richiesta ricevuta, send = risposta.

        if message.startswith("send:"):
            direction = "TX"
            hex_part = message[len("send:"):]

        elif message.startswith("recv:"):
            direction = "RX"
            body = message[len("recv:"):]
            # scarta la coda "extra data: ..." (di norma vuota)
            idx = body.find("extra data:")
            hex_part = body[:idx] if idx != -1 else body

        else:
            # non e' un frame (es. "Repeating...." o altro messaggio debug)
            return

        raw = self._parse_hex(hex_part)

        if raw is None:
            return

        with self._lock:
            self._frames.append(self._make_frame("SRV", direction, raw))

    # ----------------------------------------------------------
    # CLIENT SINCRONO: intercetta i byte reali su send()/recv()
    # ----------------------------------------------------------

    def wrap_client(self, client):
        """
        Avvolge send()/recv() di un client pymodbus sincrono per copiarne i
        byte grezzi nel buffer. Il transport sincrono NON passa dal logging
        DEBUG di pymodbus, quindi questa e' l'unica via per vedere il
        traffico verso un device reale. Idempotente e sicura: i wrapper
        chiamano sempre l'originale e registrano solo se la cattura e'
        attiva, cosi' non serve rimuoverli quando si ferma il monitor.
        """

        if client is None or getattr(client, "_busmon_wrapped", False):
            return

        monitor = self

        # RX: il TransactionManager legge la risposta via client.recv(None),
        # risolto dinamicamente sull'oggetto client -> basta avvolgere qui.
        orig_recv = client.recv

        def recv_wrap(size, *args, **kwargs):
            data = orig_recv(size, *args, **kwargs)
            if monitor._capturing and data:
                monitor._record_client("RX", bytes(data))
            return data

        client.recv = recv_wrap

        # TX: pdu_send() chiama self.low_level_send(packet, addr=...) sul
        # TransactionManager. Quell'attributo e' uno SNAPSHOT di client.send
        # preso alla costruzione del client, quindi riassegnare client.send
        # NON verrebbe visto: bisogna avvolgere transaction.low_level_send.
        tm = getattr(client, "transaction", None)

        if tm is not None and hasattr(tm, "low_level_send"):

            orig_send = tm.low_level_send

            def send_wrap(packet, *args, **kwargs):
                result = orig_send(packet, *args, **kwargs)
                if monitor._capturing and packet:
                    monitor._record_client("TX", bytes(packet))
                return result

            tm.low_level_send = send_wrap

        client._busmon_wrapped = True

    def _record_client(self, direction, data):
        # Prospettiva "client": TX = richiesta inviata, RX = risposta.
        with self._lock:
            if direction == "TX":
                self._flush_rx_locked()  # chiude l'eventuale risposta precedente
                self._frames.append(self._make_frame("CLI", "TX", data))
            else:  # RX: accumula, sara' emesso come frame unico al flush
                self._rx_accum.extend(data)

    def _flush_rx_locked(self):
        if self._rx_accum:
            self._frames.append(self._make_frame("CLI", "RX", bytes(self._rx_accum)))
            self._rx_accum = bytearray()

    # ----------------------------------------------------------

    def _make_frame(self, source, direction, raw):
        return {
            "time": time.strftime("%H:%M:%S"),
            "src": source,          # "CLI" (client) | "SRV" (server simulato)
            "dir": direction,       # "TX" (inviato) | "RX" (ricevuto)
            "bytes": len(raw),
            "info": self._describe(raw),
            "hex": self._format_hex(raw),
        }

    @staticmethod
    def _parse_hex(text):
        """'0x0 0x1 0xa' -> b'\\x00\\x01\\x0a'. Ritorna None se non e' hex."""

        tokens = text.split()

        if not tokens:
            return None

        out = bytearray()

        for tok in tokens:
            try:
                out.append(int(tok, 16) & 0xFF)  # accetta sia '0x1' sia '01'
            except ValueError:
                return None

        return bytes(out)

    @staticmethod
    def _format_hex(raw):
        return " ".join(f"{b:02X}" for b in raw)

    @staticmethod
    def _describe(raw):
        """Descrizione euristica del frame: distingue MBAP TCP da RTU ed
        estrae unit id e function code. Su TCP il protocol id (byte 2-3) e'
        0 e il campo length (byte 4-5) vale len-6. Segnala le risposte di
        eccezione (bit alto del function code)."""

        n = len(raw)

        if n >= 8 and raw[2] == 0 and raw[3] == 0 and ((raw[4] << 8) | raw[5]) == n - 6:
            unit, func, kind = raw[6], raw[7], "TCP"
        elif n >= 4:
            unit, func, kind = raw[0], raw[1], "RTU"
        else:
            return "-"

        exc = " EXC" if func & 0x80 else ""
        return f"{kind} u{unit} FC{func & 0x7F:02d}{exc}"

    # ----------------------------------------------------------

    def pop_frames(self):
        """Ritorna e svuota i frame accumulati dall'ultima chiamata. Chiude
        anche l'eventuale risposta RX ancora in accumulo (a poll di ~200ms
        la transazione e' completata da un pezzo)."""

        with self._lock:
            self._flush_rx_locked()
            frames = list(self._frames)
            self._frames.clear()

        return frames

    def clear(self):
        with self._lock:
            self._frames.clear()
            self._rx_accum = bytearray()


# ==================================================================
# CONVERSIONI: INT/UINT/FLOAT 32 e 64 bit, STRINGHE ASCII
# ==================================================================
#
# Un registro Modbus è a 16 bit. Per un valore a 32 bit servono 2 registri
# consecutivi, per uno a 64 bit ne servono 4. L'ordine con cui vanno
# combinati NON è standardizzato: dipende dal produttore del device. Ci sono
# due assi indipendenti:
#   - WORD ORDER: quale registro (16 bit) viene per primo (word alta o bassa)
#   - BYTE ORDER: dentro ogni registro, l'ordine dei suoi 2 byte
#
# Le quattro combinazioni classiche (quelle di tutti i client Modbus) per un
# valore a 32 bit con byte A(MSB) B C D(LSB):
#   ABCD  -> big-endian "puro"      (word alta prima, byte non scambiati)
#   CDAB  -> word swap              (word bassa prima, byte non scambiati)
#   BADC  -> byte swap              (word alta prima, byte scambiati)
#   DCBA  -> little-endian "puro"   (word bassa prima, byte scambiati)
#
# Gli stessi due assi (word order + byte swap) si applicano identici ai 64
# bit. Per retrocompatibilità accettiamo anche i vecchi codici "big"
# (== ABCD) e "little" (== CDAB), usati prima che esistesse il byte swap.


# Mappa un codice d'ordine ai due assi (word_order, byte_swap).
_ORDER_ALIASES = {
    "big": "ABCD",     # legacy: solo word order big, nessun byte swap
    "little": "CDAB",  # legacy: solo word order little, nessun byte swap
}


def _order_to_word_byte(order):
    """Ritorna (word_order, byte_swap) per un codice ABCD/BADC/CDAB/DCBA
    (o gli alias legacy big/little)."""

    # BUGFIX (alias legacy case-sensitive): il lookup negli alias avveniva
    # PRIMA dell'upper(), quindi "big" funzionava e "BIG" sollevava ValueError
    # — cioe' lo stesso codice d'ordine passava o falliva a seconda di come era
    # scritto. Normalizziamo prima di cercare.
    order = str(order).strip()
    order = _ORDER_ALIASES.get(order.lower(), order).upper()

    if order not in ("ABCD", "BADC", "CDAB", "DCBA"):
        raise ValueError(tr("Ordine byte/word non valido: {0!r}").format(order))

    word_order = "big" if order in ("ABCD", "BADC") else "little"
    byte_swap = order in ("BADC", "DCBA")

    return word_order, byte_swap


def _registers_to_be_bytes(registers, word_order, byte_swap):
    """Registri (16 bit) -> stringa di byte big-endian canonica, applicando
    word order e byte swap. Il risultato è pronto per struct.unpack('>...')."""

    regs = list(registers)

    if word_order == "little":
        regs = regs[::-1]

    out = bytearray()

    for reg in regs:
        hi = (reg >> 8) & 0xFF
        lo = reg & 0xFF
        if byte_swap:
            out += bytes([lo, hi])
        else:
            out += bytes([hi, lo])

    return bytes(out)


def _be_bytes_to_registers(data, word_order, byte_swap):
    """Inverso di _registers_to_be_bytes: stringa big-endian canonica (lunga
    un multiplo di 2 byte) -> lista di registri, applicando word order e byte
    swap."""

    regs = []

    for i in range(0, len(data), 2):
        hi, lo = data[i], data[i + 1]
        if byte_swap:
            hi, lo = lo, hi
        regs.append((hi << 8) | lo)

    if word_order == "little":
        regs = regs[::-1]

    return regs


def _registers_to_number(registers, order, n_regs, fmt):
    """Helper comune: prende i primi n_regs registri, li riordina secondo
    'order' e li interpreta con lo struct format 'fmt' (es. '>i', '>Q', '>d')."""

    if len(registers) < n_regs:
        raise ValueError(tr("Servono almeno {0} registri per questo tipo").format(n_regs))

    word_order, byte_swap = _order_to_word_byte(order)
    data = _registers_to_be_bytes(registers[:n_regs], word_order, byte_swap)

    return struct.unpack(fmt, data)[0]


# ------------------------------ 32 bit ------------------------------

def registers_to_uint32(registers, order="ABCD"):
    return _registers_to_number(registers, order, 2, ">I")


def registers_to_int32(registers, order="ABCD"):
    return _registers_to_number(registers, order, 2, ">i")


def registers_to_float32(registers, order="ABCD"):
    return _registers_to_number(registers, order, 2, ">f")


# ------------------------------ 64 bit ------------------------------

def registers_to_uint64(registers, order="ABCD"):
    return _registers_to_number(registers, order, 4, ">Q")


def registers_to_int64(registers, order="ABCD"):
    return _registers_to_number(registers, order, 4, ">q")


def registers_to_float64(registers, order="ABCD"):
    return _registers_to_number(registers, order, 4, ">d")


def registers_to_ascii(registers):
    """Converte una lista di registri in stringa ASCII (2 char per registro)."""

    chars = []

    for reg in registers:

        high_byte = (reg >> 8) & 0xFF
        low_byte = reg & 0xFF

        for byte in (high_byte, low_byte):

            if byte == 0:
                continue

            if 32 <= byte <= 126:
                chars.append(chr(byte))
            else:
                chars.append("·")

    return "".join(chars)


# ==================================================================
# CONVERSIONI INVERSE: valore "umano" -> lista di registri
# ==================================================================
#
# Usate per scrivere un valore tipizzato (INT16/INT32/INT64/FLOAT32/FLOAT64/
# stringa ASCII) traducendolo nella sequenza di registri a 16 bit che
# pymodbus si aspetta (write_registers FC16 / datastore del server).
# L'ordine byte/word segue le stesse convenzioni delle registers_to_* sopra.


def uint16_to_registers(value):
    """UINT16: singolo registro, range 0..65535."""

    value = int(value)

    if not (0 <= value <= 0xFFFF):
        raise ValueError("UINT16 fuori range (0..65535)")

    return [value]


def int16_to_registers(value):
    """INT16 con segno: singolo registro, range -32768..32767."""

    value = int(value)

    if not (-0x8000 <= value <= 0x7FFF):
        raise ValueError("INT16 fuori range (-32768..32767)")

    if value < 0:
        value += 0x10000  # complemento a due su 16 bit

    return [value]


def _number_to_registers(value, order, fmt):
    """Helper comune: impacchetta value con lo struct format big-endian 'fmt'
    e lo spezza in registri secondo 'order'."""

    word_order, byte_swap = _order_to_word_byte(order)
    data = struct.pack(fmt, value)

    return _be_bytes_to_registers(data, word_order, byte_swap)


# ------------------------------ 32 bit ------------------------------

def uint32_to_registers(value, order="ABCD"):
    """UINT32: 2 registri, range 0..4294967295."""

    value = int(value)

    if not (0 <= value <= 0xFFFFFFFF):
        raise ValueError("UINT32 fuori range (0..4294967295)")

    return _number_to_registers(value, order, ">I")


def int32_to_registers(value, order="ABCD"):
    """INT32 con segno: 2 registri, range -2147483648..2147483647."""

    value = int(value)

    if not (-0x80000000 <= value <= 0x7FFFFFFF):
        raise ValueError("INT32 fuori range (-2147483648..2147483647)")

    return _number_to_registers(value, order, ">i")


FLOAT32_MAX = struct.unpack(">f", b"\x7f\x7f\xff\xff")[0]


def float32_to_registers(value, order="ABCD"):
    """FLOAT32 (IEEE 754 singola precisione): 2 registri."""

    return _number_to_registers(float(value), order, ">f")


# ------------------------------ 64 bit ------------------------------

def uint64_to_registers(value, order="ABCD"):
    """UINT64: 4 registri, range 0..18446744073709551615."""

    value = int(value)

    if not (0 <= value <= 0xFFFFFFFFFFFFFFFF):
        raise ValueError("UINT64 fuori range (0..18446744073709551615)")

    return _number_to_registers(value, order, ">Q")


def int64_to_registers(value, order="ABCD"):
    """INT64 con segno: 4 registri."""

    value = int(value)

    if not (-0x8000000000000000 <= value <= 0x7FFFFFFFFFFFFFFF):
        raise ValueError(tr("INT64 fuori range (-9.22e18..9.22e18)"))

    return _number_to_registers(value, order, ">q")


def float64_to_registers(value, order="ABCD"):
    """FLOAT64 (IEEE 754 doppia precisione): 4 registri."""

    return _number_to_registers(float(value), order, ">d")


def ascii_to_registers(text):
    """
    Converte una stringa ASCII in una lista di registri (2 char per
    registro, byte alto = primo carattere). Se la stringa ha lunghezza
    dispari, l'ultimo byte viene riempito con 0.
    """

    data = text.encode("ascii", errors="replace")

    if len(data) % 2 != 0:
        data += b"\x00"

    registers = []

    for i in range(0, len(data), 2):
        registers.append((data[i] << 8) | data[i + 1])

    return registers

# ==================================================================
# PIANIFICAZIONE DELLE LETTURE A BLOCCHI (coalescing)
# ==================================================================
#
# Il Monitor leggeva un registro per riga, con una transazione Modbus
# ciascuna: 8 righe = 8 round-trip. Su RTU a 9600 baud una transazione costa
# 15-25 ms fra frame, turnaround e silent interval, quindi 8 righe erano
# ~200 ms di bus per ciclo — e un intervallo di polling a 100 ms era una
# promessa che il bus non poteva mantenere, in silenzio.
#
# Qui gli indirizzi da leggere vengono fusi in blocchi contigui, con due
# regole:
#
#   * si TOLLERANO i buchi. Se fra il registro 10 e il 14 ci sono tre
#     indirizzi che non servono, li leggiamo lo stesso: 3 registri inutili
#     costano ~1 ms sul filo, una seconda transazione ne costa 20. max_gap
#     e' esattamente questo compromesso.
#
#   * si SPEZZA ai limiti di protocollo: 125 registri per lettura (FC03/FC04),
#     2000 bit per le coils/discrete (FC01/FC02).
#
# Nota sui buchi: leggere registri non richiesti e' quasi sempre innocuo, ma
# "quasi". Certi dispositivi rispondono ILLEGAL_DATA_ADDRESS se il blocco
# sconfina in un'area non mappata, e pochissimi hanno registri con effetti
# collaterali in lettura. Per questo max_gap e' un parametro e non una
# costante: con un dispositivo permaloso lo si porta a 0 e si torna al
# comportamento "una lettura per indirizzo".

MAX_REGISTERS_PER_READ = 125   # limite del protocollo per FC03/FC04
MAX_BITS_PER_READ = 2000       # limite del protocollo per FC01/FC02


def plan_read_spans(spans, max_gap=8, max_count=MAX_REGISTERS_PER_READ):
    """
    Come plan_read_blocks, ma per valori larghi piu' di un indirizzo: spans e'
    una lista di (start, width), per esempio (10, 2) per un FLOAT32 a 10-11.
    Un valore non viene mai spezzato fra due letture: se non ci sta, apre un
    blocco nuovo. Ritorna [(start, count), ...].

    >>> plan_read_spans([(0, 2), (2, 2), (10, 4), (100, 1)])
    [(0, 14), (100, 1)]
    """
    blocks = []
    for start, width in sorted({(int(s), max(1, int(w))) for s, w in spans}):
        end = start + width
        if blocks:
            block_start, block_end = blocks[-1]
            if start - block_end <= max_gap and max(end, block_end) - block_start <= max_count:
                blocks[-1] = (block_start, max(end, block_end))
                continue
        blocks.append((start, end))
    return [(start, end - start) for start, end in blocks]


def plan_read_blocks(addresses, max_gap=8, max_count=MAX_REGISTERS_PER_READ):
    """
    Fonde una lista di indirizzi in una lista di blocchi (start, count).

    max_gap: numero massimo di indirizzi NON richiesti che accettiamo di
             leggere pur di non aprire una seconda transazione. max_gap=0
             produce un blocco per ogni gruppo di indirizzi perfettamente
             contigui.
    max_count: dimensione massima di un blocco (limite di protocollo).

    >>> plan_read_blocks([0, 1, 2, 10, 11, 40])
    [(0, 12), (40, 1)]
    """

    unique = sorted(set(int(a) for a in addresses))

    if not unique:
        return []

    max_count = max(1, int(max_count))

    blocks = []
    start = prev = unique[0]

    for addr in unique[1:]:

        gap = addr - prev - 1          # indirizzi inutili fra prev e addr
        span = addr - start + 1        # quanto sarebbe lungo il blocco esteso

        if gap <= max_gap and span <= max_count:
            prev = addr
            continue

        blocks.append((start, prev - start + 1))
        start = prev = addr

    blocks.append((start, prev - start + 1))

    return blocks
