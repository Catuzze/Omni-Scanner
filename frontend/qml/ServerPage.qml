import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: backend.serverFields
    property var toast: null

    readonly property bool bitTable: f.newTable === "Coil" || f.newTable === "Discrete Input"
    readonly property bool needsRange: ["Random", "Sinusoide", "Rampa", "Triangolo", "Gradino"].indexOf(f.simKind) >= 0
    readonly property bool needsPeriod: ["Sinusoide", "Rampa", "Triangolo", "Gradino"].indexOf(f.simKind) >= 0

    function set(key, value) { backend.setServerField(key, String(value)) }
    function openClone() { cloneDialog.open() }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Server simulato")
            subtitle: qsTr("Slave Modbus simulato su TCP e RTU, valori fissi o generati")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.serverCloneLoaded
                tone: backend.serverReplayRunning ? "info" : "neutral"
                pulse: backend.serverReplayRunning
                text: backend.serverReplayRunning ? qsTr("Clone · in riproduzione") : qsTr("Clone")
            }
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.serverSimRunning
                tone: "info"
                pulse: true
                text: qsTr("Simulazione attiva")
            }
            // 7.21: TCP e RTU in una pillola sola (prima tre o quattro pillole in fila, due grigie)
            Pill {
                objectName: "serverListenPill"
                anchors.verticalCenter: parent.verticalCenter
                readonly property bool any: backend.serverTcpRunning || backend.serverRtuRunning
                tone: any ? "success" : "neutral"
                pulse: any
                text: backend.serverTcpRunning && backend.serverRtuRunning ? qsTr("TCP e RTU in ascolto")
                    : backend.serverTcpRunning ? qsTr("TCP in ascolto")
                    : backend.serverRtuRunning ? qsTr("RTU in ascolto") : qsTr("Server fermo")
            }
        }

        // ------------------------------------------------ identità e ascolto
        // 7.18-beta1 (grafica 3): in vista lo slave ID, gli avvii e la porta seriale (senza, l'RTU
        // non parte); host e porta TCP, baud, parità e il clone in Opzioni, riassunti nella riga
        // sotto. Il modulo del registro nuovo e il generatore si aprono dalla scheda Datastore.
        Card {
            cardKey: "server/identity"
            cardLabel: qsTr("Identità e ascolto")
            Layout.fillWidth: true
            padding: 16
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                AppField {
                    label: qsTr("Slave ID")
                    value: root.f.slaveId
                    fieldWidth: 80
                    mono: true
                    onEdited: root.set("slaveId", text)
                    onAccepted: backend.applyServerSlaveId()
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    iconName: ""
                    text: qsTr("Applica")
                    onClicked: backend.applyServerSlaveId()
                    ToolTip.visible: hovered
                    ToolTip.delay: 600
                    ToolTip.text: qsTr("Cambio slave ID: il datastore viene ricreato e le righe rimosse")
                }
                Rectangle { Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 1; width: 1; height: 32; color: root.c.border }
                AppButton {
                    objectName: "serverTcpButton"
                    Layout.alignment: Qt.AlignBottom
                    variant: backend.serverTcpRunning ? "dangerSoft" : "primary"
                    iconName: backend.serverTcpRunning ? "" : ""
                    text: backend.serverTcpRunning ? qsTr("Ferma TCP") : qsTr("Avvia TCP")
                    onClicked: backend.toggleServerTcp()
                }
                Rectangle { Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 1; width: 1; height: 32; color: root.c.border }
                SerialPortCombo {
                    objectName: "serverPortCombo"
                    value: root.f.rtuPort
                    enabled: !backend.serverRtuRunning
                    onEditTextChanged: root.set("rtuPort", editText.trim())
                }
                AppButton {
                    objectName: "serverRtuButton"
                    Layout.alignment: Qt.AlignBottom
                    // 7.21: una sola azione principale nella scheda: Avvia TCP; Avvia RTU lo e' solo
                    // quando il TCP e' gia' in ascolto
                    variant: backend.serverRtuRunning ? "dangerSoft" : backend.serverTcpRunning ? "primary" : "secondary"
                    iconName: backend.serverRtuRunning ? "" : ""
                    text: backend.serverRtuRunning ? qsTr("Ferma RTU") : qsTr("Avvia RTU")
                    onClicked: backend.toggleServerRtu()
                }
                Item { Layout.fillWidth: true }
                OptionsButton {
                    id: serverOptions
                    objectName: "serverOptions"
                    Layout.alignment: Qt.AlignBottom
                    panelTitle: qsTr("Impostazioni del server")
                    panelWidth: 460
                    RowLayout {
                        spacing: 12
                        AppField {
                            label: qsTr("Host TCP")
                            value: root.f.tcpHost
                            fieldWidth: 150
                            mono: true
                            enabled: !backend.serverTcpRunning
                            onEdited: root.set("tcpHost", text)
                        }
                        AppField {
                            label: qsTr("Porta TCP")
                            value: root.f.tcpPort
                            fieldWidth: 86
                            mono: true
                            enabled: !backend.serverTcpRunning
                            onEdited: root.set("tcpPort", text)
                        }
                    }
                    RowLayout {
                        spacing: 12
                        AppField {
                            label: qsTr("Baud")
                            value: root.f.rtuBaud
                            fieldWidth: 86
                            mono: true
                            enabled: !backend.serverRtuRunning
                            onEdited: root.set("rtuBaud", text)
                        }
                        AppCombo {
                            label: qsTr("Parità")
                            fieldWidth: 74
                            mono: true
                            model: ["N", "E", "O"]
                            value: root.f.rtuParity
                            enabled: !backend.serverRtuRunning
                            onActivated: function(v) { root.set("rtuParity", v) }
                        }
                    }
                    HintText {
                        text: qsTr("Host 0.0.0.0 vuol dire tutte le schede di rete del PC. Per cambiare host, porta, baud o parità ferma prima il server TCP o RTU.")
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }
                    // clone di un dispositivo (Esplora dispositivo › Salva › Clone)
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Clone: il server diventa un dispositivo esplorato sull'impianto, con gli stessi ")
                              + qsTr("indirizzi, la stessa identificazione e i valori registrati (versione di prova)")
                        color: root.c.textMuted
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    AppButton {
                        objectName: "serverCloneLoad"
                        compact: true
                        variant: "secondary"
                        iconName: ""
                        text: backend.serverCloneLoaded ? qsTr("Carica un altro clone…") : qsTr("Carica clone…")
                        enabled: !backend.serverTcpRunning && !backend.serverRtuRunning
                        onClicked: { serverOptions.close(); cloneDialog.open() }
                    }
                }
            }
            // le impostazioni nascoste in una riga; un errore (avvio, slave ID) al loro posto
            Text {
                objectName: "serverSummary"
                Layout.fillWidth: true
                text: backend.serverError.length ? backend.serverError
                      : "TCP " + root.f.tcpHost + ":" + root.f.tcpPort + "   ·   RTU " + root.f.rtuBaud + " "
                        + root.f.rtuBytesize + root.f.rtuParity + Number(root.f.rtuStop)
                color: backend.serverError.length ? root.c.danger : root.c.textFaint
                font.pixelSize: 11
                font.family: backend.serverError.length ? theme.sans : theme.mono
                elide: Text.ElideRight
            }

            // il clone caricato: cosa è, la riproduzione dei valori registrati, Togli
            Rectangle {
                Layout.fillWidth: true
                visible: backend.serverCloneLoaded
                implicitHeight: cloneRow.implicitHeight + 16
                radius: 10
                color: root.c.accentSoft
                border.color: root.c.accent
                RowLayout {
                    id: cloneRow
                    anchors.fill: parent
                    anchors.margins: 8
                    anchors.leftMargin: 12
                    spacing: 10
                    Icon { name: ""; size: 18; color: root.c.accent }
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Clone ") + backend.serverCloneName + "  ·  " + backend.serverCloneText
                        color: root.c.text
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    AppButton {
                        visible: backend.serverCloneCanReplay
                        compact: true
                        variant: "ghost"
                        iconName: backend.serverReplayRunning ? "" : ""
                        text: backend.serverReplayRunning ? qsTr("Ferma riproduzione") : qsTr("Riproduci")
                        onClicked: backend.toggleCloneReplay()
                    }
                    AppButton {
                        compact: true
                        variant: "ghost"
                        iconName: ""
                        text: qsTr("Togli clone")
                        enabled: !backend.serverTcpRunning && !backend.serverRtuRunning
                        onClicked: backend.unloadServerClone()
                    }
                }
            }
        }

        // ------------------------------------------------ datastore
        Card {
            cardKey: "server/datastore"
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 16
            title: qsTr("Datastore")
            subtitle: qsTr("Doppio clic: modifica valore")
            actions: [
                // il modulo del registro nuovo: resta aperto per aggiungerne altri
                OptionsButton {
                    id: addRegister
                    objectName: "serverAddRow"
                    compact: true
                    variant: "secondary"
                    iconName: ""
                    text: qsTr("Aggiungi")
                    panelTitle: qsTr("Nuovo registro del server")
                    panelWidth: 600
                    alignRight: false        // largo: verso destra resta sulla pagina, non sulla barra laterale
                    RowLayout {
                        spacing: 10
                        AppCombo {
                            label: qsTr("Tabella")
                            fieldWidth: 150
                            model: backend.serverTables
                            value: root.f.newTable
                            onActivated: function(v) { root.set("newTable", v) }
                        }
                        AppField {
                            label: qsTr("Indirizzo")
                            value: root.f.newAddress
                            fieldWidth: 86
                            mono: true
                            onEdited: root.set("newAddress", text)
                            onAccepted: backend.addServerRow()
                        }
                        AppCombo {
                            label: qsTr("Formato")
                            fieldWidth: 184     // 7.14.2: "Raw (INT16/UINT16)" intero (a 156 restava "Raw (INT16/UINT")
                            model: backend.serverFormats
                            value: root.f.newFormat
                            enabled: !root.bitTable
                            onActivated: function(v) { root.set("newFormat", v) }
                        }
                        AppCombo {
                            label: qsTr("Ordine")
                            fieldWidth: 90
                            mono: true
                            model: backend.byteOrders
                            value: root.f.wordOrder
                            enabled: !root.bitTable
                            onActivated: function(v) { root.set("wordOrder", v) }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        AppField {
                            label: qsTr("Valore")
                            value: root.f.newValue
                            fieldWidth: 150
                            mono: true
                            onEdited: root.set("newValue", text)
                            onAccepted: backend.addServerRow()
                        }
                        Item { Layout.fillWidth: true }
                        AppButton {
                            objectName: "serverAddConfirm"
                            Layout.alignment: Qt.AlignBottom
                            variant: "primary"
                            iconName: ""
                            text: qsTr("Aggiungi")
                            onClicked: backend.addServerRow()
                        }
                    }
                    // gli indirizzi validi della tabella scelta, o l'errore dell'ultima aggiunta
                    Text {
                        objectName: "serverAddHint"
                        Layout.fillWidth: true
                        text: backend.serverError.length ? backend.serverError : backend.serverRangeHint
                        color: backend.serverError.length ? root.c.danger : root.c.textFaint
                        font.pixelSize: 11
                        font.family: backend.serverError.length ? theme.sans : theme.mono
                        wrapMode: Text.WordWrap
                    }
                },
                // il generatore di segnale, per la riga scelta in tabella
                OptionsButton {
                    id: signalPanel
                    objectName: "serverSignal"
                    compact: true
                    iconName: ""
                    text: qsTr("Segnale")
                    panelTitle: qsTr("Generatore di segnale")
                    panelWidth: 380
                    Text {
                        objectName: "serverSignalRow"
                        Layout.fillWidth: true
                        text: serverTable.currentRow >= 0
                              ? qsTr("Sulla riga %1").arg(backend.serverRowInfo(serverTable.currentRow).label)
                              : qsTr("Prima scegli una riga del datastore")
                        color: serverTable.currentRow >= 0 ? root.c.text : root.c.warning
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    AppCombo {
                        label: qsTr("Forma d'onda")
                        fieldWidth: 200
                        model: backend.signalKinds
                        value: root.f.simKind
                        onActivated: function(v) { root.set("simKind", v) }
                    }
                    RowLayout {
                        spacing: 10
                        visible: root.needsRange
                        AppField { label: qsTr("Min"); value: root.f.simLow; fieldWidth: 90; mono: true; onEdited: root.set("simLow", text) }
                        AppField { label: qsTr("Max"); value: root.f.simHigh; fieldWidth: 90; mono: true; onEdited: root.set("simHigh", text) }
                    }
                    RowLayout {
                        spacing: 10
                        visible: root.needsPeriod
                        AppField { label: qsTr("Periodo"); value: root.f.simPeriod; suffix: "s"; fieldWidth: 90; mono: true; onEdited: root.set("simPeriod", text) }
                        AppField { label: qsTr("Fase"); value: root.f.simPhase; suffix: "°"; fieldWidth: 90; mono: true
                                   visible: root.f.simKind === "Sinusoide"; onEdited: root.set("simPhase", text) }
                        AppField { label: qsTr("Duty"); value: root.f.simDuty; fieldWidth: 90; mono: true
                                   visible: root.f.simKind === "Gradino"; onEdited: root.set("simDuty", text) }
                    }
                    RowLayout {
                        spacing: 10
                        AppField { label: qsTr("Rumore σ"); value: root.f.simNoise; fieldWidth: 90; mono: true; onEdited: root.set("simNoise", text) }
                        AppField { label: qsTr("Intervallo"); value: root.f.simInterval; suffix: "s"; fieldWidth: 90; mono: true; onEdited: root.set("simInterval", text) }
                    }

                    // --- replay CSV
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        visible: root.f.simKind === "CSV"
                        AppButton {
                            variant: "secondary"
                            compact: true
                            iconName: ""
                            text: root.f.csvPath.length ? qsTr("Cambia file CSV…") : qsTr("Scegli il file CSV…")
                            onClicked: csvDialog.open()
                        }
                        Text {
                            Layout.fillWidth: true
                            text: root.f.csvPath.length ? root.f.csvPath : qsTr("Nessun file")
                            color: root.c.textFaint
                            font.pixelSize: 10
                            font.family: theme.mono
                            elide: Text.ElideLeft
                        }
                        AppCombo {
                            label: qsTr("Colonna")
                            fieldWidth: 200
                            model: backend.csvColumns
                            value: root.f.csvColumn
                            onActivated: function(v) { root.set("csvColumn", v) }
                        }
                        AppSwitch {
                            text: qsTr("Ripeti a fine file")
                            checked: root.f.csvLoop === "true"
                            onToggled: root.set("csvLoop", checked ? "true" : "false")
                        }
                    }
                    HintText {
                        text: qsTr("Il segnale usa il formato della riga (un FLOAT32 occupa 2 registri). ")
                            + qsTr("Su coil e discrete input, sopra 0,5 vale ON.")
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: backend.serverError.length > 0
                        text: backend.serverError
                        color: root.c.danger
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        AppButton {
                            variant: "ghost"
                            compact: true
                            iconName: ""
                            text: qsTr("Togli dalla riga")
                            enabled: serverTable.currentRow >= 0
                            onClicked: backend.disableSimulation(serverTable.currentRow)
                        }
                        Item { Layout.fillWidth: true }
                        // se va bene il pannello si chiude: la colonna Simulazione dice cosa gira
                        AppButton {
                            objectName: "serverSignalApply"
                            variant: "primary"
                            iconName: ""
                            text: qsTr("Attiva sulla riga")
                            enabled: serverTable.currentRow >= 0
                            onClicked: {
                                backend.enableSimulation(serverTable.currentRow)
                                if (!backend.serverError.length) signalPanel.close()
                            }
                        }
                    }
                },
                AppButton {
                    objectName: "serverSimStop"
                    visible: backend.serverSimRunning
                    compact: true
                    variant: "dangerSoft"
                    iconName: ""
                    text: qsTr("Ferma la simulazione")
                    onClicked: backend.stopSimulation()
                },
                AppButton { compact: true; variant: "ghost"; iconName: ""; text: qsTr("Svuota")
                            enabled: backend.serverRows.count > 0; onClicked: backend.clearServerRows() },
                AppButton { compact: true; variant: "ghost"; iconName: ""; text: qsTr("Togli")
                            enabled: serverTable.currentRow >= 0; onClicked: backend.removeServerRow(serverTable.currentRow)
                            // 7.18.2: toglie dall'elenco, non dal server (il datastore e' preallocato)
                            ToolTip.visible: hovered; ToolTip.delay: 500
                            ToolTip.text: qsTr("Toglie la riga dall'elenco: il server continua a rispondere su quell'indirizzo con l'ultimo valore. Per rimetterlo a 0: clic destro, Togli e azzera") }
            ]

            DataTable {
                settingsKey: "Server/0"
                id: serverTable
                objectName: "serverTable"
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: backend.serverRows
                emptyIcon: ""
                // 7.18.2: l'elenco e' cio' che si segue o si simula; il server risponde comunque su
                // tutti gli indirizzi del datastore (prima "Datastore vuoto", che non era vero)
                emptyTitle: backend.serverCloneLoaded ? qsTr("Clone caricato") : qsTr("Nessuna riga nell'elenco")
                emptyText: backend.serverCloneLoaded
                           ? qsTr("Tutti gli indirizzi del clone sono già esposti: basta avviare TCP o RTU. Qui si ")
                             + qsTr("aggiungono solo le righe da seguire o da cambiare a mano.")
                           : (backend.serverStoreText.length ? backend.serverStoreText + " " : "")
                             + qsTr("Aggiungi le righe da seguire, simulare o cambiare a mano, poi avvia TCP o RTU.")
                columns: [
                    { title: qsTr("TABELLA"), role: "tableLabel", width: 140 },
                    { title: qsTr("INDIRIZZO"), role: "address", width: 90, mono: true, align: "right" },
                    { title: qsTr("FORMATO"), role: "formatLabel", width: 140, mono: true,
                      color: function(v) { return root.c.textMuted } },
                    // 7.18.4: lo spazio libero fra Valore e Simulazione (prima tutto a Valore, e la
                    // descrizione della simulazione restava stretta)
                    { title: qsTr("VALORE"), role: "valueText", flex: 1, min: 100, mono: true, strong: true, align: "right",
                      color: function(v, row) { return row.state === "error" ? root.c.danger : root.c.accent } },
                    { title: qsTr("SIMULAZIONE"), role: "simText", flex: 1, min: 190,
                      color: function(v) { return root.c.info } }
                ]
                onActivated: function(row) { serverWrite.openFor(row) }
                onContextRequested: function(row, x, y) { serverMenu.row = row; serverMenu.popup() }
            }
        }
    }

    AppMenu {
        id: serverMenu
        property int row: -1
        Action { text: qsTr("Cambia valore…"); onTriggered: serverWrite.openFor(serverMenu.row) }
        Action { text: qsTr("Imposta il segnale…"); onTriggered: { serverTable.currentRow = serverMenu.row; signalPanel.open() } }
        Action { text: qsTr("Attiva la simulazione"); onTriggered: backend.enableSimulation(serverMenu.row) }
        Action { text: qsTr("Togli la simulazione"); onTriggered: backend.disableSimulation(serverMenu.row) }
        Action { text: qsTr("Togli dall'elenco"); onTriggered: backend.removeServerRow(serverMenu.row) }
        Action { text: qsTr("Togli e azzera"); onTriggered: backend.resetServerRow(serverMenu.row) }
    }

    FileDialog {
        id: cloneDialog
        title: qsTr("Carica il clone di un dispositivo")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Clone di %1 (*.json)").arg(theme.edition.name), qsTr("Tutti i file (*)")]
        onAccepted: backend.loadServerClone(selectedFile)
    }

    FileDialog {
        id: csvDialog
        title: qsTr("Scegli il CSV da riprodurre")
        nameFilters: [qsTr("File CSV (*.csv)"), qsTr("Tutti i file (*)")]
        onAccepted: backend.loadCsvColumns(selectedFile)
    }

    // ------------------------------------------------ scrittura manuale
    OriginPopup {
        id: serverWrite
        focus: true          // 7.18.4: senza, Esc non chiudeva il dialogo
        objectName: "serverWriteDialog"
        property int row: -1
        property var info: ({})
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 400
        padding: 22
        background: Rectangle { radius: 14; color: root.c.surface; border.color: root.c.border }
        Overlay.modal: Rectangle { color: "#80000000" }

        function openFor(row) {
            serverWrite.row = row
            serverWrite.info = backend.serverRowInfo(row)
            valueField.value = String(serverWrite.info.value || "")
            serverWrite.open()
            valueField.field.forceActiveFocus()
            valueField.field.selectAll()
        }
        function commit() {
            backend.writeServerRow(serverWrite.row, valueField.text)
            serverWrite.close()
        }

        ColumnLayout {
            width: parent.width
            spacing: 14
            RowLayout {
                spacing: 10
                Icon { name: ""; size: 22; color: root.c.accent }
                Text {
                    text: serverWrite.info.label || ""
                    color: root.c.text
                    font.pixelSize: 16
                    font.weight: Font.Bold
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                AppButton { variant: "ghost"; compact: true; iconName: ""; accessibleName: qsTr("Chiudi"); onClicked: serverWrite.close() }
            }
            Text {
                Layout.fillWidth: true
                text: serverWrite.info.isBit ? qsTr("Valori ammessi: 0, 1, ON, OFF")
                                             : qsTr("Formato della riga: ") + (serverWrite.info.format || "")
                color: root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            AppField {
                id: valueField
                label: qsTr("Nuovo valore")
                fieldWidth: 356
                mono: true
                onAccepted: serverWrite.commit()
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                AppButton { variant: "ghost"; text: qsTr("Annulla"); onClicked: serverWrite.close() }
                AppButton { variant: "primary"; iconName: ""; text: qsTr("Scrivi"); onClicked: serverWrite.commit() }
            }
        }
    }
}
