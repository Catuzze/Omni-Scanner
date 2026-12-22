"""BACnet/IP (dalla 7.0): il client.

Il protocollo lo fa BACpypes3 (licenza MIT), che lavora con asyncio. L'app
lavora a thread, come per Modbus: BacnetEngine tiene un event loop in un
thread suo (LoopThread) e offre metodi sincroni che i worker della UI
chiamano; ogni metodo manda una coroutine al loop e ne aspetta il risultato.

Due tipi di rete:
  * BACnet/IP vera: la scheda di rete scelta (IP/prefisso, per il broadcast)
    e la porta UDP, di solito 47808. Con un BBMD si entra come Foreign
    Device e si vedono anche le altre sottoreti.
  * rete virtuale (Demo e prove): dispositivi simulati nello stesso
    processo, senza porte (bacpypes3.vlan). Il Who-Is in broadcast funziona
    come su una rete vera.

I dispositivi si indicano con l'istanza (device,1001): l'indirizzo lo
ricorda il motore dall'I-Am.
"""
import asyncio
import ipaddress
import itertools
import math
import os
import random
import socket
import threading
import time
from concurrent.futures import TimeoutError as FutureTimeout

from bacpypes3.apdu import (
    AbortPDU, AcknowledgeAlarmRequest, AtomicReadFileRequest, AtomicWriteFileRequest, ConfirmedRequestPDU,
    CreateObjectRequest, DeleteObjectRequest, DeviceCommunicationControlRequest, ErrorPDU, ErrorRejectAbortNack,
    GetAlarmSummaryRequest, GetEventInformationRequest, ReadPropertyACK, ReadPropertyMultipleACK,
    ReadPropertyMultipleRequest, ReadPropertyRequest, ReadRangeRequest, ReinitializeDeviceRequest, RejectPDU,
    SimpleAckPDU, TimeSynchronizationRequest, UnconfirmedRequestPDU, UTCTimeSynchronizationRequest,
    WritePropertyMultipleRequest,
)
from bacpypes3.app import Application
from bacpypes3.basetypes import (
    AtomicReadFileRequestAccessMethodChoice, AtomicReadFileRequestAccessMethodChoiceRecordAccess,
    AtomicReadFileRequestAccessMethodChoiceStreamAccess, AtomicWriteFileRequestAccessMethodChoice,
    AtomicWriteFileRequestAccessMethodChoiceStreamAccess, CreateObjectRequestObjectSpecifier, DailySchedule,
    DateTime, DeviceAddress, Destination, ErrorCode, ErrorType, LogMultipleRecord, LogRecord, PriorityValue,
    PropertyIdentifier, PropertyReference, PropertyValue, Range, RangeByPosition, ReadAccessSpecification, Recipient,
    SpecialEvent, CalendarEntry, TimeStamp, WriteAccessSpecification,
)
from bacpypes3.constructeddata import (
    Any as AnyValue, AnyAtomic, Array, ArrayOf, Choice, List as BacList, ListOf, Sequence, SequenceOf,
)
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.ipv4 import IPv4DatagramProtocol
from bacpypes3.pdu import Address, GlobalBroadcast, LocalBroadcast
from bacpypes3.primitivedata import (
    Atomic, BitString, Boolean, CharacterString, Date, Double, Enumerated, Integer, Null, ObjectIdentifier, ObjectType,
    OctetString, Real, TagClass, Time, Unsigned,
)
from bacpypes3.vendor import get_vendor_info
from bacpypes3.vlan import VirtualNetwork

from . import bacnet_data as bd
from . import bacnet_vendor
from .edizione import NAME
from .i18n import N_, tr

BACNET_PORT = 47808
# Istanza del client: la piu' alta valida (4194303 e' "non configurato"),
# lontana da quelle dei dispositivi veri.
CLIENT_INSTANCE = 4194302
DEFAULT_TIMEOUT_S = 2.0
# MS/TP: una richiesta aspetta il token, la risposta il giro dopo; a 9600 baud anche secondi
MSTP_TIMEOUT_S = 6.0
WHO_IS_WAIT_S = 3.0
# Oggetti per ReadPropertyMultiple: si dimezza da solo se la risposta non ci sta.
RPM_CHUNK = 16
MAX_OBJECTS = 50000             # 7.18.4: oltre, l'elenco degli oggetti letto uno alla volta si rifiuta
COV_LIFETIME_S = 300
# 7.6.1: dopo l'iscrizione COV il dispositivo deve mandare subito una notifica
# con il valore; se in questo tempo non arriva, si legge il valore ogni tanto
COV_FIRST_S = 10.0

OBJECT_ABBREV = {
    "analog-input": "AI", "analog-output": "AO", "analog-value": "AV",
    "binary-input": "BI", "binary-output": "BO", "binary-value": "BV",
    "multi-state-input": "MSI", "multi-state-output": "MSO", "multi-state-value": "MSV",
    "device": "DEV", "network-port": "NP", "schedule": "SCH", "calendar": "CAL", "trend-log": "TL",
    "trend-log-multiple": "TLM", "notification-class": "NC", "loop": "LOOP", "file": "FILE",
    "program": "PRG", "accumulator": "ACC", "pulse-converter": "PC", "integer-value": "IV",
    "positive-integer-value": "PIV", "large-analog-value": "LAV", "character-string-value": "CSV",
    "date-value": "DV", "time-value": "TV", "datetime-value": "DTV", "structured-view": "SV",
    "event-enrollment": "EE", "averaging": "AVG", "command": "CMD", "group": "GRP",
    "lighting-output": "LO", "binary-lighting-output": "BLO", "timer": "TMR", "staging": "STG",
}
# Tipi con valore da mostrare nell'elenco (gli altri hanno solo il nome).
VALUE_TYPES = {
    "analog-input", "analog-output", "analog-value", "binary-input", "binary-output", "binary-value",
    "multi-state-input", "multi-state-output", "multi-state-value", "integer-value",
    "positive-integer-value", "large-analog-value", "character-string-value", "accumulator",
    "pulse-converter", "loop", "lighting-output", "binary-lighting-output",
}
# Tipi senza present-value con un dato da mostrare nella colonna del valore.
EXTRA_VALUE = {"trend-log": "record-count", "trend-log-multiple": "record-count", "file": "file-size",
               "notification-class": "notification-class", "schedule": "present-value", "calendar": "present-value"}
# Proprieta' lette per ogni oggetto dell'elenco.
SUMMARY_PROPERTIES = ("object-name", "present-value", "status-flags", "units", "state-text",
                      "active-text", "inactive-text", "description")
DEVICE_PROPERTIES = ("object-name", "vendor-name", "vendor-identifier", "model-name", "firmware-revision",
                     "application-software-version", "description", "location", "protocol-revision",
                     "max-apdu-length-accepted", "segmentation-supported")
# Unita' di misura BACnet -> simbolo da mostrare (le altre col nome BACnet).
UNIT_SYMBOLS = {
    "degrees-celsius": "°C", "degrees-fahrenheit": "°F", "degrees-kelvin": "K", "delta-degrees-kelvin": "K",
    "percent": "%", "percent-relative-humidity": N_("%UR"), "parts-per-million": "ppm", "parts-per-billion": "ppb",
    "bars": "bar", "millibars": "mbar", "pascals": "Pa", "kilopascals": "kPa", "hectopascals": "hPa",
    "watts": "W", "kilowatts": "kW", "megawatts": "MW", "watt-hours": "Wh", "kilowatt-hours": "kWh",
    "megawatt-hours": "MWh", "volt-amperes": "VA", "kilovolt-amperes": "kVA", "volt-amperes-reactive": "var",
    "kilovolt-amperes-reactive": "kvar", "volts": "V", "kilovolts": "kV", "millivolts": "mV", "amperes": "A",
    "milliamperes": "mA", "hertz": "Hz", "power-factor": "", "no-units": "", "seconds": "s", "minutes": "min",
    "hours": "h", "days": "d", "milliseconds": "ms", "liters": "l", "cubic-meters": "m³",
    "cubic-meters-per-hour": "m³/h", "liters-per-second": "l/s", "liters-per-hour": "l/h",
    "cubic-meters-per-second": "m³/s", "meters-per-second": "m/s", "revolutions-per-minute": "rpm",
    "luxes": "lx", "meters": "m", "millimeters": "mm", "kilograms": "kg", "kilowatt-hours-per-square-meter": "kWh/m²",
    # 7.22: unita' delle UTA viste su un impianto vero ("kilojoules-per-kilogram" occupava mezza riga)
    "joules": "J", "kilojoules": "kJ", "megajoules": "MJ", "kilojoules-per-kilogram": "kJ/kg",
    "kilojoules-per-kilogram-dry-air": "kJ/kg", "grams-of-water-per-kilogram-dry-air": "g/kg",
    "liters-per-minute": "l/min", "cubic-meters-per-minute": "m³/min", "cubic-feet-per-minute": "cfm",
    "kilograms-per-hour": "kg/h", "kilograms-per-second": "kg/s", "watts-per-square-meter": "W/m²",
    "ohms": "Ω", "kilohms": "kΩ", "micrograms-per-cubic-meter": "µg/m³", "delta-degrees-fahrenheit": "°F",
    "decibels": "dB", "degrees-celsius-per-hour": "°C/h", "degrees-celsius-per-minute": "°C/min",
    "percent-per-second": "%/s", "millimeters-of-water": "mmH2O", "centimeters-of-water": "cmH2O",
}


def format_units(units):
    """EngineeringUnits -> simbolo (°C, kWh...), '' se senza unita'."""
    if units is None:
        return ""
    name = str(units)
    return tr(UNIT_SYMBOLS.get(name, name))


PRIORITY_NAMES = {
    1: "Manual-Life Safety", 2: "Automatic-Life Safety", 5: "Critical Equipment Control",
    6: "Minimum On/Off", 8: "Manual Operator", 16: N_("la più bassa"),
}

# Errori, rifiuti e interruzioni piu' comuni, detti in italiano.
ERROR_CODES = {
    "unknown-object": N_("oggetto inesistente"),
    "unknown-property": N_("proprietà inesistente"),
    "write-access-denied": N_("scrittura non permessa"),
    "read-access-denied": N_("lettura non permessa"),
    "value-out-of-range": N_("valore fuori scala"),
    "invalid-data-type": N_("tipo di dato non accettato"),
    "invalid-array-index": N_("indice fuori dall'array"),
    "property-is-not-an-array": N_("la proprietà non è un array"),
    "service-request-denied": N_("richiesta rifiutata dal dispositivo"),
    "password-failure": N_("password sbagliata"),
    "optional-functionality-not-supported": N_("funzione non supportata"),
    "unsupported-object-type": N_("tipo di oggetto non supportato"),
    "not-cov-property": N_("COV non disponibile per questa proprietà"),
    "cov-subscription-failed": N_("iscrizione COV non riuscita"),
    "no-space-to-add-list-element": N_("nessuno spazio per un'altra iscrizione"),
    "configuration-in-progress": N_("configurazione in corso"),
    "device-busy": N_("dispositivo occupato"),
    "invalid-time-stamp": N_("l'allarme è cambiato: rileggilo e riprova"),
    "invalid-event-state": N_("stato dell'allarme diverso da quello da riconoscere"),
    "object-deletion-not-permitted": N_("l'oggetto non si può eliminare"),
    "object-identifier-already-exists": N_("esiste già un oggetto con questo numero"),
    "dynamic-creation-not-supported": N_("il dispositivo non crea oggetti dall'esterno"),
    "file-access-denied": N_("file non accessibile"),
    "invalid-file-access-method": N_("metodo di accesso al file non accettato"),
    "invalid-file-start-position": N_("posizione nel file non valida"),
    "communication-disabled": N_("comunicazione disattivata (DeviceCommunicationControl)"),
    "property-is-not-a-list": N_("la proprietà non è una lista"),
    "datatype-not-supported": N_("tipo di dato non supportato"),
    "no-alarm-configured": N_("nessun allarme configurato"),
    "log-buffer-full": N_("memoria del registro piena"),
    "operational-problem": N_("problema interno del dispositivo"),
    "other": N_("errore generico"),
}
REJECT_REASONS = {
    "unrecognized-service": N_("servizio non supportato dal dispositivo"),
    "buffer-overflow": N_("richiesta troppo lunga per il dispositivo"),
    "invalid-parameter-data-type": N_("tipo di dato non accettato"),
    "parameter-out-of-range": N_("parametro fuori scala"),
    "missing-required-parameter": N_("manca un parametro"),
    "undefined-enumeration": N_("valore non previsto dal dispositivo"),
}
ABORT_REASONS = {
    "no-response": N_("il dispositivo non ha risposto"),
    "segmentation-not-supported": N_("risposta troppo lunga e il dispositivo non la divide in segmenti"),
    "buffer-overflow": N_("risposta troppo lunga per il dispositivo"),
    "apdu-too-long": N_("risposta troppo lunga per il dispositivo"),
    "out-of-resources": N_("dispositivo senza risorse"),
    "application-exceeded-reply-time": N_("il dispositivo ha risposto troppo tardi"),
    "preempted-by-higher-priority-task": N_("richiesta interrotta dal dispositivo"),
}
# Una risposta troppo grande: la richiesta si divide e si riprova.
TOO_BIG = {"segmentation-not-supported", "buffer-overflow", "apdu-too-long"}


class BacnetError(Exception):
    """category: "timeout" | "error" | "reject" | "abort" | "value" | "connection"."""

    def __init__(self, category, message, reason=""):
        self.category = category
        self.message = message
        self.reason = reason          # nome BACnet (unknown-object, segmentation-not-supported...)
        super().__init__(message)


