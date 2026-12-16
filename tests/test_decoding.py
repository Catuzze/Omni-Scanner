"""Test della logica pura: indirizzi, conversioni, scrittura, mappa di
decodifica, profilo LogicMachine, server simulato e letture a blocchi.

Qui un errore non manda in crash l'app: mostra un numero sbagliato, e il
tecnico ci crede. I valori attesi sono calcolati a mano (o presi dalla norma
IEEE 754), non ricavati dal codice che si sta provando.

Riferimento usato in piu' test: 12.5 in FLOAT32 e' 0x41480000, cioe' i byte
41 48 00 00 (A B C D). Nei quattro ordini diventa:
    ABCD  [0x4148, 0x0000]      CDAB  [0x0000, 0x4148]
    BADC  [0x4841, 0x0000]      DCBA  [0x0000, 0x4841]
"""
import math

import pytest

from core import decoding as dec
from core.modbus import plan_read_blocks

HOLDING, INPUT, COILS, DISCRETE = "Holding Registers", "Input Registers", "Coils", "Discrete Inputs"
FLOAT_12_5 = {"ABCD": [0x4148, 0x0000], "CDAB": [0x0000, 0x4148],
              "BADC": [0x4841, 0x0000], "DCBA": [0x0000, 0x4841]}


# ------------------------------------------------------------------ indirizzi

@pytest.mark.parametrize("text, regtype, style, expected", [
    ("0", HOLDING, "0-based", 0),
    ("65535", HOLDING, "0-based", 65535),
    ("1", HOLDING, "1-based", 0),
    ("10", INPUT, "1-based", 9),
    ("40001", HOLDING, "PLC", 0),
    ("40010", HOLDING, "PLC", 9),
    ("30001", INPUT, "PLC", 0),
    ("00001", COILS, "PLC", 0),
    ("10005", DISCRETE, "PLC", 4),
    ("465536", HOLDING, "PLC", 65535),      # PLC a 6 cifre per gli indirizzi alti
    (" 40002 ", HOLDING, "PLC", 1),         # spazi intorno tollerati
])
def test_parse_address(text, regtype, style, expected):
    assert dec.parse_address(text, regtype, style) == expected


@pytest.mark.parametrize("text, regtype, style", [
    ("", HOLDING, "0-based"),
    ("abc", HOLDING, "0-based"),
    ("65536", HOLDING, "0-based"),          # oltre il limite del protocollo
    ("-1", HOLDING, "0-based"),
    ("0", HOLDING, "1-based"),              # in 1-based si parte da 1
    ("30001", HOLDING, "PLC"),              # prefisso di un'altra tabella
    ("4001", HOLDING, "PLC"),               # numero PLC troppo corto
    ("40000", HOLDING, "PLC"),              # la posizione PLC parte da 1
    ("4000A", HOLDING, "PLC"),
])
def test_parse_address_rejects(text, regtype, style):
    with pytest.raises(ValueError):
        dec.parse_address(text, regtype, style)


@pytest.mark.parametrize("offset, regtype, style, expected", [
    (0, HOLDING, "0-based", "0"),
    (0, HOLDING, "1-based", "1"),
    (0, HOLDING, "PLC", "40001"),
    (9, INPUT, "PLC", "30010"),
    (0, COILS, "PLC", "00001"),
    (4, DISCRETE, "PLC", "10005"),
])
def test_format_address(offset, regtype, style, expected):
    assert dec.format_address(offset, regtype, style) == expected


@pytest.mark.parametrize("regtype", dec.REGISTER_TYPES)
@pytest.mark.parametrize("style", dec.ADDR_STYLES)
def test_address_round_trip(regtype, style):
    """Quello che la UI mostra deve rileggersi nello stesso offset."""
    for offset in (0, 1, 9, 9998, 65535):
        assert dec.parse_address(dec.format_address(offset, regtype, style), regtype, style) == offset


# ------------------------------------------------------------ formato numeri

