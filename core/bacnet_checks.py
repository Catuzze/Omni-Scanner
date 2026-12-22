"""Controllo di messa in servizio BACnet e scritture in serie da file, senza Qt.

Controllo: per ogni oggetto con un valore si leggono fuori servizio, affidabilita', status-flags,
stato degli eventi, priority-array e COV increment, e se ne ricavano le cose da guardare prima di
consegnare un impianto:

- fuori servizio (out-of-service vero): il valore non segue il campo;
- affidabilita' diversa da no-fault-detected (sonda scollegata, fuori scala...);
- in allarme (status-flags o event-state diverso da normal) e guasto (fault);
- forzato in locale (overridden);
- priorita' occupate nel priority-array: un comando lasciato a mano (una riga per livello, cosi'
  si puo' rilasciare proprio quello);
- COV increment a 0: notifica a ogni minima variazione (rete carica con molti iscritti).

Scritture da file: righe "dispositivo;oggetto;proprieta';valore;priorita'" (anche con la
virgola, intestazione facoltativa, # commento). Il file si controlla tutto prima di scrivere.
"""
import csv
import io

from . import bacnet as bn
from .i18n import N_, tr

# categorie dei risultati, nell'ordine in cui si mostrano
CATEGORIES = ("oos", "reliability", "fault", "alarm", "overridden", "priority", "cov")
CATEGORY_TEXT = {
    "oos": N_("Fuori servizio"),
    "reliability": N_("Affidabilità"),
    "fault": N_("Guasto"),
    "alarm": N_("In allarme"),
    "overridden": N_("Forzato in locale"),
    "priority": N_("Priorità occupata"),
    "cov": N_("COV increment 0"),
}
CATEGORY_LEVEL = {"oos": "warning", "reliability": "danger", "fault": "danger", "alarm": "danger",
                  "overridden": "warning", "priority": "info", "cov": "info"}

BASE_PROPERTIES = ("object-name", "out-of-service", "reliability", "status-flags", "event-state")
COMMANDABLE = {
    "analog-output", "analog-value", "binary-output", "binary-value", "multi-state-output",
    "multi-state-value", "integer-value", "positive-integer-value", "large-analog-value",
    "character-string-value", "lighting-output", "binary-lighting-output",
}
COV_TYPES = {"analog-input", "analog-output", "analog-value", "large-analog-value", "integer-value",
             "positive-integer-value", "loop", "accumulator", "pulse-converter"}
CHECKED_TYPES = set(bn.VALUE_TYPES)
STEP = 48            # oggetti per giro di letture (come objects_summary)
MAX_WRITES = 5000    # righe di un file di scritture


def checked(oids):
    """Gli oggetti che il controllo guarda (quelli con un valore)."""
    return [oid for oid in oids if str(oid[0]) in CHECKED_TYPES]


def _pass(engine, instance, requests, values, progress, done, total):
    for start in range(0, len(requests), STEP):
        values.update(engine.read_multiple(instance, requests[start:start + STEP]))
        if progress:
            progress(min(done + start + STEP, total), total)


def scan(engine, instance, oids, progress=None):
    """Legge le proprieta' del controllo: [{"oid", "values": {prop: valore o None}}].
    Tre giri separati (base, priority-array, COV increment): certi dispositivi rifiutano tutta la
    richiesta di un oggetto se una proprieta' non c'e', e cosi' le altre restano."""
    oids = checked(oids)
    base = [(oid, list(BASE_PROPERTIES)) for oid in oids]
    prio = [(oid, ["priority-array"]) for oid in oids if str(oid[0]) in COMMANDABLE]
    cov = [(oid, ["cov-increment"]) for oid in oids if str(oid[0]) in COV_TYPES]
    total = len(base) + len(prio) + len(cov)
    values = {}
    _pass(engine, instance, base, values, progress, 0, total)
    _pass(engine, instance, prio, values, progress, len(base), total)
    _pass(engine, instance, cov, values, progress, len(base) + len(prio), total)
    rows = []
    for oid in oids:
        key = bn.object_text(oid)

        def get(prop):
            value = values.get((key, prop))
            return None if value is None or isinstance(value, bn.ErrorType) else value

        rows.append({"oid": oid, "values": {p: get(p) for p in
                                            BASE_PROPERTIES + ("priority-array", "cov-increment")}})
    return rows


def _flags(value):
    try:
        bits = [int(b) for b in list(value)]
    except (TypeError, ValueError):
        return [0, 0, 0, 0]
    return (bits + [0, 0, 0, 0])[:4]


