import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// BACnet (7.0-beta2; 7.0-beta4 solo strumenti di rete): Who-Has, router,
// tabelle del BBMD e ora a tutti i dispositivi. I comandi a un dispositivo
// (ora, riavvio, comunicazione) e i file stanno in Esplora, sul dispositivo
// e sull'oggetto File.
// 7.5: il BBMD ha una scheda sua, larga: BDT e FDT affiancate, ognuna con il
// suo stato (non letta, letta alle..., rifiutata e perche'); la BDT si cambia
// in una copia (Modifica, Aggiungi, Togli) e si scrive tutta insieme.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    readonly property var results: bacnet.toolText
    readonly property var busy: bacnet.toolBusy
    readonly property var bb: bacnet.bbmdInfo
    // 7.13: le tabelle del BBMD alte quanto le loro righe (da 3 a 8): con tre voci restava un vuoto
    readonly property int bbmdTableHeight: 40 + 28 * Math.min(8, Math.max(3, Math.max(bacnet.bdt.count, bacnet.fdt.count)))
    readonly property bool bbBusy: root.bb.busy !== ""
    readonly property bool wide: width > 1100
    // l'altezza che serve alla pagina, per lo scorrimento (Main.qml, ScrollPage)
    readonly property int neededHeight: page.implicitHeight + 24
    property var toast: null
    signal reveal(int instance, string key)     // mostra l'oggetto in Esplora
    // 7.33: gli strumenti divisi in quattro viste (prima una pagina lunga che scorreva): la scelta
    // la tiene Main.qml (win.bacnetToolsTab), cosi' la palette dei comandi apre quella giusta
    // anche prima che la pagina sia caricata
    readonly property var tabs: ["search", "bbmd", "check", "writes"]
    property string tab: "search"
    signal tabPicked(string name)
    onTabChanged: toolsTabs.current = tab

    function isBusy(name) { return busy.indexOf(name) >= 0 }
    function tone(t) { return (t || "").indexOf(qsTr("Non riuscito")) === 0 ? root.c.danger : root.c.textMuted }
    function tableState(state, text) {           // pastiglia accanto al titolo della tabella
        return state === "ok" ? text + " · " + qsTr("letta alle %1").arg(root.bb.readAt)
             : state === "reading" ? qsTr("Lettura…") : state === "error" ? qsTr("Non letta") : qsTr("Non ancora letta")
    }
    function tableTone(state) { return state === "ok" ? "success" : state === "error" ? "danger" : state === "reading" ? "info" : "neutral" }
    function emptyTitle(state, okText) {
        return state === "idle" ? qsTr("Non ancora letta") : state === "reading" ? qsTr("Lettura…")
             : state === "error" ? qsTr("Il BBMD non l'ha data") : okText
    }
    function emptyText(state, text, okText) {
        return state === "idle" ? qsTr("Scrivi l'indirizzo del BBMD e premi Leggi le tabelle.")
             : state === "error" ? text : state === "ok" ? okText : ""
    }
    function removeFdt(row) {
        if (row < 0 || row >= bacnet.fdt.count) return
        var a = bacnet.fdt.get(row).address
        confirm.ask(qsTr("Togliere %1 dalla FDT?").arg(a),
                    qsTr("Il Foreign Device smette di ricevere i broadcast finché non si iscrive di nuovo (di solito lo rifà da solo entro il suo TTL)."),
                    qsTr("Togli"), function() { bacnet.deleteFdtEntry(row) })
    }

    component ToolResult: Text {
        property string name
        Layout.fillWidth: true
        visible: text.length > 0
        text: root.results[name] || ""
        color: root.tone(text)
        font.pixelSize: 12
        wrapMode: Text.WordWrap
    }
    // revamp: le spiegazioni su una riga con "Altro" (HintText), non quattro righe grigie a vista
    component Hint: HintText {}
    // "phase" e non "state": state e' gia' una proprieta' di Item
    component TableHead: RowLayout {
        id: head
        property string title
        property string phase
        property string phaseText
        Layout.fillWidth: true
        spacing: 10
        Text { text: head.title; color: root.c.text; font.pixelSize: 13; font.weight: Font.DemiBold }
        Item { Layout.fillWidth: true }
        // Pill ha solo width, niente implicitWidth: nel RowLayout occuperebbe 0 px e
        // finirebbe sopra la colonna accanto
        Item {
            implicitWidth: pill.width
            implicitHeight: pill.height
            Pill { id: pill; text: root.tableState(head.phase, head.phaseText); tone: root.tableTone(head.phase); pulse: head.phase === "reading" }
        }
    }

    ColumnLayout {
        id: page
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Strumenti")
            subtitle: qsTr("Cerca oggetti e router, ora a tutti, BBMD, controllo dell'impianto")
        }

        Segmented {
            id: toolsTabs
            objectName: "toolsTabs"
            options: root.tabs
            labels: [qsTr("Ricerca e reti"), qsTr("BBMD"), qsTr("Controllo dell'impianto"), qsTr("Scritture da file")]
            current: root.tab
            onPicked: function(value) { root.tabPicked(value) }
        }

        Card {
            cardKey: "tools/bbmdlink"
            shown: root.tab === "bbmd"
            Layout.fillWidth: true
            padding: 16
            // 7.18.2 (P8): senza un BBMD scritto parte compressa, una riga sola: Who-Has e router
            // salgono in vista. Chi usa il BBMD la trova aperta (o la riapre, e resta come la lascia)
            collapsible: true
            defaultCollapsed: root.f.bbmd.trim().length === 0
            collapsedSummary: root.f.bbmd.trim().length === 0
                              ? qsTr("non usato: per i dispositivi della stessa sottorete non serve")
                              : root.f.bbmd + (bacnet.foreignStatus ? " · " + bacnet.foreignStatus : "")
            title: qsTr("Collegamento a un'altra sottorete tramite BBMD")
            subtitle: qsTr("Per vedere i dispositivi di un'altra sottorete")
            // 7.17: i passi stavano nel sottotitolo, tagliati alla finestra minima
            HintText {
                Layout.fillWidth: true
                text: qsTr("Scegli la scheda del PC nella barra, scrivi qui l'IP del dispositivo che fa da BBMD, poi Avvia e controlla la registrazione.")
                    + " " + qsTr("Il BBMD deve essere attivo e accettare Foreign Device. Il router collega le reti; il BBMD inoltra i broadcast BACnet. Se PC e dispositivi sono nella stessa sottorete, lascia vuoto il campo BBMD.")
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                AppField {
                    label: qsTr("BBMD remoto")
                    fieldWidth: 220
                    mono: true
                    placeholder: "192.168.75.30:47808"
                    value: root.f.bbmd
                    enabled: bacnet.state === "stopped"
                    onEdited: bacnet.setField("bbmd", text)
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: bacnet.running ? "dangerSoft" : "primary"
                    text: bacnet.running ? qsTr("Ferma") : qsTr("Avvia via BBMD")
                    enabled: bacnet.running || (bacnet.state === "stopped" && root.f.bbmd.trim().length > 0)
                    onClicked: {
                        if (bacnet.running) bacnet.stop()
                        else { bacnet.setField("demo", "false"); bacnet.start() }
                    }
                }
                Item { Layout.fillWidth: true }
            }
            Pill {
                text: bacnet.foreignStatus || (bacnet.state === "starting" ? qsTr("Avvio…") : qsTr("Registrazione non avviata"))
                tone: bacnet.foreignTone === "neutral" ? "info" : (bacnet.foreignTone || "neutral")
            }
            Text {
                Layout.fillWidth: true
                text: bacnet.error || bacnet.foreignDetail
                color: bacnet.error ? root.c.danger : root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            Hint {
                visible: bacnet.running && root.f.bbmd.length > 0
                text: bacnet.endpoint
            }
            RowLayout {
                Layout.fillWidth: true
                AppButton {
                    compact: true
                    variant: "secondary"
                    text: bacnet.discovering ? qsTr("Ricerca…") : qsTr("Cerca dispositivi via BBMD")
                    working: bacnet.discovering
                    enabled: bacnet.running && bacnet.foreignTone === "success" && !bacnet.discovering
                    onClicked: bacnet.discoverViaBbmd()
                }
                Hint { text: bacnet.discoveryPhase }
            }
            Hint {
                text: qsTr("Registrazione accettata significa che il BBMD ha risposto. La ricerca verifica se arrivano risposte dai dispositivi; una ricerca vuota non prova che siano assenti. Per questo collegamento non serve modificare la BDT.")
            }
        }

        // due colonne alte uguali (7.6.2): prima ognuna era alta quanto il suo contenuto e,
        // secondo la larghezza, i sottotitoli a destra andavano a capo e le due colonne finivano
        // a altezze diverse. Ora le tabelle di Who-Has e dei router si allungano fino in fondo.
        GridLayout {
            visible: root.tab === "search"
            Layout.fillWidth: true
            Layout.fillHeight: false       // lo spazio in piu' della pagina resta sotto, come prima
            columns: root.wide ? 2 : 1
            columnSpacing: 16
            rowSpacing: 16

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                spacing: 16

                // --- Who-Has
                Card {
                    cardKey: "tools/whohas"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    padding: 16
                    title: qsTr("Cerca un oggetto (Who-Has)")
                    subtitle: qsTr("Per nome (\"CO2\") o per tipo e istanza (\"AI 3\"): rispondono i dispositivi che lo hanno")
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        AppField {
                            label: qsTr("Nome o oggetto")
                            fieldWidth: 260
                            value: root.f.whoHasText
                            placeholder: qsTr("Temperatura ambiente")
                            onEdited: bacnet.setField("whoHasText", text)
                            onAccepted: bacnet.whoHas()
                        }
                        Item { Layout.fillWidth: true }
                        AppButton {
                            Layout.alignment: Qt.AlignBottom
                            variant: "primary"; iconName: ""; text: root.isBusy("whohas") ? qsTr("Ricerca…") : qsTr("Cerca")
                            working: root.isBusy("whohas")
                            enabled: bacnet.running && !root.isBusy("whohas")
                            onClicked: bacnet.whoHas()
                        }
                    }
                    ToolResult { name: "whohas" }
                    DataTable {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.preferredHeight: 210
                        model: bacnet.whoHasResults
                        rowHeight: 30
                        emptyIcon: ""
                        emptyTitle: qsTr("Nessun risultato")
                        emptyText: bacnet.running ? "" : qsTr("Avvia BACnet dalla barra in alto.")
                        readonly property var muted: function(v) { return root.c.textMuted }
                        columns: [
                            { title: qsTr("DISPOSITIVO"), role: "device", width: 110, mono: true },
                            { title: qsTr("OGGETTO"), role: "short", width: 90, mono: true, strong: true },
                            { title: qsTr("NOME"), role: "name", flex: 1, min: 120 },
                            { title: qsTr("INDIRIZZO"), role: "address", width: 170, mono: true, color: muted }
                        ]
                        onActivated: function(row) { var r = bacnet.whoHasResults.get(row); root.reveal(r.device, r.object) }
                    }
                    Hint { text: qsTr("Doppio clic su un risultato: lo apre in Esplora.") }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                spacing: 16

                // --- router
                Card {
                    cardKey: "tools/routers"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    padding: 16
                    title: qsTr("Router e reti")
                    subtitle: qsTr("I router BACnet e le reti dietro di loro, per esempio i bus MS/TP")
                    actions: [
                        AppButton {
                            compact: true; variant: "secondary"; iconName: ""; text: root.isBusy("routers") ? qsTr("Ricerca…") : qsTr("Cerca i router")
                            working: root.isBusy("routers")
                            enabled: bacnet.running && !root.isBusy("routers")
                            onClicked: bacnet.findRouters()
                        }
                    ]
                    ToolResult { name: "routers" }
                    DataTable {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.preferredHeight: 140
                        model: bacnet.routers
                        rowHeight: 30
                        emptyIcon: ""
                        emptyTitle: qsTr("Nessun router")
                        emptyText: ""
                        columns: [
                            { title: qsTr("ROUTER"), role: "address", flex: 1, min: 140, mono: true },
                            { title: qsTr("RETI RAGGIUNGIBILI"), role: "networks", flex: 1, min: 140, mono: true }
                        ]
                    }
                    Hint { text: qsTr("I dispositivi dietro un router compaiono in Esplora sotto la loro rete (\"Rete 2001\").") }
                }

                // --- ora a tutti
                Card {
                    cardKey: "tools/timesync"
                    Layout.fillWidth: true
                    padding: 16
                    title: qsTr("Ora a tutti i dispositivi")
                    subtitle: qsTr("L'ora del PC a tutti, in broadcast. Per uno solo: Esplora › dispositivo › Comandi")
                    RowLayout {
                        spacing: 10
                        Segmented {
                            id: utcSeg
                            options: ["Ora locale", "UTC"]
                            current: "Ora locale"
                        }
                        AppButton {
                            compact: true; variant: "secondary"; iconName: ""; text: qsTr("Sincronizza tutti")
                            working: root.isBusy("time")
                            enabled: bacnet.running && !root.isBusy("time")
                            onClicked: confirm.ask(qsTr("Mandare l'ora del PC a tutti i dispositivi?"),
                                                   qsTr("Ogni dispositivo della sottorete che accetta la sincronizzazione prende l'ora di questo PC")
                                                   + (utcSeg.current === "UTC" ? qsTr(" in UTC.") : qsTr(" (ora locale).")),
                                                   qsTr("Sincronizza"), function() { bacnet.timeSync("", utcSeg.current === "UTC", true) })
                        }
                    }
                    ToolResult { name: "time" }
                }
            }
        }

        // --- BBMD: una scheda sua, larga, con le due tabelle affiancate
        Card {
            cardKey: "tools/bbmd"
            shown: root.tab === "bbmd"
            id: bbmdCard
            Layout.fillWidth: true
            padding: 16
            title: qsTr("Tabelle del BBMD · configurazione avanzata")
            subtitle: qsTr("Si leggono anche con BACnet fermo")
            HintText {
                Layout.fillWidth: true
                text: qsTr("Il BBMD porta Who-Is, I-Am e gli altri broadcast BACnet da una sottorete all'altra: nella BDT ci sono gli altri BBMD, nella FDT i Foreign Device registrati.")
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                AppField {
                    label: qsTr("BBMD da ispezionare")
                    fieldWidth: 220
                    mono: true
                    value: root.f.bbmdAddress
                    placeholder: root.f.bbmd.length ? root.f.bbmd : "192.168.1.1"
                    onEdited: bacnet.setField("bbmdAddress", text)
                    onAccepted: bacnet.readBbmd()
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "secondary"; iconName: ""
                    text: root.bb.busy === "read" ? qsTr("Lettura…") : qsTr("Leggi le tabelle")
                    enabled: !root.bbBusy
                    onClicked: bacnet.readBbmd()
                }
                Hint {
                    Layout.alignment: Qt.AlignBottom
                    Layout.bottomMargin: 10
                    text: root.f.bbmdAddress.trim() === "" && root.f.bbmd.trim() !== ""
                          ? qsTr("Vuoto: si usa il BBMD della barra in alto (%1).").arg(root.f.bbmd.trim())
                          : qsTr("L'IP del BBMD, con la porta se non è 47808 (per esempio 192.168.1.1:47809).")
                }
            }
            ToolResult { name: "bbmd" }

            GridLayout {
                id: bbmdGrid
                readonly property bool twoColumns: bbmdCard.width > 1000
                Layout.fillWidth: true
                columns: twoColumns ? 2 : 1
                columnSpacing: 24
                rowSpacing: 20

                // --- BDT (piu' larga: quattro colonne; la FDT ne ha di strette e prende il resto)
                ColumnLayout {
                    Layout.fillWidth: !bbmdGrid.twoColumns
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: bbmdGrid.twoColumns ? Math.round((bbmdGrid.width - bbmdGrid.columnSpacing) * 0.58) : 1
                    spacing: 8
                    TableHead { title: qsTr("BDT · Broadcast Distribution Table"); phase: root.bb.bdt; phaseText: root.bb.bdtText }
                    HintText {
                        color: root.c.textMuted
                        text: qsTr("I BBMD dell'impianto, lui compreso, a cui manda i broadcast della sua sottorete. Di solito è la stessa tabella in tutti i BBMD.")
                    }
                    DataTable {
                        id: bdtTable
                        Layout.fillWidth: true
                        Layout.preferredHeight: root.bbmdTableHeight
                        model: bacnet.bdt
                        rowHeight: 28
                        emptyIcon: ""
                        emptyTitle: root.emptyTitle(root.bb.bdt, root.bb.editing ? qsTr("Tabella vuota") : qsTr("Vuota"))
                        emptyText: root.emptyText(root.bb.bdt, root.bb.bdtText, root.bb.editing
                                                  ? qsTr("Aggiungi le voci qui sotto.") : qsTr("Il BBMD non inoltra i broadcast a nessun altro BBMD."))
                        readonly property var muted: function(v) { return root.c.textMuted }
                        readonly property var noteColor: function(v) { return v.indexOf(qsTr("da scrivere")) >= 0 ? root.c.warning : root.c.accent }
                        columns: [
                            { title: qsTr("BBMD"), role: "address", flex: 1, min: 150, mono: true, strong: true },
                            { title: qsTr("MASCHERA"), role: "mask", width: 124, mono: true, color: muted },
                            { title: qsTr("INOLTRO"), role: "forward", flex: 1, min: 130, color: muted },
                            { title: qsTr("NOTA"), role: "note", width: 100, color: noteColor }
                        ]
                        onContextRequested: function(row, x, y) { if (root.bb.editing) bdtTable.currentRow = row }
                    }

                    // lettura: si entra in modifica
                    RowLayout {
                        Layout.fillWidth: true
                        visible: !root.bb.editing
                        spacing: 10
                        AppButton {
                            compact: true; variant: "secondary"; iconName: ""; text: qsTr("Modifica la BDT")
                            enabled: root.bb.bdt === "ok" && !root.bbBusy
                            onClicked: { bdtTable.currentRow = -1; bacnet.editBdt() }
                        }
                        Hint {
                            text: root.bb.bdt === "ok"
                                  ? qsTr("Le modifiche restano qui finché non si preme Scrivi nel BBMD.")
                                  : qsTr("Si modifica dopo averla letta.")
                        }
                    }

                    // modifica: una copia della tabella, scritta tutta insieme
                    Rectangle {
                        Layout.fillWidth: true
                        visible: root.bb.editing
                        implicitHeight: editCol.implicitHeight + 24
                        radius: 10
                        color: root.c.surface2
                        border.color: root.c.border
                        ColumnLayout {
                            id: editCol
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 8
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                AppField { id: bdtAddress; label: qsTr("BBMD da aggiungere"); fieldWidth: 180; mono: true; placeholder: "192.168.2.1"; onAccepted: addBtn.clicked() }
                                AppField { id: bdtMask; label: qsTr("Maschera"); fieldWidth: 160; mono: true; placeholder: "255.255.255.255"; onAccepted: addBtn.clicked() }
                                AppButton {
                                    id: addBtn
                                    Layout.alignment: Qt.AlignBottom
                                    compact: true; variant: "secondary"; iconName: ""; text: qsTr("Aggiungi")
                                    enabled: bdtAddress.text.trim().length > 0 && !root.bbBusy
                                    onClicked: {
                                        var err = bacnet.addBdtEntry(bdtAddress.text, bdtMask.text)
                                        addError.text = err
                                        if (!err) { bdtAddress.text = ""; bdtMask.text = "" }
                                    }
                                }
                                Item { Layout.fillWidth: true }
                            }
                            Text {
                                id: addError
                                Layout.fillWidth: true
                                visible: text.length > 0
                                color: root.c.danger
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                            }
                            Hint { text: qsTr("Maschera vuota = 255.255.255.255, il caso normale: i broadcast vanno al BBMD, che li ridistribuisce. Con una maschera di sottorete partono in broadcast diretto, se i router lo lasciano passare.") }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                AppButton {
                                    compact: true; variant: "ghost"; iconName: ""; text: qsTr("Togli la riga scelta")
                                    enabled: bdtTable.currentRow >= 0 && bdtTable.currentRow < bacnet.bdt.count && !root.bbBusy
                                    onClicked: { bacnet.removeBdtEntry(bdtTable.currentRow); bdtTable.currentRow = -1; addError.text = "" }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: root.bb.changes
                                    color: root.bb.changes.indexOf(qsTr("Nessuna modifica")) === 0 ? root.c.textMuted : root.c.warning
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.WordWrap
                                }
                                AppButton {
                                    compact: true; variant: "ghost"; iconName: ""; text: qsTr("Annulla")
                                    enabled: !root.bbBusy
                                    onClicked: { bacnet.cancelBdt(); addError.text = ""; bdtTable.currentRow = -1 }
                                }
                                AppButton {
                                    compact: true; variant: "primary"; iconName: ""
                                    text: root.bb.busy === "write" ? qsTr("Scrittura…") : qsTr("Scrivi nel BBMD")
                                    enabled: !root.bbBusy
                                    onClicked: {
                                        var r = bacnet.bdtReview()
                                        confirm.ask(r.title, r.text, qsTr("Scrivi"), function() { bacnet.writeBdt() })
                                    }
                                }
                            }
                        }
                    }
                }

                // --- FDT
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: 1
                    spacing: 8
                    TableHead { title: qsTr("FDT · Foreign Device Table"); phase: root.bb.fdt; phaseText: root.bb.fdtText }
                    HintText {
                        color: root.c.textMuted
                        text: qsTr("I Foreign Device iscritti: PC e supervisori di altre sottoreti che ricevono i broadcast tramite questo BBMD. L'iscrizione scade se non viene rinnovata.")
                    }
                    DataTable {
                        id: fdtTable
                        Layout.fillWidth: true
                        Layout.preferredHeight: root.bbmdTableHeight
                        model: bacnet.fdt
                        rowHeight: 28
                        emptyIcon: ""
                        emptyTitle: root.emptyTitle(root.bb.fdt, qsTr("Nessun iscritto"))
                        emptyText: root.emptyText(root.bb.fdt, root.bb.fdtText, qsTr("Nessun Foreign Device è iscritto a questo BBMD."))
                        readonly property var muted: function(v) { return root.c.textMuted }
                        readonly property var accent: function(v) { return root.c.accent }
                        columns: [
                            { title: qsTr("FOREIGN DEVICE"), role: "address", flex: 1, min: 150, mono: true, strong: true },
                            { title: qsTr("TTL"), role: "ttl", width: 70, mono: true, color: muted },
                            { title: qsTr("SCADE FRA"), role: "remaining", width: 90, mono: true },
                            { title: qsTr("NOTA"), role: "note", width: 90, color: accent }
                        ]
                        onContextRequested: function(row, x, y) { fdtTable.currentRow = row; root.removeFdt(row) }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        AppButton {
                            compact: true; variant: "ghost"; iconName: ""
                            text: root.bb.busy === "delete" ? qsTr("Cancellazione…") : qsTr("Togli dalla FDT")
                            enabled: root.bb.fdt === "ok" && fdtTable.currentRow >= 0 && fdtTable.currentRow < bacnet.fdt.count && !root.bbBusy
                            onClicked: root.removeFdt(fdtTable.currentRow)
                        }
                        Hint { text: qsTr("Scegli una riga (o clic destro). \"Scade fra\" è il tempo al momento della lettura, con i 30 s di tolleranza del BBMD.") }
                    }
                }
            }
        }

        // --- controllo dell'impianto (messa in servizio)
        Card {
            id: checkCard
            cardKey: "tools/check"
            shown: root.tab === "check"
            Layout.fillWidth: true
            padding: 16
            title: qsTr("Controllo dell'impianto")
            subtitle: qsTr("Fuori servizio, guasti, allarmi e priorità lasciate occupate")
            readonly property var info: bacnet.checkInfo
            property string devices: ""
            HintText {
                Layout.fillWidth: true
                text: qsTr("Legge ogni oggetto con un valore dei dispositivi trovati in Esplora e mostra cosa guardare prima di consegnare: oggetti fuori servizio, affidabilità diversa da no-fault-detected, allarmi e guasti, forzature locali, livelli del priority-array occupati e COV increment a 0. Non scrive niente: solo Rilascia scrive null alla priorità della riga.")
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                AppField {
                    label: qsTr("Dispositivi")
                    fieldWidth: 220
                    mono: true
                    value: checkCard.devices
                    placeholder: qsTr("tutti quelli trovati")
                    onEdited: checkCard.devices = text
                    onAccepted: bacnet.runCheck(checkCard.devices)
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    compact: true; variant: "primary"; iconName: ""
                    text: checkCard.info.busy ? qsTr("Controllo…") : qsTr("Controlla")
                    working: checkCard.info.busy
                    enabled: bacnet.running && !checkCard.info.busy
                    onClicked: bacnet.runCheck(checkCard.devices)
                }
                Hint {
                    Layout.alignment: Qt.AlignBottom
                    Layout.bottomMargin: 10
                    text: qsTr("Vuoto: tutti. Oppure per esempio 1001, 2001-2010.")
                }
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                text: checkCard.info.text + (checkCard.info.at ? " · " + qsTr("alle %1").arg(checkCard.info.at) : "")
                color: root.tone(checkCard.info.text)
                font.pixelSize: 12
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
            }
            FilterChips {
                visible: checkCard.info.total > 0
                accessibleName: qsTr("Problema")
                current: checkCard.info.filter
                options: {
                    var out = [["", qsTr("Tutti") + " " + checkCard.info.total]]
                    var cats = checkCard.info.categories || []
                    for (var i = 0; i < cats.length; i++) {
                        var n = checkCard.info.counts[cats[i][0]] || 0
                        if (n > 0) out.push([cats[i][0], cats[i][1] + " " + n])
                    }
                    return out
                }
                onPicked: function(value) { bacnet.setCheckFilter(value) }
            }
            DataTable {
                id: checkTable
                Layout.fillWidth: true
                Layout.preferredHeight: 260
                model: bacnet.checkRows
                rowHeight: 30
                accessibleName: qsTr("Risultati del controllo")
                emptyIcon: ""
                emptyTitle: checkCard.info.total === 0 && checkCard.info.at ? qsTr("Niente da guardare") : qsTr("Nessun controllo")
                emptyText: bacnet.running ? "" : qsTr("Avvia BACnet dalla barra in alto.")
                readonly property var levelColor: function(v, row) {
                    return row.level === "danger" ? root.c.danger : row.level === "warning" ? root.c.warning : root.c.textMuted
                }
                readonly property var muted: function(v) { return root.c.textMuted }
                columns: [
                    { title: qsTr("DISPOSITIVO"), role: "device", width: 100, mono: true },
                    { title: qsTr("OGGETTO"), role: "short", width: 90, mono: true, strong: true },
                    { title: qsTr("NOME"), role: "name", flex: 1, min: 120 },
                    { title: qsTr("PROBLEMA"), role: "problem", width: 150, color: levelColor },
                    { title: qsTr("DETTAGLIO"), role: "detail", flex: 1, min: 120, color: muted }
                ]
                onActivated: function(row) { var r = bacnet.checkRows.get(row); root.reveal(r.device, r.object) }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                AppButton {
                    compact: true; variant: "secondary"; iconName: ""
                    text: qsTr("Rilascia la priorità")
                    readonly property var row: checkTable.currentRow >= 0 && checkTable.currentRow < bacnet.checkRows.count
                                               ? bacnet.checkRows.get(checkTable.currentRow) : null
                    enabled: bacnet.running && row !== null && row.category === "priority"
                    onClicked: {
                        var r = row, index = checkTable.currentRow
                        confirm.ask(qsTr("Rilasciare la priorità %1 di %2 %3?").arg(r.priority).arg(r.device).arg(r.short),
                                    qsTr("Scrive null al livello %1 del present-value: il valore passa al livello successivo occupato o al relinquish-default.").arg(r.priority),
                                    qsTr("Rilascia"), function() { bacnet.releaseCheckPriority(index) })
                    }
                }
                AppButton {
                    compact: true; variant: "ghost"; iconName: ""
                    text: qsTr("Esporta CSV")
                    enabled: bacnet.checkRows.count > 0
                    onClicked: checkSave.open()
                }
                Hint { text: qsTr("Doppio clic su una riga: apre l'oggetto in Esplora.") }
            }
        }

        // --- scritture in serie da file
        Card {
            id: writesCard
            cardKey: "tools/writes"
            shown: root.tab === "writes"
            Layout.fillWidth: true
            padding: 16
            title: qsTr("Scritture da file")
            subtitle: qsTr("Tante scritture in una volta da un CSV, dopo averle controllate")
            readonly property var info: bacnet.writeInfo
            HintText {
                Layout.fillWidth: true
                text: qsTr("Una riga per scrittura: dispositivo;oggetto;proprietà;valore;priorità. Per esempio 1001;AV 3;present-value;21.5;8 oppure 1001;BO 1;;null;8 per rilasciare. Proprietà vuota = present-value, priorità facoltativa, le righe con # sono commenti. Il file si controlla tutto prima: con un errore non si scrive niente.")
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                AppButton {
                    compact: true; variant: "secondary"; iconName: ""
                    text: qsTr("Apri il file…")
                    enabled: !writesCard.info.busy
                    onClicked: writesOpen.open()
                }
                AppButton {
                    compact: true; variant: "primary"; iconName: ""
                    text: writesCard.info.busy ? qsTr("Scrittura…") : qsTr("Scrivi")
                    working: writesCard.info.busy
                    enabled: bacnet.running && writesCard.info.count > 0 && !writesCard.info.busy
                    onClicked: confirm.ask(qsTr("Scrivere %1 valori nei dispositivi?").arg(writesCard.info.count),
                                           qsTr("Le scritture partono una alla volta, nell'ordine del file %1. L'esito di ognuna va nel log.").arg(writesCard.info.file),
                                           qsTr("Scrivi"), function() { bacnet.runWrites() })
                }
                AppButton {
                    compact: true; variant: "ghost"; iconName: ""
                    text: qsTr("Svuota")
                    enabled: !writesCard.info.busy && (bacnet.writeRows.count > 0 || writesCard.info.errors.length > 0)
                    onClicked: bacnet.clearWrites()
                }
                Item { Layout.fillWidth: true }
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                text: writesCard.info.text
                color: writesCard.info.errors.length ? root.c.danger : root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
            }
            Text {
                Layout.fillWidth: true
                visible: writesCard.info.errors.length > 0
                text: writesCard.info.errors.join("\n")
                color: root.c.danger
                font.pixelSize: 12
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
            }
            DataTable {
                Layout.fillWidth: true
                Layout.preferredHeight: 200
                visible: bacnet.writeRows.count > 0
                model: bacnet.writeRows
                rowHeight: 30
                accessibleName: qsTr("Scritture del file")
                readonly property var stateColor: function(v, row) {
                    return row.state === "error" ? root.c.danger : row.state === "ok" ? root.c.success : root.c.textMuted
                }
                columns: [
                    { title: qsTr("RIGA"), role: "line", width: 60, mono: true },
                    { title: qsTr("SCRITTURA"), role: "label", flex: 2, min: 200, mono: true },
                    { title: qsTr("ESITO"), role: "detail", flex: 1, min: 120, color: stateColor }
                ]
            }
        }
        Item { Layout.fillHeight: true }
    }

    // una lettura nuova (o un altro BBMD): le righe scelte non valgono piu'
    Connections {
        target: bacnet
        function onBbmdChanged() {
            if (bdtTable.currentRow >= bacnet.bdt.count) bdtTable.currentRow = -1
            if (fdtTable.currentRow >= bacnet.fdt.count) fdtTable.currentRow = -1
            if (!root.bb.editing) addError.text = ""
        }
    }

    ConfirmDialog { id: confirm }
    FileDialog {
        id: checkSave
        title: qsTr("Esporta il controllo dell'impianto")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File CSV (*.csv)")]
        defaultSuffix: "csv"
        onAccepted: bacnet.exportCheck(selectedFile)
    }
    FileDialog {
        id: writesOpen
        title: qsTr("Scritture da file")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("File CSV o di testo (*.csv *.txt)"), qsTr("Tutti i file (*)")]
        onAccepted: bacnet.loadWrites(selectedFile)
    }
}