@pytest.mark.parametrize("value, kind, expected", [
    (12.5, "FLOAT32", "12.5"),
    (0.0, "FLOAT32", "0"),
    (-0.0, "FLOAT64", "-0"),                # il pieno tiene il segno (a video value_text da' "0")
    (1 / 3, "FLOAT64", "0.3333333333333333"),
    (1e10, "FLOAT64", "10000000000"),       # sotto 1e15 senza esponente
    (0.00001, "FLOAT64", "1e-05"),          # piccoli in notazione scientifica
    (float("nan"), "FLOAT32", "NaN"),
    (float("inf"), "FLOAT64", "+Inf"),
    (float("-inf"), "FLOAT32", "-Inf"),
    (42, "INT32", "42"),                    # gli interi restano interi
])
def test_exact_text(value, kind, expected):
    """7.18.1 (correzione): format_number (6 decimali, 1/3 -> 0.333333, 1e10 -> 1.000000e+10) e'
    sostituito da exact_text, il testo piu' corto che riscritto da' lo stesso numero del tipo:
    con 6 decimali un valore copiato o riscritto da Scrivi non era quello letto."""
    assert dec.exact_text(value, kind) == expected


# --------------------------------------------------------------- conversioni

@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
def test_float32_every_order(order):
    assert dec.decode("FLOAT32", FLOAT_12_5[order], order) == 12.5


@pytest.mark.parametrize("kind, registers, order, expected", [
    ("INT32", [0xFFFF, 0xFFFF], "ABCD", -1),
    ("INT32", [0xFFFF, 0xFFFE], "ABCD", -2),
    ("INT32", [0xFFFE, 0xFFFF], "CDAB", -2),
    ("INT32", [0x7FFF, 0xFFFF], "ABCD", 2**31 - 1),
    ("INT32", [0x8000, 0x0000], "ABCD", -2**31),
    ("UINT32", [0xFFFF, 0xFFFF], "ABCD", 2**32 - 1),
    ("UINT32", [0x0001, 0x0000], "ABCD", 65536),
    ("UINT32", [0x0000, 0x0001], "CDAB", 65536),
    ("INT64", [0, 0, 0, 1], "ABCD", 1),
    ("INT64", [1, 0, 0, 0], "CDAB", 1),
    ("INT64", [0xFFFF] * 4, "ABCD", -1),
    ("UINT64", [0xFFFF] * 4, "ABCD", 2**64 - 1),
    ("FLOAT64", [0x3FF0, 0, 0, 0], "ABCD", 1.0),
    ("FLOAT64", [0, 0, 0, 0x3FF0], "CDAB", 1.0),
    ("FLOAT64", [0xC000, 0, 0, 0], "ABCD", -2.0),
])
def test_decode_known_values(kind, registers, order, expected):
    assert dec.decode(kind, registers, order) == expected


def test_decode_uses_only_the_registers_it_needs():
    """Un FLOAT32 in mezzo a una lettura piu' lunga usa solo i suoi 2 registri."""
    assert dec.decode("FLOAT32", [0x4148, 0x0000, 0x1234, 0x5678]) == 12.5


def test_decode_too_few_registers():
    with pytest.raises(ValueError):
        dec.decode("FLOAT32", [0x4148])


def test_decode_nan():
    assert math.isnan(dec.decode("FLOAT32", [0x7FC0, 0x0000]))


def test_ascii():
    assert dec.decode("ASCII", [0x4142, 0x4300]) == "ABC"      # il byte 0 finale si ignora
    assert dec.decode("ASCII", [0x4101]) == "A·"               # non stampabili come punto


def test_invalid_order():
    with pytest.raises(ValueError):
        dec.decode("FLOAT32", [0x4148, 0x0000], "XYZW")


# --------------------------------------------------------- colonna e anteprima

def test_interpreted_column_groups():
    values = FLOAT_12_5["ABCD"] * 2
    cells, groups = dec.interpreted_column(values, "FLOAT32", "ABCD")
    assert cells == ["12.5", "", "12.5", ""]
    assert groups == [0, 0, 1, 1]


