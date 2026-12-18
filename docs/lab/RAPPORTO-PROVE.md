# Omni-Scanner Lab — rapporto delle prove (agente E)

- Data: 18/12/2026. SHA di partenza: `038efc47625200fc897576651a3ab8ae294d3f6f` (più i file non ancora in commit del Lab).
- Ambiente: Linux (sandbox), Docker 29.9.3, Python 3.13, immagine `omni-scanner-lab:local` già costruita (non ricostruita), Chromium via Playwright.
- Come: `python3 tools/lab_collaudo.py` contro il contenitore (up -d senza --build) e contro un processo vero; il browser solo per T1/T2/T3. Esito completo in JSON: `/tmp/lab-scratch/collaudo-docker.json` (non nel repository).

## Esito T1–T8

| Prova | Esito | Prova osservabile |
|---|---|---|
| T1 Due pompe ferme, SIMULAZIONE | SUPERATA | Browser: badge «SIMULAZIONE», «Pompa 1 / Pompa 2 · Ferma», ID 1 e 2; client: `read coil/discrete/holding/input` = 0 0 0 / 500 / 0 su entrambi |
| T2 Scrittura 750 e rifiuto 1001 | SUPERATA | `lab_client --unit 1 write holding 0 750` → pannello ID 1 «75,0» (grezzo 750), ID 2 «50,0» (grezzo 500); `write holding 0 1001` → eccezione 03, valore resta 750; dal pannello 1001 → HTTP 400 |
| T3 Avvio a browser chiuso | SUPERATA | Scritto 750 e coil 0 = 1 a browser chiuso: subito feedback 0, velocità 0; dopo 2,0 s feedback 1, velocità 750. Aperto il pannello: «In marcia», velocità 75,0 %, grezzo 750 (coincide); ID 2 invariato |
| T4 Mancata partenza su ID 2 | SUPERATA | Dopo 2,0 s: comando 1, feedback 0, guasto 1, velocità 0; ID 1 invariato (0,0,0,500,0) |
| T5 Ripristino e partenza normale | SUPERATA | Reset ID 2: guasto 0, comando 0; nuovo avvio: dopo 2,0 s feedback 1, velocità 400, guasto 0; ID 1 invariato |
| T6 Stop/reset durante il ritardo ×3 | SUPERATA | Tre giri (comando 0; reset ID 1; reset globale) nel ritardo: per 3 s oltre la scadenza feedback e velocità restano 0, fase non `running` |
| T7 Limiti e isolamento | SUPERATA (con riserve, sotto) | Vedi sotto |
| T8 Arresto e riavvio | SUPERATA | `down`: nessun contenitore (`docker ps -a` vuoto), rete `omni-lab` rimossa, bind su 127.0.0.1:8080 e :5020 riuscito; `up -d` con la pompa 1 prima in marcia: poi ID 1 e 2 a 0 / 0 0 / 500 / 0, fase `stopped`; `down` finale; porta 5020 → connessione rifiutata |

