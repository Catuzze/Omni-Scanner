"""Motore finto con la stessa interfaccia di ModbusEngine, per la modalità Demo.

Simula un piccolo impianto: un analizzatore di rete (slave 1), un
termostato (slave 2), un I/O remoto (slave 5) e un inverter (slave 17).
I valori evolvono nel tempo, le scritture restano in memoria.
"""
import math
import random
import threading
import time

from core.modbus import (
    ModbusError, ascii_to_registers, copy_stats, float32_to_registers, new_slave_stats, record_stats,
    uint32_to_registers,
)
from core.edizione import DEMO_BRAND
from core.i18n import N_, tr

# Indirizzi che esistono in ogni dispositivo simulato, per tabella (dalla 6.5:
# prima rispondeva qualsiasi indirizzo). Fuori da qui l'eccezione 02, come un
# dispositivo vero: serve alla mappa automatica, che deve trovare i buchi.
DEMO_MAP = {
    1: {"holding": [(0, 49), (100, 109)], "input": [(0, 9)]},
    2: {"holding": [(0, 9)], "input": [(0, 3)]},
    5: {"holding": [(0, 7)], "input": [(0, 7)]},
    17: {"holding": [(0, 19)], "input": [(0, 9)]},
}
DEMO_BITS = 32          # coil e ingressi 0..31 in ogni dispositivo
ABSENT = N_("indirizzo non presente nel dispositivo (eccezione 02 ILLEGAL DATA ADDRESS)")


