"""Una cattura di prova (7.4): il traffico di un piccolo impianto, costruito a
mano byte per byte, per lo smoke test, le schermate e le prove della pagina
Cattura senza Npcap e senza rete.

    python tools/cattura_demo.py impianto.pcap

I costruttori (eth, ipv4, tcp, udp, arp, mbap, bvlc...) li usano anche i test.
"""
import os
import socket
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.dissect import LINKTYPE_ETHERNET  # noqa: E402

PC, PLC, ROUTER = "aa:bb:cc:00:00:01", "aa:bb:cc:00:00:02", "aa:bb:cc:00:00:fe"
CONTROLLER = "aa:bb:cc:00:00:03"
BROADCAST = "ff:ff:ff:ff:ff:ff"


def mac(text):
    return bytes(int(x, 16) for x in text.split(":"))


def eth(dst, src, etype, payload):
    return mac(dst) + mac(src) + struct.pack("!H", etype) + payload


def ipv4(src, dst, proto, payload, ttl=64):
    return struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), 1, 0x4000, ttl, proto, 0,
                       socket.inet_aton(src), socket.inet_aton(dst)) + payload


def tcp(sport, dport, payload=b"", flags=0x18):
    return struct.pack("!HHIIBBHHH", sport, dport, 1000, 2000, 5 << 4, flags, 64240, 0, 0) + payload


def udp(sport, dport, payload):
    return struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload


def frame_tcp(src, dst, sport, dport, payload=b"", flags=0x18, smac=PC, dmac=PLC):
    return eth(dmac, smac, 0x0800, ipv4(src, dst, 6, tcp(sport, dport, payload, flags)))


def frame_udp(src, dst, sport, dport, payload, smac=PC, dmac=BROADCAST):
    return eth(dmac, smac, 0x0800, ipv4(src, dst, 17, udp(sport, dport, payload)))


def arp(op, sha, spa, tha, tpa):
    body = (struct.pack("!HHBBH", 1, 0x0800, 6, 4, op) + mac(sha) + socket.inet_aton(spa) + mac(tha)
            + socket.inet_aton(tpa))
    return eth(BROADCAST if op == 1 else tha, sha, 0x0806, body + b"\x00" * 18)     # con il riempimento


def mbap(tid, unit, pdu):
    return struct.pack("!HHHB", tid, 0, len(pdu) + 1, unit) + pdu


def bvlc(function, npdu):
    return struct.pack("!BBH", 0x81, function, 4 + len(npdu)) + npdu


# BACnet: I-Am del device 1001 (vendor 15), Who-Is, ReadProperty e risposta, WriteProperty, errore
I_AM = bvlc(0x0B, bytes.fromhex("0120ffff00ff") + bytes.fromhex("1000c4020003e92205c49100210f"))
WHO_IS = bvlc(0x0B, bytes.fromhex("0120ffff00ff") + bytes.fromhex("1008"))
READ_PROPERTY = bvlc(0x0A, bytes.fromhex("0104") + bytes.fromhex("0005050c0c00000001" "1955"))
READ_ACK = bvlc(0x0A, bytes.fromhex("0100") + bytes.fromhex("30050c0c00000001" "1955" "3e4441ac00003f"))
WRITE_PROPERTY = bvlc(0x0A, bytes.fromhex("0104") + bytes.fromhex("000506" "0f" "0c00800002" "1955" "3e4442480000"
                                                                  "3f" "4908"))
ERROR = bvlc(0x0A, bytes.fromhex("0100") + bytes.fromhex("50060c" "9101" "911f"))


def dns_response():
    question = b"\x07example\x03com\x00" + struct.pack("!HH", 1, 1)
    answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + socket.inet_aton("93.184.216.34")
    return struct.pack("!6H", 0x1234, 0x8180, 1, 1, 0, 0) + question + answer


