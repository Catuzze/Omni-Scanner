"""7.22: la mappa di decodifica come file da importare in EBO (EcoStruxure Building Operation).

Il formato viene dalle esportazioni vere dell'utente (EBO 3.2.1.630) e da tre file di prova che
l'utente ha importato in EBO con tutti i punti giusti (tipo, registro, function code, gain):

    <ObjectSet ExportMode="Standard" Note="TypesFirst" Version="...">
      <MetaInformation> ExportMode, RuntimeVersion, SourceVersion, ServerFullPath </MetaInformation>
      <ExportedObjects>
        <OI NAME="dispositivo" TYPE="modbus.network.TCPDevice">   (o MasterDevice, seriale)
          <PI Name="DeviceAddress" Value="4"/> ...
          <OI NAME="punto" TYPE="modbus.point.AnalogInput"> <PI .../> </OI>

- Tre famiglie di dispositivo: Modbus TCP (`modbus.network.TCPDevice`, con IPAddress e IPPort),
  seriale (`modbus.network.MasterDevice`) e seriale MPX (`bacnet.mpx.modbus.MasterDevice`, punti
  `bacnet.mpx.modbus.point.*` con BitMask). L'oggetto BACnet dei punti MPX lo assegna EBO
  all'importazione (provato: senza BACnetName e ForeignAddress l'import va).
- `RegisterType` e' la posizione nella tendina "Register type" di EBO (EBO_TYPES). "swapped" =
  word bassa prima (CDAB della mappa, anche a 64 bit). Gli ordini con i byte scambiati (BADC,
  DCBA) EBO non li ha: quelle voci non si esportano e si dice quali.
- `RegisterNumber` e' l'indirizzo di protocollo 0-based, come l'indirizzo della mappa.
- La versione di EBO e il server li sceglie il tecnico: il formato e' lo stesso anche per altre
  versioni, cambia solo il numero scritto nel file.
"""
import re
from xml.sax.saxutils import quoteattr

from core.decoding import MAP_TYPE_REGS, map_display_label
from core.i18n import tr

DEFAULT_VERSION = "3.2.1.630"

# famiglia -> (tipo del dispositivo, prefisso dei tipi dei punti, campi MPX)
FAMILIES = {
    "tcp": ("modbus.network.TCPDevice", "modbus", False),
    "rtu": ("modbus.network.MasterDevice", "modbus", False),
    "mpx": ("bacnet.mpx.modbus.MasterDevice", "bacnet.mpx.modbus", True),
}

# le voci della tendina "Register type" di EBO, nell'ordine: il valore e' la posizione
EBO_TYPE_NAMES = [
    "Digital coil", "16 bit unsigned", "16 bit signed",
    "32 bit unsigned", "32 bit unsigned swapped", "32 bit signed", "32 bit signed swapped",
    "32 bit real", "32 bit real swapped", "64 bit real", "64 bit real swapped",
    "32 bit unsigned MOD10K", "32 bit unsigned MOD10K swapped", "32 bit signed MOD10K",
    "48 bit unsigned MOD10K", "48 bit unsigned MOD10K swapped",
    "64 bit unsigned MOD10K", "64 bit unsigned MOD10K swapped",
    "64 bit unsigned", "64 bit unsigned swapped", "64 bit signed", "64 bit signed swapped",
]
# tipo della mappa -> (non swapped, swapped)
EBO_TYPES = {
    "UINT16": (1, 1), "BITFIELD": (1, 1), "INT16": (2, 2),
    "UINT32": (3, 4), "INT32": (5, 6), "FLOAT32": (7, 8), "FLOAT64": (9, 10),
    "UINT64": (18, 19), "INT64": (20, 21),
}
EBO_TABLES = {"Holding Registers": 3, "Input Registers": 4}     # FC di lettura
VERSION_RE = re.compile(r"\d+(\.\d+){1,3}")
NEWLINE = "\r\n"


def register_type(kind, order):
    """Tipo della mappa e ordine -> RegisterType di EBO, o None se EBO non ha quell'ordine."""
    plain, swapped = EBO_TYPES[kind]
    if MAP_TYPE_REGS[kind] == 1:
        return plain               # un registro: l'ordine delle word non conta (BITFIELD compreso)
    if order == "ABCD":
        return plain
    if order == "CDAB":
        return swapped
    return None                    # BADC, DCBA: byte scambiati, EBO non li legge


def check_settings(settings):
    """I campi del dispositivo e del file: la prima cosa che non va, o "" se va tutto."""
    family = settings.get("family")
    if family not in FAMILIES:
        return tr("Tipo di dispositivo EBO non valido: {0}").format(family)
    if not str(settings.get("name", "")).strip():
        return tr("Scrivi il nome del dispositivo")
    slave = str(settings.get("slave", "")).strip()
    if not slave.isdigit() or not 1 <= int(slave) <= 247:
        return tr("Slave: scrivi un numero da 1 a 247")
    if family == "tcp":
        if not str(settings.get("ip", "")).strip():
            return tr("Scrivi l'indirizzo IP (o il nome) del dispositivo")
        port = str(settings.get("port", "")).strip()
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            return tr("Porta: scrivi un numero da 1 a 65535")
    if not VERSION_RE.fullmatch(str(settings.get("version", "")).strip()):
        return tr("Versione di EBO: scrivila come nel server, per esempio {0}").format(DEFAULT_VERSION)
    if not str(settings.get("server", "")).strip().startswith("/"):
        return tr("Server: scrivi il percorso del server EBO, per esempio /AS-P-1")
    return ""


