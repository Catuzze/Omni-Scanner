"""BACnet (7.0): date, ore, calendari, orari e registrazioni dei trend.

Funzioni pure, senza rete: dai tipi BACpypes3 al testo in italiano e
ritorno. Le usano il motore (core/bacnet.py), il simulatore e i test.

Convenzioni BACnet da ricordare:
  * Date e' (anno-1900, mese, giorno, giorno della settimana); 255 = qualsiasi.
    Il giorno della settimana va da 1 (lunedi') a 7 (domenica).
  * Time e' (ore, minuti, secondi, centesimi); 255 = qualsiasi.
  * WeekNDay e' (mese, settimana del mese, giorno della settimana): mese 13 =
    dispari, 14 = pari; settimana 1 = giorni 1-7 ... 5 = 29-31, 6 = ultimi 7 giorni.
"""
import calendar as _calendar
import math
import re
import time as _time
from datetime import datetime

from bacpypes3.basetypes import (
    CalendarEntry, DailySchedule, DateRange, DateTime, LogRecord, LogRecordLogDatum, SpecialEvent, SpecialEventPeriod,
    TimeValue, WeekNDay,
)
from bacpypes3.constructeddata import AnyAtomic
from bacpypes3.primitivedata import (
    BitString, Boolean, CharacterString, Date, Double, Enumerated, Integer, Null, ObjectIdentifier, Real,
    Time, Unsigned,
)
from .i18n import LANGUAGES, N_, tr, translate

ANY = 255
# In italiano; si mostrano con tr() e si riconoscono in tutte e due le lingue (_find_name)
DAYS = [N_("lunedì"), N_("martedì"), N_("mercoledì"), N_("giovedì"), N_("venerdì"), N_("sabato"), N_("domenica")]
DAYS_SHORT = [N_("lun"), N_("mar"), N_("mer"), N_("gio"), N_("ven"), N_("sab"), N_("dom")]
MONTHS = [N_("gennaio"), N_("febbraio"), N_("marzo"), N_("aprile"), N_("maggio"), N_("giugno"), N_("luglio"),
          N_("agosto"), N_("settembre"), N_("ottobre"), N_("novembre"), N_("dicembre")]
WEEKS = {1: N_("1ª settimana (giorni 1–7)"), 2: N_("2ª settimana (8–14)"), 3: N_("3ª settimana (15–21)"),
         4: N_("4ª settimana (22–28)"), 5: N_("5ª settimana (29–31)"), 6: N_("ultima settimana del mese")}


def _find_name(raw, table):
    """'venerdì' o 'friday' (in qualsiasi lingua dell'app) -> 5; None se non c'e'."""
    raw = str(raw).strip().lower()
    for language in LANGUAGES:
        names = [translate(name, language).lower() for name in table]
        if raw in names:
            return names.index(raw) + 1
    return None


# ------------------------------------------------------------------ date e ore
def _part(value, width=2):
    return "*" if value == ANY else str(value).zfill(width)


def date_text(value):
    """Date -> '25/12/2026', '25/12/*' (ogni anno), 'ogni lunedì'..."""
    year, month, day, dow = tuple(value)
    if year == ANY and month == ANY and day == ANY:
        return tr("ogni {0}").format(tr(DAYS[dow - 1])) if 1 <= dow <= 7 else tr("qualsiasi giorno")
    month_text = {13: tr("mesi dispari"), 14: tr("mesi pari")}.get(month, _part(month))
    day_text = {32: tr("ultimo"), 33: tr("giorni dispari"), 34: tr("giorni pari")}.get(day, _part(day))
    text = f"{day_text}/{month_text}/{'*' if year == ANY else year + 1900}"
    if 1 <= dow <= 7 and year != ANY and month != ANY and day != ANY:
        text = f"{tr(DAYS_SHORT[dow - 1])} {text}"
    elif 1 <= dow <= 7:
        text += f" ({tr(DAYS[dow - 1])})"
    return text


