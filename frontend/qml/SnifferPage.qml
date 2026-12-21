import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

Item {
    id: root
    objectName: "snifferPage"
    readonly property var sn: backend.sniffer
    readonly property var c: theme.c
    readonly property bool locked: sn.running || sn.detecting
    property string view: "frames"
    property bool autoScroll: true
    // La scelta resta sul frame, anche quando il buffer scarta le righe piu' vecchie.
    property var selectedFrame: ({})
    function set(key, value) { sn.setField(key, String(value)) }
    function tone(t) { return t === "danger" || t === "exc" ? c.danger : t === "warning" ? c.warning : c.text }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Ascolto bus")
            subtitle: qsTr("Ascolta un bus RS-485 con un master già attivo, senza inviare richieste")
            Pill {
                text: sn.detecting ? qsTr("Ricerca parametri") : sn.running ? qsTr("In ascolto") : qsTr("Fermo")
                tone: sn.running ? "danger" : "neutral"
                pulse: sn.listening
            }
        }
        Card {
            cardKey: "sniffer/controls"
            cardLabel: qsTr("Ascolto della linea")
            Layout.fillWidth: true
            padding: 14
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                // come in Server: l'elenco con le descrizioni non perde la porta scritta a mano,
                // e la porta arriva al backend anche senza Invio (Avvia legge fields.port)
                SerialPortCombo {
                    objectName: "snifferPort"
                    fieldWidth: 115
                    value: sn.fields.port
                    enabled: !root.locked
                    onEditTextChanged: if (!root.locked) root.set("port", editText.trim())
                }
                AppCombo {
                    objectName: "snifferProtocol"
                    label: qsTr("Protocollo")
                    fieldWidth: root.width < 1000 ? 150 : 210
                    model: ["auto", "modbus", "mstp"]
                    labels: [qsTr("Automatico"), "Modbus RTU", "BACnet MS/TP"]
                    value: sn.fields.protocol
                    enabled: !root.locked
                    onActivated: function(v) { root.set("protocol", v) }
                }
                AppField {
                    objectName: "snifferBaud"
                    label: qsTr("Baud")
                    fieldWidth: 82
                    mono: true
                    value: sn.fields.baud
                    enabled: !root.locked
                    onEdited: root.set("baud", text)
                }
                AppCombo {
                    label: qsTr("Formato")
                    fieldWidth: 80
                    mono: true
                    model: sn.formats
                    value: sn.fields.format
                    enabled: !root.locked
                    onActivated: function(v) { root.set("format", v) }
                }
                Item { Layout.fillWidth: true }
                OptionsButton {
                    id: options
                    objectName: "snifferOptions"
                    Layout.alignment: Qt.AlignBottom
                    panelTitle: qsTr("Opzioni di ascolto")
                    changed: sn.optionsChanged
                    panelWidth: 390
                    AppField {
                        label: qsTr("Tempo di risposta (ms)")
                        value: sn.fields.timeout
                        enabled: !root.locked
                        onEdited: root.set("timeout", text)
                    }
                    AppCombo {
                        label: qsTr("Frame conservati")
                        model: sn.keepChoices
                        value: sn.fields.keep
                        enabled: !root.locked
                        onActivated: function(v) { root.set("keep", v) }
                    }
                    HintText { text: qsTr("Il tempo di risposta serve a riconoscere le domande rimaste senza risposta. I frame più vecchi escono dal buffer; i contatori e i registri restano.") }
                    AppButton {
                        text: qsTr("Usa nel collegamento")
                        enabled: !root.locked
                        onClicked: { options.close(); sn.useInConnection() }
                    }
                }
                AppButton {
                    objectName: "snifferDetect"
                    Layout.alignment: Qt.AlignBottom
                    text: root.width < 1000 ? "" : sn.detecting ? qsTr("Ferma ricerca") : qsTr("Rileva parametri")
                    iconName: sn.detecting ? "\ue047" : "\ue8b6"
                    ToolTip.visible: hovered
                    ToolTip.text: sn.detecting ? qsTr("Ferma ricerca") : qsTr("Rileva parametri")
                    variant: sn.detecting ? "dangerSoft" : "secondary"
                    enabled: !sn.running
                    onClicked: sn.toggleDetect()
                }
                AppButton {
                    objectName: "snifferStart"
                    Layout.alignment: Qt.AlignBottom
                    text: sn.state === "stopping" ? qsTr("Arresto…") : sn.running ? qsTr("Ferma") : qsTr("Avvia ascolto")
                    // 7.25: con l'icona, come Avvia/Ferma del Monitor e della cattura
                    iconName: sn.running ? "\ue047" : "\ue037"
                    variant: sn.running ? "dangerSoft" : "primary"
                    enabled: !sn.detecting && sn.state !== "stopping"
                    onClicked: sn.toggle()
                }
            }
            HintText {
                text: qsTr("Collega un adattatore RS-485 adatto all'ascolto, ai fili A e B e al riferimento comune del bus. Non usare un secondo master. L'app non trasmette; il comportamento elettrico dipende dall'adattatore.")
            }
            Text {
                Layout.fillWidth: true
                visible: sn.demoActive || backend.setting("conn/demo") === "true"
                text: qsTr("Demo: ") + sn.demoLine
                color: root.c.textMuted
                font.pixelSize: 11
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                visible: sn.error.length > 0
                Text {
                    objectName: "snifferError"
                    Layout.fillWidth: true
                    text: sn.error
                    textFormat: Text.PlainText
                    color: root.c.danger
                    wrapMode: Text.WordWrap
                    font.pixelSize: 12
                }
                AppButton {
                    text: qsTr("Disconnetti")
                    visible: sn.errorAction === "disconnect"
                    variant: "dangerSoft"
                    onClicked: backend.disconnectDevice()
                }
            }
            Text {
                Layout.fillWidth: true
                text: sn.detecting ? sn.detectText : sn.lineWarning.length ? sn.lineWarning
                      : sn.detectFound.certain === false ? qsTr("Parità incerta: pari e dispari non si distinguono dai byte ricevuti.") : ""
                visible: text.length > 0
                color: sn.detecting ? root.c.textMuted : root.c.warning
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                font.pixelSize: 12
            }
            ProgressBar { Layout.fillWidth: true; visible: sn.detecting; from: 0; to: 1; value: sn.detectProgress }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            MetricCard { Layout.fillWidth: true; caption: qsTr("Frame al secondo"); value: sn.metrics.framesPerS; detail: sn.metrics.framesDetail; icon: "\ue915" }
            MetricCard { Layout.fillWidth: true; caption: qsTr("Carico stimato"); value: sn.metrics.busLoad; detail: sn.metrics.loadDetail; icon: "\ue1a5" }
            MetricCard { Layout.fillWidth: true; caption: qsTr("Frame illeggibili"); value: sn.metrics.errorPct; detail: sn.metrics.errorDetail; icon: "\ue002" }
            MetricCard { Layout.fillWidth: true; caption: sn.metrics.activeLabel || qsTr("Slave attivi"); value: sn.metrics.active; detail: sn.metrics.activeDetail; icon: "\ue335" }
        }
        Card {
            cardKey: "sniffer/data"
            cardLabel: qsTr("Traffico osservato")
            Layout.fillWidth: true
            Layout.fillHeight: true
            minHeight: 300
            padding: 12
            RowLayout {
                Layout.fillWidth: true
                Segmented {
                    objectName: "snifferViews"
                    options: ["frames", "slaves", "registers", "stations"]
                    labels: [qsTr("Frame"), qsTr("Slave", "ascolto"), qsTr("Registri", "ascolto"), qsTr("Stazioni MS/TP")]
                    current: root.view
                    onPicked: function(v) { root.view = v }
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Svuota")
                    variant: "ghost"
                    enabled: sn.hasData
                    onClicked: { root.selectedFrame = ({}); sn.clear() }
                }
                AppButton {
                    text: qsTr("Esporta CSV")
                    enabled: root.view === "registers" ? sn.registers.count > 0 : sn.hasData
                    visible: root.view === "frames" || root.view === "registers"
                    onClicked: { saveDialog.registers = root.view === "registers"; saveDialog.open() }
                }
                AppButton {
                    text: qsTr("Esporta pcap")
                    variant: "ghost"
                    enabled: sn.hasData
                    visible: root.view === "frames" || root.view === "stations"
                    ToolTip.visible: hovered; ToolTip.delay: 500
                    ToolTip.text: qsTr("I frame BACnet MS/TP in un file pcap, da aprire con un analizzatore di pacchetti")
                    onClicked: pcapDialog.open()
                }
            }
            RowLayout {
                Layout.fillWidth: true
                visible: root.view === "frames"
                SearchField { placeholder: qsTr("Filtra i frame"); expandedWidth: 220; onEdited: sn.setFilter(text) }
                AppSwitch { text: qsTr("Pausa vista"); checked: sn.paused; onToggled: sn.setPaused(checked) }
                AppSwitch { text: qsTr("Scorrimento automatico"); checked: root.autoScroll; onToggled: root.autoScroll = checked }
                Item { Layout.fillWidth: true }
                Text { text: qsTr("%1 frame").arg(sn.totalFrames); color: root.c.textMuted; font.pixelSize: 11 }
            }
            DataTable {
                id: frames
                objectName: "snifferFrames"
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: root.view === "frames"
                accessibleName: qsTr("Frame osservati sul bus")
                settingsKey: "Sniffer/frames"
                model: sn.frames
                rowHeight: 30
                emptyTitle: qsTr("Nessun frame osservato")
                emptyText: qsTr("Avvia l'ascolto con i parametri della linea, oppure usa Rileva parametri.")
                columns: [
                    { title: qsTr("ORA"), role: "time", width: 105, mono: true },
                    { title: qsTr("DA"), role: "src", width: 65, mono: true },
                    { title: qsTr("A"), role: "dst", width: 60, mono: true },
                    { title: qsTr("TIPO"), role: "kind", width: 130 },
                    { title: qsTr("DESCRIZIONE"), role: "text", flex: 1, min: 200, color: function(v, row) { return root.tone(row.tone) } },
                    { title: "ms", role: "ms", width: 60, mono: true },
                    { title: "CRC", role: "crc", width: 60 }
                ]
                onCurrentRowChanged: root.selectedFrame = sn.frameAt(currentRow)
                onContextRequested: function(row) { frameMenu.row = row; frameMenu.popup() }
            }
            Text {
                Layout.fillWidth: true
                visible: root.view === "frames" && !!root.selectedFrame.hex
                text: root.selectedFrame.hex || ""
                textFormat: Text.PlainText
                color: root.c.textMuted
                font.family: theme.mono
                font.pixelSize: 11
                wrapMode: Text.WrapAnywhere
                maximumLineCount: 3
                elide: Text.ElideRight
            }
            DataTable {
                objectName: "snifferSlaves"
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: root.view === "slaves"
                accessibleName: qsTr("Slave Modbus osservati")
                model: sn.slaves
                settingsKey: "Sniffer/slaves"
                emptyTitle: qsTr("Nessuno slave osservato")
                emptyText: qsTr("Le domande e le risposte Modbus identificano gli slave presenti sul bus.")
                columns: [
                    { title: "SLAVE", role: "slave", width: 65, mono: true },
                    { title: qsTr("DOMANDE"), role: "requests", flex: 1, min: 80 },
                    { title: qsTr("RISPOSTE"), role: "responses", flex: 1, min: 80 },
                    { title: qsTr("ECCEZIONI"), role: "exceptions", flex: 1, min: 105 },
                    { title: qsTr("TIMEOUT"), role: "timeouts", flex: 1, min: 75 },
                    { title: qsTr("MEDIA ms"), role: "avgMs", width: 90 },
                    { title: qsTr("ULTIMA VOLTA"), role: "lastSeen", width: 110 }
                ]
            }
            DataTable {
                id: registers
                objectName: "snifferRegisters"
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: root.view === "registers"
                accessibleName: qsTr("Registri Modbus osservati")
                model: sn.registers
                settingsKey: "Sniffer/registers"
                emptyTitle: qsTr("Nessun registro osservato")
                emptyText: qsTr("I valori sono quelli visti sul bus: non vengono riletti dall'app.")
                columns: [
                    { title: "SLAVE", role: "slave", width: 65 },
                    { title: qsTr("TABELLA"), role: "tableName", flex: 1, min: 130 },
                    { title: qsTr("INDIRIZZO"), role: "addressText", width: 100 },
                    { title: qsTr("VALORE"), role: "value", width: 90 },
                    { title: "HEX", role: "hex", width: 90, mono: true },
                    { title: qsTr("ULTIMO ACCESSO"), role: "lastAccess", flex: 1, min: 120 },
                    { title: qsTr("ULTIMA VOLTA"), role: "lastSeen", width: 110 }
                ]
                onContextRequested: function(row) { registerMenu.row = row; registerMenu.popup() }
            }
            HintText {
                visible: root.view === "registers"
                text: qsTr("Valori grezzi osservati, non una lettura aggiornata. Per interrogarli usa Aggiungi al Monitor dal menu della riga; il Monitor invia richieste solo quando lo avvii.")
            }
            DataTable {
                objectName: "snifferStations"
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: root.view === "stations"
                accessibleName: qsTr("Stazioni BACnet MS/TP osservate")
                model: sn.stations
                settingsKey: "Sniffer/stations"
                emptyTitle: qsTr("Nessuna stazione MS/TP osservata")
                emptyText: qsTr("Il passaggio del token identifica i master e l'ordine dell'anello.")
                columns: [
                    { title: qsTr("INDIRIZZO"), role: "address", width: 100 },
                    { title: qsTr("RUOLO"), role: "role", flex: 1, min: 100 },
                    { title: qsTr("FRAME"), role: "frames", width: 80 },
                    { title: "TOKEN", role: "tokens", width: 80 },
                    { title: qsTr("RICERCHE"), role: "polls", flex: 1, min: 100 },
                    { title: qsTr("SENZA RISPOSTA"), role: "unanswered", flex: 1, min: 120 },
                    { title: qsTr("SUCCESSIVO"), role: "successor", width: 105 }
                ]
            }
            HintText { visible: root.view === "stations"; text: sn.ringText }
        }
    }
    Connections {
        target: sn.frames
        function onCountChanged() {
            if (root.autoScroll && !sn.paused && !frames.sorted && (frames.view.atYEnd || frames.view.count < 5))
                frames.view.positionViewAtEnd()
        }
    }
    AppMenu {
        id: frameMenu
        property int row: -1
        Action { text: qsTr("Copia riga"); onTriggered: sn.copyFrame(frameMenu.row) }
        Action { text: qsTr("Copia messaggio (hex)"); onTriggered: backend.copyText(sn.frameAt(frameMenu.row).hex || "") }
    }
    AppMenu {
        id: registerMenu
        property int row: -1
        Action { text: qsTr("Aggiungi al Monitor"); onTriggered: sn.addRegisterToMonitor(registerMenu.row) }
    }
    FileDialog {
        id: saveDialog
        property bool registers: false
        title: registers ? qsTr("Esporta i registri osservati") : qsTr("Esporta i frame osservati")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File CSV (*.csv)")]
        defaultSuffix: "csv"
        onAccepted: registers ? sn.exportRegisters(selectedFile) : sn.exportFrames(selectedFile)
    }
    FileDialog {
        id: pcapDialog
        title: qsTr("Esporta i frame MS/TP in pcap")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File pcap (*.pcap)")]
        defaultSuffix: "pcap"
        onAccepted: sn.exportPcap(selectedFile)
    }
}