def test_interpreted_column_incomplete_last_value():
    cells, _ = dec.interpreted_column(FLOAT_12_5["ABCD"] + [0x4148], "FLOAT32", "ABCD")
    assert cells == ["12.5", "", "incompleto"]


def test_interpreted_column_raw():
    cells, groups = dec.interpreted_column([1, 2, 3], "Raw", "ABCD")
    assert cells == ["", "", ""]
    assert groups == [0, 1, 2]


def test_order_preview():
    preview = dec.order_preview(FLOAT_12_5["CDAB"], 0, "FLOAT32")
    assert [p["order"] for p in preview] == dec.BYTE_ORDERS
    assert {p["order"]: p["value"] for p in preview}["CDAB"] == "12.5"
    assert dec.order_preview([0x4148], 0, "FLOAT32") == []      # registri insufficienti
    assert dec.order_preview([1, 2], 0, "Raw") == []


# ------------------------------------------------------------------ scrittura

@pytest.mark.parametrize("text, expected", [
    ("1", [1]), ("ON", [1]), ("on", [1]), ("vero", [1]), ("true", [1]),
    ("0", [0]), ("OFF", [0]), ("falso", [0]),
])
def test_encode_coil(text, expected):
    assert dec.encode_for_write("Raw", text, "ABCD", COILS) == expected


def test_encode_coil_rejects_other_values():
    with pytest.raises(ValueError):
        dec.encode_for_write("Raw", "2", "ABCD", COILS)


@pytest.mark.parametrize("text, expected", [
    ("0", [0]), ("65535", [65535]),
    ("-1", [65535]), ("-32768", [32768]),   # INT16 negativi in complemento a due
    ("0x10", [16]), ("0xFFFF", [65535]),    # esadecimale accettato
])
def test_encode_raw_register(text, expected):
    assert dec.encode_for_write("Raw", text, "ABCD", HOLDING) == expected


@pytest.mark.parametrize("text", ["", "65536", "-32769", "12.5", "abc"])
def test_encode_raw_register_rejects(text):
    with pytest.raises(ValueError):
        dec.encode_for_write("Raw", text, "ABCD", HOLDING)


@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
def test_encode_float32_every_order(order):
    assert dec.encode_for_write("FLOAT32", "12.5", order, HOLDING) == FLOAT_12_5[order]


def test_encode_accepts_decimal_comma():
    """Tastiera italiana: 12,5 va letto come 12.5, non rifiutato."""
    assert dec.encode_for_write("FLOAT32", "12,5", "ABCD", HOLDING) == FLOAT_12_5["ABCD"]


@pytest.mark.parametrize("kind, text", [
    ("INT32", "2147483648"), ("INT32", "-2147483649"),
    ("UINT32", "-1"), ("UINT32", "4294967296"),
    ("UINT64", "-1"),
    ("INT32", "1.5"),                       # un intero non accetta decimali
])
def test_encode_out_of_range_is_rejected_not_truncated(kind, text):
    with pytest.raises(ValueError):
        dec.encode_for_write(kind, text, "ABCD", HOLDING)


ROUND_TRIP = [
    ("INT32", [0, -1, 123456, -2**31, 2**31 - 1]),
    ("UINT32", [0, 65536, 2**32 - 1]),
    ("INT64", [0, -1, -2**63, 2**63 - 1]),
    ("UINT64", [0, 2**64 - 1]),
    ("FLOAT32", [0.0, 12.5, -0.25, 1024.0]),     # valori esatti in singola precisione
    ("FLOAT64", [0.1, -123.456, 1e300]),
]


@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
@pytest.mark.parametrize("kind, values", ROUND_TRIP)
def test_write_then_read_gives_back_the_value(kind, values, order):
    """Quello che si scrive, riletto con lo stesso tipo e ordine, torna uguale."""
    for value in values:
        registers = dec.encode_for_write(kind, repr(value), order, HOLDING)
        assert len(registers) == dec.registers_needed(kind)
        assert all(0 <= r <= 0xFFFF for r in registers)
        assert dec.decode(kind, registers, order) == value


