"""BACnet 7.0-beta2: gli altri servizi usati in campo.

Il motore (core/bacnet.py) contro i dispositivi simulati della Demo, che ora
hanno registri, orari, calendari, allarmi, file e viste, un router con due
fan coil sulla rete 2001; poi le stesse funzioni dall'interfaccia
(frontend/bacnet_backend.py). Le conversioni di date, ore e valori
(core/bacnet_data.py) e le tabelle del BBMD (core/bacnet_bvll.py) hanno i
loro test senza rete; il BBMD dalla pagina Strumenti e' in test_bacnet_bbmd.py.
"""
import os
import time
from datetime import datetime

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bacpypes3.basetypes import StatusFlags  # noqa: E402
from bacpypes3.primitivedata import ObjectIdentifier, Real  # noqa: E402

from core import bacnet as bn  # noqa: E402
from core import bacnet_bvll as bvll  # noqa: E402
from core import bacnet_data as bd  # noqa: E402
from core.bacnet_sim import DEMO_ALL, DEMO_LOG_S, SimApplication, SimulatedDevices  # noqa: E402
from core.edizione import DEMO_BRAND  # noqa: E402

NETWORK = "test-servizi"


@pytest.fixture
def net():
    loop = bn.LoopThread("test-servizi")
    sim = SimulatedDevices(loop)
    sim.start_virtual(NETWORK)
    engine = bn.BacnetEngine()
    engine.start_virtual(NETWORK, loop_thread=loop, timeout_s=0.5)
    engine.who_is(wait_s=0.5)
    yield engine, sim, loop
    engine.stop()
    sim.stop()
    loop.stop()


def sim_object(sim, loop, instance, oid):
    """L'oggetto BACpypes3 di un dispositivo simulato (per cambiarlo a mano nei test)."""
    async def find():
        for app, _ in sim.apps:
            if int(app.device_object.objectIdentifier[1]) == instance:
                return app.get_object_id(ObjectIdentifier(oid))
    return loop.call(find(), 5)


def in_loop(loop, fn):
    async def run():
        return fn()
    return loop.call(run(), 5)


# ------------------------------------------------------------------ date, ore, valori (senza rete)
def test_date_e_ore():
    date = bd.parse_date("25/12/2026")
    assert tuple(date) == (126, 12, 25, 5) and bd.date_text(date) == "ven 25/12/2026"
    assert bd.date_text(bd.parse_date("25/12/*")) == "25/12/*"
    assert tuple(bd.parse_date("2026-08-10")) == (126, 8, 10, 1)
    assert bd.parse_date(bd.date_text(date)) == date                 # il testo mostrato si rilegge
    for bad in ("32/01/2026", "31/02/2026", "ieri", "1/13/2026"):
        with pytest.raises(ValueError):
            bd.parse_date(bad)
    assert bd.time_text(bd.parse_time("8.30")) == "08:30"
    assert bd.time_text(bd.parse_time("23:59:59.99")) == "23:59:59.99"
    with pytest.raises(ValueError):
        bd.parse_time("25:00")
    assert bd.weeknday_text(bd.parse_weeknday("12", "*", "lunedì")) == "dicembre · ogni settimana · lunedì"
    stamp = bd.make_datetime(datetime(2026, 9, 25, 8, 30).timestamp())
    assert bd.datetime_text(stamp) == "25/09/2026 08:30:00"


def test_calendari_e_orari_senza_rete():
    holiday = bd.make_calendar_entry({"kind": "date", "date": "25/12/*"})
    summer = bd.make_calendar_entry({"kind": "range", "date": "10/08/2026", "end": "21/08/2026"})
    sundays = bd.make_calendar_entry({"kind": "weeknday", "month": "*", "week": "*", "day": "7"})
    assert bd.date_matches(holiday, datetime(2031, 12, 25)) and not bd.date_matches(holiday, datetime(2031, 12, 24))
    assert bd.date_matches(summer, datetime(2026, 8, 15)) and not bd.date_matches(summer, datetime(2026, 8, 22))
    assert bd.date_matches(sundays, datetime(2026, 9, 27)) and not bd.date_matches(sundays, datetime(2026, 9, 28))
    assert bd.calendar_entry(summer)["text"] == "dal lun 10/08/2026 al ven 21/08/2026"
    week = bd.make_weekly([[{"time": "08:00", "value": "21"}, {"time": "18:00", "value": "18"}]] * 5 + [[], []], "real")
    assert bd.weekly_rows(week)[0] == [{"time": "08:00", "value": "21"}, {"time": "18:00", "value": "18"}]
    special = bd.make_special_event({"kind": "calendar", "calendar": 1, "priority": 3,
                                     "values": [{"time": "00:00", "value": "16"}]}, "real")
    calendars = {1: [holiday]}
    value = lambda when: bd.atomic_text(bd.schedule_value_now(week, [special], Real(15.0), calendars, when))  # noqa: E731
    assert value(datetime(2026, 12, 25, 10)) == "16"                  # festivo: vince l'eccezione
    assert value(datetime(2026, 9, 25, 10)) == "21"                   # venerdi' in orario
    assert value(datetime(2026, 9, 25, 7)) == "15"                    # prima della prima fascia: il predefinito
    assert value(datetime(2026, 9, 26, 10)) == "15"                   # sabato: niente fasce
    with pytest.raises(ValueError, match="stessa ora"):
        bd.make_time_values([{"time": "8:00", "value": "1"}, {"time": "08:00", "value": "2"}], "unsigned")
    with pytest.raises(ValueError, match="martedì"):
        bd.make_weekly([[], [{"time": "x", "value": "1"}], [], [], [], [], []], "unsigned")
    assert bd.atomic_text(bd.make_atomic("enumerated", "on")) == "active"
    assert list(bd.make_bitstring(StatusFlags, "in-alarm, out-of-service")) == [1, 0, 0, 1]
    record = bd.log_record(bd.make_log_record(1790000000, 21.5))
    assert record["value"] == 21.5 and record["t"] == 1790000000


