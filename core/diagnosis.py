"""Diagnosi della linea (6.5, versione di prova): dai sintomi alle cause.

Gli adattatori USB/RS-485 non misurano i segnali elettrici: qui si ragiona
sui sintomi che il software vede, slave per slave (statistiche di
ModbusEngine o di una prova attiva):

  * risposte illeggibili (CRC): disturbi, terminazione, polarizzazione,
    parametri seriali; se colpiscono uno slave solo, il suo collegamento o un
    ID duplicato;
  * silenzi a intermittenza: timeout troppo stretto, linea al limite,
    dispositivo o gateway occupati;
  * tempi di risposta: lenti o irregolari (un altro master sulla linea?);
  * eccezioni: 04/06 dispositivo occupato, 0A/0B dal gateway, 01/02/03
    richieste che il dispositivo non accetta (non e' la linea);
  * ID duplicato (prova attiva): risposte che si alternano fra due serie di
    valori, dati ed eccezioni per la stessa domanda.

Ogni diagnosi dice cosa si vede, le cause probabili e cosa controllare. Sono
indizi, non misure: il testo lo dice.
"""
from collections import Counter
from dataclasses import dataclass, field
from .i18n import plural, tr

MIN_REQUESTS = 20               # sotto, per uno slave non si trae nessuna conclusione
SEVERITY_ORDER = {"error": 0, "warning": 1, "ok": 2, "info": 3}     # "in ordine" prima delle note


@dataclass
class Finding:
    severity: str               # "error" | "warning" | "info" | "ok"
    title: str
    detail: str
    causes: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    slaves: list = field(default_factory=list)

    def as_dict(self):
        return {"severity": self.severity, "title": self.title, "detail": self.detail,
                "causes": list(self.causes), "checks": list(self.checks), "slaves": list(self.slaves)}


def percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[index]


def pct(part, whole):
    return 100.0 * part / whole if whole else 0.0


def _fmt_pct(value):
    # 7.25: col punto, come gli altri decimali dell'app (con la virgola anche in inglese)
    return f"{value:.1f}%" if value < 10 else f"{value:.0f}%"


def _slaves_text(slaves):
    slaves = sorted(slaves)
    return ("slave " if len(slaves) == 1 else "slave ") + ", ".join(str(s) for s in slaves)


def frame_time_ms(link, registers=10):
    """Tempo sul filo di una lettura di `registers` registri (domanda e
    risposta) in RTU, senza il tempo di reazione del dispositivo."""
    baud = link.get("baud")
    if not baud:
        return 0.0
    chars = 8 + 5 + 2 * registers
    return chars * link.get("bits_per_char", 10) * 1000.0 / baud


def slave_row(slave, stats, link):
    """Una riga della tabella per slave: numeri e un giudizio breve."""
    requests = stats.get("requests", 0)
    answered = stats.get("ok", 0) + stats.get("exceptions", 0)
    times = stats.get("times", [])
    row = {
        "slave": slave, "requests": requests,
        "answered": pct(answered, requests), "timeouts": pct(stats.get("timeouts", 0), requests),
        "crc": pct(stats.get("crc", 0), requests), "exceptions": stats.get("exceptions", 0),
        "median": percentile(times, 0.5), "p95": percentile(times, 0.95), "max": max(times) if times else None,
    }
    if requests < 3:
        state, verdict = "idle", tr("pochi dati")
    elif answered == 0:
        state, verdict = "bad", tr("non risponde")
    elif row["crc"] >= 1 or row["timeouts"] >= 5:
        state, verdict = "bad", tr("errori frequenti")
    elif row["crc"] > 0 or row["timeouts"] > 0:
        state, verdict = "warn", tr("qualche errore")
    else:
        state, verdict = "ok", tr("in ordine")
    if requests < MIN_REQUESTS and state in ("ok", "warn"):
        verdict += " (" + tr("pochi dati") + ")"
    row["state"], row["verdict"] = state, verdict
    return row