def test_ascii_round_trip():
    registers = dec.encode_for_write("ASCII", "PM5110", "ABCD", HOLDING)
    assert registers == [0x504D, 0x3531, 0x3130]
    assert dec.decode("ASCII", registers) == "PM5110"


# ------------------------------------------------------- mappa di decodifica

def entry(kind, address=0, label="", order="ABCD", scale=1.0, offset=0.0, unit=""):
    return {"type": kind, "address": address, "label": label or f"@{address} {kind}",
            "order": order, "scale": scale, "offset": offset, "unit": unit}


def test_bit_names():
    assert dec.map_bit_names("Stato | 0=Run; 3=Guasto, x=rotto, 5") == {0: "Run", 3: "Guasto"}
    assert dec.map_bit_names("Stato") == {}


def test_display_label():
    assert dec.map_display_label("Stato | 0=Run") == "Stato"
    assert dec.map_display_label("| 0=Run") == "| 0=Run"        # mai un'etichetta vuota


@pytest.mark.parametrize("e, expected", [
    (entry("BITFIELD"), "bit"),
    (entry("UINT16"), "—"),
    (entry("INT16", scale=0.1, unit="°C"), "×0.1 °C"),
    (entry("UINT16", offset=-40), "-40"),
    (entry("FLOAT32", unit="V"), "×1 V"),
])
def test_scaling_text(e, expected):
    assert dec.map_scaling_text(e) == expected


@pytest.mark.parametrize("e, values, base, expected", [
    (entry("INT16", 5), [0xFFFF], 5, "-1"),
    (entry("UINT16", 5), [0xFFFF], 5, "65535"),
    (entry("INT16", 0, scale=0.1, unit="°C"), [215], 0, "21.5 °C"),
    (entry("UINT16", 0, offset=-40), [100], 0, "60"),
    (entry("FLOAT32", 0, order="CDAB", unit="V"), FLOAT_12_5["CDAB"], 0, "12.5 V"),
    (entry("FLOAT32", 12), [0, 0] + FLOAT_12_5["ABCD"], 10, "12.5"),    # indirizzo relativo alla lettura
    (entry("INT32", 0), [0xFFFF, 0xFFFE], 0, "-2"),
])
def test_map_value(e, values, base, expected):
    assert dec.decode_map_value(e, values, base, HOLDING) == expected


@pytest.mark.parametrize("e, values, base", [
    (entry("UINT16", 10), [1, 2, 3], 0),     # oltre la fine della lettura
    (entry("UINT16", 2), [1, 2, 3], 5),      # prima dell'inizio
    (entry("FLOAT32", 2), [1, 2, 3], 0),     # il secondo registro manca
])
def test_map_value_outside_read(e, values, base):
    assert dec.decode_map_value(e, values, base, HOLDING) == "fuori lettura"


@pytest.mark.parametrize("order", dec.BYTE_ORDERS)
def test_map_value_same_digits_as_value_panel(order):
    """Un collega metteva in mappa i quattro ordini e vedeva "altri valori":
    la mappa arrotondava a 6 cifre significative (230.263) mentre il pannello
    Valore mostrava 230.263107. Le cifre piene (CSV) sono le stesse del pannello; a video
    (7.18.1) lo stesso numero con i decimali automatici, senza cifre cambiate. Dalla correzione
    della 7.18.1 il pannello mostra il testo esatto del float32 (230.2631, che riscritto da' gli
    stessi registri), non piu' 6 decimali (230.263107)."""
    registers = list(dec.INTERPRET_WRITERS["FLOAT32"](230.263107, "ABCD"))
    panel = {p["order"]: p["value"] for p in dec.order_preview(registers, 0, "FLOAT32")}
    e = entry("FLOAT32", 0, order=order)
    assert dec.decode_map_value(e, registers, 0, HOLDING, full=True) == panel[order]
    assert dec.decode_map_value(e, registers, 0, HOLDING) == dec.value_text(dec.decode("FLOAT32", registers, order))
    assert panel["ABCD"] == "230.2631"
    assert dec.decode_map_value(entry("FLOAT32", 0), registers, 0, HOLDING) == "230.26"


