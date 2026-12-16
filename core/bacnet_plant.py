"""L'impianto dietro i dispositivi simulati (7.16).

Fino alla 7.15 gli ingressi dei profili seguivano curve fisse e le uscite restavano come le
scriveva un client: si poteva provare un supervisore solo in lettura. Qui c'e' il legame fra
comandi e misure, con l'inerzia di un impianto vero:

- Regolatore ambiente: la temperatura va verso il setpoint attivo (Comfort o Economy, secondo
  il modo e l'orario di occupazione); la valvola del radiatore si apre se fa freddo; con la
  finestra aperta la temperatura scende e la valvola chiude; la CO2 sale con la presenza;
- Centrale termica: la stagione accende pompa e bruciatore; la valvola miscelatrice porta la
  mandata sulla curva climatica (dalla temperatura esterna); con il blocco il bruciatore si
  spegne e la mandata scende; con la pompa ferma l'acqua non circola;
- Fan coil: la valvola segue il setpoint, la velocita' decide quanto in fretta ci si arriva;
- Contatore energia: l'energia e' l'integrale della potenza, la corrente viene da potenza,
  tensione e fattore di potenza;
- Luci di piano: ogni luce segue la presenza della sua zona, con 30 s di ritardo allo
  spegnimento.

La regolazione scrive il relinquish-default delle uscite comandabili (il valore "in
automatico"): un client che scrive con una priorita' vince, rilasciando si torna
all'automatico. Il modello legge le misure dai sensori: un sensore forzato (fuori servizio e
scritto da un client), bloccato o in guasto inganna la regolazione come in un impianto vero.

Comando e stato reale: alcune uscite hanno il loro feedback-value (pompa in marcia, bruciatore
acceso, valvola aperta), che arriva dopo la corsa dell'attuatore; se non arriva entro il
time-delay scatta l'allarme "comando non eseguito" (algoritmo COMMAND_FAILURE, che BACpypes3
dichiara ma non fa).
"""
import math

from bacpypes3.basetypes import (
    BinaryPV, EventState, NotificationParameters, NotificationParametersCommandFailure,
)
from bacpypes3.constructeddata import Any as AnyValue
from bacpypes3.local.binary import BinaryOutputObject, BinaryOutputObjectIR
from bacpypes3.local.event import CommandFailureEventAlgorithm

from .i18n import N_


# ------------------------------------------------------------------ comando non eseguito
class CommandFailureAlgorithm(CommandFailureEventAlgorithm):
    """Clausola 13.3.4: OFFNORMAL quando present-value e feedback-value restano diversi per
    time-delay, di nuovo NORMAL quando tornano uguali (il ritardo lo applica la classe base)."""

    def execute(self):
        differ = str(self.pMonitoredValue) != str(self.pFeedbackValue)
        if self._current_state == EventState.normal and differ:
            self.state_transition(EventState.offnormal)
        elif self._current_state == EventState.offnormal and not differ:
            self.state_transition(EventState.normal)
        else:
            self.state_transition(None)

    def event_notification_parameters(self):
        return NotificationParameters(commandFailure=NotificationParametersCommandFailure(
            commandValue=AnyValue(BinaryPV(str(self.pMonitoredValue))), statusFlags=self.pStatusFlags,
            feedbackValue=AnyValue(BinaryPV(str(self.pFeedbackValue)))))


class FeedbackBinaryOutput(BinaryOutputObjectIR):
    """Uscita binaria con feedback-value e allarme "comando non eseguito". Salta l'__init__ di
    BinaryOutputObjectIR, che legherebbe anche l'algoritmo di BACpypes3 (non implementato)."""

    def __init__(self, **kwargs):
        BinaryOutputObject.__init__(self, **kwargs)
        self._event_algorithm = CommandFailureAlgorithm(None, self)


# ------------------------------------------------------------------ guasti e blocchi (7.16)
def rounded(obj, value):
    """7.17: un valore analogico come lo darebbe un sensore vero, con le cifre dell'incremento COV
    (almeno una, al massimo tre): 1.81 bar e non 1.805903."""
    try:
        step = float(getattr(obj, "covIncrement", None) or 0)
    except (AttributeError, TypeError, ValueError):
        step = 0.0
    places = min(3, max(1, math.ceil(-math.log10(step) - 1e-9))) if 0 < step < 1 else 1
    return round(value, places)


def held(obj):
    """Il simulatore non deve muoverlo: fuori servizio (lo scrive il client), bloccato o in guasto."""
    return bool(getattr(obj, "outOfService", False) or getattr(obj, "_frozen", False) or faulty(obj))


def faulty(obj):
    reliability = getattr(obj, "reliability", None)
    return reliability is not None and str(reliability) not in ("no-fault-detected", "noFaultDetected")


def _clamp(value, low, high):
    return max(low, min(high, value))