def test_tabelle_del_bbmd():
    fake = bvll.FakeBbmd(bdt=[("192.168.1.1", 47808, "255.255.255.255")], fdt=[("10.0.0.9", 47808, 300, 120)])
    try:
        assert bvll.read_bdt(fake.address, 1) == [{"address": "192.168.1.1:47808", "mask": "255.255.255.255"}]
        assert bvll.read_fdt(fake.address, 1) == [{"address": "10.0.0.9:47808", "ttl": 300, "remaining": 120}]
        bvll.write_bdt(fake.address, [{"address": "192.168.1.1"}, {"address": "172.16.0.1:47809", "mask": ""}])
        assert [r["address"] for r in bvll.read_bdt(fake.address, 1)] == ["192.168.1.1:47808", "172.16.0.1:47809"]
        bvll.delete_fdt_entry(fake.address, "10.0.0.9:47808")
        assert bvll.read_fdt(fake.address, 1) == []
        fake.read_only = True
        with pytest.raises(bvll.BvllError, match="non accetta la BDT dalla rete"):
            bvll.write_bdt(fake.address, [])
    finally:
        fake.close()
    with pytest.raises(bvll.BvllError, match="non valido"):
        bvll.read_bdt("abc")


# ------------------------------------------------------------------ rete, router, Who-Has
def test_router_e_dispositivi_dietro(net):
    engine, _, _ = net
    assert engine.routers() == [{"address": "50", "networks": [2001]}]
    assert engine.device_details(5001)["model-name"] == "FC-10 (MS/TP)"       # letto attraverso il router
    assert 20 < float(engine.read(5002, "AI 1", "present-value")) < 25


def test_who_has(net):
    engine, _, _ = net
    rows = engine.who_has(name="CO2", wait_s=0.5)
    assert [(r["device"], r["short"]) for r in rows] == [(1001, "AI 3"), (1002, "AI 3")]
    rows = engine.who_has(oid="TLM 1", wait_s=0.5)
    assert [(r["device"], r["name"]) for r in rows] == [(3001, "Registro rete")]
    assert engine.who_has(name="Non esiste", wait_s=0.5) == []
    with pytest.raises(bn.BacnetError, match="nome dell'oggetto"):
        engine.who_has()


# ------------------------------------------------------------------ registri
def test_registro_con_read_range(net):
    engine, _, _ = net
    info = engine.trend_info(1001, "trend-log,1")
    assert info["intervalText"] == f"{DEMO_LOG_S} s" and info["logging"] == "periodica" and not info["multiple"]
    assert info["series"] == [{"label": "AI 1 present-value", "units": "°C", "name": "Temperatura ambiente",
                               "discrete": False}]      # 7.13.2: un analogico non va a gradini
    data = engine.trend_records(1001, "trend-log,1", limit=250)
    records = data["records"]
    assert data["method"] == "ReadRange" and len(records) == 250          # tre blocchi da 100, 100 e 50
    assert all(18 < r["value"] < 25 for r in records)
    times = [r["t"] for r in records]
    assert times == sorted(times) and times[-1] - times[0] == pytest.approx(249 * DEMO_LOG_S, abs=2)
    assert abs(times[-1] - time.time()) < 3 * DEMO_LOG_S                   # gli ultimi, non i primi


def test_registro_multiplo(net):
    engine, _, _ = net
    info = engine.trend_info(3001, "trend-log-multiple,1")
    assert info["multiple"] and [s["units"] for s in info["series"]] == ["V", "A", "Hz"]
    last = engine.trend_records(3001, "trend-log-multiple,1", limit=20)["records"][-1]
    assert len(last["values"]) == 3 and 225 < last["values"][0] < 235 and 49 < last["values"][2] < 51


class NoReadRange(SimApplication):
    do_ReadRangeRequest = None


