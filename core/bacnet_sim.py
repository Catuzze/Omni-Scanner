"""Dispositivi BACnet simulati (dalla 7.0).

Servono a tre cose: la Demo (piu' dispositivi su una rete virtuale, senza
porte), il Simulatore (un dispositivo vero sulla rete, per provare un
supervisore o una LogicMachine in ufficio) e i test.

Ogni dispositivo ha un profilo: oggetti tipici di un impianto (regolatore
ambiente, centrale termica, contatore di energia, luci di un piano, fan coil).
Gli ingressi cambiano da soli (una sinusoide lenta, un contatore che cresce,
un contatto che scatta ogni tanto); uscite e setpoint restano come li scrive
un client, con la priority-array vera.

Dalla 7.0-beta2 i dispositivi hanno anche quello che si prova con il client:
registri (trend log, letti con ReadRange), orari e calendari, allarmi sui
limiti con le notification class (GetEventInformation, AcknowledgeAlarm,
notifiche), file (AtomicReadFile/WriteFile), viste strutturate, oggetti
creati e cancellati dall'esterno, ora del dispositivo (TimeSynchronization),
riavvio (ReinitializeDevice) e DeviceCommunicationControl con password.
Nella Demo c'e' anche un router con due fan coil su un'altra rete (2001),
come i dispositivi MS/TP dietro un router BACnet/IP.

Dalla 7.16 i profili hanno l'impianto dietro (core/bacnet_plant.py): le misure seguono comandi e
setpoint, alcune uscite hanno lo stato reale con l'allarme "comando non eseguito", e dalla pagina
Simulatore si simulano guasti di oggetti e dispositivi.
"""
import asyncio
import json
import math
import re
import time
from collections import deque
from functools import partial
from datetime import datetime, timezone

from bacpypes3.apdu import (
    AtomicReadFileACK, AtomicWriteFileACK, CreateObjectACK, CreateObjectError,
    DeviceCommunicationControlRequest, GetAlarmSummaryACK, GetEventInformationACK, IAmRequest, IHaveRequest,
    ReadRangeACK, ReinitializeDeviceRequest, SimpleAckPDU, WhoHasRequest, WhoIsRequest,
    WritePropertyMultipleError,
)
from bacpypes3.app import Application
from bacpypes3 import basetypes as bt
from bacpypes3.basetypes import (
    AtomicReadFileACKAccessMethodChoice, AtomicReadFileACKAccessMethodRecordAccess,
    AtomicReadFileACKAccessMethodStreamAccess, DateRange, DeviceObjectPropertyReference, DeviceObjectReference,
    EngineeringUnits, ErrorType, GetAlarmSummaryAlarmSummary, GetEventInformationEventSummary, LogData, LogDataLogData, LogMultipleRecord, LogRecord,
    ResultFlags, TimeStamp,
)
from bacpypes3.constructeddata import Any as AnyValue, AnyAtomic, ListOf
from bacpypes3.errors import ExecutionError, UnrecognizedService
from bacpypes3.local.analog import (
    AnalogInputObject, AnalogInputObjectIR, AnalogOutputObject, AnalogValueObject, AnalogValueObjectCmd,
)
from bacpypes3.local.binary import BinaryInputObject, BinaryInputObjectIR, BinaryOutputObject, BinaryValueObject
from bacpypes3.local.cmd import Commandable
from bacpypes3.local.cov import GenericCriteria
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.multistate import MultiStateInputObject, MultiStateOutputObject, MultiStateValueObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.object import (
    CalendarObject, FileObject, NotificationClassObject, ScheduleObject, StructuredViewObject, TrendLogMultipleObject,
    TrendLogObject,
)
from bacpypes3.primitivedata import CharacterString, Date, Null, ObjectIdentifier, OctetString, Time, Unsigned

from . import bacnet_data as bd
from .bacnet_plant import FeedbackBinaryOutput, held, make_plant, rounded
from .bacnet import (
    BacnetError, LoopThread, check_port, drop_virtual_network, ensure_virtual_network, format_units, format_value,
    ip_port, object_short, parse_interface, transition_of, virtual_port,
)
from .edizione import CURRENT as EDITION, DEMO_BRAND
from .i18n import N_, tr

VENDOR = f"{DEMO_BRAND} Demo Devices"
# 7.16: i problemi che si simulano dalla pagina Simulatore. Di un dispositivo: non risponde,
# risponde lento, rifiuta le scritture, non ha il COV. Di un oggetto: guasto (reliability),
# bloccato (il simulatore non lo muove piu', un'uscita non segue il comando), fuori servizio.
DEVICE_FAULTS = {"offline": N_("non risponde"), "slow": N_("risponde lento"), "readonly": N_("rifiuta le scritture"),
                 "nocov": N_("senza COV")}
OBJECT_FAULTS = {"fault": N_("guasto"), "frozen": N_("bloccato"), "oos": N_("fuori servizio")}
SLOW_S = 1.5                 # "risponde lento": sotto il timeout di 2 s del client, ma si sente
TICK_S = 1.0
DEMO_LOG_S = 10              # nella Demo i registri scrivono ogni 10 s (in impianto di solito 15 min)
DEMO_HISTORY_S = 3600        # e partono con l'ultima ora gia' registrata
QUICK_HISTORY_S = 600        # 7.12: i dispositivi del Simulatore (anche 100 insieme) con 10 minuti


def _wave(mean, amplitude, period, phase=0.0):
    return lambda t: mean + amplitude * math.sin(2 * math.pi * t / period + phase)


def _counter(start, per_second):
    return lambda t: start + per_second * t


def _toggle(period, on_fraction=0.3, phase=0.0):
    return lambda t: "active" if ((t + phase) % period) < period * on_fraction else "inactive"


def _flags():
    return {"statusFlags": [0, 0, 0, 0], "eventState": "normal", "outOfService": False}


def _ai(n, name, units, signal, cov=0.1, value=None, alarm=None):
    props = {"units": units, "covIncrement": cov}
    if alarm:
        props["_alarm"] = alarm
    return ("ai", n, name, props, signal, value)


WEEKDAYS = range(5)


def _week(workdays, saturday=(), sunday=()):
    """Orario settimanale: le stesse fasce dal lunedi' al venerdi'."""
    return [list(workdays) for _ in WEEKDAYS] + [list(saturday), list(sunday)]


HOLIDAYS = [
    {"kind": "date", "date": "01/01/*"}, {"kind": "date", "date": "25/04/*"}, {"kind": "date", "date": "01/05/*"},
    {"kind": "date", "date": "02/06/*"}, {"kind": "date", "date": "15/08/*"}, {"kind": "date", "date": "08/12/*"},
    {"kind": "date", "date": "25/12/*"}, {"kind": "date", "date": "26/12/*"},
    {"kind": "range", "date": "10/08/2026", "end": "21/08/2026"},
]

# (tipo, istanza, nome, proprieta', segnale nel tempo o None, valore iniziale)
PROFILES = {
    "Regolatore ambiente": {
        "model": "RA-200", "objects": [
            _ai(1, N_("Temperatura ambiente"), "degrees-celsius", _wave(21.5, 1.2, 1500), 0.2),
            _ai(2, N_("Umidità relativa"), "percent-relative-humidity", _wave(46, 4, 2400, 1.0), 1.0),
            _ai(3, "CO2", "parts-per-million", _wave(620, 180, 1200, 2.0), 20,
                alarm={"high": 760.0, "deadband": 20.0, "nc": 1}),
            ("avc", 1, "Setpoint comfort", {"units": "degrees-celsius", "relinquishDefault": 21.0}, None, 21.0),
            ("avc", 2, "Setpoint economy", {"units": "degrees-celsius", "relinquishDefault": 18.0}, None, 18.0),
            # 7.16: la finestra si apre per 2 minuti ogni 25, la presenza c'e' 9 minuti ogni 15
            ("bi", 1, N_("Finestra aperta"), {"activeText": N_("Aperta"), "inactiveText": N_("Chiusa")},
             _toggle(1500, 0.08, 600), "inactive"),
            ("bo", 1, "Valvola radiatore", {"activeText": N_("Aperta"), "inactiveText": N_("Chiusa"),
                                            "_feedback": {"travel": 20, "delay": 60, "nc": 1}}, None, "inactive"),
            ("bvc", 1, "Presenza", {"activeText": N_("Occupato"), "inactiveText": N_("Libero")}, _toggle(900, 0.6),
             "active"),
            ("msv", 1, "Modo", {"stateText": [N_("Spento"), "Comfort", "Economy", "Antigelo"]}, None, 2),
            ("msv", 2, N_("Occupazione da orario"), {"stateText": [N_("Occupato"), N_("Non occupato"), "Festivo"]}, None, 2),
            ("tl", 1, N_("Registro temperatura"), {"log": ("ai", 1)}, None, None),
            ("tl", 2, N_("Registro CO2"), {"log": ("ai", 3)}, None, None),
            ("sch", 1, "Orario occupazione", {
                "kind": "unsigned", "default": 2, "target": ("msv", 2),
                "weekly": _week([("07:30", 1), ("19:00", 2)], [("08:30", 1), ("13:00", 2)]),
                "exceptions": [{"kind": "calendar", "calendar": 1, "priority": 5, "values": [("00:00", 3)]}]},
             None, None),
            ("cal", 1, N_("Festività"), {"entries": HOLIDAYS}, None, None),
            ("nc", 1, N_("Allarmi ambiente"), {"priority": [3, 3, 10], "ack": [1, 1, 0]}, None, None),
            ("file", 1, "parametri.ini", {"content": (
                f"; {DEMO_BRAND} Demo RA-200\r\n[regolazione]\r\nbanda_proporzionale=2.0\r\ntempo_integrale=600\r\n"
                "[comfort]\r\nsetpoint=21.0\r\n[economy]\r\nsetpoint=18.0\r\n")}, None, None),
            ("sv", 1, "Ufficio", {"node": "room", "subs": [("structured-view", 2), ("structured-view", 3),
                                                           ("structured-view", 4)]}, None, None),
            ("sv", 2, "Misure", {"node": "collection", "subs": [("analog-input", 1), ("analog-input", 2),
                                                                ("analog-input", 3), ("trend-log", 1),
                                                                ("trend-log", 2)]}, None, None),
            ("sv", 3, "Regolazione", {"node": "collection", "subs": [
                ("analog-value", 1), ("analog-value", 2), ("multi-state-value", 1), ("schedule", 1),
                ("calendar", 1), ("multi-state-value", 2)]}, None, None),
            ("sv", 4, "Campo", {"node": "collection", "subs": [("binary-input", 1), ("binary-output", 1),
                                                               ("binary-value", 1)]}, None, None),
        ]},
    "Centrale termica": {
        "model": "CT-500", "password": "bacnet", "drift_s": -7 * 60, "objects": [
            _ai(1, "Temperatura mandata", "degrees-celsius", _wave(62, 2, 900), 0.5,
                alarm={"high": 67.5, "deadband": 0.5, "nc": 1}),
            _ai(2, "Temperatura ritorno", "degrees-celsius", _wave(51, 2.5, 900, 2.2), 0.5),
            _ai(3, "Temperatura esterna", "degrees-celsius", _wave(6, 2, 2400, 2.0), 0.2),
            _ai(4, "Pressione impianto", "bars", _wave(1.8, 0.08, 600), 0.02,
                alarm={"low": 1.74, "deadband": 0.01, "nc": 1}),
            ("ao", 1, "Valvola miscelatrice", {"units": "percent", "relinquishDefault": 0.0}, None, 35.0),
            ("bo", 1, "Pompa circolazione", {"activeText": "In marcia", "inactiveText": "Ferma",
                                             "_feedback": {"travel": 5, "delay": 15, "nc": 1}}, None, "active"),
            ("bo", 2, "Bruciatore", {"activeText": N_("Acceso"), "inactiveText": N_("Spento"),
                                     "_feedback": {"travel": 10, "delay": 30, "nc": 1}}, None, "active"),
            # 7.16: un blocco di 90 s ogni mezz'ora (il primo dopo 15 minuti)
            ("bi", 1, "Blocco bruciatore", {"activeText": N_("Allarme"), "inactiveText": N_("Normale"),
                                            "_alarm": {"value": "active", "nc": 1}},
             _toggle(1800, 0.05, 900), "inactive"),
            ("msv", 1, "Stagione", {"stateText": [N_("Spento"), "Inverno", "Estate"]}, None, 2),
            ("tl", 1, N_("Registro mandata"), {"log": ("ai", 1)}, None, None),
            ("tl", 2, N_("Registro esterna"), {"log": ("ai", 3)}, None, None),
            ("nc", 1, N_("Allarmi centrale"), {"priority": [2, 2, 10], "ack": [1, 1, 1]}, None, None),
            ("file", 1, "registro_eventi.csv", {"read_only": True, "content": (
                N_("data;evento\r\n2026-09-20 06:12;avvio bruciatore\r\n2026-09-21 02:40;blocco bruciatore\r\n"
                "2026-09-21 02:55;riarmo manuale\r\n"))}, None, None),
        ]},
    "Contatore energia": {
        "model": "EM-3", "objects": [
            _ai(1, "Potenza attiva", "kilowatts", _wave(36, 9, 60), 0.5),
            _ai(2, "Energia attiva", "kilowatt-hours", _counter(125430.0, 0.01), 0.1),
            _ai(3, "Tensione L1", "volts", _wave(230.5, 1.5, 700), 0.5),
            _ai(4, "Corrente L1", "amperes", _wave(52, 12, 900, 0.3), 0.5),
            _ai(5, "Frequenza", "hertz", _wave(50.0, 0.04, 500), 0.02),
            _ai(6, N_("Fattore di potenza"), "no-units", _wave(0.93, 0.03, 90), 0.01),
            ("tl", 1, N_("Registro energia"), {"log": ("ai", 2)}, None, None),
            ("tlm", 1, N_("Registro rete"), {"log": [("ai", 3), ("ai", 4), ("ai", 5)]}, None, None),
        ]},
    "Luci di piano": {
        "model": "LC-24", "objects": (
            [("bo", n, f"Luce zona {n}", {"activeText": "Accesa", "inactiveText": "Spenta"}, None,
              "active" if n % 3 == 0 else "inactive") for n in range(1, 25)]
            + [("bi", n, f"Presenza zona {n}", {"activeText": "Presenza", "inactiveText": N_("Nessuno")},
                _toggle(60 + 7 * n, 0.4, 11 * n), "inactive") for n in range(1, 25)]
            + [("sch", 1, "Orario luci", {
                "kind": "enumerated", "default": "inactive", "target": None,
                "weekly": _week([("07:00", "active"), ("20:00", "inactive")]),
                "exceptions": []}, None, None),
               ("sv", 1, "Piano 2", {"node": "floor", "subs": [("structured-view", 2), ("structured-view", 3)]},
                None, None),
               ("sv", 2, "Zona nord", {"node": "zone", "subs": [(t, n) for n in range(1, 13)
                                                                for t in ("binary-output", "binary-input")]},
                None, None),
               ("sv", 3, "Zona sud", {"node": "zone", "subs": [(t, n) for n in range(13, 25)
                                                               for t in ("binary-output", "binary-input")]},
                None, None)]
        )},
    "Fan coil": {
        "model": "FC-10 (MS/TP)", "objects": [
            _ai(1, "Temperatura aria", "degrees-celsius", _wave(22.5, 0.8, 1200), 0.2),
            ("avc", 1, "Setpoint", {"units": "degrees-celsius", "relinquishDefault": 22.0}, None, 22.0),
            ("msv", 1, N_("Velocità"), {"stateText": [N_("Spento"), "Bassa", "Media", "Alta"]}, None, 3),
            ("bo", 1, "Valvola", {"activeText": N_("Aperta"), "inactiveText": N_("Chiusa")}, None, "active"),
        ]},
}

