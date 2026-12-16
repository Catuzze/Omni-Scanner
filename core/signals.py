"""
Generatori di segnale per la simulazione del server Modbus.

Ogni segnale e' un oggetto con un solo metodo: value(t) -> float, dove t sono
i secondi trascorsi dall'avvio della simulazione. Il loop di simulazione in
ModbusServerEngine non sa (e non deve sapere) che forma d'onda sta scrivendo:
gli passa t e scrive quello che torna.

Questo rende banale aggiungere nuove forme d'onda: basta una classe con value().
"""

import csv
import math
import os
import random
import threading
from .i18n import tr


class Signal:
    """Interfaccia comune. label() serve alla GUI per la colonna 'Simulazione'."""

    def value(self, t):
        raise NotImplementedError

    def label(self):
        return self.__class__.__name__


# ==================================================================
# SEGNALI ANALITICI
# ==================================================================

class Constant(Signal):
    """Valore fisso. Utile per 'congelare' un registro senza rimuoverlo."""

    def __init__(self, value):
        self.v = float(value)

    def value(self, t):
        return self.v

    def label(self):
        return f"{tr('Costante')} {self.v:g}"


class Random(Signal):
    """Valore casuale uniforme in [low, high]. Il comportamento storico."""

    def __init__(self, low, high):
        self.low = float(low)
        self.high = float(high)

    def value(self, t):
        return random.uniform(self.low, self.high)

    def label(self):
        return f"Random {self.low:g}..{self.high:g}"


class Sine(Signal):
    """Sinusoide fra low e high, di periodo `period` secondi.

    phase e' in gradi (0..360): comodo per simulare piu' registri sfasati fra
    loro, tipo tre fasi di una linea trifase (0/120/240)."""

    def __init__(self, low, high, period=10.0, phase=0.0):
        self.low = float(low)
        self.high = float(high)
        self.period = max(0.01, float(period))
        self.phase = float(phase)

    def value(self, t):
        mid = (self.high + self.low) / 2
        amp = (self.high - self.low) / 2
        angle = 2 * math.pi * (t / self.period) + math.radians(self.phase)
        return mid + amp * math.sin(angle)

    def label(self):
        return f"{tr('Sinusoide')} {self.low:g}..{self.high:g} T={self.period:g}s"


class Ramp(Signal):
    """Rampa periodica.

    mode="saw":      sale da low a high e ricomincia da low di colpo.
    mode="triangle": sale da low a high e ridiscende (nessun salto).

    La rampa e' il segnale piu' utile per collaudare le soglie di allarme del
    Monitor: attraversa TUTTI i valori del range, quindi prima o poi accende
    qualunque soglia tu abbia messo.
    """

    def __init__(self, low, high, period=10.0, mode="saw"):
        self.low = float(low)
        self.high = float(high)
        self.period = max(0.01, float(period))
        self.mode = mode

    def value(self, t):
        # frazione del periodo corrente, 0.0 -> 1.0
        frac = (t % self.period) / self.period

        if self.mode == "triangle":
            # 0 -> 1 -> 0 nell'arco di un periodo
            frac = 2 * frac if frac < 0.5 else 2 * (1 - frac)

        return self.low + (self.high - self.low) * frac

    def label(self):
        kind = tr("Triangolo") if self.mode == "triangle" else tr("Rampa")
        return f"{kind} {self.low:g}..{self.high:g} T={self.period:g}s"


class Step(Signal):
    """Onda quadra: parte da `high` e ci resta per la frazione `duty` del
    periodo, poi scende a `low` per il resto. duty=0.5 e' l'onda quadra
    simmetrica classica.

    NOTA (correzione di documentazione): la docstring diceva l'esatto contrario
    ("sta a low, poi salta a high"). Il codice e' sempre stato quello giusto —
    value(0) vale `high` — quindi a essere sbagliata era la descrizione, non il
    comportamento: correggiamo il testo e non la formula, cosi' le simulazioni
    gia' configurate continuano a produrre la stessa forma d'onda.

    E' il segnale giusto per verificare che il polling non "perda" transizioni
    veloci: metti period piu' corto dell'intervallo di lettura e guardi cosa
    non vedi."""

    def __init__(self, low, high, period=10.0, duty=0.5):
        self.low = float(low)
        self.high = float(high)
        self.period = max(0.01, float(period))
        self.duty = min(max(float(duty), 0.0), 1.0)

    def value(self, t):
        frac = (t % self.period) / self.period
        return self.high if frac < self.duty else self.low

    def label(self):
        # high per primo: e' il livello da cui l'onda PARTE (vedi docstring).
        # Scritto "low/high" sembrava promettere il contrario.
        return f"{tr('Gradino')} {self.high:g}/{self.low:g} T={self.period:g}s duty={self.duty:.0%}"


class Noisy(Signal):
    """Decoratore: aggiunge rumore gaussiano a un altro segnale.

    Una sinusoide perfetta non esiste in campo. Questo rende la simulazione
    molto piu' realistica per provare filtri, medie mobili e isteresi delle
    soglie:  Noisy(Sine(0, 100, period=20), sigma=2)
    """

    def __init__(self, inner, sigma=1.0):
        self.inner = inner
        self.sigma = float(sigma)

    def value(self, t):
        return self.inner.value(t) + random.gauss(0.0, self.sigma)

    def label(self):
        return f"{self.inner.label()} + {tr('rumore')} σ={self.sigma:g}"