def test_registro_senza_read_range(net):
    """Un dispositivo senza ReadRange: si legge log-buffer intero con ReadProperty."""
    engine, _, loop = net
    from core.bacnet_sim import build_device, build_objects

    async def build():
        objects = build_objects("Contatore energia")
        return NoReadRange.from_object_list([build_device(6001, "Senza ReadRange", "Contatore energia"),
                                             bn.virtual_port(NETWORK, 60)] + [o for o, _ in objects]), objects

    app, objects = loop.call(build(), 10)
    try:
        trend = next(o for o, _ in objects if str(o.objectIdentifier[0]) == "trend-log")
        in_loop(loop, lambda: setattr(trend, "logBuffer", [bd.make_log_record(1790000000 + i, i) for i in range(30)])
                or setattr(trend, "recordCount", 30))
        engine.who_is(6001, 6001, wait_s=0.5)
        data = engine.trend_records(6001, "trend-log,1", limit=10)
        assert data["method"] == "ReadProperty" and [r["value"] for r in data["records"]] == list(range(20, 30))
    finally:
        in_loop(loop, app.close)


# ------------------------------------------------------------------ orari e calendari
def test_orario_leggi_e_scrivi(net):
    engine, sim, loop = net
    schedule = engine.schedule_read(1001, "schedule,1")
    assert schedule["kind"] == "unsigned" and schedule["default"] == "2"
    assert schedule["weekly"][0] == [{"time": "07:30", "value": "1"}, {"time": "19:00", "value": "2"}]
    assert schedule["weekly"][6] == [] and schedule["references"] == ["MSV 2 present-value"]
    assert schedule["exceptions"][0]["kind"] == "calendar" and schedule["exceptions"][0]["priority"] == 5
    # tutta la giornata "occupato": il simulatore applica l'orario all'oggetto collegato
    engine.schedule_write_weekly(1001, "schedule,1", [[{"time": "00:00", "value": "1"}]] * 7, "unsigned")
    engine.schedule_write_exceptions(1001, "schedule,1", [], "unsigned")
    assert engine.schedule_read(1001, "schedule,1")["weekly"][3] == [{"time": "00:00", "value": "1"}]
    time.sleep(1.5)
    assert engine.schedule_read(1001, "schedule,1")["present"] == "1"
    assert int(engine.read(1001, "MSV 2", "present-value")) == 1
    engine.schedule_write_exceptions(1001, "schedule,1", [
        {"kind": "range", "date": "01/01/2020", "end": "31/12/2099", "priority": 3, "values": [{"time": "00:00", "value": "3"}]}],
        "unsigned")
    time.sleep(1.5)
    assert int(engine.read(1001, "MSV 2", "present-value")) == 3                  # l'eccezione vince
    engine.schedule_write_default(1001, "schedule,1", "2", "unsigned")
    with pytest.raises(bn.BacnetError, match="non va bene"):
        engine.schedule_write_weekly(1001, "schedule,1", [[{"time": "08:00", "value": "abc"}]] * 7, "unsigned")


def _non_si_legge(monkeypatch, engine, prop, reason, a_pezzi=False):
    """Il dispositivo rifiuta prop, da sola e insieme alle altre; a_pezzi: un elemento alla volta la da'."""
    read, read_multiple = engine.read, engine.read_multiple

    def one(instance, oid, name, index=None):
        if name == prop and not (a_pezzi and index is not None):
            raise bn.BacnetError("error", "rifiutata", reason)
        return read(instance, oid, name, index)

    def many(instance, requests):
        return {key: bn.PropertyError("rifiutata", reason) if key[1] == prop else value
                for key, value in read_multiple(instance, requests).items()}

    monkeypatch.setattr(engine, "read", one)
    monkeypatch.setattr(engine, "read_multiple", many)


@pytest.mark.parametrize("prop", ["weekly-schedule", "exception-schedule", "date-list"])
def test_un_orario_non_letto_e_un_errore_non_un_orario_vuoto(net, monkeypatch, prop):
    """Mostrato vuoto, un Salva cancellava gli orari veri del dispositivo."""
    engine, _, _ = net
    leggi = (lambda: engine.calendar_read(1001, "calendar,1")) if prop == "date-list" else (
        lambda: engine.schedule_read(1001, "schedule,1"))
    with monkeypatch.context() as m:
        _non_si_legge(m, engine, prop, "read-access-denied")
        with pytest.raises(bn.BacnetError, match="rifiutata"):
            leggi()
    with monkeypatch.context() as m:                     # il dispositivo non ha la proprieta': davvero vuoto
        _non_si_legge(m, engine, prop, "unknown-property")
        assert leggi()["entries" if prop == "date-list" else {"weekly-schedule": "weekly"}.get(prop, "exceptions")] in (
            [], [[]] * 7)


def test_un_orario_troppo_grande_si_legge_a_pezzi(net, monkeypatch):
    engine, _, _ = net
    intero = engine.schedule_read(1001, "schedule,1")
    for prop in ("weekly-schedule", "exception-schedule"):
        with monkeypatch.context() as m:
            _non_si_legge(m, engine, prop, "segmentation-not-supported", a_pezzi=True)
            assert engine.schedule_read(1001, "schedule,1") == intero


