"""Prove del modello del Lab (Bench e comportamento pump), tutte con FakeClock: niente sleep."""
import copy
import json
import threading

import pytest

from omni_lab import EVENTS_MAX
from omni_lab import profile as prof
from omni_lab.clock import FakeClock
from omni_lab.errors import LabError
from omni_lab.model import Bench


@pytest.fixture
def clock():
    return FakeClock(0.0)


@pytest.fixture
def bench(clock):
    return Bench(prof.load_bench(), prof.load_profiles(), clock)


def dev(b, uid):
    return next(d for d in b.snapshot()["devices"] if d["unit_id"] == uid)


def pt(b, uid, key):
    return next(p for p in dev(b, uid)["points"] if p["key"] == key)


def kinds(b, uid=None):
    return [e["kind"] for e in b.events() if uid is None or e["unit_id"] == uid]


def avvia(b, uid=1):
    b.write(uid, "coil", 0, [1])


def run_fb(b, uid=1):
    return b.read(uid, "discrete", 0, 1)[0]


def test_valori_iniziali(bench):
    assert bench.unit_ids() == [1, 2]
    assert bench.read(1, "holding", 0, 1) == [500]
    assert bench.read(1, "coil", 0, 1) == [0]
    assert bench.read(1, "discrete", 0, 2) == [0, 0]
    assert bench.read(1, "input", 0, 1) == [0]
    assert dev(bench, 1)["phase"] == "stopped"


def test_due_pompe_indipendenti(bench):
    bench.write(1, "holding", 0, [750])
    assert bench.read(1, "holding", 0, 1) == [750]
    assert bench.read(2, "holding", 0, 1) == [500]


def test_1001_rifiutato_senza_cambiare_stato(bench):
    with pytest.raises(LabError) as e:
        bench.write(1, "holding", 0, [1001])
    assert e.value.kind == "illegal_value"
    assert bench.read(1, "holding", 0, 1) == [500]
    assert dev(bench, 1)["requests"]["rejected"] == 1
    ev = [x for x in bench.events() if x["kind"] == "reject"]
    assert len(ev) == 1 and ev[0]["data"]["error"] == "illegal_value" and ev[0]["data"]["values"] == [1001]
    bench.write(1, "holding", 0, [1000])  # il limite e' incluso
    assert bench.read(1, "holding", 0, 1) == [1000]


def test_partenza_dopo_due_secondi(bench, clock):
    avvia(bench)
    assert dev(bench, 1)["phase"] == "starting"
    assert run_fb(bench) == 0
    clock.advance(1.999)
    assert run_fb(bench) == 0
    assert 0 < dev(bench, 1)["pending_s"] < 0.01
    clock.advance(0.001)
    assert clock.now() >= 2.0
    assert run_fb(bench) == 1
    assert bench.read(1, "input", 0, 1) == [500]
    assert dev(bench, 1)["phase"] == "running"
    assert "start_pending" in kinds(bench) and "started" in kinds(bench)
    assert run_fb(bench, 2) == 0


def test_partenza_esattamente_a_due_secondi(bench, clock):
    avvia(bench)
    clock.advance(2.0)
    assert run_fb(bench) == 1


@pytest.mark.parametrize("giro", range(3))
def test_stop_durante_il_ritardo_non_parte_dopo(bench, clock, giro):
    avvia(bench)
    clock.advance(1.0)
    bench.write(1, "coil", 0, [0])
    assert dev(bench, 1)["phase"] == "stopped"
    clock.advance(10.0)
    assert run_fb(bench) == 0
    assert bench.read(1, "input", 0, 1) == [0]
    assert "start_cancelled" in kinds(bench) and "started" not in kinds(bench)


def test_richiesta_zero_resta_in_attesa_poi_parte(bench, clock):
    bench.write(1, "holding", 0, [0])
    avvia(bench)
    d = dev(bench, 1)
    assert d["phase"] == "waiting" and not d["latched_fault"]
    clock.advance(30.0)
    assert run_fb(bench) == 0 and bench.read(1, "discrete", 1, 1) == [0]
    bench.write(1, "holding", 0, [300])
    assert dev(bench, 1)["phase"] == "starting"
    clock.advance(2.0)
    assert run_fb(bench) == 1 and bench.read(1, "input", 0, 1) == [300]