def parse_date(text):
    """'25/12/2026', '25/12/*', '2026-12-25', '*/*/*' -> Date. ValueError in italiano."""
    raw = str(text or "").strip().lower()
    head, _, rest = raw.partition(" ")            # 'ven 25/12/2026': il giorno si ricalcola
    if rest and _find_name(head, DAYS_SHORT):
        raw = rest.strip()
    match = re.fullmatch(r"(\*|\d{1,2})[/.](\*|\d{1,2})[/.](\*|\d{4}|\d{2})", raw)
    if match:
        day, month, year = match.groups()
    else:
        match = re.fullmatch(r"(\*|\d{4})-(\*|\d{1,2})-(\*|\d{1,2})", raw)
        if not match:
            raise ValueError(tr("data \"{0}\" non valida: scrivi per esempio 25/12/2026 oppure 25/12/* (ogni anno)").format(text))
        year, month, day = match.groups()
    y = ANY if year == "*" else int(year) + (2000 if len(year) == 2 else 0)
    m = ANY if month == "*" else int(month)
    d = ANY if day == "*" else int(day)
    if m != ANY and not 1 <= m <= 12:
        raise ValueError(tr("data \"{0}\": mese fuori da 1–12").format(text))
    if d != ANY and not 1 <= d <= 31:
        raise ValueError(tr("data \"{0}\": giorno fuori da 1–31").format(text))
    if y != ANY and not 1900 <= y <= 2154:
        raise ValueError(tr("data \"{0}\": anno fuori da 1900–2154").format(text))
    dow = ANY
    if ANY not in (y, m, d):
        try:
            dow = datetime(y, m, d).isoweekday()
        except ValueError:
            raise ValueError(tr("data \"{0}\" inesistente").format(text)) from None
    return Date((ANY if y == ANY else y - 1900, m, d, dow))


def time_text(value, seconds=False):
    """Time -> '08:30' (con i secondi se servono)."""
    hour, minute, second, hundredth = tuple(value)
    if hour == ANY:
        return "*"
    text = f"{hour:02d}:{_part(minute)}"
    if seconds or (second not in (0, ANY)) or (hundredth not in (0, ANY)):
        text += f":{_part(second)}"
        if hundredth not in (0, ANY):
            text += f".{hundredth:02d}"
    return text


def parse_time(text):
    """'8:30', '08:30:15', '23:59:59.99' -> Time. ValueError in italiano."""
    raw = str(text or "").strip()
    if ":" not in raw and "." in raw:            # 8.30 come 8:30
        raw = raw.replace(".", ":", 1)
    match = re.fullmatch(r"(\d{1,2})(?::(\d{1,2}))?(?::(\d{1,2})(?:[.,](\d{1,2}))?)?", raw)
    if not match:
        raise ValueError(tr("ora \"{0}\" non valida: scrivi per esempio 08:30").format(text))
    hour, minute, second, hundredth = (int(g) if g else 0 for g in match.groups())
    if match.group(4) and len(match.group(4)) == 1:
        hundredth *= 10
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ValueError(tr("ora \"{0}\" fuori scala").format(text))
    return Time((hour, minute, second, hundredth))


def datetime_epoch(value):
    """DateTime -> secondi dal 1970 (ora locale del PC); None se ha parti qualsiasi."""
    year, month, day, _ = tuple(value.date)
    hour, minute, second, hundredth = tuple(value.time)
    if ANY in (year, month, day, hour):
        return None
    minute = 0 if minute == ANY else minute
    second = 0 if second == ANY else second
    hundredth = 0 if hundredth == ANY else hundredth
    try:
        return _time.mktime((year + 1900, month, day, hour, minute, second, 0, 0, -1)) + hundredth / 100.0
    except (OverflowError, ValueError):
        return None