def test_calendario_leggi_e_scrivi(net):
    engine, _, _ = net
    calendar = engine.calendar_read(1001, "calendar,1")
    assert "25/12/*" in [e["text"] for e in calendar["entries"]] and calendar["present"] in (True, False)
    today = datetime.now()
    engine.calendar_write(1001, "calendar,1", [{"kind": "date", "date": today.strftime("%d/%m/%Y")}])
    assert [e["kind"] for e in engine.calendar_read(1001, "calendar,1")["entries"]] == ["date"]
    time.sleep(1.5)
    assert engine.calendar_read(1001, "calendar,1")["present"] is True           # oggi e' nel calendario
    # e l'orario che lo usa passa a "festivo" (3)
    time.sleep(0.5)
    assert int(engine.read(1001, "MSV 2", "present-value")) == 3
    with pytest.raises(bn.BacnetError, match="data"):
        engine.calendar_write(1001, "calendar,1", [{"kind": "date", "date": "31/02/2026"}])


# ------------------------------------------------------------------ allarmi
def test_allarmi_riconoscimento_e_notifiche(net):
    engine, sim, loop = net
    events = []
    engine.event_callback = events.append
    assert engine.alarm_subscribe(2001, [1]) == 1
    assert engine.alarm_subscribe(2001, [1]) == 0                    # gia' iscritto: niente doppioni
    assert engine.alarm_subscriptions(2001, [1]) == {1: True}
    # la pressione scende sotto il limite: allarme, notifica, da riconoscere
    pressure = sim_object(sim, loop, 2001, "analog-input,4")
    in_loop(loop, lambda: setattr(pressure, "outOfService", True))
    in_loop(loop, lambda: setattr(pressure, "presentValue", 1.2))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(e["object"] == "analog-input,4" for e in events):
        time.sleep(0.1)
    note = next(e for e in events if e["object"] == "analog-input,4")
    assert note["toState"] == "low-limit" and note["device"] == 2001 and "limite 1.74" in note["values"]
    time.sleep(1.2)                                                  # il simulatore toglie il "riconosciuto"
    rows = {r["object"]: r for r in engine.events(2001)["rows"]}
    row = rows["analog-input,4"]
    assert row["state"] == "low-limit" and row["acked"] == [False, True, True] and row["name"] == "Pressione impianto"
    engine.acknowledge(2001, "analog-input,4")
    assert engine.events(2001)["rows"] and {r["object"]: r for r in engine.events(2001)["rows"]}[
        "analog-input,4"]["acked"][0] is True
    # rientro: nuova notifica, e con ackRequired anche il rientro va riconosciuto (classe 1 della centrale)
    in_loop(loop, lambda: setattr(pressure, "presentValue", 1.8))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(e["toState"] == "normal" for e in events):
        time.sleep(0.1)
    assert any(e["object"] == "analog-input,4" and e["toState"] == "normal" for e in events)
    # allarme e rientro tutti e due in sospeso: un riconoscimento solo li chiude
    in_loop(loop, lambda: setattr(pressure, "ackedTransitions", [0, 1, 0]))
    engine.acknowledge(2001, "analog-input,4")
    assert [int(b) for b in pressure.ackedTransitions] == [1, 1, 1]
    # il dispositivo rifiuta la prima: l'altra si riconosce lo stesso, e l'errore arriva
    in_loop(loop, lambda: setattr(pressure, "ackedTransitions", [0, 1, 0]))
    real = engine._ask

    def ask(request, *args, **kwargs):
        if str(getattr(request, "eventStateAcknowledged", "")) == "offnormal":
            raise bn.BacnetError("error", "rifiutato")
        return real(request, *args, **kwargs)
    engine._ask = ask
    try:
        with pytest.raises(bn.BacnetError, match="rifiutato"):
            engine.acknowledge(2001, "analog-input,4")
    finally:
        engine._ask = real
    assert [int(b) for b in pressure.ackedTransitions] == [0, 1, 1]
    assert engine.alarm_subscribe(2001, [1], on=False) == 1
    assert engine.alarm_subscriptions(2001, [1]) == {1: False}


def test_riconoscimento_con_ora_sbagliata(net):
    engine, sim, loop = net
    from bacpypes3.apdu import AcknowledgeAlarmRequest
    from bacpypes3.basetypes import TimeStamp
    request = AcknowledgeAlarmRequest(
        acknowledgingProcessIdentifier=1, eventObjectIdentifier=ObjectIdentifier("analog-input,3"),
        eventStateAcknowledged="high-limit", timeStamp=TimeStamp(dateTime=bd.make_datetime(0)),
        acknowledgmentSource="test", timeOfAcknowledgment=TimeStamp(dateTime=bd.make_datetime()),
        destination=engine.address_of(1001))
    with pytest.raises(bn.BacnetError, match="rileggilo"):
        engine._ask(request)


