# Omni-Scanner Lab — contratto condiviso (L0, congelato)

Riferimento del codice: `Catuzze/Omni-Scanner` @ `038efc47625200fc897576651a3ab8ae294d3f6f` (testa della PR #4).
Questo file è il contratto fra modello, adattatore Modbus, pannello e prove. Cambia solo il coordinatore.

## 1. File e responsabili

```
omni_lab/__init__.py          costanti (schema, EVENTS_MAX = 200)            coordinatore
omni_lab/clock.py             MonotonicClock, FakeClock                      coordinatore
omni_lab/errors.py            LabError e codici                              coordinatore
omni_lab/profile.py           caricamento e validazione profili e banchi     B · Modello
omni_lab/model.py             Bench, Device, comportamento "pump", eventi    B · Modello
omni_lab/profiles/pompa.json  profilo didattico Pompa                        B · Modello
omni_lab/benches/pompe.json   banco di partenza (pompe ID 1 e 2)             B · Modello
omni_lab/modbus_tcp.py        server Modbus TCP multi-slave sul modello      A · Protocollo
omni_lab/web.py               API HTTP locale + file statici                 C · Pannello
omni_lab/static/*             pannello (HTML, CSS, JS, font, IT/EN)          C · Pannello
omni_lab/__main__.py          avvio: banco + Modbus + pannello + ticker      coordinatore
Dockerfile.lab, Dockerfile.lab.dockerignore, compose.lab.yaml                D · Docker
docs/lab/*.md                 guida rapida IT/EN, rapporto prove             D, E, coordinatore
tools/lab_client.py           client Modbus TCP indipendente (socket grezzi) E · Collaudo
tests/test_lab_*.py           prove                                          ognuno le sue
```

Il pacchetto `omni_lab` non importa Qt né `frontend/`. Può importare `core/` solo se serve davvero
(oggi non serve). Dipendenze: solo libreria standard + `pymodbus` (già richiesto dal progetto).
Non entra nel pacchetto `pyproject.toml` (Desktop e CLI restano identici): l'immagine lab lo copia a parte.

## 2. Errori (`omni_lab/errors.py`)

`LabError(kind, message)`; `kind` è uno di:

| kind | quando | risposta Modbus |
|---|---|---|
| `illegal_address` | offset non mappato o fuori dalla tabella, anche solo in parte | eccezione 02 |
| `illegal_value` | valore fuori da min/max o tipo sbagliato | eccezione 03 |
| `read_only` | scrittura su un punto `access: "r"` | eccezione 02 (in Modbus non esiste FC per scrivere DI/IR; vale per il pannello) |
| `unknown_device` | ID non presente nel banco | nessuna risposta (il client va in timeout) |
| `offline` | dispositivo scollegato dal pannello | nessuna risposta |
| `unknown_point`, `unknown_fault`, `bad_request` | richieste del pannello sbagliate | HTTP 400/404 |

Uno stato non cambia mai se l'operazione solleva `LabError`.

## 3. Profilo (`omni-lab/profile@1`)

```json
{
  "schema": "omni-lab/profile@1",
  "id": "pompa",
  "name": {"it": "Pompa", "en": "Pump"},
  "description": {"it": "...", "en": "..."},
  "protocol": "modbus-tcp",
  "behavior": "pump",
  "parameters": {"start_delay_s": 2.0},
  "points": [
    {"key": "run_cmd",  "table": "coil",     "offset": 0, "type": "bool",   "access": "rw", "initial": 0,
     "role": "command",  "name": {"it": "Comando marcia", "en": "Run command"}},
    {"key": "run_fb",   "table": "discrete", "offset": 0, "type": "bool",   "access": "r",  "initial": 0,
     "role": "feedback", "name": {"it": "Feedback marcia", "en": "Run feedback"}},
    {"key": "fault",    "table": "discrete", "offset": 1, "type": "bool",   "access": "r",  "initial": 0,
     "role": "status",   "name": {"it": "Guasto simulato", "en": "Simulated fault"}},
    {"key": "speed_sp", "table": "holding",  "offset": 0, "type": "uint16", "access": "rw", "initial": 500,
     "min": 0, "max": 1000, "scale": 0.1, "unit": "%", "decimals": 1,
     "role": "command",  "name": {"it": "Richiesta velocità", "en": "Speed request"}},
    {"key": "speed_fb", "table": "input",    "offset": 0, "type": "uint16", "access": "r",  "initial": 0,
     "scale": 0.1, "unit": "%", "decimals": 1,
     "role": "feedback", "name": {"it": "Velocità effettiva", "en": "Actual speed"}}
  ],
  "faults": [
    {"key": "fail_to_start", "name": {"it": "Mancata partenza", "en": "Failure to start"},
     "description": {"it": "...", "en": "..."}}
  ]
}
```

- `table`: `coil`, `discrete`, `holding`, `input` — quattro tabelle sempre distinte, anche a offset uguali.
- Indirizzi a base zero (offset di protocollo). Un offset non elencato non esiste (eccezione 02).
- `type`: `bool` o `uint16` (L1). `scale` × grezzo = valore mostrato. `min`/`max` in valore grezzo.
- `access` (del client): `r` o `rw`. `discrete` e `input` sono sempre `r`.
- `role`: `command` (lo scrive il client), `feedback` (lo calcola il simulatore), `status`.
- `behavior` è un comportamento scritto nel codice (oggi solo `pump`): i profili non eseguono codice.

## 4. Banco (`omni-lab/bench@1`)

```json
{
  "schema": "omni-lab/bench@1",
  "name": {"it": "Banco pompe", "en": "Pump bench"},
  "modbus": {"host": "127.0.0.1", "port": 5020},
  "devices": [
    {"unit_id": 1, "profile": "pompa", "name": "Pompa 1"},
    {"unit_id": 2, "profile": "pompa", "name": "Pompa 2"}
  ]
}
```

`unit_id` 1–247, unico. Ogni dispositivo ha i suoi valori (copia indipendente del profilo).
Al riavvio del servizio i dispositivi ripartono dai valori iniziali (pompe ferme): nulla dello stato
si salva su disco.

## 5. Comportamento `pump`

Fasi interne: `stopped`, `waiting` (comando 1, richiesta 0), `starting` (ritardo in corso),
`running`, `failed`. Il tempo viene da `clock.now()`; i ritardi scadono in `tick()`, e ogni lettura
o scrittura chiama prima `tick()` (una lettura subito dopo la scadenza vede già lo stato nuovo).

| Evento | Effetto |
|---|---|
| `run_cmd` 0→1, guasto non bloccato, richiesta > 0 | `starting`, scadenza = ora + `start_delay_s` |
| `run_cmd` 0→1, richiesta = 0 | `waiting`: comando accettato, feedback 0, velocità 0, nessun guasto |
| richiesta da 0 a > 0 in `waiting` | `starting` |
| richiesta > 0 cambiata in `running` | velocità effettiva = nuova richiesta subito (nessuna rampa in L1) |
| richiesta = 0 in `starting`/`running` | ritardo cancellato, feedback 0, velocità 0, `waiting` |
| scadenza, «Mancata partenza» non armata | `running`: feedback 1, velocità = richiesta |
| scadenza, «Mancata partenza» armata | `failed`: feedback 0, velocità 0, guasto 1; comando resta 1 |
| `run_cmd` 1→0 | ritardo cancellato, feedback 0, velocità 0, `stopped`; il guasto resta memorizzato |
| `run_cmd` 1→1 / 0→0 | nessun effetto (solo l'evento di scrittura) |
| `run_cmd` 0→1 con guasto memorizzato (bit guasto = 1) | comando accettato, nessuna partenza (`failed`), evento `start_blocked` |
| richiesta fuori da 0–1000 | rifiutata (`illegal_value`), stato invariato |

- «Mancata partenza» si valuta alla scadenza del ritardo: armarla durante `starting` fa fallire quella partenza.
- Disarmare la modalità non cancella il bit guasto memorizzato e non riavvia la pompa: vale per le partenze
  successive. Il bit guasto si cancella solo con il reset (del dispositivo o globale).
- Reset del dispositivo: cancella ritardo, guasto memorizzato, modalità armate, forzature, riporta tutti i
  punti a `initial`, fase `stopped`, dispositivo collegato, contatori delle richieste a zero. Non tocca gli altri dispositivi.
  Reset globale: lo stesso per tutti. Gli eventi restano (si aggiunge l'evento `reset`).

## 6. Forzature e collegamento

- `force(unit, key, value)`: il client legge `value` al posto del valore del modello (solo punti
  `feedback`/`status`). `value=None` toglie la forzatura. Il valore del modello continua a cambiare sotto.
- `set_online(unit, False)`: il dispositivo non risponde più al protocollo (timeout lato client), ma il
  modello continua (i ritardi scadono). È la prova «scollegato», diversa dal guasto che risponde.

## 7. Interfaccia Python del modello (`omni_lab/model.py`)

```python
class Bench:
    def __init__(self, bench: dict, profiles: dict[str, dict], clock=None): ...
    lock: threading.RLock                     # tutte le operazioni pubbliche lo prendono
    def unit_ids(self) -> list[int]
    # lato protocollo (source = "client")
    def is_online(self, unit_id: int) -> bool            # False anche per ID sconosciuto
    def read(self, unit_id, table, offset, count) -> list[int]    # bool come 0/1; LabError
    def write(self, unit_id, table, offset, values: list[int], source="client") -> None   # LabError
    # lato pannello (source = "panel")
    def set_point(self, unit_id, key, raw_value) -> None # come write sul punto, source "panel"
    def force(self, unit_id, key, raw_value | None) -> None
    def arm_fault(self, unit_id, fault_key, armed: bool) -> None
    def set_online(self, unit_id, online: bool) -> None
    def reset(self, unit_id: int | None = None) -> None  # None = globale
    def tick(self) -> None                               # applica le scadenze
    def snapshot(self) -> dict                           # stato per /api/state (sez. 8)
    def events(self, after: int = 0) -> list[dict]       # eventi con seq > after
    def export_bench(self) -> dict                       # il banco (non lo stato) in omni-lab/bench@1
```

`read` e `write` registrano gli eventi. `write` su più punti (FC15/FC16) è tutto-o-niente: se un valore è
fuori limite non si scrive nessuno.

## 8. Eventi e istantanea

Evento (al massimo `EVENTS_MAX` = 200 in memoria, i più vecchi escono):

```json
{"seq": 17, "t": 12.340, "unit_id": 1, "source": "client|panel|sim|system",
 "kind": "read|write|reject|start_pending|started|start_cancelled|start_failed|start_blocked|stopped|waiting|speed_changed|fault_armed|fault_disarmed|forced|unforced|online|offline|reset",
 "data": {"table": "holding", "offset": 0, "values": [750], "count": 1, "repeat": 1, "error": "illegal_value", "fault": "fail_to_start", "key": "speed_sp"}}
```

`t` = secondi dall'avvio della sessione. Le letture uguali e consecutive dello stesso dispositivo non
aggiungono righe: aumentano `data.repeat` e aggiornano `t` dell'ultima (un supervisore che interroga ogni
secondo non svuota il registro).

Istantanea (`snapshot()`):

```json
{"session": {"started_t": 0.0, "t": 12.34, "events_max": 200, "last_seq": 17},
 "bench": {"name": {...}, "modbus": {"host": "...", "port": 5020}},
 "devices": [
   {"unit_id": 1, "name": "Pompa 1", "profile": "pompa", "profile_name": {...}, "online": true,
    "phase": "starting", "pending_s": 1.25,
    "parameters": {"start_delay_s": 2.0},
    "faults": [{"key": "fail_to_start", "name": {...}, "description": {...}, "armed": false}],
    "latched_fault": false, "forced": ["run_fb"],
    "requests": {"reads": 12, "writes": 3, "rejected": 1, "last_t": 12.1},
    "points": [{"key": "speed_sp", "table": "holding", "offset": 0, "type": "uint16", "access": "rw",
                "role": "command", "name": {...}, "unit": "%", "scale": 0.1, "decimals": 1,
                "min": 0, "max": 1000, "initial": 500,
                "model": 750, "value": 750, "forced": false}]}
 ]}
```

`value` = ciò che legge il client (forzatura compresa); `model` = valore del modello.

## 9. API HTTP del pannello (`omni_lab/web.py`)

Solo azioni predefinite sul modello; nessun comando arbitrario, nessuna destinazione esterna.

| Metodo e percorso | Corpo | Azione |
|---|---|---|
| `GET /` e `/static/*` | | pannello |
| `GET /api/health` | | `{"ok": true}` |
| `GET /api/state` | | `snapshot()` |
| `GET /api/events?after=N` | | `events(N)` |
| `POST /api/devices/{id}/points/{key}` | `{"value": int}` | `set_point` |
| `POST /api/devices/{id}/force/{key}` | `{"value": int \| null}` | `force` |
| `POST /api/devices/{id}/faults/{fault}` | `{"armed": bool}` | `arm_fault` |
| `POST /api/devices/{id}/online` | `{"online": bool}` | `set_online` |
| `POST /api/devices/{id}/reset` | `{}` | `reset(id)` |
| `POST /api/reset` | `{}` | `reset()` |
| `GET /api/bench/export` | | `export_bench()` (download JSON) |

Difese (il pannello non ha utenti):
- ogni POST vuole `Content-Type: application/json` e l'intestazione `X-Omni-Lab: 1` (un sito esterno non
  può mandarla senza un preflight CORS, che il server non concede);
- `Host` deve essere `127.0.0.1`, `localhost` o `[::1]` (con o senza porta): protezione dal DNS rebinding;
- corpo al massimo 4 KiB, nessuna intestazione CORS, `Cache-Control: no-store` su `/api/*`;
- errori: `{"error": kind, "message": "..."}` con 400 (`illegal_value`, `read_only`, `bad_request`) o 404.

Il pannello legge `/api/state` ogni 500 ms (stato in memoria, non è un client Modbus).

## 10. Avvio (`python -m omni_lab`)

```
python -m omni_lab [--bench FILE] [--http HOST:PORT] [--modbus HOST:PORT] [--lang it|en]
```
Predefiniti: banco `omni_lab/benches/pompe.json`, pannello `127.0.0.1:8080`, Modbus `127.0.0.1:5020`.
Un ticker chiama `bench.tick()` ogni 50 ms. SIGTERM/SIGINT: chiude Modbus e HTTP, esce con 0.