def dhcp_request(host=b"plc01", client=PLC):
    body = struct.pack("!BBBBIHH", 1, 1, 6, 0, 0xDEADBEEF, 0, 0) + b"\x00" * 16 + mac(client) + b"\x00" * 10
    body += b"\x00" * 192 + struct.pack("!I", 0x63825363)
    body += bytes([53, 1, 3, 50, 4]) + socket.inet_aton("192.168.1.50") + bytes([12, len(host)]) + host + b"\xff"
    return frame_udp("0.0.0.0", "255.255.255.255", 68, 67, body, smac=client)


def client_hello(name=b"update.example.com"):
    sni = struct.pack("!HHHBH", 0, len(name) + 5, len(name) + 3, 0, len(name)) + name
    body = b"\x03\x03" + b"\x11" * 32 + b"\x00" + struct.pack("!H", 2) + b"\x13\x01" + b"\x01\x00"
    body += struct.pack("!H", len(sni)) + sni
    handshake = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"\x16\x03\x01" + struct.pack("!H", len(handshake)) + handshake


def demo_packets(start=1759140000.0):
    """[(istante, byte, lunghezza vera, linktype)]: un giro di traffico di un impianto."""
    frames = [
        arp(1, PC, "192.168.1.10", "00:00:00:00:00:00", "192.168.1.20"),
        arp(2, PLC, "192.168.1.20", PC, "192.168.1.10"),
        frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, flags=0x02),
        frame_tcp("192.168.1.20", "192.168.1.10", 502, 50123, flags=0x12, smac=PLC, dmac=PC),
        frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, flags=0x10),
        frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(1, 1, struct.pack("!BHH", 3, 0, 4))),
        frame_tcp("192.168.1.20", "192.168.1.10", 502, 50123,
                  mbap(1, 1, bytes([3, 8]) + struct.pack("!4H", 2315, 2298, 2307, 500)), smac=PLC, dmac=PC),
        frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(2, 1, struct.pack("!BHH", 3, 500, 2))),
        frame_tcp("192.168.1.20", "192.168.1.10", 502, 50123, mbap(2, 1, bytes([0x83, 2])), smac=PLC, dmac=PC),
        frame_tcp("192.168.1.10", "192.168.1.20", 50123, 502, mbap(3, 1, struct.pack("!BHH", 5, 12, 0xFF00))),
        frame_tcp("192.168.1.20", "192.168.1.10", 502, 50123, mbap(3, 1, struct.pack("!BHH", 5, 12, 0xFF00)),
                  smac=PLC, dmac=PC),
        frame_udp("192.168.1.10", "192.168.1.255", 47808, 47808, WHO_IS),
        frame_udp("192.168.1.30", "192.168.1.255", 47808, 47808, I_AM, smac=CONTROLLER),
        frame_udp("192.168.1.10", "192.168.1.30", 47808, 47808, READ_PROPERTY, dmac=CONTROLLER),
        frame_udp("192.168.1.30", "192.168.1.10", 47808, 47808, READ_ACK, smac=CONTROLLER, dmac=PC),
        frame_udp("192.168.1.10", "192.168.1.30", 47808, 47808, WRITE_PROPERTY, dmac=CONTROLLER),
        frame_udp("192.168.1.30", "192.168.1.10", 47808, 47808, ERROR, smac=CONTROLLER, dmac=PC),
        dhcp_request(),
        frame_udp("192.168.1.1", "192.168.1.10", 53, 53000, dns_response(), smac=ROUTER, dmac=PC),
        eth(PLC, PC, 0x0800, ipv4("192.168.1.10", "192.168.1.20", 1, struct.pack("!BBHHH", 8, 0, 0, 1, 12))),
        eth(PC, PLC, 0x0800, ipv4("192.168.1.20", "192.168.1.10", 1, struct.pack("!BBHHH", 0, 0, 0, 1, 12))),
        eth(ROUTER, PC, 0x0800, ipv4("192.168.1.10", "93.184.216.34", 6, tcp(50200, 443, client_hello()))),
    ]
    return [(start + i * 0.0137, data, len(data), LINKTYPE_ETHERNET) for i, data in enumerate(frames)]


def main():
    from core.capture import write_capture
    path = sys.argv[1] if len(sys.argv) > 1 else "impianto.pcap"
    write_capture(path, demo_packets())
    print(path)


if __name__ == "__main__":
    main()