def _translate(exc):
    if isinstance(exc, BacnetError):
        return exc
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, FutureTimeout)):
        return BacnetError("timeout", tr("il dispositivo non ha risposto"), "timeout")
    if isinstance(exc, ErrorPDU):
        source = getattr(exc, "errorType", None) or exc        # WritePropertyMultiple: errorType
        code = str(getattr(source, "errorCode", "") or "")
        klass = str(getattr(source, "errorClass", "") or "")
        text = tr(ERROR_CODES.get(code, code or N_("errore")))
        return BacnetError("error", f"{text} ({klass}: {code})" if klass else text, code)
    if isinstance(exc, RejectPDU):
        reason = str(getattr(exc, "apduAbortRejectReason", "") or "")
        text = tr(REJECT_REASONS.get(reason, N_("richiesta rifiutata")))
        return BacnetError("reject", f"{text} (reject: {reason})", reason)
    if isinstance(exc, AbortPDU):
        reason = str(getattr(exc, "apduAbortRejectReason", "") or "")
        if reason == "no-response":
            return BacnetError("timeout", tr("il dispositivo non ha risposto"), reason)
        text = tr(ABORT_REASONS.get(reason, N_("richiesta interrotta")))
        return BacnetError("abort", f"{text} (abort: {reason})", reason)
    if isinstance(exc, OSError):
        return BacnetError("connection", tr("errore di rete ({0})").format(exc))
    if isinstance(exc, (ValueError, TypeError)):
        return BacnetError("value", str(exc))
    return BacnetError("error", f"{type(exc).__name__}: {exc}")


# ------------------------------------------------------------------ valori
def object_text(oid):
    """(analog-input, 1) -> 'analog-input,1'."""
    return f"{oid[0]},{oid[1]}"


# 7.13.2: oggetti a stati (binari e multistato): nei grafici il valore resta fermo fino al
# cambio e cambia di colpo, a gradino, non in obliquo fra un campione e l'altro
DISCRETE_TYPES = frozenset((
    "binary-input", "binary-output", "binary-value", "binary-lighting-output",
    "multi-state-input", "multi-state-output", "multi-state-value",
))


def is_discrete(obj):
    """True per un oggetto (o un tipo, o un testo come 'binary-input,3' / 'BI 3') a stati."""
    if isinstance(obj, str) and obj in DISCRETE_TYPES:
        return True
    try:
        return str(_oid(obj)[0]) in DISCRETE_TYPES
    except (BacnetError, TypeError, ValueError, IndexError):
        return False


def object_short(oid):
    """(analog-input, 1) -> 'AI 1'."""
    kind = str(oid[0])
    return f"{OBJECT_ABBREV.get(kind, kind)} {oid[1]}"


def parse_object(text):
    """'analog-input,1', 'AI 1', 'ai:1' -> ObjectIdentifier. ValueError in italiano."""
    raw = str(text or "").strip()
    for sep in (",", ":", " "):
        if sep in raw:
            kind, _, number = raw.partition(sep)
            break
    else:
        raise ValueError(tr("oggetto \"{0}\": scrivere per esempio analog-input,1 oppure AI 1").format(raw))
    kind = kind.strip().lower()
    by_abbrev = {v.lower(): k for k, v in OBJECT_ABBREV.items()}
    kind = by_abbrev.get(kind, kind)
    try:
        return ObjectIdentifier(f"{kind},{int(number.strip())}")
    except Exception:
        raise ValueError(tr("oggetto \"{0}\" non valido").format(raw)) from None


def _oid(oid):
    """Oggetto gia' pronto o scritto come testo; un testo sbagliato diventa BacnetError."""
    if isinstance(oid, ObjectIdentifier):
        return oid
    try:
        return parse_object(oid)
    except ValueError as exc:
        raise BacnetError("value", str(exc)) from None


def _float_text(value):
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        return str(value)
    return f"{value:.7g}"


class PropertyError(ErrorType):
    """Una proprieta' che il dispositivo non ha dato, con il motivo in italiano
    (anche per interruzioni e rifiuti, che un ErrorType non sa dire)."""

    def __init__(self, message, code="other"):
        try:
            ErrorCode(code)
        except Exception:
            code = "other"
        super().__init__(errorClass="property", errorCode=code)
        self.message = message


class RawValue:
    """Un valore che BACpypes3 non sa leggere perche' non ne conosce il tipo:
    proprieta' proprietarie del costruttore, oggetti di tipo proprietario,
    proprieta' di revisioni dello standard piu' nuove della libreria, o un
    dispositivo che manda un tipo diverso da quello atteso. I dati si leggono
    tag per tag: numeri, testi, date, oggetti si vedono come sono; i dati con
    tag di contesto restano in esadecimale, con il numero del tag."""

    def __init__(self, parts):
        self.parts = parts          # [Atomic | ("ctx", numero, bytes) | ("group", numero, [parti])]

    @classmethod
    def from_any(cls, value):
        tags = list(getattr(getattr(value, "tagList", None), "tagList", None) or [])
        # il campo della risposta ([3] in ReadProperty, [4] in ReadPropertyMultiple) avvolge il valore
        context = getattr(value, "_context", None)
        if (context is not None and len(tags) >= 2 and tags[0].tag_class == TagClass.opening
                and tags[-1].tag_class == TagClass.closing and tags[0].tag_number == context):
            tags = tags[1:-1]
        parts, stack, current = [], [], None
        current = parts
        for tag in tags:
            if tag.tag_class == TagClass.application:
                try:
                    current.append(tag.app_to_object())
                except Exception:
                    current.append(("ctx", int(tag.tag_number), bytes(tag.tag_data or b"")))
            elif tag.tag_class == TagClass.context:
                current.append(("ctx", int(tag.tag_number), bytes(tag.tag_data or b"")))
            elif tag.tag_class == TagClass.opening:
                group = ("group", int(tag.tag_number), [])
                current.append(group)
                stack.append(current)
                current = group[2]
            elif tag.tag_class == TagClass.closing:
                current = stack.pop() if stack else parts
        return cls(parts)

    @property
    def single(self):
        """Il valore, se e' uno solo e con un tipo (un numero, un testo...)."""
        if len(self.parts) == 1 and not _raw_piece(self.parts[0]):
            return self.parts[0]
        return None


def _raw_piece(part):
    """Un pezzo senza tipo ("ctx" o "group"), non un valore. 7.22: un identificatore di oggetto e'
    anche lui una tupla (di due elementi) e veniva preso per un pezzo: IndexError a ogni apertura
    di un oggetto con una proprieta' proprietaria che ne contiene uno (log dell'utente, 7.21)."""
    return isinstance(part, tuple) and not isinstance(part, Atomic)


def _raw_part(part):
    if _raw_piece(part):
        if part[0] == "ctx":
            return f"[{part[1]}] {part[2].hex(' ') if part[2] else '—'}"
        return f"[{part[1]}] {{" + ", ".join(_raw_part(p) for p in part[2]) + "}"
    return format_value(part)


def property_label(name, vendor_id=None):
    """Il nome da mostrare: le proprieta' senza nome sono numeri (512 e oltre
    sono del costruttore). Con il vendor ID del dispositivo il nome del costruttore,
    se e' nell'elenco (core/bacnet_vendor.py): "User designation (3000)"."""
    name = str(name)
    if name.isdigit():
        if int(name) >= 512:
            known = bacnet_vendor.property_name(vendor_id, name) if vendor_id is not None else ""
            return f"{known} ({name})" if known else tr("proprietaria {0}").format(name)
        return tr("proprietà {0}").format(name)
    return name


def format_full(value):
    """Il valore intero, per copiarlo o leggerlo tutto: gli elenchi un
    elemento per riga, con la posizione (da 1, come negli array BACnet)."""
    if isinstance(value, RawValue) and len(value.parts) > 1:
        return "\n".join(f"[{i}] {_raw_part(p)}" for i, p in enumerate(value.parts, start=1))
    if isinstance(value, (Array, BacList, list)) and not isinstance(value, (str, bytes)):
        items = list(value)
        if len(items) > 1 and not all(isinstance(v, PriorityValue) for v in items):
            return "\n".join(f"[{i}] {format_value(v, limit=None)}" for i, v in enumerate(items, start=1))
    return format_value(value, limit=None)


def format_value(value, limit=12):
    """Un valore BACnet come testo, per la tabella e il log. limit: quanti
    elementi di un elenco (None = tutti)."""
    if value is None:
        return "—"
    if isinstance(value, PropertyError):
        return tr("errore: {0}").format(value.message)
    if isinstance(value, ErrorType):
        code = str(value.errorCode)
        return tr("errore: {0}").format(tr(ERROR_CODES.get(code, code)))
    if isinstance(value, RawValue):
        parts = value.parts if limit is None else value.parts[:limit]
        shown = [_raw_part(p) for p in parts]
        if len(value.parts) == 1:
            return shown[0]
        more = f", … ({len(value.parts)})" if limit is not None and len(value.parts) > limit else ""
        return "[" + ", ".join(shown) + more + "]"
    if isinstance(value, ErrorRejectAbortNack):
        return tr("errore: {0}").format(_translate(value).message)
    if isinstance(value, AnyAtomic):
        return bd.atomic_text(value)
    if isinstance(value, DateTime):
        return bd.datetime_text(value)
    if isinstance(value, TimeStamp):
        return bd.timestamp_text(value) or tr("mai")
    if isinstance(value, CalendarEntry):
        return bd.calendar_entry(value)["text"]
    if isinstance(value, Date):
        return bd.date_text(value)
    if isinstance(value, Time):
        return bd.time_text(value, seconds=True)
    if isinstance(value, ObjectIdentifier) or (isinstance(value, tuple) and len(value) == 2
                                               and isinstance(value[0], ObjectType)):
        return object_text(value)
    if isinstance(value, Boolean) or isinstance(value, bool):
        return tr("sì") if bool(value) else "no"
    if isinstance(value, (Real, Double)) or isinstance(value, float):
        return _float_text(value)
    if isinstance(value, Enumerated):
        return str(value)
    if isinstance(value, (Unsigned, Integer)) or isinstance(value, int):
        return str(int(value))
    if isinstance(value, CharacterString) or isinstance(value, str):
        return str(value)
    if isinstance(value, Null):
        return "null"
    if isinstance(value, BitString):
        names = getattr(value, "_bitstring_names", None) or {}
        by_index = {i: n for n, i in names.items()}
        active = [by_index.get(i, str(i)) for i, bit in enumerate(value) if bit]
        return ", ".join(active) if active else "—"
    if isinstance(value, OctetString):
        if type(value).__name__ == "WeekNDay":
            return bd.weeknday_text(value)
        return bytes(value).hex(" ")
    if isinstance(value, PriorityValue):
        return _choice_text(value)
    if isinstance(value, Choice):
        return _choice_text(value)
    if isinstance(value, (Array, BacList, list)):
        items = list(value)
        if items and all(isinstance(v, PriorityValue) for v in items):
            used = [f"{i}: {_choice_text(v)}" for i, v in enumerate(items, start=1) if _choice_name(v) != "null"]
            return ", ".join(used) if used else tr("tutte libere")
        shown = [format_value(v) for v in (items if limit is None else items[:limit])]
        more = f", … ({len(items)})" if limit is not None and len(items) > limit else ""
        return "[" + ", ".join(shown) + more + "]"
    if isinstance(value, Sequence):
        parts = []
        for name in getattr(value, "_order", ()) or ():
            element = getattr(value, name, None)
            if element is not None:
                parts.append(f"{name}={format_value(element)}")
        return "{" + ", ".join(parts) + "}" if parts else str(value)
    return str(value)


def priority_slots(array):
    """I 16 livelli di un priority-array come testi ("" = libero), None se non lo e'. 7.22: anche
    quando arriva grezzo (RawValue: oggetti di tipo proprietario, o un tipo che la libreria non
    si aspetta): ogni livello e' un valore con il suo tag (Null = libero); prima la scheda non
    mostrava l'array per quegli oggetti (segnalazione dell'utente)."""
    if array is None or isinstance(array, ErrorType):
        return None
    if isinstance(array, RawValue):
        slots = ["" if isinstance(part, Null) else format_value(RawValue([part])) for part in array.parts]
    else:
        try:
            items = list(array)
        except TypeError:
            return None
        slots = []
        for item in items:
            choice = getattr(item, "_choice", None)
            slots.append("" if choice in (None, "null") else format_value(getattr(item, choice, None)))
    return slots if len(slots) == 16 else None


def _choice_name(value):
    return getattr(value, "_choice", None)


def _choice_text(value):
    name = _choice_name(value)
    if name is None:
        return str(value)
    if name == "null":
        return "null"
    return format_value(getattr(value, name, None))


def _cast(vendor_info, oid, prop, index, value):
    """Il valore di una risposta nel suo tipo; se il tipo non si conosce (o il
    dispositivo manda altro) i dati grezzi, invece di niente o di un errore
    che fa perdere tutta la risposta."""
    object_class = vendor_info.get_object_class(oid[0]) if vendor_info is not None else None
    property_type = object_class.get_property_type(prop) if object_class is not None else None
    if property_type is not None:
        if issubclass(property_type, Array):
            if index == 0:
                property_type = Unsigned
            elif index is not None:
                property_type = property_type._subtype
        try:
            return value.cast_out(property_type, null=issubclass(property_type, Atomic))
        except Exception:
            pass
    return RawValue.from_any(value)