def _toward(value, target, dt, tau):
    """Un passo di un sistema del primo ordine (costante di tempo tau, in secondi)."""
    return value + (target - value) * min(1.0, dt / tau)


# ------------------------------------------------------------------ il modello
class Plant:
    """L'impianto di un dispositivo simulato. `driven`: gli ingressi che muove il modello (il
    segnale del profilo per loro vale solo per lo storico dei registri e il valore iniziale)."""

    driven = ()

    def __init__(self, objects):
        self.objects = {(str(o.objectIdentifier[0]), int(o.objectIdentifier[1])): o for o, _ in objects}
        self.driven_ids = {id(self.objects[key]) for key in self.driven if key in self.objects}
        self.outputs = [o for (kind, _), o in self.objects.items() if kind == "binary-output"]
        for obj in self.outputs:
            obj._actual = self.on(obj)                  # lo stato vero dell'attuatore
            obj._pending = None
        self.t = 0.0
        self.init()

    def init(self):
        pass

    def update(self, t, dt):
        raise NotImplementedError

    def step(self, t, dt):
        self.t = t
        for obj in self.outputs:
            self._follow(obj, t)
        self.update(t, dt)

    # --- lettura
    def obj(self, kind, number):
        return self.objects.get((kind, number))

    @staticmethod
    def num(obj, default=0.0):
        try:
            value = float(obj.presentValue)
        except (AttributeError, TypeError, ValueError):
            return default
        return value if math.isfinite(value) else default

    @staticmethod
    def on(obj):
        return obj is not None and str(obj.presentValue) == "active"

    @staticmethod
    def commanded(obj):
        """Un client lo comanda con una priorita' (non e' in automatico)."""
        priority = getattr(obj, "currentCommandPriority", None)
        return priority is not None and getattr(priority, "_choice", None) not in (None, "null")

    @staticmethod
    def state(obj, default=1):
        try:
            return int(obj.presentValue)
        except (AttributeError, TypeError, ValueError):
            return default

    # --- scrittura
    @staticmethod
    def measure(obj, value):
        """Il sensore misura: il nuovo valore, se il sensore non e' bloccato, in guasto o forzato."""
        if obj is None or held(obj):
            return
        if isinstance(value, bool):
            value = "active" if value else "inactive"
        elif isinstance(value, float):
            value = rounded(obj, value)
        if str(obj.presentValue) != str(value):
            obj.presentValue = value

    @classmethod
    def automatic(cls, obj, value):
        """La regolazione: il valore "a riposo" di un'uscita comandabile (vince chi scrive con una priorita')."""
        if obj is None or getattr(obj, "_frozen", False):
            return
        if isinstance(value, bool):
            value = "active" if value else "inactive"
        changed = str(obj.relinquishDefault) != str(value)
        if changed:
            obj.relinquishDefault = value
        # anche all'avvio, quando il valore iniziale del profilo non e' quello dell'automatico
        if changed or (not cls.commanded(obj) and str(obj.presentValue) != str(obj.relinquishDefault)):
            obj.recalculating()

    def allowed(self, obj):
        """L'uscita puo' andare in ON? Il modello lo nega per esempio al bruciatore in blocco."""
        return True

    def actual(self, obj):
        """Lo stato vero di un'uscita binaria (dopo la corsa, bloccata o no)."""
        return bool(getattr(obj, "_actual", False)) if obj is not None else False

    def position(self, obj, default=0.0):
        """La posizione vera di un'uscita analogica: ferma dov'era se l'attuatore e' bloccato."""
        if obj is None:
            return default
        if not getattr(obj, "_frozen", False) or not hasattr(obj, "_position"):
            obj._position = self.num(obj, default)
        return obj._position

    def _follow(self, obj, t):
        """L'attuatore segue il comando dopo la sua corsa; il feedback-value dice dove e'."""
        target = self.on(obj) and self.allowed(obj)
        if getattr(obj, "_frozen", False):
            target = obj._actual                     # attuatore bloccato: non si muove
        if target == obj._actual:
            obj._pending = None
        else:
            if obj._pending is None or obj._pending[0] != target:
                obj._pending = (target, t)
            if t - obj._pending[1] >= float(getattr(obj, "_travel", 0.0)):
                obj._actual, obj._pending = target, None
        if getattr(obj, "feedbackValue", None) is not None:
            feedback = "active" if obj._actual else "inactive"
            if str(obj.feedbackValue) != feedback:
                obj.feedbackValue = feedback


