"""Caricamento e validazione di profili (omni-lab/profile@1) e banchi (omni-lab/bench@1).

Ogni errore e' un ValueError con un messaggio in italiano che dice dove sta il problema."""
import copy
import json
import re
from pathlib import Path

from . import SCHEMA_BENCH, SCHEMA_PROFILE

TABLES = ("coil", "discrete", "holding", "input")
TYPES = ("bool", "uint16")
ACCESS = ("r", "rw")
ROLES = ("command", "feedback", "status")
PROTOCOLS = ("modbus-tcp",)

# comportamenti scritti nel codice: punti che il profilo deve avere e guasti che sa simulare
BEHAVIOR_POINTS = {"pump": ("run_cmd", "run_fb", "fault", "speed_sp", "speed_fb")}
BEHAVIOR_FAULTS = {"pump": ("fail_to_start",)}

DIR_PROFILES = Path(__file__).with_name("profiles")
FILE_BENCH = Path(__file__).with_name("benches") / "pompe.json"

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_KEY = re.compile(r"^[a-z][a-z0-9_]*$")


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _localized(v, dove: str, obbligatorio=True):
    """Testo IT/EN: dizionario lingua -> stringa, con almeno una lingua."""
    if v is None and not obbligatorio:
        return
    if not isinstance(v, dict) or not v:
        raise ValueError(f"{dove}: serve un testo con le lingue, per esempio {{\"it\": \"...\", \"en\": \"...\"}}")
    for lang, txt in v.items():
        if not isinstance(lang, str) or not isinstance(txt, str) or not txt.strip():
            raise ValueError(f"{dove}: il testo di '{lang}' deve essere una stringa non vuota")


def _dict(v, dove: str) -> dict:
    if not isinstance(v, dict):
        raise ValueError(f"{dove}: deve essere un oggetto JSON")
    return v


def _validate_point(p, i: int, behavior_ok=None) -> None:
    dove = f"points[{i}]"
    _dict(p, dove)
    key = p.get("key")
    if not isinstance(key, str) or not _KEY.match(key):
        raise ValueError(f"{dove}: 'key' mancante o non valida (minuscole, cifre e _)")
    dove = f"punto '{key}'"
    if p.get("table") not in TABLES:
        raise ValueError(f"{dove}: tabella sconosciuta {p.get('table')!r} (ammesse: {', '.join(TABLES)})")
    if not _int(p.get("offset")) or not 0 <= p["offset"] <= 65535:
        raise ValueError(f"{dove}: 'offset' deve essere un intero tra 0 e 65535")
    if p.get("type") not in TYPES:
        raise ValueError(f"{dove}: tipo sconosciuto {p.get('type')!r} (ammessi: {', '.join(TYPES)})")
    if p.get("access") not in ACCESS:
        raise ValueError(f"{dove}: 'access' deve essere 'r' o 'rw'")
    if p["access"] == "rw" and p["table"] in ("discrete", "input"):
        raise ValueError(f"{dove}: nella tabella '{p['table']}' l'accesso e' solo 'r', non 'rw'")
    if p["type"] == "bool" and p["table"] in ("holding", "input"):
        raise ValueError(f"{dove}: un punto bool sta in coil o discrete")
    if p["type"] == "uint16" and p["table"] in ("coil", "discrete"):
        raise ValueError(f"{dove}: un punto uint16 sta in holding o input")
    role = p.get("role", "status")
    if role not in ROLES:
        raise ValueError(f"{dove}: 'role' sconosciuto {role!r} (ammessi: {', '.join(ROLES)})")
    lim = 1 if p["type"] == "bool" else 65535
    lo, hi = p.get("min", 0), p.get("max", lim)
    for nome, v in (("min", lo), ("max", hi)):
        if not _int(v) or not 0 <= v <= lim:
            raise ValueError(f"{dove}: '{nome}' deve essere un intero tra 0 e {lim}")
    if lo > hi:
        raise ValueError(f"{dove}: 'min' ({lo}) e' maggiore di 'max' ({hi})")
    ini = p.get("initial", 0)
    if not _int(ini):
        raise ValueError(f"{dove}: 'initial' deve essere un intero")
    if not lo <= ini <= hi:
        raise ValueError(f"{dove}: 'initial' ({ini}) e' fuori da min/max ({lo}-{hi})")
    if "scale" in p and (not _num(p["scale"]) or p["scale"] <= 0):
        raise ValueError(f"{dove}: 'scale' deve essere un numero maggiore di zero")
    if "decimals" in p and (not _int(p["decimals"]) or not 0 <= p["decimals"] <= 6):
        raise ValueError(f"{dove}: 'decimals' deve essere un intero tra 0 e 6")
    if "unit" in p and not isinstance(p["unit"], str):
        raise ValueError(f"{dove}: 'unit' deve essere una stringa")
    _localized(p.get("name"), f"{dove}, 'name'")


