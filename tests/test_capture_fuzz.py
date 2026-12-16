"""Revisione 7.18.4: pacchetti troncati e rovinati per ogni protocollo che la cattura riconosce.
La cattura gira sulla rete vera, dove arrivano anche pacchetti corrotti o fatti apposta: la
dissezione non deve mai sollevare (il thread della cattura si fermerebbe)."""
import random
import struct

import pytest

from core.dissect import dissect
from tests.test_capture import I_AM, PC, PLC, WHO_IS, arp, frame_tcp, frame_udp, mbap

FRAMES = [
    arp(1, PC, "192.168.1.10", "00:00:00:00:00:00", "192.168.1.20"),
    frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(7, 1, struct.pack("!BHH", 3, 0, 10))),
    frame_udp("192.168.1.30", "192.168.1.255", 47808, 47808, I_AM, smac=PLC),
    frame_udp("192.168.1.10", "192.168.1.255", 47808, 47808, WHO_IS),
    # DNS con un puntatore di compressione che punta a se stesso
    frame_udp("192.168.1.1", "192.168.1.10", 53, 40000,
              b"\x12\x34\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00\xc0\x0c\x00\x01\x00\x01"),
    # BACnet con un tag di lunghezza enorme e un NPDU che dichiara piu' di quanto c'e'
    frame_udp("192.168.1.30", "192.168.1.255", 47808, 47808, b"\x81\x0b\x00\x0c\x01\x20\xff\xff\xff\xff\xff"),
]


@pytest.mark.parametrize("index", range(len(FRAMES)))
def test_ogni_troncamento_non_solleva(index):
    data = FRAMES[index]
    for size in range(len(data) + 1):
        packet = dissect(data[:size], detail=True)
        assert packet.protocol


@pytest.mark.parametrize("index", range(len(FRAMES)))
def test_byte_rovinati_non_sollevano(index):
    rnd = random.Random(7184 + index)
    data = bytearray(FRAMES[index])
    for _ in range(400):
        broken = bytearray(data)
        for _ in range(rnd.randint(1, 6)):
            broken[rnd.randrange(len(broken))] = rnd.randrange(256)
        packet = dissect(bytes(broken), detail=True)
        assert packet.protocol
