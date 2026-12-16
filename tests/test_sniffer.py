"""Sniffer RS-485 passivo (core/sniffer.py, sniffer_modbus.py, sniffer_mstp.py).

Le prove usano flussi sintetici con CRC calcolati, consegnati a blocchi come
fanno gli adattatori USB (un blocco ogni 16 ms), con frame attaccati, rumore
e frame troncati. I CRC si controllano con i vettori pubblicati (Annex G
dello standard BACnet, valori di controllo dei cataloghi CRC, esempi Modbus)
e con implementazioni bit per bit scritte qui, indipendenti dalle tabelle del
codice. La ricerca di velocita' e formato legge un flusso simulato bit per bit
come lo leggerebbe una UART impostata a un'altra velocita' o parita'.
"""
import bisect
import csv
import math
import random
import threading
import time

import pytest

from core import sniffer as sn
from core import sniffer_modbus as mb
from core import sniffer_mstp as ms
from core.i18n import set_language


@pytest.fixture(autouse=True)
def _italiano():
    set_language("it")
    yield
    set_language("it")


# ----------------------------------------------------------------- strumenti delle prove
def rtu(hexstr):
    return mb.add_crc(bytes.fromhex(hexstr.replace(" ", "")))


def read_request(slave, fc, address, qty):
    return rtu(f"{slave:02X}{fc:02X}{address:04X}{qty:04X}")


def read_response(slave, fc, values):
    if fc in (1, 2):
        data = bytearray((len(values) + 7) // 8)
        for i, bit in enumerate(values):
            data[i // 8] |= (bit & 1) << (i % 8)
        return mb.add_crc(bytes((slave, fc, len(data))) + bytes(data))
    body = b"".join(v.to_bytes(2, "big") for v in values)
    return mb.add_crc(bytes((slave, fc, len(body))) + body)


def write_multiple(slave, address, values):
    body = b"".join(v.to_bytes(2, "big") for v in values)
    return mb.add_crc(bytes((slave, 16)) + address.to_bytes(2, "big") + len(values).to_bytes(2, "big")
                      + bytes((len(body),)) + body)


def usb_chunks(segments, char_s, tick=0.016):
    """segments: [(istante d'inizio, byte)] con i byte uno dopo l'altro; torna
    i blocchi (istante, byte) come li consegna un adattatore USB: tutto quello
    arrivato in un intervallo di `tick` secondi insieme."""
    arrivals = []
    for start, data in segments:
        for i, byte in enumerate(data):
            arrivals.append((start + (i + 1) * char_s, byte))
    arrivals.sort(key=lambda a: a[0])
    chunks = {}
    for t, byte in arrivals:
        key = math.ceil(round(t / tick, 9))
        chunks.setdefault(key, bytearray()).append(byte)
    return [(key * tick, bytes(data)) for key, data in sorted(chunks.items())]


def feed_all(sniffer, chunks, idle_after=1.5):
    out = []
    for t, data in chunks:
        out += sniffer.feed(t, data)
    if chunks:
        out += sniffer.tick(chunks[-1][0] + idle_after)
    return out


CHAR_9600 = 11 / 9600


def poll_cycle(t, slave, address, values, turnaround=0.004, char_s=CHAR_9600, fc=3):
    """Domanda e risposta: torna i segmenti e l'istante dopo la risposta."""
    request = read_request(slave, fc, address, len(values))
    response = read_response(slave, fc, values)
    t_resp = t + len(request) * char_s + turnaround
    return [(t, request), (t_resp, response)], t_resp + len(response) * char_s


# ----------------------------------------------------------------- CRC con implementazioni indipendenti
def crc16_modbus_bitwise(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def crc8_mstp_bitwise(data, crc=0xFF):
    """CRC a 8 bit, polinomio x^8 + x^7 + 1, riflesso (0x81 e' simmetrico)."""
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x81 if crc & 1 else crc >> 1
    return crc


def crc16_ccitt_reflected_bitwise(data, crc=0xFFFF):
    """x^16 + x^12 + x^5 + 1 riflesso (0x8408), bit per bit."""
    for byte in data:
        for i in range(8):
            bit = ((byte >> i) & 1) ^ (crc & 1)
            crc >>= 1
            if bit:
                crc ^= 0x8408
    return crc


def crc32k_bitwise(data, crc=0xFFFFFFFF):
    """Polinomio di Koopman 0x741B8CD7, riflesso 0xEB31D82E, bit per bit con lo spostamento a sinistra
    sul polinomio non riflesso e i byte rovesciati."""
    def reflect(value, width):
        return int(f"{value:0{width}b}"[::-1], 2)
    crc = reflect(crc, 32)
    for byte in data:
        crc ^= reflect(byte, 8) << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x741B8CD7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
    return reflect(crc, 32)


def test_crc_modbus_vettori_pubblicati():
    # valore di controllo del catalogo (CRC-16/MODBUS su "123456789")
    assert mb.crc16_modbus(b"123456789") == 0x4B37
    # esempi classici: lettura di 10 registri dallo slave 1, e l'esempio della guida Modbus su linea seriale
    assert mb.crc_ok(bytes.fromhex("01 03 00 00 00 0A C5 CD"))
    assert mb.crc_ok(bytes.fromhex("11 03 00 6B 00 03 76 87"))
    assert not mb.crc_ok(bytes.fromhex("11 03 00 6B 00 03 87 76"))
    rng = random.Random(3)
    for _ in range(200):
        data = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 60)))
        assert mb.crc16_modbus(data) == crc16_modbus_bitwise(data)


def test_crc_intestazione_mstp_annex_g():
    """Annex G.1: Token da 0x05 a 0x10; i valori del CRC dopo ogni byte e il resto 0x55."""
    crc, seen = 0xFF, []
    for value in (0x00, 0x10, 0x05, 0x00, 0x00):
        crc = ms.header_crc_step(value, crc)
        seen.append(crc)
    assert seen == [0x55, 0xC2, 0xBC, 0x95, 0x73]
    assert ms.header_crc(bytes((0x00, 0x10, 0x05, 0x00, 0x00))) == 0x8C
    assert ms.header_crc_step(0x8C, crc) == 0x55
    assert ms.build_frame(ms.TOKEN, 0x10, 0x05) == bytes.fromhex("55 FF 00 10 05 00 00 8C")
    assert ms.header_ok(bytes.fromhex("55 FF 00 10 05 00 00 8C"))
    assert not ms.header_ok(bytes.fromhex("55 FF 00 10 05 00 00 8D"))
    rng = random.Random(5)
    for _ in range(200):
        fields = bytes(rng.randrange(256) for _ in range(5))
        assert ms.header_crc(fields) == ~crc8_mstp_bitwise(fields) & 0xFF