class NoEventInformation(SimApplication):
    do_GetEventInformationRequest = None


def test_allarmi_con_get_alarm_summary(net):
    engine, _, loop = net
    from core.bacnet_sim import build_device, build_objects

    async def build():
        objects = build_objects("Regolatore ambiente")
        return NoEventInformation.from_object_list([build_device(6002, "Vecchio", "Regolatore ambiente"),
                                                    bn.virtual_port(NETWORK, 61)] + [o for o, _ in objects]), objects

    app, objects = loop.call(build(), 10)
    try:
        co2 = next(o for o, _ in objects if tuple(o.objectIdentifier) == tuple(ObjectIdentifier("analog-input,3")))
        in_loop(loop, lambda: setattr(co2, "presentValue", 950.0))
        time.sleep(0.5)
        engine.who_is(6002, 6002, wait_s=0.5)
        result = engine.events(6002)
        assert result["method"] == "GetAlarmSummary"
        assert [(r["short"], r["state"]) for r in result["rows"]] == [("AI 3", "high-limit")]
    finally:
        in_loop(loop, app.close)


# ------------------------------------------------------------------ comandi al dispositivo
def test_ora_riavvio_e_comunicazione(net):
    engine, sim, _ = net
    text, diff = engine.device_time(2001)
    assert diff == pytest.approx(-420, abs=5)                        # la centrale e' indietro di 7 minuti
    engine.time_sync(2001)
    time.sleep(0.3)
    assert abs(engine.device_time(2001)[1]) < 3
    engine.time_sync(None, utc=True)                                  # broadcast a tutti, in UTC
    time.sleep(0.3)
    assert abs(engine.device_time(1001)[1]) < 3
    with pytest.raises(bn.BacnetError, match="password sbagliata"):
        engine.reinitialize(2001, "warmstart", "sbagliata")
    engine.reinitialize(2001, "warmstart", "bacnet")
    engine.communication_control(1002, "disable", 1)
    with pytest.raises(bn.BacnetError) as exc:
        engine.read(1002, "AI 1", "present-value")
    assert exc.value.category == "timeout"
    engine.communication_control(1002, "enable")
    assert 18 < float(engine.read(1002, "AI 1", "present-value")) < 25
    notes = [text for _, instance, text in sim.events]
    assert any("ora sincronizzata" in n for n in notes) and "riavvio a caldo" in notes
    assert any(n.startswith("comunicazione: disable") for n in notes)


def test_riavvio_a_freddo_libera_le_priorita(net):
    engine, _, _ = net
    engine.write(1001, "AV 1", "present-value", "25", priority=8)
    engine.reinitialize(1001, "coldstart")
    assert bn.format_value(engine.read(1001, "AV 1", "priority-array")) == "tutte libere"


# ------------------------------------------------------------------ scrittura
def test_scrittura_multipla_e_tipi_complessi(net):
    engine, _, loop = net
    lights = [(f"BO {n}", "present-value", "active", 8, None) for n in range(1, 13)]
    assert engine.write_multiple(4001, lights) == "WPM"
    assert {bn.format_value(engine.read(4001, f"BO {n}", "present-value")) for n in range(1, 13)} == {"active"}
    # un elemento di un array, un array intero, un bitstring per nome
    engine.write(1001, "MSV 1", "state-text", "Spento totale", index=1)
    assert bn.format_value(engine.read(1001, "MSV 1", "state-text", 1)) == "Spento totale"
    engine.write(1001, "MSV 1", "state-text", "A; B; C; D")
    assert [bn.format_value(t) for t in engine.read(1001, "MSV 1", "state-text")] == ["A", "B", "C", "D"]
    engine.write(1001, "AI 2", "out-of-service", "sì")
    engine.write(1001, "AI 2", "status-flags", "in-alarm, out-of-service")
    with pytest.raises(bn.BacnetError, match="non va bene"):
        engine.write(1001, "AI 2", "status-flags", "acceso")


class NoWpm(SimApplication):
    do_WritePropertyMultipleRequest = None


def test_scrittura_multipla_senza_wpm(net):
    engine, _, loop = net
    from core.bacnet_sim import build_device, build_objects

    async def build():
        objects = build_objects("Luci di piano")
        return NoWpm.from_object_list([build_device(6003, "Senza WPM", "Luci di piano"),
                                       bn.virtual_port(NETWORK, 62)] + [o for o, _ in objects])

    app = loop.call(build(), 10)
    try:
        engine.who_is(6003, 6003, wait_s=0.5)
        assert engine.write_multiple(6003, [("BO 1", "present-value", "active", 8, None),
                                            ("BO 2", "present-value", "active", 8, None)]) == "WP"
        assert bn.format_value(engine.read(6003, "BO 2", "present-value")) == "active"
        # 7.18.4: una scrittura a meta' che fallisce dice quali oggetti sono gia' stati scritti
        with pytest.raises(bn.BacnetError, match=r"già scritti: binary-output,1"):
            engine.write_multiple(6003, [("BO 1", "present-value", "inactive", 8, None),
                                         ("BO 99", "present-value", "inactive", 8, None)])
        # priorita' fuori da 1-16 rifiutata prima della rete, come in write()
        for wrong in (0, 17):
            with pytest.raises(bn.BacnetError, match="priorità fuori"):
                engine.write_multiple(6003, [("BO 1", "present-value", "active", wrong, None)])
    finally:
        in_loop(loop, app.close)