def _number(value):
    """Gain e offset come li scrive EBO: 1, 0.1, 2.5 (niente 1.0)."""
    value = float(value)
    return str(int(value)) if value.is_integer() else repr(value)


def _point_name(entry, used):
    """Nome del punto: l'etichetta (senza i nomi dei bit), con l'unita' fra parentesi se non c'e'
    gia'; '/' non e' ammessa (separa le cartelle in EBO); nomi uguali diventano "nome (2)"."""
    label = map_display_label(entry.get("label") or "").strip() or f"@{entry['address']} {entry['type']}"
    unit = (entry.get("unit") or "").strip()
    if unit and f"({unit})" not in label:
        label = f"{label} ({unit})"
    label = label.replace("/", "-")
    name, n = label, 2
    while name.lower() in used:
        name = f"{label} ({n})"
        n += 1
    used.add(name.lower())
    return name


def export(entries, regtype, settings):
    """Mappa di decodifica -> (testo del file EBO, voci non esportate con il motivo, punti scritti).
    `settings`: family (tcp|rtu|mpx), name, slave, ip, port, version, server, outputs (bool:
    le voci holding come uscite scrivibili, FC06 per un registro e FC16 per piu' registri)."""
    error = check_settings(settings)
    if error:
        raise ValueError(error)
    if regtype not in EBO_TABLES:
        raise ValueError(tr("Tabella {0} non ammessa (solo Holding o Input Registers)").format(regtype))
    device_type, prefix, mpx = FAMILIES[settings["family"]]
    read_fc = EBO_TABLES[regtype]
    outputs = bool(settings.get("outputs")) and regtype == "Holding Registers"
    version = settings["version"].strip()
    q = quoteattr
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<ObjectSet ExportMode="Standard" Note="TypesFirst" Version={q(version)}>',
             "  <MetaInformation>",
             '    <ExportMode Value="Standard"/>',
             f"    <RuntimeVersion Value={q(version)}/>",
             f"    <SourceVersion Value={q(version)}/>",
             f"    <ServerFullPath Value={q(settings['server'].strip())}/>",
             "  </MetaInformation>",
             "<ExportedObjects>"]
    description = str(settings.get("description", "")).strip()
    lines.append(f"  <OI{' DESCR=' + q(description) if description else ''} "
                 f"NAME={q(settings['name'].strip())} TYPE={q(device_type)}>")
    device = [("DeviceAddress", int(settings["slave"]))]
    if settings["family"] == "tcp":
        device += [("IPAddress", settings["ip"].strip()), ("IPPort", int(settings["port"]))]
    points, skipped, used = [], [], set()
    for entry in entries:
        kind = entry["type"]
        rtype = register_type(kind, entry.get("order", "ABCD"))
        label = map_display_label(entry.get("label") or "") or f"@{entry['address']} {kind}"
        if rtype is None:
            skipped.append((label, tr("ordine {0}: EBO legge solo ABCD o CDAB (swapped)").format(entry.get("order"))))
            continue
        points.append((entry, rtype))
    if points:
        # EBO controlla che il dispositivo risponda leggendo un registro: il primo esportato
        device.append(("PollRegister", int(points[0][0]["address"])))
        if read_fc != 3 or mpx:
            device.append(("PollCode", read_fc))
    for key, value in device:
        lines.append(f'    <PI Name="{key}" Value={q(str(value))}/>')
    for entry, rtype in points:
        kind = entry["type"]
        point_type = f"{prefix}.point.{'AnalogOutput' if outputs else 'AnalogInput'}"
        lines.append(f"    <OI NAME={q(_point_name(entry, used))} TYPE={q(point_type)}>")
        props = []
        if mpx:
            props.append(("BitMask", 0))
        props += [("Gain", _number(entry.get("scale", 1.0))), ("Offset", _number(entry.get("offset", 0.0))),
                  ("ReadFunctionCode", read_fc), ("RegisterNumber", int(entry["address"])),
                  ("RegisterType", rtype)]
        if outputs:
            props.append(("WriteFunctionCode", 6 if MAP_TYPE_REGS[kind] == 1 else 16))
        for key, value in props:
            lines.append(f'      <PI Name="{key}" Value={q(str(value))}/>')
        lines.append("    </OI>")
    lines += ["  </OI>", "</ExportedObjects>", "", "</ObjectSet>", ""]
    return NEWLINE.join(lines), skipped, len(points)

