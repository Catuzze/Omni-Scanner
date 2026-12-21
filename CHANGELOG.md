# Novità / Release notes

## Prossima versione / Next release

- **Tabelle più facili da leggere**: i testi a sinistra, i numeri a destra, con il titolo della colonna allineato ai valori.
- **Strumenti BACnet in quattro viste**: Ricerca e reti, BBMD, Controllo dell'impianto e Scritture da file, invece di una pagina lunga da scorrere.
- **Barra in alto anche nella sezione Rete**, con le schede di rete del PC e lo stato di scansione e cattura: il titolo delle pagine non salta più passando da una sezione all'altra. Da collegati, il riepilogo della connessione sta in una capsula di vetro.
- **Panoramica**: la scheda Modbus conta anche gli slave che hanno risposto a Lettura registri e al Monitor, e li elenca fra i dispositivi della sessione. La scheda Rete mostra le schede di rete.
- **Dettagli in un pannello laterale**: il doppio clic su un host dello Scanner IP e Identifica dispositivo (FC43) aprono i dettagli a destra, con la tabella ancora in vista.
- Il log chiuso mostra l'ultima riga della sezione aperta; un errore o un avviso di un'altra sezione resta in vista.
- Un solo pulsante evidenziato per vista, pulsanti alti come i campi accanto, stati vuoti uguali in tutte le tabelle e, in Esplora, le azioni dell'oggetto accanto al nome.

**English** · Tables align text left and numbers right. BACnet Tools is split into four views (Search and networks, BBMD, Site check, Writes from file). The Network section has its own top bar with the PC adapters and scan or capture status, so page titles stay in place; when connected, the connection summary sits in a glass capsule. Overview counts Modbus slaves that answered Read registers or the Monitor. IP Scanner host details and Identify device (FC43) open in a side panel. The collapsed log shows the last line of the open section, while errors and warnings from other sections stay visible. One highlighted button per view, buttons as tall as the fields next to them, consistent empty states, and object actions next to the name in Explore.

## 7.32.0

- **BACnet MS/TP dalla seriale.** Nella barra BACnet scegli MS/TP, la porta dell'adattatore RS-485, la velocità e il MAC del PC: Omni-Scanner entra nell'anello come master e cerca, legge e scrive come su BACnet/IP. Dopo l'avvio il log dice se il token arriva. La porta resta riservata: Modbus RTU, il server RTU e l'ascolto non la aprono finché BACnet è attivo.
- **Controllo dell'impianto** in BACnet → Strumenti: oggetti fuori servizio, affidabilità diversa da no-fault-detected, allarmi, guasti, forzature locali, priorità occupate e COV increment a 0, per tutti i dispositivi trovati o per un elenco. Filtri, doppio clic per aprire l'oggetto, Rilascia la priorità ed esportazione CSV.
- **Scritture da file**: un CSV con dispositivo, oggetto, proprietà, valore e priorità. Il file si controlla tutto prima di scrivere; l'esito di ogni riga va nel log.
- Le proprietà proprietarie note di Siemens, Sauter, Beckhoff e Bosch compaiono con il loro nome, per esempio «User designation (3000)».
- Who-Is a un elenco di istanze («4, 8-10, 56») nelle opzioni della ricerca, e **Manda I-Am** per farsi trovare da router e BBMD.
- Ascolto bus → **Esporta pcap**: i frame BACnet MS/TP in un file per un analizzatore di pacchetti.

**English** · **BACnet MS/TP from the serial port**: choose MS/TP in the BACnet bar with the RS-485 adapter's port, speed and the PC's MAC; Omni-Scanner joins the ring as a master and finds, reads and writes as on BACnet/IP. **Site check** in BACnet → Tools lists objects out of service, reliability issues, alarms, faults, overrides, priorities in use and COV increments at 0, with filters, Relinquish priority and CSV export. **Writes from file** applies a checked CSV of writes. Known proprietary properties of Siemens, Sauter, Beckhoff and Bosch show their names. Who-Is accepts an instance list, and **Send I-Am** announces the PC. Bus listening → **Export pcap** saves MS/TP frames for a packet analyzer.

## 7.31.0

- Il Monitor affianca a ogni segnale un grafico degli ultimi 60 campioni. La vista «Riga scelta» conserva lo storico completo.
- Lettura registri mostra come si combinano i byte dei valori a 32 e 64 bit. Prima di scrivere puoi confrontare l’ultima lettura con il valore da inviare e vedere quali registri cambiano.
- In BACnet la griglia distingue la priorità selezionata da quella attiva. Un avviso spiega quando un comando potrà avere effetto solo in seguito.
- In Traffico bus puoi selezionare un messaggio Modbus TCP o RTU per leggerne i campi e il significato delle eccezioni.
- Scansione slave mostra gli esiti in una mappa degli ID richiudibile. Lo Scanner IP riepiloga sottorete, porte e timeout prima dell’avvio.
- Il log identifica i livelli con icone e testo. La Panoramica distingue Modbus, BACnet e Rete per colore. Ctrl+K raggruppa i comandi e mostra le scorciatoie da tastiera.

## 7.30.1

- La selezione della barra laterale scorre in verticale tra le pagine con la stessa animazione del selettore Modbus, BACnet e Rete. Se le animazioni di Windows sono disattivate, la selezione si sposta subito.

## 7.30.0

- Tabelle senza griglia, con intestazioni arrotondate e righe alternate. Restano evidenziati gli allarmi e la riga selezionata.
- Una breve animazione accompagna il cambio delle pagine e delle schede BACnet. Puoi disattivarla nelle impostazioni di accessibilità di Windows.
- Le barre superiore e laterale condividono lo sfondo e l’area di lavoro ha un angolo arrotondato, in tema chiaro e scuro.

