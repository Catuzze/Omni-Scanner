"""BACnet 7.0: tutte le proprieta' di un punto, anche su un impianto vero.

Sulla Demo gli oggetti sono quelli di BACpypes3 e le proprieta' si leggono
tutte. In campo ci sono: proprieta' proprietarie del costruttore (numeri da
512 in su) e oggetti di tipo proprietario, che BACpypes3 non sa decodificare;
proprieta' che il dispositivo rifiuta (accesso negato); dispositivi senza
ReadPropertyMultiple; valori di un tipo diverso da quello dello standard.
Qui le risposte di quel dispositivo si costruiscono a mano (intercept) e si
controlla che l'app mostri tutto, con i valori grezzi decodificati e gli
errori con il motivo, invece di un trattino o di niente.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bacpypes3.apdu import ReadPropertyACK, ReadPropertyMultipleACK, ReadPropertyMultipleRequest, ReadPropertyRequest  # noqa: E402
from bacpypes3.basetypes import (  # noqa: E402
    ErrorType, PropertyIdentifier, ReadAccessResult, ReadAccessResultElement, ReadAccessResultElementChoice, StatusFlags,
)
from bacpypes3.constructeddata import Any, ArrayOf  # noqa: E402
from bacpypes3.primitivedata import (  # noqa: E402
    CharacterString, ClosingTag, ContextTag, Null, ObjectIdentifier, OpeningTag, Real, TagList, Unsigned,
)

from core import bacnet as bn  # noqa: E402
from core.bacnet_sim import SimulatedDevices  # noqa: E402

NETWORK = "test-proprieta"


def encoded(*values):
    """Any con i valori codificati uno dopo l'altro (tag di applicazione)."""
    tags = []
    for value in values:
        tags += value.encode().tagList
    return Any(TagList(tags))


def rpm_ack(oid, results):
    """ReadPropertyMultipleACK per un oggetto: results = [(proprieta', Any o ErrorType)]."""
    elements = []
    for prop, value in results:
        choice = (ReadAccessResultElementChoice(propertyAccessError=value) if isinstance(value, ErrorType)
                  else ReadAccessResultElementChoice(propertyValue=value))
        elements.append(ReadAccessResultElement(propertyIdentifier=PropertyIdentifier(prop), readResult=choice))
    return ReadPropertyMultipleACK(listOfReadAccessResults=[
        ReadAccessResult(objectIdentifier=ObjectIdentifier(oid), listOfResults=elements)])


def rp_ack(oid, prop, value):
    return ReadPropertyACK(objectIdentifier=ObjectIdentifier(oid), propertyIdentifier=PropertyIdentifier(prop),
                           propertyValue=value)


@pytest.fixture
def net():
    loop = bn.LoopThread("test-proprieta")
    sim = SimulatedDevices(loop)
    sim.start_virtual(NETWORK)
    engine = bn.BacnetEngine()
    engine.start_virtual(NETWORK, loop_thread=loop, timeout_s=0.5)
    engine.who_is(wait_s=0.5)
    yield engine
    engine.stop()
    sim.stop()
    loop.stop()


def intercept(engine, answer):
    """Le richieste per cui answer(apdu) da' una risposta non vanno al dispositivo."""
    app = engine.app
    original = app.request

    async def request(apdu):
        reply = answer(apdu)
        if reply is not None:
            return reply
        return await original(apdu)

    app.request = request


def rpm_objects(apdu):
    """(oggetto, [proprieta']) di ogni specifica di una ReadPropertyMultiple."""
    return [(bn.object_text(spec.objectIdentifier), [str(ref.propertyIdentifier) for ref in spec.listOfPropertyReferences])
            for spec in apdu.listOfReadAccessSpecs]


