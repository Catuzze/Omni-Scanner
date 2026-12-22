# Novità / Release notes

## 7.33.0-beta1

- Nuovo comando `omni` (anche `omni-scanner`) per PowerShell e bash: `scan`, `modbus read/write`, `bacnet whois/objects/read/write`, `sim bacnet`, `sim modbus` e `capture`. Uscita in tabella, JSON o CSV, codici di uscita fissi, scritture con conferma o `--yes`. Su Windows `omni.exe` è nell'installer e nel portatile, con l'opzione per aggiungerlo al PATH.
- **Linux, in beta**: l'app completa e il comando `omni` in un pacchetto .deb (Ubuntu 22.04, Debian 12 e successivi) e in una AppImage per le altre distribuzioni.
  - Cattura dei pacchetti e indirizzi IP del simulatore chiedono la password di amministratore solo in quel momento: l'app non si avvia con `sudo`.
  - L'AppImage si aggiorna da sola; con il .deb l'app apre la pagina della versione nuova.
  - Se manca il permesso sulla porta seriale, l'app ti dice a quale gruppo aggiungere il tuo utente.
  - Restano solo su Windows EC-gfxProgram e l'accesso Distech ricordato.
- `omni capture --out -` manda la cattura a un altro programma.
- Immagine Docker con la riga di comando e i simulatori, e `compose.yaml` per un laboratorio di prova.
- L'accesso Distech non si salva più fuori da Windows: senza la protezione di Windows la password resterebbe leggibile. Se una versione precedente aveva lasciato un accesso in forma leggibile, l'app lo dice e ti chiede se toglierlo.
- `omni modbus write` rifiuta i valori fuori dall'intervallo del tipo (per esempio -1 come uint16) prima di collegarsi. Le opzioni non si abbreviano: `--yes` va scritto intero.
- Il JSON è sempre standard: un valore NaN o infinito diventa `"value": null` con `"status"` `NaN`, `+Inf` o `-Inf`; le letture Modbus hanno sempre `status` (`ok` per i valori normali).
- Nel laboratorio Docker il simulatore Modbus si raggiunge solo dal tuo PC (`127.0.0.1:5020`); BACnet è un profilo a parte con l'interfaccia scritta da te in `OMNI_BACNET_INTERFACE`.
- Su Windows, disinstallando, la cartella di `omni` si toglie dal PATH solo se l'aveva aggiunta l'installer.
- **Simulatore BACnet** (contributo di oliveromatteo): i multistato accettano l'iscrizione COV e notificano ogni cambio; fuori servizio, guasti e scritture dalla rete arrivano a chi è iscritto; il present-value di un ingresso si scrive solo con l'oggetto fuori servizio, altrimenti risponde `write-access-denied`.
- **Orari e calendari BACnet**: se il dispositivo rifiuta la lettura, la pagina dice "Non letto". Prima li mostrava vuoti, e salvando si cancellavano quelli del dispositivo.
- **Scritture BACnet da file**: una riga con più di 5 colonne è un errore (con la virgola come separatore 21,5 diventava 21), e i CSV salvati da Excel in formato ANSI tengono gli accenti.
- **Allarmi BACnet**: Riconosci c'è anche sul punto in Esplora, e con un clic riconosce tutto quello che è in sospeso (allarme, guasto e rientro).
- **Scritture Modbus**: senza risposta il comando parte una volta sola, non quattro.
- `omni` scrive sempre in UTF-8 verso un file o un altro programma, anche su Windows.
- Il CSV del monitor ha anche la data. Un file di cattura malformato non blocca più la pagina Cattura.

**English** · New `omni` command for PowerShell and bash (`scan`, `modbus`, `bacnet`, `sim`, `capture`) with table, JSON or CSV output, fixed exit codes and confirmed writes; `omni.exe` ships with the Windows installer and portable package. **Linux beta**: the full app and the `omni` command as a .deb package (Ubuntu 22.04, Debian 12 and later) and an AppImage for other distributions. Packet capture and simulator IP addresses ask for the administrator password only when needed, the AppImage updates itself, and serial port messages name the group to join; EC-gfxProgram and remembered Distech access stay Windows only. `omni capture --out -` pipes the capture to another program. A Docker image bundles the command line and simulators. Distech access is no longer stored outside Windows, and readable access left by earlier versions can be removed on request. `omni modbus write` rejects values outside the type range before connecting, and options cannot be abbreviated. JSON output is always standard: NaN and infinities become `"value": null` with `"status"` `NaN`, `+Inf` or `-Inf`; Modbus readings always carry `status`. The Docker lab publishes Modbus on `127.0.0.1:5020` only; BACnet is an optional profile configured with `OMNI_BACNET_INTERFACE`. Uninstalling on Windows removes `omni` from the PATH only if Setup added it. **BACnet simulator** (contributed by oliveromatteo): multi-state objects accept COV subscriptions and notify every change; out of service, faults and network writes reach subscribers; an input's present-value can be written only while out of service, otherwise the device answers `write-access-denied`. BACnet schedules and calendars that cannot be read are reported as not read instead of shown empty; bulk BACnet writes reject lines with extra columns and keep accents from ANSI CSV files; BACnet alarms can be acknowledged from the point in Explore, and one click acknowledges every pending transition; an unanswered Modbus write is sent once, not four times; `omni` output to files and pipes is always UTF-8; the monitor CSV includes the date; a malformed capture file no longer blocks the Capture page.

## 7.32.1

- **BACnet MS/TP dalla seriale**: con un adattatore vero il PC perdeva spesso il token, e la ricerca poteva non trovare i dispositivi. Ora i frame si leggono appena arrivano e prima di rispondere il PC aspetta il tempo previsto dallo standard.

**English** · **BACnet MS/TP from the serial port**: with a real adapter the PC often lost the token, and searches could miss devices. Frames are now read as they arrive, and replies respect the standard turnaround time.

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