# ------------------------------------------------------------------ ID duplicato
def duplicate_signs(outcomes):
    """outcomes di una prova attiva su uno slave, in ordine:
    ("ok", valori) | ("exception", codice) | ("timeout",) | ("crc",).
    -> motivo per sospettare due dispositivi sullo stesso ID, o ""."""
    data = [tuple(o[1]) for o in outcomes if o[0] == "ok"]
    exceptions = [o for o in outcomes if o[0] == "exception"]
    total = len(outcomes)
    if not total:
        return ""
    if len(data) >= 0.1 * total and len(exceptions) >= 0.1 * total:
        return (tr("alla stessa domanda a volte risponde con i dati ({0} volte), a volte con un'eccezione ({1} "
                   "volte)").format(len(data), len(exceptions)))
    counts = Counter(data)
    if len(counts) >= 2:
        (first, n1), (second, n2) = counts.most_common(2)
        different = sum(a != b for a, b in zip(first, second))
        big = any(abs(a - b) > 0.1 * max(abs(a), abs(b), 1) for a, b in zip(first, second))
        switches = sum(1 for a, b in zip(data, data[1:]) if a != b and {a, b} == {first, second})
        if n2 >= 0.2 * len(data) and switches >= 3 and (different >= 2 or big):
            return (tr("le risposte si alternano fra due serie di valori diverse ({0} e {1} volte, {2} salti avanti e "
                       "indietro)").format(n1, n2, switches))
    return ""