# ------------------------------------------------------------------ senza rete
def test_valori_grezzi_ed_errori():
    raw = bn.RawValue.from_any(encoded(Real(3.5)))
    assert raw.single == 3.5 and bn.format_value(raw) == "3.5" and bn.format_full(raw) == "3.5"
    mixed = bn.RawValue.from_any(Any(TagList(
        Real(1.5).encode().tagList + CharacterString("v2").encode().tagList
        + [OpeningTag(0)] + Unsigned(7).encode().tagList + [ClosingTag(0)] + [ContextTag(3, b"\x01\x02")])))
    assert mixed.single is None
    assert bn.format_value(mixed) == "[1.5, v2, [0] {7}, [3] 01 02]"
    assert bn.format_full(mixed).splitlines() == ["[1] 1.5", "[2] v2", "[3] [0] {7}", "[4] [3] 01 02"]
    assert bn.property_label("512") == "proprietaria 512" and bn.property_label("300") == "proprietà 300"
    assert bn.property_label("present-value") == "present-value"
    error = bn.PropertyError("risposta troppo lunga per il dispositivo", "segmentation-not-supported")
    assert isinstance(error, ErrorType) and bn.format_value(error) == "errore: risposta troppo lunga per il dispositivo"
    denied = ErrorType(errorClass="property", errorCode="read-access-denied")
    assert bn.format_value(denied).startswith("errore: ")
    # gli elenchi: 40 elementi nella tabella, tutti nel valore intero
    many = ArrayOf(ObjectIdentifier)([ObjectIdentifier(("analog-input", n)) for n in range(1, 101)])
    assert bn.format_value(many, limit=40).endswith(", … (100)]")
    lines = bn.format_full(many).splitlines()
    assert len(lines) == 100 and lines[0] == "[1] analog-input,1" and lines[-1] == "[100] analog-input,100"
    assert "…" not in bn.format_value(many, limit=None)


# ------------------------------------------------------------------ con la rete virtuale
def test_proprieta_proprietarie_e_rifiutate(net):
    oid = "analog-value,1"

    def answer(apdu):
        if isinstance(apdu, ReadPropertyMultipleRequest) and rpm_objects(apdu) == [(oid, ["all"])]:
            return rpm_ack(oid, [
                ("object-identifier", encoded(ObjectIdentifier(oid))),
                ("object-name", encoded(CharacterString("Setpoint comfort"))),
                ("present-value", encoded(Real(23.0))),
                ("units", ErrorType(errorClass="property", errorCode="read-access-denied")),
                (512, encoded(Real(3.5))),
                (513, encoded(CharacterString("fw 2.1"))),
            ])
        if isinstance(apdu, ReadPropertyRequest) and bn.object_text(apdu.objectIdentifier) == oid:
            prop = str(apdu.propertyIdentifier)
            if prop == "property-list":
                listed = ArrayOf(PropertyIdentifier)([PropertyIdentifier(p) for p in
                                                      ("present-value", "units", 512, 513, 514)])
                return rp_ack(oid, prop, Any(listed.encode()))
            if prop == "514":                          # nella property-list, ma "all" l'ha lasciata fuori
                return rp_ack(oid, 514, encoded(Unsigned(42)))
        return None

    intercept(net, answer)
    values = net.read_all(1001, oid)
    shown = dict(values)
    assert isinstance(shown["512"], bn.RawValue) and bn.format_value(shown["512"]) == "3.5"
    assert bn.format_value(shown["513"]) == "fw 2.1" and bn.format_value(shown["514"]) == "42"
    assert bn.format_value(shown["units"]).startswith("errore: ")          # rifiutata, ma si vede
    assert "property-list" in shown and bn.format_value(shown["present-value"]) == "23"
    assert [name for name, _ in values][-3:] == ["512", "513", "514"]      # le proprietarie in fondo


def test_oggetto_di_tipo_proprietario(net):
    special = ObjectIdentifier((130, 1))

    def answer(apdu):
        if isinstance(apdu, ReadPropertyMultipleRequest) and rpm_objects(apdu)[0][0] == "130,1":
            return rpm_ack((130, 1), [("object-name", encoded(CharacterString("Contatore speciale"))),
                                      ("description", encoded(CharacterString("modulo del costruttore")))])
        return None

    intercept(net, answer)
    out = net.read_multiple(1001, [(special, ["object-name", "description"])])
    assert bn.format_value(out[("130,1", "object-name")]) == "Contatore speciale"
    rows = net.objects_summary(1001, [special])
    assert bn.format_value(rows[0]["values"]["object-name"]) == "Contatore speciale"


def test_tipo_sbagliato_non_fa_perdere_la_risposta(net):
    oid = "analog-input,1"

    def answer(apdu):
        if isinstance(apdu, ReadPropertyMultipleRequest) and rpm_objects(apdu) == [(oid, ["present-value", "status-flags"])]:
            return rpm_ack(oid, [("present-value", encoded(CharacterString("n/d"))),        # un testo al posto del numero
                                 ("status-flags", Any(StatusFlags([0, 0, 0, 0]).encode()))])
        return None

    intercept(net, answer)
    out = net.read_multiple(1001, [(oid, ["present-value", "status-flags"])])
    assert bn.format_value(out[(oid, "present-value")]) == "n/d"
    assert bn.format_value(out[(oid, "status-flags")]) == "—"             # l'altra proprieta' c'e', decodificata