# La rete della Demo: (istanza, nome, profilo, luogo)
DEMO_DEVICES = [
    (1001, "Regolatore ufficio 1", N_("Regolatore ambiente"), "Piano 1, ufficio 1"),
    (1002, "Regolatore sala riunioni", N_("Regolatore ambiente"), "Piano 1, sala riunioni"),
    (2001, N_("Centrale termica"), N_("Centrale termica"), "Locale caldaia"),
    (3001, "Contatore generale", "Contatore energia", "Quadro generale"),
    (4001, "Luci piano 2", N_("Luci di piano"), "Piano 2"),
]
# Il router della Demo e i dispositivi dietro di lui, sulla rete 2001 (come un bus MS/TP)
DEMO_ROUTER = (9001, "Router IP / MS/TP", "Locale tecnico")
DEMO_REMOTE_NETWORK = 2001
DEMO_ROUTED = [
    (5001, "Fan coil sala 1", "Fan coil", "Piano 3, sala 1"),
    (5002, "Fan coil sala 2", "Fan coil", "Piano 3, sala 2"),
]
DEMO_ALL = sorted([i for i, *_ in DEMO_DEVICES] + [DEMO_ROUTER[0]] + [i for i, *_ in DEMO_ROUTED])

class _CovNotify:
    """Notifiche COV che BACpypes3 0.0.110 non manda: status-flags e' calcolato al volo da out-of-service,
    reliability ed event-state, e nessuno avvisa chi e' iscritto; una scrittura dalla rete su un oggetto
    non comandabile salta gli avvisi di __setattr__."""
    _FLAG_SOURCES = ("outOfService", "reliability", "eventState")

    def _notify(self, attr, old, new):
        for monitor in list(self._property_monitors.get(attr, ())):
            monitor(old, new)

    def __setattr__(self, attr, value):
        if attr not in self._FLAG_SOURCES or not self._property_monitors.get("statusFlags"):
            super().__setattr__(attr, value)
            return
        before = self.statusFlags
        super().__setattr__(attr, value)
        after = self.statusFlags
        if list(before) != list(after):
            self._notify("statusFlags", before, after)

    async def write_property(self, attr, value, index=None, priority=None):
        attr = bt.PropertyIdentifier(attr).attr
        tracked = [name for name in (attr, "statusFlags") if self._property_monitors.get(name)]
        before = {name: getattr(self, name) for name in tracked}
        await super().write_property(attr, value, index, priority)
        for name in tracked:
            after = getattr(self, name)
            if (list(before[name]) != list(after)) if name == "statusFlags" else before[name] != after:
                self._notify(name, before[name], after)


class _InputWrites(_CovNotify):
    """Ingressi: present-value si scrive solo con out-of-service attivo (135, 12.2.4 e simili);
    in servizio il valore viene dal campo e il dispositivo risponde write-access-denied."""

    async def write_property(self, attr, value, index=None, priority=None):
        if bt.PropertyIdentifier(attr) == bt.PropertyIdentifier.presentValue and not self.outOfService:
            raise ExecutionError(errorClass="property", errorCode="writeAccessDenied")
        await super().write_property(attr, value, index, priority)


class SimAnalogInput(_InputWrites, AnalogInputObject):
    pass


class SimAnalogInputIR(_InputWrites, AnalogInputObjectIR):
    pass


class SimAnalogOutput(_CovNotify, AnalogOutputObject):
    pass


class SimAnalogValue(_CovNotify, AnalogValueObject):
    pass


class SimAnalogValueCmd(_CovNotify, AnalogValueObjectCmd):
    pass


class SimBinaryInput(_InputWrites, BinaryInputObject):
    pass


class SimBinaryInputIR(_InputWrites, BinaryInputObjectIR):
    pass


class SimBinaryOutput(_CovNotify, BinaryOutputObject):
    pass


class SimFeedbackBinaryOutput(_CovNotify, FeedbackBinaryOutput):
    pass


class SimBinaryValue(_CovNotify, BinaryValueObject):
    pass


class BinaryValueObjectCmd(_CovNotify, Commandable, BinaryValueObject):
    """Binary value comandabile, con l'array delle priorita'. Quello di
    BACpypes3 (BinaryValueObjectCmd) salta l'oggetto locale: niente COV e
    property-list. Come per il BO, un client che scrive con una priorita'
    vince sulla simulazione finche' non rilascia."""
    _required = ("priorityArray",)


# Multistato: in BACpypes3 0.0.110 il criterio COV e' quello con cov-increment, che questi
# oggetti non hanno, e l'iscrizione finisce in operational-problem. Come i binari: a ogni cambio.
class SimMultiStateInput(_InputWrites, MultiStateInputObject):
    _cov_criteria = GenericCriteria


class SimMultiStateOutput(_CovNotify, MultiStateOutputObject):
    _cov_criteria = GenericCriteria


class SimMultiStateValue(_CovNotify, MultiStateValueObject):
    _cov_criteria = GenericCriteria


class MultiStateValueObjectCmd(_CovNotify, Commandable, MultiStateValueObject):
    """Multi-state value comandabile (in BACpypes3 non c'e')."""
    _required = ("priorityArray",)
    _cov_criteria = GenericCriteria


_CLASSES = {
    "ai": SimAnalogInput, "ao": SimAnalogOutput, "avc": SimAnalogValueCmd,
    "bi": SimBinaryInput, "bo": SimBinaryOutput, "bv": SimBinaryValue, "bvc": BinaryValueObjectCmd,
    "msi": SimMultiStateInput, "mso": SimMultiStateOutput, "msv": SimMultiStateValue,
    "msvc": MultiStateValueObjectCmd,
}
_TYPES = {
    "ai": "analog-input", "ao": "analog-output", "avc": "analog-value", "bi": "binary-input",
    "bo": "binary-output", "bv": "binary-value", "bvc": "binary-value", "msi": "multi-state-input",
    "mso": "multi-state-output", "msv": "multi-state-value", "msvc": "multi-state-value", "tl": "trend-log",
    "tlm": "trend-log-multiple", "sch": "schedule", "cal": "calendar", "nc": "notification-class", "file": "file",
    "sv": "structured-view",
}
_NEVER = TimeStamp(dateTime=bd.make_datetime(0))


def _alarm_kwargs(alarm, limits=True):
    common = {"timeDelay": 0, "notificationClass": int(alarm.get("nc", 1)), "eventEnable": [1, 1, 1],
              "ackedTransitions": [1, 1, 1], "notifyType": "alarm", "eventTimeStamps": [_NEVER] * 3,
              "eventDetectionEnable": True}
    if not limits:
        return common
    if "value" in alarm:
        return dict(common, alarmValue=alarm["value"])
    high, low = alarm.get("high"), alarm.get("low")
    return dict(common, highLimit=float(high if high is not None else 1e9),
                lowLimit=float(low if low is not None else -1e9), deadband=float(alarm.get("deadband", 0.0)),
                limitEnable=[1 if low is not None else 0, 1 if high is not None else 0])


def _ref(kind_number):
    kind, number = kind_number
    return DeviceObjectPropertyReference(objectIdentifier=ObjectIdentifier(f"{_TYPES.get(kind, kind)},{number}"),
                                         propertyIdentifier="present-value")