def test_richiesta_a_zero_in_marcia_torna_in_attesa(bench, clock):
    avvia(bench)
    clock.advance(2.0)
    bench.write(1, "holding", 0, [0])
    assert dev(bench, 1)["phase"] == "waiting"
    assert run_fb(bench) == 0 and bench.read(1, "input", 0, 1) == [0]
    assert bench.read(1, "coil", 0, 1) == [1]


def test_richiesta_a_zero_durante_il_ritardo_lo_cancella(bench, clock):
    avvia(bench)
    clock.advance(1.0)
    bench.write(1, "holding", 0, [0])
    clock.advance(5.0)
    assert dev(bench, 1)["phase"] == "waiting" and run_fb(bench) == 0


def test_velocita_cambiata_in_marcia_subito(bench, clock):
    avvia(bench)
    clock.advance(2.0)
    bench.write(1, "holding", 0, [800])
    assert bench.read(1, "input", 0, 1) == [800]
    assert "speed_changed" in kinds(bench)


def test_mancata_partenza(bench, clock):
    bench.arm_fault(1, "fail_to_start", True)
    avvia(bench)
    clock.advance(2.0)
    assert bench.read(1, "coil", 0, 1) == [1]
    assert bench.read(1, "discrete", 0, 2) == [0, 1]
    assert bench.read(1, "input", 0, 1) == [0]
    d = dev(bench, 1)
    assert d["phase"] == "failed" and d["latched_fault"]
    d2 = dev(bench, 2)
    assert d2["phase"] == "stopped" and not d2["latched_fault"] and not d2["faults"][0]["armed"]
    assert bench.read(2, "discrete", 0, 2) == [0, 0]
    assert "start_failed" in kinds(bench, 1)


def test_armare_durante_starting_fa_fallire_quella_partenza(bench, clock):
    avvia(bench)
    clock.advance(1.0)
    bench.arm_fault(1, "fail_to_start", True)
    clock.advance(1.0)
    assert dev(bench, 1)["phase"] == "failed"
    assert bench.read(1, "discrete", 1, 1) == [1]


def test_disarmo_non_cancella_il_guasto_memorizzato(bench, clock):
    bench.arm_fault(1, "fail_to_start", True)
    avvia(bench)
    clock.advance(2.0)
    bench.arm_fault(1, "fail_to_start", False)
    d = dev(bench, 1)
    assert d["phase"] == "failed" and d["latched_fault"]
    assert bench.read(1, "discrete", 1, 1) == [1]
    clock.advance(10.0)
    assert run_fb(bench) == 0


def test_disarmare_durante_starting_fa_partire(bench, clock):
    bench.arm_fault(1, "fail_to_start", True)
    avvia(bench)
    clock.advance(1.0)
    bench.arm_fault(1, "fail_to_start", False)
    clock.advance(1.0)
    assert run_fb(bench) == 1


def test_start_blocked_con_guasto_memorizzato(bench, clock):
    bench.arm_fault(1, "fail_to_start", True)
    avvia(bench)
    clock.advance(2.0)
    bench.arm_fault(1, "fail_to_start", False)
    bench.write(1, "coil", 0, [0])
    assert dev(bench, 1)["latched_fault"]
    avvia(bench)
    assert bench.read(1, "coil", 0, 1) == [1]
    assert dev(bench, 1)["phase"] == "failed"
    clock.advance(10.0)
    assert run_fb(bench) == 0
    assert "start_blocked" in kinds(bench)


def test_comando_uguale_non_ha_effetto(bench, clock):
    avvia(bench)
    clock.advance(1.0)
    avvia(bench)  # 1 -> 1: il ritardo non riparte
    clock.advance(1.0)
    assert run_fb(bench) == 1
    bench.write(1, "coil", 0, [0])
    n = len(bench.events())
    bench.write(1, "coil", 0, [0])
    assert [e["kind"] for e in bench.events()[n:]] == ["write"]


def test_reset_del_singolo_non_tocca_l_altro(bench, clock):
    for u in (1, 2):
        bench.write(u, "holding", 0, [700])
        bench.arm_fault(u, "fail_to_start", True)
        avvia(bench, u)
    clock.advance(2.0)
    bench.force(1, "run_fb", 1)
    bench.set_online(1, False)
    bench.reset(1)
    d = dev(bench, 1)
    assert d["phase"] == "stopped" and d["online"] and not d["latched_fault"] and d["forced"] == []
    assert not d["faults"][0]["armed"]
    assert bench.read(1, "holding", 0, 1) == [500] and bench.read(1, "coil", 0, 1) == [0]
    assert bench.read(1, "discrete", 0, 2) == [0, 0]
    assert bench.read(2, "holding", 0, 1) == [700] and bench.read(2, "discrete", 0, 2) == [0, 1]
    assert "reset" in kinds(bench, 1) and "reset" not in kinds(bench, 2)