def datetime_text(value):
    """DateTime -> '25/09/2026 08:30:00'."""
    epoch = datetime_epoch(value)
    if epoch is not None:
        return datetime.fromtimestamp(epoch).strftime("%d/%m/%Y %H:%M:%S")
    return f"{date_text(value.date)} {time_text(value.time, seconds=True)}"


def make_datetime(epoch=None):
    """Secondi dal 1970 (o adesso) -> DateTime locale."""
    return DateTime(datetime.fromtimestamp(_time.time() if epoch is None else epoch))


def parse_datetime(text):
    """'25/09/2026 08:30' -> DateTime."""
    raw = str(text or "").strip()
    date_part, _, time_part = raw.partition(" ")
    return DateTime(date=parse_date(date_part), time=parse_time(time_part or "00:00"))


def timestamp_text(value):
    """TimeStamp (ora, numero di sequenza o data e ora) -> testo; '' se mai."""
    choice = getattr(value, "_choice", None)
    if choice == "dateTime":
        epoch = datetime_epoch(value.dateTime)
        if epoch is None or epoch < 86400 * 365:        # 'mai' = 1970 o tutto qualsiasi
            return ""
        return datetime_text(value.dateTime)
    if choice == "time":
        return "" if tuple(value.time)[0] == ANY else time_text(value.time, seconds=True)
    if choice == "sequenceNumber":
        return f"n. {int(value.sequenceNumber)}"
    return ""


# ------------------------------------------------------------------ calendari
def weeknday_text(value):
    """WeekNDay -> 'dicembre · 1ª settimana (giorni 1–7) · lunedì'."""
    data = bytes(value)
    if len(data) != 3:
        return data.hex(" ")
    month, week, day = data
    parts = []
    parts.append({ANY: tr("ogni mese"), 13: tr("mesi dispari"), 14: tr("mesi pari")}.get(
        month, tr(MONTHS[month - 1]) if 1 <= month <= 12 else tr("mese {0}").format(month)))
    parts.append(tr(WEEKS[week]) if week in WEEKS
                 else tr("ogni settimana") if week == ANY else tr("settimana {0}").format(week))
    parts.append(tr(DAYS[day - 1]) if 1 <= day <= 7 else tr("ogni giorno") if day == ANY else tr("giorno {0}").format(day))
    return " · ".join(parts)


def parse_weeknday(month, week, day):
    """Tre testi (numero o *) -> WeekNDay: mese 1-12 (13 dispari, 14 pari), settimana 1-6, giorno 1-7."""
    out = []
    for text, low, high, what in ((month, 1, 14, N_("mese")), (week, 1, 6, N_("settimana")), (day, 1, 7, N_("giorno"))):
        raw = str(text or "*").strip()
        if raw in ("*", ""):
            out.append(ANY)
            continue
        named = _find_name(raw, DAYS) or _find_name(raw, DAYS_SHORT) or _find_name(raw, MONTHS)
        if named:
            raw = str(named)
        try:
            number = int(raw)
        except ValueError:
            raise ValueError(tr("{0} \"{1}\" non valido").format(tr(what), text)) from None
        if not low <= number <= high:
            raise ValueError(tr("{0} fuori da {1}–{2}").format(tr(what), low, high))
        out.append(number)
    return WeekNDay(bytes(out))


def calendar_entry(entry):
    """CalendarEntry -> {kind, text, date, end, month, week, day} per la UI."""
    choice = getattr(entry, "_choice", None)
    if choice == "date":
        return {"kind": "date", "text": date_text(entry.date), "date": date_text(entry.date), "end": "",
                "month": "", "week": "", "day": ""}
    if choice == "dateRange":
        start, end = date_text(entry.dateRange.startDate), date_text(entry.dateRange.endDate)
        return {"kind": "range", "text": tr("dal {0} al {1}").format(start, end), "date": start, "end": end,
                "month": "", "week": "", "day": ""}
    if choice == "weekNDay":
        data = bytes(entry.weekNDay)
        parts = ["*" if b == ANY else str(b) for b in data] if len(data) == 3 else ["*", "*", "*"]
        return {"kind": "weeknday", "text": weeknday_text(entry.weekNDay), "date": "", "end": "",
                "month": parts[0], "week": parts[1], "day": parts[2]}
    return {"kind": "?", "text": str(entry), "date": "", "end": "", "month": "", "week": "", "day": ""}


