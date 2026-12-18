# Lab L0 — inventario del codice esistente

Riferimento: stato del repository alla consegna dell'agente A. Riferimenti `file:riga` verificati sul codice letto.

## 1. Modbus: cosa c'è e cosa si riusa

| Parte | Dove | Riuso per il Lab |
|---|---|---|
| `_MultiSlaveServer` (pymodbus `ModbusTcpServer` + un `SimDevice` per ID) | `omni_cli/sim_cmd.py:171-224` | **No.** Dati e comportamento fissi, vedi §2. Resta com'è per `omni sim modbus`. |
| `_modbus_values()` (holding[i]=i, input[i]=1000+i, bit alternati, 200 per tabella) | `sim_cmd.py:162-166` | No: il Lab parte dai `initial` del profilo. |
| `check_tcp_bind()` (messaggi chiari: porta occupata, permesso negato) | `sim_cmd.py:143-159` | **Idea sì, codice no**: dipende da `CliError`/`tr`/Qt-free ma da `omni_cli`. `ModbusTcpAdapter.start()` fa lo stesso nel suo thread (`ModbusStartError` con `kind` busy/permission/bind). |
| `_wait_until_stopped` / `Stopper` | `sim_cmd.py:35-70` | Idea (SIGINT/SIGTERM) per `__main__`, scritta dal coordinatore. |
| `ModbusServerEngine` (server dell'app, 1 slave, datastore pymodbus condiviso, RTU, simulazione con segnali, replay, log) | `core/modbus.py:2519-3600` | **No.** Un solo `device_id` (`:2532`), datastore pymodbus come fonte di verità (`_read/_write` `:3271-3310` passano da un server headless), importa `tr`/i18n e propaga le scritture tra runtime (`:2715`). Il Lab vuole il modello come unica fonte. |
| `_OnlyOwnDevice` (ID non proprio → `NoSuchIdException`) | `core/modbus.py:2426` | Nota utile: **su TCP pymodbus risponde con l'eccezione 0x0B**, non col silenzio. Il contratto vuole il timeout → serve un server a parte. |
| `check_range` (limiti di indirizzo con messaggi) | `core/modbus.py:3184` | Concetto simile a `illegal_address`; il Lab lo decide nel modello. |
| `core/decoding.py` (decodifica registri float/int, ordini parole, mappe, `parse_address`) | `decoding.py:65-620` | **Non ora** (L1 ha solo `bool`/`uint16`). Utile in L2/L3 per tipi a 32 bit e per mostrare valori; dipende da `core.i18n`. |
| `core/signals.py` (Constant, Random, Sine, Ramp, Step, Noisy, CsvReplay, `make_signal`) | `signals.py:20-399` | **Non ora.** Il comportamento `pump` è a eventi, non a forme d'onda. Riusabile per sensori simulati in L2. Puro Python, importa solo `tr`. |
| `tests/test_cli_sim.py` | 11 prove (2 sono Modbus: `:199`, `:217`) | Modello di prova (processo vero, porta libera). Non lo tocchiamo: resta verde. |

Dipendenza trasversale: `core.i18n.tr` è importato da tutto `core/`; il contratto dice che `omni_lab` importa `core/` solo se serve davvero → oggi niente.

## 2. Prova di indipendenza degli slave di `_MultiSlaveServer`

Script `/tmp/lab-scratch/indep.py`: server su loopback con slave 1 e 2, client pymodbus vero.

| Prova | Esito |
|---|---|
| Scrivo holding[5]=4242 su ID 1, rileggo ID 1 e ID 2 | ID 1 = 4242, **ID 2 = 5** (invariato) |
| Scrivo coil[2]=1 su ID 1, leggo ID 2 | ID 1 = True, **ID 2 = False** |
| Lettura su ID 9 (non esiste) | **eccezione 0x0B**, non timeout |
| Lettura holding[500] / scrittura 500 (oltre i 200) | eccezione 02 |

Conclusione: **i dati sono indipendenti per ID** (un `SimDevice` con blocchi propri per ciascuno); non lo si deduce dalla presenza di più ID, lo mostra la prova.

Limiti del motore esistente per il Lab:
- valori di partenza fissi e identici per tutti gli slave (`_modbus_values`), nessun `initial` per punto;
- nessun comportamento: i `feedback` non seguono i comandi (nessuna pompa, ritardi, guasti);
- nessuna validazione dei limiti (min/max): ogni uint16 è accettato → mai eccezione 03 sul valore;
- una sola mappa 0–199 uguale per le 4 tabelle: non esistono punti mancanti né sola lettura (FC05/FC06 su discrete/input non esistono comunque, ma holding "r" sì nel modello);
- ID sconosciuto → 0x0B, ID "scollegato" non esiste, nessun silenzio per slave;
- nessun evento/registro delle richieste, nessuna forzatura;
- il datastore è dentro pymodbus: il pannello non può leggere/scrivere lo stesso stato senza passare dal protocollo.

## 3. Via scelta per `omni_lab/modbus_tcp.py`

Server TCP scritto a mano su `asyncio.start_server` con parser MBAP (≈250 righe, solo libreria standard). Motivo: in pymodbus 3.16 la risposta a un ID sconosciuto è decisa dentro il server (eccezione 0x0B su TCP), non dal datastore; un datastore/contesto personalizzato potrebbe leggere e scrivere dal modello ma non può ottenere il **silenzio per slave** richiesto dal contratto, né evitare la copia dei dati nel formato pymodbus. Il protocollo necessario (FC01-06, 15, 16) è piccolo e la prova con un client pymodbus vero ne verifica la compatibilità. Nessun import di pymodbus nel server: resta solo come client nelle prove.

## 4. BACnet (censimento per L2, nessun codice)

`core/bacnet_sim.py` (1808 righe, BACpypes3):
- **Profili** (`PROFILES` `:125`): Regolatore ambiente, Centrale termica, Contatore energia, Luci di piano, Fan coil; più "Personalizzato" (`CUSTOM_PROFILE`, fino a 500 punti, `normalize_point`/`custom_objects`), "Carico COV" (`COV_LOAD_PROFILE`) e Demo (`DEMO_DEVICES` `:231`, router IP/MS-TP).
- **Oggetti**: ai/ao/av(c)/bi/bo/bv(c)/msi/mso/msv(c), trend log, schedule, calendar, notification class, file; allarmi (`alarm=` nei punti) e COV.
- **Porte**: un dispositivo = una `Application` su una porta UDP (`start_ip(interface, port, instance, name, profile)` `:1284`); più dispositivi = più porte (`omni sim bacnet` usa porte consecutive). `start_bbmd`, `start_router`, `start_routed`, `start_virtual` (rete virtuale senza socket).
- **Guasti**: `DEVICE_FAULTS` (`:76`: offline, slow, readonly…) via `set_device_fault`, `OBJECT_FAULTS` (`:78`: fault, frozen, oos) via `set_object_fault(instance, key, fault, on)`.
- **Ticker**: `SimulatedDevices` avvia un ticker di 1 s (`TICK_S`) che sposta segnali, storico e impianto; il tempo è `time.monotonic()` (`_t0`), non iniettabile.
- **Scritture**: `Commandable` con array delle priorità (BV/MSV comandabili, `:247-258`); il client con priorità vince sul relinquish-default.

`core/bacnet_plant.py` (423 righe): `Plant` e sottoclassi (`RoomPlant`, `BoilerPlant`, `FanCoilPlant`, `MeterPlant`, `LightsPlant`, `PLANTS` `:416`, `make_plant`) fanno seguire alle misure comandi e setpoint (`update(t, dt)`); `held(obj)` blocca chi è fuori servizio/forzato/guasto; `FeedbackBinaryOutput` + `CommandFailureAlgorithm` generano «comando non eseguito».

Come agganciare al contratto (idea, non fatta):
- `Device` del Lab con `protocol: "bacnet-ip"` e un `behavior` che istanzia `SimulatedDevices.start_ip` su una porta; i punti del profilo L2 si mappano su oggetti BACnet (`table` → tipo oggetto, `offset` → istanza).
- Pannello: `force`/`arm_fault`/`set_online` ↔ `set_object_fault` / `set_device_fault("offline")`.
- `read`/`write` del modello per BACnet non passano da un'interfaccia sincrona: `SimulatedDevices` gira in un loop asyncio proprio e BACpypes3 è la fonte dei valori → **modello e protocollo avrebbero due stati** (diverso dal Modbus del Lab). Servirebbe un adattatore che legga/scriva gli oggetti nel loop BACpypes3 o un comportamento che li alimenti dal modello.

Limiti: dipende da BACpypes3 e da Qt-free ma non da `omni_lab`; tempo non iniettabile (prove deterministiche difficili); eventi `events` solo 50 comandi, formato diverso da quello del contratto; richiede interfaccia IP/maschera e UDP (in Docker serve rete adatta); impianto e profili pensati per i tecnici dell'app, con testi tradotti via `tr`; `COV_PENDING_MAX` (250) da rispettare con molte notifiche.
