#!/usr/bin/env python3
"""Collaudo T1-T7 di Omni-Scanner Lab contro un banco GIA' avviato.

Il protocollo passa da tools/lab_client.py (socket grezzi), le azioni del pannello da urllib
(POST JSON con X-Omni-Lab: 1). Si parte sempre con POST /api/reset. Le attese sono polling con
scadenza, mai pause fisse lunghe.

    python3 tools/lab_collaudo.py [--host 127.0.0.1] [--http-port 8080] [--modbus-port 5020]
                                  [--json FILE] [--pid PID_DEL_BANCO]

T8 (arresto e riavvio) si prova da fuori: tests/test_lab_collaudo.py o docker compose.
Codice d'uscita 0 solo se tutte le prove passano."""
import argparse
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab_client as mb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ATTESA_S = 5.0          # il ritardo di avviamento e' di 2 s


class Banco:
    def __init__(self, host, http_port, modbus_port):
        self.host, self.http_port, self.modbus_port = host, http_port, modbus_port
        self.base = f"http://{host}:{http_port}"

    # ---- pannello
    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.read()

    def state(self):
        return json.loads(self.get("/api/state"))

    def device(self, unit):
        return next(d for d in self.state()["devices"] if d["unit_id"] == unit)

    def post(self, path, body=None, headers=None):
        """Restituisce (stato HTTP, corpo JSON o None)."""
        h = {"Content-Type": "application/json", "X-Omni-Lab": "1"}
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=json.dumps(body or {}).encode(), headers=h, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read() or b"null")
            except ValueError:
                return exc.code, None

    def reset(self, unit=None):
        st, _ = self.post("/api/reset" if unit is None else f"/api/devices/{unit}/reset")
        assert st == 200, f"reset rifiutato ({st})"

    def arm(self, unit, armed):
        st, _ = self.post(f"/api/devices/{unit}/faults/fail_to_start", {"armed": armed})
        assert st == 200, f"armare il guasto: HTTP {st}"

    # ---- protocollo
    def p(self, unit=1):
        return dict(host=self.host, port=self.modbus_port, unit=unit)

    def rd(self, kind, unit, addr, count=1):
        return getattr(mb, "read_" + {"coil": "coils"}.get(kind, kind))(self.host, self.modbus_port, unit, addr, count)

    def wr_coil(self, unit, addr, v):
        mb.write_coil(self.host, self.modbus_port, unit, addr, v)

    def wr_reg(self, unit, addr, v):
        mb.write_register(self.host, self.modbus_port, unit, addr, v)

    def stato(self, unit):
        """(comando, feedback, guasto, richiesta, velocita') letti dal protocollo."""
        cmd = self.rd("coils", unit, 0)[0]
        fb, guasto = self.rd("discrete", unit, 0, 2)
        return cmd, fb, guasto, self.rd("holding", unit, 0)[0], self.rd("input", unit, 0)[0]


def attendi(cond, scadenza=ATTESA_S, passo=0.05):
    """Aspetta che cond() sia vera; restituisce (ok, secondi trascorsi)."""
    t0 = time.monotonic()
    while True:
        try:
            if cond():
                return True, time.monotonic() - t0
        except mb.ModbusTimeout:
            pass
        if time.monotonic() - t0 > scadenza:
            return False, time.monotonic() - t0
        time.sleep(passo)


# Nel banco il ritardo di avviamento e' start_delay_s (2 s): un'attesa piu' breve di questa
# vale come "non e' ancora partita", una piu' lunga come "nessuna partenza tardiva".
def ritardo(b):
    return float(b.device(1)["parameters"]["start_delay_s"])