def test_crc_dati_mstp_annex_g():
    """Annex G.2: dati 01 22 30, valori dopo ogni byte, complemento trasmesso e resto 0xF0B8."""
    crc, seen = 0xFFFF, []
    for value in (0x01, 0x22, 0x30):
        crc = ms.data_crc_run(bytes((value,)), crc)
        seen.append(crc)
    assert seen == [0x1E0E, 0xEB70, 0x42EF]
    assert ms.data_crc(bytes((0x01, 0x22, 0x30))) == 0xBD10
    assert ms.data_ok(bytes((0x01, 0x22, 0x30, 0x10, 0xBD)))          # byte basso per primo
    assert not ms.data_ok(bytes((0x01, 0x22, 0x30, 0xBD, 0x10)))
    # stesso CRC del catalogo come CRC-16/X-25: controllo su "123456789"
    assert ms.data_crc(b"123456789") == 0x906E
    rng = random.Random(7)
    for _ in range(200):
        data = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 80)))
        assert ms.data_crc_run(data) == crc16_ccitt_reflected_bitwise(data)


def test_crc32k_e_cobs():
    rng = random.Random(11)
    for size in (0, 1, 5, 40, 253, 254, 255, 600):
        data = bytes(rng.randrange(256) for _ in range(size))
        assert ms.crc32k_run(data) == crc32k_bitwise(data)
        sent = ms.crc32k(data).to_bytes(4, "little")
        assert ms.crc32k_run(data + sent) == ms.CRC32K_RESIDUE
    for data in (b"", b"\x00", b"\x00\x00", b"\x11\x00\x22", bytes(range(1, 255)), bytes(range(1, 255)) + b"\x00",
                 bytes(300), bytes(rng.randrange(256) for _ in range(1000))):
        encoded = ms.cobs_encode(data)
        assert 0x55 not in encoded                    # dopo il mescolamento con 0x55 nessun byte 0x55 (era 0)
        assert ms.cobs_decode(encoded) == data
    assert len(ms.cobs_encode(bytes(range(1, 255)))) == 255          # 254 byte senza zeri: un solo codice


# ----------------------------------------------------------------- Modbus: domanda e risposta
def test_domanda_e_risposta_accoppiate_con_registri_visti():
    segments, t = poll_cycle(1.0, 7, 100, [1, 2, 3, 65535])
    sniffer = sn.BusSniffer("modbus", 9600, "E", 1)
    frames = feed_all(sniffer, usb_chunks(segments, CHAR_9600))
    request, response = frames
    assert request["kind"] == "request" and response["kind"] == "response"
    assert request["text"] == "Domanda allo slave 7: lettura di holding register da 100 a 103 (4 registri) [FC03]"
    assert response["text"].startswith("Risposta dello slave 7 in ")
    assert response["text"].endswith(": holding register da 100 a 103 (4 registri) = 1, 2, 3, 65535 "
                                     "[FC03: 0x0001 0x0002 0x0003 0xFFFF]")
    assert response["request"] == request["index"] and response["response_ms"] is not None
    assert 0 <= response["response_ms"] <= 40
    assert sn.frame_ends(request) == ("master", "7") and sn.frame_ends(response) == ("7", "master")
    regs = sniffer.registers()
    assert [(r["slave"], r["table"], r["address"], r["value"], r["count"]) for r in regs] == [
        (7, "holding", 100, 1, 1), (7, "holding", 101, 2, 1), (7, "holding", 102, 3, 1), (7, "holding", 103, 65535, 1)]
    stats = sniffer.stats()
    assert stats["requests"] == 1 and stats["responses"] == 1 and stats["timeouts"] == 0
    assert stats["discarded_bytes"] == 0 and stats["crc_errors"] == 0
    assert stats["slaves"][7]["answered"] == 1 and stats["active_slaves"] == [7]


def test_frame_attaccati_nello_stesso_blocco_e_spezzati():
    """Tutto in un blocco solo, poi un byte alla volta: stesso risultato."""
    stream = b""
    for slave in (1, 2, 3):
        stream += read_request(slave, 4, 10 * slave, 2) + read_response(slave, 4, [slave, slave * 100])
    together = sn.BusSniffer("modbus", 19200)
    frames = together.feed(0.5, stream)
    assert [f["kind"] for f in frames] == ["request", "response"] * 3
    one_by_one = sn.BusSniffer("modbus", 19200)
    got = []
    for i, byte in enumerate(stream):
        got += one_by_one.feed(0.5 + i * 0.0006, bytes((byte,)))
    assert [(f["kind"], f["slave"], f["values"]) for f in got] == [(f["kind"], f["slave"], f["values"]) for f in frames]
    def values(sniffer):
        return [(r["slave"], r["table"], r["address"], r["value"]) for r in sniffer.registers()]
    assert values(one_by_one) == values(together)
    assert [(r["slave"], r["table"], r["address"], r["value"]) for r in together.registers()] == [
        (1, "input", 10, 1), (1, "input", 11, 100), (2, "input", 20, 2), (2, "input", 21, 200),
        (3, "input", 30, 3), (3, "input", 31, 300)]


