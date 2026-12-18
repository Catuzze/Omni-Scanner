"""Prove di caricamento e validazione di profili e banchi del Lab."""
import copy
import json

import pytest

from omni_lab import profile as prof


def pompa():
    return copy.deepcopy(prof.load_profiles()["pompa"])


def banco():
    return copy.deepcopy(prof.load_bench())


def test_profili_e_banco_di_serie_si_caricano():
    profili = prof.load_profiles()
    assert set(profili) == {"pompa"}
    b = prof.load_bench(profiles=profili)
    assert [d["unit_id"] for d in b["devices"]] == [1, 2]
    assert prof.validate_profile(profili["pompa"]) == profili["pompa"]


def test_quattro_tabelle_a_offset_zero_sono_ammesse():
    p = pompa()
    assert {(x["table"], x["offset"]) for x in p["points"] if x["offset"] == 0} == {
        ("coil", 0), ("discrete", 0), ("holding", 0), ("input", 0)}


def _punto(p, key):
    return next(x for x in p["points"] if x["key"] == key)


@pytest.mark.parametrize("cambia, frase", [
    (lambda p: _punto(p, "run_cmd").update(table="registro"), "tabella sconosciuta"),
    (lambda p: _punto(p, "fault").update(offset=0), "duplicato nella tabella 'discrete'"),
    (lambda p: _punto(p, "run_fb").update(access="rw"), "solo 'r'"),
    (lambda p: _punto(p, "speed_fb").update(access="rw"), "solo 'r'"),
    (lambda p: _punto(p, "speed_sp").update(initial=2000), "fuori da min/max"),
    (lambda p: _punto(p, "speed_sp").update(min=600), "fuori da min/max"),
    (lambda p: _punto(p, "speed_sp").update(min=900, max=100, initial=100), "maggiore di 'max'"),
    (lambda p: p.update(behavior="inesistente"), "comportamento sconosciuto"),
    (lambda p: p.update(schema="altro"), "schema"),
    (lambda p: _punto(p, "speed_sp").update(type="float"), "tipo sconosciuto"),
    (lambda p: _punto(p, "speed_sp").update(offset=-1), "offset"),
    (lambda p: p["points"].append(dict(_punto(p, "speed_sp"), offset=5)), "chiave punto duplicata"),
    (lambda p: p["points"].remove(_punto(p, "speed_fb")), "vuole il punto 'speed_fb'"),
    (lambda p: p["faults"][0].update(key="altro"), "guasto sconosciuto"),
    (lambda p: p["parameters"].update(start_delay_s=-1), "start_delay_s"),
    (lambda p: p.update(points=[]), "elenco non vuoto"),
    (lambda p: p.pop("name"), "'name'"),
])
def test_profilo_non_valido_e_rifiutato(cambia, frase):
    p = pompa()
    cambia(p)
    with pytest.raises(ValueError, match=frase):
        prof.validate_profile(p)


@pytest.mark.parametrize("cambia, frase", [
    (lambda b: b["devices"][1].update(unit_id=1), "duplicato"),
    (lambda b: b["devices"][0].update(unit_id=0), "tra 1 e 247"),
    (lambda b: b["devices"][0].update(unit_id=248), "tra 1 e 247"),
    (lambda b: b["devices"][0].update(unit_id="1"), "tra 1 e 247"),
    (lambda b: b["devices"][0].update(profile="boh"), "profilo 'boh' mancante"),
    (lambda b: b.update(devices=[]), "non vuoto"),
    (lambda b: b.update(schema="x"), "schema"),
    (lambda b: b["modbus"].update(port=70000), "port"),
])
def test_banco_non_valido_e_rifiutato(cambia, frase):
    b = banco()
    cambia(b)
    with pytest.raises(ValueError, match=frase):
        prof.validate_bench(b, prof.load_profiles())


def test_senza_profili_il_banco_si_controlla_solo_nella_forma():
    b = banco()
    b["devices"][0]["profile"] = "boh"
    assert prof.validate_bench(b)["devices"][0]["profile"] == "boh"


def test_validate_non_modifica_l_originale():
    p = pompa()
    q = prof.validate_profile(p)
    q["points"].clear()
    assert p["points"]


def test_load_profiles_errori_di_file(tmp_path):
    with pytest.raises(ValueError, match="non trovata"):
        prof.load_profiles(tmp_path / "manca")
    (tmp_path / "rotto.json").write_text("{ non json", encoding="utf-8")
    with pytest.raises(ValueError, match=r"rotto\.json.*riga 1"):
        prof.load_profiles(tmp_path)
    (tmp_path / "rotto.json").unlink()
    p = pompa()
    (tmp_path / "a.json").write_text(json.dumps(p), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps(p), encoding="utf-8")
    with pytest.raises(ValueError, match="gia' usato"):
        prof.load_profiles(tmp_path)


def test_load_profiles_nomina_il_file_con_l_errore(tmp_path):
    p = pompa()
    p["behavior"] = "boh"
    (tmp_path / "x.json").write_text(json.dumps(p), encoding="utf-8")
    with pytest.raises(ValueError, match=r"x\.json: .*comportamento"):
        prof.load_profiles(tmp_path)


def test_load_bench_controlla_i_riferimenti(tmp_path):
    b = banco()
    b["devices"][0]["profile"] = "boh"
    f = tmp_path / "b.json"
    f.write_text(json.dumps(b), encoding="utf-8")
    prof.load_bench(f)  # solo forma: ok
    with pytest.raises(ValueError, match=r"b\.json: .*boh"):
        prof.load_bench(f, prof.load_profiles())
    with pytest.raises(ValueError, match="non leggibile"):
        prof.load_bench(tmp_path / "manca.json")


def test_testi_it_en_presenti_nel_profilo_di_serie():
    p = pompa()
    for x in [p, *p["points"], *p["faults"]]:
        assert x["name"]["it"] and x["name"]["en"]
    assert p["description"]["it"] and p["faults"][0]["description"]["en"]