def test_senza_rpm_con_la_property_list(net):
    oid = "analog-value,1"
    net._no_rpm.add(1001)                             # come un dispositivo senza ReadPropertyMultiple

    def answer(apdu):
        if isinstance(apdu, ReadPropertyRequest) and bn.object_text(apdu.objectIdentifier) == oid:
            prop = str(apdu.propertyIdentifier)
            if prop == "property-list":
                listed = ArrayOf(PropertyIdentifier)([PropertyIdentifier(p) for p in
                                                      ("present-value", "status-flags", "priority-array", 600)])
                return rp_ack(oid, prop, Any(listed.encode()))
            if prop == "600":
                return rp_ack(oid, 600, encoded(CharacterString("modo speciale")))
        return None

    intercept(net, answer)
    shown = dict(net.read_all(1001, oid))
    assert set(shown) == {"object-identifier", "object-name", "object-type", "present-value", "status-flags",
                          "priority-array", "600", "property-list"}
    assert bn.format_value(shown["600"]) == "modo speciale" and bn.format_value(shown["object-name"]) == "Setpoint comfort"


def test_senza_rpm_e_senza_property_list(net):
    net._no_rpm.add(1001)
    net._no_property_list.add(1001)                  # revisione vecchia: l'elenco dello standard
    shown = dict(net.read_all(1001, "analog-value,1"))
    assert {"present-value", "priority-array", "relinquish-default", "units"} <= set(shown)
    # le facoltative che l'oggetto non ha non compaiono come errori
    assert not [k for k, v in shown.items() if isinstance(v, ErrorType)]


# ------------------------------------------------------------------ la tabella dell'app
@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_proprieta")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


def test_proprietaria_con_identificatori_di_oggetto():
    """7.22, dal log dell'utente (7.21, automation server con oggetti proprietari): una proprieta'
    proprietaria con un identificatore di oggetto dentro dava "errore interno UI: IndexError:
    tuple index out of range" a ogni apertura dell'oggetto, e la tabella delle proprieta' non si
    riempiva. L'identificatore e' una tupla di due elementi e veniva preso per un pezzo grezzo
    ("ctx", numero, byte) di tre."""
    oid = ObjectIdentifier("analog-input,3")
    single = bn.RawValue.from_any(encoded(oid))
    assert single.single == oid
    assert bn.format_value(single) == bn.object_text(oid) == bn.format_full(single)
    mixed = bn.RawValue.from_any(Any(TagList(
        ObjectIdentifier("analog-value,7").encode().tagList + Real(2.5).encode().tagList
        + [OpeningTag(1)] + ObjectIdentifier("device,12").encode().tagList + [ClosingTag(1)])))
    assert mixed.single is None
    text = bn.format_value(mixed)
    assert text.startswith("[" + bn.object_text(ObjectIdentifier("analog-value,7")) + ", 2.5, [1] {")
    assert bn.object_text(ObjectIdentifier("device,12")) in text
    assert len(bn.format_full(mixed).splitlines()) == 3


def test_righe_della_tabella_delle_proprieta(app):
    from frontend.bacnet_backend import BacnetBackend
    b = BacnetBackend()
    try:
        many = ArrayOf(ObjectIdentifier)([ObjectIdentifier(("analog-input", n)) for n in range(1, 61)])
        values = [("object-name", CharacterString("Regolatore")), ("object-list", many),
                  ("units", ErrorType(errorClass="property", errorCode="read-access-denied")),
                  ("512", bn.RawValue.from_any(encoded(Real(3.5)))),
                  ("513", bn.RawValue.from_any(encoded(ObjectIdentifier("analog-input,3"))))]
        b._properties_generation = 7
        b._object_opened(7, 1001, "device,1001", values, "")
        rows = {r["prop"]: r for r in b.properties.items}
        assert rows["512"]["name"] == "proprietaria 512" and rows["512"]["kind"] == "proprietary"
        assert rows["512"]["value"] == "3.5"
        assert rows["513"]["value"] == bn.object_text(ObjectIdentifier("analog-input,3"))   # 7.22: era IndexError
        assert rows["units"]["kind"] == "error" and rows["units"]["value"].startswith("errore: ")
        assert rows["object-list"]["value"].endswith("… (60)]") and len(rows["object-list"]["full"].splitlines()) == 60
        assert rows["object-name"]["kind"] == "" and rows["object-name"]["full"] == "Regolatore"
    finally:
        b.shutdown()