## 7.29.0

- Modbus TCP ricorda fino a 12 indirizzi nella tendina modificabile. La scelta di un indirizzo lascia a te il comando Connetti.
- BACnet → Esplora → Vista raggruppa e ordina i dispositivi già trovati. I filtri per stato si combinano con la ricerca e valgono anche nel dettaglio del gruppo.
- Tendine adattate allo spazio disponibile, menu animati, selettore dei protocolli scorrevole, ricerche espandibili e avanzamento nei pulsanti. Le animazioni rispettano le preferenze di Windows.

- BACnet → Esplora → Vista → **Oggetti dei dispositivi**: raggruppati per tipo, come prima, oppure in un elenco unico. La scelta resta salvata.
- In Informazioni Manuale, Termini e licenze, Cartella log e Ko-fi stanno su una riga. Nei pulsanti larghi, come Avvia e Connetti, icona e testo sono al centro.
- Il log in basso ha **Cerca nel log**: mostra solo i messaggi con il testo scritto, Esc lo svuota. La ricerca si allarga quando ci scrivi.
- Controlli a segmenti e filtri del log con la pillola di vetro che scivola sulla scelta. Menu, tendine e finestre hanno lo stesso vetro della barra laterale. Se in Windows sono spenti gli effetti di trasparenza o è attivo il contrasto elevato, il vetro diventa piatto.
- Ricerca dei dispositivi BACnet, Who-Has, router, ora, comandi al dispositivo, avvio di BACnet, scansione IP e scrittura FC06 mostrano l’avanzamento nel pulsante.

- **Ctrl+Shift+T** apre Strumenti rapidi anche offline. Conversione DEC/HEX/BIN, indirizzi Modbus, scala, confronto ed errori Modbus e BACnet.
- Il pacchetto ZIP portatile conserva le preferenze e i log in Data. Entrambi i pacchetti includono i manuali PDF in italiano e inglese.
- Caricamento del server Modbus al primo utilizzo, orari condivisi nel Monitor e annullamento delle riconnessioni alla disconnessione.

**English** · Modbus TCP remembers up to 12 recent addresses. BACnet Explore has a View menu for grouping, sorting and filtering existing results. Menus adapt to available space. Protocol selection, search fields and progress buttons give visual feedback. BACnet Explore → View → Device objects shows objects grouped by type or as a single list. About keeps its help links on one row; wide buttons center their icon and text. Search the log filters log messages by text. Segmented controls and log filters use a sliding glass pill; menus, dropdowns and dialogs share the same glass, which turns flat when Windows transparency effects are off or high contrast is on. BACnet searches and device commands, BACnet start, IP scan and FC06 writes show progress in their buttons. Quick tools (Ctrl+Shift+T) work offline. The portable ZIP keeps settings and logs in Data. Both packages include the English and Italian manuals. The Modbus server loads on demand, Monitor reuses timestamps and disconnect cancels pending retries.

## 7.28.1

### English

- **English and Italian in one Windows installer.** Setup suggests the Windows display language, with English as the fallback. The app starts in the selected language on first use and keeps your saved preference when you update.
- The Monitor shows the number of samples and the time range before CSV export. The file contains the previewed data, up to 600 samples per row.
- Reports created in the same minute get separate ZIP files. Interrupted saves preserve previous exploration profiles, clones, LogicMachine profiles and BACnet simulator point files.

### Italiano

- **Un solo installer per Windows in italiano e inglese.** Il setup propone la lingua di Windows e usa l’inglese per le altre lingue. Al primo avvio l’app segue la scelta del setup. Gli aggiornamenti conservano la preferenza salvata.
- Prima di esportare il CSV, il Monitor mostra il numero di campioni e l’intervallo temporale. Il file contiene i dati dell’anteprima, fino a 600 campioni per riga.
- Le segnalazioni create nello stesso minuto hanno ZIP distinti. Se un salvataggio si interrompe, restano intatti i profili di esplorazione, i cloni, i profili LogicMachine e i punti del simulatore BACnet precedenti.

Windows 10/11 x64 · GPL-3.0-only · PDF & DOCX · Sorgenti / Source in `source.zip`

## 7.28.0

- Premi **F1 → Manuale** per aprire il PDF in italiano o inglese. La release include anche le guide Word modificabili.
- La Panoramica segnala i valori fuori soglia. Dal Monitor puoi passare alla prossima riga interessata. Le soglie intere a 64 bit mantengono la precisione.
- Gli elenchi del Monitor e le mappe di decodifica conservano il file precedente se il salvataggio si interrompe.
- In BACnet puoi annullare un cambio di selezione per conservare la bozza. La scrittura attende la fine della lettura dell’orario o del calendario selezionato.
- In Informazioni trovi il collegamento facoltativo a [Ko-fi](https://ko-fi.com/catalindodu).

### English

Press **F1 → Manual** for the guide in your language. PDF and Word guides are included. Overview highlights readings outside limits. Monitor preserves 64-bit integer thresholds and lets you jump between alerts. Interrupted saves preserve previous lists and maps. BACnet protects unsaved schedule edits and waits for the selected schedule or calendar to finish loading before enabling writes.

Windows 10/11 x64 · GPL-3.0-only · Sorgenti / Source in `source.zip`.

## 7.27.1

Il simbolo appare insieme al radar. La finestra principale si apre al termine della dissolvenza.

The icon appears with the radar. The main window opens once the startup animation fades out.