# ------------------------------------------------------------------ loop
class LoopThread:
    """Un event loop asyncio in un thread suo: BACpypes3 vive li'."""

    def __init__(self, name="bacnet"):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def call(self, coro, timeout):
        """Esegue una coroutine nel loop e ne aspetta il risultato."""
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return future.result(timeout)
        except FutureTimeout:
            future.cancel()
            raise BacnetError("timeout", tr("il dispositivo non ha risposto"), "timeout") from None
        except BacnetError:
            raise
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:          # ErrorRejectAbortNack deriva da BaseException
            raise _translate(exc) from None

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def stop(self):
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=2)


def check_port(ip, port, can_share=False):
    """La porta UDP e' libera su questo IP? BACpypes3, con la porta occupata,
    riprova all'infinito senza dirlo: lo si controlla prima. can_share: il
    messaggio suggerisce anche la porta condivisa (il client, non il simulatore)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.bind((ip, int(port)))
    except OSError as exc:
        if can_share:
            raise BacnetError(
                "connection",
                tr("la porta UDP {0} su {1} è già usata da un altro programma (per esempio un altro client BACnet o un "
                   "supervisore): attiva «Condividi porta» nella barra, chiudilo oppure usare un'altra porta "
                   "({2})").format(port, ip, exc.strerror or exc)) from None
        raise BacnetError(
            "connection",
            tr("la porta UDP {0} su {1} è già usata da un altro programma (per esempio un altro client BACnet o un "
               "supervisore): chiudilo, oppure usa un'altra porta ({2})").format(port, ip, exc.strerror or exc)) from None
    finally:
        probe.close()


# ------------------------------------------------------------------ porta condivisa (7.6)
# Con "Condividi porta" l'app non tiene la 47808 tutta per se': la apre in
# condivisione (SO_REUSEADDR), solo per ricevere i broadcast, e parla con i
# dispositivi da una porta sua a caso, dove arrivano le risposte. Cosi' parte anche
# con un altro programma BACnet sulla 47808.
BVLL_BROADCASTS = (0x0B, 0x04)          # Original-Broadcast-NPDU, Forwarded-NPDU


def free_udp_port(ip):
    """Una porta UDP libera su questo IP, scelta dal sistema."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.bind((ip, 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


def shared_socket(port):
    """La presa sulla porta BACnet in condivisione con gli altri programmi, su
    tutte le schede. OSError se un altro programma la tiene in uso
    esclusivo (Windows: SO_EXCLUSIVEADDRUSE; Linux: senza SO_REUSEPORT)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if os.name != "nt" and hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", int(port)))
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise
    return sock


class SharedPortProtocol(IPv4DatagramProtocol):
    """I broadcast arrivati sulla porta condivisa passano al link layer dell'app
    come se fossero arrivati sulla sua presa. Solo i broadcast: un messaggio
    diretto alla 47808 e' per un altro programma, e i nostri Who-Is tornano
    indietro dalla porta dell'app (own)."""

    def __init__(self, server, own):
        super().__init__()
        self.server = server
        self.own = tuple(own)

    def connection_made(self, transport):
        self.destination = LocalBroadcast()

    def datagram_received(self, data, addr):
        if tuple(addr[:2]) == self.own or len(data) < 4 or data[0] != 0x81 or data[1] not in BVLL_BROADCASTS:
            return
        super().datagram_received(data, addr)


def parse_interface(text):
    """'192.168.1.10/24' -> IPv4Interface. ValueError in italiano."""
    raw = str(text or "").strip()
    if not raw:
        raise ValueError(tr("scegli la scheda di rete (indirizzo IP e prefisso, per esempio 192.168.1.10/24)"))
    try:
        interface = ipaddress.IPv4Interface(raw if "/" in raw else raw + "/24")
    except ValueError:
        raise ValueError(tr("scheda di rete \"{0}\" non valida: scrivi per esempio 192.168.1.10/24").format(raw)) from None
    return interface


def parse_instance_ranges(text):
    """Istanze come elenco di intervalli: "4, 8-10, 56" (anche "8..10" e ";") ->
    [(4, 4), (8, 10), (56, 56)]. ValueError se un pezzo non va; al massimo 32 intervalli."""
    ranges = []
    for part in str(text or "").replace(";", ",").split(","):
        part = part.strip().replace("..", "-")
        if not part:
            continue
        low, dash, high = part.partition("-")
        low, high = low.strip(), high.strip()
        if not low.isdigit() or (dash and not high.isdigit()):
            raise ValueError(tr("istanze \"{0}\": scrivi per esempio 4, 8-10, 56").format(part))
        low, high = int(low), int(high) if dash else int(low)
        if not (0 <= low <= 4194303 and 0 <= high <= 4194303):
            raise ValueError(tr("istanza fuori da 0–4194303"))
        ranges.append((min(low, high), max(low, high)))
    if len(ranges) > 32:
        raise ValueError(tr("al massimo 32 intervalli di istanze"))
    return ranges


def parse_address(text, default_port=BACNET_PORT):
    """'192.168.1.20', '192.168.1.20:47809' o '2001:5' (rete:MAC dietro un router) -> Address."""
    raw = str(text or "").strip()
    if not raw:
        raise ValueError(tr("indirizzo vuoto"))
    try:
        if raw.count(".") == 3 and ":" not in raw:
            ipaddress.IPv4Address(raw)
            return Address(f"{raw}:{default_port}")
        return Address(raw)
    except Exception:
        raise ValueError(tr("indirizzo \"{0}\" non valido: scrivi per esempio 192.168.1.20 oppure 192.168.1.20:47809").format(raw)) from None


def remote_network(address):
    """Il numero di rete di un dispositivo dietro un router, None se e' sulla rete locale."""
    try:
        if address.addrType == Address.remoteStationAddr:
            return int(address.addrNet)
    except AttributeError:
        pass
    return None


def _client_device(instance, timeout_s, name=NAME, max_apdu=1476):
    return DeviceObject(
        objectIdentifier=("device", int(instance)), objectName=name, vendorIdentifier=999,
        vendorName=NAME, modelName=NAME, maxApduLengthAccepted=int(max_apdu),
        segmentationSupported="segmented-both",
        apduTimeout=int(max(0.2, float(timeout_s)) * 1000), numberOfApduRetries=1)


def virtual_port(network_name, mac):
    """Porta di rete virtuale (Demo e prove): nessuna presa di rete aperta."""
    return NetworkPortObject(
        objectIdentifier=("network-port", 1), objectName="NetworkPort-1", networkType="virtual",
        networkInterfaceName=network_name, macAddress=bytes([mac]), protocolLevel="bacnet-application",
        networkNumber=0, networkNumberQuality="unknown", statusFlags=[0, 0, 0, 0],
        reliability="no-fault-detected", outOfService=False, changesPending=False)


def ip_port(interface, port, bbmd=None, ttl=300):
    """Porta BACnet/IP: interface 'IP/prefisso'; con bbmd ('IP[:porta]') Foreign Device."""
    np = NetworkPortObject(f"{interface.ip}/{interface.network.prefixlen}:{int(port)}",
                           objectIdentifier=("network-port", 1), objectName="NetworkPort-1")
    if bbmd:
        from bacpypes3.basetypes import HostNPort, IPMode
        np.bacnetIPMode = IPMode.foreign
        np.fdBBMDAddress = HostNPort(bbmd if ":" in bbmd else f"{bbmd}:{BACNET_PORT}")
        np.fdSubscriptionLifetime = int(ttl)
    return np


def ensure_virtual_network(name):
    if name not in VirtualNetwork._networks:
        VirtualNetwork(name)


def drop_virtual_network(name):
    VirtualNetwork._networks.pop(name, None)


# ------------------------------------------------------------------ applicazione client
EVENT_STATES = {
    "normal": N_("normale"), "fault": N_("guasto"), "offnormal": N_("anomalo"), "high-limit": N_("sopra il limite"),
    "low-limit": N_("sotto il limite"), "life-safety-alarm": N_("allarme di sicurezza"),
}
TRANSITIONS = ("to-offnormal", "to-fault", "to-normal")
TRANSITION_NAMES = {"to-offnormal": N_("allarme"), "to-fault": N_("guasto"), "to-normal": N_("rientro")}


def transition_of(state):
    """Lo stato a cui si arriva -> la transizione (indice in event-time-stamps e acked-transitions)."""
    state = str(state)
    if state == "normal":
        return "to-normal"
    if state == "fault":
        return "to-fault"
    return "to-offnormal"


def unacked_transitions(bits):
    """Le transizioni di acked-transitions ancora da riconoscere; [] se la proprieta' manca o non si legge."""
    if bits is None or isinstance(bits, (ErrorType, RawValue)):
        return []
    return [t for i, t in enumerate(TRANSITIONS) if not bd._bit(bits, i)]


def event_values_text(params):
    """NotificationParameters -> 'valore 30 oltre il limite 25' e simili."""
    if params is None:
        return ""
    choice = getattr(params, "_choice", None)
    inner = getattr(params, choice, None) if choice else None
    if inner is None:
        return ""
    if choice == "outOfRange":
        return (tr("valore {0}, limite {1} (isteresi {2})").format(format_value(inner.exceedingValue), format_value(inner.exceededLimit), format_value(inner.deadband)))
    if choice == "changeOfState":
        state = getattr(inner.newState, "_choice", None)
        return tr("nuovo stato: {0}").format(format_value(getattr(inner.newState, state, None)) if state else inner.newState)
    if choice == "changeOfValue":
        new = getattr(inner.newValue, "_choice", None)
        return tr("nuovo valore: {0}").format(format_value(getattr(inner.newValue, new, None)) if new else '')
    if choice == "commandFailure":
        return tr("comandato {0}, riscontro {1}").format(format_value(inner.commandValue), format_value(inner.feedbackValue))
    if choice == "bufferReady":
        return tr("registro pronto: record {0}–{1}").format(format_value(inner.previousNotification), format_value(inner.currentNotification))
    return format_value(inner)


def event_notification(apdu, confirmed):
    """Event notification ricevuta -> dict per la UI."""
    to_state = str(apdu.toState)
    from_state = str(apdu.fromState) if apdu.fromState is not None else ""
    return {
        "device": int(apdu.initiatingDeviceIdentifier[1]), "object": object_text(apdu.eventObjectIdentifier),
        "short": object_short(apdu.eventObjectIdentifier), "time": bd.timestamp_text(apdu.timeStamp),
        "received": time.time(), "notificationClass": int(apdu.notificationClass), "priority": int(apdu.priority),
        "eventType": str(apdu.eventType), "message": str(apdu.messageText) if apdu.messageText is not None else "",
        "notifyType": str(apdu.notifyType), "ackRequired": bool(apdu.ackRequired) if apdu.ackRequired is not None else False,
        "fromState": from_state, "toState": to_state, "transition": transition_of(to_state),
        "values": event_values_text(apdu.eventValues), "confirmed": confirmed, "address": str(apdu.pduSource),
    }


def _service_name(apdu):
    name = type(apdu).__name__
    for suffix, replacement in (("Request", ""), ("ACK", " ACK")):
        if name.endswith(suffix):
            name = name[: -len(suffix)] + replacement
            break
    return {"SimpleAckPDU": "SimpleACK", "ErrorPDU": "Error", "RejectPDU": "Reject", "AbortPDU": "Abort"}.get(name, name)


def traffic_detail(apdu):
    """Una riga leggibile per la vista del traffico."""
    parts = []
    oid = getattr(apdu, "objectIdentifier", None) or getattr(apdu, "monitoredObjectIdentifier", None) \
        or getattr(apdu, "eventObjectIdentifier", None) or getattr(apdu, "fileIdentifier", None)
    prop = getattr(apdu, "propertyIdentifier", None)
    try:
        if isinstance(apdu, ErrorPDU):
            source = getattr(apdu, "errorType", None) or apdu
            return f"{getattr(source, 'errorClass', '')}: {getattr(source, 'errorCode', '')}"
        if isinstance(apdu, (RejectPDU, AbortPDU)):
            return str(getattr(apdu, "apduAbortRejectReason", ""))
        name = type(apdu).__name__
        if name == "IAmRequest":
            return f"{object_text(apdu.iAmDeviceIdentifier)}, APDU {int(apdu.maxAPDULengthAccepted)}, vendor {int(apdu.vendorID)}"
        if name == "WhoIsRequest":
            low, high = apdu.deviceInstanceRangeLowLimit, apdu.deviceInstanceRangeHighLimit
            return tr("istanze {0}–{1}").format(int(low), int(high)) if low is not None else tr("tutti")
        if name == "IHaveRequest":
            return tr("{0} ha {1} \"{2}\"").format(object_text(apdu.deviceIdentifier), object_text(apdu.objectIdentifier),
                                                  apdu.objectName)
        if name == "WhoHasRequest":
            obj = apdu.object
            return str(getattr(obj, getattr(obj, "_choice", "") or "", "")) if obj is not None else ""
        if name in ("ReadPropertyMultipleRequest",):
            specs = list(apdu.listOfReadAccessSpecs or [])
            first = object_short(specs[0].objectIdentifier) if specs else ""
            return f"{first}" if len(specs) == 1 else tr("{0} oggetti ({1}…)").format(len(specs), first) if specs else ""
        if name in ("WritePropertyMultipleRequest",):
            count = len(list(apdu.listOfWriteAccessSpecs or []))
            return tr("1 oggetto") if count == 1 else tr("{0} oggetti").format(count)
        if name in ("UnconfirmedCOVNotificationRequest", "ConfirmedCOVNotificationRequest"):
            values = []
            for pv in apdu.listOfValues or []:
                values.append(str(pv.propertyIdentifier))
            return f"{object_short(apdu.monitoredObjectIdentifier)}: {', '.join(values)}"
        if name == "SubscribeCOVRequest":
            life = apdu.lifetime
            return f"{object_short(apdu.monitoredObjectIdentifier)}" + (f", {int(life)} s" if life is not None
                                                                        else ", " + tr("annulla"))
        if name in ("TimeSynchronizationRequest", "UTCTimeSynchronizationRequest"):
            return bd.datetime_text(apdu.time)
        if name == "ReinitializeDeviceRequest":
            return str(apdu.reinitializedStateOfDevice)
        if name == "DeviceCommunicationControlRequest":
            return str(apdu.enableDisable) + (f", {int(apdu.timeDuration)} min" if apdu.timeDuration else "")
        if name in ("UnconfirmedEventNotificationRequest", "ConfirmedEventNotificationRequest"):
            return f"{object_short(apdu.eventObjectIdentifier)}: {apdu.fromState} → {apdu.toState}"
        if name == "ReadRangeACK":
            return f"{object_short(apdu.objectIdentifier)}: " + tr("{0} record").format(int(apdu.itemCount))
    except Exception:
        return ""
    if oid is not None:
        parts.append(object_short(oid))
    if prop is not None:
        parts.append(str(prop))
    index = getattr(apdu, "propertyArrayIndex", None)
    if index is not None:
        parts.append(f"[{int(index)}]")
    priority = getattr(apdu, "priority", None)
    if priority is not None and type(apdu).__name__ == "WritePropertyRequest":
        parts.append(tr("priorità {0}").format(int(priority)))
    return " ".join(parts)