def test_map_value_scaled_digits():
    assert dec.decode_map_value(entry("UINT16", 0, scale=0.1, unit="°C"), [207], 0, HOLDING) == "20.7 °C"
    assert dec.decode_map_value(entry("INT32", 0, scale=0.001, unit="kWh"), [0x0001, 0xE240], 0, HOLDING) == "123.456 kWh"


@pytest.mark.parametrize("style", [dec.ADDR_STYLE_RAW, dec.ADDR_STYLE_ONE])
def test_parse_address_not_a_number_in_italian(style):
    with pytest.raises(ValueError, match="scrivi un numero intero"):
        dec.parse_address("40a", HOLDING, style)


def test_map_value_without_data_or_on_bit_tables():
    assert dec.decode_map_value(entry("UINT16"), None, 0, HOLDING) == "—"
    assert dec.decode_map_value(entry("UINT16"), [1], 0, COILS) == "N/A (registri)"


@pytest.mark.parametrize("kind, value", [
    ("UINT64", 2**63 + 1),
    ("INT64", 1234567890123456789),
    ("INT64", -(2**63)),
])
def test_map_value_64bit_exact(kind, value):
    """Prima passavano per un float (53 bit di mantissa) e sopra 2^53 le
    ultime cifre cambiavano: 1234567890123456789 diventava ...768."""
    registers = list(dec.INTERPRET_WRITERS[kind](value, "ABCD"))
    assert dec.decode_map_value(entry(kind), registers, 0, HOLDING) == str(value)


@pytest.mark.parametrize("register, expected", [
    (0x0009, "Marcia, Guasto  (0x0009)"),    # bit 0 e 3
    (0x0004, "b2  (0x0004)"),                # bit senza nome
    (0x0000, "nessun bit  (0x0000)"),
])
def test_map_bitfield(register, expected):
    e = entry("BITFIELD", label="Stato | 0=Marcia, 3=Guasto")
    assert dec.decode_map_value(e, [register], 0, HOLDING) == expected


# --------------------------------------------------------- profilo LogicMachine

def lm(entries, regtype=HOLDING, manufacturer="BIG", description="Contatore"):
    return dec.logicmachine_profile(entries, regtype, manufacturer, description)


def test_lm_header_and_tables():
    profile, _ = lm([entry("UINT16")])
    assert profile["manufacturer"] == "BIG" and profile["description"] == "Contatore"
    assert profile["mapping"][0]["type"] == "register"
    assert lm([entry("UINT16")], INPUT)[0]["mapping"][0]["type"] == "inputregister"


def test_lm_defaults_for_empty_fields():
    profile, _ = lm([entry("UINT16")], manufacturer="  ", description="")
    assert profile["manufacturer"] == "Unknown"
    assert profile["description"] == "Modbus device"


def test_lm_rejects_bit_tables():
    with pytest.raises(KeyError):
        lm([entry("UINT16")], COILS)


@pytest.mark.parametrize("order, swap", [("ABCD", "n"), ("CDAB", "w"), ("BADC", "b"), ("DCBA", "bw")])
def test_lm_read_swap_always_explicit(order, swap):
    """LM di default fa il word swap: l'ordine va sempre scritto."""
    item = lm([entry("FLOAT32", order=order)])[0]["mapping"][0]
    assert item["read_swap"] == swap


def test_lm_single_register_has_no_read_swap():
    assert "read_swap" not in lm([entry("INT16")])[0]["mapping"][0]