def test_reset_globale_e_gli_eventi_restano(bench, clock):
    for u in (1, 2):
        bench.write(u, "holding", 0, [700])
        bench.arm_fault(u, "fail_to_start", True)
        avvia(bench, u)
    clock.advance(2.0)
    n = len(bench.events())
    bench.reset()
    for u in (1, 2):
        assert dev(bench, u)["phase"] == "stopped" and bench.read(u, "holding", 0, 1) == [500]
        assert bench.read(u, "discrete", 0, 2) == [0, 0]
    ev = bench.events()
    assert len(ev) >= n and sum(e["kind"] == "reset" for e in ev) == 2


def test_forzature(bench, clock):
    bench.force(1, "run_fb", 1)
    assert run_fb(bench) == 1
    p = pt(bench, 1, "run_fb")
    assert p["value"] == 1 and p["model"] == 0 and p["forced"]
    assert dev(bench, 1)["forced"] == ["run_fb"]
    avvia(bench)
    clock.advance(2.0)
    bench.write(1, "coil", 0, [0])  # il modello va avanti sotto la forzatura
    assert pt(bench, 1, "run_fb")["model"] == 0 and run_fb(bench) == 1
    bench.force(1, "speed_fb", 321)
    assert bench.read(1, "input", 0, 1) == [321]
    bench.force(1, "run_fb", None)
    assert run_fb(bench) == 0
    bench.reset(1)
    assert bench.read(1, "input", 0, 1) == [0] and dev(bench, 1)["forced"] == []
    assert {"forced", "unforced"} <= set(kinds(bench))


def test_forzatura_errori(bench):
    with pytest.raises(LabError) as e:
        bench.force(1, "run_cmd", 1)
    assert e.value.kind == "bad_request"
    with pytest.raises(LabError) as e:
        bench.force(1, "boh", 1)
    assert e.value.kind == "unknown_point"
    with pytest.raises(LabError) as e:
        bench.force(1, "run_fb", 2)
    assert e.value.kind == "illegal_value"
    assert dev(bench, 1)["forced"] == []


def test_scollegato(bench, clock):
    avvia(bench)
    bench.set_online(1, False)
    assert not bench.is_online(1) and bench.is_online(2)
    for chiamata in (lambda: bench.read(1, "coil", 0, 1), lambda: bench.write(1, "coil", 0, [0])):
        with pytest.raises(LabError) as e:
            chiamata()
        assert e.value.kind == "offline"
    clock.advance(2.0)  # i ritardi scadono lo stesso
    assert dev(bench, 1)["phase"] == "running"
    bench.set_point(1, "speed_sp", 600)  # il pannello funziona
    bench.set_online(1, True)
    assert run_fb(bench) == 1 and bench.read(1, "input", 0, 1) == [600]
    assert {"offline", "online"} <= set(kinds(bench))


def test_id_sconosciuto(bench):
    assert bench.is_online(9) is False
    with pytest.raises(LabError) as e:
        bench.read(9, "coil", 0, 1)
    assert e.value.kind == "unknown_device"
    with pytest.raises(LabError) as e:
        bench.write(9, "coil", 0, [1])
    assert e.value.kind == "unknown_device"
    with pytest.raises(LabError) as e:
        bench.reset(9)
    assert e.value.kind == "unknown_device"


def test_quattro_tabelle_distinte_a_offset_zero(bench, clock):
    bench.write(1, "coil", 0, [1])
    bench.write(1, "holding", 0, [123])
    clock.advance(2.0)
    letti = {t: bench.read(1, t, 0, 1) for t in ("coil", "discrete", "holding", "input")}
    assert letti == {"coil": [1], "discrete": [1], "holding": [123], "input": [123]}
    bench.write(1, "holding", 0, [321])
    assert bench.read(1, "coil", 0, 1) == [1]