def validate_profile(d: dict) -> dict:
    """Controlla un profilo e ne torna una copia. ValueError se qualcosa non va."""
    _dict(d, "profilo")
    if d.get("schema") != SCHEMA_PROFILE:
        raise ValueError(f"profilo: 'schema' deve essere '{SCHEMA_PROFILE}' (trovato {d.get('schema')!r})")
    pid = d.get("id")
    if not isinstance(pid, str) or not _ID.match(pid):
        raise ValueError("profilo: 'id' mancante o non valido (minuscole, cifre, - e _)")
    dove = f"profilo '{pid}'"
    _localized(d.get("name"), f"{dove}, 'name'")
    _localized(d.get("description"), f"{dove}, 'description'", obbligatorio=False)
    if d.get("protocol", "modbus-tcp") not in PROTOCOLS:
        raise ValueError(f"{dove}: protocollo sconosciuto {d.get('protocol')!r}")
    beh = d.get("behavior")
    if beh not in BEHAVIOR_POINTS:
        raise ValueError(f"{dove}: comportamento sconosciuto {beh!r} (ammessi: {', '.join(BEHAVIOR_POINTS)})")
    params = _dict(d.get("parameters", {}), f"{dove}, 'parameters'")
    if beh == "pump":
        ritardo = params.get("start_delay_s", 2.0)
        if not _num(ritardo) or ritardo < 0 or ritardo > 3600:
            raise ValueError(f"{dove}: 'start_delay_s' deve essere un numero tra 0 e 3600")
    punti = d.get("points")
    if not isinstance(punti, list) or not punti:
        raise ValueError(f"{dove}: 'points' deve essere un elenco non vuoto")
    chiavi, indirizzi = set(), {}
    for i, p in enumerate(punti):
        _validate_point(p, i)
        if p["key"] in chiavi:
            raise ValueError(f"{dove}: chiave punto duplicata '{p['key']}'")
        chiavi.add(p["key"])
        addr = (p["table"], p["offset"])
        if addr in indirizzi:
            raise ValueError(f"{dove}: offset {p['offset']} duplicato nella tabella '{p['table']}' "
                             f"('{indirizzi[addr]}' e '{p['key']}')")
        indirizzi[addr] = p["key"]
    for k in BEHAVIOR_POINTS[beh]:
        if k not in chiavi:
            raise ValueError(f"{dove}: il comportamento '{beh}' vuole il punto '{k}'")
    guasti = d.get("faults", [])
    if not isinstance(guasti, list):
        raise ValueError(f"{dove}: 'faults' deve essere un elenco")
    fk = set()
    for i, f in enumerate(guasti):
        _dict(f, f"{dove}, faults[{i}]")
        k = f.get("key")
        if k not in BEHAVIOR_FAULTS[beh]:
            raise ValueError(f"{dove}: guasto sconosciuto {k!r} per il comportamento '{beh}' "
                             f"(ammessi: {', '.join(BEHAVIOR_FAULTS[beh])})")
        if k in fk:
            raise ValueError(f"{dove}: guasto duplicato '{k}'")
        fk.add(k)
        _localized(f.get("name"), f"{dove}, guasto '{k}', 'name'")
        _localized(f.get("description"), f"{dove}, guasto '{k}', 'description'", obbligatorio=False)
    return copy.deepcopy(d)


def validate_bench(d: dict, profiles: dict | None = None) -> dict:
    """Controlla un banco e ne torna una copia. Con `profiles` verifica anche che i profili esistano."""
    _dict(d, "banco")
    if d.get("schema") != SCHEMA_BENCH:
        raise ValueError(f"banco: 'schema' deve essere '{SCHEMA_BENCH}' (trovato {d.get('schema')!r})")
    _localized(d.get("name"), "banco, 'name'")
    if "modbus" in d:
        m = _dict(d["modbus"], "banco, 'modbus'")
        if not isinstance(m.get("host", ""), str) or not m.get("host", "x"):
            raise ValueError("banco: 'modbus.host' deve essere una stringa")
        if "port" in m and (not _int(m["port"]) or not 0 <= m["port"] <= 65535):
            raise ValueError("banco: 'modbus.port' deve essere un intero tra 0 e 65535")
    devs = d.get("devices")
    if not isinstance(devs, list) or not devs:
        raise ValueError("banco: 'devices' deve essere un elenco non vuoto")
    visti = set()
    for i, dev in enumerate(devs):
        _dict(dev, f"banco, devices[{i}]")
        uid = dev.get("unit_id")
        if not _int(uid) or not 1 <= uid <= 247:
            raise ValueError(f"banco, devices[{i}]: 'unit_id' deve essere un intero tra 1 e 247 (trovato {uid!r})")
        if uid in visti:
            raise ValueError(f"banco: unit_id {uid} duplicato")
        visti.add(uid)
        if not isinstance(dev.get("name"), str) or not dev["name"].strip():
            raise ValueError(f"banco, ID {uid}: 'name' deve essere una stringa non vuota")
        pid = dev.get("profile")
        if not isinstance(pid, str) or not pid:
            raise ValueError(f"banco, ID {uid}: manca 'profile'")
        if profiles is not None and pid not in profiles:
            raise ValueError(f"banco, ID {uid}: profilo '{pid}' mancante "
                             f"(disponibili: {', '.join(sorted(profiles)) or 'nessuno'})")
    return copy.deepcopy(d)


def _read_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError as e:
        raise ValueError(f"{path}: file non leggibile ({e.strerror or e})") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"{path}: JSON non valido (riga {e.lineno}, colonna {e.colno}: {e.msg})") from e


def load_profiles(directory=DIR_PROFILES) -> dict:
    """Legge tutti i *.json di una cartella: {id: profilo}."""
    cartella = Path(directory)
    if not cartella.is_dir():
        raise ValueError(f"{cartella}: cartella dei profili non trovata")
    out = {}
    for f in sorted(cartella.glob("*.json")):
        try:
            p = validate_profile(_read_json(f))
        except ValueError as e:
            if str(e).startswith(str(f)):
                raise
            raise ValueError(f"{f.name}: {e}") from e
        if p["id"] in out:
            raise ValueError(f"{f.name}: id profilo '{p['id']}' gia' usato da un altro file")
        out[p["id"]] = p
    return out


def load_bench(path=FILE_BENCH, profiles: dict | None = None) -> dict:
    """Legge un banco; con `profiles` controlla anche i riferimenti ai profili."""
    try:
        return validate_bench(_read_json(Path(path)), profiles)
    except ValueError as e:
        if str(e).startswith(str(path)):
            raise
        raise ValueError(f"{Path(path).name}: {e}") from e