def test_lm_temperature_scaling_and_units():
    items = lm([
        entry("INT16", 8, "Temperatura", scale=0.1, unit="°C"),
        entry("FLOAT32", 0, "Tensione", unit="V", offset=-1.5),
    ])[0]["mapping"]
    temperature, voltage = items
    assert temperature["bus_datatype"] == "temperature"
    assert temperature["value_multiplier"] == 0.1
    assert "units" not in temperature                       # l'unita' e' implicita nel tipo KNX
    assert voltage["units"] == "V"
    assert voltage["value_base"] == -1.5
    assert "value_multiplier" not in voltage                # 1.0 non si scrive


def test_lm_bitfield_exported_as_raw_register():
    item = lm([entry("BITFIELD", 2, "Stato | 0=Marcia", scale=2.0, unit="x")])[0]["mapping"][0]
    assert item["name"] == "Stato"                          # senza i nomi dei bit
    assert item["datatype"] == item["bus_datatype"] == "uint16"
    assert "value_multiplier" not in item and "units" not in item


def test_lm_64bit_downgrade_is_reported():
    profile, downgraded = lm([entry("UINT64", 0, "Energia"), entry("FLOAT64", 4, "Potenza"),
                              entry("INT64", 8, "Contatore")])
    kinds = [(i["datatype"], i["bus_datatype"]) for i in profile["mapping"]]
    assert kinds == [("uint64", "int64"), ("float64", "float32"), ("int64", "int64")]
    assert downgraded == ["Energia", "Potenza"]


def test_lm_name_falls_back_to_address():
    item = lm([{"type": "FLOAT32", "address": 4, "label": ""}])[0]["mapping"][0]
    assert item["name"] == "@4 FLOAT32"
    assert item["writable"] is False


# ------------------------------------------------------------ server simulato

@pytest.mark.parametrize("fmt, order, text, shown", [
    (dec.SERVER_RAW, "ABCD", "-1", "-1"),
    (dec.SERVER_RAW, "ABCD", "1234", "1234"),
    ("FLOAT32", "CDAB", "3,5", "3.5"),
    ("INT32", "DCBA", "-123456", "-123456"),
    ("UINT64", "BADC", "18446744073709551615", "18446744073709551615"),
    (dec.SERVER_ASCII, "ABCD", "HELLO", '"HELLO"'),
])
def test_server_value_round_trip(fmt, order, text, shown):
    registers = dec.encode_server_value(fmt, order, text)
    assert dec.decode_server_registers(fmt, order, registers) == shown


@pytest.mark.parametrize("fmt, text", [
    (dec.SERVER_RAW, "70000"), (dec.SERVER_RAW, "-32769"),
    (dec.SERVER_ASCII, ""), ("INT32", "abc"), ("FLOAT32", "tre"),
])
def test_server_value_rejects(fmt, text):
    with pytest.raises(ValueError):
        dec.encode_server_value(fmt, "ABCD", text)


@pytest.mark.parametrize("fmt, text, shown", [
    ("FLOAT64", "229.71446183824344", "229.71"),
    ("FLOAT32", "230.88999", "230.89"),
    ("FLOAT32", "0.0123456", "0.0123"),
    ("UINT64", "18446744073709551615", "18446744073709551615"),
    ("INT32", "-123456", "-123456"),
])
@pytest.mark.parametrize("order", ["ABCD", "CDAB"])
def test_server_a_video_e_pieno(fmt, text, shown, order):
    """7.18.1, correzione: la pagina Server mostrava 229.71446183824344 a ogni giro. A video
    i decimali di value_text, il pieno (exact_text) per il dialogo di scrittura e il log."""
    registers = dec.encode_server_value(fmt, order, text)
    assert dec.decode_server_registers(fmt, order, registers) == shown
    full = dec.decode_server_registers(fmt, order, registers, full=True)
    assert full == dec.exact_text(dec.decode(fmt, registers, order), fmt)
    assert dec.encode_server_value(fmt, order, full) == registers      # riscritto resta uguale


def test_server_decode_without_enough_registers():
    assert dec.decode_server_registers("FLOAT64", "ABCD", [1, 2]) == "—"
    assert dec.decode_server_registers("INT32", "ABCD", []) == "—"