def _watch_alarm(obj):
    """Gli allarmi li fa BACpypes3 (transizione, ora, notifiche) ma non toglie il
    "riconosciuto": lo si fa qui nel momento stesso in cui cambia event-state,
    se la notification class chiede il riconoscimento di quella transizione."""
    def changed(old, new):
        nc = getattr(obj, "_notification_class_object", None)
        if nc is None or str(old) == str(new):
            return
        index = ("to-offnormal", "to-fault", "to-normal").index(transition_of(new))
        required = list(nc.ackRequired or [0, 0, 0])
        if index < len(required) and required[index]:
            acked = [int(b) for b in obj.ackedTransitions]
            acked[index] = 0
            obj.ackedTransitions = acked

    obj._property_monitors["eventState"].append(changed)


def _schedule_value(kind, value):
    return AnyAtomic(bd.make_atomic(kind, str(value)))


def sim_text(text):
    """Un testo della Demo (nome, stato, luogo) nella lingua scelta quando la
    Demo parte: 'Luce zona 5' si traduce come 'Luce zona' + ' 5'."""
    if not isinstance(text, str) or not text:
        return text
    out = tr(text)
    match = re.fullmatch(r"(.*\D) (\d+)", text)
    if out == text and match and tr(match.group(1)) != match.group(1):
        out = f"{tr(match.group(1))} {match.group(2)}"
    return out


def sim_texts():
    """I testi della Demo che sim_text traduce (per tests/test_lingua.py): i
    nomi con un numero in fondo contano senza il numero."""
    texts = set()

    def add(text):
        match = re.fullmatch(r"(.*\D) (\d+)", text)
        texts.add(match.group(1) if match else text)

    for profile_name, profile in PROFILES.items():
        add(profile_name)
        for _kind, _number, name, props, _signal, _value in profile["objects"]:
            add(name)
            for key in ("activeText", "inactiveText"):
                if key in props:
                    add(props[key])
            for state in props.get("stateText", ()):
                add(state)
    for _instance, name, profile_name, location in DEMO_DEVICES + DEMO_ROUTED + [(None, *DEMO_ROUTER[1:2], None,
                                                                                    DEMO_ROUTER[2])]:
        add(name)
        add(location)
        if profile_name:
            add(profile_name)
    return texts


# ------------------------------------------------------------------ profilo personalizzato (7.1)
# I punti li sceglie il tecnico nella pagina Simulatore (o li copia da un
# dispositivo letto in Esplora): tipo, istanza, nome, unita' o testi degli
# stati, valore iniziale e come cambia nel tempo. Uscite e valori sono
# comandabili: un client che scrive con una priorita' vince sulla simulazione
# finche' non rilascia.
CUSTOM_PROFILE = N_("Personalizzato")
CUSTOM_FORMAT = EDITION.file_format("bacnet-sim")
MAX_POINTS = 500
# tipo BACnet -> sigla degli oggetti dei profili (classi in _CLASSES)
POINT_KINDS = {
    "analog-input": "ai", "analog-output": "ao", "analog-value": "avc",
    "binary-input": "bi", "binary-output": "bo", "binary-value": "bvc",
    "multi-state-input": "msi", "multi-state-output": "mso", "multi-state-value": "msvc",
}
# come cambia il valore nel tempo, per famiglia ("fisso": resta com'e')
BEHAVIOURS = {
    "analog": (N_("fisso"), N_("sinusoide"), N_("rampa"), N_("casuale")),
    "binary": (N_("fisso"), N_("alterna")),
    "multi": (N_("fisso"), N_("cicla")),
}
_ON = ("active", "1", "on", "true", "sì", "si", "yes", "acceso", "attivo")
_OFF = ("inactive", "0", "off", "false", "no", "spento", "inattivo")


def point_family(kind):
    """'analog', 'binary' o 'multi' dal tipo BACnet."""
    return "analog" if kind.startswith("analog") else "binary" if kind.startswith("binary") else "multi"


def _number(text, what):
    try:
        return float(str(text).strip().replace(",", "."))
    except ValueError:
        raise ValueError(tr("{0}: \"{1}\" non è un numero").format(tr(what), text)) from None


def _period(point):
    period = _number(point.get("period", ""), N_("periodo"))
    if period < 2:
        raise ValueError(tr("periodo di almeno 2 s"))
    return period


def _states(value):
    if isinstance(value, str):
        value = value.split(",")
    return [str(s).strip() for s in (value or []) if str(s).strip()]


def normalize_point(point):
    """Un punto del profilo personalizzato (dalla pagina o da un file) -> dict
    pulito; ValueError con il motivo se qualcosa non va."""
    kind = str(point.get("type", "")).strip()
    if kind not in POINT_KINDS:
        raise ValueError(tr("tipo di oggetto non previsto: {0}").format(kind or "—"))
    family = point_family(kind)
    raw_instance = str(point.get("instance", "")).strip()
    try:
        instance = int(raw_instance)
    except ValueError:
        raise ValueError(tr("istanza \"{0}\" non valida").format(raw_instance)) from None
    if not 0 <= instance <= 4194302:
        raise ValueError(tr("istanza fuori da 0–4194302"))
    behaviour = str(point.get("behaviour") or "fisso").strip()
    if behaviour not in BEHAVIOURS[family]:
        raise ValueError(tr("comportamento \"{0}\" non previsto per {1}").format(behaviour, kind))
    name = str(point.get("name", "")).strip() or f"{object_short((kind, instance))}"
    out = {"type": kind, "instance": instance, "name": name, "behaviour": behaviour}
    states = _states(point.get("states"))
    if family == "analog":
        units = str(point.get("units") or "no-units").strip()
        try:
            EngineeringUnits(units)
        except ValueError:
            raise ValueError(tr("unità \"{0}\" sconosciuta (per esempio degrees-celsius, percent, kilowatts)")
                             .format(units)) from None
        out.update(units=units, value=_number(point.get("value") or 0, N_("valore")))
        if behaviour != "fisso":
            low = _number(point.get("min", ""), N_("minimo"))
            high = _number(point.get("max", ""), N_("massimo"))
            if not low < high:
                raise ValueError(tr("il minimo deve essere sotto il massimo"))
            out.update(min=low, max=high, period=_period(point))
    elif family == "binary":
        if states and len(states) != 2:
            raise ValueError(tr("un binario ha due testi, spento e acceso: per esempio \"Ferma, In marcia\""))
        raw = str(point.get("value") or "inactive").strip()
        lowered = raw.lower()
        if lowered in _ON or (states and lowered == states[1].lower()):
            value = "active"
        elif lowered in _OFF or (states and lowered == states[0].lower()):
            value = "inactive"
        else:
            raise ValueError(tr("valore \"{0}\" non valido per un binario: active o inactive").format(raw))
        out.update(states=states, value=value)
        if behaviour != "fisso":
            out.update(period=_period(point))
    else:
        if len(states) < 2:
            raise ValueError(tr("un multistato ha almeno due stati, separati da virgole"))
        raw = str(point.get("value") or "1").strip()
        names = [s.lower() for s in states]
        if raw.lower() in names:
            value = names.index(raw.lower()) + 1
        else:
            try:
                value = int(raw)
            except ValueError:
                raise ValueError(tr("valore \"{0}\" non valido: il numero dello stato o il suo nome").format(raw)) from None
        if not 1 <= value <= len(states):
            raise ValueError(tr("valore fuori da 1–{0}").format(len(states)))
        out.update(states=states, value=value)
        if behaviour != "fisso":
            out.update(period=_period(point))
    return out


def check_points(points):
    """Tutti i punti, normalizzati, senza due volte lo stesso oggetto."""
    if len(points) > MAX_POINTS:
        raise ValueError(tr("al massimo {0} punti").format(MAX_POINTS))
    out, seen = [], set()
    for index, point in enumerate(points, start=1):
        try:
            clean = normalize_point(point)
        except ValueError as exc:
            raise ValueError(tr("punto {0}: {1}").format(index, exc)) from None
        key = (clean["type"], clean["instance"])
        if key in seen:
            raise ValueError(tr("punto {0}: {1} c'è già").format(index, object_short(key)))
        seen.add(key)
        out.append(clean)
    return out