class _NoCovNotification(Exception):
    """Iscrizione COV accettata, ma la notifica iniziale non arriva."""


class ClientApplication(Application):
    """L'applicazione BACnet dell'app: riceve le notifiche degli allarmi e,
    se richiesto, passa ogni APDU alla vista del traffico."""

    event_callback = None
    traffic_callback = None

    async def do_UnconfirmedEventNotificationRequest(self, apdu):
        self._event(apdu, False)

    async def do_ConfirmedEventNotificationRequest(self, apdu):
        self._event(apdu, True)
        await self.response(SimpleAckPDU(context=apdu))

    def _event(self, apdu, confirmed):
        callback = self.event_callback
        if callback is None:
            return
        try:
            event = event_notification(apdu, confirmed)
        except Exception as exc:  # noqa: BLE001 - un campo che la libreria non decodifica
            # Revisione 7.18.4: la notifica spariva senza traccia (e la confermata riceveva
            # comunque l'ack); ora arriva alla pagina come "non decodificata", con il motivo
            event = {"undecodable": True, "confirmed": confirmed, "address": str(getattr(apdu, "pduSource", "")),
                     "error": f"{type(exc).__name__}: {exc}"}
        try:
            callback(event)
        except Exception:
            pass                  # l'errore dell'interfaccia lo registra gia' _run_on_ui

    def _trace(self, direction, apdu):
        callback = self.traffic_callback
        if callback is None:
            return
        try:
            peer = apdu.pduDestination if direction == "out" else apdu.pduSource
            # tipo in italiano (il QML lo confronta e lo mostra con qsTr)
            if isinstance(apdu, ConfirmedRequestPDU):
                kind = N_("richiesta")
            elif isinstance(apdu, UnconfirmedRequestPDU):
                kind = N_("non confermato")
            elif isinstance(apdu, (ErrorPDU, RejectPDU, AbortPDU)):
                kind = N_("errore")
            else:
                kind = N_("risposta")
            invoke = getattr(apdu, "apduInvokeID", None)
            callback({"t": time.time(), "dir": direction, "peer": str(peer) if peer is not None else "",
                      "service": _service_name(apdu), "invoke": "" if invoke is None else str(invoke),
                      "kind": kind, "detail": traffic_detail(apdu)})
        except Exception:
            pass

    def request(self, apdu):
        self._trace("out", apdu)
        return super().request(apdu)

    async def response(self, apdu):
        self._trace("out", apdu)
        await super().response(apdu)

    async def indication(self, apdu):
        self._trace("in", apdu)
        await super().indication(apdu)

    async def confirmation(self, apdu):
        self._trace("in", apdu)
        await super().confirmation(apdu)