# ------------------------------------------------------------------ file, oggetti, viste
def test_file_scarica_e_carica(net):
    engine, _, _ = net
    content = engine.file_read(1001, "file,1")
    assert content.startswith(f"; {DEMO_BRAND} Demo RA-200".encode()) and b"[comfort]" in content
    new = ("riga di prova\r\n" * 300).encode()                         # piu' blocchi da 1024 byte
    engine.file_write(1001, "file,1", new)
    assert engine.file_read(1001, "file,1") == new
    assert int(engine.read(1001, "file,1", "file-size")) == len(new)
    with pytest.raises(bn.BacnetError, match="file non accessibile"):
        engine.file_write(2001, "file,1", b"no")                       # sola lettura


def test_crea_ed_elimina_oggetti(net):
    engine, _, _ = net
    key = engine.create_object(1001, "AV", None, "Setpoint da supervisore")
    assert key == "analog-value,3"
    assert bn.format_value(engine.read(1001, key, "object-name")) == "Setpoint da supervisore"
    assert engine.create_object(1001, "binary-value", 7, "") == "binary-value,7"
    assert "binary-value,7" in [bn.object_text(o) for o in engine.object_list(1001)]
    with pytest.raises(bn.BacnetError, match="esiste già"):
        engine.create_object(1001, "binary-value", 7, "")
    with pytest.raises(bn.BacnetError, match="non crea oggetti"):
        engine.create_object(1001, "trend-log", None, "")
    with pytest.raises(bn.BacnetError, match="sconosciuto"):
        engine.create_object(1001, "tostapane", None, "")
    engine.delete_object(1001, "binary-value,7")
    assert "binary-value,7" not in [bn.object_text(o) for o in engine.object_list(1001)]
    with pytest.raises(bn.BacnetError, match="non si può eliminare"):
        engine.delete_object(1001, "analog-input,1")


def test_viste_strutturate(net):
    engine, _, _ = net
    nodes = engine.structured_view(4001, engine.object_list(4001), {"binary-output,1": "Luce zona 1"})
    assert [(n["depth"], n["kind"], n["key"]) for n in nodes[:3]] == [
        (0, "view", "structured-view,1"), (1, "view", "structured-view,2"), (2, "object", "binary-output,1")]
    assert nodes[2]["label"] == "BO 1  Luce zona 1"
    assert sum(1 for n in nodes if n["kind"] == "object") == 48
    assert engine.structured_view(3001, engine.object_list(3001)) == []          # niente viste


# ------------------------------------------------------------------ traffico
def test_traffico(net):
    engine, _, _ = net
    seen = []
    engine.set_traffic(seen.append)
    engine.read(1001, "AI 1", "present-value")
    engine.who_is(1001, 1001, wait_s=0.3)
    engine.set_traffic(None)
    engine.read(1001, "AI 2", "present-value")                           # dopo lo stop non si registra
    services = [(e["dir"], e["service"]) for e in seen]
    assert ("out", "ReadProperty") in services and ("in", "ReadProperty ACK") in services
    assert ("out", "WhoIs") in services and ("in", "IAm") in services
    request = next(e for e in seen if e["service"] == "ReadProperty")
    assert request["detail"] == "AI 1 present-value" and request["peer"] == "1"
    ack = next(e for e in seen if e["service"] == "ReadProperty ACK")
    assert ack["invoke"] != "" and not any("AI 2" in e["detail"] for e in seen)


# ------------------------------------------------------------------ interfaccia
def wait_for(condition, timeout=15.0):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    QCoreApplication.processEvents()
    return condition()


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtGui import QGuiApplication
    QCoreApplication.setOrganizationName("Omni-Scanner test")
    QCoreApplication.setApplicationName("test_bacnet_servizi")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def demo(app):
    from PySide6.QtCore import QCoreApplication, QSettings
    from frontend.backend import Backend
    QSettings().clear()
    backend = Backend()
    b = backend.bacnet
    b.setField("demo", "true")
    b.setField("whoWait", "0.5")
    b.start()
    assert wait_for(lambda: b.running)
    b.discover()
    assert wait_for(lambda: not b.discovering and b.devices.count == len(DEMO_ALL))
    yield backend, b
    backend.shutdown()
    QCoreApplication.processEvents()


def open_device(b, instance):
    b.openDevice(instance)
    assert wait_for(lambda: not b.objectsLoading and b.objects.count > 0)