def make_calendar_entry(entry):
    """{kind: date|range|weeknday, ...} -> CalendarEntry."""
    kind = entry.get("kind")
    if kind == "date":
        return CalendarEntry(date=parse_date(entry.get("date")))
    if kind == "range":
        start, end = parse_date(entry.get("date")), parse_date(entry.get("end"))
        return CalendarEntry(dateRange=DateRange(startDate=start, endDate=end))
    if kind == "weeknday":
        return CalendarEntry(weekNDay=parse_weeknday(entry.get("month"), entry.get("week"), entry.get("day")))
    raise ValueError(tr("tipo di voce del calendario sconosciuto"))


def date_matches(entry, when=None):
    """La CalendarEntry comprende il giorno 'when' (datetime, di default oggi)?"""
    when = when or datetime.now()
    today = (when.year - 1900, when.month, when.day, when.isoweekday())

    def match(pattern):
        year, month, day, dow = tuple(pattern)
        if year != ANY and year != today[0]:
            return False
        if month == 13 and today[1] % 2 == 0 or month == 14 and today[1] % 2 == 1:
            return False
        if month not in (ANY, 13, 14) and month != today[1]:
            return False
        if day == 32 and today[2] != _calendar.monthrange(when.year, when.month)[1]:
            return False
        if day == 33 and today[2] % 2 == 0 or day == 34 and today[2] % 2 == 1:
            return False
        if day not in (ANY, 32, 33, 34) and day != today[2]:
            return False
        return dow == ANY or dow == today[3]

    choice = getattr(entry, "_choice", None)
    if choice == "date":
        return match(entry.date)
    if choice == "dateRange":
        start, end = tuple(entry.dateRange.startDate), tuple(entry.dateRange.endDate)
        key = today[:3]
        low = tuple(0 if v == ANY else v for v in start[:3])
        high = tuple(999 if v == ANY else v for v in end[:3])
        return low <= key <= high
    if choice == "weekNDay":
        month, week, day = bytes(entry.weekNDay)
        if month != ANY and not (month == today[1] or month == 13 and today[1] % 2 or month == 14 and not today[1] % 2):
            return False
        if day != ANY and day != today[3]:
            return False
        if week == ANY:
            return True
        if week == 6:
            return today[2] > _calendar.monthrange(when.year, when.month)[1] - 7
        return (today[2] - 1) // 7 + 1 == week
    return False


# ------------------------------------------------------------------ valori degli orari
KINDS = {"real": N_("numero"), "double": N_("numero"), "unsigned": N_("intero"), "integer": N_("intero"),
         "enumerated": N_("stato (active/inactive o numero)"), "boolean": N_("sì/no"), "null": N_("rilascio (null)"),
         "text": N_("testo")}


def atomic_value(value):
    """AnyAtomic (valore di un orario) -> il primitivo dentro."""
    if isinstance(value, AnyAtomic):
        try:
            return value.get_value()
        except Exception:
            return None
    return value


def value_kind(value):
    value = atomic_value(value)
    if isinstance(value, Null):
        return "null"
    if isinstance(value, Boolean):
        return "boolean"
    if isinstance(value, Double):
        return "double"
    if isinstance(value, Real):
        return "real"
    if isinstance(value, Enumerated):
        return "enumerated"
    if isinstance(value, Unsigned):
        return "unsigned"
    if isinstance(value, Integer):
        return "integer"
    if isinstance(value, CharacterString):
        return "text"
    return ""