# ------------------------------------------------------- letture a blocchi

@pytest.mark.parametrize("addresses, kwargs, expected", [
    ([0, 1, 2, 10, 11, 40], {}, [(0, 12), (40, 1)]),        # l'esempio della docstring
    ([0, 1, 2, 4], {"max_gap": 0}, [(0, 3), (4, 1)]),
    ([5, 3, 3, 4], {}, [(3, 3)]),                           # ordine e doppioni non contano
    ([], {}, []),
    (list(range(300)), {}, [(0, 125), (125, 125), (250, 50)]),   # limite FC03 di 125 registri
    ([0, 9], {"max_gap": 8}, [(0, 10)]),                    # buco di 8: ancora un blocco
    ([0, 10], {"max_gap": 8}, [(0, 1), (10, 1)]),           # buco di 9: due blocchi
])
def test_plan_read_blocks(addresses, kwargs, expected):
    assert plan_read_blocks(addresses, **kwargs) == expected


def test_plan_read_blocks_covers_every_address():
    addresses = [3, 17, 18, 60, 61, 62, 200, 450, 451]
    for max_gap in (0, 4, 8, 50):
        blocks = plan_read_blocks(addresses, max_gap=max_gap)
        covered = {a for start, count in blocks for a in range(start, start + count)}
        assert set(addresses) <= covered
        assert all(count <= 125 for _, count in blocks)


# ------------------------------------------------- 7.18.4: valori da scrivere
@pytest.mark.parametrize("kind", ["FLOAT32", "FLOAT64"])
@pytest.mark.parametrize("text", ["nan", "NaN", "inf", "-inf", "Infinity", "1e999"])
def test_scrittura_non_finita_rifiutata(kind, text):
    with pytest.raises(ValueError, match="non finito"):
        dec.encode_for_write(kind, text, "ABCD", "Holding Registers")


def test_float32_fuori_scala_e_errore_italiano():
    with pytest.raises(ValueError, match="fuori scala"):
        dec.encode_for_write("FLOAT32", "1e40", "ABCD", "Holding Registers")


def test_float_con_la_virgola():
    assert dec.encode_for_write("FLOAT32", "3,5", "ABCD", "Holding Registers") == \
        dec.encode_for_write("FLOAT32", "3.5", "ABCD", "Holding Registers")


@pytest.mark.parametrize("kind, text, expected", [
    ("Raw", "0100", [100]),
    ("Raw", "007", [7]),
    ("Raw", "0x10", [16]),
    ("Raw", "0b101", [5]),
    ("Raw", "-1", [65535]),
    ("INT32", "0100", [0, 100]),
])
def test_interi_con_zeri_davanti_e_basi(kind, text, expected):
    assert dec.encode_for_write(kind, text, "ABCD", "Holding Registers") == expected


@pytest.mark.parametrize("text", ["abc", "1.5", "0x", "1 2"])
def test_intero_sbagliato_errore_italiano(text):
    with pytest.raises(ValueError, match="valore intero richiesto"):
        dec.encode_for_write("Raw", text, "ABCD", "Holding Registers")


def test_ascii_con_accenti_rifiutato():
    with pytest.raises(ValueError, match="senza accenti"):
        dec.encode_for_write("ASCII", "Città", "ABCD", "Holding Registers")
    with pytest.raises(ValueError, match="senza accenti"):
        dec.encode_server_value(dec.SERVER_ASCII, "ABCD", "Città")


def test_ascii_al_massimo_una_scrittura():
    assert len(dec.encode_for_write("ASCII", "x" * 246, "ABCD", "Holding Registers")) == 123
    with pytest.raises(ValueError, match="246 caratteri"):
        dec.encode_for_write("ASCII", "x" * 247, "ABCD", "Holding Registers")


def test_ascii_lunghezza_dispari_riempita_con_zero():
    assert dec.encode_for_write("ASCII", "ABC", "ABCD", "Holding Registers") == [0x4142, 0x4300]
