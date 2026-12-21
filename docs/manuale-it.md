# Prima di iniziare
Installa Omni-Scanner su Windows 10 o 11 a 64 bit e prova una lettura con dati simulati. Per la Demo non serve un impianto.
## Installazione e verifica
1. Apri github.com/Catuzze/Omni-Scanner/releases e scegli la versione desiderata. In Assets scarica il file che termina in -Setup.exe e il relativo .sha256.
2. Nella cartella di download apri PowerShell ed esegui Get-FileHash .\\OmniScanner-{version}-Setup.exe -Algorithm SHA256. Confronta tutte le cifre con il file .sha256. Se differiscono, interrompi l’installazione.
3. Scegli Italiano o English nel setup. Al primo avvio l’app usa la lingua scelta. Gli aggiornamenti rispettano la preferenza salvata. Premi F1 per controllare la versione. Manuale apre il PDF locale nella lingua attiva.
Versione portatile. Estrai tutto lo ZIP Portable in una cartella scrivibile e avvia OmniScanner.exe. Tieni portable.flag accanto al programma. Per aggiornare, chiudi l’app, estrai il nuovo ZIP e trasferisci solo la cartella Data con impostazioni e log.
## Prima prova
Apri Modbus, attiva Demo e premi Connetti. In Lettura registri scegli Leggi. Se vedi valori nella tabella, hai completato la prima prova. Premi Ctrl+0 per tornare alla Panoramica.
## Dove trovare le istruzioni
02   Panoramica e comandi rapidi
03   Modbus TCP e RTU, diagnosi e simulatori
04   Lettura, conversioni e CSV
05   Monitor, soglie ed elenchi
06   BACnet/IP e registri storici
07   Orari, calendari, COV e allarmi
08   Log, aggiornamenti e assistenza
> Usa solo impianti per cui hai l’autorizzazione. Prova le modifiche in Demo. Su un impianto reale una scrittura può cambiare il funzionamento delle apparecchiature.
# Panoramica
Controlla quale sessione è attiva prima di interpretare i dati. Modbus e BACnet hanno stati di connessione indipendenti.
![Dispositivi e attività di una sessione Demo.](img/panoramica.png)
## Cambiare strumento
Usa i pulsanti Modbus, BACnet e Rete nella barra laterale. Le azioni rapide si raggiungono anche con Tab e si attivano con Invio o Spazio. Seleziona un dispositivo della sessione per passare ai dettagli. La scheda Modbus conta gli slave trovati dalla Scansione e quelli che hanno risposto a Lettura registri o al Monitor.
## Strumenti rapidi · Ctrl+Shift+T
Converti DEC, HEX e BIN, confronta indirizzi Modbus o calcola una scala. Confronto mostra la differenza tra misura e riferimento. In Errori scegli il protocollo e la base del codice. Copia trasferisce un risultato negli appunti.
## Capire un avviso
Confronta l’ora in Attività recenti con il log in basso. Una connessione aperta non garantisce che ogni misura sia aggiornata. Se il Monitor segnala valori fuori soglia, aprilo e controlla la riga indicata.
## Adattare la vista
In basso a sinistra puoi cambiare lingua e tema. Usa Ctrl e il tasto più o meno per regolare lo zoom. Con Ctrl+Shift+N puoi separare la pagina corrente, ad esempio per tenere il Monitor su un secondo schermo.
# Modbus TCP e RTU
Prepara i parametri riportati nella documentazione del dispositivo. Per le prove su banco usa una linea isolata e concorda chi gestisce la comunicazione.
## Scegliere la connessione
In TCP digita l’IP o il nome host, oppure sceglilo tra gli ultimi 12 nella tendina. Verifica la porta e premi Connetti. L’identificativo dello slave seleziona l’unità interessata. Se la connessione si apre ma la lettura fallisce, verifica anche l’unità selezionata.
RTU usa una porta seriale. Controlla porta COM, velocità, parità, bit di dati e di stop. Chiudi gli altri programmi che occupano la stessa porta. Se la linea ha già un master, evita di avviare un secondo ciclo di interrogazione.
## Interpretare i risultati
In Scansione Modbus esamina i risultati della Demo. Dispositivi trovati indica le unità che hanno risposto. Confronta i tempi di risposta e gli errori in Diagnosi linea prima di attivare una lettura continua.
Un timeout indica che non è arrivata una risposta in tempo. Un’eccezione Modbus è una risposta del dispositivo. Se l’indirizzo non è valido verifica tabella, numerazione e lunghezza del dato a pagina 04.
## Confrontare due prove
Traffico bus abbina richieste e risposte. Ascolto bus permette di osservare la comunicazione seriale senza trasmettere. Annota l’ora della prova e confrontala con il log.
In laboratorio, Server simula un dispositivo Modbus per un supervisore di prova. Usa valori noti e confrontali con quelli mostrati dal supervisore. Ferma il server al termine.
> Se stai usando la Demo, i tempi di risposta simulati non misurano le prestazioni della linea reale.
# Lettura registri
Un registro contiene 16 bit. Un valore FLOAT32 occupa due registri consecutivi. Un UINT64 ne occupa quattro.
![La tabella mostra i registri grezzi. A destra trovi il valore interpretato.](img/modbus.png)
## Dalla tabella alla misura
1. In Demo scegli Holding Registers, indirizzo 0 con numerazione 0-based e almeno due registri. Premi Leggi. Lo stesso primo registro si indica con 1 in modalità 1-based oppure 40001 in notazione PLC.
2. Seleziona la prima riga. Confronta le interpretazioni FLOAT32 e l’ordine dei byte con il formato documentato. Un numero plausibile da solo non conferma la scelta.
3. In Mappa assegna nome, tipo e unità. Se il dato grezzo è 235 e la scala è 0,1 con offset zero, il risultato è 23,5. Salva la mappa per riutilizzarla.
## Conservare un campione
Avvia Lettura continua e usa Pausa per esaminare i valori e l’ora di acquisizione. Esporta CSV e verifica che il foglio di calcolo interpreti correttamente separatori e decimali. Per coil e ingressi discreti il dato è un singolo bit.
# Monitor e soglie
Prova tre misure con massimo 100. Con i campioni 99, 101 e 102, due valori superano il limite. Un valore pari a 100 è ancora ammesso.
![Tre righe di esempio con un limite superiore comune.](img/monitor.png)
## Seguire una misura
1. Apri Monitor e premi Aggiungi riga. Scegli slave, tabella, indirizzo e tipo. Dai un nome alla misura e verifica scala e unità prima di impostare minima e massima. Lascia vuoto il limite che non ti serve.
2. Avvia il Monitor. Seleziona una riga per esaminare il grafico. Premi fuori soglia per passare al prossimo superamento. Il triangolo rosso segnala un errore o un superamento. Il collegamento interrotto color ambra indica uno slave offline.
## Esportare i campioni
Il CSV include gli ultimi 600 campioni per riga. A un campione al secondo copre circa 10 minuti. Verifica quantità e intervallo prima di confermare. Il file riporta l’ora senza la data.
## Salvare e riaprire
Salva l’elenco JSON per riutilizzare le impostazioni. Rinomina una riga per cambiarne la descrizione senza perdere lo storico della sessione. All’apertura i duplicati contano una volta e le soglie invertite vengono scartate.
> Con più di 1.000 righe distinte o nessuna riga valida rimane aperto l’elenco precedente. Controlla il log prima di salvare di nuovo.
# BACnet/IP e storico
In BACnet attiva Demo, avvia la sessione e scegli Cerca dispositivi. In Esplora apri Vista per raggruppare, ordinare o filtrare i risultati. La ricerca include gli oggetti già letti. Ripristina vista azzera i filtri.
![Il registro trend-log,1 mostra la temperatura nel tempo.](img/bacnet.png)
## Dal dispositivo al grafico
1. Espandi il dispositivo e seleziona un oggetto. In Proprietà verifica il nome, il tipo, l’istanza e l’unità di misura. Il valore attuale descrive un istante.
2. Apri trend-log,1. Confronta i punti del grafico con i record sottostanti. Premi Rileggi per aggiornare lo storico. Se ci sono intervalli vuoti, verifica gli orari dei record prima di dedurre che il valore sia rimasto costante.
3. Usa Esporta CSV per analizzare i campioni. Per condividere l’elenco degli oggetti con uno strumento di configurazione scegli invece l’esportazione EDE.
## Se lo storico manca
Non tutti i dispositivi espongono un Trend Log. Per osservare le variazioni durante la sessione verifica se l’oggetto supporta il Monitor COV, descritto a pagina 07.
# Orari e allarmi BACnet
Usa la Demo per provare le modifiche. Un orario settimanale definisce il comportamento ordinario. Un calendario raccoglie date o periodi particolari.
## Controllare una bozza
1. In Esplora seleziona un oggetto Schedule. Attendi che la lettura sia terminata. Finché compare Lettura in corso i comandi di scrittura rimangono disabilitati.
2. Seleziona un giorno e confronta le fasce orarie con il valore previsto. Verifica anche il valore predefinito e le eccezioni. Per le date speciali controlla il relativo oggetto Calendar.
3. Modifica una fascia in Demo, poi seleziona un altro oggetto. Annulla il cambio per mantenere la bozza. Usa Scarta modifiche solo per abbandonarla. Dopo una modifica confermata, rileggi lo stesso oggetto e confronta il risultato.
## Valori e priorità
Se un valore visualizzato differisce da quello atteso, controlla l’unità, la data, l’ora e le priorità attive. Un comando con priorità superiore può prevalere sull’orario. Documenta la differenza prima di intervenire.
## Monitor COV e allarmi
Il Monitor COV segue le notifiche di variazione di un oggetto. Verifica che la sottoscrizione sia attiva. Se il valore resta stabile può non arrivare alcuna notifica. Confrontalo con una lettura aggiornata.
In Allarmi verifica origine, ora e stato. La conferma registra la presa in carico. Controlla separatamente che la causa sia stata risolta e che la condizione sia rientrata.
> Il simulatore BACnet serve per prove su banco. Al termine chiudi le sottoscrizioni e ferma la simulazione.
# Messa in servizio BACnet e MS/TP
Strumenti ha quattro viste, scelte in alto: Ricerca e reti, BBMD, Controllo dell'impianto e Scritture da file. In Strumenti, Controllo dell'impianto legge gli oggetti dei dispositivi trovati in Esplora. Mostra gli oggetti fuori servizio, l'affidabilità diversa da no-fault-detected, gli allarmi, i guasti, le forzature locali, le priorità occupate e i COV increment a 0. Il controllo non scrive niente.
## Prima della consegna
1. Cerca i dispositivi, poi in Strumenti premi Controlla. Lascia vuoto Dispositivi per controllarli tutti, oppure scrivi per esempio 1001, 2001-2010.
2. Scegli un problema nei filtri. Con un doppio clic apri l'oggetto in Esplora. Per una priorità lasciata a mano scegli la riga e premi Rilascia la priorità: scrive null solo a quel livello.
3. Esporta CSV per allegare l'elenco al verbale.
## Scritture da file
Scritture da file carica un CSV con una riga per scrittura: dispositivo;oggetto;proprietà;valore;priorità, per esempio 1001;AV 3;present-value;21.5;8. Il file si controlla tutto prima: con un errore non si scrive niente. L'esito di ogni riga va nel log.
## BACnet MS/TP dalla seriale
Nella barra BACnet scegli MS/TP, la porta dell'adattatore RS-485, la velocità e un MAC libero non più alto del max master dei dispositivi. Il PC entra nell'anello come master: Cerca dispositivi, letture, scritture, orari e allarmi funzionano come su IP, più lentamente. Dopo pochi secondi il log dice se il token arriva.
> Ascolto bus non trasmette mai. Con MS/TP attivo invece il PC trasmette sul bus: usalo solo dove puoi aggiungere un master. In Ascolto bus, Esporta pcap salva i frame MS/TP per un analizzatore di pacchetti.
# Diagnosi e assistenza
Prima di chiudere una sessione salva mappe ed elenchi e conserva i CSV che ti servono. Annota l’ora del problema e la versione mostrata con F1.
## Se qualcosa non funziona
Dati fermi. Controlla se è attiva Pausa, se il Monitor è fermo o se lo slave risulta offline. Verifica il timestamp dell’ultimo campione.
Valori incoerenti. Confronta dati grezzi, numerazione, tipo, ordine dei byte, scala e unità. Ripeti il confronto con un valore di riferimento noto.
Se manca il PDF locale, l’app prova ad aprire la guida online. Nella pagina Releases cerca la versione installata e scarica Omni-Scanner-IT.pdf dagli allegati.
## Log e segnalazioni
Con F1 apri Cartella log. Ogni giorno ha un file dedicato. Confronta l’ora dell’evento con le attività della sessione e i messaggi di errore. Nel log in basso, Cerca nel log mostra solo i messaggi con il testo scritto; Esc lo svuota.
Seleziona Segnala un problema, descrivi i passaggi e crea lo ZIP sul Desktop. L’app non lo invia. Controlla il contenuto e rimuovi dati personali, indirizzi, credenziali e riferimenti ai clienti prima di condividere estratti.
Per problemi riproducibili in Demo usa github.com/Catuzze/Omni-Scanner/issues. Per informazioni riservate segui SECURITY.md nel progetto.
## Aggiornamenti e licenze
Con F1 controlla gli aggiornamenti. Nella versione portatile usa il pulsante GitHub per scaricare il nuovo ZIP. Prima di aggiornare salva il lavoro e interrompi le prove. Dopo il riavvio controlla la versione.
Termini e licenze elenca anche i componenti di terze parti. Omni-Scanner è distribuito con GPL-3.0-only. Le donazioni su ko-fi.com/catalindodu sono facoltative.