# ==================================================================
# REPLAY DA CSV
# ==================================================================

class CsvReplay(Signal):
    """
    Riproduce una colonna di un CSV come se fosse un segnale live.

    Due modalita', decise da `time_column`:

    - time_column=None: i campioni sono equispaziati di `dt` secondi. Semplice,
      va bene per dati campionati regolarmente.

    - time_column="ts": si usa la colonna dei tempi (in secondi, relativi o
      assoluti — viene sottratto il primo valore). Serve per dati con campioni
      irregolari, es. un log esportato dal Monitor di questa stessa app.

    Il valore fra due campioni viene interpolato linearmente: senza, un replay
    con dt=1s letto ogni 200 ms produrrebbe una scalinata invece della curva
    originale.

    loop=True riparte da capo alla fine (default). loop=False tiene l'ultimo
    valore per sempre.

    NOTA sul loop (comportamento voluto, non un difetto): il rientro da capo e'
    uno SCALINO, non una curva. Il tempo viene riportato con t % duration,
    quindi si passa dall'ultimo campione al primo di colpo, senza interpolare
    fra i due. E' la cosa giusta per un log registrato (l'ultimo valore e il
    primo non hanno alcun motivo di raccordarsi) ed e' invece visibile come un
    gradino se il CSV contiene un ciclo naturalmente chiuso. Se ti serve un
    replay senza scalino, ripeti il primo campione in fondo al file: il
    raccordo lo fa l'interpolazione normale, e non serve un'opzione in piu'.
    """

    # Cache dei CSV gia' letti: (file, colonna) -> (times, values).
    #
    # PERFORMANCE/MEMORIA: ogni riga del Server costruisce il PROPRIO segnale,
    # quindi puntare otto righe sullo stesso CSV significava leggerlo e
    # parsarlo otto volte e tenerne otto copie in RAM — su un log da 100k
    # campioni non e' piu' un dettaglio. I campioni sono immutabili una volta
    # letti (tuple, non liste, cosi' resta vero anche per sbaglio) e possono
    # tranquillamente essere condivisi: quello che NON si puo' condividere e'
    # il cursore di ricerca, che infatti resta per-istanza.
    #
    # La chiave include mtime e dimensione del file: se il CSV cambia sul disco
    # la voce non viene riusata, che e' il comportamento che si aspetta chi sta
    # rigenerando il file e riavvia la simulazione.
    _cache = {}
    _cache_lock = threading.Lock()

    @classmethod
    def clear_cache(cls):
        """Svuota la cache dei CSV letti. Non serve all'uso normale: c'e' per
        i test e per chi volesse liberare memoria a mano."""

        with cls._cache_lock:
            cls._cache.clear()

    @classmethod
    def _cache_key(cls, path, column, time_column, dt):

        try:
            stat = os.stat(path)
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None   # niente stat: non mettiamo in cache (chiave unica)

        return (os.path.abspath(path), column, time_column, dt, stamp)

    @classmethod
    def _sniff_delimiter(cls, path):
        """
        Indovina il separatore di colonna dall'intestazione.

        BUGFIX (CSV europei rifiutati): il DictReader veniva costruito con il
        delimitatore di default, la virgola. Ma un CSV esportato da un Excel
        italiano (o tedesco, o francese) usa il PUNTO E VIRGOLA, proprio perche'
        la virgola gli serve come separatore decimale. Su un file cosi' l'intera
        riga di intestazione veniva letta come UNA colonna di nome "ts;v", e il
        replay si rifiutava di partire dicendo che la colonna richiesta non
        esiste — mentre era li'.

        Il sintomo era tanto piu' curioso perche' il parsing dei valori la
        virgola decimale la tollerava gia' (vedi raw.replace(",", ".") piu'
        sotto): l'intenzione di reggere i dati europei c'era, ma non poteva mai
        entrare in funzione perche' il file non superava la riga prima.

        Niente csv.Sniffer: su file con una colonna sola o intestazioni strane
        e' capriccioso e solleva. Qui si contano i candidati nell'intestazione e
        si prende il piu' frequente, con la virgola come ripiego — che e' il
        comportamento di prima, quindi nessun file oggi funzionante cambia
        interpretazione.
        """

        try:
            with open(path, newline="", encoding="utf-8-sig") as fh:
                header = fh.readline()
        except OSError:
            return ","

        migliore = max((",", ";", "\t"), key=header.count)

        return migliore if header.count(migliore) > 0 else ","

    def __init__(self, path, column, time_column=None, dt=1.0, loop=True):

        self.path = path
        self.column = column
        self.loop = loop

        key = self._cache_key(path, column, time_column, dt)

        with self._cache_lock:
            cached = self._cache.get(key)

        if cached is not None:
            self.times, self.values = cached
            self.duration = self.times[-1] if len(self.times) > 1 else dt
            self._cursor = 0
            return

        times = []
        values = []

        delimiter = self._sniff_delimiter(path)

        with open(path, newline="", encoding="utf-8-sig") as fh:

            reader = csv.DictReader(fh, delimiter=delimiter)

            if reader.fieldnames is None:
                raise ValueError(tr("{0}: CSV vuoto o senza intestazione").format(path))

            if column not in reader.fieldnames:
                raise ValueError(tr("{0}: colonna '{1}' assente. Colonne disponibili: {2}").format(
                    path, column, ", ".join(reader.fieldnames)))

            if time_column is not None and time_column not in reader.fieldnames:
                raise ValueError(tr("{0}: colonna tempo '{1}' assente. Colonne disponibili: {2}").format(
                    path, time_column, ", ".join(reader.fieldnames)))

            for i, row in enumerate(reader):

                raw = (row.get(column) or "").strip()

                if not raw:
                    continue  # celle vuote: saltate, non valgono 0

                try:
                    v = float(raw.replace(",", "."))  # tollera la virgola decimale
                except ValueError:
                    continue  # righe non numeriche (unita' di misura, note...): ignorate

                if time_column is None:
                    times.append(i * dt)
                else:
                    try:
                        # stessa tolleranza della colonna valori: se il file e'
                        # europeo lo e' in TUTTE le sue colonne, timestamp
                        # compresi (0,5 s e' un tempo perfettamente normale).
                        raw_time = (row[time_column] or "").strip()
                        times.append(float(raw_time.replace(",", ".")))
                    except ValueError:
                        continue

                values.append(v)

        if not values:
            raise ValueError(tr("{0}: nessun valore numerico nella colonna '{1}'").format(path, column))

        # tempi relativi al primo campione: cosi' il replay parte sempre da t=0
        # anche se il CSV contiene timestamp assoluti (epoch).
        t0 = times[0]
        self.times = tuple(t - t0 for t in times)
        self.values = tuple(values)
        self.duration = self.times[-1] if len(self.times) > 1 else dt
        self._cursor = 0  # ricerca del campione: parte da dove eravamo (vedi sotto)

        # In cache solo se abbiamo potuto leggere lo stat del file: senza, non
        # sapremmo accorgerci che il CSV e' cambiato (vedi _cache_key).
        if key[-1] is not None:
            with self._cache_lock:
                self._cache[key] = (self.times, self.values)

    def value(self, t):

        if len(self.values) == 1:
            return self.values[0]

        if self.loop and self.duration > 0:
            t = t % self.duration
        elif t >= self.times[-1]:
            return self.values[-1]

        if t <= 0:
            return self.values[0]

        # PERFORMANCE: il tempo avanza sempre (o riparte da 0 col loop), quindi
        # una ricerca lineare che RIPARTE DA DOVE ERAVAMO e' O(1) ammortizzato.
        # Una bisezione sarebbe O(log n), ma con un CSV da 100k righe letto 10
        # volte al secondo anche una lineare da zero costerebbe caro senza motivo.
        if self.times[self._cursor] > t:
            self._cursor = 0

        while (self._cursor + 1 < len(self.times)
               and self.times[self._cursor + 1] <= t):
            self._cursor += 1

        i = self._cursor

        if i + 1 >= len(self.times):
            return self.values[-1]

        t0, t1 = self.times[i], self.times[i + 1]
        v0, v1 = self.values[i], self.values[i + 1]

        if t1 == t0:
            return v1

        # interpolazione lineare fra i due campioni che circondano t
        return v0 + (v1 - v0) * (t - t0) / (t1 - t0)

    def label(self):
        import os
        return f"CSV {os.path.basename(self.path)}:{self.column} ({len(self.values)} pt)"


