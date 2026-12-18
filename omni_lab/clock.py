"""Orologi del banco: monotono per il servizio, fittizio per le prove deterministiche."""
import threading
import time


class MonotonicClock:
    """Secondi monotoni (time.monotonic): non salta con il cambio d'ora del PC."""

    def now(self) -> float:
        return time.monotonic()


class FakeClock:
    """Orologio delle prove: il tempo avanza solo con advance()."""

    def __init__(self, start: float = 1000.0):
        self._now = float(start)
        self._lock = threading.Lock()

    def now(self) -> float:
        with self._lock:
            return self._now

    def advance(self, seconds: float) -> float:
        if seconds < 0:
            raise ValueError("il tempo non torna indietro")
        with self._lock:
            self._now += float(seconds)
            return self._now
