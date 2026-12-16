# Omni-Scanner

Omni-Scanner è uno strumento open source per i tecnici che collaudano impianti e diagnosticano problemi di comunicazione su reti **Modbus TCP, Modbus RTU e BACnet/IP**.

Puoi individuare i dispositivi collegati, leggere i registri Modbus, esplorare gli oggetti BACnet e seguire l’andamento dei valori su grafici in tempo reale. I simulatori integrati ti permettono di provare una configurazione anche senza i dispositivi fisici.

L’applicazione è disponibile in italiano e inglese per Windows 10 e 11 a 64 bit.

Dalla versione 7.26.0 il programma è libero e non richiede attivazione. Le versioni precedenti conservano le condizioni originali.

## Installazione

Nella pagina [Release](https://github.com/Catuzze/Omni-Scanner/releases) ogni nuova versione Windows include un installer, la sua impronta SHA-256 e i sorgenti corrispondenti. Se hai già installato la versione 7.25.1, esegui manualmente il primo aggiornamento. Il programma conserva la cartella dati e l'identificatore di installazione.

## Sviluppo su Windows

Usa Python 3.13 a 64 bit. Da PowerShell, nella cartella del progetto, esegui

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-frontend.txt pytest pyinstaller
python main_qt.py
```

Per verificare le schermate legali e la configurazione usa `python -m pytest tests/test_aiuto.py tests/test_edizioni.py tests/test_lingua.py`. Per creare l'installer installa Inno Setup 6 ed esegui `.\build.bat`. Il risultato si trova in `installer`. Il workflow Windows genera un artefatto su avvio manuale e pubblica una release per i tag v corrispondenti a VERSION.

## Licenza

Copyright © 2026 Catalin Dodu. Omni-Scanner è distribuito secondo la [GNU General Public License, esclusivamente versione 3](LICENSE) (SPDX `GPL-3.0-only`), senza garanzia nei limiti consentiti dalla legge.

I [componenti di terze parti](frontend/assets/licenze/terze-parti.txt) conservano le rispettive licenze. I dati dei produttori provengono dal registro IEEE Registration Authority. Il file di configurazione grafica e le immagini dell'app sono in `edizioni/omni`.

Puoi usare Omni-Scanner anche in azienda e rivendere copie nel rispetto della GPL. Per distribuire un prodotto derivato con termini diversi o richiedere assistenza a pagamento, consulta [Licenze commerciali e servizi](COMMERCIAL.md). Per presentare una distribuzione indipendente, leggi la [guida al nome e al logo](TRADEMARK.md).

## Contributi

Per segnalare problemi o proporre modifiche, segui la [guida ai contributi](CONTRIBUTING.md). Prima di integrare contributi esterni chiediamo l’accettazione esplicita del [CLA](CLA.md). L’autore mantiene i propri diritti e autorizza anche la distribuzione del contributo sotto licenze proprietarie.
