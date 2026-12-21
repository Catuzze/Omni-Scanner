# Riga di comando, Linux e container (7.33, beta)

Con il comando `omni` (anche `omni-scanner`) fai le stesse letture dell'app da PowerShell e da bash: scansione IP, Modbus TCP e RTU, BACnet/IP, simulatori e cattura dei pacchetti. Funziona su Windows 10 e 11 e su Linux, anche dentro un container. Su Linux c'è anche l'app completa, in beta.

## Installazione

| Sistema | Come |
| --- | --- |
| Windows | `omni.exe` sta accanto a `OmniScanner.exe`, nell'installer e nel pacchetto portatile. Nell'installer puoi scegliere **Aggiungi omni al PATH** (non è selezionato di partenza). |
| Ubuntu 22.04 o successivo, Debian 12 o successivo (beta) | il pacchetto `omni-scanner_<versione>_amd64.deb`: `sudo apt install ./omni-scanner_*_amd64.deb`. Trovi l'app nel menu e `omni` nel terminale. |
| Altre distribuzioni a 64 bit, con glibc 2.35 o successiva (beta) | il file `Omni-Scanner-<versione>-x86_64.AppImage`: rendilo eseguibile (`chmod +x`) e aprilo, senza installare niente. |
| Linux, solo riga di comando | `pipx install .` dalla cartella dei sorgenti, con Python 3.13: niente Qt, pochi MB. |
| Container | `docker build -t omni-scanner .`, poi `docker run --rm omni-scanner --help`. |

L'AppImage contiene anche la riga di comando: `./Omni-Scanner-<versione>-x86_64.AppImage omni scan 192.168.1.0/24`. Se la chiami da un collegamento di nome `omni`, basta il comando:

```bash
sudo ln -s "$PWD"/Omni-Scanner-*-x86_64.AppImage /usr/local/bin/omni
```

Se manca FUSE (per esempio in un container) aggiungi `--appimage-extract-and-run` subito dopo il nome del file. Su un server senza schermo usa solo `omni`.

Nomi del comando: con pip o pipx `omni` e `omni-scanner` (sono lo stesso comando); su Windows, nell'installer e nel portatile, solo `omni.exe`; dai sorgenti `python -m omni_cli`.

## Comandi

```bash
omni scan 192.168.1.0/24 --ports 502,47808
omni modbus read --host 192.168.1.20 --slave 1 --table holding --address 0 --count 2 --type float32
omni modbus read --serial /dev/ttyUSB0 --baud 19200 --parity E --slave 3 --table input --address 0 --count 10
omni modbus write --host 192.168.1.20 --table holding --address 10 --value 21.5 --type float32
omni bacnet whois --interface 192.168.1.10/24 --details
omni bacnet read 1234 analog-value,3 --interface 192.168.1.10/24
omni bacnet write 1234 analog-value,3 21.5 --priority 8 --interface 192.168.1.10/24
omni sim bacnet --interface 127.0.0.1/8 --profile Demo
omni sim modbus --interface 127.0.0.1 --port 5020
omni capture --list
omni capture -i eth0 -f "udp port 47808" -s 60 -o bacnet.pcap
```

`omni <comando> --help` spiega tutte le opzioni. Con `--lang it` o `--lang en` scegli la lingua dei messaggi; senza, vale quella del sistema.

- **Uscita**: `--format table` (di partenza), `json` per gli script, `csv` per Excel. I valori sono sempre pieni, mai arrotondati. Avanzamento e messaggi vanno su stderr, i risultati su stdout.
- **Scritture**: chiedono conferma. Da uno script senza terminale la scrittura si fa solo con `--yes`.
- **Simulatori**: ascoltano solo sull'interfaccia che indichi (`--interface`), mai su tutte. Usali su un banco isolato.

PowerShell legge il JSON con `ConvertFrom-Json`:

```powershell
$valori = omni modbus read --host 192.168.1.20 --address 0 --count 4 --format json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { Write-Error "lettura non riuscita" }
```

In bash con `jq`:

```bash
omni bacnet whois --interface 192.168.1.10/24 --format json | jq -r '.[].instance'
```

Con `--out -` la cattura va a un altro programma, in formato PCAP:

```bash
sudo omni capture -i eth0 --out - | gzip > bacnet.pcap.gz
```

## Codici di uscita

