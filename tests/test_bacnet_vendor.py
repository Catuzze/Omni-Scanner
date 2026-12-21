"""Nomi delle proprieta' proprietarie per produttore (core/bacnet_vendor.py)."""
from core import bacnet as bn
from core import bacnet_vendor as bv


def test_nomi_noti_per_produttore():
    assert bv.property_name(7, 3000) == "User designation"
    assert bv.property_name("7", "3000") == "User designation"
    assert set(bv.vendors()) >= {7, 80, 197, 415}


def test_nessun_nome_fuori_elenco_o_sotto_512():
    assert bv.property_name(7, 99999) == ""
    assert bv.property_name(999, 3000) == ""
    assert bv.property_name(7, 85) == ""
    assert bv.property_name(None, 3000) == ""
    assert bv.property_name("x", "y") == ""


def test_etichetta_con_e_senza_produttore():
    assert bn.property_label("3000", 7) == "User designation (3000)"
    assert bn.property_label("3000") == "proprietaria 3000"
    assert bn.property_label("3000", 999) == "proprietaria 3000"
    assert bn.property_label("present-value", 7) == "present-value"


def test_file_mancante_non_blocca(tmp_path, monkeypatch):
    monkeypatch.setattr(bv, "DATA", tmp_path / "manca.csv")
    monkeypatch.setattr(bv, "_table", None)
    assert bv.property_name(7, 3000) == ""
