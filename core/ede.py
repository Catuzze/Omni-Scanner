"""Export EDE (Engineering Data Exchange, formato B.I.G.-EU) dei punti BACnet.

L'EDE e' il modo standard di passare l'elenco dei punti di un impianto BACnet
a chi integra (supervisori, LogicMachine, altri strumenti): un CSV con ";"
e un'intestazione fissa, piu' un secondo file con i testi degli stati dei
multistato e dei binari: <nome>_EDE.csv e <nome>_StateTexts.csv.
"""
from datetime import datetime

from bacpypes3.basetypes import EngineeringUnits
from bacpypes3.primitivedata import ObjectType

from .bacnet import OBJECT_ABBREV

EDE_COLUMNS = ("keyname", "device obj.-instance", "object-name", "object-type", "object-instance",
               "description", "present-value-default", "min-present-value", "max-present-value", "settable",
               "supports COV", "hi-limit", "low-limit", "state-text-reference", "unit-code",
               "vendor-specific-address")
# Tipi su cui di solito si scrive (uscite e valori): "Y" nella colonna settable.
SETTABLE = {"analog-output", "analog-value", "binary-output", "binary-value", "multi-state-output",
            "multi-state-value", "integer-value", "positive-integer-value", "large-analog-value",
            "character-string-value"}


def _cell(value):
    text = "" if value is None else str(value)
    return text.replace(";", ",").replace("\n", " ").replace("\r", " ")


def _type_code(kind):
    try:
        return int(ObjectType(kind))
    except Exception:
        return ""


def _unit_code(units):
    if units in (None, ""):
        return ""
    try:
        return int(EngineeringUnits(str(units)))
    except Exception:
        return ""


def build_ede(project, author, devices):
    """devices: [{"instance", "name", "objects": [{"type", "instance", "name",
    "description", "value", "units", "states"}]}] -> (testo EDE, testo stati).
    "states": elenco dei testi degli stati (per i binari: [inattivo, attivo])."""
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    lines = [
        "#Engineering-Data-Exchange - B.I.G.-EU",
        f"PROJECT_NAME;{_cell(project)}",
        "VERSION_OF_REFERENCEFILE;1",
        f"TIMESTAMP_OF_LAST_CHANGE;{now}",
        f"AUTHOR_OF_LAST_CHANGE;{_cell(author)}",
        "VERSION_OF_LAYOUT;2",
        "#mandatory;mandatory;mandatory;mandatory;mandatory;optional;optional;optional;optional;optional;"
        "optional;optional;optional;optional;optional;optional",
        "# " + ";".join(EDE_COLUMNS),
    ]
    state_lines = ["#State Texts", "#Reference Number;Text 1;Text 2;Text 3;..."]
    references = {}
    for device in devices:
        instance = device["instance"]
        for obj in device["objects"]:
            kind = obj["type"]
            states = [str(s) for s in (obj.get("states") or []) if str(s)]
            reference = ""
            if states:
                key = tuple(states)
                if key not in references:
                    references[key] = len(references) + 1
                    state_lines.append(";".join([str(references[key])] + [_cell(s) for s in states]))
                reference = references[key]
            keyname = f"{instance}_{OBJECT_ABBREV.get(kind, kind)}{obj['instance']}"
            lines.append(";".join(_cell(v) for v in (
                keyname, instance, obj.get("name", ""), _type_code(kind), obj["instance"],
                obj.get("description", ""), obj.get("value", ""), "", "", "Y" if kind in SETTABLE else "N",
                "", "", "", reference, _unit_code(obj.get("units")), "")))
    return "\n".join(lines) + "\n", "\n".join(state_lines) + "\n"