def atomic_text(value):
    value = atomic_value(value)
    if value is None:
        return "—"
    if isinstance(value, Null):
        return "null"
    if isinstance(value, Boolean):
        return tr("sì") if bool(value) else "no"
    if isinstance(value, (Real, Double)):
        number = float(value)
        return str(number) if math.isnan(number) or math.isinf(number) else f"{number:.7g}"
    if isinstance(value, Enumerated):
        number = int(value)
        return {0: "inactive", 1: "active"}.get(number, str(number)) if type(value) is Enumerated else str(value)
    if isinstance(value, (Unsigned, Integer)):
        return str(int(value))
    return str(value)


def make_atomic(kind, text):
    """Testo -> primitivo del tipo dell'orario (kind da value_kind)."""
    raw = str(text if text is not None else "").strip()
    lowered = raw.lower()
    if lowered in ("null", "rilascia", "") and kind != "text":
        return Null(())
    try:
        if kind in ("real", "double", ""):
            if kind == "" and lowered in ("active", "inactive", "on", "off"):
                return Enumerated(1 if lowered in ("active", "on") else 0)
            number = float(raw.replace(",", "."))
            return Double(number) if kind == "double" else Real(number)
        if kind == "enumerated":
            aliases = {"active": 1, "on": 1, "inactive": 0, "off": 0}
            return Enumerated(aliases[lowered] if lowered in aliases else int(raw))
        if kind == "unsigned":
            number = int(raw)
            if number < 0:
                raise ValueError(raw)
            return Unsigned(number)
        if kind == "integer":
            return Integer(int(raw))
        if kind == "boolean":
            if lowered in ("1", "true", "vero", "sì", "si", "on"):
                return Boolean(True)
            if lowered in ("0", "false", "falso", "no", "off"):
                return Boolean(False)
            raise ValueError(raw)
        if kind == "text":
            return CharacterString(raw)
    except (ValueError, KeyError):
        raise ValueError(tr("\"{0}\" non va bene: serve {1}").format(raw, tr(KINDS.get(kind, kind)))) from None
    raise ValueError(tr("tipo di valore {0} non gestito").format(kind))


def time_values(entries):
    """[TimeValue] -> [{time, value}] in ordine di ora."""
    rows = [{"time": time_text(tv.time), "value": atomic_text(tv.value), "_t": tuple(tv.time)} for tv in entries or []]
    rows.sort(key=lambda r: r["_t"])
    for row in rows:
        row.pop("_t")
    return rows


def make_time_values(rows, kind):
    """[{time, value}] -> [TimeValue] ordinati; ValueError con la riga sbagliata."""
    out = []
    for row in rows:
        time_value = parse_time(row.get("time"))
        out.append((tuple(time_value), TimeValue(time=time_value, value=make_atomic(kind, row.get("value")))))
    seen = set()
    for key, _ in out:
        if key in seen:
            raise ValueError(tr("due valori alla stessa ora ({0})").format(time_text(Time(key))))
        seen.add(key)
    return [tv for _, tv in sorted(out, key=lambda item: item[0])]


def weekly_rows(weekly):
    """weekly-schedule (7 DailySchedule) -> 7 liste [{time, value}]."""
    days = [time_values(day.daySchedule) for day in list(weekly or [])[:7]]
    return days + [[] for _ in range(7 - len(days))]


def make_weekly(days, kind):
    """7 liste [{time, value}] -> lista di 7 DailySchedule."""
    if len(days) != 7:
        raise ValueError(tr("servono i 7 giorni della settimana"))
    out = []
    for index, rows in enumerate(days):
        try:
            out.append(DailySchedule(daySchedule=make_time_values(rows, kind)))
        except ValueError as exc:
            raise ValueError(f"{tr(DAYS[index])}: {exc}") from None
    return out