def test_dispositivo_o_oggetto_che_non_ce_un_errore_solo(net):
    # prima si riempiva la tabella con la stessa riga d'errore per ogni proprieta' dello standard
    with pytest.raises(bn.BacnetError) as missing_device:
        net.read_all(4242, "analog-value,1")
    assert "sconosciuto" in missing_device.value.message
    with pytest.raises(bn.BacnetError) as missing_object:
        net.read_all(1001, "analog-value,77")
    assert missing_object.value.reason == "unknown-object"


def test_dispositivo_che_non_risponde_senza_nome_nel_log(app):
    """7.22, dal log dell'utente: «(non risponde: il dispositivo non ha risposto)» (device,62).
    Il testo della colonna Nome non e' il nome del dispositivo: nel log resta device,62, e non
    conta come nome uguale fra dispositivi."""
    from frontend.bacnet_backend import BacnetBackend
    b = BacnetBackend()
    try:
        b._devices.replace([{"instance": n, "name": "", "vendor": "", "state": ""} for n in (62, 63, 77)])
        generation = b._discovery_generation
        for n in (62, 63):
            b._device_details(generation, n, None, "il dispositivo non ha risposto")
        b._device_details(generation, 77, {"object-name": "AS01"}, "")
        assert b._devices.items[0]["name"].startswith("(non risponde")      # la colonna lo dice ancora
        assert b._who(62) == "device,62" and b._who(77) == "«AS01» (device,77)"
        assert b._name_owner(63, b._devices.items[0]["name"]) is None
    finally:
        b.shutdown()


def raw_priority_array(level=None, value=None):
    """Un priority-array come arriva grezzo: 16 valori con il loro tag, Null = libero."""
    return bn.RawValue.from_any(encoded(*[value if n == level else Null(()) for n in range(1, 17)]))


def test_priority_array_grezzo():
    """7.22, segnalazione dell'utente: ad alcune variabili non usciva il priority array. Quando
    arriva grezzo (oggetti di tipo proprietario) prima non si leggeva; ora si'."""
    assert bn.priority_slots(raw_priority_array()) == [""] * 16
    slots = bn.priority_slots(raw_priority_array(15, Real(21.0)))
    assert slots[14] == "21" and slots.count("") == 15
    assert bn.priority_slots(bn.RawValue.from_any(encoded(Real(1.0), Null(())))) is None   # non sono 16
    assert bn.priority_slots(None) is None
    assert bn.priority_slots(ErrorType(errorClass="property", errorCode="unknown-property")) is None


def test_scheda_dell_oggetto_con_priorita_grezze_e_proprieta_proprietarie(app):
    """Il caso del log: un oggetto con una proprieta' proprietaria che contiene un riferimento a
    un oggetto e il priority-array. Prima l'IndexError fermava tutto: niente tabella, niente
    array delle priorita' nella scheda."""
    from frontend.bacnet_backend import BacnetBackend
    b = BacnetBackend()
    try:
        values = [("object-name", CharacterString("B08'Ahu203'Rm01'TCtl'CtrPrim.SpHiR")),
                  ("present-value", Real(21.0)), ("relinquish-default", Real(20.0)),
                  ("priority-array", raw_priority_array(15, Real(21.0))),
                  ("1024", bn.RawValue.from_any(encoded(ObjectIdentifier("analog-value,160"))))]
        changed = []
        b.propertiesChanged.connect(lambda: changed.append(1))
        b._properties_generation = 3
        b._object_opened(3, 2098185, "analog-value,161", values, "")
        assert changed
        detail = b.objectDetail
        assert detail["priorities"][14] == "21" and detail["active"] == 15 and detail["relinquish"] == "20"
        assert {r["prop"] for r in b.properties.items} >= {"priority-array", "1024"}
    finally:
        b.shutdown()


def test_unita_delle_uta_abbreviate():
    """7.22: nell'albero "kilojoules-per-kilogram" occupava mezza riga (schermata dell'utente)."""
    from bacpypes3.basetypes import EngineeringUnits
    assert bn.format_units(EngineeringUnits("kilojoules-per-kilogram")) == "kJ/kg"
    assert bn.format_units(EngineeringUnits("kilojoules-per-kilogram-dry-air")) == "kJ/kg"
    assert bn.format_units(EngineeringUnits("grams-of-water-per-kilogram-dry-air")) == "g/kg"
    assert bn.format_units(EngineeringUnits("degrees-celsius")) == "°C"
    assert bn.format_units(EngineeringUnits("btus-per-pound")) == "btus-per-pound"     # le altre col nome BACnet