class RoomPlant(Plant):
    """Regolatore ambiente. Modo: 1 Spento, 2 Comfort, 3 Economy, 4 Antigelo; in Comfort fuori
    dall'orario di occupazione (MSV 2: 1 Occupato) vale il setpoint economy."""

    driven = (("analog-input", 1), ("analog-input", 3))
    HYSTERESIS = 0.3
    FROST = 7.0

    def init(self):
        self.temp = self.num(self.obj("analog-input", 1), 21.0)
        self.co2 = self.num(self.obj("analog-input", 3), 600.0)

    def setpoint(self):
        mode = self.state(self.obj("multi-state-value", 1), 2)
        comfort = self.num(self.obj("analog-value", 1), 21.0)
        economy = self.num(self.obj("analog-value", 2), 18.0)
        if mode == 1:
            return None
        if mode == 2:
            occupied = self.state(self.obj("multi-state-value", 2), 1) == 1
            return comfort if occupied else economy
        if mode == 3:
            return economy
        return self.FROST

    def update(self, t, dt):
        sensor, valve = self.obj("analog-input", 1), self.obj("binary-output", 1)
        window = self.on(self.obj("binary-input", 1))
        people = self.on(self.obj("binary-value", 1))
        sp = self.setpoint()
        measured = self.num(sensor, self.temp)
        if sp is None or window:
            want = False
        elif measured < sp - self.HYSTERESIS:
            want = True
        elif measured > sp + self.HYSTERESIS:
            want = False
        else:
            want = valve is not None and str(valve.relinquishDefault) == "active"
        self.automatic(valve, want)
        heating = self.actual(valve)
        target = (27.0 if heating else 15.0) - (6.0 if window else 0.0)
        tau = 400.0
        self.temp = _toward(self.temp, target, dt, tau)
        self.measure(sensor, self.temp + 0.04 * math.sin(t / 37.0))
        target, tau = (1050.0 if people else 420.0), 360.0
        if window:
            target, tau = 420.0, 120.0
        self.co2 = _toward(self.co2, target, dt, tau)
        self.measure(self.obj("analog-input", 3), self.co2)


class BoilerPlant(Plant):
    """Centrale termica. Stagione: 1 Spento, 2 Inverno, 3 Estate; in inverno pompa e bruciatore
    in automatico accesi. Curva climatica: mandata = 42 + 1,4 x (20 - esterna)."""

    driven = (("analog-input", 1), ("analog-input", 2))

    def init(self):
        self.flow = self.num(self.obj("analog-input", 1), 60.0)
        self.ret = self.num(self.obj("analog-input", 2), 50.0)
        self.boiler = 78.0
        self.integral = self.num(self.obj("analog-output", 1), 35.0)

    def allowed(self, obj):
        if obj is self.obj("binary-output", 2):
            return not self.on(self.obj("binary-input", 1))      # bruciatore in blocco
        return True

    @staticmethod
    def curve(outside):
        return _clamp(42.0 + 1.4 * (20.0 - outside), 30.0, 75.0)

    def update(self, t, dt):
        winter = self.state(self.obj("multi-state-value", 1), 2) == 2
        pump_out, burner_out, valve_out = (self.obj("binary-output", 1), self.obj("binary-output", 2),
                                           self.obj("analog-output", 1))
        self.automatic(pump_out, winter)
        self.automatic(burner_out, winter)
        pump, burner = self.actual(pump_out), self.actual(burner_out)
        outside = self.num(self.obj("analog-input", 3), 6.0)
        error = self.curve(outside) - self.num(self.obj("analog-input", 1), self.flow)
        if self.commanded(valve_out):
            # la valvola la tiene un client: la regolazione riparte da li' quando la rilascia
            self.integral = _clamp(self.num(valve_out) - 2.0 * error, 0.0, 100.0)
        elif winter and pump:
            self.integral = _clamp(self.integral + 0.03 * error * dt, 0.0, 100.0)
            self.automatic(valve_out, round(_clamp(self.integral + 2.0 * error, 0.0, 100.0), 1))
        else:
            self.automatic(valve_out, 0.0)
        opening = _clamp(self.position(valve_out), 0.0, 100.0) / 100.0
        self.boiler = _toward(self.boiler, 80.0, dt, 240.0) if burner else _toward(self.boiler, 20.0, dt, 1500.0)
        if pump:
            mixed = self.ret + opening * (self.boiler - self.ret)
            self.flow = _toward(self.flow, mixed, dt, 60.0)
            drop = _clamp(0.9 * (20.0 - outside), 4.0, 20.0)
            self.ret = _toward(self.ret, max(20.0, self.flow - drop), dt, 300.0)
        else:
            self.flow = _toward(self.flow, 25.0, dt, 600.0)
            self.ret = _toward(self.ret, 25.0, dt, 900.0)
        self.measure(self.obj("analog-input", 1), self.flow)
        self.measure(self.obj("analog-input", 2), self.ret)


