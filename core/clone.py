"""Clone di un dispositivo (6.5, versione di prova): il file .json che
l'esplorazione salva e il server simulato riproduce.

In cantiere si esplora il dispositivo e se ne registra l'andamento per un po'
(Esplora dispositivo); in ufficio il server simulato diventa quel dispositivo,
con gli stessi indirizzi (e gli stessi buchi), la stessa identificazione FC43
e i valori registrati che si ripetono in giro. Serve a preparare una
LogicMachine o un supervisore senza tornare sull'impianto.

Il file:
  {"format": "<formato>-clone", "version": 1, "created": "...", "app": "6.5-beta1",
   "source": {"slave": 1, "connection": "TCP 192.168.1.10:502", "identity": {...}},
   "interval_s": 1.0, "times": [0.0, 1.0, ...],
   "tables": {"holding": {"addresses": [0, 1, ...], "samples": [[...], [...]],
                          "absent": [[12, 99]]}, ...},
   "proposals": [{"table": "holding", "address": 0, "type": "FLOAT32", ...}]}
"samples" ha una riga per istante, un valore per indirizzo (null se quella
lettura non e' riuscita). <formato> e' la voce dell'edizione
(edizioni/<id>/edizione.ini): si aprono anche i cloni delle altre edizioni.
"""
import math
from datetime import datetime

from .automap import compress
from .edizione import CURRENT as EDITION, NAME
from .i18n import tr

CLONE_FORMAT = EDITION.file_format("clone")
TABLE_KEYS = {"Holding Registers": "holding", "Input Registers": "input",
              "Coils": "coil", "Discrete Inputs": "discrete"}
TABLE_NAMES = {"holding": "holding", "input": "input", "coil": "coil", "discrete": "ingressi"}
MAX_ADDRESSES = 20000       # per tabella: oltre, il file non e' un clone sensato


def build_clone(slave, series, times, interval_s, absent=None, identity=None, connection="", proposals=None,
                app=""):
    """series: {regtype: {indirizzo: [valori]}} dal campionamento."""
    tables = {}
    for regtype, by_address in series.items():
        addresses = sorted(a for a, values in by_address.items() if any(v is not None for v in values))
        if not addresses:
            continue
        rows = [[by_address[a][i] if i < len(by_address[a]) else None for a in addresses]
                for i in range(len(times))]
        tables[TABLE_KEYS[regtype]] = {
            "addresses": addresses,
            "samples": rows,
            "absent": [list(r) for r in compress((absent or {}).get(regtype, []))],
        }
    return {
        "format": CLONE_FORMAT, "version": 1,
        "created": datetime.now().isoformat(timespec="seconds"), "app": app,
        "source": {"slave": int(slave), "connection": connection, "identity": dict(identity or {})},
        "interval_s": float(interval_s), "times": list(times),
        "tables": tables,
        "proposals": [dict(p) for p in (proposals or [])],
    }