| Codice | Significato |
| --- | --- |
| 0 | tutto bene |
| 1 | il dispositivo ha risposto con un errore o non ha risposto (timeout, eccezione Modbus, errore BACnet) |
| 2 | comando scritto male, valore non valido, scrittura senza conferma |
| 3 | manca un permesso del sistema (porta seriale, porta sotto la 1024, cattura) |
| 130 | interrotto con Ctrl+C |

## Linux: permessi

Non avviare l'app con `sudo`: chiede la password di amministratore solo quando serve.

- **Porta seriale**: aggiungi il tuo utente al gruppo `dialout` (`sudo usermod -aG dialout $USER`; su Arch e openSUSE il gruppo può essere un altro, l'app ti dice quale), poi esci dalla sessione e rientra.
- **Cattura**: nell'app premi Avvia e conferma con la password nella finestra del sistema. Dal terminale usa `sudo omni capture`. libpcap è già nei pacchetti; con pipx installala tu (`sudo apt install libpcap0.8`).
- **Indirizzi IP del simulatore**: l'app li aggiunge alla scheda con la stessa richiesta della password. Spariscono al riavvio, o quando premi Togli gli IP aggiunti.
- **Aggiornamenti**: l'AppImage si scarica la versione nuova e si sostituisce da sola. Con il .deb l'app apre la pagina delle release.
- **Server Modbus**: le porte sotto la 1024 (come la 502) vogliono root; usa la 5020.
- **Non disponibili su Linux**: apertura di EC-gfxProgram e accesso Distech ricordato.

## Container

Il file `compose.yaml` prepara un laboratorio di prova; il processo nel container gira come utente senza privilegi (1000).

- **Modbus** (sempre): `docker compose up --build` avvia un server Modbus TCP simulato. Dentro il container ascolta su `0.0.0.0`, ma la porta è pubblicata solo sul tuo PC (`127.0.0.1:5020`): provalo con `omni modbus read --host 127.0.0.1 --port 5020 --address 3`. Per aprirlo apposta alla LAN di banco cambia la riga `ports` in `"5020:5020"` (tutte le schede) o `"192.168.1.50:5020:5020"` (una scheda sola); il simulatore non ha autenticazione, quindi solo su una rete isolata.
- **BACnet** (a parte): è nel profilo `bacnet` e non parte da solo. Copia `.env.example` in `.env`, scrivi `OMNI_BACNET_INTERFACE=IP/MASCHERA` con la scheda del banco (per esempio `192.168.1.50/24`) e lancia `docker compose --profile bacnet up --build`. Senza la variabile il servizio si ferma subito con un messaggio che lo dice (codice 2).
- **Limiti di BACnet**: il Who-Is è un broadcast, che con la rete bridge di Docker non passa; il servizio usa `network_mode: host`, che funziona solo su Linux. Con Docker Desktop su Windows o macOS la «rete host» è quella della macchina virtuale e il Who-Is non trova i dispositivi dell'impianto: lì usa `omni` installato sul PC.
- Una porta seriale si passa con `--device /dev/ttyUSB0`.

## Valori non finiti nel JSON

Il JSON dell'uscita è sempre standard: mai `NaN` o `Infinity`. Un valore non finito (per esempio un FLOAT32 con registri `0x7FC0 0x0000`) diventa `"value": null`, e `"status"` dice quale era: `"NaN"`, `"+Inf"` o `"-Inf"`.

- Nelle letture Modbus la chiave `status` c'è sempre: `"ok"` per i valori normali, così lo schema non cambia da una riga all'altra. Vale anche per `--watch` (una riga JSON per lettura) e per il CSV (colonna `status`).
- Interi anche a 64 bit, registri grezzi (`raw`), nomi delle chiavi e annidamenti restano come sono.
- Nel CSV e nella tabella il valore si scrive `NaN`, `+Inf`, `-Inf`.
- `--lang` cambia solo i messaggi su stderr, mai chiavi o valori del JSON.

**Scritture Modbus**: il valore deve stare nell'intervallo del tipo (`uint16` 0..65535, `int16` -32768..32767, e così per 32 e 64 bit). Decimale, esadecimale (`0xFFFF`) e binario (`0b101`) valgono per quello che scrivi: `0xFFFF` come `int16` è 65535, quindi rifiutato (usa `-1`). Con più valori, se uno è sbagliato non si scrive niente (codice 2, prima di conferma e collegamento). Le abbreviazioni delle opzioni (`--y`) non esistono: `--yes` si scrive intero (`-y` in BACnet).