# ==================================================================
# FABBRICA (usata dalla GUI: dal nome della forma d'onda all'oggetto)
# ==================================================================

SIGNAL_KINDS = ["Random", "Sinusoide", "Rampa", "Triangolo", "Gradino", "Costante", "CSV"]


def make_signal(kind, low=0, high=100, period=10.0, phase=0.0, duty=0.5,
                noise=0.0, csv_path=None, csv_column=None, csv_time_column=None,
                csv_dt=1.0, csv_loop=True):
    """Costruisce un Signal dal nome mostrato nella combobox della GUI."""

    if kind == "Random":
        sig = Random(low, high)
    elif kind == "Sinusoide":
        sig = Sine(low, high, period, phase)
    elif kind == "Rampa":
        sig = Ramp(low, high, period, mode="saw")
    elif kind == "Triangolo":
        sig = Ramp(low, high, period, mode="triangle")
    elif kind == "Gradino":
        sig = Step(low, high, period, duty)
    elif kind == "Costante":
        sig = Constant(low)
    elif kind == "CSV":
        if not csv_path or not csv_column:
            raise ValueError(tr("Replay CSV: file e colonna sono obbligatori"))
        sig = CsvReplay(csv_path, csv_column, csv_time_column, csv_dt, csv_loop)
    else:
        raise ValueError(tr("Forma d'onda sconosciuta: {0}").format(kind))

    if noise:
        sig = Noisy(sig, noise)

    return sig
