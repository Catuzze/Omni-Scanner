# Omni-Scanner

[English](README.en.md) · [Manuale italiano](docs/manuale-it.md) · [User guide](docs/manuale-en.md) · [Novità](CHANGELOG.md)

**Diagnostica e collaudo di impianti Modbus TCP, Modbus RTU e BACnet/IP per i tecnici dell’automazione.**

Con Omni-Scanner puoi verificare quali dispositivi rispondono, interpretare i dati di un contatore, seguire una temperatura nel tempo e capire perché una comunicazione si interrompe. La modalità **Demo** permette di provare l’interfaccia con dispositivi simulati, anche senza collegarsi a un impianto.

**Windows 10 e 11 a 64 bit** · Linux in beta · Italiano e inglese · Open source GPL v3 · Sviluppato da [Catalin Dodu](https://github.com/Catuzze)

**[Scarica Omni-Scanner per Windows](https://github.com/Catuzze/Omni-Scanner/releases/latest)** · [Guida all’installazione](#installazione) · [Segnala un problema](https://github.com/Catuzze/Omni-Scanner/issues/new)

![Panoramica di Omni-Scanner con connessioni Modbus e BACnet, dispositivi della sessione e attività recenti](docs/img/panoramica.png)

La **Panoramica** riunisce lo stato delle connessioni, gli allarmi da confermare e le ultime attività. Seleziona un dispositivo per aprirne i dettagli oppure usa le azioni rapide per passare allo strumento che ti serve.

## Cosa fa

| Strumento | A cosa serve |
| --- | --- |
| **Scansione Modbus** | Individua i dispositivi sulla linea e confronta i tempi di risposta e la qualità della comunicazione. |
| **Lettura registri** | Legge registri, coil e ingressi digitali una volta o in continuo. Mostra un’anteprima dei valori da scrivere e consente di esportare i dati in CSV. |
| **Monitor** | Mostra su grafico l’andamento di più grandezze e segnala il superamento delle soglie impostate. |
| **Diagnosi linea** | Riepiloga errori, eccezioni e tempi di risposta per dispositivo, con indicazioni su cosa controllare. |
| **Esplora BACnet** | Organizza dispositivi, oggetti e proprietà in un albero. Mostra valori, unità di misura e registri storici. |
| **Monitor COV e allarmi** | Segue le variazioni di valore segnalate dai dispositivi BACnet e raccoglie le notifiche da confermare. |
| **Server e simulatori** | Riproduce il comportamento di dispositivi Modbus e BACnet per provare un sistema di supervisione sul banco di collaudo. |

## Modbus TCP e RTU

Un contatore può restituire due registri consecutivi per una sola misura. In **Lettura registri** puoi confrontare il dato grezzo con il valore interpretato e vedere come cambia il risultato nei quattro ordini dei byte. Nella schermata, i primi due registri della Demo restituiscono circa **230** con il formato FLOAT32 e l’ordine ABCD.

![Lettura Modbus in tema scuro con registri grezzi, valori FLOAT32 e confronto degli ordini dei byte](docs/img/modbus.png)

La **Mappa di decodifica** associa a ogni misura un nome, un tipo di dato e un’unità. Puoi usare gli indirizzi del manuale del dispositivo con numerazione da zero, da uno o in notazione PLC, come 40001. Durante una lettura continua, **Pausa** conserva i valori e l’ora di acquisizione per consentirti di esaminarli.

## BACnet/IP

In **Esplora** puoi passare dal regolatore ai singoli oggetti e consultarne le proprietà. Per una sonda di temperatura, ad esempio, puoi leggere il valore attuale, seguire le variazioni con il monitor COV oppure aprire il registro storico (*Trend Log*) e confrontare il grafico con gli orari di funzionamento dell’impianto.

![Registro storico BACnet in tema chiaro con il grafico della temperatura ambiente di un ufficio simulato](docs/img/bacnet.png)

La sezione BACnet comprende anche orari settimanali, calendari, priorità di scrittura ed esportazione EDE. In **Strumenti**, il **Controllo dell’impianto** elenca prima della consegna gli oggetti fuori servizio, in guasto o in allarme e le priorità lasciate occupate; **Scritture da file** applica molte scritture da un CSV controllato prima. Oltre a BACnet/IP, Omni-Scanner entra anche in un bus **BACnet MS/TP** con un adattatore RS-485. Le schermate di questa pagina mostrano dati della Demo.

## Rete, traffico e log

La sezione **Rete** riunisce gli host rilevati e le attività della sessione. **Traffico bus** affianca richieste e risposte Modbus, mentre **Ascolto bus** permette di osservare una linea RS-485 senza trasmettere. Il log riporta l’ora e l’esito delle operazioni, così puoi confrontare un’interruzione del grafico con gli errori registrati nello stesso momento.

## Riga di comando, Linux e container

Dalla 7.33 il comando `omni` fa scansione IP, letture e scritture Modbus e BACnet, simulatori e cattura da PowerShell e da bash, con uscita in tabella, JSON o CSV. Gira su Windows e Linux e in un'immagine Docker; su Linux c'è anche l'app completa, in beta, come pacchetto .deb e AppImage. Istruzioni in [Riga di comando, Linux e container](docs/riga-di-comando.md).

## Installazione

1. Apri la [pagina di download](https://github.com/Catuzze/Omni-Scanner/releases/latest) e scarica il file che termina in `-Setup.exe` nella sezione **Assets**.
2. Scegli **Italiano** o **English** nel programma di installazione. L’app usa la stessa lingua al primo avvio e conserva la preferenza salvata durante gli aggiornamenti. Il programma non richiede attivazione.
3. Per una prima prova, seleziona **Modbus**, attiva **Demo** e premi **Connetti**. Apri **Lettura registri** e premi **Leggi** per visualizzare i valori simulati.

Con la 7.29 premi **F1 → Manuale** per aprire il PDF offline nella lingua attiva. **Ctrl+Shift+T** apre gli strumenti rapidi per numeri, indirizzi Modbus, scala, confronto ed errori. Puoi usarli anche senza una connessione.

**Portatile** · Estrai tutto il file `-Portable.zip` in una cartella scrivibile e avvia `OmniScanner.exe`. Tieni insieme `_internal`, `portable.flag` e l’eseguibile. Impostazioni e log si trovano in `Data`. Per aggiornare, chiudi l’app, estrai il nuovo ZIP in una nuova cartella e trasferisci solo `Data`. I dati protetti da Windows restano legati all’utente e al PC di origine. Evita di condividere la cartella Data.

Ogni [release](https://github.com/Catuzze/Omni-Scanner/releases) include l’impronta SHA-256 dell’installer e i sorgenti corrispondenti in `source.zip`.

## Sostieni Omni-Scanner

Se Omni-Scanner ti ha aiutato durante un collaudo o a risolvere un problema sul campo, puoi offrirmi un caffè per sostenere lo sviluppo del progetto. Il contributo è facoltativo e tutte le funzioni restano gratuite.

[![Offrimi un caffè su Ko-fi](https://img.shields.io/badge/Offrimi_un_caff%C3%A8-Ko--fi-00645f?style=for-the-badge&logo=kofi&logoColor=white)](https://ko-fi.com/catalindodu)

## Sviluppo su Windows

Usa Python 3.13 a 64 bit. Da PowerShell, nella cartella del progetto, esegui

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-frontend.txt pytest pyinstaller
python main_qt.py
```

Per verificare le schermate legali e la configurazione usa `python -m pytest tests/test_aiuto.py tests/test_edizioni.py tests/test_lingua.py`. Per creare l'installer installa Inno Setup 6 ed esegui `.\build.bat`. Il risultato si trova in `installer`. Il workflow Windows genera un artefatto su avvio manuale e pubblica una release per i tag v corrispondenti a VERSION.

Per [rigenerare i manuali](docs/README.md) usa Python e LibreOffice.

## Licenza

Copyright © 2026 Catalin Dodu. Omni-Scanner è distribuito secondo la [GNU General Public License, esclusivamente versione 3](LICENSE) (SPDX `GPL-3.0-only`), senza garanzia nei limiti consentiti dalla legge.

I [componenti di terze parti](frontend/assets/licenze/terze-parti.txt) conservano le rispettive licenze. I dati dei produttori provengono dal registro IEEE Registration Authority. Il file di configurazione grafica e le immagini dell'app sono in `edizioni/omni`.

Puoi usare Omni-Scanner anche in azienda e rivendere copie nel rispetto della GPL. Per distribuire un prodotto derivato con termini diversi o richiedere assistenza a pagamento, consulta [Licenze commerciali e servizi](COMMERCIAL.md). Per presentare una distribuzione indipendente, leggi la [guida al nome e al logo](TRADEMARK.md).

## Contributi

Per segnalare problemi o proporre modifiche, segui la [guida ai contributi](CONTRIBUTING.md). Prima di integrare contributi esterni chiediamo l’accettazione esplicita del [CLA](CLA.md). L’autore mantiene i propri diritti e autorizza anche la distribuzione del contributo sotto licenze proprietarie.
