# Riga di comando, Linux e container (7.32, beta)

Con il comando `omni` (anche `omni-scanner`) fai le stesse letture dell'app da PowerShell e da bash: scansione IP, Modbus TCP e RTU, BACnet/IP, simulatori e cattura dei pacchetti. Funziona su Windows 10 e 11 e su Linux, anche dentro un container. La grafica su Linux è in beta.

## Installazione

| Sistema | Come |
| --- | --- |
| Windows | `omni.exe` sta accanto a `OmniScanner.exe`, nell'installer e nel pacchetto portatile. Nell'installer puoi scegliere **Aggiungi omni al PATH** (non è selezionato di partenza). |
| Linux, solo riga di comando | `pipx install .` dalla cartella dei sorgenti: niente Qt, pochi MB. |
| Linux, app completa (beta) | l'AppImage `Omni-Scanner-<versione>-x86_64.AppImage`, oppure `pip install .[gui]` e `python3 main_qt.py`. |
| Container | `docker build -t omni-scanner .`, poi `docker run --rm omni-scanner --help`. |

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

## Codici di uscita

| Codice | Significato |
| --- | --- |
| 0 | tutto bene |
| 1 | il dispositivo ha risposto con un errore o non ha risposto (timeout, eccezione Modbus, errore BACnet) |
| 2 | comando scritto male, valore non valido, scrittura senza conferma |
| 3 | manca un permesso del sistema (porta seriale, porta sotto la 1024, cattura) |
| 130 | interrotto con Ctrl+C |

## Linux: permessi

- **Porta seriale**: aggiungi il tuo utente al gruppo `dialout` (`sudo usermod -aG dialout $USER`) e rientra.
- **Cattura**: serve `libpcap` (`sudo apt install libpcap0.8`) e il permesso: lancia con `sudo` oppure `sudo setcap cap_net_raw,cap_net_admin=eip <eseguibile>`.
- **Server Modbus**: le porte sotto la 1024 (come la 502) vogliono root; usa la 5020.
- **Non disponibili su Linux**: indirizzi IP aggiunti dal simulatore alla scheda (aggiungili tu con `ip addr add`), apertura di EC-gfxProgram, accesso Distech ricordato, installazione automatica degli aggiornamenti (l'app ti dice che c'è una versione nuova e apre la pagina delle release).

## Container

Il file `compose.yaml` prepara un laboratorio con un server Modbus TCP simulato e un simulatore BACnet. BACnet usa il broadcast: il Who-Is funziona solo con `network_mode: host` (rete dell'host) su Linux. Con Docker Desktop su Windows la rete del container è separata e il Who-Is non trova i dispositivi dell'impianto: lì usa `omni.exe`. Una porta seriale si passa con `--device /dev/ttyUSB0`.