def _stabile(cond, secondi):
    """True se cond() resta vera per tutti i secondi indicati."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < secondi:
        if not cond():
            return False
        time.sleep(0.05)
    return True


# ------------------------------------------------------------------ prove
def t1(b):
    s = b.state()
    devs = s["devices"]
    ids = [d["unit_id"] for d in devs]
    if len(devs) != 2 or len(set(ids)) != 2:
        return False, f"dispositivi attesi 2 con ID distinti, trovati {ids}"
    for d in devs:
        cmd, fb, guasto, req, vel = b.stato(d["unit_id"])
        if (d["phase"], cmd, fb, guasto, vel) != ("stopped", 0, 0, 0, 0):
            return False, f"ID {d['unit_id']} non e' fermo: fase {d['phase']}, letto {cmd, fb, guasto, vel}"
    html = b.get("/").decode()
    js = b.get("/static/app.js").decode()
    if "app.js" not in html or '"SIMULAZIONE"' not in js:
        return False, "il pannello non contiene l'etichetta SIMULAZIONE (la vista nel browser va guardata a parte)"
    return True, f"ID {ids} fermi (fase stopped, comando/feedback/guasto/velocita' 0); etichetta SIMULAZIONE nel pannello"


def t2(b):
    b.wr_reg(1, 0, 750)
    d1, d2 = b.device(1), b.device(2)
    v1 = next(p for p in d1["points"] if p["key"] == "speed_sp")
    v2 = next(p for p in d2["points"] if p["key"] == "speed_sp")
    letto = b.rd("holding", 1, 0)[0]
    try:
        b.wr_reg(1, 0, 1001)
        return False, "1001 accettato"
    except mb.ModbusException as exc:
        if exc.code != 3:
            return False, f"1001 rifiutato con eccezione {exc.code} invece di 3"
    dopo = b.rd("holding", 1, 0)[0]
    st, _ = b.post("/api/devices/1/points/speed_sp", {"value": 1001})
    ok = (letto, v1["model"], v1["scale"], v2["model"], dopo) == (750, 750, 0.1, 500, 750) and st == 400
    return ok, (f"ID 1 holding 0 = {letto} (pannello {v1['model'] * v1['scale']:.1f} %), ID 2 = {v2['model'] * v2['scale']:.1f} %; "
                f"1001 -> eccezione 03, valore resta {dopo}; dal pannello 1001 -> HTTP {st}")


def t3(b):
    b.reset()
    b.wr_reg(1, 0, 750)
    b.wr_coil(1, 0, 1)
    subito = b.stato(1)
    ok, sec = attendi(lambda: b.rd("discrete", 1, 0)[0] == 1)
    if not ok:
        return False, f"dopo {ATTESA_S} s il feedback e' ancora 0"
    cmd, fb, guasto, req, vel = b.stato(1)
    d = b.device(1)
    coincide = d["phase"] == "running" and {p["key"]: p["value"] for p in d["points"]}["speed_fb"] == vel == 750
    d2 = b.stato(2)
    esito = (cmd, fb, guasto, vel) == (1, 1, 0, 750) and subito[1] == 0 and subito[4] == 0 and coincide and d2 == (0, 0, 0, 500, 0)
    return esito, (f"subito dopo il comando fb={subito[1]} vel={subito[4]}; dopo {sec:.1f} s fb={fb} vel={vel}, "
                   f"/api/state fase {d['phase']}; ID 2 invariato {d2}")


def t4(b):
    b.reset()
    b.arm(2, True)
    b.wr_reg(2, 0, 600)
    b.wr_coil(2, 0, 1)
    ok, sec = attendi(lambda: b.rd("discrete", 2, 1)[0] == 1)
    if not ok:
        return False, f"il guasto non si e' acceso entro {ATTESA_S} s"
    cmd, fb, guasto, req, vel = b.stato(2)
    uno = b.stato(1)
    return (cmd, fb, guasto, vel) == (1, 0, 1, 0) and uno == (0, 0, 0, 500, 0), (
        f"ID 2 dopo {sec:.1f} s: comando {cmd}, feedback {fb}, guasto {guasto}, velocita' {vel}; ID 1 invariato {uno}")


def t5(b):
    # prosegue da T4: ID 2 in guasto
    b.reset(2)
    st = b.stato(2)
    if st[2] != 0 or st[0] != 0:
        return False, f"dopo il ripristino ID 2 non e' pulito: {st}"
    b.wr_reg(2, 0, 400)
    b.wr_coil(2, 0, 1)
    ok, sec = attendi(lambda: b.rd("discrete", 2, 0)[0] == 1)
    cmd, fb, guasto, req, vel = b.stato(2)
    uno = b.stato(1)
    return ok and (cmd, fb, guasto, vel) == (1, 1, 0, 400) and uno == (0, 0, 0, 500, 0), (
        f"ripristino: guasto 0; partenza dopo {sec:.1f} s con feedback {fb}, velocita' {vel}, guasto {guasto}; ID 1 invariato {uno}")


def _annullo(b, come):
    b.reset()
    b.wr_reg(1, 0, 700)
    b.wr_coil(1, 0, 1)
    if b.device(1)["phase"] != "starting":
        return False, "la partenza non e' in corso"
    if come == "ferma":
        b.wr_coil(1, 0, 0)
    elif come == "reset":
        b.reset(1)
    else:
        b.reset()
    # nessuna partenza tardiva: oltre il ritardo, e per un po' dopo, tutto resta a 0
    attesa = ritardo(b) + 1.0
    if not _stabile(lambda: b.stato(1)[1] == 0 and b.stato(1)[4] == 0 and b.device(1)["phase"] != "running", attesa):
        return False, f"partenza tardiva dopo «{come}»"
    return True, f"{come}: fase {b.device(1)['phase']}"


def t6(b):
    esiti = []
    for i, come in enumerate(("ferma", "reset", "reset-globale")):
        ok, msg = _annullo(b, come)
        esiti.append(msg)
        if not ok:
            return False, f"giro {i + 1}: {msg}"
    return True, "3 giri (comando 0, reset ID 1, reset globale durante il ritardo): nessuna partenza tardiva; " + "; ".join(esiti)


def _ascolti(pid):
    """Porte TCP in ascolto del processo (da /proc), o None se non leggibile."""
    try:
        inodi = set()
        for fd in os.listdir(f"/proc/{pid}/fd"):
            try:
                m = re.match(r"socket:\[(\d+)\]", os.readlink(f"/proc/{pid}/fd/{fd}"))
            except OSError:
                continue
            if m:
                inodi.add(m.group(1))
        trovate = set()
        for nome in ("tcp", "tcp6"):
            for riga in Path(f"/proc/net/{nome}").read_text().splitlines()[1:]:
                c = riga.split()
                if c[3] == "0A" and c[9] in inodi:       # 0A = LISTEN
                    ip, porta = c[1].split(":")
                    trovate.add((ip, int(porta, 16)))
        return trovate
    except OSError:
        return None


def _indirizzi_non_loopback():
    trovati = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if not info[4][0].startswith("127."):
                trovati.add(info[4][0])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:      # nessun pacchetto parte: serve solo l'interfaccia scelta
            s.connect(("192.0.2.1", 9))
            if not s.getsockname()[0].startswith("127."):
                trovati.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(trovati)


def _apribile(ip, porta):
    try:
        with socket.create_connection((ip, porta), timeout=1):
            return True
    except OSError:
        return False


def _statica():
    """Cerca nel codice di omni_lab client di rete in uscita."""
    schema = re.compile(r"urllib\.request|urlopen|http\.client|import requests|requests\.(get|post)|create_connection|\.connect\(|"
                        r"aiohttp|httpx|ftplib|smtplib|urllib3|open_connection|getaddrinfo|gethostbyname|subprocess|os\.system|"
                        r"fetch\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|https?://[a-z0-9.-]+\.[a-z]{2,}", re.I)
    trovati = []
    for f in sorted((ROOT / "omni_lab").rglob("*")):
        if f.suffix not in (".py", ".js", ".html", ".css") or "__pycache__" in f.parts:
            continue
        for n, riga in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if schema.search(riga):
                # fetch(path) senza schema: la destinazione e' sempre la stessa origine (i percorsi sono /api/...)
                if f.name == "app.js" and "fetch(path" in riga and not re.search(r"https?:", f.read_text()):
                    continue
                trovati.append(f"{f.relative_to(ROOT)}:{n}: {riga.strip()[:90]}")
    return trovati


def t7(b, pid=None):
    note, falle = [], []
    # (a) socket in ascolto
    if pid:
        asc = _ascolti(pid)
        attese = {b.http_port, b.modbus_port}
        if asc is None:
            note.append("socket in ascolto: /proc/net/tcp non leggibile in questo ambiente")
        else:
            esterni = {(ip, p) for ip, p in asc if ip not in ("0100007F", "00000000000000000000000001000000")}
            fuori = {p for _, p in asc} - attese
            if esterni or fuori:
                falle.append(f"ascolti inattesi o non locali: {sorted(asc)}")
            note.append(f"ascolti del processo {sorted(p for _, p in asc)} tutti su loopback")
    else:
        note.append("ascolti del processo: NON verificati (manca --pid)")
    # (a2) sonda dall'esterno: sull'indirizzo non-loopback di questo PC le due porte devono essere chiuse
    if b.host in ("127.0.0.1", "localhost"):
        propri = _indirizzi_non_loopback()
        aperte = [f"{ip}:{p}" for ip in propri for p in (b.http_port, b.modbus_port) if _apribile(ip, p)]
        if aperte:
            falle.append(f"porte raggiungibili da un indirizzo non locale: {aperte}")
        note.append(f"sonda su {propri or 'nessun indirizzo non-loopback'}: " + ("porte chiuse" if not aperte else "APERTE"))
    # (b) statica
    trov = _statica()
    note.append("analisi statica: " + ("nessun client di rete in uscita" if not trov else f"{len(trov)} corrispondenze da guardare"))
    if trov:
        note.extend("   " + t for t in trov[:8])
        falle.append("corrispondenze nell'analisi statica (vedi note)")
    # (c) ingressi non scrivibili dal protocollo
    b.reset()
    prima = b.stato(1)
    esiti = []
    for nome, pdu in (("FC05 su offset 1 (non esiste)", b"\x05\x00\x01\xff\x00"),
                      ("FC06 su offset 5 (non esiste)", b"\x06\x00\x05\x00\x01"),
                      ("FC15 su offset 1 (non esiste)", b"\x0f\x00\x01\x00\x01\x01\x01"),
                      ("FC16 su offset 5 (non esiste)", b"\x10\x00\x05\x00\x01\x02\x00\x01"),
                      ("FC05 su 0xFFFF", b"\x05\xff\xff\xff\x00")):
        try:
            mb.raw_request(b.host, b.modbus_port, 1, pdu)
            falle.append(f"{nome}: accettata")
        except mb.ModbusException as exc:
            esiti.append(f"{nome}->{exc.code:02d}")
    try:                                      # funzione inesistente per scrivere ingressi: non deve rispondere con successo
        mb.raw_request(b.host, b.modbus_port, 1, b"\x2b\x0e\x01\x00")
        falle.append("funzione 0x2B accettata")
    except mb.ModbusException:
        pass
    if b.stato(1) != prima:
        falle.append("lo stato e' cambiato dopo scritture su indirizzi non scrivibili")
    note.append("scritture sugli ingressi/indirizzi non mappati rifiutate: " + ", ".join(esiti))
    # (d) difese del pannello
    st1, _ = b.post("/api/devices/1/points/speed_sp", {"value": 100}, {"X-Omni-Lab": "0"})
    st2, _ = b.post("/api/devices/1/points/speed_sp", {"value": 100}, {"Content-Type": "text/plain"})
    st3, _ = b.post("/api/devices/1/points/speed_sp", {"value": 100}, {"Host": "evil.example"})
    st4, _ = b.post("/api/devices/1/points/speed_sp", {"value": 100}, {"Origin": "http://evil.example"})
    st5, _ = b.post("/api/devices/1/points/speed_in", {"value": 5})
    if not (st1 == 403 and st2 == 415 and st3 in (400, 403, 421) and st4 == 403 and st5 in (400, 404)):
        falle.append(f"difese del pannello: senza intestazione {st1}, text/plain {st2}, Host estraneo {st3}, Origin estranea {st4}, punto inesistente {st5}")
    if b.rd("holding", 1, 0)[0] != 500:
        falle.append("una richiesta rifiutata ha cambiato il valore")
    note.append(f"difese pannello: senza X-Omni-Lab {st1}, text/plain {st2}, Host estraneo {st3}, Origin estranea {st4}, punto inesistente {st5}")
    # ingresso dal pannello: set_point su un punto di sola lettura
    st6, _ = b.post("/api/devices/1/points/speed_fb", {"value": 5})
    st7, _ = b.post("/api/devices/1/points/fault", {"value": 1})
    note.append(f"pannello su punti di sola lettura: speed_fb {st6}, fault {st7}")
    # (e) registro eventi limitato a 200
    for i in range(130):
        b.wr_reg(1, 0, 100 + i)
        b.wr_coil(1, 0, i % 2)
    s = b.state()
    ev = json.loads(b.get("/api/events?after=0"))
    if len(ev) > s["session"]["events_max"] or s["session"]["events_max"] != 200 or s["session"]["last_seq"] <= 200:
        falle.append(f"registro eventi: {len(ev)} righe, max {s['session']['events_max']}, ultimo seq {s['session']['last_seq']}")
    note.append(f"registro eventi: {len(ev)} righe dopo {s['session']['last_seq']} eventi (limite {s['session']['events_max']})")
    b.reset()
    return not falle, "; ".join(note + ["PROBLEMI: " + " | ".join(falle)] if falle else note)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collaudo T1-T7 del Lab contro un banco avviato")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--http-port", type=int, default=8080)
    ap.add_argument("--modbus-port", type=int, default=5020)
    ap.add_argument("--json", metavar="FILE", help="scrive l'esito in JSON")
    ap.add_argument("--pid", type=int, help="PID del banco (per vedere i suoi socket in ascolto, solo Linux)")
    args = ap.parse_args(argv)
    b = Banco(args.host, args.http_port, args.modbus_port)
    try:
        b.reset()
    except Exception as exc:     # noqa: BLE001
        print(f"banco non raggiungibile su {b.base}: {exc}", file=sys.stderr)
        return 2
    prove = [("T1", "Due pompe ferme, ID distinti, SIMULAZIONE", t1), ("T2", "Scrittura 750 e rifiuto di 1001", t2),
             ("T3", "Avvio a browser chiuso", t3), ("T4", "Mancata partenza su ID 2", t4),
             ("T5", "Ripristino e partenza normale", t5), ("T6", "Stop/reset durante il ritardo (x3)", t6),
             ("T7", "Limiti e isolamento", lambda b: t7(b, args.pid))]
    esiti = []
    for sigla, titolo, fn in prove:
        t0 = time.monotonic()
        try:
            ok, dettagli = fn(b)
        except Exception as exc:     # noqa: BLE001
            ok, dettagli = False, f"eccezione {type(exc).__name__}: {exc}"
        esiti.append({"prova": sigla, "titolo": titolo, "esito": "SUPERATA" if ok else "FALLITA",
                      "dettagli": dettagli, "secondi": round(time.monotonic() - t0, 2)})
        print(f"{sigla} {'SUPERATA' if ok else 'FALLITA '} {titolo}: {dettagli}", flush=True)
    try:
        b.reset()
    except Exception:            # noqa: BLE001
        pass
    tutto = all(e["esito"] == "SUPERATA" for e in esiti)
    if args.json:
        Path(args.json).write_text(json.dumps({"ok": tutto, "http": b.base, "modbus": f"{b.host}:{b.modbus_port}",
                                               "prove": esiti}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if tutto else 1


if __name__ == "__main__":
    sys.exit(main())
