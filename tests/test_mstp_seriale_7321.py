"""7.32.1: BACnet MS/TP su una seriale vera. Il bus in memoria degli altri test consegna i frame
subito e non vedeva l'attesa di pyserial, che con read(n) aspetta tutti i byte o tutto il tempo."""
import os
import sys
import threading
import time

import pytest

solo_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="pseudo-terminali di Linux")


class SlowPort:
    """pyserial: read(n) torna solo con n byte o a tempo scaduto."""
    def __init__(self):
        self.data, self.timeout, self.waited = b"", 0, 0.0

    @property
    def in_waiting(self):
        return len(self.data)

    def read(self, size):
        if len(self.data) < size:
            self.waited += self.timeout
        out, self.data = self.data[:size], self.data[size:]
        return out

    def write(self, data):
        self.sent = time.monotonic()

    def flush(self):
        pass


def test_mstp_legge_appena_arriva_un_frame(monkeypatch):
    """fino alla 7.32.0 la lettura aspettava tutto il tempo a disposizione anche con il frame gia' arrivato,
    e su una seriale vera (Windows compreso) il token si perdeva."""
    import serial
    from core import bacnet_mstp
    port = SlowPort()
    monkeypatch.setattr(serial, "Serial", lambda **k: port)
    line = bacnet_mstp.SerialLine("COM9", 9600)
    port.data = b"\x55\xff\x00\x01\x07\x00\x00\x00"
    assert line.read(512, 0.5) == b"\x55\xff\x00\x01\x07\x00\x00\x00" and port.waited == 0
    heard = time.monotonic()
    line.write(b"x")
    assert port.sent - heard >= 0.8 * 40 / 9600              # T_turnaround: 40 bit di silenzio
    assert line.read(512, 0.5) == b"" and port.waited == 0.5


@solo_linux
def test_mstp_fra_due_porte_seriali_vere():
    """Due nodi su una coppia di pseudo-terminali: il token gira."""
    import pty
    import tty
    from core import bacnet_mstp
    m1, s1 = pty.openpty()
    m2, s2 = pty.openpty()
    for fd in (m1, s1, m2, s2):
        tty.setraw(fd)
    stop = threading.Event()

    def cable(source, target):
        import select
        while not stop.is_set():
            if select.select([source], [], [], 0.1)[0]:
                os.write(target, os.read(source, 4096))
    cables = [threading.Thread(target=cable, args=pair, daemon=True) for pair in ((m1, m2), (m2, m1))]
    for thread in cables:
        thread.start()
    a, b = (bacnet_mstp.MstpNode(bacnet_mstp.SerialLine(os.ttyname(fd), 38400), mac, max_master=8)
            for fd, mac in ((s1, 1), (s2, 5)))
    try:
        b.start()
        a.start()
        end = time.monotonic() + 15
        while time.monotonic() < end and min(a.stats["tokens"], b.stats["tokens"]) < 20:
            time.sleep(0.05)
        assert a.stats["tokens"] >= 20 and b.stats["tokens"] >= 20, (a.stats, b.stats)
    finally:
        a.stop()
        b.stop()
        stop.set()
        for thread in cables:
            thread.join(2)
        for fd in (m1, s1, m2, s2):
            os.close(fd)