def test_interfaccia_registri_e_csv(demo, tmp_path):
    from PySide6.QtCore import QUrl
    backend, b = demo
    open_device(b, 1001)
    assert [o["key"] for o in b.trendObjects] == ["trend-log,1", "trend-log,2"]
    rows = {r["short"]: r for r in b.objects.items}
    assert rows["TL 1"]["value"].endswith(" record") and rows["SCH 1"]["value"] in ("1", "2", "3")
    assert not rows["TL 1"]["watchable"] and rows["AI 1"]["watchable"]
    b.setField("trendLimit", "100")
    b.openTrend("trend-log,1")
    assert wait_for(lambda: not b.trendLoading and b.trendRows.count == 100)
    assert b.trendInfo["method"] == "ReadRange" and len(b.trendSeries) == 1
    assert len(b.trendSeries[0]["points"]) == 100 and b.trendSeries[0]["units"] == "°C"
    assert b.trendRows.get(0)["value"].endswith(" °C")                    # in cima il piu' recente
    b.exportTrendCsv(QUrl.fromLocalFile(str(tmp_path / "registro.csv")))
    raw = (tmp_path / "registro.csv").read_bytes()
    assert b"\r\r\n" not in raw and raw.count(b"\r\n") == 101          # una riga per record, anche su Windows
    lines = raw.decode("utf-8-sig").splitlines()
    assert lines[0] == "data e ora;valore [°C];stato" and len(lines) == 101 and "," in lines[1].split(";")[1]


def test_interfaccia_orari(demo):
    backend, b = demo
    open_device(b, 1001)
    b.openSchedule("schedule,1")
    assert wait_for(lambda: not b.scheduleLoading and b.scheduleData.get("type") == "schedule")
    results = []
    b.scheduleSaved.connect(lambda ok, message: results.append((ok, message)))
    days = [[{"time": "06:00", "value": "1"}, {"time": "22:00", "value": "2"}]] * 5 + [[], []]
    b.saveWeekly(days)
    assert wait_for(lambda: results and not b.scheduleLoading and b.scheduleData["weekly"][0][0]["time"] == "06:00")
    assert results[0][0] and "Orario settimanale scritto" in results[0][1]
    b.saveWeekly([[{"time": "25:00", "value": "1"}]] * 7)
    assert wait_for(lambda: len(results) == 2)
    assert not results[1][0] and "non scritto" in results[1][1]
    b.openSchedule("calendar,1")
    assert wait_for(lambda: not b.scheduleLoading and b.scheduleData.get("type") == "calendar")
    entries = list(b.scheduleData["entries"]) + [{"kind": "date", "date": "24/12/*"}]
    b.saveCalendar(entries)
    assert wait_for(lambda: len(results) == 3 and not b.scheduleLoading and len(b.scheduleData["entries"]) == len(entries))


def test_interfaccia_allarmi_e_notifiche(demo):
    backend, b = demo
    b.refreshAlarms()
    assert wait_for(lambda: not b.alarmsLoading and b.alarms.count > 0, 20)
    rows = {(r["device"], r["short"]): r for r in b.alarms.items}
    assert rows[(1001, "AI 3")]["stateText"] == "sopra il limite" and rows[(1001, "AI 3")]["needsAck"]
    assert b.alarmCount >= 2 and b.unackedCount >= 2
    b.acknowledgeAll()
    assert wait_for(lambda: not b.alarmsLoading and b.unackedCount == 0 and b.alarms.count > 0, 20)
    assert any("allarmi riconosciuti" in i["message"] for i in backend._log.items)
    # iscrizione alle notifiche della centrale e un allarme nuovo
    open_device(b, 2001)
    b.subscribeAlarms(True)
    assert wait_for(lambda: b.subscriptions.get("2001") == "1")
    sim = b._demo_sim

    def set_pressure():
        for app, _ in sim.apps:
            if int(app.device_object.objectIdentifier[1]) == 2001:
                obj = app.get_object_id(ObjectIdentifier("analog-input,4"))
                obj.outOfService = True
                obj.presentValue = 1.1
    in_loop(sim.loop_thread, set_pressure)
    assert wait_for(lambda: b.notifications.count > 0 and b.unreadNotifications > 0, 10)
    note = b.notifications.get(0)
    assert note["device"] == 2001 and note["object"] == "AI 4" and note["change"] == "normale → sotto il limite"
    assert note["tone"] == "danger" and note["name"] == "Pressione impianto"
    assert any("allarme device,2001 AI 4" in i["message"] for i in backend._log.items)
    b.markNotificationsRead()
    assert b.unreadNotifications == 0


def test_interfaccia_riconosci_dal_punto_in_esplora(demo):
    backend, b = demo
    open_device(b, 1001)
    b.openObject("analog-input,3")
    assert wait_for(lambda: not b.propertiesLoading and b.objectDetail.get("unacked") == "allarme")
    results = []
    b.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    b.acknowledgeObject()
    assert wait_for(lambda: results and not b.propertiesLoading and b.objectDetail.get("unacked") == "")
    assert results == [(True, "Allarme riconosciuto")]
    b.openObject("analog-value,1")                       # senza allarmi: niente da riconoscere
    assert wait_for(lambda: not b.propertiesLoading and b.objectDetail.get("present"))
    assert b.objectDetail["unacked"] == ""