def point_signal(point):
    """Il valore nel tempo (secondi dall'avvio) di un punto; None se fisso."""
    behaviour = point["behaviour"]
    if behaviour == "fisso":
        return None
    period = point["period"]
    if behaviour == "alterna":
        return _toggle(period, 0.5)
    if behaviour == "cicla":
        count = len(point["states"])
        return lambda t: int(t // period) % count + 1
    low, high = point["min"], point["max"]
    mid, amp = (low + high) / 2, (high - low) / 2
    if behaviour == "sinusoide":
        return _wave(mid, amp, period)
    if behaviour == "rampa":
        return lambda t: low + (high - low) * ((t % period) / period)
    # casuale: tre onde di periodo non multiplo, sembra un segnale vero e resta fra minimo e massimo
    return lambda t: mid + amp * (0.55 * math.sin(2 * math.pi * t / period)
                                  + 0.3 * math.sin(2 * math.pi * t / (period * 0.37) + 1.3)
                                  + 0.15 * math.sin(2 * math.pi * t / (period * 0.113) + 2.1))


def custom_objects(points):
    """I punti come gli oggetti dei profili: (sigla, istanza, nome, proprieta', segnale, valore)."""
    out = []
    for point in check_points(points):
        kind = POINT_KINDS[point["type"]]
        family = point_family(point["type"])
        value = point["value"]
        if family == "analog":
            span = point["max"] - point["min"] if "max" in point else 0
            props = {"units": point["units"], "covIncrement": round(span / 100, 3) if span else 0.1}
        elif family == "binary":
            props = {"inactiveText": point["states"][0], "activeText": point["states"][1]} if point["states"] else {}
        else:
            props = {"stateText": list(point["states"])}
        if kind in ("ao", "avc", "bo", "bvc", "mso", "msvc"):
            props["relinquishDefault"] = value       # rilasciate tutte le priorita', si torna qui
        out.append((kind, point["instance"], point["name"], props, point_signal(point), value))
    return out


# ------------------------------------------------------------------ carico COV (7.24)
# Un dispositivo che serve a mettere un supervisore sotto carico: N ingressi analogici
# che il simulatore cambia al ritmo scelto (cambi al secondo, per dispositivo). Ogni
# cambio supera l'incremento COV, quindi parte una notifica per ogni iscrizione a
# quel punto: confermata o no lo decide il supervisore quando si iscrive.
COV_LOAD_PROFILE = N_("Carico COV")
COV_LOAD_POINTS = 50                 # punti di partenza
COV_LOAD_POINTS_MAX = 500
COV_LOAD_RATE = 10                   # cambi al secondo di partenza
COV_LOAD_RATE_MAX = 1000             # per dispositivo (il PC ne regge circa un migliaio in tutto)
COV_LOAD_TICK_S = 0.02               # ritmo costante: i cambi distribuiti nel secondo, 50 volte
COV_LOAD_MODES = {"steady": N_("costante"), "burst": N_("a raffica")}
COV_LOAD_STEP = 1.0                  # di quanto cambia un punto (l'incremento COV e' 0.5)


def cov_load_settings(rate, points, mode="steady"):
    """Ritmo, punti e modo del carico COV controllati: (rate, points, mode). ValueError in italiano."""
    try:
        rate = float(str(rate).strip().replace(",", "."))
    except ValueError:
        raise ValueError(tr("cambi al secondo: scrivi un numero da 0 a {0}").format(COV_LOAD_RATE_MAX)) from None
    if not math.isfinite(rate) or not 0 <= rate <= COV_LOAD_RATE_MAX:
        raise ValueError(tr("cambi al secondo: da 0 a {0}").format(COV_LOAD_RATE_MAX))
    try:
        points = int(str(points).strip())
    except ValueError:
        raise ValueError(tr("punti: scrivi un numero da 1 a {0}").format(COV_LOAD_POINTS_MAX)) from None
    if not 1 <= points <= COV_LOAD_POINTS_MAX:
        raise ValueError(tr("punti: da 1 a {0}").format(COV_LOAD_POINTS_MAX))
    if mode not in COV_LOAD_MODES:
        raise ValueError(tr("modo sconosciuto: {0}").format(mode))
    return rate, points, mode


def cov_load_objects(points):
    """Gli oggetti del dispositivo di carico, come quelli dei profili."""
    return [("ai", n, tr("Punto di carico {0}").format(n), {"units": "no-units", "covIncrement": 0.5}, None, 0.0)
            for n in range(1, int(points) + 1)]


COV_PENDING_MAX = 250               # notifiche confermate senza risposta verso lo stesso supervisore


def new_cov_stats():
    """I contatori delle notifiche COV di un dispositivo simulato (crescono e basta, tranne
    pending: le confermate che aspettano la risposta)."""
    return {"changes": 0, "sent": 0, "confirmed": 0, "acked": 0, "failed": 0, "skipped": 0, "ack_s": 0.0,
            "pending": 0}


def points_document(points):
    return {"format": CUSTOM_FORMAT, "version": 1, "points": check_points(points)}


def points_json(points):
    """Il file .json dei punti (Salva nella pagina Simulatore)."""
    return json.dumps(points_document(points),
                      ensure_ascii=False, indent=1)


def points_from_json(text):
    """Il contenuto di un file .json dei punti -> punti controllati."""
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError(tr("il file non è un JSON valido")) from None
    if isinstance(data, dict):
        if data.get("format") is not None and not EDITION.reads_format(data.get("format"), "bacnet-sim"):
            raise ValueError(tr("il file non è un elenco di punti del simulatore"))
        data = data.get("points")
    if not isinstance(data, list) or not all(isinstance(p, dict) for p in data):
        raise ValueError(tr("il file non è un elenco di punti del simulatore"))
    return check_points(data)


def row_value_unread(row):
    """True se il valore di una riga di Esplora non si e' letto (errore, vuoto, NaN): copiato nel
    simulatore diventa il valore di partenza del tipo (0, inactive, stato 1). 7.18.4: si dice."""
    kind = row.get("type", "")
    raw = str(row.get("raw", "")).strip()
    family = point_family(kind) if kind in POINT_KINDS else None
    if family == "binary":
        return raw not in ("active", "inactive")
    try:
        value = float(raw)
    except ValueError:
        return True
    return not math.isfinite(value)


def point_from_row(row):
    """Un oggetto letto in Esplora (riga dell'elenco) -> punto fisso con lo
    stesso valore, None se il tipo non si simula."""
    kind = row.get("type", "")
    if kind not in POINT_KINDS:
        return None
    raw = str(row.get("raw", "")).strip()
    point = {"type": kind, "instance": row.get("instance"), "name": row.get("name", ""), "behaviour": "fisso"}
    family = point_family(kind)
    if family == "analog":
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        point.update(units=row.get("unitsRaw") or "no-units", value=value if math.isfinite(value) else 0.0)
    elif family == "binary":
        states = list(row.get("states") or [])
        point.update(states=states if len(states) == 2 else [], value=raw if raw in ("active", "inactive") else "inactive")
    else:
        try:
            value = int(float(raw))
        except ValueError:
            value = 1
        states = list(row.get("states") or [])
        if len(states) < 2:
            states = [tr("Stato {0}").format(n) for n in range(1, max(2, value) + 1)]
        point.update(states=states, value=value if 1 <= value <= len(states) else 1)
    try:
        return normalize_point(point)
    except ValueError:
        return None


def build_objects(profile_name, objects=None, translate=True):
    """Oggetti BACpypes3 di un profilo -> [(oggetto, segnale)]. objects: gli
    oggetti gia' pronti (profilo personalizzato), con i nomi come li ha scritti
    il tecnico (translate=False)."""
    out = []
    text = sim_text if translate else (lambda value: value)
    for kind, number, name, props, signal, value in (objects if objects is not None
                                                     else PROFILES[profile_name]["objects"]):
        props = dict(props)
        name = text(name)
        for key in ("activeText", "inactiveText"):
            if key in props:
                props[key] = text(props[key])
        if "stateText" in props:
            props["stateText"] = [text(state) for state in props["stateText"]]
        oid = (_TYPES[kind], number)
        if kind in _CLASSES:
            alarm = props.pop("_alarm", None)
            feedback = props.pop("_feedback", None)
            kwargs = dict(_flags(), objectIdentifier=oid, objectName=name, **props)
            if kind in ("ai", "ao", "avc"):
                kwargs["presentValue"] = float(signal(0) if signal else value)
            elif kind in ("bi", "bo", "bv", "bvc"):
                kwargs["presentValue"] = signal(0) if signal else value
                if kind in ("bi", "bo"):
                    kwargs["polarity"] = "normal"
                if kind == "bo":
                    kwargs.setdefault("relinquishDefault", "inactive")
            elif kind in ("msi", "mso", "msv", "msvc"):
                kwargs["presentValue"] = int(signal(0) if signal else value)
                kwargs["numberOfStates"] = len(props["stateText"])
            klass = _CLASSES[kind]
            if alarm:
                klass = {"ai": SimAnalogInputIR, "bi": SimBinaryInputIR}[kind]
                kwargs.update(_alarm_kwargs(alarm))
            if feedback:
                # 7.16: comando e stato reale, con l'allarme "comando non eseguito"
                klass = SimFeedbackBinaryOutput
                kwargs.update(_alarm_kwargs({"nc": feedback.get("nc", 1)}, limits=False),
                              timeDelay=int(feedback.get("delay", 30)), feedbackValue=kwargs["presentValue"])
            obj = klass(**kwargs)
            if alarm or feedback:
                _watch_alarm(obj)
            if feedback:
                obj._travel = float(feedback.get("travel", 0))
            out.append((obj, signal))
        elif kind == "tl":
            obj = TrendLogObject(
                objectIdentifier=oid, objectName=name, statusFlags=[0, 0, 0, 0], eventState="normal", enable=True,
                logDeviceObjectProperty=_ref(props["log"]), logInterval=DEMO_LOG_S * 100, stopWhenFull=False,
                bufferSize=1000, loggingType="polled", recordCount=0, totalRecordCount=0)
            obj.logBuffer = []
            obj._log_source = props["log"]
            out.append((obj, None))
        elif kind == "tlm":
            obj = TrendLogMultipleObject(
                objectIdentifier=oid, objectName=name, statusFlags=[0, 0, 0, 0], eventState="normal", enable=True,
                logDeviceObjectProperty=[_ref(r) for r in props["log"]], logInterval=DEMO_LOG_S * 100,
                stopWhenFull=False, bufferSize=1000, loggingType="polled", recordCount=0, totalRecordCount=0)
            obj.logBuffer = []
            obj._log_source = props["log"]
            out.append((obj, None))
        elif kind == "sch":
            value_kind = props["kind"]
            weekly = bd.make_weekly([[{"time": t, "value": str(v)} for t, v in day] for day in props["weekly"]],
                                    value_kind)
            exceptions = [bd.make_special_event(dict(e, values=[{"time": t, "value": str(v)} for t, v in e["values"]]),
                                                value_kind) for e in props.get("exceptions", [])]
            refs = [_ref(props["target"])] if props.get("target") else []
            obj = ScheduleObject(
                objectIdentifier=oid, objectName=name, presentValue=_schedule_value(value_kind, props["default"]),
                effectivePeriod=DateRange(startDate=Date((255, 255, 255, 255)), endDate=Date((255, 255, 255, 255))),
                weeklySchedule=weekly, exceptionSchedule=exceptions,
                scheduleDefault=_schedule_value(value_kind, props["default"]), listOfObjectPropertyReferences=refs,
                priorityForWriting=16, statusFlags=[0, 0, 0, 0], reliability="no-fault-detected", outOfService=False)
            out.append((obj, None))
        elif kind == "cal":
            obj = CalendarObject(objectIdentifier=oid, objectName=name, presentValue=False,
                                 dateList=[bd.make_calendar_entry(e) for e in props["entries"]])
            out.append((obj, None))
        elif kind == "nc":
            obj = NotificationClassObject(objectIdentifier=oid, objectName=name, notificationClass=number,
                                          priority=props["priority"], ackRequired=props["ack"], recipientList=[])
            out.append((obj, None))
        elif kind == "file":
            content = tr(props["content"]).encode("utf-8")
            obj = FileObject(objectIdentifier=oid, objectName=name, fileType="text/plain", fileSize=len(content),
                             modificationDate=bd.make_datetime(), archive=False,
                             readOnly=bool(props.get("read_only")), fileAccessMethod="stream-access")
            obj._content = bytearray(content)
            out.append((obj, None))
        elif kind == "sv":
            subs = [DeviceObjectReference(objectIdentifier=ObjectIdentifier(f"{t},{n}")) for t, n in props["subs"]]
            obj = StructuredViewObject(objectIdentifier=oid, objectName=name, nodeType=props.get("node", "other"),
                                       subordinateList=subs)
            out.append((obj, None))
    return out


class SimDevice(DeviceObject):
    """Il device object del simulatore: l'ora puo' essere avanti o indietro,
    come in un impianto vero, finche' qualcuno non la sincronizza."""

    _time_offset = 0.0

    def _now(self):
        return datetime.fromtimestamp(time.time() + self._time_offset)

    @property
    def localDate(self):
        now = self._now()
        return Date((now.year - 1900, now.month, now.day, now.isoweekday()))

    @localDate.setter
    def localDate(self, value):
        pass

    @property
    def localTime(self):
        now = self._now()
        return Time((now.hour, now.minute, now.second, now.microsecond // 10000))

    @localTime.setter
    def localTime(self, value):
        pass


def build_device(instance, name, profile_name, location=""):
    profile = PROFILES.get(profile_name, {})
    device = SimDevice(
        objectIdentifier=("device", int(instance)), objectName=sim_text(name), vendorIdentifier=999, vendorName=VENDOR,
        modelName=profile.get("model", "RT-1"), firmwareRevision="2.4.1", applicationSoftwareVersion="1.8",
        description=sim_text(profile_name) or "Router", location=sim_text(location), maxApduLengthAccepted=1024,
        segmentationSupported="segmented-both", utcOffset=-60, daylightSavingsStatus=False)
    device._time_offset = float(profile.get("drift_s", 0))
    if profile.get("password"):
        device._dcc_password = profile["password"]
    return device


class SimApplication(Application):
    """Un dispositivo simulato con i servizi che si provano con il client."""

    sim = None               # SimulatedDevices, per il registro dei comandi ricevuti

    def _note(self, text):
        if self.sim is not None:
            self.sim.note(int(self.device_object.objectIdentifier[1]), text)

    def _object(self, oid):
        obj = self.get_object_id(oid)
        if obj is None:
            raise ExecutionError(errorClass="object", errorCode="unknownObject")
        return obj

    def _password_ok(self, password):
        expected = getattr(self.device_object, "_dcc_password", None)
        return not expected or (password is not None and str(password) == expected)

    # --- registri
    async def do_ReadRangeRequest(self, apdu):
        obj = self._object(apdu.objectIdentifier)
        if not isinstance(obj, (TrendLogObject, TrendLogMultipleObject)) or str(apdu.propertyIdentifier) != "log-buffer":
            raise ExecutionError(errorClass="property", errorCode="propertyIsNotAList")
        records = list(obj.logBuffer or [])
        first_seq = int(obj.totalRecordCount) - len(records) + 1
        rng = apdu.range
        if rng is not None and rng.byPosition is not None:
            ref, count = int(rng.byPosition.referenceIndex), int(rng.byPosition.count)
            if count >= 0:
                start, end = ref - 1, ref - 1 + count
            else:
                start, end = ref + count, ref
        elif rng is not None and rng.bySequenceNumber is not None:
            ref, count = int(rng.bySequenceNumber.referenceSequenceNumber), int(rng.bySequenceNumber.count)
            base = ref - first_seq
            start, end = (base, base + count) if count >= 0 else (base + count + 1, base + 1)
        elif rng is not None and rng.byTime is not None:
            since = bd.datetime_epoch(rng.byTime.referenceTime) or 0
            count = int(rng.byTime.count)
            times = [bd.datetime_epoch(r.timestamp) or 0 for r in records]
            if count >= 0:
                start = next((i for i, t in enumerate(times) if t > since), len(records))
                end = start + count
            else:
                end = next((i for i in range(len(times) - 1, -1, -1) if times[i] < since), -1) + 1
                start = end + count
        else:
            start, end = 0, len(records)
        start, end = max(0, start), min(len(records), max(0, end))
        chosen = records[start:end] if start < end else []
        ack = ReadRangeACK(context=apdu)
        ack.objectIdentifier = apdu.objectIdentifier
        ack.propertyIdentifier = apdu.propertyIdentifier
        ack.resultFlags = ResultFlags([1 if start == 0 and chosen else 0, 1 if end >= len(records) and chosen else 0,
                                       1 if end < len(records) else 0])
        ack.itemCount = len(chosen)
        kind = ListOf(LogMultipleRecord) if isinstance(obj, TrendLogMultipleObject) else ListOf(LogRecord)
        ack.itemData = AnyValue(AnyValue.cast(kind(chosen)))
        if chosen:
            ack.firstSequenceNumber = first_seq + start
        await self.response(ack)

    # --- allarmi
    def _event_objects(self):
        for obj in self.iter_objects():
            if getattr(obj, "eventTimeStamps", None) is not None and getattr(obj, "ackedTransitions", None) is not None \
                    and hasattr(obj, "_notification_class_object"):
                yield obj

    async def do_GetEventInformationRequest(self, apdu):
        last = apdu.lastReceivedObjectIdentifier
        skipping = last is not None
        summaries = []
        for obj in self._event_objects():
            if skipping:
                if tuple(obj.objectIdentifier) == tuple(last):
                    skipping = False
                continue
            acked = list(obj.ackedTransitions)
            if str(obj.eventState) == "normal" and all(acked):
                continue
            nc = obj._notification_class_object
            summaries.append(GetEventInformationEventSummary(
                objectIdentifier=obj.objectIdentifier, eventState=obj.eventState,
                acknowledgedTransitions=obj.ackedTransitions, eventTimeStamps=list(obj.eventTimeStamps),
                notifyType=obj.notifyType, eventEnable=obj.eventEnable, eventPriorities=list(nc.priority)))
        await self.response(GetEventInformationACK(listOfEventSummaries=summaries, moreEvents=False, context=apdu))

    async def do_GetAlarmSummaryRequest(self, apdu):
        summaries = [GetAlarmSummaryAlarmSummary(objectIdentifier=obj.objectIdentifier, alarmState=obj.eventState,
                                                 acknowledgedTransitions=obj.ackedTransitions)
                     for obj in self._event_objects() if str(obj.eventState) != "normal"]
        await self.response(GetAlarmSummaryACK(listOfAlarmSummaries=summaries, context=apdu))

    async def do_AcknowledgeAlarmRequest(self, apdu):
        obj = self._object(apdu.eventObjectIdentifier)
        if getattr(obj, "ackedTransitions", None) is None:
            raise ExecutionError(errorClass="services", errorCode="noAlarmConfigured")
        index = ("to-offnormal", "to-fault", "to-normal").index(transition_of(apdu.eventStateAcknowledged))
        stamp = list(obj.eventTimeStamps)[index]
        if bd.timestamp_text(stamp) != bd.timestamp_text(apdu.timeStamp):
            raise ExecutionError(errorClass="services", errorCode="invalidTimeStamp")
        acked = [int(b) for b in obj.ackedTransitions]
        acked[index] = 1
        obj.ackedTransitions = acked
        self._note(tr("allarme {0} riconosciuto da {1}").format(object_short(obj.objectIdentifier), apdu.acknowledgmentSource))
        await self.response(SimpleAckPDU(context=apdu))

    # --- ora, riavvio, comunicazione
    async def do_TimeSynchronizationRequest(self, apdu):
        epoch = bd.datetime_epoch(apdu.time)
        if epoch is not None:
            self.device_object._time_offset = epoch - time.time()
            self._note(tr("ora sincronizzata: {0}").format(bd.datetime_text(apdu.time)))

    async def do_UTCTimeSynchronizationRequest(self, apdu):
        epoch = bd.datetime_epoch(apdu.time)
        if epoch is not None:
            utc_now = datetime.now(timezone.utc).replace(tzinfo=None).timestamp()   # come datetime_epoch
            self.device_object._time_offset = epoch - utc_now
            self._note(tr("ora sincronizzata (UTC): {0}").format(bd.datetime_text(apdu.time)))

    async def do_ReinitializeDeviceRequest(self, apdu):
        if not self._password_ok(apdu.password):
            raise ExecutionError(errorClass="security", errorCode="passwordFailure")
        state = str(apdu.reinitializedStateOfDevice)
        failed = 0
        if state == "coldstart":
            for obj in list(self.iter_objects()):      # a freddo: tutte le priorita' libere
                array = getattr(obj, "priorityArray", None)
                if not array:
                    continue
                for index, entry in enumerate(list(array), start=1):
                    if getattr(entry, "_choice", "null") != "null":
                        try:
                            await obj.write_property("presentValue", Null(()), priority=index)
                        except Exception:
                            failed += 1             # 7.18.4: contate e dette, prima sparivano
        text = {"coldstart": "riavvio a freddo", "warmstart": "riavvio a caldo"}.get(state, f"reinizializzazione: {state}")
        if failed:
            text += tr(" ({0} priorità non liberate)").format(failed)
        self._note(text)
        await self.response(SimpleAckPDU(context=apdu))

    # DeviceCommunicationControl: lo stato si tiene qui e non nell'ASAP di
    # BACpypes3 (0.0.110), che con "disable" scarta male i pacchetti.
    _dcc_state = "enable"
    _dcc_handle = None
    _DCC_ALWAYS = (DeviceCommunicationControlRequest, ReinitializeDeviceRequest, WhoIsRequest, WhoHasRequest)
    _faults = frozenset()        # 7.16: problemi simulati del dispositivo (DEVICE_FAULTS)

    async def indication(self, apdu):
        if "offline" in self._faults:
            return                                       # non risponde a niente, nemmeno al Who-Is
        if self._dcc_state == "disable" and not isinstance(apdu, self._DCC_ALWAYS):
            return                                       # non risponde: il client va in timeout
        if "slow" in self._faults:
            # in un task suo: gli altri pacchetti (e gli altri dispositivi della rete virtuale) non
            # aspettano; il task si tiene finche' non finisce (asyncio tiene solo riferimenti deboli)
            task = asyncio.get_running_loop().create_task(self._slow_indication(apdu))
            self._slow_tasks = getattr(self, "_slow_tasks", set())
            self._slow_tasks.add(task)
            task.add_done_callback(self._slow_tasks.discard)
            return
        await super().indication(apdu)

    async def _slow_indication(self, apdu):
        await asyncio.sleep(SLOW_S)
        await super().indication(apdu)

    # --- 7.24: le notifiche COV contate (inviate, confermate, risposte, tempi) per la pagina
    cov_stats = None

    def cov_notification(self, cov, apdu):
        stats = self.cov_stats
        if stats is None:
            stats = self.cov_stats = new_cov_stats()
        if "offline" in self._faults or self._dcc_state != "enable":
            self.request(apdu)                            # non parte niente (vedi request)
            return
        destination = apdu.pduDestination
        if cov.confirmed and len(self._requests.get(destination, ())) >= COV_PENDING_MAX:
            # un dispositivo vero non puo' avere piu' di 255 richieste aperte verso lo stesso
            # destinatario (l'invoke ID e' un byte); BACpypes3 ci girerebbe intorno per sempre
            stats["skipped"] += 1
            return
        future = self.request(apdu)
        stats["sent"] += 1
        if cov.confirmed and future is not None:
            stats["confirmed"] += 1
            stats["pending"] += 1
            future.add_done_callback(partial(self._cov_answered, time.monotonic()))

    def _cov_answered(self, start, future):
        stats = self.cov_stats
        stats["pending"] -= 1
        if future.cancelled() or future.exception() is not None:
            stats["failed"] += 1
        else:
            stats["acked"] += 1
            stats["ack_s"] += time.monotonic() - start

    def request(self, apdu):
        if "offline" in self._faults or (self._dcc_state != "enable" and not isinstance(apdu, (IAmRequest, IHaveRequest))):
            future = asyncio.get_running_loop().create_future()
            future.set_result(None)                      # niente notifiche ne' richieste in uscita
            return future
        return super().request(apdu)

    async def do_DeviceCommunicationControlRequest(self, apdu):
        if not self._password_ok(apdu.password):
            raise ExecutionError(errorClass="security", errorCode="passwordFailure")
        state = {"enable": "enable", "disable": "disable", "disable-initiation": "disableInitiation",
                 "disableInitiation": "disableInitiation"}.get(str(apdu.enableDisable), "enable")
        if self._dcc_handle is not None:
            self._dcc_handle.cancel()
            self._dcc_handle = None
        self._dcc_state = state
        if state != "enable" and apdu.timeDuration:
            self._dcc_handle = asyncio.get_running_loop().call_later(int(apdu.timeDuration) * 60, self._dcc_enable)
        minutes = tr(" per {0} min").format(int(apdu.timeDuration)) if apdu.timeDuration else ""
        self._note(tr("comunicazione: {0}").format(apdu.enableDisable) + minutes)
        await self.response(SimpleAckPDU(context=apdu))

    def _dcc_enable(self):
        self._dcc_handle = None
        self._dcc_state = "enable"
        self._note(tr("comunicazione riattivata (tempo scaduto)"))

    # --- file
    async def do_AtomicReadFileRequest(self, apdu):
        obj = self._object(apdu.fileIdentifier)
        if not isinstance(obj, FileObject):
            raise ExecutionError(errorClass="services", errorCode="inconsistentObjectType")
        content = bytes(getattr(obj, "_content", b""))
        access = apdu.accessMethod
        if access.streamAccess is not None:
            start = int(access.streamAccess.fileStartPosition)
            count = int(access.streamAccess.requestedOctetCount)
            if start < 0 or start > len(content):
                raise ExecutionError(errorClass="services", errorCode="invalidFileStartPosition")
            piece = content[start:start + count]
            method = AtomicReadFileACKAccessMethodChoice(streamAccess=AtomicReadFileACKAccessMethodStreamAccess(
                fileStartPosition=start, fileData=OctetString(piece)))
            end = start + len(piece) >= len(content)
        else:
            lines = content.split(b"\n")
            start = int(access.recordAccess.fileStartRecord)
            count = int(access.recordAccess.requestedRecordCount)
            chosen = lines[start:start + count]
            method = AtomicReadFileACKAccessMethodChoice(recordAccess=AtomicReadFileACKAccessMethodRecordAccess(
                fileStartRecord=start, returnedRecordCount=len(chosen), fileRecordData=[OctetString(c) for c in chosen]))
            end = start + len(chosen) >= len(lines)
        await self.response(AtomicReadFileACK(endOfFile=end, accessMethod=method, context=apdu))

    async def do_AtomicWriteFileRequest(self, apdu):
        obj = self._object(apdu.fileIdentifier)
        if not isinstance(obj, FileObject):
            raise ExecutionError(errorClass="services", errorCode="inconsistentObjectType")
        if obj.readOnly:
            raise ExecutionError(errorClass="services", errorCode="fileAccessDenied")
        access = apdu.accessMethod.streamAccess
        if access is None:
            raise ExecutionError(errorClass="services", errorCode="invalidFileAccessMethod")
        content = obj._content
        start = int(access.fileStartPosition)
        data = bytes(access.fileData)
        if start == -1:
            start = len(content)
        if start < 0 or start > len(content):
            raise ExecutionError(errorClass="services", errorCode="invalidFileStartPosition")
        content[start:start + len(data)] = data
        obj.fileSize = len(content)
        obj.modificationDate = bd.make_datetime()
        if start == 0:
            self._note(tr("file {0} scritto").format(obj.objectName))
        await self.response(AtomicWriteFileACK(fileStartPosition=start, context=apdu))

    def _writes_allowed(self):
        if "readonly" in self._faults:
            raise ExecutionError(errorClass="property", errorCode="writeAccessDenied")

    async def do_WritePropertyMultipleRequest(self, apdu):
        self._writes_allowed()
        try:
            await super().do_WritePropertyMultipleRequest(apdu)
        except WritePropertyMultipleError as exc:      # BACpypes3 0.0.110 lo solleva ma non lo spedisce
            await self.response(WritePropertyMultipleError(
                errorType=exc.errorType, firstFailedWriteAttempt=exc.firstFailedWriteAttempt, context=apdu))

    async def do_SubscribeCOVRequest(self, apdu):
        if "nocov" in self._faults:
            raise UnrecognizedService("COV non supportato (simulato)")
        await super().do_SubscribeCOVRequest(apdu)

    async def do_WritePropertyRequest(self, apdu):
        self._writes_allowed()
        # file-size = 0 svuota il file, come nei dispositivi veri
        obj = self.get_object_id(apdu.objectIdentifier)
        if isinstance(obj, FileObject) and str(apdu.propertyIdentifier) == "file-size":
            if obj.readOnly:
                raise ExecutionError(errorClass="property", errorCode="writeAccessDenied")
            size = int(apdu.propertyValue.cast_out(Unsigned))
            del obj._content[size:]
            obj.fileSize = len(obj._content)
            await self.response(SimpleAckPDU(context=apdu))
            return
        await super().do_WritePropertyRequest(apdu)

    # --- creazione ed eliminazione
    _CREATABLE = {"analog-value": SimAnalogValue, "binary-value": SimBinaryValue,
                  "multi-state-value": SimMultiStateValue}

    async def _create_error(self, apdu, code):
        await self.response(CreateObjectError(errorType=ErrorType(errorClass="object", errorCode=code),
                                              firstFailedElementNumber=0, context=apdu))

    async def do_CreateObjectRequest(self, apdu):
        spec = apdu.objectSpecifier
        if spec.objectIdentifier is not None:
            kind, number = str(spec.objectIdentifier[0]), int(spec.objectIdentifier[1])
        else:
            kind, number = str(spec.objectType), None
        klass = self._CREATABLE.get(kind)
        if klass is None:
            await self._create_error(apdu, "dynamicCreationNotSupported")
            return
        used = {int(o.objectIdentifier[1]) for o in self.iter_objects() if str(o.objectIdentifier[0]) == kind}
        if number is None:
            number = max(used | {0}) + 1
        elif number in used:
            await self._create_error(apdu, "objectIdentifierAlreadyExists")
            return
        name = f"{kind} {number}"
        for pv in apdu.listOfInitialValues or []:
            if str(pv.propertyIdentifier) == "object-name":
                name = str(pv.value.cast_out(CharacterString))
        kwargs = dict(_flags(), objectIdentifier=(kind, number), objectName=name)
        if kind == "analog-value":
            kwargs.update(presentValue=0.0, units="no-units")
        elif kind == "binary-value":
            kwargs.update(presentValue="inactive")
        else:
            kwargs.update(presentValue=1, numberOfStates=3, stateText=[tr("Stato 1"), tr("Stato 2"), tr("Stato 3")])
        obj = klass(**kwargs)
        obj._created = True
        self.add_object(obj)
        if self.sim is not None:
            self.sim.created(self, obj)
        self._note(tr("oggetto creato: {0} \"{1}\"").format(object_short(obj.objectIdentifier), name))
        await self.response(CreateObjectACK(objectIdentifier=obj.objectIdentifier, context=apdu))

    async def do_DeleteObjectRequest(self, apdu):
        obj = self._object(apdu.objectIdentifier)
        if not getattr(obj, "_created", False):
            raise ExecutionError(errorClass="object", errorCode="objectDeletionNotPermitted")
        self.delete_object(obj)
        if self.sim is not None:
            self.sim.deleted(self, obj)
        self._note(tr("oggetto eliminato: {0}").format(object_short(obj.objectIdentifier)))
        await self.response(SimpleAckPDU(context=apdu))


def router_port(network_name, mac, network_number, index):
    """Porta virtuale con numero di rete: il router della Demo ne ha due."""
    return NetworkPortObject(
        objectIdentifier=("network-port", index), objectName=f"NetworkPort-{index}", networkType="virtual",
        networkInterfaceName=network_name, macAddress=bytes([mac]), protocolLevel="bacnet-application",
        networkNumber=network_number, networkNumberQuality="configured" if network_number else "unknown",
        statusFlags=[0, 0, 0, 0], reliability="no-fault-detected", outOfService=False, changesPending=False)


ROUTER_IP_NETWORK = 1        # router simulato: numero della rete IP (lato dei client)
ROUTER_MAC = 1               # e il suo MAC sulla rete virtuale; i dispositivi dal 2


class SimulatedDevices:
    """Dispositivi simulati su un loop: sulla rete virtuale della Demo o su
    BACnet/IP (Simulatore). Gli ingressi cambiano ogni secondo."""

    def __init__(self, loop_thread=None, quick=False):
        self._own_loop = loop_thread is None
        # 7.12: quick = lo storico dei registri si riempie dopo, con il dispositivo gia' in rete
        # (il Simulatore con tanti dispositivi: ognuno partiva in mezzo secondo)
        self.quick = quick
        self.loop_thread = loop_thread           # senza: se ne crea uno all'avvio
        self.apps = []            # [(Application, [(oggetto, segnale)])]
        self.network_name = None
        self.networks = []
        self.routed_network = None               # (nome, numero) della rete dietro il router simulato
        self.endpoint = ""
        self._ticker = None
        self._t0 = time.monotonic()
        self._last_t = None                     # 7.16: l'ultimo passo, per il dt dell'impianto
        self._last_log = {}
        self.events = deque(maxlen=50)           # comandi ricevuti: (ora, istanza, testo)
        self.cov_rate = 0.0                      # 7.24: carico COV, cambi al secondo
        self.cov_mode = "steady"
        self._cov_tasks = []
        self.bbmd_peers = None                   # 7.24: la BDT (senza lui) se la voce e' un BBMD

    @property
    def running(self):
        return bool(self.apps)

    def _loop(self):
        if self.loop_thread is None:
            self.loop_thread = LoopThread("bacnet-sim")
        return self.loop_thread

    def note(self, instance, text):
        self.events.append((datetime.now().strftime("%H:%M:%S"), instance, text))

    def _fault_once(self, key, instance, text):
        """Un errore della simulazione nel registro dei comandi, una volta per oggetto (7.18.4)."""
        faults = self.__dict__.setdefault("_faults", set())
        if key not in faults:
            faults.add(key)
            self.note(instance, text)

    def created(self, app, obj):
        for entry_app, objects in self.apps:
            if entry_app is app:
                objects.append((obj, None))

    def deleted(self, app, obj):
        for entry_app, objects in self.apps:
            if entry_app is app:
                objects[:] = [(o, s) for o, s in objects if o is not obj]

    def _app(self, device, ports, objects, profile_name=None):
        app = SimApplication.from_object_list([device] + ports + [o for o, _ in objects])
        app.sim = self
        app._plant = make_plant(profile_name, objects) if objects else None     # 7.16: l'impianto
        return app

    def start_virtual(self, network_name, devices=DEMO_DEVICES, routed=True):
        """Dispositivi sulla rete virtuale (MAC 1, 2, 3...) e, dietro un router,
        i fan coil sulla rete 2001."""
        self._loop()
        remote_name = f"{network_name}-{DEMO_REMOTE_NETWORK}"

        async def build():
            ensure_virtual_network(network_name)
            apps = []
            for mac, (instance, name, profile, location) in enumerate(devices, start=1):
                objects = build_objects(profile)
                app = self._app(build_device(instance, name, profile, location), [virtual_port(network_name, mac)],
                                objects, profile)
                apps.append((app, objects))
            if routed:
                ensure_virtual_network(remote_name)
                instance, name, location = DEMO_ROUTER
                router = self._app(build_device(instance, name, None, location),
                                   [router_port(network_name, 50, 1, 1),
                                    router_port(remote_name, 1, DEMO_REMOTE_NETWORK, 2)], [])
                apps.append((router, []))
                for mac, (instance, name, profile, location) in enumerate(DEMO_ROUTED, start=5):
                    objects = build_objects(profile)
                    app = self._app(build_device(instance, name, profile, location),
                                    [router_port(remote_name, mac, DEMO_REMOTE_NETWORK, 1)], objects, profile)
                    apps.append((app, objects))
            await asyncio.sleep(0.1)
            return apps

        self.apps = self.loop_thread.call(build(), 10)
        self.network_name = network_name
        self.networks = [network_name] + ([remote_name] if routed else [])
        self.endpoint = tr("rete virtuale {0}").format(network_name)
        self._start_ticker()

    @staticmethod
    def _checked(instance, profile_name, points, cov_load=None):
        """Istanza e oggetti di un dispositivo da simulare. ValueError in italiano."""
        instance = int(instance)
        if not 0 <= instance <= 4194302:
            raise ValueError(tr("istanza fuori da 0–4194302"))
        objects = None
        if profile_name == COV_LOAD_PROFILE:
            objects = cov_load_objects(cov_load_settings(*(cov_load or (COV_LOAD_RATE, COV_LOAD_POINTS)))[1])
        elif profile_name == CUSTOM_PROFILE:
            objects = custom_objects(points or [])
            if not objects:
                raise ValueError(tr("il profilo personalizzato non ha punti: aggiungerne almeno uno"))
        elif profile_name not in PROFILES:
            raise ValueError(tr("profilo sconosciuto: {0}").format(profile_name))
        return instance, objects

    def start_ip(self, interface_text, port, instance, name, profile_name, points=None, cov_load=None):
        """Un dispositivo simulato su BACnet/IP. BacnetError se non si puo'.
        Con il profilo personalizzato, points sono i suoi punti; con il carico COV,
        cov_load e' (cambi al secondo, punti, modo)."""
        try:
            interface = parse_interface(interface_text)
            port = int(port)
            instance, objects = self._checked(instance, profile_name, points, cov_load)
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        check_port(str(interface.ip), port)
        self._loop()

        async def build():
            built = build_objects(profile_name, objects, translate=objects is None)
            app = self._app(build_device(instance, name or tr(profile_name), profile_name), [ip_port(interface, port)],
                            built, profile_name)
            self._start_cov_load(profile_name, app, built, cov_load)
            await asyncio.sleep(0.2)
            return [(app, built)]

        self.apps = self.loop_thread.call(build(), 10)
        self.endpoint = f"{interface.ip}/{interface.network.prefixlen}:{port}"
        self._start_ticker()

    # --- 7.11: router BACnet simulato, con i dispositivi dietro su una rete virtuale
    def start_router(self, interface_text, port, instance, name, network):
        """Un router BACnet/IP simulato: dalla rete vera (IP e porta) porta alla rete
        virtuale `network`, dove start_routed mette i dispositivi. Come una rete MS/TP
        dietro un router vero: un client li trova col Who-Is e li legge come
        "rete:MAC". BacnetError se non si puo'."""
        try:
            interface = parse_interface(interface_text)
            port = int(port)
            instance, _ = self._checked(instance, next(iter(PROFILES)), None)
            network = int(network)
            if not 1 <= network <= 65534:
                raise ValueError(tr("rete virtuale fuori da 1–65534"))
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        check_port(str(interface.ip), port)
        self._loop()
        virtual_name = f"sim-router-{id(self)}-{network}"
        # il numero della rete IP: lo vede chi sta dietro il router (SNET), basta che sia diverso
        ip_network = ROUTER_IP_NETWORK if network != ROUTER_IP_NETWORK else ROUTER_IP_NETWORK + 1

        async def build():
            ensure_virtual_network(virtual_name)
            ip_side = ip_port(interface, port)
            ip_side.networkNumber = ip_network
            ip_side.networkNumberQuality = "configured"
            router = self._app(build_device(instance, name or tr("Router BACnet"), None),
                               [ip_side, router_port(virtual_name, ROUTER_MAC, network, 2)], [])
            await asyncio.sleep(0.2)
            return [(router, [])]

        self.apps = self.loop_thread.call(build(), 10)
        self.networks = [virtual_name]
        self.routed_network = (virtual_name, network)
        self.endpoint = f"{interface.ip}/{interface.network.prefixlen}:{port}"
        self._start_ticker()

    # --- 7.24: BBMD simulato
    def start_bbmd(self, interface_text, port, instance, name, peers=()):
        """Un BBMD su IP e porta del PC: inoltra i broadcast della sua sottorete agli altri
        BBMD della BDT (`peers`, 'IP' o 'IP:porta') e ai Foreign Device iscritti, e accetta
        le iscrizioni. La BDT si cambia solo da qui (una Write-BDT dalla rete e' rifiutata).
        BacnetError se non si puo'."""
        from bacpypes3.basetypes import BDTEntry, IPMode

        from .bacnet_bvll import BvllError, parse_bbmd
        try:
            interface = parse_interface(interface_text)
            port = int(port)
            instance, _ = self._checked(instance, next(iter(PROFILES)), None)
            own = f"{interface.ip}:{port}"
            table = []
            for peer in peers:
                host, peer_port = parse_bbmd(peer)
                address = f"{host}:{peer_port}"
                if address == own:
                    continue                             # lui c'e' sempre, per primo
                if address in table:
                    raise ValueError(tr("{0} è due volte nella BDT").format(address))
                table.append(address)
        except BvllError as exc:
            raise BacnetError("value", exc.message) from None
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        check_port(str(interface.ip), port)
        self._loop()

        async def build():
            np = ip_port(interface, port)
            np.bacnetIPMode = IPMode.bbmd
            np.bbmdAcceptFDRegistrations = True
            np.bbmdForeignDeviceTable = []
            np.bbmdBroadcastDistributionTable = [BDTEntry(address) for address in [own] + table]
            app = self._app(build_device(instance, name or tr("BBMD"), None), [np], [])
            await asyncio.sleep(0.2)
            return [(app, [])]

        self.apps = self.loop_thread.call(build(), 10)
        self.bbmd_peers = table
        self.endpoint = f"{interface.ip}/{interface.network.prefixlen}:{port}"
        self._start_ticker()

    def bbmd_status(self):
        """BDT e FDT del BBMD di questa voce, dal thread del loop: {"bdt": ["IP:porta"], "fdt":
        [{"address", "ttl", "remaining"}]}; None se la voce non e' un BBMD in rete."""
        async def read():
            for app, _ in self.apps:
                for layer in getattr(app, "link_layers", {}).values():
                    if hasattr(layer, "bbmdFDT"):
                        return {"bdt": [_ip_text(a) for a in layer.bbmdBDT],
                                "fdt": [{"address": _ip_text(e.fdAddress), "ttl": int(e.fdTTL),
                                         "remaining": max(0, int(e.fdRemain))} for e in list(layer.bbmdFDT)]}
            return None

        if not self.apps:
            return None
        return self.loop_thread.call(read(), 5)

    def start_routed(self, router, mac, instance, name, profile_name, points=None, cov_load=None):
        """Un dispositivo dietro il router simulato (MAC sulla sua rete virtuale). Usa il
        loop del router, ma si avvia e si ferma da solo: il router resta in rete."""
        if router is None or not router.running or not getattr(router, "routed_network", None):
            raise BacnetError("connection", tr("avvia prima il router"))
        try:
            mac = int(mac)
            if not ROUTER_MAC < mac <= 254:
                raise ValueError(tr("MAC fuori da {0}–254").format(ROUTER_MAC + 1))
            instance, objects = self._checked(instance, profile_name, points, cov_load)
        except ValueError as exc:
            raise BacnetError("value", str(exc)) from None
        self.loop_thread, self._own_loop = router.loop_thread, False
        virtual_name, network = router.routed_network

        async def build():
            built = build_objects(profile_name, objects, translate=objects is None)
            app = self._app(build_device(instance, name or tr(profile_name), profile_name),
                            [router_port(virtual_name, mac, network, 1)], built, profile_name)
            self._start_cov_load(profile_name, app, built, cov_load)
            await asyncio.sleep(0.1)
            return [(app, built)]

        self.apps = self.loop_thread.call(build(), 10)
        self.endpoint = tr("rete {0} · MAC {1}").format(network, mac)
        self._start_ticker()

    # --- 7.24: carico COV
    def _start_cov_load(self, profile_name, app, objects, settings):
        """Nel loop: il lavoro che cambia i punti del carico COV al ritmo scelto. I cambi
        di un giro vanno a punti diversi (BACpypes3 riunisce due cambi dello stesso punto
        prima dell'invio in una notifica sola), quindi in un giro al massimo un cambio per
        punto: con il ritmo costante fino a 50 x punti al secondo."""
        if profile_name != COV_LOAD_PROFILE:
            return
        self.cov_rate, _, self.cov_mode = cov_load_settings(*(settings or (COV_LOAD_RATE, COV_LOAD_POINTS)))
        app.cov_stats = new_cov_stats()
        targets = [o for o, _ in objects if str(o.objectIdentifier[0]) == "analog-input"]

        async def load():
            credit, last, turn = 0.0, time.monotonic(), 0
            while True:
                await asyncio.sleep(1.0 if self.cov_mode == "burst" else COV_LOAD_TICK_S)
                now = time.monotonic()
                rate = self.cov_rate
                # dopo un ritardo del PC non si recupera piu' di un secondo di cambi
                credit = min(credit + rate * (now - last), max(1.0, rate))
                last = now
                count = min(int(credit), len(targets))
                credit -= count
                stats = app.cov_stats
                for _ in range(count):
                    obj = targets[turn % len(targets)]
                    turn += 1
                    if held(obj):
                        continue
                    obj.presentValue = float((int(obj.presentValue) + 1) % 100) * COV_LOAD_STEP
                    stats["changes"] += 1

        task = asyncio.get_running_loop().create_task(load())
        self._cov_tasks.append(task)

    @property
    def cov_load(self):
        """True se questa voce e' un dispositivo di carico COV."""
        return bool(self._cov_tasks)

    def set_cov_load(self, rate, mode=None):
        """Cambia ritmo (e modo) del carico COV mentre gira. ValueError in italiano."""
        rate, _, mode = cov_load_settings(rate, 1, mode or self.cov_mode)
        self.cov_mode = mode
        self.cov_rate = rate

    def cov_status(self):
        """I contatori COV dei dispositivi di questa voce, sommati, con le iscrizioni attive:
        {changes, sent, confirmed, acked, failed, skipped, ack_s, pending, subscriptions,
        confirmed_subscriptions, subscribers}. Dal thread del loop."""
        async def read():
            total = new_cov_stats()
            subs, confirmed, subscribers = 0, 0, set()
            for app, _ in self.apps:
                for key, value in (app.cov_stats or {}).items():
                    total[key] += value
                for detection in list(getattr(app, "_cov_detections", {}).values()):
                    for cov in list(detection.cov_subscriptions):
                        subs += 1
                        confirmed += bool(cov.confirmed)
                        subscribers.add(str(cov.client_addr))
            total.update(subscriptions=subs, confirmed_subscriptions=confirmed, subscribers=len(subscribers))
            return total

        if not self.apps:
            return None
        return self.loop_thread.call(read(), 5)

    def _start_ticker(self):
        self._t0 = time.monotonic()
        self._last_t = None
        self._prefill()

        async def tick():
            while True:
                await asyncio.sleep(TICK_S)
                try:
                    self.step(time.monotonic() - self._t0)
                except Exception as exc:  # noqa: BLE001 - il simulatore non si ferma, ma lo dice
                    self._fault_once("step", 0, tr("simulazione: errore interno ({0}: {1})").format(type(exc).__name__, exc))

        self._ticker = self.loop_thread.submit(tick())

    def _prefill(self):
        """I registri partono con l'ultima ora gia' scritta (dal segnale nel passato)."""
        now = time.time()

        async def fill():
            for app, objects in self.apps:
                signals = {tuple(o.objectIdentifier): s for o, s in objects}
                for obj, _ in objects:
                    if not hasattr(obj, "_log_source"):
                        continue
                    records = []
                    for back in range(QUICK_HISTORY_S if self.quick else DEMO_HISTORY_S, 0, -DEMO_LOG_S):
                        records.append(self._record(app, obj, signals, -back, now - back))
                    obj.logBuffer = records
                    obj.recordCount = len(records)
                    obj.totalRecordCount = len(records)
                    self._last_log[id(obj)] = 0.0
            # un primo passo subito: gli allarmi gia' oltre i limiti scattano all'avvio, non dopo un secondo
            self.step(0.01)

        if self.quick:
            self.loop_thread.submit(fill())
        else:
            self.loop_thread.call(fill(), 10)

    @staticmethod
    def _source_value(app, signals, source, t):
        kind, number = source
        oid = (_TYPES.get(kind, kind), number)
        signal = signals.get(tuple(ObjectIdentifier(f"{oid[0]},{oid[1]}")))
        if t is not None and signal is not None:
            return signal(t)
        obj = app.get_object_id(ObjectIdentifier(f"{oid[0]},{oid[1]}"))
        return obj.presentValue if obj is not None else None

    def _record(self, app, obj, signals, t, epoch):
        if isinstance(obj, TrendLogMultipleObject):
            data = [LogDataLogData(realValue=float(self._source_value(app, signals, s, t) or 0.0))
                    for s in obj._log_source]
            return LogMultipleRecord(timestamp=bd.make_datetime(epoch), logData=LogData(logData=data))
        value = self._source_value(app, signals, obj._log_source, t)
        return bd.make_log_record(epoch, value if value is not None else 0.0)

    def step(self, t):
        """Aggiorna gli ingressi al tempo t (secondi dall'avvio). Gira nel loop."""
        now = time.time()
        dt = max(0.0, t - self._last_t) if self._last_t is not None else 0.0
        self._last_t = t
        for app, objects in self.apps:
            plant = getattr(app, "_plant", None)
            driven = plant.driven_ids if plant is not None else ()
            calendars = {}
            for obj, signal in objects:
                if isinstance(obj, CalendarObject):
                    calendars[int(obj.objectIdentifier[1])] = list(obj.dateList or [])
                # 7.16: gli ingressi dell'impianto li muove il modello; bloccati e in guasto restano fermi
                if signal is None or id(obj) in driven or held(obj):
                    continue
                # 7.18.4: un oggetto che non accetta il valore non ferma piu' gli altri (prima
                # l'errore interrompeva il giro e il tick lo ignorava: valori fermi o a meta')
                try:
                    value = signal(t)
                    if isinstance(value, float) or (isinstance(value, int) and not hasattr(obj, "numberOfStates")):
                        value = rounded(obj, float(value))
                    if isinstance(obj, Commandable):
                        # la simulazione e' il valore "a riposo": un client che scrive con
                        # una priorita' vince, rilasciando si torna alla simulazione
                        obj.relinquishDefault = value
                        obj.recalculating()
                    else:
                        obj.presentValue = value
                except Exception as exc:  # noqa: BLE001
                    self._fault_once(id(obj), int(app.device_object.objectIdentifier[1]),
                                     tr("{0} non segue la simulazione: {1}: {2}").format(
                                         object_short(obj.objectIdentifier), type(exc).__name__, exc))
            for obj, _ in objects:
                if isinstance(obj, CalendarObject):
                    obj.presentValue = any(bd.date_matches(e) for e in obj.dateList or [])
                elif isinstance(obj, ScheduleObject):
                    self._schedule(app, obj, calendars)
            if plant is not None:
                plant.step(t, dt)
            for obj, _ in objects:
                if hasattr(obj, "_log_source") and obj.enable and t - self._last_log.get(id(obj), 0.0) >= DEMO_LOG_S:
                    self._last_log[id(obj)] = t
                    records = list(obj.logBuffer or [])
                    records.append(self._record(app, obj, {}, None, now))
                    del records[:max(0, len(records) - int(obj.bufferSize))]
                    obj.logBuffer = records
                    obj.recordCount = len(records)
                    obj.totalRecordCount = int(obj.totalRecordCount) + 1

    def _schedule(self, app, obj, calendars):
        """Il valore dell'orario adesso (eccezioni, settimana, default) e la scrittura sugli oggetti collegati."""
        if obj.outOfService:
            return
        value = bd.schedule_value_now(obj.weeklySchedule, obj.exceptionSchedule, obj.scheduleDefault, calendars)
        if bd.atomic_text(value) == bd.atomic_text(obj.presentValue):
            return
        obj.presentValue = value if isinstance(value, AnyAtomic) else AnyAtomic(value)
        atomic = bd.atomic_value(value)
        for ref in obj.listOfObjectPropertyReferences or []:
            target = app.get_object_id(ref.objectIdentifier)
            if target is not None and not getattr(target, "priorityArray", None):
                try:
                    target.presentValue = int(atomic) if str(ref.objectIdentifier[0]).startswith("multi-state") else atomic
                except Exception as exc:  # noqa: BLE001 - 7.18.4: detto una volta, prima in silenzio
                    self._fault_once(("schedule", id(obj), id(target)), int(app.device_object.objectIdentifier[1]),
                                     tr("{0} non scrive {1}: {2}: {3}").format(object_short(obj.objectIdentifier),
                                                                              object_short(target.objectIdentifier),
                                                                              type(exc).__name__, exc))

    def snapshot(self):
        """Valori attuali per la UI: [{device, object, name, value}]. Dal thread del loop."""
        async def read():
            rows = []
            for app, objects in self.apps:
                device = app.device_object
                for obj, _ in objects:
                    kind = str(obj.objectIdentifier[0])
                    faults = object_faults(obj)
                    rows.append({"device": int(device.objectIdentifier[1]), "deviceName": str(device.objectName),
                                 "object": object_short(obj.objectIdentifier), "name": str(obj.objectName),
                                 "value": _value_text(obj), "commanded": _commanded(obj),
                                 "key": f"{kind},{int(obj.objectIdentifier[1])}", "io": kind in FAULTY_TYPES,
                                 "faults": sorted(faults),
                                 "fault": " · ".join(tr(OBJECT_FAULTS[f]) for f in OBJECT_FAULTS if f in faults)})
            return rows

        if not self.apps:
            return []
        return self.loop_thread.call(read(), 5)

    # --- 7.16: problemi simulati
    @property
    def device_faults(self):
        """I problemi simulati dei dispositivi di questa voce (chiavi di DEVICE_FAULTS)."""
        found = set()
        for app, _ in self.apps:
            found |= set(getattr(app, "_faults", ()))
        return found

    def set_device_fault(self, fault, on):
        """Accende o spegne un problema (DEVICE_FAULTS) su tutti i dispositivi di questa voce."""
        if fault not in DEVICE_FAULTS:
            raise ValueError(tr("problema sconosciuto: {0}").format(fault))
        for app, _ in self.apps:
            faults = set(app._faults)
            if on:
                faults.add(fault)
            else:
                faults.discard(fault)
            app._faults = frozenset(faults)

    def set_object_fault(self, instance, key, fault, on):
        """Guasto, blocco o fuori servizio (OBJECT_FAULTS) di un oggetto, nel loop del simulatore
        (gli allarmi intrinseci passano a FAULT da soli). ValueError se non si puo'."""
        if fault not in OBJECT_FAULTS:
            raise ValueError(tr("problema sconosciuto: {0}").format(fault))

        async def apply():
            for app, objects in self.apps:
                if int(app.device_object.objectIdentifier[1]) != int(instance):
                    continue
                for obj, _ in objects:
                    kind = str(obj.objectIdentifier[0])
                    if f"{kind},{int(obj.objectIdentifier[1])}" != key:
                        continue
                    if kind not in FAULTY_TYPES:
                        raise ValueError(tr("{0}: si simulano problemi solo su ingressi, uscite e valori")
                                         .format(object_short(obj.objectIdentifier)))
                    if fault == "fault":
                        obj.reliability = (("open-loop" if kind.endswith("-input") else "unreliable-other")
                                           if on else "no-fault-detected")
                    elif fault == "frozen":
                        obj._frozen = bool(on)
                    else:
                        obj.outOfService = bool(on)
                    return object_short(obj.objectIdentifier)
            raise ValueError(tr("oggetto {0} non trovato nel dispositivo {1}").format(key, instance))

        return self.loop_thread.call(apply(), 5)

    def stop(self):
        if self._ticker is not None:
            self._ticker.cancel()
            self._ticker = None
        tasks, self._cov_tasks = self._cov_tasks, []
        if tasks and self.loop_thread is not None:
            for task in tasks:
                self.loop_thread.loop.call_soon_threadsafe(task.cancel)
        apps, self.apps = self.apps, []

        async def close():
            for app, _ in apps:
                app.close()
                # BACpypes3 lascia il nodo sulla rete virtuale anche chiuso, e risponderebbe
                # ancora: si stacca (un dispositivo dietro il router fermato da solo)
                for link in getattr(app, "link_layers", {}).values():
                    node = getattr(link, "node", None)
                    lan = getattr(node, "lan", None)
                    if lan is not None and node in getattr(lan, "nodes", []):
                        lan.remove_node(node)

        if apps:
            try:
                self.loop_thread.call(close(), 5)
            except BacnetError:
                pass
        for name in self.networks:
            drop_virtual_network(name)
        self.networks = []
        self.network_name = None
        self.routed_network = None
        self.endpoint = ""
        if self._own_loop and self.loop_thread is not None:
            self.loop_thread.stop()
            self.loop_thread = None


FAULTY_TYPES = {"analog-input", "analog-output", "analog-value", "binary-input", "binary-output", "binary-value",
                "multi-state-input", "multi-state-output", "multi-state-value"}


def _ip_text(address):
    """Un indirizzo IPv4 di BACpypes3 come 'IP:porta'."""
    host, port = address.addrTuple
    return f"{host}:{port}"


def object_faults(obj):
    """I problemi simulati di un oggetto (chiavi di OBJECT_FAULTS)."""
    reliability = getattr(obj, "reliability", None)
    out = set()
    if reliability is not None and str(reliability) not in ("no-fault-detected", "noFaultDetected"):
        out.add("fault")
    if getattr(obj, "_frozen", False):
        out.add("frozen")
    if getattr(obj, "outOfService", False):
        out.add("oos")
    return out


def _value_text(obj):
    """'21.5 °C', 'Aperta (active)', 'Comfort (2)', '360 record'..."""
    if isinstance(obj, (TrendLogObject, TrendLogMultipleObject)):
        return tr("{0} record").format(int(obj.recordCount))
    if isinstance(obj, ScheduleObject):
        return bd.atomic_text(obj.presentValue)
    if isinstance(obj, CalendarObject):
        return tr("oggi sì") if obj.presentValue else tr("oggi no")
    if isinstance(obj, FileObject):
        return f"{int(obj.fileSize)} byte"
    if isinstance(obj, StructuredViewObject):
        return tr("{0} elementi").format(len(obj.subordinateList or []))
    if isinstance(obj, NotificationClassObject):
        return tr("{0} destinatari").format(len(obj.recipientList or []))
    value = format_value(obj.presentValue)
    event = getattr(obj, "eventState", None)
    suffix = f"  ⚠ {event}" if event is not None and str(event) != "normal" else ""
    units = getattr(obj, "units", None)
    if units is not None:
        symbol = format_units(units)
        return f"{value} {symbol}".strip() + suffix
    if value in ("active", "inactive"):
        text = getattr(obj, "activeText" if value == "active" else "inactiveText", None)
        out = f"{text} ({value})" if text else value
        # 7.16: comando e stato reale: se l'attuatore non e' (ancora) dove dice il comando
        feedback = getattr(obj, "feedbackValue", None)
        if feedback is not None and str(feedback) != value:
            real = getattr(obj, "activeText" if str(feedback) == "active" else "inactiveText", None) or str(feedback)
            out = tr("{0} · stato reale: {1}").format(out, real)
        return out + suffix
    states = getattr(obj, "stateText", None)
    if states:
        index = int(obj.presentValue)
        if 1 <= index <= len(states):
            return f"{states[index - 1]} ({index})"
    return value + suffix


def _commanded(obj):
    """'8: 23.5' se qualcuno ha scritto con una priorita', altrimenti ''."""
    array = getattr(obj, "priorityArray", None)
    if not array:
        return ""
    used = []
    for index, entry in enumerate(array, start=1):
        choice = getattr(entry, "_choice", None)
        if choice and choice != "null":
            used.append(f"{index}: {format_value(getattr(entry, choice))}")
    return ", ".join(used)
