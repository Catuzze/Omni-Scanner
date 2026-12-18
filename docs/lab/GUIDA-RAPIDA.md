# Omni-Scanner Lab — guida rapida

Il Lab è un **banco di simulazione**: finti dispositivi BMS (oggi due pompe Modbus TCP) con un pannello
web, per provare Omni-Scanner e i tuoi strumenti senza toccare un impianto vero. È solo simulazione:
non si collega a nessun impianto e non apre connessioni verso l'esterno.

## Requisiti

- Docker (Docker Desktop su Windows e macOS, oppure Docker Engine su Linux) con Compose.
- Oppure solo Python 3.13 e `pymodbus` (vedi «Senza Docker»).

## Avvio, stato, arresto

Dalla cartella del repository:

```
docker compose -f compose.lab.yaml up -d --build   # costruisce e avvia
docker compose -f compose.lab.yaml ps              # stato: deve diventare "healthy"
docker compose -f compose.lab.yaml down            # ferma e toglie il contenitore
```

Il pannello è su **http://127.0.0.1:8080**. Il server Modbus TCP è su **127.0.0.1:5020**.
Allo stop o al riavvio i dispositivi ripartono dai valori iniziali (pompe ferme): nulla si salva su disco.

## Banco di partenza

Due pompe: **Modbus ID (slave) 1 e 2**, ognuna con i suoi valori. Puoi montare un tuo banco JSON in sola
lettura: vedi le righe commentate in `compose.lab.yaml` (`--bench /banchi/mio.json`).

## Mappa della pompa

Indirizzi **a base zero** (quelli di protocollo). Tra parentesi la notazione «a numeri» (00001, 10001,
30001, 40001).

| Tabella | Indirizzo | Notazione | Punto | Accesso |
|---|---|---|---|---|
| Coil | 0 | 00001 | Comando marcia | lettura/scrittura |
| Discrete input | 0 | 10001 | Feedback marcia | sola lettura |
| Discrete input | 1 | 10002 | Guasto simulato | sola lettura |
| Holding register | 0 | 40001 | Richiesta velocità (0–1000 = 0,0–100,0 %) | lettura/scrittura |
| Input register | 0 | 30001 | Velocità effettiva (0,1 %) | sola lettura |

Un indirizzo non elencato non esiste (eccezione Modbus 02); un valore fuori da 0–1000 è rifiutato
(eccezione 03).

## Prova di riferimento: la pompa parte dopo 2 secondi

Con il Lab acceso, in un altro terminale (CLI `omni` installata; dai sorgenti scrivi `python3 -m omni_cli` al posto di `omni`. La porta è la 5020, lo slave la pompa 1):

```
# 1. richiesta di velocità al 75,0 % (grezzo 750)
omni modbus write --host 127.0.0.1 --port 5020 --slave 1 --table holding --address 0 --value 750 --yes
# 2. comando di marcia
omni modbus write --host 127.0.0.1 --port 5020 --slave 1 --table coils --address 0 --value 1 --yes
# 3. subito dopo: feedback 0 e velocità 0 (la pompa sta partendo)
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table discrete --address 0 --count 2
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table input --address 0
# 4. dopo 2 secondi: feedback 1 e velocità 750
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table discrete --address 0 --count 2
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table input --address 0
```

Ora la **«Mancata partenza»**:

1. Ferma la pompa: scrivi 0 sulla coil 0.
2. Nel pannello, sulla Pompa 1, attiva il guasto «Mancata partenza».
3. Riscrivi 1 sulla coil 0 e leggi dopo 2 secondi: feedback 0, velocità 0, **guasto simulato 1** (discrete
   input 1); il comando resta 1.
4. Con il guasto memorizzato una nuova partenza è bloccata, anche disarmando la modalità.
5. **Reset**: dal pannello (reset della pompa o globale). Cancella guasto, modalità e forzature e
   riporta i valori iniziali.

Il pannello mostra anche il registro delle richieste (letture, scritture, rifiuti) e permette di forzare
un valore letto dal client o di scollegare il dispositivo (il client va in timeout).

## Senza Docker

Dal repository, con Python 3.13 e `pip install "pymodbus>=3.14,<4"`:

```
python -m omni_lab
```

Di partenza pannello su 127.0.0.1:8080 e Modbus su 127.0.0.1:5020. Opzioni: `--bench FILE`,
`--http HOST:PORT`, `--modbus HOST:PORT`, `--lang it|en`.

## Sicurezza

- Le porte sono pubblicate **solo su 127.0.0.1**: le vede soltanto il tuo PC. Dentro il contenitore il Lab
  ascolta su 0.0.0.0 (è l'unico modo per essere raggiunti), ma lo decide la pubblicazione.
- Il contenitore gira senza privilegi (utente 1000, filesystem in sola lettura, nessuna capability, nessun
  socket Docker, rete propria).
- Il Modbus **non ha autenticazione**. Per aprirlo a un'altra macchina di una **LAN di banco isolata**,
  cambia in `compose.lab.yaml` `"127.0.0.1:5020:5020"` in `"5020:5020"` (tutte le schede) o
  `"192.168.1.50:5020:5020"` (una scheda sola). **Non farlo su reti di produzione**: chiunque nella rete
  potrebbe leggere e scrivere i finti registri e scambiarli per dispositivi veri. Il pannello (8080) lascia
  il suo controllo sull'intestazione Host: tienilo su 127.0.0.1.

## Limiti di L1

- Solo Modbus TCP (BACnet/IP arriverà dopo) e solo il comportamento «pompa».
- Tipi di punto: bool e uint16. Nessuna rampa di velocità: la velocità effettiva segue la richiesta subito.
- Nessun salvataggio dello stato: a ogni avvio si riparte da zero.
- Con Docker Desktop su Windows e macOS la porta pubblicata su 127.0.0.1 è raggiungibile dal PC, non da
  altre macchine, finché non la apri tu come descritto sopra.