def test_lettura_fuori_mappa_anche_in_parte(bench):
    for t, o, n in (("discrete", 1, 2), ("holding", 0, 2), ("coil", 5, 1), ("input", 1, 1)):
        with pytest.raises(LabError) as e:
            bench.read(1, t, o, n)
        assert e.value.kind == "illegal_address"
    with pytest.raises(LabError) as e:
        bench.read(1, "coil", 0, 0)
    assert e.value.kind == "bad_request"


def test_scritture_sbagliate(bench):
    cases = [(("discrete", 0, [1]), "read_only"), (("input", 0, [1]), "read_only"),
             (("coil", 0, [2]), "illegal_value"), (("coil", 0, [-1]), "illegal_value"),
             (("holding", 0, [1.5]), "illegal_value"), (("holding", 0, ["7"]), "illegal_value"),
             (("coil", 3, [1]), "illegal_address"), (("holding", 0, [1, 2]), "illegal_address"),
             (("holding", 0, [-5]), "illegal_value"), (("holding", 0, [70000]), "illegal_value")]
    for args, kind in cases:
        with pytest.raises(LabError) as e:
            bench.write(1, *args)
        assert e.value.kind == kind, args
    assert dev(bench, 1)["requests"]["rejected"] == len(cases)
    assert bench.read(1, "coil", 0, 1) == [0] and bench.read(1, "holding", 0, 1) == [500]
    bench.write(1, "coil", 0, [True])  # i bool Python valgono 0/1
    assert bench.read(1, "coil", 0, 1) == [1]


def test_scrittura_multipla_tutto_o_niente(clock):
    p = prof.load_profiles()["pompa"]
    p = copy.deepcopy(p)
    p["points"].append({"key": "extra", "table": "holding", "offset": 1, "type": "uint16", "access": "rw",
                        "initial": 3, "min": 0, "max": 10, "name": {"it": "Extra", "en": "Extra"}})
    b = Bench(prof.load_bench(), {"pompa": p}, clock)
    with pytest.raises(LabError) as e:
        b.write(1, "holding", 0, [100, 11])
    assert e.value.kind == "illegal_value"
    assert b.read(1, "holding", 0, 2) == [500, 3]
    b.write(1, "holding", 0, [100, 7])
    assert b.read(1, "holding", 0, 2) == [100, 7]
    assert any(e["kind"] == "write" and e["data"]["count"] == 2 for e in b.events())


def test_pannello_set_point(bench):
    bench.set_point(1, "speed_sp", 640)
    assert bench.read(1, "holding", 0, 1) == [640]
    ev = [e for e in bench.events() if e["kind"] == "write"]
    assert ev[-1]["source"] == "panel" and ev[-1]["data"]["key"] == "speed_sp"
    with pytest.raises(LabError) as e:
        bench.set_point(1, "speed_sp", 1001)
    assert e.value.kind == "illegal_value"
    with pytest.raises(LabError) as e:
        bench.set_point(1, "run_fb", 1)
    assert e.value.kind == "read_only"
    with pytest.raises(LabError) as e:
        bench.set_point(1, "boh", 1)
    assert e.value.kind == "unknown_point"
    with pytest.raises(LabError) as e:
        bench.arm_fault(1, "boh", True)
    assert e.value.kind == "unknown_fault"


def test_registro_eventi_limitato_a_200(bench):
    for i in range(300):
        bench.write(1, "holding", 0, [i % 1000])
    ev = bench.events()
    assert len(ev) == EVENTS_MAX
    seqs = [e["seq"] for e in ev]
    assert seqs == sorted(seqs) and seqs[-1] == 300 and seqs[0] == 101
    assert bench.snapshot()["session"]["last_seq"] == 300
    assert [e["seq"] for e in bench.events(after=290)] == list(range(291, 301))


def test_fusione_delle_letture_uguali(bench, clock):
    for _ in range(5):
        clock.advance(1.0)
        bench.read(1, "holding", 0, 1)
    ev = bench.events()
    assert len(ev) == 1 and ev[0]["data"]["repeat"] == 5 and ev[0]["t"] == 5.0
    assert dev(bench, 1)["requests"]["reads"] == 5
    bench.read(2, "holding", 0, 1)  # un altro dispositivo non rompe la fusione dell'uno
    bench.read(1, "holding", 0, 1)
    assert len(bench.events()) == 2 and bench.events()[0]["data"]["repeat"] == 6
    bench.read(1, "coil", 0, 1)  # lettura diversa: riga nuova
    bench.write(1, "holding", 0, [510])
    bench.read(1, "holding", 0, 1)  # dopo una scrittura, riga nuova (valore diverso)
    assert [e["kind"] for e in bench.events()] == ["read", "read", "read", "write", "read"]