def _enum_text(value):
    if value is None:
        return ""
    return bn.format_value(value)


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def findings(instance, rows):
    """Le cose da guardare, una riga per problema:
    {"device", "object", "short", "name", "category", "problem", "detail", "level", "priority"}.
    priority: il livello occupato (solo per "priority"), 0 per gli altri."""
    out = []
    for row in rows:
        oid, values = row["oid"], row["values"]
        key, short = bn.object_text(oid), bn.object_short(oid)
        name = bn.format_value(values.get("object-name")) if values.get("object-name") is not None else ""

        def add(category, detail="", priority=0):
            out.append({"device": int(instance), "object": key, "short": short, "name": name,
                        "category": category, "problem": tr(CATEGORY_TEXT[category]), "detail": detail,
                        "level": CATEGORY_LEVEL[category], "priority": priority})

        flags = _flags(values.get("status-flags")) if values.get("status-flags") is not None else [0, 0, 0, 0]
        oos = values.get("out-of-service")
        if (oos is not None and bool(oos)) or flags[3]:
            add("oos")
        reliability = _enum_text(values.get("reliability"))
        if reliability and reliability != "no-fault-detected":
            add("reliability", reliability)
        if flags[1] and not (reliability and reliability != "no-fault-detected"):
            add("fault")
        event = _enum_text(values.get("event-state"))
        if flags[0] or (event and event != "normal"):
            add("alarm", event if event and event != "normal" else "")
        if flags[2]:
            add("overridden")
        slots = bn.priority_slots(values.get("priority-array")) or []
        for level, text in enumerate(slots, start=1):
            if text:
                add("priority", tr("livello {0}: {1}").format(level, text), level)
        increment = _number(values.get("cov-increment"))
        if increment is not None and increment == 0:
            add("cov", tr("notifica a ogni variazione"))
    order = {c: i for i, c in enumerate(CATEGORIES)}
    out.sort(key=lambda f: (f["device"], order[f["category"]], f["object"], f["priority"]))
    return out


def summary(found):
    """{categoria: quante righe}."""
    counts = {c: 0 for c in CATEGORIES}
    for f in found:
        counts[f["category"]] += 1
    return counts


def export_csv(path, found):
    """Scrive i risultati in un CSV con il punto e virgola (si apre in Excel)."""
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f, delimiter=";")
        out.writerow([tr("Dispositivo"), tr("Oggetto"), tr("Nome"), tr("Problema"), tr("Dettaglio")])
        for item in found:
            out.writerow([item["device"], item["object"], item["name"], item["problem"], item["detail"]])


# =====================================================================
# scritture in serie da file
# =====================================================================
def _split(line):
    delimiter = ";" if line.count(";") >= line.count(",") else ","
    return [cell.strip() for cell in next(csv.reader([line], delimiter=delimiter))]


def parse_writes(text):
    """Le scritture di un file: ([{"line", "device", "object", "prop", "index", "value", "priority"}],
    [errori "riga N: ..."]). Colonne: dispositivo, oggetto ("AV 3" o "analog-value,3"), proprieta'
    (present-value se vuota; "state-text[2]" per un elemento), valore ("null" per rilasciare con
    una priorita'), priorita' (1-16, facoltativa)."""
    items, errors = [], []
    for number, raw in enumerate(io.StringIO(text), start=1):
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        cells = _split(line)
        if not items and not errors and cells[0].lower() in ("dispositivo", "device", "istanza", "instance"):
            continue                                           # intestazione
        if len(cells) >= 3 and cells[2].isdigit() and cells[1] and not any(ch.isdigit() for ch in cells[1]):
            cells[1:3] = [f"{cells[1]},{cells[2]}"]            # "binary-output,1" diviso dalla virgola
        cells += [""] * (5 - len(cells))
        device, obj, prop, value, priority = cells[:5]
        try:
            if any(cells[5:]):                                 # "...,21,5,8": 21 con priorita' 5, e l'8 perso
                raise ValueError(tr("più di 5 colonne (con la virgola decimale separa le colonne con il punto e virgola)"))
            if not device.isdigit() or not 0 <= int(device) <= 4194303:
                raise ValueError(tr("dispositivo \"{0}\" non valido").format(device))
            try:
                oid = bn.parse_object(obj)
            except (ValueError, TypeError, KeyError):
                raise ValueError(tr("oggetto \"{0}\" non valido").format(obj)) from None
            prop = prop or "present-value"
            index = None
            if prop.endswith("]") and "[" in prop:
                prop, _bracket, rest = prop.partition("[")
                rest = rest[:-1]
                if not rest.isdigit():
                    raise ValueError(tr("indice \"{0}\" non valido").format(rest))
                index = int(rest)
            level = None
            if priority:
                if not priority.isdigit() or not 1 <= int(priority) <= 16:
                    raise ValueError(tr("priorità \"{0}\" fuori da 1–16").format(priority))
                level = int(priority)
            if value.lower() in ("", "null", "rilascia") and level is None:
                raise ValueError(tr("per rilasciare serve la priorità"))
        except ValueError as exc:
            errors.append(tr("riga {0}: {1}").format(number, exc))
            continue
        items.append({"line": number, "device": int(device), "object": bn.object_text(oid), "prop": prop,
                      "index": index, "value": value, "priority": level})
        if len(items) > MAX_WRITES:
            errors.append(tr("più di {0} scritture: dividi il file").format(MAX_WRITES))
            break
    return items, errors


def write_label(item):
    prop = item["prop"] + (f"[{item['index']}]" if item.get("index") is not None else "")
    target = f"{item['device']} · {bn.object_short(bn.parse_object(item['object']))} · {prop}"
    value = item["value"] if item["value"] else "null"
    return target + f" = {value}" + (f" @{item['priority']}" if item.get("priority") else "")