# ------------------------------------------------------------------ motore
class BacnetEngine:
    """Client BACnet sincrono sopra BACpypes3."""

    def __init__(self):
        self._loop = None
        self.app = None
        self.mode = None                   # None | "ip" | "virtual" | "mstp"
        self.mstp_node = None
        self.endpoint = ""
        self.bbmd = ""                     # 'IP:porta' del BBMD, se si e' entrati come Foreign Device
        self.shared_port = 0               # porta BACnet condivisa, 0 se in uso esclusivo
        self.local_port = 0                # la porta da cui parla l'app (con la condivisione, a caso)
        self.shared_warning = ""           # perche' la porta condivisa non riceve i broadcast
        self._shared_transport = None
        self.timeout_s = DEFAULT_TIMEOUT_S
        self.devices = {}                  # istanza -> Address (dall'I-Am)
        self._no_rpm = set()               # istanze che non hanno ReadPropertyMultiple
        self._no_property_list = set()     # istanze senza property-list (revisione vecchia)
        self._cov = {}                     # chiave -> (future, evento di stop)
        self._cov_live = set()             # future delle iscrizioni non ancora chiuse
        # 7.6.1: i numeri di processo delle iscrizioni COV partono da un valore a caso,
        # non da 1: alcuni dispositivi (visto su un Distech ECY-203) distinguono le
        # iscrizioni da IP e numero, senza la porta, e prendevano la nostra per un
        # rinnovo di quella di un altro client sullo stesso PC, mandando le notifiche solo a lui
        self._cov_ids = itertools.count(random.SystemRandom().randrange(1 << 16, 1 << 21))
        self._lock = threading.Lock()
        self._own_loop = True
        self.own_mac = b""                 # indirizzo dell'app (per ricevere gli allarmi)
        self.event_callback = None         # callback(dict) per ogni notifica di allarme
        self._traffic_callback = None

    # --- avvio e arresto
    @property
    def running(self):
        return self.app is not None

    @property
    def loop_thread(self):
        return self._loop

    def start_ip(self, interface_text, port=BACNET_PORT, bbmd=None, ttl=300, timeout_s=DEFAULT_TIMEOUT_S,
                 instance=CLIENT_INSTANCE, share_port=False):
        """Apre BACnet/IP sulla scheda scelta. BacnetError se non si puo'.
        share_port (7.6): l'app parla da una porta sua a caso e la porta
        BACnet (port) la apre in condivisione, solo per i broadcast; cosi' parte
        anche se un altro programma usa gia' la 47808."""
        try:
            interface = parse_interface(interface_text)
            port = int(port)
            if not 1 <= port <= 65535:
                raise ValueError(tr("porta UDP fuori da 1–65535"))
            if bbmd:
                # Il BBMD richiede un endpoint IPv4 con porta UDP.
                from .bacnet_bvll import parse_bbmd, BvllError
                try:
                    host, remote_port = parse_bbmd(bbmd)
                except BvllError as exc:
                    raise ValueError(exc.message) from None
                bbmd = f"{host}:{remote_port}"
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        self.stop()
        if share_port:
            local_port = free_udp_port(str(interface.ip))
        else:
            check_port(str(interface.ip), port, can_share=True)
            local_port = port
        self.timeout_s = float(timeout_s)
        self._loop = LoopThread()
        self._own_loop = True
        own = (str(interface.ip), local_port)

        async def build():
            app = ClientApplication.from_object_list([
                _client_device(instance, self.timeout_s), ip_port(interface, local_port, bbmd, ttl)])
            await asyncio.sleep(0.2)            # la presa UDP si apre in un task del loop
            shared, warning = None, ""
            if share_port and not bbmd:         # via BBMD i broadcast li inoltra lui alla nostra porta
                server = next(iter(app.link_layers.values())).server
                # BACpypes3 manda i broadcast alla sua porta: devono andare alla porta BACnet
                server.broadcast_address = (str(interface.network.broadcast_address), port)
                try:
                    sock = shared_socket(port)
                except OSError as exc:
                    warning = tr("la porta {0} è in uso esclusivo di un altro programma, quindi i broadcast (per "
                                 "esempio gli I-Am in risposta al Who-Is) non arrivano; le risposte dirette sì "
                                 "({1})").format(port, exc.strerror or exc)
                else:
                    loop = asyncio.get_running_loop()
                    shared, _ = await loop.create_datagram_endpoint(lambda: SharedPortProtocol(server, own), sock=sock)
            return app, shared, warning

        try:
            self.app, self._shared_transport, self.shared_warning = self._loop.call(build(), 10)
        except BacnetError:
            self._loop.stop()
            self._loop = None
            raise
        self.mode = "ip"
        self.bbmd = (bbmd if ":" in bbmd else f"{bbmd}:{BACNET_PORT}") if bbmd else ""
        self.shared_port = port if share_port else 0
        self.local_port = local_port
        self.endpoint = f"{interface.ip}/{interface.network.prefixlen}:{local_port}"
        if share_port and not bbmd:
            self.endpoint += " · " + tr("{0} condivisa").format(port)
        if bbmd:
            self.endpoint += f" via BBMD {self.bbmd}"
        self.own_mac = socket.inet_aton(str(interface.ip)) + int(local_port).to_bytes(2, "big")
        self._attach()

    def start_virtual(self, network_name, mac=200, loop_thread=None, timeout_s=DEFAULT_TIMEOUT_S):
        """Rete virtuale (Demo): il loop puo' essere quello dei dispositivi simulati."""
        self.stop()
        self.timeout_s = float(timeout_s)
        self._loop = loop_thread or LoopThread()
        self._own_loop = loop_thread is None

        async def build():
            ensure_virtual_network(network_name)
            return ClientApplication.from_object_list([_client_device(CLIENT_INSTANCE, self.timeout_s),
                                                        virtual_port(network_name, mac)])

        self.app = self._loop.call(build(), 10)
        self.mode = "virtual"
        self.endpoint = tr("rete virtuale {0}").format(network_name)
        self.own_mac = bytes([mac])
        self._attach()

    def start_mstp(self, port, baud=38400, mac=1, max_master=127, max_info_frames=1,
                   timeout_s=MSTP_TIMEOUT_S, line=None):
        """7.32: BACnet MS/TP attivo dalla seriale: il PC entra nell'anello come master con il MAC
        `mac`. line: una linea gia' aperta (le prove usano un bus in memoria)."""
        from . import bacnet_mstp as mstp
        try:
            mac, max_master = int(mac), int(max_master)
            if not 0 <= mac <= 127:
                raise ValueError(tr("MAC MS/TP fuori da 0–127"))
            if not mac <= max_master <= 127:
                raise ValueError(tr("Max master fuori da {0}–127 (non può essere minore del MAC)").format(mac))
            if int(baud) not in mstp.BAUDS:
                raise ValueError(tr("velocità {0} non usata da MS/TP: {1}").format(
                    baud, ", ".join(str(b) for b in mstp.BAUDS)))
        except (TypeError, ValueError) as exc:
            raise BacnetError("value", str(exc)) from None
        self.stop()
        if line is None:
            try:
                line = mstp.SerialLine(str(port).strip(), int(baud))
            except mstp.MstpError as exc:
                raise BacnetError("connection", tr("porta {0} non aperta: {1}").format(port, exc.message)) from None
        node = mstp.MstpNode(line, mac, max_master, max_info_frames)
        self.timeout_s = float(timeout_s)
        self._loop = LoopThread()
        self._own_loop = True

        async def build():
            app = ClientApplication.from_object_list([_client_device(CLIENT_INSTANCE, self.timeout_s, max_apdu=480)])
            link = mstp.link_layer(node, asyncio.get_running_loop())
            app.link_layers[ObjectIdentifier("network-port,1")] = link
            app.nsap.bind(link, address=Address(mac))
            return app

        try:
            self.app = self._loop.call(build(), 10)
        except BaseException:
            node.stop()
            self._loop.stop()
            self._loop = None
            raise
        node.start()
        self.mstp_node = node
        self.mode = "mstp"
        self.endpoint = tr("MS/TP {0} · {1} baud · MAC {2}").format(getattr(line, "name", port), baud, mac)
        self.own_mac = bytes([mac])
        self._attach()

    def mstp_status(self):
        """Lo stato dell'anello MS/TP: token visti, master, frame ed errori (None se non e' MS/TP)."""
        node = getattr(self, "mstp_node", None)
        if self.mode != "mstp" or node is None:
            return None
        stats = node.stats
        return {"tokens": stats["tokens"], "sent": stats["sent"], "received": stats["received"],
                "errors": stats["errors"], "masters": sorted(stats["masters"]), "next": node.ns,
                "sole": node.sole_master, "alive": node.has_token_recently}

    def foreign_registration(self, wait=3.0):
        """Entrati via BBMD: com'e' andata l'iscrizione come Foreign Device. None
        senza BBMD; 0 iscritti; -1 il BBMD non ha risposto (entro wait secondi);
        un codice del BVLC-Result (0x0030) se l'ha rifiutata. Senza iscrizione
        BACpypes3 butta i broadcast (Who-Is) senza dire niente: lo si dice qui."""
        if not self.bbmd or self.app is None or self._loop is None:
            return None
        app = self.app

        async def status():
            deadline = time.monotonic() + float(wait)
            while True:
                layers = [layer for layer in app.link_layers.values() if hasattr(layer, "bbmdRegistrationStatus")]
                value = layers[0].bbmdRegistrationStatus if layers else None
                if value is None or value >= 0 or time.monotonic() >= deadline:
                    return -1 if value == -2 else value
                await asyncio.sleep(0.1)

        return self._loop.call(status(), float(wait) + 2)

    def _attach(self):
        self.app.event_callback = lambda event: self.event_callback(event) if self.event_callback else None
        self.app.traffic_callback = self._traffic_callback

    def set_traffic(self, callback):
        """callback(dict) per ogni APDU in entrata o in uscita; None per smettere."""
        self._traffic_callback = callback
        if self.app is not None:
            self.app.traffic_callback = callback

    def stop(self):
        self.cov_stop_all()
        # anche quelle che un altro thread sta chiudendo (cov_stop): si chiude
        # l'applicazione solo dopo, altrimenti restano task a meta' nel loop
        deadline = time.monotonic() + max(3.0, self.timeout_s * 2 + 1)
        for future in list(self._cov_live):
            try:
                future.result(timeout=max(0.1, deadline - time.monotonic()))
            except BaseException:
                future.cancel()
        if self.app is not None and self._loop is not None:
            app, shared = self.app, self._shared_transport

            async def close():
                if shared is not None:
                    shared.close()
                app.close()

            try:
                self._loop.call(close(), 3)
            except BacnetError:
                pass
        if self._loop is not None and getattr(self, "_own_loop", True):
            self._loop.stop()
        self._loop = None
        self._own_loop = True
        self.app = None
        self.mode = None
        self.endpoint = ""
        self.bbmd = ""
        self.shared_port = 0
        self.local_port = 0
        self.shared_warning = ""
        self._shared_transport = None
        self.devices = {}
        self._no_rpm = set()
        self._no_property_list = set()
        self.own_mac = b""
        self.mstp_node = None

    def _need(self):
        if self.app is None:
            raise BacnetError("connection", tr("BACnet non avviato"))

    def _call(self, coro, timeout=None):
        self._need()
        return self._loop.call(coro, timeout or max(10.0, self.timeout_s * 4 + 2))

    def address_of(self, instance):
        address = self.devices.get(int(instance))
        if address is None:
            raise BacnetError("value", tr("dispositivo {0} sconosciuto: prima cercalo (Who-Is)").format(instance))
        return address

    # --- scoperta
    def who_is(self, low=None, high=None, address=None, wait_s=WHO_IS_WAIT_S):
        """Who-Is (broadcast o a un indirizzo) -> [dict] ordinati per istanza."""
        self._need()
        target = parse_address(address) if address else None
        if (low is None) != (high is None):
            low = low if low is not None else 0
            high = high if high is not None else 4194303
        app = self.app

        async def ask():
            return await app.who_is(low, high, target, timeout=wait_s)

        return self._devices_found(self._call(ask(), wait_s + 10))

    def _devices_found(self, answers):
        """Le risposte I-Am -> [dict] ordinati per istanza; gli indirizzi restano in self.devices."""
        found = {}
        for iam in answers or []:
            instance = int(iam.iAmDeviceIdentifier[1])
            self.devices[instance] = iam.pduSource
            found[instance] = {
                "instance": instance, "address": str(iam.pduSource), "vendorId": int(iam.vendorID),
                "maxApdu": int(iam.maxAPDULengthAccepted), "segmentation": str(iam.segmentationSupported),
                "network": remote_network(iam.pduSource),
            }
        return [found[i] for i in sorted(found)]

    def who_is_ranges(self, ranges, address=None, wait_s=WHO_IS_WAIT_S):
        """Un Who-Is per ogni intervallo [(da, a)], tutti insieme, poi un'attesa sola: come
        who_is, con le risposte unite (per esempio "4, 8-10, 56")."""
        self._need()
        target = parse_address(address) if address else None
        app = self.app

        async def ask():
            futures = [app.who_is(low, high, target, timeout=wait_s) for low, high in ranges]
            answers = []
            for result in await asyncio.gather(*futures, return_exceptions=True):
                if not isinstance(result, BaseException):
                    answers += list(result or [])
            return answers

        return self._devices_found(self._call(ask(), wait_s + 10))

    def i_am(self, address=None):
        """Annuncia il client (I-Am) in broadcast o a un indirizzo: router e BBMD imparano dov'e'."""
        self._need()
        target = parse_address(address) if address else None
        app = self.app

        async def send():
            app.i_am(target)

        self._call(send())

    def add_device(self, instance, address):
        """Un dispositivo noto senza Who-Is (indirizzo scritto a mano)."""
        self.devices[int(instance)] = parse_address(address)

    # --- lettura
    def read(self, instance, oid, prop, index=None):
        address = self.address_of(instance)
        oid = _oid(oid)

        async def ask():
            result = await self._read_property(address, oid, prop, index)
            if isinstance(result, ErrorRejectAbortNack):
                raise result
            return result

        return self._call(ask())

    @staticmethod
    def _property_id(prop):
        return prop if isinstance(prop, PropertyIdentifier) else PropertyIdentifier(prop)

    async def _read_property(self, address, oid, prop, index=None):
        """ReadProperty: come quella di BACpypes3, ma un tipo sconosciuto
        (proprieta' o oggetto proprietario) torna con i dati grezzi."""
        app = self.app
        vendor_info = await app.get_vendor_info(device_address=address)
        request = ReadPropertyRequest(objectIdentifier=oid, propertyIdentifier=self._property_id(prop),
                                      destination=address)
        if index is not None:
            request.propertyArrayIndex = index
        response = await app.request(request)
        if isinstance(response, ErrorRejectAbortNack):
            return response
        if not isinstance(response, ReadPropertyACK):
            return None
        return _cast(vendor_info, oid, response.propertyIdentifier, index, response.propertyValue)

    async def _read_property_multiple(self, address, spec):
        """ReadPropertyMultiple: spec = [oid, [proprieta'], oid, [proprieta'], ...] ->
        [(oid, proprieta', indice, valore o ErrorType)]. I tipi sconosciuti tornano grezzi."""
        app = self.app
        vendor_info = await app.get_vendor_info(device_address=address)
        specs = []
        for oid, props in zip(spec[0::2], spec[1::2]):
            access = ReadAccessSpecification()
            access.objectIdentifier = oid
            access.listOfPropertyReferences = [PropertyReference(propertyIdentifier=self._property_id(p)) for p in props]
            specs.append(access)
        request = ReadPropertyMultipleRequest(listOfReadAccessSpecs=SequenceOf(ReadAccessSpecification)(specs),
                                              destination=address)
        response = await app.request(request)
        if isinstance(response, ErrorRejectAbortNack):
            return response
        if not isinstance(response, ReadPropertyMultipleACK):
            return None
        out = []
        for result in response.listOfReadAccessResults or []:
            oid = result.objectIdentifier
            for element in result.listOfResults or []:
                prop, index, read = element.propertyIdentifier, element.propertyArrayIndex, element.readResult
                if read.propertyAccessError:
                    out.append((oid, prop, index, read.propertyAccessError))
                else:
                    out.append((oid, prop, index, _cast(vendor_info, oid, prop, index, read.propertyValue)))
        return out

    def read_multiple(self, instance, requests):
        """requests: [(oid, [proprieta'])] -> {(oid_text, prop): valore o ErrorType}.
        Usa ReadPropertyMultiple a blocchi (che si dividono se la risposta non
        ci sta); se il dispositivo non lo ha, una ReadProperty per proprieta'."""
        address = self.address_of(instance)
        instance = int(instance)
        out = {}
        pending = [(_oid(oid), list(props)) for oid, props in requests]
        if instance not in self._no_rpm:
            self._rpm_chunks(address, instance, pending, out)
        if instance in self._no_rpm:
            for oid, props in pending:
                for prop in props:
                    key = (object_text(oid), prop)
                    if key in out:
                        continue
                    try:
                        out[key] = self.read(instance, oid, prop)
                    except BacnetError as exc:
                        if exc.category == "timeout":
                            raise
                        out[key] = PropertyError(exc.message, exc.reason or "other")
        return out

    def _rpm_chunks(self, address, instance, pending, out, size=RPM_CHUNK):
        for start in range(0, len(pending), size):
            chunk = pending[start:start + size]
            spec = []
            for oid, props in chunk:
                spec += [oid, [PropertyIdentifier(p) for p in props]]

            async def ask(spec=spec):
                result = await self._read_property_multiple(address, spec)
                if isinstance(result, ErrorRejectAbortNack):
                    raise result
                return result

            try:
                results = self._call(ask())
            except BacnetError as exc:
                if exc.category == "reject" and exc.reason == "unrecognized-service":
                    self._no_rpm.add(instance)
                    return
                if exc.reason in TOO_BIG or exc.category == "abort":
                    if len(chunk) > 1:
                        self._rpm_chunks(address, instance, chunk, out, max(1, len(chunk) // 2))
                        continue
                    self._no_rpm.add(instance)      # un oggetto solo non ci sta: una proprieta' alla volta
                    return
                if exc.category == "error" and len(chunk) > 1:
                    # un oggetto sbagliato fa fallire tutto il blocco su certi dispositivi
                    self._rpm_chunks(address, instance, chunk, out, 1)
                    continue
                if exc.category == "error":
                    for oid, props in chunk:
                        for prop in props:
                            out[(object_text(oid), prop)] = PropertyError(exc.message, exc.reason or "other")
                    continue
                raise
            for oid, prop, index, value in results or []:
                out[(object_text(oid), str(prop))] = value

    def device_details(self, instance):
        """Nome, produttore, modello, firmware... del dispositivo."""
        oid = ObjectIdentifier(f"device,{int(instance)}")
        values = self.read_multiple(instance, [(oid, list(DEVICE_PROPERTIES))])
        details = {}
        for prop in DEVICE_PROPERTIES:
            value = values.get((object_text(oid), prop))
            details[prop] = "" if value is None or isinstance(value, ErrorType) else format_value(value)
        return details

    def object_list(self, instance, progress=None):
        """Gli oggetti del dispositivo. Se l'elenco intero non ci sta in una
        risposta (dispositivo senza segmentazione) si legge un elemento alla volta."""
        oid = ObjectIdentifier(f"device,{int(instance)}")
        try:
            return list(self.read(instance, oid, "object-list"))
        except BacnetError as exc:
            if exc.category == "timeout" or (exc.reason not in TOO_BIG and exc.category != "abort"):
                raise
        count = int(self.read(instance, oid, "object-list", 0))
        if not 0 <= count <= MAX_OBJECTS:
            # 7.18.4: il numero lo dichiara il dispositivo; un valore assurdo (guasto o risposta
            # ostile) teneva il lavoro occupato per giorni, una lettura per elemento
            raise BacnetError("value", tr("il dispositivo dichiara {0} oggetti, oltre il limite di {1}: elenco "
                                          "non letto").format(count, MAX_OBJECTS))
        items = []
        for index in range(1, count + 1):
            items.append(self.read(instance, oid, "object-list", index))
            if progress:
                progress(index, count)
        return items

    def objects_summary(self, instance, oids, progress=None):
        """Per ogni oggetto: nome, valore, stato, unita' e testi degli stati."""
        rows = []
        requests = []
        for oid in oids:
            kind = str(oid[0])
            props = ["object-name", "description"]
            if kind in VALUE_TYPES:
                props += ["present-value", "status-flags"]
                if kind.startswith("analog") or kind in ("large-analog-value", "loop", "accumulator",
                                                         "pulse-converter", "integer-value",
                                                         "positive-integer-value"):
                    props.append("units")
                elif kind.startswith("multi-state"):
                    props.append("state-text")
                elif kind.startswith("binary"):
                    props += ["active-text", "inactive-text"]
            elif kind in EXTRA_VALUE:
                props.append(EXTRA_VALUE[kind])
            requests.append((oid, props))
        values = {}
        step = 48
        for start in range(0, len(requests), step):
            values.update(self.read_multiple(instance, requests[start:start + step]))
            if progress:
                progress(min(start + step, len(requests)), len(requests))
        for oid, props in requests:
            key = object_text(oid)

            def get(prop):
                value = values.get((key, prop))
                return None if isinstance(value, ErrorType) else value

            rows.append({"oid": oid, "values": {p: get(p) for p in props}})
        return rows

    def read_all(self, instance, oid):
        """Tutte le proprieta' di un oggetto: [(nome, valore o errore)].
        1. ReadPropertyMultiple "all", se il dispositivo lo accetta;
        2. property-list, l'elenco delle proprieta' che l'oggetto dice di avere
           (anche le proprietarie; "all" non la restituisce, e certi dispositivi
           in "all" lasciano fuori le proprietarie): quelle che mancano si leggono
           una alla volta;
        3. senza "all" e senza property-list, una alla volta dall'elenco dello
           standard per quel tipo di oggetto (qui non si vedono le proprietarie).
        Le proprieta' che il dispositivo rifiuta restano, con il motivo; un tipo
        sconosciuto si legge grezzo (RawValue)."""
        oid = _oid(oid)
        instance = int(instance)
        self.address_of(instance)                 # dispositivo sconosciuto: un errore solo, non uno per proprieta'
        values = {}
        if instance not in self._no_rpm:
            try:
                values = self._read_all_rpm(instance, oid)
            except BacnetError as exc:
                if exc.category == "timeout":
                    raise
                values = {}
        listed = None
        if instance not in self._no_property_list:
            try:
                plist = self.read(instance, oid, "property-list")
                listed = [PropertyIdentifier(int(p)) if not isinstance(p, PropertyIdentifier) else p
                          for p in (plist.parts if isinstance(plist, RawValue) else list(plist))]
                values["property-list"] = plist
            except BacnetError as exc:
                if exc.reason in ("unknown-property", "unrecognized-service"):
                    self._no_property_list.add(instance)      # revisione vecchia: non la chiede piu'
                elif exc.category == "timeout" and not values:
                    raise
            except (TypeError, ValueError):
                listed = None
        if listed is not None:
            wanted = [PropertyIdentifier(n) for n in ("object-identifier", "object-name", "object-type")] + listed
            standard = False
        elif not values:
            object_class = get_vendor_info(0).get_object_class(oid[0])
            wanted = [PropertyIdentifier(n) for n in getattr(object_class, "_elements", {})] if object_class else []
            standard = True
        else:
            wanted = []
        for prop in wanted:
            if str(prop) in values:
                continue
            try:
                values[str(prop)] = self.read(instance, oid, prop)
            except BacnetError as exc:
                # dispositivo che non risponde, oggetto che non c'e', rete: vale per tutte, un errore solo
                if exc.category in ("timeout", "connection", "value") or exc.reason in ("unknown-object", "no-objects-of-specified-type"):
                    raise
                if standard and exc.reason == "unknown-property":
                    continue            # l'elenco dello standard ha anche le facoltative che l'oggetto non ha
                values[str(prop)] = PropertyError(exc.message, exc.reason or "other")
        order = {p: i for i, p in enumerate(("object-identifier", "object-name", "object-type", "description",
                                             "present-value", "status-flags", "units"))}
        # le proprietarie (numeri) in fondo, in ordine di numero
        return sorted(values.items(), key=lambda item: (order.get(item[0], 99), item[0].isdigit(),
                                                        int(item[0]) if item[0].isdigit() else 0, item[0]))

    def _read_all_rpm(self, instance, oid):
        address = self.address_of(instance)

        async def ask():
            result = await self._read_property_multiple(address, [oid, [PropertyIdentifier("all")]])
            if isinstance(result, ErrorRejectAbortNack):
                raise result
            return result

        try:
            results = self._call(ask())
        except BacnetError as exc:
            if exc.category == "reject" and exc.reason == "unrecognized-service":
                self._no_rpm.add(int(instance))
            raise
        # anche le proprieta' in errore: si vedono con il motivo
        return {str(prop): value for _, prop, _, value in results or []}

    # --- scrittura
    def write(self, instance, oid, prop, text, priority=None, index=None):
        """Scrive un valore scritto come testo, convertito nel tipo della
        proprieta'. text vuoto o "null" con una priorita': rilascio. index:
        un elemento di un array (per esempio state-text[2])."""
        address = self.address_of(instance)
        oid = _oid(oid)
        if priority is not None and not 1 <= int(priority) <= 16:
            raise BacnetError("value", tr("priorità fuori da 1–16"))
        if index is not None and int(index) < 0:
            raise BacnetError("value", tr("indice dell'array negativo"))
        value = self._convert(oid, prop, text, priority, index, instance)
        app = self.app

        async def ask():
            result = await app.write_property(address, oid, prop, value,
                                              int(index) if index is not None else None,
                                              priority=int(priority) if priority is not None else None)
            if isinstance(result, ErrorRejectAbortNack):
                raise result
            if isinstance(result, str):          # "-no property type-": proprieta' sconosciuta alla libreria
                raise BacnetError("value", tr("proprietà {0} non scrivibile da qui ({1})").format(prop, result.strip('-')))
            return result

        self._call(ask())

    def _convert(self, oid, prop, text, priority, index=None, instance=None):
        raw = str(text if text is not None else "").strip()
        if raw.lower() in ("", "null", "rilascia") and priority is not None:
            return Null(())
        object_class = get_vendor_info(0).get_object_class(oid[0])
        kind = object_class.get_property_type(PropertyIdentifier(prop)) if object_class else None
        if kind is None:
            raise BacnetError("value", tr("proprietà {0} non scrivibile da qui").format(prop))
        if index is not None and isinstance(kind, type) and issubclass(kind, Array):
            kind = Unsigned if int(index) == 0 else kind._subtype
        try:
            return self._convert_kind(kind, raw, oid, prop, instance)
        except (ValueError, TypeError, KeyError) as exc:
            detail = f": {exc}" if isinstance(exc, ValueError) and str(exc) and str(exc) != raw else ""
            raise BacnetError("value", tr("\"{0}\" non va bene per {1} ({2}){3}").format(raw, prop, kind.__name__, detail)) from None

    def _convert_kind(self, kind, raw, oid, prop, instance):
        if issubclass(kind, AnyAtomic):
            # schedule-default, present-value di uno schedule: il tipo e' quello del valore attuale
            # Revisione 7.18.4: se la lettura del tipo falliva si indovinava dal testo (un numero
            # diventava Real anche dove serve Enumerated) e un campo vuoto diventava un rilascio
            if not raw:
                raise BacnetError("value", tr("valore mancante: per rilasciare scrivi null"))
            current_kind = ""
            if instance is not None:
                try:
                    current_kind = bd.value_kind(self.read(instance, oid, prop))
                except BacnetError as exc:
                    raise BacnetError("value", tr("non riesco a leggere il tipo attuale di {0}, quindi non "
                                                  "scrivo: {1}").format(prop, exc)) from None
            return AnyAtomic(bd.make_atomic(current_kind if current_kind not in ("", "null") else "", raw))
        if issubclass(kind, (Real, Double)):
            number = float(raw.replace(",", "."))
            if not math.isfinite(number):
                # revisione 7.18.4: NaN e infinito partivano verso il dispositivo come "Scritto"
                raise ValueError(tr("valore non finito (NaN o infinito) non ammesso"))
            return kind(number)
        if issubclass(kind, Boolean):
            lowered = raw.lower()
            if lowered in ("1", "true", "vero", "sì", "si", "on"):
                return kind(True)
            if lowered in ("0", "false", "falso", "no", "off"):
                return kind(False)
            raise ValueError(raw)
        if issubclass(kind, Enumerated):
            lowered = raw.lower()
            aliases = {"on": "active", "off": "inactive", "1": "active", "0": "inactive"}
            if "BinaryPV" in kind.__name__:
                lowered = aliases.get(lowered, lowered)
            return kind(int(lowered) if lowered.isdigit() else lowered)
        if issubclass(kind, (Unsigned, Integer)):
            return kind(int(raw))
        if issubclass(kind, CharacterString):
            return kind(raw)
        if issubclass(kind, BitString):
            return bd.make_bitstring(kind, raw)
        if issubclass(kind, ObjectIdentifier):
            return kind(parse_object(raw))
        if issubclass(kind, Date):
            return bd.parse_date(raw)
        if issubclass(kind, Time):
            return bd.parse_time(raw)
        if issubclass(kind, DateTime):
            return bd.parse_datetime(raw)
        if issubclass(kind, OctetString):
            return kind(bytes.fromhex(raw.replace(" ", "").replace(":", "")))
        if issubclass(kind, (Array, BacList)) and issubclass(getattr(kind, "_subtype", object),
                                                             (CharacterString, Unsigned, Integer, Real, Boolean)):
            # un array o una lista intera: elementi separati da punto e virgola
            parts = [p.strip() for p in raw.split(";")] if raw else []
            return kind([self._convert_kind(kind._subtype, p, oid, prop, None) for p in parts])
        raise ValueError(tr("tipo {0}: si scrive dalle pagine Orari o Allarmi, non da qui").format(kind.__name__))

    # --- COV
    def cov_start(self, instance, oid, callback, lifetime=COV_LIFETIME_S, poll_s=5.0, first_s=COV_FIRST_S):
        """Iscrizione COV (notifiche non confermate); se il dispositivo non la
        accetta, lettura periodica del valore. callback(chiave, evento, dati)
        dal thread del loop: evento "mode" (dati: "cov" | "polling" | "silent"
        + motivo), "value" (dati: (proprieta', valore)), "error" (dati: messaggio).
        "silent" (7.6.1): iscrizione accettata ma nessuna notifica iniziale entro
        first_s secondi; si cancella e si legge il valore ogni tanto."""
        self._need()
        address = self.address_of(instance)
        oid = _oid(oid)
        key = next(self._cov_ids)
        stop = asyncio.Event()
        app = self.app
        interval = max(1.0, float(poll_s))

        async def poll(reason, mode="polling"):
            callback(key, "mode", (mode, reason))
            while not stop.is_set():
                try:
                    for prop in ("present-value", "status-flags"):
                        value = await self._read_property(address, oid, prop)
                        if isinstance(value, ErrorRejectAbortNack):
                            raise value
                        callback(key, "value", (prop, value))
                except (KeyboardInterrupt, SystemExit):
                    raise
                except asyncio.CancelledError:
                    raise
                except BaseException as exc:
                    callback(key, "error", _translate(exc).message)
                try:
                    await asyncio.wait_for(stop.wait(), interval)
                except asyncio.TimeoutError:
                    pass

        async def run():
            try:
                async with app.change_of_value(address, oid, key % (1 << 22), False, int(lifetime)) as sub:
                    callback(key, "mode", ("cov", ""))
                    loop = asyncio.get_running_loop()
                    first_by = loop.time() + float(first_s)     # la notifica iniziale
                    while not stop.is_set():
                        task = sub.refresh_subscription_task
                        if task is not None and task.done() and not task.cancelled() \
                                and task.exception() is not None:
                            raise task.exception()
                        try:
                            prop, value = await asyncio.wait_for(sub.get_value(), 1.0)
                        except asyncio.TimeoutError:
                            if first_by and loop.time() > first_by:
                                raise _NoCovNotification() from None
                            continue
                        first_by = 0
                        callback(key, "value", (str(prop), value))
                return
            except (KeyboardInterrupt, SystemExit):
                raise
            except asyncio.CancelledError:
                raise
            except _NoCovNotification:
                if stop.is_set():
                    return
                await poll(tr("il dispositivo ha accettato l'iscrizione ma in {0:g} s non ha mandato la notifica "
                              "iniziale: forse la manda a un'altra iscrizione dallo stesso PC (per esempio un altro "
                              "client BACnet) o a un'altra porta").format(float(first_s)), "silent")
                return
            except BaseException as exc:
                if stop.is_set():
                    return
                reason = _translate(exc).message
            await poll(reason)

        future = self._loop.submit(run())
        self._cov_live.add(future)
        future.add_done_callback(self._cov_live.discard)
        with self._lock:
            self._cov[key] = (future, stop)
        return key

    def cov_stop_all(self):
        """Ferma tutte le iscrizioni insieme (ognuna si accorge dello stop entro 1 s)."""
        with self._lock:
            entries, self._cov = list(self._cov.values()), {}
        if not entries or self._loop is None:
            return
        for _, stop in entries:
            self._loop.loop.call_soon_threadsafe(stop.set)
        deadline = time.monotonic() + max(3.0, self.timeout_s * 2 + 1)
        for future, _ in entries:
            try:
                future.result(timeout=max(0.1, deadline - time.monotonic()))
            except BaseException:
                future.cancel()

    def cov_stop(self, key):
        with self._lock:
            entry = self._cov.pop(key, None)
        if entry is None or self._loop is None:
            return
        future, stop = entry
        self._loop.loop.call_soon_threadsafe(stop.set)
        try:
            future.result(timeout=max(3.0, self.timeout_s * 2 + 1))
        except BaseException:
            future.cancel()

    # =================================================================
    # 7.0-beta2: gli altri servizi usati in campo
    # =================================================================
    def _ask(self, request, timeout=None):
        """Manda una richiesta confermata costruita a mano e ne aspetta la risposta."""
        app = self.app

        async def ask():
            return await app.request(request)

        return self._call(ask(), timeout)

    def _send(self, request):
        """Manda una richiesta non confermata."""
        app = self.app

        async def send():
            app.request(request)
            await asyncio.sleep(0.05)

        self._call(send())

    # --- Who-Has e router
    def who_has(self, name=None, oid=None, low=None, high=None, address=None, wait_s=WHO_IS_WAIT_S):
        """Chi ha l'oggetto? Per nome o per tipo e istanza -> [dict]."""
        self._need()
        if not name and not oid:
            raise BacnetError("value", tr("scrivi il nome dell'oggetto oppure tipo e istanza (per esempio AI 1)"))
        oid = _oid(oid) if oid else None
        target = parse_address(address) if address else None
        if (low is None) != (high is None):
            low = low if low is not None else 0
            high = high if high is not None else 4194303
        app = self.app

        async def ask():
            return await app.who_has(low, high, oid, CharacterString(name) if name and not oid else None,
                                     target, timeout=wait_s)

        answers = self._call(ask(), wait_s + 10)
        rows = []
        for ihave in answers or []:
            instance = int(ihave.deviceIdentifier[1])
            self.devices.setdefault(instance, ihave.pduSource)
            rows.append({"device": instance, "address": str(ihave.pduSource), "object": object_text(ihave.objectIdentifier),
                         "short": object_short(ihave.objectIdentifier), "name": str(ihave.objectName),
                         "network": remote_network(ihave.pduSource)})
        rows.sort(key=lambda r: (r["device"], r["object"]))
        return rows

    def routers(self, network=None):
        """Who-Is-Router-To-Network: i router e le reti che raggiungono -> [{address, networks}]."""
        self._need()
        app = self.app

        async def ask():
            return await app.nse.who_is_router_to_network(network=network)

        answers = self._call(ask(), 12)
        found = {}
        for _, npdu in answers or []:
            key = str(npdu.pduSource)
            found.setdefault(key, set()).update(int(n) for n in npdu.iartnNetworkList or [])
        return [{"address": key, "networks": sorted(nets)} for key, nets in sorted(found.items())]

    # --- trend log
    def trend_info(self, instance, oid):
        """Le proprieta' del trend log e dell'oggetto registrato."""
        oid = _oid(oid)
        multiple = str(oid[0]) == "trend-log-multiple"
        props = ["object-name", "description", "enable", "log-interval", "record-count", "total-record-count",
                 "buffer-size", "stop-when-full", "logging-type", "log-device-object-property"]
        values = self.read_multiple(instance, [(oid, props)])

        def get(prop):
            value = values.get((object_text(oid), prop))
            return None if isinstance(value, ErrorType) else value

        refs = get("log-device-object-property")
        refs = list(refs) if multiple and refs is not None else ([refs] if refs is not None else [])
        interval = get("log-interval")
        logging = str(get("logging-type") or "polled")
        info = {
            "name": format_value(get("object-name")) if get("object-name") is not None else "",
            "description": format_value(get("description")) if get("description") is not None else "",
            "enabled": bool(get("enable")) if get("enable") is not None else None,
            "interval": int(interval) if interval is not None else 0,
            "intervalText": _interval_text(int(interval)) if interval else "",
            "recordCount": int(get("record-count") or 0), "total": int(get("total-record-count") or 0),
            "bufferSize": int(get("buffer-size") or 0), "stopWhenFull": bool(get("stop-when-full")),
            "logging": {"polled": tr("periodica"), "cov": tr("a ogni cambio (COV)"),
                        "triggered": tr("su comando")}.get(logging, logging),
            "multiple": multiple, "series": [],
        }
        # le serie: nome e unita' degli oggetti registrati, se sono dello stesso dispositivo
        local = []
        for ref in refs:
            ref_oid = getattr(ref, "objectIdentifier", None)
            ref_device = getattr(ref, "deviceIdentifier", None)
            label = f"{object_short(ref_oid)} {ref.propertyIdentifier}" if ref_oid is not None else "?"
            if ref_device is not None and int(ref_device[1]) != int(instance):
                label = f"device,{int(ref_device[1])} " + label
            info["series"].append({"label": label, "units": "", "name": "",
                                   "discrete": ref_oid is not None and is_discrete(ref_oid)})
            if ref_oid is not None and (ref_device is None or int(ref_device[1]) == int(instance)):
                local.append((len(info["series"]) - 1, ref_oid))
        if local:
            try:
                names = self.read_multiple(instance, [(o, ["object-name", "units"]) for _, o in local])
            except BacnetError:
                names = {}
            for index, ref_oid in local:
                name = names.get((object_text(ref_oid), "object-name"))
                units = names.get((object_text(ref_oid), "units"))
                if name is not None and not isinstance(name, ErrorType):
                    info["series"][index]["name"] = format_value(name)
                if units is not None and not isinstance(units, ErrorType):
                    info["series"][index]["units"] = format_units(units)
        return info

    def _read_range(self, address, oid, first, count, multiple):
        request = ReadRangeRequest(objectIdentifier=oid, propertyIdentifier="log-buffer", destination=address)
        request.range = Range(byPosition=RangeByPosition(referenceIndex=int(first), count=int(count)))
        ack = self._ask(request)
        kind = ListOf(LogMultipleRecord) if multiple else ListOf(LogRecord)
        items = list(ack.itemData.cast_out(kind)) if ack.itemData is not None else []
        return items

    def trend_records(self, instance, oid, limit=2000, progress=None):
        """Gli ultimi 'limit' record del registro: ReadRange a blocchi (che si
        dimezzano se la risposta non ci sta); se il dispositivo non ha ReadRange,
        log-buffer intero con ReadProperty."""
        address = self.address_of(instance)
        oid = _oid(oid)
        multiple = str(oid[0]) == "trend-log-multiple"
        count = int(self.read(instance, oid, "record-count"))
        wanted = min(count, int(limit))
        parse = bd.log_multiple_record if multiple else bd.log_record
        records, method = [], "ReadRange"
        index = count - wanted + 1
        chunk = 100
        while index <= count and wanted > 0:
            try:
                items = self._read_range(address, oid, index, min(chunk, count - index + 1), multiple)
            except BacnetError as exc:
                if exc.reason in TOO_BIG or exc.category == "abort":
                    if chunk > 1:
                        chunk = max(1, chunk // 2)
                        continue
                    raise
                if exc.category in ("reject", "error") and not records:
                    method = "ReadProperty"
                    break
                raise
            if not items:
                break
            records.extend(parse(item) for item in items)
            index += len(items)
            if progress:
                progress(len(records), wanted)
        if method == "ReadProperty":
            buffer = list(self.read(instance, oid, "log-buffer"))
            records = [parse(item) for item in buffer[-wanted:]] if wanted else []
        return {"records": records, "method": method, "count": count}

    # --- orari e calendari
    def schedule_read(self, instance, oid):
        """Schedule -> dict con la settimana, le eccezioni e il tipo dei valori."""
        oid = _oid(oid)
        props = ["object-name", "description", "present-value", "effective-period", "weekly-schedule",
                 "exception-schedule", "schedule-default", "list-of-object-property-references",
                 "priority-for-writing", "out-of-service", "reliability"]
        values = self.read_multiple(instance, [(oid, props)])

        def get(prop):
            value = values.get((object_text(oid), prop))
            return None if isinstance(value, ErrorType) else value

        weekly = self._whole(instance, oid, "weekly-schedule", values)
        exceptions = self._whole(instance, oid, "exception-schedule", values)
        default = get("schedule-default")
        kind = bd.value_kind(default)
        for day in weekly or []:
            for tv in day.daySchedule or []:
                kind = kind if kind and kind != "null" else bd.value_kind(tv.value)
        for event in exceptions or []:
            for tv in event.listOfTimeValues or []:
                kind = kind if kind and kind != "null" else bd.value_kind(tv.value)
        period = get("effective-period")
        refs = []
        for ref in get("list-of-object-property-references") or []:
            text = f"{object_short(ref.objectIdentifier)} {ref.propertyIdentifier}"
            if getattr(ref, "deviceIdentifier", None) is not None:
                text = f"device,{int(ref.deviceIdentifier[1])} " + text
            refs.append(text)
        return {
            "name": format_value(get("object-name")) if get("object-name") is not None else "",
            "description": format_value(get("description")) if get("description") is not None else "",
            "present": bd.atomic_text(get("present-value")), "default": bd.atomic_text(default),
            "kind": kind or "real", "kindText": tr(bd.KINDS.get(kind or "real", kind)),
            "period": (tr("dal {0} al {1}").format(bd.date_text(period.startDate), bd.date_text(period.endDate)) if period is not None else ""),
            "periodStart": bd.date_text(period.startDate) if period is not None else "",
            "periodEnd": bd.date_text(period.endDate) if period is not None else "",
            "weekly": bd.weekly_rows(weekly), "exceptions": [bd.special_event(e) for e in exceptions or []],
            "references": refs, "priority": int(get("priority-for-writing") or 16),
            "outOfService": bool(get("out-of-service")),
        }

    def _whole(self, instance, oid, prop, values):
        """Una proprieta' che si riscrive intera: None solo se il dispositivo non ce l'ha. Se non si
        legge e' un errore: mostrata vuota, un Salva cancellerebbe quello che c'e' nel dispositivo."""
        value = values.get((object_text(oid), prop))
        if value is not None and not isinstance(value, ErrorType):
            return value
        try:
            return self.read(instance, oid, prop)
        except BacnetError as exc:
            if exc.reason == "unknown-property":
                return None
            if prop == "date-list" or not (exc.reason in TOO_BIG or exc.category == "abort"):
                raise                                    # date-list e' una lista: non si legge a pezzi
        size = int(self.read(instance, oid, prop, 0))
        return [self.read(instance, oid, prop, i) for i in range(1, size + 1)]

    def _write_value(self, instance, oid, prop, value, index=None):
        address = self.address_of(instance)
        oid = _oid(oid)
        app = self.app

        async def ask():
            result = await app.write_property(address, oid, prop, value, index)
            if isinstance(result, ErrorRejectAbortNack):
                raise result
            if isinstance(result, str):
                raise BacnetError("value", tr("proprietà {0} non scrivibile da qui ({1})").format(prop, result.strip('-')))

        self._call(ask())

    def schedule_write_weekly(self, instance, oid, days, kind):
        """Scrive la settimana intera: days = 7 liste [{time, value}]."""
        try:
            weekly = bd.make_weekly(days, kind)
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        self._write_value(instance, oid, "weekly-schedule", ArrayOf(DailySchedule)(weekly))

    def schedule_write_exceptions(self, instance, oid, items, kind):
        """Scrive le eccezioni: items = [{kind, date, end, month, week, day, calendar, priority, values}]."""
        try:
            events = [bd.make_special_event(item, kind) for item in items]
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        self._write_value(instance, oid, "exception-schedule", ArrayOf(SpecialEvent)(events))

    def schedule_write_default(self, instance, oid, text, kind):
        try:
            value = bd.make_atomic(kind, text)
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        self._write_value(instance, oid, "schedule-default", AnyAtomic(value))

    def calendar_read(self, instance, oid):
        oid = _oid(oid)
        values = self.read_multiple(instance, [(oid, ["object-name", "description", "present-value", "date-list"])])

        def get(prop):
            value = values.get((object_text(oid), prop))
            return None if isinstance(value, ErrorType) else value

        return {
            "name": format_value(get("object-name")) if get("object-name") is not None else "",
            "description": format_value(get("description")) if get("description") is not None else "",
            "present": bool(get("present-value")) if get("present-value") is not None else None,
            "entries": [bd.calendar_entry(e) for e in self._whole(instance, oid, "date-list", values) or []],
        }

    def calendar_write(self, instance, oid, entries):
        """Scrive date-list: entries = [{kind: date|range|weeknday, ...}]."""
        try:
            items = [bd.make_calendar_entry(e) for e in entries]
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        self._write_value(instance, oid, "date-list", ListOf(CalendarEntry)(items))

    # --- allarmi ed eventi
    def events(self, instance):
        """Allarmi ed eventi attivi o da riconoscere (GetEventInformation, a
        pagine); se il dispositivo non lo ha, GetAlarmSummary."""
        address = self.address_of(instance)
        rows, method, last = [], "GetEventInformation", None
        try:
            for _ in range(50):                          # al massimo 50 pagine
                request = GetEventInformationRequest(destination=address)
                if last is not None:
                    request.lastReceivedObjectIdentifier = last
                ack = self._ask(request)
                for summary in ack.listOfEventSummaries or []:
                    stamps = list(summary.eventTimeStamps or [])
                    rows.append({
                        "object": object_text(summary.objectIdentifier), "short": object_short(summary.objectIdentifier),
                        "state": str(summary.eventState),
                        "acked": [bd._bit(summary.acknowledgedTransitions, i) for i in range(3)],
                        "times": [bd.timestamp_text(t) for t in stamps] + [""] * (3 - len(stamps)),
                        "notifyType": str(summary.notifyType),
                        "enabled": [bd._bit(summary.eventEnable, i) for i in range(3)],
                        "priorities": [int(p) for p in summary.eventPriorities or []],
                    })
                    last = summary.objectIdentifier
                if not ack.moreEvents:
                    break
        except BacnetError as exc:
            if exc.category != "reject" or rows:
                raise
            method = "GetAlarmSummary"
            ack = self._ask(GetAlarmSummaryRequest(destination=address))
            for summary in ack.listOfAlarmSummaries or []:
                rows.append({
                    "object": object_text(summary.objectIdentifier), "short": object_short(summary.objectIdentifier),
                    "state": str(summary.alarmState),
                    "acked": [bd._bit(summary.acknowledgedTransitions, i) for i in range(3)],
                    "times": ["", "", ""], "notifyType": "alarm", "enabled": [True, True, True], "priorities": [],
                })
        if rows:
            oids = [parse_object(r["object"]) for r in rows]
            requests = [(o, ["object-name", "present-value"] if str(o[0]) in VALUE_TYPES else ["object-name"])
                        for o in oids]
            try:
                values = self.read_multiple(instance, requests)
            except BacnetError:
                values = {}
            for row in rows:
                name = values.get((row["object"], "object-name"))
                value = values.get((row["object"], "present-value"))
                row["name"] = format_value(name) if name is not None and not isinstance(name, ErrorType) else ""
                row["value"] = format_value(value) if value is not None and not isinstance(value, ErrorType) else ""
        return {"rows": rows, "method": method}

    def acknowledge(self, instance, oid):
        """Riconosce un allarme: un AcknowledgeAlarm per ogni transizione in sospeso
        (allarme, guasto, rientro), o quella dello stato attuale se non si sa quali sono.
        Lo stato e l'ora dell'evento si rileggono dall'oggetto, come vuole lo standard."""
        address = self.address_of(instance)
        oid = _oid(oid)
        values = self.read_multiple(instance, [(oid, ["event-state", "event-time-stamps", "acked-transitions"])])
        state = values.get((object_text(oid), "event-state"))
        stamps = values.get((object_text(oid), "event-time-stamps"))
        if isinstance(state, ErrorType) or isinstance(stamps, ErrorType) or state is None or stamps is None:
            raise BacnetError("error", tr("l'oggetto non ha event-state o event-time-stamps: non è un allarme"))
        state = str(state)
        error = None
        for transition in (unacked_transitions(values.get((object_text(oid), "acked-transitions")))
                           or [transition_of(state)]):
            acked_state = state if transition_of(state) == transition else \
                {"to-normal": "normal", "to-fault": "fault"}.get(transition, "offnormal")
            request = AcknowledgeAlarmRequest(
                acknowledgingProcessIdentifier=1, eventObjectIdentifier=oid, eventStateAcknowledged=acked_state,
                timeStamp=list(stamps)[TRANSITIONS.index(transition)], acknowledgmentSource=CharacterString(NAME),
                timeOfAcknowledgment=TimeStamp(dateTime=bd.make_datetime()), destination=address)
            try:
                self._ask(request)
            except BacnetError as exc:
                if exc.category == "timeout":
                    raise
                error = error or exc                     # una transizione rifiutata non ferma le altre
        if error:
            raise error

    def _recipient(self, instance):
        """L'app come destinatario: per indirizzo sulla rete locale, per
        device dietro un router (il dispositivo lo trova con un Who-Is)."""
        address = self.address_of(instance)
        if remote_network(address) is not None or not self.own_mac:
            return Recipient(device=ObjectIdentifier(f"device,{CLIENT_INSTANCE}"))
        return Recipient(address=DeviceAddress(networkNumber=0, macAddress=self.own_mac))

    @staticmethod
    def _is_me(destination, recipient):
        mine = recipient
        other = destination.recipient
        if getattr(mine, "_choice", None) != getattr(other, "_choice", None):
            return False
        if mine._choice == "device":
            return tuple(mine.device) == tuple(other.device)
        return bytes(mine.address.macAddress) == bytes(other.address.macAddress)

    def alarm_subscribe(self, instance, classes, on=True):
        """Aggiunge (o toglie) l'app dalla recipient-list delle notification
        class indicate -> quante sono cambiate."""
        recipient = self._recipient(instance)
        changed = 0
        for number in classes:
            oid = ObjectIdentifier(f"notification-class,{int(number)}")
            current = list(self.read(instance, oid, "recipient-list") or [])
            mine = [d for d in current if self._is_me(d, recipient)]
            if on and mine or not on and not mine:
                continue
            if on:
                current.append(Destination(
                    validDays=[1] * 7, fromTime=Time((0, 0, 0, 0)), toTime=Time((23, 59, 59, 99)), recipient=recipient,
                    processIdentifier=1, issueConfirmedNotifications=False, transitions=[1, 1, 1]))
            else:
                current = [d for d in current if not self._is_me(d, recipient)]
            self._write_value(instance, oid, "recipient-list", ListOf(Destination)(current))
            changed += 1
        return changed

    def alarm_subscriptions(self, instance, classes):
        """{numero: iscritto?} per le notification class indicate."""
        recipient = self._recipient(instance)
        out = {}
        for number in classes:
            oid = ObjectIdentifier(f"notification-class,{int(number)}")
            try:
                current = list(self.read(instance, oid, "recipient-list") or [])
            except BacnetError:
                out[int(number)] = None
                continue
            out[int(number)] = any(self._is_me(d, recipient) for d in current)
        return out

    # --- comandi al dispositivo
    def time_sync(self, instance=None, utc=False):
        """TimeSynchronization (ora locale) o UTCTimeSynchronization; senza
        istanza in broadcast a tutti."""
        self._need()
        target = self.address_of(instance) if instance is not None else GlobalBroadcast()
        from datetime import datetime, timezone
        if utc:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            request = UTCTimeSynchronizationRequest(time=DateTime(now), destination=target)
        else:
            request = TimeSynchronizationRequest(time=bd.make_datetime(), destination=target)
        self._send(request)

    def device_time(self, instance):
        """-> (testo dell'ora del dispositivo, differenza col PC in secondi o None)."""
        oid = ObjectIdentifier(f"device,{int(instance)}")
        values = self.read_multiple(instance, [(oid, ["local-date", "local-time", "utc-offset",
                                                     "daylight-savings-status"])])
        date = values.get((object_text(oid), "local-date"))
        clock = values.get((object_text(oid), "local-time"))
        if date is None or clock is None or isinstance(date, ErrorType) or isinstance(clock, ErrorType):
            return tr("il dispositivo non dice che ora ha"), None
        stamp = DateTime(date=date, time=clock)
        epoch = bd.datetime_epoch(stamp)
        return bd.datetime_text(stamp), (epoch - time.time()) if epoch is not None else None

    def reinitialize(self, instance, state="warmstart", password=""):
        """ReinitializeDevice: coldstart, warmstart, start-backup... con password se serve."""
        address = self.address_of(instance)
        request = ReinitializeDeviceRequest(reinitializedStateOfDevice=state, destination=address)
        if password:
            request.password = CharacterString(password)
        self._ask(request)

    def communication_control(self, instance, state="enable", minutes=0, password=""):
        """DeviceCommunicationControl: enable, disable, disable-initiation; minutes 0 = finche' non si riattiva."""
        address = self.address_of(instance)
        request = DeviceCommunicationControlRequest(enableDisable=state, destination=address)
        if minutes:
            request.timeDuration = int(minutes)
        if password:
            request.password = CharacterString(password)
        self._ask(request)

    # --- scrittura multipla
    def write_multiple(self, instance, items):
        """WritePropertyMultiple: items = [(oggetto, proprieta', testo, priorita', indice)].
        Se il dispositivo non lo ha, una WriteProperty per voce. -> "WPM" o "WP"."""
        address = self.address_of(instance)
        specs = {}
        order = []
        for oid, prop, text, priority, index in items:
            oid = _oid(oid)
            # 7.18.4: come write(), priorita' da 1 a 16 (prima qui non si controllava)
            if priority is not None and not 1 <= int(priority) <= 16:
                raise BacnetError("value", tr("priorità fuori da 1–16"))
            value = self._convert(oid, prop, text, priority, index)
            pv = PropertyValue(propertyIdentifier=prop, value=AnyValue(AnyValue.cast(value)))
            if index is not None:
                pv.propertyArrayIndex = int(index)
            if priority is not None:
                pv.priority = int(priority)
            key = object_text(oid)
            if key not in specs:
                specs[key] = (oid, [])
                order.append(key)
            specs[key][1].append(pv)
        request = WritePropertyMultipleRequest(
            listOfWriteAccessSpecs=[WriteAccessSpecification(objectIdentifier=specs[k][0], listOfProperties=specs[k][1])
                                    for k in order], destination=address)
        try:
            self._ask(request)
            return "WPM"
        except BacnetError as exc:
            if not (exc.category == "reject" and exc.reason == "unrecognized-service"):
                raise
        done = []
        for oid, prop, text, priority, index in items:
            try:
                self.write(instance, oid, prop, text, priority, index)
            except BacnetError as exc:
                # 7.18.4: senza WPM, se una scrittura a meta' fallisce si dice quali sono gia' scritti
                if not done:
                    raise
                raise BacnetError(exc.category, tr("{0} (già scritti: {1})").format(
                    exc.message, ", ".join(done)), exc.reason) from None
            done.append(object_text(_oid(oid)))
        return "WP"

    # --- file
    def file_read(self, instance, oid, progress=None, chunk=1024):
        """Scarica un oggetto File -> bytes (accesso a flusso o a record)."""
        address = self.address_of(instance)
        oid = _oid(oid)
        values = self.read_multiple(instance, [(oid, ["file-size", "file-access-method", "record-count"])])
        size = values.get((object_text(oid), "file-size"))
        size = int(size) if size is not None and not isinstance(size, ErrorType) else 0
        method = str(values.get((object_text(oid), "file-access-method")) or "stream-access")
        data = bytearray()
        position = 0
        for _ in range(100000):
            if method == "record-access":
                access = AtomicReadFileRequestAccessMethodChoice(recordAccess=AtomicReadFileRequestAccessMethodChoiceRecordAccess(
                    fileStartRecord=position, requestedRecordCount=16))
            else:
                access = AtomicReadFileRequestAccessMethodChoice(streamAccess=AtomicReadFileRequestAccessMethodChoiceStreamAccess(
                    fileStartPosition=position, requestedOctetCount=chunk))
            try:
                ack = self._ask(AtomicReadFileRequest(fileIdentifier=oid, accessMethod=access, destination=address))
            except BacnetError as exc:
                if (exc.reason in TOO_BIG or exc.category == "abort") and chunk > 64:
                    chunk //= 2
                    continue
                raise
            if method == "record-access":
                records = list(ack.accessMethod.recordAccess.fileRecordData or [])
                data += b"\n".join(bytes(r) for r in records) + (b"\n" if records else b"")
                position += len(records)
                got = len(records)
            else:
                piece = bytes(ack.accessMethod.streamAccess.fileData or b"")
                data += piece
                position += len(piece)
                got = len(piece)
            if progress:
                progress(len(data), size)
            if ack.endOfFile or got == 0:
                break
        return bytes(data)

    def file_write(self, instance, oid, data, progress=None, chunk=1024):
        """Scrive un oggetto File (accesso a flusso): prima lo svuota (file-size = 0) se si puo'."""
        address = self.address_of(instance)
        oid = _oid(oid)
        try:
            self._write_value(instance, oid, "file-size", Unsigned(0))
        except BacnetError as exc:
            if exc.category == "timeout":
                raise
        position = 0
        data = bytes(data)
        while position < len(data) or position == 0:
            piece = data[position:position + chunk]
            access = AtomicWriteFileRequestAccessMethodChoice(streamAccess=AtomicWriteFileRequestAccessMethodChoiceStreamAccess(
                fileStartPosition=position, fileData=OctetString(piece)))
            try:
                self._ask(AtomicWriteFileRequest(fileIdentifier=oid, accessMethod=access, destination=address))
            except BacnetError as exc:
                if (exc.reason in TOO_BIG or exc.category == "abort") and chunk > 64:
                    chunk //= 2
                    continue
                raise
            position += len(piece)
            if progress:
                progress(position, len(data))
            if not piece:
                break

    # --- creazione ed eliminazione
    def create_object(self, instance, object_type, number=None, name=""):
        """CreateObject: tipo (analog-value, AV...) e, se si vuole, numero e nome -> 'tipo,istanza'."""
        address = self.address_of(instance)
        kind = str(object_type or "").strip().lower()
        kind = {v.lower(): k for k, v in OBJECT_ABBREV.items()}.get(kind, kind)
        try:
            ObjectType(kind)
        except (ValueError, KeyError, TypeError):
            raise BacnetError("value", tr("tipo di oggetto \"{0}\" sconosciuto").format(object_type)) from None
        if number is not None and str(number).strip():
            specifier = CreateObjectRequestObjectSpecifier(objectIdentifier=ObjectIdentifier(f"{kind},{int(number)}"))
        else:
            specifier = CreateObjectRequestObjectSpecifier(objectType=kind)
        request = CreateObjectRequest(objectSpecifier=specifier, destination=address)
        if name:
            request.listOfInitialValues = [PropertyValue(propertyIdentifier="object-name",
                                                         value=AnyValue(AnyValue.cast(CharacterString(name))))]
        ack = self._ask(request)
        return object_text(ack.objectIdentifier)

    def delete_object(self, instance, oid):
        address = self.address_of(instance)
        oid = _oid(oid)
        self._ask(DeleteObjectRequest(objectIdentifier=oid, destination=address))

    # --- viste strutturate
    def structured_view(self, instance, oids, names=None):
        """L'albero delle Structured View: [{depth, kind, key, label}] in ordine
        di visita; gli oggetti di altri dispositivi restano solo come etichetta."""
        names = dict(names or {})
        views = [o for o in oids if str(o[0]) == "structured-view"]
        if not views:
            return []
        values = self.read_multiple(instance, [(v, ["object-name", "subordinate-list", "subordinate-annotations",
                                                    "node-type"]) for v in views])
        children, referenced = {}, set()
        for view in views:
            key = object_text(view)
            subs = values.get((key, "subordinate-list"))
            notes = values.get((key, "subordinate-annotations"))
            subs = [] if subs is None or isinstance(subs, ErrorType) else list(subs)
            notes = [] if notes is None or isinstance(notes, ErrorType) else [format_value(n) for n in notes]
            items = []
            for i, ref in enumerate(subs):
                device = getattr(ref, "deviceIdentifier", None)
                sub_key = object_text(ref.objectIdentifier)
                remote = device is not None and int(device[1]) != int(instance)
                items.append((sub_key, remote, int(device[1]) if remote else None, notes[i] if i < len(notes) else ""))
                if not remote:
                    referenced.add(sub_key)
            children[key] = items
            name = values.get((key, "object-name"))
            if name is not None and not isinstance(name, ErrorType):
                names[key] = format_value(name)
        roots = [object_text(v) for v in views if object_text(v) not in referenced] or [object_text(views[0])]
        nodes, seen = [], set()

        def visit(key, depth, remote_device=None, note=""):
            is_view = key in children and remote_device is None
            label = names.get(key, "")
            short = object_short(parse_object(key))
            text = (f"device,{remote_device} " if remote_device is not None else "") + short \
                + (f"  {label}" if label else "") + (f"  ({note})" if note else "")
            nodes.append({"depth": depth, "kind": "view" if is_view else "remote" if remote_device else "object",
                          "key": key, "label": text})
            if not is_view or key in seen:
                return
            seen.add(key)
            for sub_key, remote, device, sub_note in children[key]:
                visit(sub_key, depth + 1, device, sub_note)

        for root in roots:
            visit(root, 0)
        return nodes


def _interval_text(centiseconds):
    seconds = centiseconds / 100.0
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{int(seconds // 3600)} h"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{int(seconds // 60)} min"
    return f"{seconds:g} s"