def test_interfaccia_strumenti(demo, tmp_path):
    from PySide6.QtCore import QUrl
    backend, b = demo
    b.readDeviceTime("2001")
    assert wait_for(lambda: "indietro di 7 min" in b.toolText.get("time", ""))
    b.timeSync("2001", False, False)
    # 7.17: il dispositivo con il suo nome, non solo il numero
    assert wait_for(lambda: "TimeSynchronization mandata a «Centrale termica» (device,2001)" in b.toolText.get("time", ""))
    b.readDeviceTime("2001")
    assert wait_for(lambda: "allineato al PC" in b.toolText.get("time", ""))
    b.reinitialize("2001", "warmstart", "no")
    assert wait_for(lambda: b.toolText.get("reinit", "").startswith("Non riuscito: password sbagliata"))
    b.setField("whoHasText", "Setpoint")
    b.whoHas()
    assert wait_for(lambda: "Who-Has \"Setpoint\"" in b.toolText.get("whohas", ""))
    assert {(r["device"], r["short"]) for r in b.whoHasResults.items} == {(5001, "AV 1"), (5002, "AV 1")}
    assert b.whoHasResults.get(0)["address"].startswith("rete 2001 · MAC")
    b.findRouters()
    assert wait_for(lambda: b.routers.count == 1)
    assert b.routers.get(0)["networks"] == "2001"
    # le tabelle del BBMD dalla pagina: tests/test_bacnet_bbmd.py
    open_device(b, 1001)
    assert [f["key"] for f in b.fileObjects] == ["file,1"]
    b.downloadFile("file,1", QUrl.fromLocalFile(str(tmp_path / "parametri.ini")))
    assert wait_for(lambda: (tmp_path / "parametri.ini").exists() and "byte salvati" in b.toolText.get("file", ""))
    (tmp_path / "nuovo.ini").write_bytes(b"[nuovo]\r\n")
    b.uploadFile("file,1", QUrl.fromLocalFile(str(tmp_path / "nuovo.ini")))
    assert wait_for(lambda: "caricati 9 byte" in b.toolText.get("file", ""))


def test_interfaccia_traffico_albero_e_scritture(demo, tmp_path):
    from PySide6.QtCore import QUrl
    backend, b = demo
    b.toggleTraffic()
    assert b.trafficOn
    open_device(b, 4001)
    assert wait_for(lambda: b.traffic.count > 0)
    services = {r["service"] for r in b.traffic.items}
    assert "ReadPropertyMultiple" in services
    b.setField("trafficFilter", "ReadPropertyMultiple ACK")
    assert all(r["service"] == "ReadPropertyMultiple ACK" for r in b.traffic.items) and b.traffic.count > 0
    b.setField("trafficFilter", "")
    b.exportTraffic(QUrl.fromLocalFile(str(tmp_path / "traffico.csv")))
    raw = (tmp_path / "traffico.csv").read_bytes()
    assert raw.decode("utf-8-sig").startswith("ora;direzione;indirizzo") and b"\r\r\n" not in raw
    b.toggleTraffic()
    assert not b.trafficOn
    # albero delle viste
    b.loadTree()
    assert wait_for(lambda: not b.treeLoading and b.tree.count > 0)
    assert b.tree.get(0)["label"] == "SV 1  Piano 2" and "3 viste" in b.treePhase
    # scrittura multipla, con indice, oggetti nuovi
    results = []
    b.writeFinished.connect(lambda ok, message: results.append((ok, message)))
    b.writeMultiple(["binary-output,1", "binary-output,2"], "present-value", "active", "8")
    assert wait_for(lambda: results)
    assert results[0][0] and "WritePropertyMultiple" in results[0][1]
    open_device(b, 1001)
    b.writeIndexed("multi-state-value,1", "state-text", "Off", "", "1")
    assert wait_for(lambda: len(results) >= 2)
    assert results[-1][0] and "state-text[1]" in results[-1][1]
    b.createObject("analog-value", "", "Nuovo setpoint")
    assert wait_for(lambda: any(r["key"] == "analog-value,3" for r in b.objects.items) and not b.objectsLoading)
    b.deleteObject("analog-value,3")
    assert wait_for(lambda: not any(r["key"] == "analog-value,3" for r in b.objects.items) and not b.objectsLoading)


def test_interfaccia_grafico_cov(demo):
    backend, b = demo
    open_device(b, 3001)
    b.watchMany(["analog-input,1"])
    key = b.cov.get(0)["covKey"]
    assert wait_for(lambda: len(b.covHistory(key)) >= 2 and b.covHistoryRevision > 0, 10)
    points = b.covHistory(key)
    assert all(len(p) == 2 and 20 < p[1] < 50 for p in points)
    b.unwatch(0)
    assert b.covHistory(key) == []