# ------------------------------------------------------------------ diagnosi
def diagnose(stats, link, duplicates=None):
    """stats: {slave: statistiche} (core.modbus.new_slave_stats);
    link: {"mode": "RTU"|"TCP"|"Demo", "baud": ..., "bits_per_char": ..., "timeout_s": ...};
    duplicates: {slave: motivo} dalla prova attiva.
    -> (diagnosi ordinate per gravita', righe per slave)."""
    rtu = link.get("mode") == "RTU"
    timeout_ms = 1000.0 * float(link.get("timeout_s") or 1.0)
    rows = [slave_row(s, st, link) for s, st in sorted(stats.items())]
    findings = []
    total = sum(st.get("requests", 0) for st in stats.values())
    if total == 0:
        findings.append(Finding("info", tr("Ancora nessun dato"),
                                tr("La diagnosi usa le letture della sessione (scansione, lettura, Monitor) oppure una "
                                "prova attiva: scegli gli slave e premi Prova la linea.")))
        return findings, rows

    def answered(st):
        return st.get("ok", 0) + st.get("exceptions", 0)

    responding = [s for s, st in stats.items() if answered(st) > 0]
    silent = [s for s, st in stats.items() if st.get("requests", 0) >= 3 and answered(st) == 0]
    active = [s for s in responding if stats[s].get("requests", 0) >= MIN_REQUESTS]

    # --- nessuno risponde
    if not responding and total >= 3:
        causes = ([tr("fili A e B invertiti (su molti dispositivi D+/D- o A/B hanno nomi opposti)"),
                   tr("velocità, parità o bit di stop diversi da quelli dei dispositivi"),
                   tr("ID slave sbagliati, dispositivi spenti o non alimentati"),
                   tr("adattatore USB/RS-485 guasto o porta sbagliata")] if rtu else
                  [tr("gateway senza linea RS-485 collegata o con parametri seriali sbagliati"),
                   tr("ID slave sbagliati, dispositivi spenti"), tr("gateway che non inoltra (modalità o porta sbagliata)")])
        checks = ([tr("Connessione › Rileva parametri: cerca velocità e formato da sola"),
                   tr("prova a scambiare A e B"), tr("controlla alimentazione e ID dei dispositivi")] if rtu else
                  [tr("controlla nella pagina del gateway i parametri della porta seriale"),
                   tr("prova lo slave con la Lettura registri")])
        findings.append(Finding("error", tr("Nessun dispositivo risponde"),
                                tr("{0} richieste, nessuna risposta.").format(total), causes, checks, sorted(stats)))

    # --- connessione che cade
    drops = sum(st.get("connection", 0) for st in stats.values())
    if drops >= 2:
        findings.append(Finding(
            "warning", tr("La connessione cade"),
            tr("{0} errori di connessione nella sessione.").format(drops),
            [tr("adattatore USB che si scollega (cavo, porta USB, risparmio energetico di Windows)")] if rtu else
            [tr("rete instabile o gateway che chiude le connessioni inattive"),
             tr("un altro programma collegato allo stesso gateway (molti accettano un solo client)")],
            [tr("prova un'altra porta USB e togli la sospensione selettiva USB")] if rtu else
            [tr("controlla nel gateway il numero di connessioni ammesse e il timeout di inattività")]))

    # --- risposte illeggibili
    crc_rate = {s: pct(stats[s].get("crc", 0), stats[s]["requests"]) for s in active}
    noisy = sorted(s for s, r in crc_rate.items() if r >= 1.0)
    where = tr("sulla linea RS-485") if rtu else tr("sulla linea RS-485 dietro il gateway")
    if noisy and len(noisy) >= 2 and len(noisy) >= 0.5 * len(active):
        worst = max(crc_rate[s] for s in noisy)
        findings.append(Finding(
            "error" if worst >= 5 else "warning", tr("Risposte illeggibili su tutta la linea"),
            tr("{0} slave su {1} hanno risposte illeggibili (errore di CRC), fino al {2} delle letture: il "
               "problema è {3}, non di un dispositivo.").format(len(noisy), len(active), _fmt_pct(worst), where),
            [tr("terminazione: 120 Ω solo ai due capi della linea (mancante o in più punti)"),
             tr("polarizzazione (bias) assente: la linea a riposo \"galleggia\""),
             tr("cavo non twistato, schermo non a terra o posato vicino a cavi di potenza e inverter"),
             tr("linea troppo lunga o con derivazioni lunghe per la velocità usata"),
             tr("massa (GND/0 V) non collegata fra i dispositivi")],
            [tr("a impianto spento, fra A e B si devono misurare circa 60 Ω (due terminazioni da 120 Ω)"),
             tr("prova una velocità più bassa: se gli errori spariscono, la linea è al limite"),
             tr("controlla che parità e bit di stop siano uguali su tutti i dispositivi")],
            noisy))
    else:
        for s in noisy:
            dup = (duplicates or {}).get(s)
            findings.append(Finding(
                "error" if crc_rate[s] >= 5 else "warning", tr("Slave {0}: risposte illeggibili").format(s),
                tr("Il {0} delle risposte dello slave {1} è illeggibile (errore di CRC), mentre gli altri slave "
                   "rispondono puliti.").format(_fmt_pct(crc_rate[s]), s)
                + (tr(" Nella prova attiva {0}: probabile ID duplicato.").format(dup) if dup else ""),
                ([tr("due dispositivi con lo stesso ID che rispondono insieme")] if dup else []) +
                [tr("collegamento di quel dispositivo: morsetti, derivazione lunga, A e B scambiati solo lì"),
                 tr("parametri seriali di quel dispositivo diversi dagli altri (parità, bit di stop)"),
                 tr("disturbi vicino a quel dispositivo (inverter, contattori, cavi di potenza)")]
                + ([] if dup else [tr("due dispositivi con lo stesso ID (si verifica con la prova attiva)")]),
                [tr("Prova la linea su questo slave: dice se le risposte fanno pensare a un ID duplicato"),
                 tr("controlla cablaggio e parametri seriali di quel dispositivo")],
                [s]))

    # --- ID duplicato senza errori di CRC (via gateway le risposte si alternano)
    for s, reason in sorted((duplicates or {}).items()):
        if reason and s not in noisy:
            findings.append(Finding(
                "error", tr("Slave {0}: probabile ID duplicato").format(s),
                tr("Nella prova attiva {0}.").format(reason),
                [tr("due dispositivi configurati con lo stesso ID slave"),
                 tr("un dispositivo che cambia i propri valori a scatti (raro: firmware)")],
                [tr("spegni o scollega un dispositivo alla volta e ripeti la prova"),
                 tr("controlla gli ID impostati sui dispositivi")],
                [s]))

    # --- silenzi a intermittenza
    for s in active:
        st = stats[s]
        rate = pct(st.get("timeouts", 0), st["requests"])
        if rate < 1.0:
            continue
        p95 = percentile(st.get("times", []), 0.95)
        median = percentile(st.get("times", []), 0.5)
        if p95 is not None and p95 >= 0.6 * timeout_ms:
            findings.append(Finding(
                "warning", f"Slave {s}: timeout troppo stretto",
                tr("Non risponde nel {0} delle letture. Quando risponde ci mette di solito {1:.0f} ms, a volte "
                   "{2:.0f} ms: troppo vicino al timeout di {3:.0f} ms.").format(_fmt_pct(rate), median, p95, timeout_ms),
                [tr("dispositivo lento a rispondere"), tr("gateway che fa la coda alle richieste")],
                [tr("aumenta il timeout (almeno {0:.0f} ms)").format(max(2 * p95, timeout_ms + 200)),
                 tr("nel Monitor, aggiungi una pausa fra le letture")], [s]))
        else:
            findings.append(Finding(
                "warning", tr("Slave {0}: a volte non risponde").format(s),
                tr("Non risponde nel {0} delle letture, pur rispondendo in fretta le altre volte").format(_fmt_pct(rate))
                + (tr(" (di solito in {0:.0f} ms).").format(median) if median is not None else "."),
                [tr("disturbi sulla linea che rovinano la domanda, e il dispositivo la scarta")]
                + ([tr("un altro master sulla linea che occupa il bus")] if rtu else
                   [tr("gateway sovraccarico o con altri client collegati")])
                + [tr("dispositivo occupato: alcuni non rispondono mentre aggiornano le misure")],
                [tr("nel Monitor, aggiungi una pausa fra le letture e guarda se migliora"),
                 tr("controlla che sulla linea non ci sia un altro master (supervisore, PLC, un'altra app)")],
                [s]))

    # --- tempi di risposta
    for s in active:
        times = stats[s].get("times", [])
        if len(times) < 10:
            continue
        median, p95 = percentile(times, 0.5), percentile(times, 0.95)
        wire = frame_time_ms(link) if rtu else 0.0
        if median > wire + 150:
            findings.append(Finding(
                "info", tr("Slave {0}: risponde lentamente").format(s),
                tr("Tempo di risposta tipico {0:.0f} ms").format(median)
                + (tr(" (sul filo ne bastano circa {0:.0f})").format(wire) if wire else "") + ".",
                [tr("dispositivo lento, o gateway che aggiunge ritardo")],
                [tr("nel Monitor, allungare l'intervallo: ogni lettura di questo slave costa questo tempo")], [s]))
        elif p95 > 3 * max(median, 1) and p95 - median > 50:
            findings.append(Finding(
                "info", tr("Slave {0}: tempi di risposta irregolari").format(s),
                tr("Di solito {0:.0f} ms, ma una volta su venti oltre {1:.0f} ms.").format(median, p95),
                [tr("un altro master sulla linea") if rtu else tr("altri client sul gateway"),
                 tr("ritrasmissioni del gateway"), tr("dispositivo che ogni tanto è occupato")],
                [tr("controlla che non ci siano altri master o client sulla stessa linea")], [s]))

    # --- eccezioni
    codes = Counter()
    by_code = {}
    for s, st in stats.items():
        for code, n in (st.get("codes") or {}).items():
            codes[int(code)] += n
            by_code.setdefault(int(code), set()).add(s)
    busy = codes[4] + codes[6]
    if busy >= 3:
        findings.append(Finding(
            "warning", tr("Dispositivi occupati (eccezioni 04 e 06)"),
            tr("{0} risposte \"dispositivo occupato o in errore\" da {1}.").format(busy, _slaves_text(by_code.get(4, set()) | by_code.get(6, set()))),
            [tr("richieste troppo fitte per il dispositivo"), tr("dispositivo in errore interno")],
            [tr("nel Monitor, aggiungi una pausa fra le letture o allunga l'intervallo")],
            sorted(by_code.get(4, set()) | by_code.get(6, set()))))
    gateway = codes[10] + codes[11]
    if gateway >= 1:
        findings.append(Finding(
            "warning", tr("Il gateway non raggiunge alcuni dispositivi (eccezioni 0A e 0B)"),
            tr("{0} risposte del gateway per {1}: la domanda non ha avuto risposta dalla linea RS-485.").format(gateway, _slaves_text(by_code.get(10, set()) | by_code.get(11, set()))),
            [tr("dispositivo spento o con un altro ID"), tr("parametri seriali del gateway diversi da quelli del dispositivo"),
             tr("timeout del gateway più corto del tempo di risposta del dispositivo")],
            [tr("controlla nella pagina del gateway velocità, parità e timeout della porta seriale")],
            sorted(by_code.get(10, set()) | by_code.get(11, set()))))
    config = codes[1] + codes[2] + codes[3]
    if config >= 1:
        findings.append(Finding(
            "info", tr("Richieste che i dispositivi non accettano (eccezioni 01, 02, 03)"),
            tr("{0} risposte \"funzione o indirizzo non ammessi\": la linea funziona, sono le richieste a non "
               "andare bene per quei dispositivi.").format(config),
            [tr("indirizzi che il dispositivo non ha (spesso: notazione 0-based/1-based scambiata)"),
             tr("tabella sbagliata (holding invece di input)")],
            [tr("Esplora dispositivo mostra quali indirizzi esistono davvero")],
            sorted(by_code.get(1, set()) | by_code.get(2, set()) | by_code.get(3, set()))))

    # --- slave muti mentre gli altri rispondono
    # BUGFIX: era solo un'informazione, e accanto compariva "Linea in ordine"
    # con lo slave muto allo 0% nella tabella. E' un avviso: la linea funziona,
    # ma un dispositivo interrogato manca.
    if responding and silent:
        findings.append(Finding(
            "warning", tr("{0} mai").format(tr('Uno slave non risponde') if len(silent) == 1 else tr('Alcuni slave non rispondono')),
            tr("{0}: nessuna risposta, mentre gli altri rispondono.").format(_slaves_text(silent).capitalize()),
            [tr("dispositivo spento o non collegato"), tr("ID diverso da quello interrogato"),
             tr("parametri seriali diversi solo su quel dispositivo")],
            [tr("Scansione: trova gli ID che rispondono davvero")], sorted(silent)))

    if not [f for f in findings if f.severity in ("error", "warning")]:
        n = len(active) or len(responding)
        findings.insert(0, Finding(
            "ok", tr("Linea in ordine"),
            tr("{0} richieste a {1} {2}: nessun problema di comunicazione evidente.").format(total, n, 'slave' if n == 1 else 'slave') + ("" if active else tr(" Pochi dati: per una diagnosi affidabile servono almeno {0} letture per slave (Prova la linea).").format(MIN_REQUESTS))))
    findings.sort(key=lambda f: SEVERITY_ORDER[f.severity])
    return findings, rows


def summary(findings):
    """'2 problemi, 1 avviso' / 'Linea in ordine'."""
    errors = sum(f.severity == "error" for f in findings)
    warnings = sum(f.severity == "warning" for f in findings)
    if not errors and not warnings:
        return next((f.title for f in findings if f.severity == "ok"), findings[0].title if findings else "")
    parts = []
    if errors:
        parts.append(plural(errors, "problema", "problemi"))
    if warnings:
        parts.append(plural(warnings, "avviso", "avvisi"))
    return ", ".join(parts)