def special_event(event):
    """SpecialEvent -> {period, kind, ..., priority, values}."""
    period = event.period
    choice = getattr(period, "_choice", None)
    if choice == "calendarReference":
        ref = period.calendarReference
        info = {"kind": "calendar", "text": f"calendario {int(ref[1])}", "calendar": int(ref[1]),
                "date": "", "end": "", "month": "", "week": "", "day": ""}
    else:
        info = calendar_entry(period.calendarEntry)
        info["calendar"] = -1
    info["priority"] = int(event.eventPriority)
    info["values"] = time_values(event.listOfTimeValues)
    return info


def make_special_event(item, kind):
    """{kind: calendar|date|range|weeknday, ..., priority, values} -> SpecialEvent."""
    if item.get("kind") == "calendar":
        period = SpecialEventPeriod(calendarReference=ObjectIdentifier(f"calendar,{int(item.get('calendar'))}"))
    else:
        period = SpecialEventPeriod(calendarEntry=make_calendar_entry(item))
    priority = int(item.get("priority") or 16)
    if not 1 <= priority <= 16:
        raise ValueError(tr("priorità dell'eccezione fuori da 1–16"))
    return SpecialEvent(period=period, listOfTimeValues=make_time_values(item.get("values") or [], kind),
                        eventPriority=priority)


def schedule_value_now(weekly, exceptions, default, calendars=None, when=None):
    """Il valore che l'orario da' adesso (per il simulatore e per i test):
    eccezioni attive per priorita', poi il giorno della settimana, poi il default.
    calendars: {istanza: [CalendarEntry]}."""
    when = when or datetime.now()
    now = (when.hour, when.minute, when.second, 0)

    def pick(entries):
        chosen = None
        for tv in sorted(entries or [], key=lambda tv: tuple(tv.time)):
            if tuple(tv.time) <= now:
                chosen = tv.value
        return chosen

    best = None
    for event in exceptions or []:
        period = event.period
        if getattr(period, "_choice", None) == "calendarReference":
            entries = (calendars or {}).get(int(period.calendarReference[1]), [])
            active = any(date_matches(e, when) for e in entries)
        else:
            active = date_matches(period.calendarEntry, when)
        if not active:
            continue
        value = pick(event.listOfTimeValues)
        if value is not None and not isinstance(atomic_value(value), Null):
            if best is None or int(event.eventPriority) < best[0]:
                best = (int(event.eventPriority), value)
    if best is not None:
        return best[1]
    days = list(weekly or [])
    if len(days) == 7:
        value = pick(days[when.isoweekday() - 1].daySchedule)
        if value is not None and not isinstance(atomic_value(value), Null):
            return value
    return default


# ------------------------------------------------------------------ trend log
LOG_STATUS = {"log-disabled": N_("registrazione ferma"), "buffer-purged": N_("memoria svuotata"),
              "log-interrupted": N_("registrazione interrotta")}


def log_record(record):
    """LogRecord -> {t (secondi dal 1970), time, value (float o None), text, flags, kind}."""
    epoch = datetime_epoch(record.timestamp)
    datum = record.logDatum
    choice = getattr(datum, "_choice", None)
    raw = getattr(datum, choice, None) if choice else None
    value, kind = None, "value"
    if choice in ("realValue", "unsignedValue", "signedValue"):
        value = float(raw)
        text = atomic_text(raw)
    elif choice == "booleanValue":
        value = 1.0 if bool(raw) else 0.0
        text = tr("sì") if bool(raw) else "no"
    elif choice == "enumValue":
        value = float(int(raw))
        text = {0: "inactive", 1: "active"}.get(int(raw), str(int(raw)))
    elif choice == "bitstringValue":
        text = "".join("1" if b else "0" for b in raw)
    elif choice == "nullValue":
        text = "null"
    elif choice == "logStatus":
        kind = "status"
        names = [n for n in ("log-disabled", "buffer-purged", "log-interrupted")
                 if _bit(raw, ("log-disabled", "buffer-purged", "log-interrupted").index(n))]
        text = ", ".join(tr(LOG_STATUS[n]) for n in names) or tr("stato")
    elif choice == "failure":
        kind = "error"
        text = tr("errore: {0}").format(raw.errorCode) if raw is not None else tr("errore")
    elif choice == "timeChange":
        kind = "status"
        text = tr("ora cambiata di {0:+g} s").format(float(raw))
    else:
        text = str(raw)
    flags = ""
    if getattr(record, "statusFlags", None) is not None:
        names = ("in-alarm", "fault", "overridden", "out-of-service")
        flags = ", ".join(n for i, n in enumerate(names) if _bit(record.statusFlags, i))
    return {"t": epoch, "time": datetime_text(record.timestamp), "value": value, "text": text, "flags": flags,
            "kind": kind}


