import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: backend.readerFields
    readonly property bool bitType: backend.shownRegtype === "Coils" || backend.shownRegtype === "Discrete Inputs"
    readonly property bool bitField: f.regtype === "Coils" || f.regtype === "Discrete Inputs"
    readonly property bool writable: backend.shownRegtype === "Holding Registers" || backend.shownRegtype === "Coils"
    property var toast: null
    property string panel: "Valore"
    // 7.18.1: la riga dei parametri deve stare intera anche a 1180 px con Personalizza aperto
    // (barra laterale di 300 px): sotto `narrowBar` campi e spazi piu' stretti e "Continua", sotto
    // `tightBar` Opzioni con la sola icona (il nome resta nel suggerimento)
    readonly property bool narrowBar: width < 975
    readonly property bool tightBar: width < 860
    // 7.18.1: la scheda Registri non scende sotto il suo titolo e i suoi pulsanti (con il pannello
    // a destra allargato al massimo andava a 320 px e Scrivi FC06, Copia ed Esporta CSV finivano
    // sotto la maniglia): padding, titolo, spazio, pulsanti con i loro spazi, margine
    readonly property real tableMinWidth: Math.ceil(2 * tableCard.padding + tableTitle.advanceWidth + 10
                                                    + directWriteButton.implicitWidth + copyTableButton.implicitWidth
                                                    + csvButton.implicitWidth + 2 * 8) + 8

    TextMetrics { id: tableTitle; font.pixelSize: 15; font.weight: Font.DemiBold; text: tableCard.title }

    readonly property var optionalColumns: [
        {title: qsTr("NOME E UNITÀ"), role: "mapLabel", width: 180},
        {title: qsTr("DECIMALE"), role: "decimal", width: 90, mono: true, align: "right"},
        {title: qsTr("HEX"), role: "hex", width: 90, mono: true},
        {title: qsTr("BINARIO"), role: "binary", flex: 1, min: 150, mono: true, color: function(v) { return root.c.textMuted }},
        {title: qsTr("INT16"), role: "int16", width: 80, mono: true, align: "right"},
        {title: qsTr("UINT16"), role: "uint16", width: 80, mono: true, align: "right"},
        {title: root.f.kind === "Raw" ? qsTr("INTERPRETATO") : root.f.kind, role: "interpreted", width: 150, mono: true, strong: true, align: "right", color: function(v) { return root.c.accent }}
    ]
    function set(key, value) { backend.setReaderField(key, String(value)) }
    function groupStart(row) {
        var n = ({ INT32: 2, UINT32: 2, FLOAT32: 2, INT64: 4, UINT64: 4, FLOAT64: 4 })[f.kind] || 1
        return bitType ? row : row - (row % n)
    }
    function openWrite(row) {
        if (backend.readerPaused) { return }
        if (!writable) { toast && toast.show(backend.shownRegtype + qsTr(": sola lettura"), "warning"); return }
        writeDialog.openFor(groupStart(row))
    }
    function focusSlave() { slaveField.field.forceActiveFocus(); slaveField.field.selectAll() }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Lettura registri")
            subtitle: qsTr("Legge e scrive i registri di un dispositivo, con decodifica dei valori")
            // 7.5: se lo slave smette di rispondere la pastiglia lo dice, invece di
            // "In lettura" accanto ai valori dell'ultima lettura riuscita
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.lastReadAt.length > 0
                tone: backend.readerFailure.length ? "danger" : backend.readerRunning ? "success" : "neutral"
                pulse: backend.readerRunning
                // 7.18.2: valori di una connessione chiusa o precedente: non "ultima lettura" del dispositivo di adesso
                text: backend.readerSnapshotState === "session" || backend.readerSnapshotState === "offline"
                      ? qsTr("Lettura precedente · ") + backend.lastReadAt
                      : backend.readerPaused ? qsTr("In pausa · acquisizione ") + backend.lastReadAt
                      : backend.readerFailure.length ? qsTr("Non risponde · ultima lettura ") + backend.lastReadAt
                      : (backend.readerRunning ? qsTr("In lettura · ") : qsTr("Ultima lettura · ")) + backend.lastReadAt + " · " + backend.lastReadMs + qsTr(" ms")
            }
        }

        // ------------------------------------------------ parametri
        // 7.18-beta1 (grafica): in vista solo cosa leggere e i pulsanti; interpretazione, ordine dei
        // byte, notazione, intervallo e configurazioni recenti nel pannello Opzioni
        Card {
            cardKey: "reader/params"
            cardLabel: qsTr("Parametri di lettura")
            Layout.fillWidth: true
            padding: 16
            RowLayout {
                objectName: "readerParams"
                Layout.fillWidth: true
                spacing: root.narrowBar ? 8 : 12
                AppField { id: slaveField; label: qsTr("Slave"); value: root.f.slave; fieldWidth: root.narrowBar ? 60 : 70; mono: true; onEdited: root.set("slave", text); onAccepted: backend.readOnce() }
                AppCombo { label: qsTr("Tabella"); fieldWidth: 170; model: backend.registerTypes
                           value: root.f.regtype; onActivated: function(v) { root.set("regtype", v) } }
                AppField { label: qsTr("Indirizzo"); value: root.f.address; fieldWidth: root.narrowBar ? 86 : 100; mono: true; error: backend.readerError.indexOf(qsTr("ndirizzo")) >= 0 || backend.readerError.indexOf(qsTr("PLC")) >= 0
                           onEdited: root.set("address", text); onAccepted: backend.readOnce() }
                AppField { label: qsTr("Quantità"); value: root.f.count; fieldWidth: root.narrowBar ? 66 : 80; mono: true; error: backend.readerError.indexOf(qsTr("Quantit")) >= 0
                           onEdited: root.set("count", text); onAccepted: backend.readOnce() }
                // 7.18.1: i registri dopo (o prima) della stessa quantita', e li legge
                Row {
                    Layout.alignment: Qt.AlignBottom
                    spacing: root.narrowBar ? 0 : 2
                    AppButton { objectName: "readerPrevBlock"; variant: "ghost"; iconName: "\ue5cb"; enabled: backend.readerHasPrevBlock
                                onClicked: backend.stepReaderBlock(-1); ToolTip.visible: hovered; ToolTip.delay: 600
                                ToolTip.text: qsTr("Blocco precedente: gli stessi registri prima di questi (Pag Su)") }
                    AppButton { objectName: "readerNextBlock"; variant: "ghost"; iconName: "\ue5cc"; enabled: backend.readerHasNextBlock
                                onClicked: backend.stepReaderBlock(1); ToolTip.visible: hovered; ToolTip.delay: 600
                                ToolTip.text: qsTr("Blocco successivo: gli stessi registri dopo questi (Pag Giù)") }
                }
                Item { Layout.fillWidth: true }
                OptionsButton {
                    id: readerOptions
                    objectName: "readerOptions"
                    Layout.alignment: Qt.AlignBottom
                    text: root.tightBar ? "" : qsTr("Opzioni")
                    ToolTip.visible: hovered && root.tightBar && !opened
                    ToolTip.delay: 600
                    ToolTip.text: qsTr("Opzioni della lettura")
                    panelTitle: qsTr("Opzioni della lettura")
                    panelWidth: 560
                    // il pallino: qualcosa che cambia i numeri della tabella e' diverso dal solito
                    changed: root.f.order !== "ABCD" || root.f.addrStyle !== backend.addressStyles[0]
                    RowLayout {
                        spacing: 16
                        AppCombo { objectName: "readerKind"; label: qsTr("Interpreta come"); fieldWidth: 130; model: backend.interpretOptions; enabled: !root.bitField
                                   value: root.f.kind; onActivated: function(v) { root.set("kind", v) } }
                        Segmented { label: qsTr("Ordine byte / word"); options: backend.byteOrders; current: root.f.order; mono: true; enabled: !root.bitField
                                    onPicked: function(v) { root.set("order", v) } }
                    }
                    RowLayout {
                        spacing: 16
                        Segmented { label: qsTr("Notazione indirizzi"); options: backend.addressStyles; current: root.f.addrStyle
                                    onPicked: function(v) { root.set("addrStyle", v) } }
                        AppField { label: qsTr("Intervallo"); value: root.f.interval; suffix: "ms"; fieldWidth: 96; mono: true; onEdited: root.set("interval", text) }
                    }
                    HintText {
                        text: qsTr("Interpreta come e l'ordine dei byte cambiano la colonna dei valori e il pannello a destra; la notazione cambia solo come scrivi e vedi gli indirizzi. L'intervallo vale per la lettura continua.")
                    }
                    // 7.14.2: con l'icona si capisce che e' un pulsante (senza sembrava il titolo di una sezione)
                    AppButton { compact: true; variant: "ghost"; iconName: "\ue889"; text: qsTr("Configurazioni recenti"); enabled: backend.readerRecent.length > 0
                                onClicked: { readerOptions.close(); recentMenu.popup() } }
                }
                // 7.21: Leggi e' l'operazione di tutti i giorni, quindi l'azione principale (contorno
                // sfumato); la lettura continua e' secondaria finche' non parte (poi Ferma)
                AppButton { objectName: "readerReadOnce"; Layout.alignment: Qt.AlignBottom; variant: "primary"; iconName: "\ue5d5"; text: qsTr("Leggi"); enabled: backend.connected && !backend.readerRunning
                            onClicked: backend.readOnce(); ToolTip.visible: hovered; ToolTip.delay: 600; ToolTip.text: qsTr("Lettura singola (F5)") }
                // 7.18.1: con la lettura continua ci sono anche Pausa e Ferma; nella riga stretta Pausa
                // resta con la sola icona (il nome e' nel suggerimento), se no a 1180 px la riga usciva
                AppButton { objectName: "readerPause"; Layout.alignment: Qt.AlignBottom; variant: "ghost"; iconName: root.narrowBar ? "\ue034" : ""
                            text: root.narrowBar ? "" : qsTr("Pausa"); visible: backend.readerRunning
                            onClicked: backend.pauseReader(); ToolTip.visible: hovered; ToolTip.delay: 600
                            // il pulsante che fa ripartire si chiama come si vede: stretto e' "Riprendi"
                            ToolTip.text: root.narrowBar
                                          ? qsTr("Pausa") + ": " + qsTr("Ferma la lettura continua e tiene a video questi valori: Riprendi la fa ripartire")
                                          : qsTr("Ferma la lettura continua e tiene a video questi valori: Riprendi lettura la fa ripartire") }
                AppButton { objectName: "readerToggle"; Layout.alignment: Qt.AlignBottom; variant: backend.readerRunning ? "dangerSoft" : "secondary"
                            iconName: backend.readerRunning ? "\ue047" : "\ue037"
                            text: backend.readerRunning ? qsTr("Ferma")
                                  : backend.readerPaused ? (root.narrowBar ? qsTr("Riprendi") : qsTr("Riprendi lettura"))
                                  : root.narrowBar ? qsTr("Continua") : qsTr("Lettura continua")
                            enabled: backend.connected
                            onClicked: backend.toggleReader()
                            ToolTip.visible: hovered && root.narrowBar && !backend.readerRunning; ToolTip.delay: 600
                            ToolTip.text: backend.readerPaused ? qsTr("Riprendi la lettura continua, ogni %1 ms").arg(root.f.interval)
                                          : qsTr("Lettura continua ogni %1 ms").arg(root.f.interval) }
            }
            // gli indirizzi nelle tre notazioni e le opzioni che contano, in una riga
            Text {
                objectName: "readerSummary"
                Layout.fillWidth: true
                readonly property string options: (root.bitField || root.f.kind === "Raw" ? "" : qsTr(root.f.kind) + " " + root.f.order + "   ·   ")
                                                  + qsTr("continua ogni %1 ms").arg(root.f.interval)
                text: backend.readerError.length ? backend.readerError
                      : backend.addressHint + (backend.addressHint.length ? "   ·   " : "") + options
                color: backend.readerError.length ? root.c.danger : root.c.textFaint
                font.pixelSize: 11
                font.family: backend.readerError.length ? theme.sans : theme.mono
                elide: Text.ElideRight
            }
        }

        // ------------------------------------------------ tabella + pannello
        SplitView {
            id: readerSplit
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: Qt.Horizontal
            handle: Rectangle {
                implicitWidth: 16
                color: "transparent"
                Rectangle { anchors.centerIn: parent; width: 2; height: 32; radius: 1; color: SplitHandle.hovered ? root.c.accent : root.c.border }
            }
            onResizingChanged: if (!resizing) backend.setReaderPaneWidth(detailPanel.width)

            Card {
                id: tableCard
                cardKey: "reader/table"
                title: qsTr("Registri", "modbus")
                SplitView.fillWidth: true
                SplitView.minimumWidth: root.tableMinWidth
                padding: 12
                actions: [
                    AppButton { id: directWriteButton; objectName: "directWriteButton"; compact: true; iconName: "\ue3c9"; text: qsTr("Scrivi FC06…")
                                enabled: backend.connected && !backend.directWriteBusy
                                onClicked: directWriteDialog.prepare() },
                    AppButton { id: copyTableButton; compact: true; variant: "ghost"; iconName: "\ue14d"; text: qsTr("Copia"); enabled: backend.registers.count > 0
                                onClicked: backend.copyText(backend.tableAsText(true)) },
                    AppButton { id: csvButton; compact: true; variant: "ghost"; iconName: "\uf090"; text: qsTr("Esporta CSV"); enabled: backend.registers.count > 0
                                onClicked: saveDialog.open() }
                ]
                // 7.18.2 (BS-01, BS-09): da dove vengono i valori in tabella (dispositivo, slave,
                // tabella, blocco, ora), separati dai campi in alto, che dicono la prossima lettura
                ColumnLayout {
                    objectName: "readerOrigin"
                    Layout.fillWidth: true
                    visible: backend.readerOrigin.length > 0
                    spacing: 2
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Dati letti da %1").arg(backend.readerOrigin)
                        color: root.c.textMuted; font.pixelSize: 11
                        elide: Text.ElideRight
                        ToolTip.visible: originHover.hovered && truncated; ToolTip.delay: 600; ToolTip.text: text
                        HoverHandler { id: originHover }
                    }
                    Text {
                        objectName: "readerSnapshotNote"
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: backend.readerSnapshotNote
                        color: backend.readerSnapshotState === "session" || backend.readerSnapshotState === "offline"
                               ? root.c.warning : root.c.textMuted
                        font.pixelSize: 11; font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        ToolTip.visible: noteHover.hovered && truncated; ToolTip.delay: 600; ToolTip.text: text
                        HoverHandler { id: noteHover }
                    }
                }
                DataTable {
                    id: table
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: backend.registers
                    groupRole: "group"
                    emptyIcon: "\ue265"
                    // 7.5: cambiando slave la tabella si svuota; se il nuovo non risponde lo dice qui
                    emptyTitle: !backend.connected ? qsTr("Non connesso") : backend.readerFailure.length ? qsTr("Nessuna risposta")
                                : qsTr("Nessuna lettura")
                    emptyText: !backend.connected ? qsTr("Apri una connessione dalla barra in alto, oppure attiva la Demo.")
                               : backend.readerFailure.length ? backend.readerFailure + (backend.readerRunning ? qsTr(". La lettura continua riprova da sola.") : "")
                               : qsTr("Imposta slave, tabella, indirizzo e quantità, poi Leggi (F5) o Lettura continua.")
                    // 7.10: le colonne si scelgono col tasto destro sull'intestazione (prima il pulsante "Colonne")
                    columnChoices: root.bitType ? [] : root.optionalColumns.filter(function(column) { return column.role !== "mapLabel" || backend.decodeMap.count > 0 })
                    shownChoices: backend.readerColumns
                    onColumnChoiceToggled: function(role, visible) { backend.setReaderColumn(role, visible) }
                    columns: root.bitType ? [
                        { title: qsTr("INDIRIZZO"), role: "address", width: 110, mono: true, strong: true },
                        { title: qsTr("STATO"), role: "hex", width: 110, mono: true, strong: true, color: function(v) { return v === "ON" ? root.c.success : root.c.textFaint } },
                        { title: qsTr("VALORE"), role: "decimal", flex: 1, mono: true }
                    ] : [{ title: qsTr("INDIRIZZO"), role: "address", width: 100, mono: true, strong: true }].concat(
                        root.optionalColumns.filter(function(column) { return (column.role !== "mapLabel" || backend.decodeMap.count > 0) && backend.readerColumns.indexOf(column.role) >= 0 }))
                    cellNote: backend.readerPaused ? qsTr("Acquisizione in pausa: %1").arg(backend.lastReadAt) : backend.readerFailure
                    onCurrentRowChanged: backend.selectRow(currentRow)
                    onActivated: function(row) { root.openWrite(row) }
                    onContextRequested: function(row, x, y) { rowMenu.row = row; rowMenu.popup() }
                }
            }

            Card {
                cardKey: "reader/detail"
                cardLabel: qsTr("Valore e mappa")
                id: detailPanel
                SplitView.preferredWidth: root.panel === "Mappa" ? Math.max(360, backend.readerPaneWidth) : backend.readerPaneWidth
                SplitView.minimumWidth: 240
                SplitView.maximumWidth: Math.max(240, readerSplit.width - root.tableMinWidth - 16)
                padding: 18
                clip: true

                Segmented {
                    Layout.fillWidth: true
                    options: ["Valore", "Mappa"]
                    current: root.panel
                    segmentWidth: 0
                    onPicked: function(v) { root.panel = v }
                }

                ScrollView {
                    id: mapScroll
                    visible: root.panel === "Mappa"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.vertical: AppScrollBar {}
                    DecodeMapPanel {
                        width: mapScroll.availableWidth
                        height: Math.max(implicitHeight, mapScroll.availableHeight)
                    }
                }

                ColumnLayout {
                    visible: root.panel === "Valore"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 12

                    Text { text: qsTr("Valore interpretato"); color: theme.c.textMuted; font.pixelSize: 12; font.weight: Font.Medium }
                    Text {
                        Layout.fillWidth: true
                        text: backend.interpretedValue
                        color: root.c.text
                        font.pixelSize: text.length > 14 ? 20 : 30
                        font.family: theme.mono
                        font.weight: Font.DemiBold
                        wrapMode: Text.WrapAnywhere
                        maximumLineCount: 3
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: backend.readerFailure.length > 0 || backend.readerPaused
                        text: backend.readerPaused ? qsTr("Acquisizione in pausa: %1").arg(backend.lastReadAt) : backend.readerFailure
                        color: backend.readerFailure.length ? root.c.warning : root.c.textMuted
                        font.pixelSize: 12; wrapMode: Text.WordWrap
                    }
                    Text { Layout.fillWidth: true; text: backend.interpretedInfo; color: root.c.textMuted; font.pixelSize: 12; wrapMode: Text.WordWrap }

                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border; visible: backend.orderPreview.length > 0; Layout.topMargin: 4 }
                    Text { visible: backend.orderPreview.length > 0; text: qsTr("Tutti gli ordini  ·  clic per scegliere"); color: root.c.textFaint; font.pixelSize: 12; font.weight: Font.Medium }
                    Repeater {
                        model: backend.orderPreview
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            height: 34; radius: 8
                            color: modelData.active ? root.c.accentSoft : orderArea.containsMouse ? root.c.hover : root.c.surface2
                            border.color: modelData.active ? root.c.accent : "transparent"
                            RowLayout {
                                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                                Text { text: modelData.order; color: modelData.active ? root.c.accent : root.c.textMuted; font.family: theme.mono; font.pixelSize: 12; font.weight: Font.DemiBold }
                                Text { text: modelData.value; color: root.c.text; font.family: theme.mono; font.pixelSize: 13; elide: Text.ElideLeft; horizontalAlignment: Text.AlignRight; Layout.fillWidth: true }
                            }
                            MouseArea { id: orderArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.set("order", modelData.order) }
                        }
                    }
                    Item { Layout.fillHeight: true }
                    Rectangle {
                        Layout.fillWidth: true
                        visible: root.height > 760
                        implicitHeight: tips.implicitHeight + 20
                        radius: 8
                        color: root.c.surface2
                        Column {
                            id: tips
                            anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 12
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 4
                            Text { text: qsTr("Suggerimenti"); color: root.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                            Text { width: parent.width; wrapMode: Text.WordWrap; color: root.c.textMuted; font.pixelSize: 11
                                   text: qsTr("Clic: decodifica da questa riga\nDoppio clic: scrittura\nClic destro: copia, monitor, mappa · F5: lettura singola") }
                        }
                    }
                }
            }
        }
    }

    AppMenu {
        id: recentMenu
        objectName: "readerRecentMenu"
        Instantiator {
            model: backend.readerRecent
            delegate: Action {
                required property int index
                required property var modelData
                text: qsTr("Slave %1 · %2 · indirizzo %3 · %4 valori · %5 %6").arg(modelData.slave).arg(modelData.regtype).arg(modelData.address).arg(modelData.count).arg(modelData.kind).arg(modelData.order)
                onTriggered: backend.restoreReaderRecent(index)
            }
            onObjectAdded: function(index, object) { recentMenu.insertAction(index, object) }
            onObjectRemoved: function(index, object) { recentMenu.removeAction(object) }
        }
    }
    AppMenu {
        id: rowMenu
        property int row: -1
        Action { text: qsTr("Scrivi valore…"); enabled: root.writable && !backend.readerPaused; onTriggered: root.openWrite(rowMenu.row) }
        Action { text: qsTr("Aggiungi al Monitor")
                 onTriggered: backend.addMonitorFromReader(backend.shownSlave, backend.registers.get(rowMenu.row).offset, backend.shownRegtype) }
        Action { text: qsTr("Aggiungi alla mappa di decodifica"); enabled: !root.bitType
                 onTriggered: { root.panel = "Mappa"; backend.addDecodeFromReader(rowMenu.row) } }
        Action { text: qsTr("Copia riga"); onTriggered: backend.copyText(backend.rowAsText(rowMenu.row)) }
        Action { text: qsTr("Copia valore interpretato"); onTriggered: backend.copyText(backend.interpretedValue) }
        Action { text: qsTr("Copia tabella"); onTriggered: backend.copyText(backend.tableAsText(true)) }
    }

    FileDialog {
        id: saveDialog
        title: qsTr("Esporta lettura in CSV")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File CSV (*.csv)")]
        defaultSuffix: "csv"
        currentFile: "file:///lettura_slave" + root.f.slave + ".csv"
        onAccepted: backend.exportCsv(selectedFile)
    }

    WriteDialog { id: writeDialog; objectName: "writeDialog" }
    DirectWriteDialog { id: directWriteDialog }
}
