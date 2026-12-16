# Contribuire a Omni-Scanner

Per [segnalare un problema o proporre una funzionalità](https://github.com/Catuzze/Omni-Scanner/issues/new) non serve accettare il CLA. Per un problema indica versione, sistema operativo, passaggi per riprodurlo, risultato atteso e comportamento osservato. Rimuovi credenziali, indirizzi reali, nomi dei clienti e dati degli impianti da log e schermate.

## Prima di proporre modifiche

Le modifiche accettate nel repository pubblico sono distribuite secondo la [GPL v3](LICENSE). Per integrare contributi esterni chiediamo anche l’accettazione del [CLA](CLA.md), che consente a Catalin Dodu di concedere licenze commerciali e proprietarie sul contributo. Mantieni i tuoi diritti. Se preferisci non accettare, puoi comunque usare, modificare e distribuire il tuo fork secondo la GPL e seguire la [guida al marchio](TRADEMARK.md).

## Preparare la pull request

1. Crea un fork e un ramo da `main`. Per modifiche estese, discuti prima la proposta in una issue.
2. Segui le [istruzioni di sviluppo](README.md#sviluppo-su-windows). Mantieni la modifica circoscritta e aggiungi un test di regressione quando correggi un errore riproducibile.
3. Per nuovi testi aggiorna `core/lingua_en.py` e verifica con `python -m pytest tests/test_lingua.py`. Per modifiche grafiche controlla entrambi i temi e le lingue, anche a 1180 × 600.
4. Descrivi nella PR il problema, la soluzione, i test eseguiti e i limiti noti. Indica autori, materiali esterni, fonti e relative licenze. Non includere contenuti riservati o materiali che non puoi condividere.
5. Dopo l’ultimo aggiornamento, apri [CLA.md sul ramo principale](https://github.com/Catuzze/Omni-Scanner/blob/main/CLA.md) e premi **Y** su GitHub per ottenere il link permanente. Copia lo SHA completo dalla scheda **Commits** della PR e pubblica la [dichiarazione di accettazione](CLA.md#5-accettazione-esplicita) in un commento separato.

## Verifica prima dell’integrazione

Il responsabile della revisione verifica manualmente la provenienza del contributo e la compatibilità delle licenze. Per ogni titolare controlla l’account del dichiarante, l’eventuale delega, la versione del CLA e i commit coperti. Registra nella revisione i link ai commenti di accettazione e lo SHA verificato. Se ci sono modifiche successive, verifica le nuove dichiarazioni prima del merge.

In caso di dubbi sulla titolarità o di accettazioni mancanti, sospendi l’integrazione finché il punto non è chiarito. Non pubblicare documenti personali o contrattuali nella PR.