def log_multiple_record(record):
    """LogMultipleRecord -> {t, time, values [float o None], texts [...], kind}."""
    epoch = datetime_epoch(record.timestamp)
    data = record.logData
    choice = getattr(data, "_choice", None)
    if choice != "logData":
        text = tr("stato del registro") if choice == "logStatus" else tr("ora cambiata di {0:+g} s").format(float(data.timeChange))
        return {"t": epoch, "time": datetime_text(record.timestamp), "values": [], "texts": [text], "kind": "status"}
    values, texts = [], []
    for item in data.logData:
        inner = getattr(item, "_choice", None)
        raw = getattr(item, inner, None) if inner else None
        if inner in ("realValue", "unsignedValue", "signedValue"):
            values.append(float(raw))
            texts.append(atomic_text(raw))
        elif inner == "booleanValue":
            values.append(1.0 if bool(raw) else 0.0)
            texts.append(tr("sì") if bool(raw) else "no")
        elif inner == "enumValue":
            values.append(float(int(raw)))
            texts.append(str(int(raw)))
        else:
            values.append(None)
            texts.append(tr("errore") if inner == "failure" else str(raw))
    return {"t": epoch, "time": datetime_text(record.timestamp), "values": values, "texts": texts, "kind": "value"}


def make_log_record(epoch, value, flags=(0, 0, 0, 0)):
    """(secondi, valore) -> LogRecord (per il simulatore)."""
    if isinstance(value, bool):
        datum = LogRecordLogDatum(booleanValue=value)
    elif isinstance(value, str):
        datum = LogRecordLogDatum(enumValue=1 if value == "active" else 0)
    else:
        datum = LogRecordLogDatum(realValue=float(value))
    return LogRecord(timestamp=make_datetime(epoch), logDatum=datum, statusFlags=list(flags))


def _bit(bits, index):
    try:
        return bool(list(bits)[index])
    except (IndexError, TypeError):
        return False


def bits_text(bits, names):
    return ", ".join(n for i, n in enumerate(names) if _bit(bits, i))


def make_bitstring(kind, text):
    """Testo -> BitString del tipo della proprieta': '1,0,0,0', '1000' o i nomi dei bit."""
    raw = str(text or "").strip()
    names = getattr(kind, "_bitstring_names", None) or {}
    length = getattr(kind, "_bitstring_length", None) or (max(names.values()) + 1 if names else None)
    if re.fullmatch(r"[01](\s*[,; ]\s*[01])*", raw) or re.fullmatch(r"[01]+", raw):
        bits = [int(b) for b in re.findall(r"[01]", raw)]
    else:
        bits = [0] * (length or 0)
        for part in re.split(r"[,;]", raw):
            part = part.strip()
            if not part:
                continue
            key = next((n for n in names if n.lower() == part.lower() or _kebab(n) == part.lower()), None)
            if key is None:
                raise ValueError(tr("bit \"{0}\" sconosciuto").format(part) + (f": {', '.join(_kebab(n) for n in names)}" if names else ""))
            index = names[key]
            if index >= len(bits):
                bits += [0] * (index + 1 - len(bits))
            bits[index] = 1
    if length and len(bits) < length:
        bits += [0] * (length - len(bits))
    return kind(bits) if kind is not BitString else BitString(bits)


def _kebab(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()