def test_rumore_fra_i_frame_si_scarta_e_si_conta():
    rng = random.Random(21)
    stream, expected = b"", 0
    for i in range(30):
        stream += bytes(rng.randrange(256) for _ in range(rng.randrange(0, 6)))
        stream += read_request(5, 3, i, 3) + read_response(5, 3, [i, i + 1, i + 2])
        expected += 2
    sniffer = sn.BusSniffer("modbus", 9600)
    frames = feed_all(sniffer, [(0.1 + k * 0.016, stream[k * 20:(k + 1) * 20]) for k in range(len(stream) // 20 + 1)])
    good = [f for f in frames if not f["synthetic"]]
    assert len(good) == expected
    stats = sniffer.stats()
    assert stats["responses"] == 30 and stats["unmatched"] == 0
    noise = len(stream) - sum(len(f["raw"]) for f in good)
    assert stats["discarded_bytes"] == noise > 0
    assert sniffer.registers()[-1]["value"] == 31


def _random_cycle(rng, slave):
    """Una domanda a caso fra le funzioni piu' usate e la sua risposta (o eccezione)."""
    fc = rng.choice((1, 2, 3, 4, 5, 6, 15, 16, 23))
    address = rng.randrange(0, 1000)
    if rng.random() < 0.1:
        request = read_request(slave, 3, address, 2)
        return request, rtu(f"{slave:02X}83{rng.choice((1, 2, 3, 4)):02X}"), "exception"
    if fc in (1, 2):
        qty = rng.randrange(1, 40)
        bits = [rng.randrange(2) for _ in range(qty)]
        return read_request(slave, fc, address, qty), read_response(slave, fc, bits), "response"
    if fc in (3, 4):
        qty = rng.randrange(1, 30)
        values = [rng.randrange(65536) for _ in range(qty)]
        return read_request(slave, fc, address, qty), read_response(slave, fc, values), "response"
    if fc == 5:
        frame = rtu(f"{slave:02X}05{address:04X}{rng.choice(('FF00', '0000'))}")
        return frame, frame, "response"
    if fc == 6:
        frame = rtu(f"{slave:02X}06{address:04X}{rng.randrange(65536):04X}")
        return frame, frame, "response"
    if fc == 15:
        qty = rng.randrange(1, 20)
        data = bytes(rng.randrange(256) for _ in range((qty + 7) // 8))
        request = mb.add_crc(bytes((slave, 15)) + address.to_bytes(2, "big") + qty.to_bytes(2, "big")
                             + bytes((len(data),)) + data)
        return request, rtu(f"{slave:02X}0F{address:04X}{qty:04X}"), "response"
    if fc == 16:
        values = [rng.randrange(65536) for _ in range(rng.randrange(1, 20))]
        return write_multiple(slave, address, values), rtu(f"{slave:02X}10{address:04X}{len(values):04X}"), "response"
    values = [rng.randrange(65536) for _ in range(2)]
    request = rtu(f"{slave:02X}17{address:04X}0003{address + 10:04X}0002 04 {values[0]:04X}{values[1]:04X}")
    return request, read_response(slave, 23, [1, 2, 3]), "response"


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_flusso_misto_con_rumore_e_blocchi_a_caso(seed):
    """Tante funzioni, rumore fra un giro e l'altro, blocchi di lunghezza a caso:
    si ritrovano tutti i frame, nell'ordine, e il rumore e' contato giusto."""
    rng = random.Random(seed)
    stream, expected, noise = b"", [], 0
    for _ in range(300):
        slave = rng.randrange(1, 248)
        request, answer, kind = _random_cycle(rng, slave)
        if rng.random() < 0.3:
            junk = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 8)))
            stream += junk
            noise += len(junk)
        stream += request + answer
        expected += [("request", slave), (kind, slave)]
    sniffer = sn.BusSniffer("auto", 115200)
    frames, pos, t = [], 0, 0.0
    while pos < len(stream):
        size = rng.randrange(1, 200)
        t += 0.016
        frames += sniffer.feed(t, stream[pos:pos + size])
        pos += size
    frames += sniffer.tick(t + 1.0)
    got = [(f["kind"], f["slave"]) for f in frames if not f["synthetic"]]
    assert got == expected
    stats = sniffer.stats()
    assert stats["discarded_bytes"] == noise
    assert stats["unmatched"] == 0 and stats["timeouts"] == 0
    assert all(f["request"] is not None for f in frames if f["kind"] in ("response", "exception"))


def test_frame_troncato_e_poi_silenzio():
    request = read_request(9, 3, 0, 10)
    response = read_response(9, 3, list(range(10)))
    sniffer = sn.BusSniffer("modbus", 9600)
    frames = sniffer.feed(1.0, request) + sniffer.feed(1.02, response[:12])
    frames += sniffer.tick(1.2)                 # bus fermo: il resto non arrivera'
    frames += sniffer.feed(2.0, read_request(9, 3, 0, 10))
    frames += sniffer.feed(2.03, response)
    kinds = [f["kind"] for f in frames]
    assert kinds == ["request", "garbled", "request", "response"], kinds
    assert frames[1]["text"] == ("Risposta illeggibile dello slave 9 (CRC sbagliato o frame troncato): "
                                 "lettura di holding register da 0 a 9 (10 registri) [FC03]")
    stats = sniffer.stats()
    assert stats["truncated"] == 1 and stats["discarded_bytes"] == 12
    assert stats["garbled"] == 1 and stats["timeouts"] == 0 and stats["slaves"][9]["garbled"] == 1
    assert stats["error_pct"] > 0


def test_frame_troncato_seguito_da_frame_buoni_senza_pausa():
    """Una risposta troncata e subito dopo altre domande e risposte: la
    risincronizzazione sul CRC le ritrova senza aspettare il silenzio."""
    good = b""
    for i in range(4):
        good += read_request(2, 3, i, 2) + read_response(2, 3, [i, i])
    broken = read_request(2, 3, 50, 100)[:8] + read_response(2, 3, list(range(100)))[:40]
    sniffer = sn.BusSniffer("modbus", 115200)
    frames = sniffer.feed(0.1, broken + good)
    assert [f["kind"] for f in frames if not f["synthetic"]][-8:] == ["request", "response"] * 4
    assert sniffer.stats()["discarded_bytes"] == 40


def test_eccezione_con_significato():
    request = read_request(7, 3, 500, 5)
    exception = rtu("07 83 02")
    sniffer = sn.BusSniffer("modbus", 9600)
    frames = sniffer.feed(1.0, request) + sniffer.feed(1.03, exception)
    answer = frames[-1]
    assert answer["kind"] == "exception" and answer["exception"] == 2 and answer["tone"] == "error"
    assert "indirizzo non presente nel dispositivo (eccezione 02 ILLEGAL DATA ADDRESS)" in answer["text"]
    assert "domanda: lettura di holding register da 500 a 504 (5 registri)" in answer["text"]
    assert answer["text"].endswith("[FC03, 0x83 02]")
    stats = sniffer.stats()["slaves"][7]
    assert stats["exceptions"] == 1 and stats["exception_codes"] == {2: 1}
    assert sniffer.registers() == []


def test_timeout_dedotti():
    sniffer = sn.BusSniffer("modbus", 9600, response_timeout_s=0.5)
    frames = sniffer.feed(1.0, read_request(4, 3, 0, 1))
    frames += sniffer.feed(1.3, read_request(5, 3, 0, 1))          # il master passa oltre: il 4 non ha risposto
    frames += sniffer.feed(1.33, read_response(5, 3, [42]))
    frames += sniffer.feed(1.6, read_request(6, 1, 0, 8))
    frames += sniffer.tick(2.5)                                    # nessuno risponde al 6
    timeouts = [f for f in frames if f["kind"] == "timeout"]
    assert [f["slave"] for f in timeouts] == [4, 6]
    assert timeouts[0]["synthetic"] and timeouts[0]["request"] == frames[0]["index"]
    assert timeouts[0]["text"].startswith("Nessuna risposta dello slave 4 entro ")
    assert timeouts[0]["text"].endswith(": lettura di holding register 0 [FC03]")
    stats = sniffer.stats()
    assert stats["timeouts"] == 2 and stats["slaves"][4]["timeouts"] == 1 and stats["slaves"][6]["timeouts"] == 1
    assert stats["frames"] == 4                                     # i timeout non sono frame del bus
    # un broadcast non aspetta risposta
    quiet = sn.BusSniffer("modbus", 9600, response_timeout_s=0.5)
    quiet.feed(1.0, rtu("00 06 00 01 00 05"))
    assert quiet.tick(3.0) == [] and quiet.stats()["timeouts"] == 0
    assert quiet.registers()[0]["slave"] == 0 and quiet.registers()[0]["writes"] == 1


def test_scritture_e_eco():
    """FC05/FC06 tornano indietro uguali: la seconda copia e' la risposta.
    FC15/FC16 e FC23: i valori scritti finiscono nei registri visti."""
    sniffer = sn.BusSniffer("modbus", 9600)
    fc06 = rtu("03 06 00 0A 04 D2")
    fc05 = rtu("03 05 00 02 FF 00")
    coils = rtu("03 0F 00 10 00 0A 02 CD 01")                      # 10 coil: 1011 0011 10
    frames = sniffer.feed(1.0, fc06) + sniffer.feed(1.02, fc06)
    frames += sniffer.feed(1.1, fc05) + sniffer.feed(1.12, fc05)
    frames += sniffer.feed(1.2, write_multiple(3, 200, [7, 8, 9])) + sniffer.feed(1.23, rtu("03 10 00 C8 00 03"))
    frames += sniffer.feed(1.3, coils) + sniffer.feed(1.32, rtu("03 0F 00 10 00 0A"))
    fc23 = rtu("03 17 00 00 00 02 00 20 00 01 02 00 63")
    frames += sniffer.feed(1.4, fc23) + sniffer.feed(1.43, read_response(3, 23, [11, 12]))
    assert [f["kind"] for f in frames] == ["request", "response"] * 5
    assert frames[0]["text"] == "Domanda allo slave 3: scrittura di holding register 10 = 1234 [FC06: 0x04D2]"
    assert frames[1]["text"].startswith("Risposta dello slave 3 in ")
    assert frames[1]["text"].endswith(": scrittura confermata, holding register 10 = 1234 [FC06]")
    assert frames[2]["text"] == "Domanda allo slave 3: scrittura di coil 2 = ON [FC05]"
    assert "scrittura confermata, holding register da 200 a 202 (3 registri) = 7, 8, 9" in frames[5]["text"]
    seen = {(r["table"], r["address"]): (r["value"], r["reads"], r["writes"]) for r in sniffer.registers()}
    assert seen[("holding", 10)] == (1234, 0, 1)
    assert seen[("coil", 2)] == (1, 0, 1)
    assert [seen[("holding", a)][0] for a in (200, 201, 202)] == [7, 8, 9]
    assert [seen[("coil", a)][0] for a in range(16, 26)] == [1, 0, 1, 1, 0, 0, 1, 1, 1, 0]
    assert seen[("holding", 0)] == (11, 1, 0) and seen[("holding", 1)] == (12, 1, 0)
    assert seen[("holding", 32)] == (99, 0, 1)
    # la stessa scrittura ripetuta molto dopo e' una domanda nuova (il master riprova)
    late = sn.BusSniffer("modbus", 9600, response_timeout_s=0.3)
    kinds = [f["kind"] for f in late.feed(1.0, fc06) + late.feed(2.0, fc06)]
    assert kinds == ["request", "timeout", "request"]


def test_ritentativo_di_fc06_non_e_la_risposta():
    """FC06 torna uguale: se lo slave ha gia' risposto in 20 ms e ora tace, la stessa trama
    ripetuta dal master dopo 400 ms e' un ritentativo, non la risposta (lo slave non e' vivo)."""
    sniffer = sn.BusSniffer("modbus", 9600, response_timeout_s=1.0)
    fc06 = rtu("05 06 00 0A 04 D2")
    frames = sniffer.feed(1.0, fc06) + sniffer.feed(1.02, fc06)     # risposta vera
    frames += sniffer.feed(2.0, fc06) + sniffer.feed(2.4, fc06)     # lo slave tace, il master riprova
    frames += sniffer.tick(4.0)
    assert [f["kind"] for f in frames] == ["request", "response", "request", "timeout", "request", "timeout"]
    stats = sniffer.stats()
    assert stats["slaves"][5]["responses"] == 1 and stats["slaves"][5]["timeouts"] == 2


def test_registri_osservati_hanno_un_tetto(monkeypatch):
    """Un master che scorre tutta la tabella non fa crescere la memoria: oltre il tetto si
    scarta il registro visto meno di recente, non quello appena riletto."""
    monkeypatch.setattr(sn, "MAX_REGISTERS", 3)
    sniffer = sn.BusSniffer("modbus", 9600)
    t = 1.0
    for address in (0, 1, 2, 0, 3):                 # lo 0 si rilegge prima che arrivi il 3
        sniffer.feed(t, read_request(2, 3, address, 1))
        sniffer.feed(t + 0.02, read_response(2, 3, [address + 100]))
        t += 0.1
    assert sorted(r["address"] for r in sniffer.registers()) == [0, 2, 3]


def test_tempo_di_risposta_fino_al_primo_byte():
    """Il tempo di risposta va dalla fine della domanda all'inizio della risposta: una risposta
    lunga (100 registri, circa 235 ms a 9600 baud) non deve sembrare uno slave lento."""
    char_s = 11 / 9600
    request = read_request(7, 3, 0, 100)
    response = read_response(7, 3, list(range(100)))
    start = 1.0 + len(request) * char_s + 0.020                    # 20 ms di silenzio prima della risposta
    sniffer = sn.BusSniffer("modbus", 9600)
    frames = feed_all(sniffer, usb_chunks([(1.0, request), (start, response)], char_s))
    answer = next(f for f in frames if f["kind"] == "response")
    assert answer["response_ms"] < 60


def test_coil_letti_con_tre_byte_come_la_domanda():
    """FC01 con 3 byte di dati e' lungo 8 byte come la domanda: decide la domanda in sospeso."""
    request = read_request(1, 1, 0, 20)
    response = read_response(1, 1, [1, 0] * 10)
    assert len(request) == len(response) == 8
    sniffer = sn.BusSniffer("modbus", 9600)
    frames = sniffer.feed(1.0, request) + sniffer.feed(1.02, response)
    assert [f["kind"] for f in frames] == ["request", "response"]
    assert frames[1]["values"] == [1, 0] * 10
    assert len([r for r in sniffer.registers() if r["table"] == "coil"]) == 20


def test_diagnostica_e_identificazione():
    sniffer = sn.BusSniffer("modbus", 9600)
    diag = rtu("0A 08 00 00 12 34")
    frames = sniffer.feed(1.0, diag) + sniffer.feed(1.02, diag)
    assert frames[0]["text"] == ("Domanda allo slave 10: diagnostica, sottofunzione 0 (ripeti i dati ricevuti) "
                                 "[FC08: 0x0000 0x1234]")
    assert frames[1]["kind"] == "response"
    ident = rtu("0A 2B 0E 01 00")
    objects = b"".join(bytes((i, len(v))) + v for i, v in enumerate((b"ACME", b"X-100", b"1.2")))
    answer = mb.add_crc(bytes.fromhex("0A 2B 0E 01 01 00 00 03") + objects)
    frames = sniffer.feed(2.0, ident) + sniffer.feed(2.05, answer)
    assert [f["kind"] for f in frames] == ["request", "response"]
    assert "Vendor: ACME" in frames[1]["text"] and "Codice prodotto: X-100" in frames[1]["text"]


def test_limite_dei_frame_tenuti_e_contatori_senza_limite():
    sniffer = sn.BusSniffer("modbus", 115200, max_frames=50)
    t = 0.0
    for i in range(100):
        sniffer.feed(t, read_request(1, 3, i, 1))
        sniffer.feed(t + 0.002, read_response(1, 3, [i]))
        t += 0.01
    frames = sniffer.frames()
    assert len(frames) == 50 and frames[-1]["index"] == 200 and frames[0]["index"] == 151
    assert [f["index"] for f in sniffer.frames(since=195)] == [196, 197, 198, 199, 200]
    assert len(sniffer.frames(since=10)) == 50
    stats = sniffer.stats()
    assert stats["frames"] == 200 and stats["responses"] == 100
    assert stats["slaves"][1]["response_ms_avg"] == pytest.approx(2.0, abs=0.01)
    assert len(sniffer.registers()) == 100


def test_salute_del_bus():
    """Carico: byte al secondo per i bit di ogni carattere, diviso la velocita'."""
    sniffer = sn.BusSniffer("modbus", 9600, "E", 1, rate_window_s=5.0)
    for i in range(100):
        t = i * 0.1
        sniffer.feed(t, read_request(1, 3, 0, 1))
        sniffer.feed(t + 0.02, read_response(1, 3, [5]))
    stats = sniffer.stats()
    # 8 + 7 byte ogni 100 ms = 150 byte/s, 11 bit per byte su 9600 baud
    assert stats["bytes_per_s"] == pytest.approx(150, rel=0.05)
    assert stats["frames_per_s"] == pytest.approx(20, rel=0.05)
    assert stats["bus_load_pct"] == pytest.approx(150 * 11 / 9600 * 100, rel=0.05)
    assert stats["format"] == "8E1" and stats["error_pct"] == 0
    copy = sniffer.stats()
    copy["slaves"][1]["requests"] = -1
    assert sniffer.stats()["slaves"][1]["requests"] == 100


def test_risposta_senza_domanda_vista():
    sniffer = sn.BusSniffer("modbus", 9600)
    frames = sniffer.feed(1.0, read_response(8, 3, [1, 2]))
    assert frames[0]["kind"] == "response" and frames[0]["request"] is None
    assert frames[0]["text"] == "Risposta dello slave 8: 2 registri = 1, 2 (domanda non vista) [FC03: 0x0001 0x0002]"
    assert sniffer.stats()["unmatched"] == 1


def test_risposta_che_non_corrisponde_alla_domanda():
    """Lo slave interrogato risponde con meno registri: e' la sua risposta (niente timeout), ma
    lo si dice e i valori non finiscono nei registri visti."""
    sniffer = sn.BusSniffer("modbus", 9600, response_timeout_s=0.5)
    frames = sniffer.feed(1.0, read_request(4, 3, 10, 10)) + sniffer.feed(1.03, read_response(4, 3, [1, 2, 3, 4]))
    frames += sniffer.tick(3.0)
    assert [f["kind"] for f in frames] == ["request", "response"]
    assert frames[1]["request"] == frames[0]["index"] and frames[1]["response_ms"] is not None
    assert "4 registri = 1, 2, 3, 4 (non corrisponde alla domanda) [FC03" in frames[1]["text"]
    stats = sniffer.stats()
    assert stats["mismatched"] == 1 and stats["timeouts"] == 0 and stats["unmatched"] == 0
    assert sniffer.registers() == []


def test_testi_in_inglese():
    set_language("en")
    frames = sn.BusSniffer("modbus", 9600).feed(1.0, read_request(7, 3, 100, 4))
    assert frames[0]["text"].endswith("[FC03]")


# ----------------------------------------------------------------- MS/TP
def read_property_request(invoke=1):
    return bytes.fromhex(f"01 04 00 05 {invoke:02X} 0C 0C 00 00 00 01 19 55")


def read_property_ack(invoke=1):
    return bytes.fromhex(f"01 00 30 {invoke:02X} 0C 0C 00 00 00 01 19 55 3E 44 41 B4 00 00 3F")


def token_ring_segments(cycles=10, masters=(1, 3, 7), step=0.01):
    """L'anello 1 -> 3 -> 7 -> 1; il 7 cerca un master all'8 (vuoto) e al 9, che risponde una volta."""
    segments, t = [], 0.0
    for cycle in range(cycles):
        for i, master in enumerate(masters):
            nxt = masters[(i + 1) % len(masters)]
            if master == 7:
                segments.append((t, ms.build_frame(ms.POLL_FOR_MASTER, 8, 7)))
                t += step
                if cycle == 3:
                    segments.append((t, ms.build_frame(ms.POLL_FOR_MASTER, 9, 7)))
                    t += step / 2
                    segments.append((t, ms.build_frame(ms.REPLY_TO_POLL_FOR_MASTER, 7, 9)))
                    t += step
            if master == 1 and cycle == 2:
                segments.append((t, ms.build_frame(ms.DATA_EXPECTING_REPLY, 20, 1, read_property_request())))
                t += step
                segments.append((t, ms.build_frame(ms.DATA_NOT_EXPECTING_REPLY, 1, 20, read_property_ack())))
                t += step
            segments.append((t, ms.build_frame(ms.TOKEN, nxt, master)))
            t += step
    return segments


def test_anello_del_token_mstp():
    segments = token_ring_segments()
    sniffer = sn.BusSniffer("mstp", 38400)
    frames = feed_all(sniffer, usb_chunks(segments, 10 / 38400, tick=0.004))
    assert len(frames) == len(segments)
    assert all(f["ok"] for f in frames)
    stats = sniffer.stats()
    ring = stats["mstp"]
    assert ring["ring"] == [1, 3, 7]
    assert ring["masters"] == [1, 3, 7, 9]
    assert ring["slaves"] == [20]
    assert ring["pfm_empty"] == {8: 10}
    assert ring["tokens"] == 30 and ring["polls"] == 11
    assert ring["stations"][20]["replies"] == 1 and ring["stations"][20]["role"] == "slave"
    assert ring["stations"][1]["successor"] == 3
    # un giro normale: PFM + 3 token = 4 passi da 10 ms
    assert ring["token_cycle_ms"] == pytest.approx(40, abs=5)
    assert ring["token_cycle_max_ms"] > ring["token_cycle_ms"]
    texts = [f["text"] for f in frames]
    assert "Il master 1 passa il token al master 3 [MS/TP Token]" in texts
    assert "Il master 7 cerca un master all'indirizzo 8 [MS/TP Poll For Master]" in texts
    data = [f for f in frames if f["kind"] == "data_expecting_reply"][0]
    assert data["text"].startswith("Dati BACnet da 1 a 20, aspetta una risposta: ReadProperty [1]")
    assert "present-value" in data["text"] and "analog-input,1" in data["text"]
    assert data["text"].endswith("[MS/TP BACnet Data Expecting Reply, 13 byte]")
    reply = [f for f in frames if f["kind"] == "data_not_expecting_reply"][0]
    assert "= 22.5" in reply["service"]
    assert "giro del token" in ms.ring_text(ring) and "1 → 3 → 7" in ms.ring_text(ring)
    assert stats["discarded_bytes"] == 0 and stats["crc_errors"] == 0


def test_mstp_errori_crc_e_byte_di_riempimento():
    token = ms.build_frame(ms.TOKEN, 2, 1)
    data = bytearray(ms.build_frame(ms.DATA_NOT_EXPECTING_REPLY, 255, 1, read_property_request()))
    data[12] ^= 0x10                                                   # dati rovinati
    header = bytearray(ms.build_frame(ms.TOKEN, 1, 2))
    header[4] ^= 0x01                                                  # intestazione rovinata
    stream = token + b"\xFF" + bytes(data) + bytes(header) + ms.build_frame(ms.TOKEN, 1, 2) + b"\xFF"
    sniffer = sn.BusSniffer("mstp", 76800)
    frames = feed_all(sniffer, [(0.1, stream)])
    assert [f["kind"] for f in frames] == ["token", "data_not_expecting_reply", "token"]
    assert frames[1]["ok"] is False and frames[1]["tone"] == "error"
    assert frames[1]["text"].startswith("Frame con i dati rovinati (CRC dei dati sbagliato) da 1 a tutti")
    stats = sniffer.stats()
    assert stats["crc_errors"] == 2                                    # dati e intestazione
    assert stats["padding_bytes"] == 2
    assert stats["discarded_bytes"] == 8


def test_mstp_frame_esteso_cobs():
    payload = bytes(range(256)) * 3
    frame = ms.build_frame(ms.EXT_DATA_NOT_EXPECTING_REPLY, 4, 3, payload)
    info = ms.decode(frame)
    assert info["ok"] is True and info["data"] == payload
    assert len(frame) == 8 + info["length"] + 2
    broken = bytearray(frame)
    broken[100] ^= 0x04
    assert ms.decode(bytes(broken))["ok"] is not True
    sniffer = sn.BusSniffer("auto", 115200)
    frames = sniffer.feed(0.1, frame + ms.build_frame(ms.TOKEN, 4, 3))
    assert [f["kind"] for f in frames] == ["ext_data_not_expecting_reply", "token"]
    assert frames[0]["text"].startswith("Dati BACnet estesi da 3 a 4")


def test_modo_automatico_riconosce_i_due_protocolli():
    stream = read_request(85, 3, 0, 1) + read_response(85, 3, [1]) + ms.build_frame(ms.TOKEN, 2, 1)
    frames = sn.BusSniffer("auto", 9600).feed(1.0, stream)
    assert [(f["protocol"], f["kind"]) for f in frames] == [("modbus", "request"), ("modbus", "response"),
                                                            ("mstp", "token")]


# ----------------------------------------------------------------- ricerca di velocita' e formato
def _bits(byte, parity, stopbits):
    bits = [0] + [(byte >> i) & 1 for i in range(8)]
    ones = bin(byte).count("1")
    if parity == "E":
        bits.append(ones % 2)
    elif parity == "O":
        bits.append(1 - ones % 2)
    return bits + [1] * stopbits


class SimulatedLine:
    """La linea come livelli nel tempo, e una UART che la legge con le sue
    impostazioni: campiona a meta' di ogni bit dopo il fronte di discesa del
    bit di start; i byte con parita' o stop sbagliati li consegna lo stesso
    (come fanno pyserial e i driver), poi cerca il fronte di start dopo."""

    def __init__(self, segments, baudrate, parity, stopbits):
        bit = 1 / baudrate
        self.times, self.levels = [], []
        level = 1
        for start, data in segments:
            t = start
            for byte in data:
                for value in _bits(byte, parity, stopbits):
                    if value != level:
                        self.times.append(t)
                        self.levels.append(value)
                        level = value
                    t += bit
        self.end = t

    def level(self, t):
        i = bisect.bisect_right(self.times, t) - 1
        return self.levels[i] if i >= 0 else 1

    def receive(self, baudrate, parity, stopbits):
        bit = 1 / baudrate
        out, t = [], -1.0
        while True:
            i = bisect.bisect_right(self.times, t)
            while i < len(self.times) and self.levels[i] != 0:
                i += 1
            if i >= len(self.times):
                return out
            fall = self.times[i]
            if self.level(fall + bit / 2):                                 # disturbo, non uno start
                t = fall + bit / 2
                continue
            value = sum(self.level(fall + (1.5 + k) * bit) << k for k in range(8))
            stop_at = fall + (9 + (parity != "N") + 0.5) * bit
            out.append((stop_at, value))
            t = stop_at

    def source_factory(self, tick=0.016):
        def factory(baudrate, parity, stopbits):
            chunks = {}
            for t, value in self.receive(baudrate, parity, stopbits):
                chunks.setdefault(math.ceil(t / tick), bytearray()).append(value)
            return sn.FakeSource([(k * tick, bytes(v)) for k, v in sorted(chunks.items())], tail_s=0.5)
        return factory


def modbus_traffic(baudrate, parity, stopbits, seconds=1.2):
    char_s = sn.char_bits(parity, stopbits) / baudrate
    segments, t, i = [], 0.01, 0
    while t < seconds:
        slave = 1 + i % 4
        values = [(i * 37 + k * 1001) & 0xFFFF for k in range(2 + i % 5)]
        cycle, t = poll_cycle(t, slave, i % 50, values, turnaround=0.003, char_s=char_s)
        segments += cycle
        t += 0.015
        i += 1
    return segments


def test_ricerca_velocita_8E1():
    line = SimulatedLine(modbus_traffic(19200, "E", 1), 19200, "E", 1)
    progress = []
    result = sn.detect_line(line.source_factory(), window_s=1.0, on_progress=lambda *a: progress.append(a))
    assert result["result"] == "ok", result["text"]
    assert result["baudrate"] == 19200 and result["parity"] == "E" and result["stopbits"] == 1
    assert result["parity_certain"] is False                     # dispari darebbe gli stessi byte
    assert result["protocol"] == "modbus" and result["confidence"] > 0.9
    assert result["text"].startswith("Linea trovata: 19200 baud, 8E1, Modbus RTU (affidabilità ")
    tried = [(t["baudrate"], t["parity"]) for t in result["trials"]]
    assert tried == [(9600, "N"), (19200, "N"), (19200, "E"), (19200, "O")]
    assert result["trials"][0]["score"] < 0.2
    assert progress[0] == (1, 9, 9600, "N", 1)


def test_ricerca_velocita_8N1_certa():
    line = SimulatedLine(modbus_traffic(38400, "N", 1), 38400, "N", 1)
    result = sn.detect_line(line.source_factory(), window_s=1.0)
    assert result["result"] == "ok", result["text"]
    assert (result["baudrate"], result["parity"], result["parity_certain"]) == (38400, "N", True)
    wrong = [t for t in result["trials"] if t["baudrate"] == 38400 and t["parity"] != "N"]
    assert wrong and all(t["score"] < 0.5 for t in wrong)


def test_ricerca_velocita_mstp():
    segments = token_ring_segments(cycles=30, step=0.004)
    line = SimulatedLine(segments, 115200, "N", 1)
    result = sn.detect_line(line.source_factory(tick=0.004), window_s=1.0)
    assert result["result"] == "ok", result["text"]
    assert (result["baudrate"], result["parity"], result["protocol"]) == (115200, "N", "mstp")


def test_ricerca_senza_traffico_e_traffico_sconosciuto():
    def silent(baudrate, parity, stopbits):
        return sn.FakeSource([(k * 0.02, b"") for k in range(60)], tail_s=0)
    result = sn.detect_line(silent, window_s=1.0)
    assert result["result"] == "no_traffic" and result["text"].startswith("Nessun traffico sulla linea")
    rng = random.Random(9)
    noise = bytes(rng.randrange(256) for _ in range(4000))

    def noisy(baudrate, parity, stopbits):
        return sn.FakeSource([(k * 0.016, noise[k * 30:(k + 1) * 30]) for k in range(130)], tail_s=0)
    result = sn.detect_line(noisy, window_s=1.0)
    assert result["result"] == "unknown" and result["text"].startswith("Traffico non riconosciuto")
    assert len(result["trials"]) == len(sn.AUTOBAUD_BAUDRATES)


def test_ricerca_interrotta():
    line = SimulatedLine(modbus_traffic(9600, "N", 1), 9600, "N", 1)
    stop = threading.Event()
    calls = []

    def progress(step, total, *rest):
        calls.append(step)
        if step == 1:
            stop.set()
    result = sn.detect_line(line.source_factory(), window_s=1.0, should_stop=stop.is_set, on_progress=progress)
    assert result["result"] == "stopped" and calls == [1]


# ----------------------------------------------------------------- thread e sola lettura
def test_thread_si_ferma_pulito_e_non_scrive_mai():
    stream = b""
    for i in range(20):
        stream += read_request(1, 3, i, 1) + read_response(1, 3, [i])

    def endless():
        t = 0.0
        for k in range(0, len(stream), 7):
            t += 0.005
            yield t, stream[k:k + 7]
        while True:
            t += 0.02
            yield t, b""

    source = sn.FakeSource(endless(), delay_s=0.002)
    got, stopped, errors = [], [], []
    done = threading.Event()
    sniffer = sn.BusSniffer("modbus", 9600, on_frames=got.extend, on_error=errors.append,
                            on_stopped=lambda reason: (stopped.append(reason), done.set()))
    sniffer.start(source)
    deadline = time.monotonic() + 5
    while len(got) < 40 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(got) == 40 and sniffer.running
    assert sniffer.stop(timeout=2.0) is True
    assert done.wait(2.0) and stopped == ["stop"] and errors == []
    assert not sniffer.running and source.opened and source.closed
    assert source.written == []                       # mai un byte verso la linea
    got[0]["text"] = "cambiato"
    assert sniffer.frames()[0]["text"] != "cambiato"


def test_ripartenza_ferma_il_thread_vecchio():
    first = sn.FakeSource(((k * 0.02, b"") for k in range(10 ** 9)), delay_s=0.002)
    second = sn.FakeSource([(0.0, read_request(2, 3, 0, 1))], tail_s=0.1, delay_s=0.002)
    stopped = []
    sniffer = sn.BusSniffer("modbus", 9600, on_stopped=stopped.append)
    sniffer.start(first)
    time.sleep(0.05)
    sniffer.start(second)
    deadline = time.monotonic() + 3
    while not (first.closed and second.closed) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert first.closed and second.closed
    assert stopped == ["end"]                          # solo l'ascolto attuale avvisa
    assert first.written == second.written == []


def test_porta_seriale_aperta_in_sola_lettura():
    """La porta vera: RTS e DTR spenti prima di aprire, niente controllo di
    flusso, nessuna scrittura; la sorgente non ha nemmeno un metodo write."""
    class FakeSerial:
        instances = []

        def __init__(self):
            self.is_open = False
            self.writes = []
            self.log = []
            self._data = [read_request(1, 3, 0, 2), b"", read_response(1, 3, [1, 2])]
            FakeSerial.instances.append(self)

        def __setattr__(self, name, value):
            if name in ("rts", "dtr") and self.__dict__.get("is_open"):
                raise AssertionError("RTS/DTR cambiati a porta aperta")
            object.__setattr__(self, name, value)

        def open(self):
            self.log.append(("open", self.rts, self.dtr, self.rtscts, self.dsrdtr, self.xonxoff))
            self.is_open = True

        def read(self, size=1):
            if not self._data:
                return b""
            data = self._data[0][:size]
            self._data[0] = self._data[0][size:]
            if not self._data[0]:
                self._data.pop(0)
            return data

        @property
        def in_waiting(self):
            return len(self._data[0]) if self._data else 0

        def write(self, data):
            self.writes.append(data)

        def close(self):
            self.is_open = False

    source = sn.SerialSource("COM9", 19200, "E", 1, serial_factory=FakeSerial)
    assert not hasattr(source, "write")
    source.open()
    port = FakeSerial.instances[-1]
    assert port.log == [("open", False, False, False, False, False)]
    assert (port.port, port.baudrate, port.parity, port.stopbits, port.bytesize) == ("COM9", 19200, "E", 1, 8)
    sniffer = sn.BusSniffer("modbus", 19200, "E", 1)
    frames = []
    for _ in range(4):
        t, data = source.read()
        frames += sniffer.feed(t, data) if data else sniffer.tick(t)
    source.close()
    assert [f["kind"] for f in frames] == ["request", "response"]
    assert port.writes == [] and not port.is_open


def test_porta_che_non_si_apre():
    class Broken(sn.FakeSource):
        def open(self):
            raise OSError("accesso negato")
    errors, stopped = [], []
    sniffer = sn.BusSniffer(on_error=errors.append, on_stopped=stopped.append)
    sniffer.start(Broken([]))
    assert sniffer.stop(2.0)
    assert errors == ["Porta seriale non aperta: accesso negato"] and stopped == ["error"]


# ----------------------------------------------------------------- CSV
def test_esportazione_csv(tmp_path):
    sniffer = sn.BusSniffer("modbus", 9600)
    sniffer.feed(1.0, read_request(7, 3, 100, 2))
    sniffer.feed(1.03, read_response(7, 3, [12, 34]))
    sniffer.feed(1.1, rtu("07 05 00 03 FF 00"))
    sniffer.feed(1.12, rtu("07 05 00 03 FF 00"))
    frames_path, regs_path = tmp_path / "frame.csv", tmp_path / "registri.csv"
    assert sn.export_frames_csv(frames_path, sniffer.frames()) == 4
    assert sn.export_registers_csv(regs_path, sniffer.registers()) == 3
    raw = frames_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(frames_path.open(encoding="utf-8-sig", newline=""), delimiter=";"))
    assert rows[0][:4] == ["#", "Ora", "Protocollo", "Tipo"]
    assert rows[1][2:8] == ["Modbus RTU", "domanda", "master", "7", "FC03", "ok"]
    assert rows[2][3:6] == ["risposta", "7", "master"] and rows[2][8]
    assert rows[1][10] == read_request(7, 3, 100, 2).hex(" ").upper()
    regs = list(csv.reader(regs_path.open(encoding="utf-8-sig", newline=""), delimiter=";"))
    assert regs[0][0] == "Slave"
    assert regs[1][:7] == ["7", "coil", "3", "1", "", "0", "1"]
    assert regs[2][:7] == ["7", "holding register", "100", "12", "0x000C", "1", "0"]
    assert regs[2][8] == "lettura" and regs[1][8] == "scrittura"