class DemoEngine:
    SLAVES = {1: N_("Analizzatore di rete"), 2: N_("Termostato ambiente"), 5: N_("I/O remoto 16DI/8DO"), 17: N_("Inverter pompa")}
    # una lettura su cento "non risponde", come su un bus vero; i test che
    # contano su una lettura riuscita lo mettono a 0
    error_rate = 0.01
    # l'inverter (slave 17) disturba la linea: qualche risposta illeggibile,
    # che la Diagnosi linea deve riconoscere (6.5)
    noise_rate = 0.04

    def __init__(self):
        self.connected = False
        self.last_error = None
        self.slave_stats = {}
        self._stats_lock = threading.Lock()
        self._holding = {s: {} for s in self.SLAVES}
        self._coils = {s: {} for s in self.SLAVES}
        self._t0 = time.monotonic()

    # --- statistiche, stessa forma dell'engine reale ---------------------
    def _record(self, slave, ok, category=None, code=None):
        # tempi di risposta simulati: pochi ms, l'inverter un po' di piu'
        elapsed = random.uniform(8, 18) + (25 if slave == 17 else 0) if (ok or category == "modbus") else None
        with self._stats_lock:
            record_stats(self.slave_stats.setdefault(slave, new_slave_stats()), ok, category, code, elapsed)

    def get_slave_stats(self, slave):
        with self._stats_lock:
            st = self.slave_stats.get(slave)
            return copy_stats(st) if st else None

    def all_stats(self):
        with self._stats_lock:
            return {slave: copy_stats(st) for slave, st in self.slave_stats.items()}

    def reset_stats(self):
        with self._stats_lock:
            self.slave_stats = {}

    # --- connessione -----------------------------------------------------
    def connect_tcp(self, ip, port=502, timeout=1):
        time.sleep(0.25)
        self.connected = True
        return True

    def connect_rtu(self, *args, **kwargs):
        time.sleep(0.25)
        self.connected = True
        return True

    def disconnect(self):
        self.connected = False

    def reconnect(self, retries=3, backoff=1.0, *, current=None):
        if current and not current():
            return False
        self.connected = True
        return True

    def set_frame_hook(self, hook):
        """In Demo non passa nulla sulla linea: l'hook esiste solo perché il
        resto dell'app possa trattare i due motori allo stesso modo."""

    # --- richieste -------------------------------------------------------
    def _check(self, slave, flaky=True):
        if not self.connected:
            raise ModbusError("connection", tr("non connesso"))
        time.sleep(random.uniform(0.004, 0.02))
        if slave not in self.SLAVES:
            self._record(slave, False, "timeout")
            raise ModbusError("timeout", tr("il dispositivo non ha risposto entro 1 s (simulato)"))
        if flaky and random.random() < self.error_rate:
            self._record(slave, False, "timeout")
            raise ModbusError("timeout", tr("il dispositivo non ha risposto entro 1 s (simulato)"))
        if flaky and slave == 17 and random.random() < self.noise_rate:
            self._record(slave, False, "crc")
            raise ModbusError("crc", tr("risposta illeggibile: disturbi sulla linea o parametri seriali diversi "
                                     "dal dispositivo (CRC, simulato)"))

    def scan_slave(self, slave):
        return self.probe_slave(slave)["present"]

    def probe_slave(self, slave):
        try:
            self._check(slave, flaky=False)
        except ModbusError:
            return {"present": False, "kind": "none", "code": None, "value": None}
        self._record(slave, True)
        return {"present": True, "kind": "data", "code": None, "value": None}

    def _require(self, slave, table, address, count):
        """Eccezione 02 se la richiesta tocca un indirizzo che il dispositivo non ha."""
        if table in ("coil", "discrete"):
            ok = address + count <= DEMO_BITS
        else:
            ok = any(a <= address and address + count - 1 <= b for a, b in DEMO_MAP[slave][table])
        if not ok:
            self._record(slave, False, "modbus", 2)
            raise ModbusError("modbus", tr(ABSENT), code=2)

    def _live_registers(self, slave):
        t = time.monotonic() - self._t0
        regs = {}
        if slave == 1:
            for i, v in enumerate((230.1 + 1.8 * math.sin(t / 3), 229.4 + 1.5 * math.sin(t / 4 + 1), 231.0 + math.sin(t / 5 + 2))):
                regs.update(zip((i * 2, i * 2 + 1), float32_to_registers(v, "ABCD")))
            regs.update(zip((6, 7), float32_to_registers(12.5 + 3 * math.sin(t / 2), "ABCD")))
            regs.update(zip((8, 9), float32_to_registers(49.98 + 0.03 * math.sin(t), "ABCD")))
            regs.update(zip((10, 11), uint32_to_registers(int(1_254_300 + t * 3), "ABCD")))
            # testi in campi da 16 caratteri, riempiti con zeri, come nei dispositivi veri
            regs.update(zip(range(20, 24), ascii_to_registers("EMD3-400")))       # modello, 20-27
            regs.update(zip(range(28, 33), ascii_to_registers("SN24071523")))     # numero di serie, 28-35
            regs.update({36: 1, 37: 9600, 38: 100, 39: 1})       # indirizzo, baud, rapporto TA, TV
            regs.update({100: 5, 101: 230, 102: 50})
        elif slave == 2:
            regs[0] = int(215 + 10 * math.sin(t / 8))
            regs[1] = 220
            regs[2] = 1
            regs[3] = int(45 + 5 * math.sin(t / 10))
        elif slave == 17:
            regs[0] = int(2500 + 400 * math.sin(t / 6))
            regs[1] = int(1450 * (0.8 + 0.2 * math.sin(t / 6)))
            regs[2] = 0x0007 | (0x0008 if int(t // 4) % 2 else 0)     # stato: bit 3 = allarme
            regs[3] = 0
        return regs

    def _live_inputs(self, slave):
        t = time.monotonic() - self._t0
        if slave == 1:
            regs = {0: 320 + int(3 * math.sin(t / 7))}           # temperatura interna x10
            regs.update(zip((2, 3), uint32_to_registers(int(86_400 + t), "CDAB")))   # secondi di lavoro
            return regs
        if slave == 17:
            return {0: (65536 - 45) if int(t // 6) % 2 else 12}  # coppia: anche negativa
        return {}

    def _registers(self, slave, address, count, table):
        self._check(slave)
        self._require(slave, table, address, count)
        live = self._live_registers(slave) if table == "holding" else self._live_inputs(slave)
        base = self._holding[slave]
        out = []
        for a in range(address, address + count):
            if a in base and table == "holding":
                out.append(base[a])
            elif a in live:
                out.append(live[a] & 0xFFFF)
            else:
                out.append(0)
        self._record(slave, True)
        return out

    def read_table(self, regtype, slave, address, count):
        reader = {"Holding Registers": self.read_holding, "Input Registers": self.read_input,
                  "Coils": self.read_coils, "Discrete Inputs": self.read_discrete_inputs}[regtype]
        return reader(slave, address, count)

    read_table_once = read_table

    def read_holding(self, slave, address, count):
        return self._registers(slave, address, count, "holding")

    def read_input(self, slave, address, count):
        return self._registers(slave, address, count, "input")

    def read_coils(self, slave, address, count):
        self._check(slave)
        self._require(slave, "coil", address, count)
        self._record(slave, True)
        return [self._coils[slave].get(a, int(a % 3 == 0)) for a in range(address, address + count)]

    def read_discrete_inputs(self, slave, address, count):
        self._check(slave)
        self._require(slave, "discrete", address, count)
        self._record(slave, True)
        t = int(time.monotonic() - self._t0)
        return [int((a + t // 2) % 4 == 0) for a in range(address, address + count)]

    def write_register(self, slave, address, value):
        self._check(slave)
        self._require(slave, "holding", address, 1)
        self._holding[slave][address] = value
        self._record(slave, True)
        return True

    def write_registers(self, slave, address, values):
        self._check(slave)
        self._require(slave, "holding", address, len(values))
        for i, v in enumerate(values):
            self._holding[slave][address + i] = v
        self._record(slave, True)
        return True

    def write_coil(self, slave, address, value):
        self._check(slave)
        self._require(slave, "coil", address, 1)
        self._coils[slave][address] = int(bool(value))
        self._record(slave, True)
        return True

    def read_device_identification(self, slave):
        self._check(slave)
        self._record(slave, True)
        # stesse etichette di ModbusEngine.DEVICE_ID_OBJECTS
        return {"Vendor": f"{DEMO_BRAND} Demo Devices", "Codice prodotto": f"DEMO-{slave:03d}",
                "Revisione firmware": "2.4.1", "Modello": tr(self.SLAVES[slave])}