def validate(data):
    """Controlla un clone letto da file. ValueError con il motivo in italiano.

    BUGFIX (file malformati): prima si guardava solo la forma esterna, e un
    "source" scritto come lista o una tabella senza indirizzi finivano in un
    AttributeError o un IndexError, fuori dal messaggio normale. Qui si
    controlla ogni campo che usano layout, frames, describe e il server
    (identificazione FC43, intervallo, valori dentro la scala della tabella)."""
    if not isinstance(data, dict) or not EDITION.reads_format(data.get("format"), "clone"):
        raise ValueError(tr("non è un clone di {app} (si salva da Esplora dispositivo)").format(app=NAME))
    source = data.get("source")
    if not isinstance(source, dict):
        raise ValueError(tr("manca la descrizione del dispositivo clonato"))
    try:
        slave = int(source.get("slave"))
    except (TypeError, ValueError):
        raise ValueError(tr("manca lo slave del dispositivo clonato")) from None
    if not 1 <= slave <= 247:
        raise ValueError(tr("slave {0} non valido").format(slave))
    identity = source.get("identity") or {}
    if not isinstance(identity, dict) or not all(
            isinstance(k, str) and isinstance(v, (str, int, float)) for k, v in identity.items()):
        raise ValueError(tr("identificazione FC43 non valida"))
    try:
        interval = float(data.get("interval_s") or 1.0)
    except (TypeError, ValueError):
        raise ValueError(tr("intervallo fra i campioni non valido")) from None
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError(tr("intervallo fra i campioni non valido"))
    tables = data.get("tables")
    if not isinstance(tables, dict) or not tables:
        raise ValueError(tr("il clone non contiene indirizzi"))
    for key, table in tables.items():
        if key not in TABLE_NAMES:
            raise ValueError(tr("tabella sconosciuta: {0}").format(key))
        if not isinstance(table, dict):
            raise ValueError(tr("tabella {0}: formato non valido").format(key))
        addresses = table.get("addresses")
        samples = table.get("samples")
        if not isinstance(addresses, list) or not addresses or not isinstance(samples, list) or not samples:
            raise ValueError(tr("tabella {0}: indirizzi o campioni mancanti").format(key))
        if len(addresses) > MAX_ADDRESSES or any(type(a) is not int or not 0 <= a <= 65535 for a in addresses):
            raise ValueError(tr("tabella {0}: indirizzi non validi").format(key))
        if len(set(addresses)) != len(addresses):
            raise ValueError(tr("tabella {0}: indirizzi ripetuti").format(key))
        top = 1 if key in ("coil", "discrete") else 0xFFFF
        for row in samples:
            if not isinstance(row, list) or len(row) != len(addresses):
                raise ValueError(tr("tabella {0}: ogni campione deve avere un valore per indirizzo").format(key))
            if any(v is not None and (type(v) not in (int, bool) or not 0 <= v <= top) for v in row):
                raise ValueError(tr("tabella {0}: valori non validi (ammessi da 0 a {1})").format(key, top))
        if not isinstance(table.get("absent", []), list):
            raise ValueError(tr("tabella {0}: elenco degli indirizzi assenti non valido").format(key))
    return data


def _filled(table):
    """Campioni senza buchi: una lettura fallita prende il valore precedente
    (o il primo valido)."""
    addresses = table["addresses"]
    columns = list(zip(*table["samples"])) if table["samples"] else [[] for _ in addresses]
    filled = []
    for column in columns:
        first = next((v for v in column if v is not None), 0)
        last, out = first, []
        for v in column:
            last = last if v is None else v
            out.append(int(last))
        filled.append(out)
    return [list(row) for row in zip(*filled)]


def _blocks(addresses, row):
    """(indirizzi, una riga di valori) -> [(inizio, [valori])] contigui."""
    by_address = dict(zip(addresses, row))
    return [(a, [by_address[x] for x in range(a, b + 1)]) for a, b in compress(addresses)]


def layout(data):
    """Per ModbusServerEngine(layout=...): i valori del primo istante."""
    out = {}
    for key, table in data["tables"].items():
        rows = _filled(table)
        out[key] = _blocks(table["addresses"], rows[0]) if rows else []
    return out


def frames(data):
    """Per ModbusServerEngine.start_replay: un fotogramma per istante, con
    solo i blocchi che cambiano rispetto all'istante prima (il primo li ha
    tutti, perche' dopo il giro si riparte da li')."""
    tables = {key: (table["addresses"], _filled(table)) for key, table in data["tables"].items()}
    count = max((len(rows) for _, rows in tables.values()), default=0)
    out = []
    for i in range(count):
        frame = []
        for key, (addresses, rows) in tables.items():
            row = rows[min(i, len(rows) - 1)]
            previous = rows[i - 1] if 0 < i < len(rows) else None
            for start, values in _blocks(addresses, row):
                if previous is not None:
                    before = dict(zip(addresses, previous))
                    if all(before[start + k] == v for k, v in enumerate(values)):
                        continue
                frame.append((key, start, values))
        out.append(frame)
    return out


def describe(data):
    """'slave 1 · EMD3-400 · 50 holding (0–49), 10 input · 10 campioni ogni 1 s'."""
    source = data.get("source") or {}
    identity = source.get("identity") or {}
    model = identity.get("Modello") or identity.get("Nome prodotto") or identity.get("Codice prodotto") or ""
    parts = [f"slave {source.get('slave')}"] + ([model] if model else [])
    tables = []
    for key, table in data["tables"].items():
        spans = compress(table["addresses"])
        where = ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in spans[:3]) + (", …" if len(spans) > 3 else "")
        tables.append(f"{len(table['addresses'])} {TABLE_NAMES[key]} ({where})")
    samples = max((len(t["samples"]) for t in data["tables"].values()), default=0)
    interval = float(data.get("interval_s") or 1.0)
    return " · ".join(parts + [", ".join(tables),
                               tr("{0} {1} ogni {2:g} s").format(samples, tr('campione' if samples == 1 else 'campioni'), interval)])