class FanCoilPlant(Plant):
    """Fan coil. Velocita': 1 Spento, 2 Bassa, 3 Media, 4 Alta."""

    driven = (("analog-input", 1),)
    HYSTERESIS = 0.3
    TAU = {2: 500.0, 3: 300.0, 4: 180.0}

    def init(self):
        self.temp = self.num(self.obj("analog-input", 1), 22.0)

    def update(self, t, dt):
        sensor, valve = self.obj("analog-input", 1), self.obj("binary-output", 1)
        speed = self.state(self.obj("multi-state-value", 1), 3)
        sp = self.num(self.obj("analog-value", 1), 22.0)
        measured = self.num(sensor, self.temp)
        if speed <= 1:
            want = False
        elif measured < sp - self.HYSTERESIS:
            want = True
        elif measured > sp + self.HYSTERESIS:
            want = False
        else:
            want = valve is not None and str(valve.relinquishDefault) == "active"
        self.automatic(valve, want)
        if self.actual(valve) and speed > 1:
            self.temp = _toward(self.temp, 30.0, dt, self.TAU.get(speed, 300.0))
        else:
            self.temp = _toward(self.temp, 18.0, dt, 900.0)
        self.measure(sensor, self.temp + 0.03 * math.sin(t / 23.0))


class MeterPlant(Plant):
    """Contatore energia: energia = integrale della potenza; corrente da potenza, tensione e
    fattore di potenza (trifase equilibrato)."""

    driven = (("analog-input", 2), ("analog-input", 4))

    def init(self):
        self.energy = self.num(self.obj("analog-input", 2), 0.0)

    def update(self, t, dt):
        power = self.num(self.obj("analog-input", 1), 0.0)
        self.energy += max(0.0, power) * dt / 3600.0
        self.measure(self.obj("analog-input", 2), self.energy)
        volts = self.num(self.obj("analog-input", 3), 230.0) or 230.0
        factor = self.num(self.obj("analog-input", 6), 0.93) or 0.93
        self.measure(self.obj("analog-input", 4), max(0.0, power) * 1000.0 / (3.0 * volts * factor))


class LightsPlant(Plant):
    """Luci di piano: la luce n segue la presenza n, e resta accesa 30 s dopo l'ultimo movimento."""

    HOLD_S = 30.0

    def init(self):
        self.seen = {}

    def update(self, t, dt):
        for (kind, number), light in self.objects.items():
            if kind != "binary-output":
                continue
            if self.on(self.obj("binary-input", number)):
                self.seen[number] = t
            last = self.seen.get(number)
            self.automatic(light, last is not None and t - last < self.HOLD_S)


# Come si comporta ogni profilo, in breve (pagina Simulatore)
BEHAVIOUR = {
    "Regolatore ambiente": N_(
        "La temperatura (AI 1) va verso il setpoint attivo: Comfort (AV 1) quando l'orario dice Occupato "
        "(MSV 2), altrimenti Economy (AV 2); il Modo (MSV 1) Spento, Economy o Antigelo lo cambia. La "
        "valvola (BO 1) si apre se fa freddo e chiude con la finestra aperta (BI 1); il suo stato reale "
        "arriva in 20 s, se non arriva entro 60 s scatta «comando non eseguito». La CO2 (AI 3) sale con "
        "la presenza (BV 1) e scende con la finestra aperta."),
    "Centrale termica": N_(
        "In Inverno (MSV 1) pompa (BO 1) e bruciatore (BO 2) partono in automatico e la miscelatrice (AO 1) "
        "porta la mandata (AI 1) sulla curva climatica dalla temperatura esterna (AI 3). Forzando la "
        "miscelatrice la mandata sale o scende (allarme sopra 67.5 °C); con la pompa ferma l'acqua non "
        "circola. Ogni mezz'ora un blocco del bruciatore (BI 1): il bruciatore si spegne e dopo 30 s scatta "
        "«comando non eseguito»."),
    "Fan coil": N_(
        "La valvola (BO 1) segue il setpoint (AV 1); la velocità (MSV 1) decide quanto in fretta la "
        "temperatura (AI 1) ci arriva, Spento ferma tutto."),
    "Contatore energia": N_(
        "L'energia (AI 2) cresce con la potenza (AI 1); la corrente (AI 4) viene da potenza, tensione e "
        "fattore di potenza."),
    "Luci di piano": N_(
        "Ogni luce (BO n) segue la presenza della sua zona (BI n) e resta accesa 30 s dopo l'ultimo "
        "movimento; scritta con una priorità resta come la si scrive."),
}

PLANTS = {"Regolatore ambiente": RoomPlant, "Centrale termica": BoilerPlant, "Fan coil": FanCoilPlant,
          "Contatore energia": MeterPlant, "Luci di piano": LightsPlant}


def make_plant(profile_name, objects):
    """L'impianto di un profilo, None per quelli senza (personalizzato, router)."""
    klass = PLANTS.get(profile_name)
    return klass(objects) if klass is not None else None