Dettagli T7:
- Porte pubblicate solo su 127.0.0.1 (`docker port`: `5020/tcp -> 127.0.0.1:5020`, `8080/tcp -> 127.0.0.1:8080`; `docker inspect`: HostIp 127.0.0.1, utente `omni`, filesystem in sola lettura, `CapDrop ALL`).
- Socket in ascolto del processo: verificati solo nel processo locale della prova automatica (via `/proc`: solo le due porte attese). In Docker non verificati dallo strumento (il flag `--pid` vale per processi sull'host); sonda dall'indirizzo non-loopback del PC: porte chiuse.
- Verifica statica (grep di urllib/http.client/requests/connect/create_connection/fetch/subprocess/URL assolute in `omni_lab/`): nessun client di rete in uscita; l'unico `fetch(path)` di `static/app.js` usa percorsi `/api/...` della stessa origine. Non è una prova dinamica: nessuna cattura del traffico in uscita dal contenitore.
- Scritture dal protocollo su indirizzi non mappati (FC05/06/15/16 su offset di ingressi o inesistenti) → eccezione 02, stato invariato; il pannello rifiuta `speed_fb` e `fault` (HTTP 400). Difese del pannello: senza `X-Omni-Lab` 403, `text/plain` 415, `Host` estraneo 403, `Origin` estranea 403, punto inesistente 404.
- Registro eventi: dopo 1843 eventi `/api/events` restituisce 200 righe (`events_max` 200).

## Regressioni e prove automatiche

| Prova | Risultato |
|---|---|
| `tests/test_cli_sim.py test_cli_modbus.py test_cli_base.py` | 74 superate, 1 saltata |
| `tests/test_cli_parita.py` | non eseguibile: errore in raccolta, `ModuleNotFoundError: PySide6` (importa `tests/test_backend_e2e.py`); ambiente, non codice |
| `tests/test_lab_*.py` (tutte) | 107 superate in ~35 s |
| `tests/test_lab_collaudo.py` (nuovo) | 5 superate in ~30 s: T1–T7 contro un processo vero (porte libere dopo SIGINT, codice 0), T6 tre giri, T8 arresto + ripartenza, porta occupata → codice 3, client senza import del modello |
| `python3 -m omni_cli sim modbus --port <libera> --duration 3` | parte e si ferma, codice 0 |
| `docker compose -f compose.yaml config` | codice 0 |
| `git diff HEAD` fuori da omni_lab/ e docs/lab/ | nessun file esistente toccato da me |

La CLI esistente come client indipendente: `python3 -m omni_cli modbus read ... --slave 1 --table holding --address 0` → 750; le cinque righe della GUIDA-RAPIDA (write holding, write coils, read discrete `--count 2`, read input, dopo 2 s) eseguite una per una funzionano (con `python3 -m omni_cli` al posto di `omni`): prima feedback 0/velocità 0, dopo 2 s feedback 1/velocità 750.

## Non provato

- Windows e Docker Desktop (pubblicazione delle porte, `127.0.0.1` su macOS/Windows).
- La build dell'immagine (`up --build`): in questa sessione passa dal proxy solo con la CA del proxy; è stata usata l'immagine già costruita.
- Traffico in uscita dal contenitore catturato dinamicamente (solo analisi statica); la rete `omni-lab` è un bridge normale: l'uscita verso Internet dipende da Docker, non da `compose.lab.yaml`.
- Prova con un browser diverso da Chromium, EN, tema scuro (solo viste di T1/T2 in chiaro/IT).
- `test_cli_parita.py` (manca PySide6).

## Bug e note trovati

1. **Il reset non azzera i contatori delle richieste** (`omni_lab/model.py`, `requests` del dispositivo; `reset()`): dopo «Reset di tutto il banco» il pannello mostra ancora «1353 letture · 272 scritture · 6 rifiutate». Passi: scrivi/leggi qualcosa, `POST /api/reset`, apri il pannello. Atteso (a mio giudizio, «ripartenza dai valori iniziali»): contatori a 0, oppure dichiarare nel contratto che restano. Il contratto §5 non lo dice: gravità bassa. **Corretto dal coordinatore**: il reset azzera i contatori (contratto §5 aggiornato, prova `test_reset_azzera_i_contatori_delle_richieste`).
2. **GUIDA-RAPIDA**: i comandi usano `omni`, che esiste solo se la CLI è installata; dai sorgenti serve `python3 -m omni_cli`. Il resto (opzioni, `--table coils`, `--count`, `--yes`) è corretto. **Corretto**: le guide IT/EN lo dicono.
3. Il `Content-Type` di T7/`Host` estraneo risponde 403 (non 421): coerente col contratto, solo annotato.


## Ripetizione finale (coordinatore)

Dopo le correzioni: immagine ricostruita, `docker compose -f compose.lab.yaml up -d` → healthy, `python3 tools/lab_collaudo.py` → T1–T7 SUPERATE (codice 0), `down` → nessun contenitore. Prove automatiche `tests/test_lab_*.py`: 113 superate.