def test_snapshot_serializzabile_e_completo(bench, clock):
    bench.force(1, "run_fb", 1)
    avvia(bench, 2)
    clock.advance(0.5)
    s = bench.snapshot()
    json.dumps(s)
    assert s["session"] == {"started_t": 0.0, "t": 0.5, "events_max": EVENTS_MAX, "last_seq": s["session"]["last_seq"]}
    assert s["bench"]["modbus"] == {"host": "127.0.0.1", "port": 5020}
    d2 = next(d for d in s["devices"] if d["unit_id"] == 2)
    assert d2["phase"] == "starting" and d2["pending_s"] == 1.5 and d2["profile"] == "pompa"
    p = next(p for p in d2["points"] if p["key"] == "speed_sp")
    assert p["min"] == 0 and p["max"] == 1000 and p["scale"] == 0.1 and p["unit"] == "%"
    assert p["model"] == p["value"] == 500 and p["name"]["it"] == "Richiesta velocità"
    assert s["devices"][0]["forced"] == ["run_fb"]


def test_snapshot_non_condivide_la_memoria(bench):
    s = bench.snapshot()
    s["devices"][0]["points"][0]["name"]["it"] = "X"
    s["bench"]["name"]["it"] = "X"
    assert bench.snapshot()["devices"][0]["points"][0]["name"]["it"] != "X"
    assert bench.export_bench()["name"]["it"] != "X"


def test_export_bench_si_ricarica_identico(bench, clock, tmp_path):
    original = prof.load_bench()
    bench.write(1, "holding", 0, [900])  # lo stato non c'entra con l'export
    exp = bench.export_bench()
    assert exp == original
    f = tmp_path / "b.json"
    f.write_text(json.dumps(exp), encoding="utf-8")
    again = prof.load_bench(f, prof.load_profiles())
    assert again == exp
    assert Bench(again, prof.load_profiles(), clock).export_bench() == exp
    exp["devices"].clear()
    assert bench.export_bench() == original


def test_ogni_operazione_chiama_tick(bench, clock):
    avvia(bench)
    clock.advance(2.0)
    assert "started" in kinds(bench)  # events() applica la scadenza
    clock.advance(1.0)
    assert bench.snapshot()["session"]["t"] == 3.0


def test_thread_safety_di_base(clock):
    b = Bench(prof.load_bench(), prof.load_profiles(), clock)
    errori = []

    def lavora(uid, seme):
        try:
            for i in range(150):
                b.write(uid, "holding", 0, [(seme + i) % 1001])
                b.write(uid, "coil", 0, [i % 2])
                b.read(uid, "discrete", 0, 2)
                b.snapshot()
                b.events(after=i)
                if i % 20 == 0:
                    b.set_online(uid, False)
                    b.set_online(uid, True)
                if i % 37 == 0:
                    b.reset(uid)
                clock.advance(0.01)
        except LabError as e:
            if e.kind != "offline":  # un altro thread puo' aver scollegato lo stesso ID
                errori.append(repr(e))
        except Exception as e:  # noqa: BLE001
            errori.append(repr(e))

    def ticker():
        try:
            for _ in range(300):
                b.tick()
        except Exception as e:  # noqa: BLE001
            errori.append(repr(e))

    th = [threading.Thread(target=lavora, args=(u, s)) for u, s in ((1, 0), (2, 100), (1, 200), (2, 300))]
    th.append(threading.Thread(target=ticker))
    for t in th:
        t.start()
    for t in th:
        t.join(30)
    assert not errori and not any(t.is_alive() for t in th)
    json.dumps(b.snapshot())
    assert len(b.events()) <= EVENTS_MAX


def test_reset_azzera_i_contatori_delle_richieste():
    """Il reset rende la prova ripetibile: anche i contatori del pannello ripartono da zero."""
    from omni_lab.__main__ import build
    from omni_lab.clock import FakeClock
    bench = build(clock=FakeClock())
    bench.read(1, "holding", 0, 1)
    bench.write(1, "holding", 0, [600])
    bench.reset(1)
    dev = next(d for d in bench.snapshot()["devices"] if d["unit_id"] == 1)
    assert (dev["requests"]["reads"], dev["requests"]["writes"]) == (0, 0)
