import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

Item {
    id: root
    // 7.18.4 (prestazioni): un solo ascoltatore dei campioni del Monitor per tutti i grafici "Tutte".
    // Prima ogni grafico vivo (fino a centinaia, cacheBuffer) aveva la sua Connections e ogni
    // campione chiamava tutte; ora va solo al grafico della sua riga.
    property var chartsByKey: ({})
    function registerChart(chart) {
        if (chart.registeredKey.length && chartsByKey[chart.registeredKey] === chart) delete chartsByKey[chart.registeredKey]
        chart.registeredKey = chart.rowKey || ""
        if (chart.registeredKey.length) chartsByKey[chart.registeredKey] = chart
    }
    function unregisterChart(chart) {
        if (chart.registeredKey.length && chartsByKey[chart.registeredKey] === chart) delete chartsByKey[chart.registeredKey]
    }
    Connections {
        target: backend
        function onMonitorSample(key, value, alarm) {
            var chart = root.chartsByKey[key]
            if (chart) chart.push(value)
        }
        // 7.18.2 (P5): riga modificata in cio' che legge o converte
        function onMonitorHistoryReset(key) {
            var chart = root.chartsByKey[key]
            if (chart) chart.reload()
        }
    }
    readonly property var c: theme.c
    readonly property var f: backend.monitorFields
    readonly property bool bitTable: f.regtype === "Coils" || f.regtype === "Discrete Inputs"
    readonly property bool wideType: !bitTable && ["INT32", "UINT32", "FLOAT32", "INT64", "UINT64", "FLOAT64"].indexOf(f.type) >= 0
    readonly property bool numeric: !bitTable && f.type !== "BITFIELD"
    property var toast: null
    signal openReaderRow(string key)

    function set(key, value) { backend.setMonitorField(key, String(value)) }
    function openList() { openListDialog.open() }
    function saveList() {
        if (backend.monitorRows.count > 0) saveListDialog.open()
        else if (toast) toast.show(qsTr("L'elenco del Monitor è vuoto"), "warning")
    }
    function editRow(row) {
        var item = backend.monitorRows.get(row)
        if (!item || !item.key) return
        addRow.open()                       // prima apre (open() da fuori non annulla la modifica)
        backend.editMonitorRow(item.key)
    }
    // P7: conversione e soglie aperte se scelto, o se c'e' un errore li' (si deve vedere)
    readonly property bool conversionOpen: backend.monitorFormExpanded
        || [qsTr("Scala"), "Offset", qsTr("minima"), qsTr("massima")].some(function(w) { return backend.monitorError.indexOf(w) >= 0 })
    readonly property string noConversion: qsTr("valore come letto, senza soglie")
    readonly property string conversionSummary: {
        var parts = []
        var scale = String(f.scale || "").trim(), offset = String(f.offset || "").trim()
        if (numeric && scale !== "" && Number(scale.replace(",", ".")) !== 1) parts.push("×" + scale)
        if (numeric && offset !== "" && Number(offset.replace(",", ".")) !== 0)
            parts.push((offset.charAt(0) === "-" ? "" : "+") + offset)
        if (numeric && String(f.unit || "").trim() !== "") parts.push(String(f.unit).trim())
        if (numeric && f.decimals && f.decimals !== "auto") parts.push(qsTr("%1 decimali").arg(f.decimals))
        if (String(f.low || "").trim() !== "") parts.push("min " + String(f.low).trim())
        if (String(f.high || "").trim() !== "") parts.push("max " + String(f.high).trim())
        return parts.length ? parts.join("  ·  ") : noConversion
    }
    // 7.18.2 (BS-06): tutta la riga (slave, tabella, indirizzo, tipo, ordine), non solo lo slave
    function openRowInReader(row) {
        var item = backend.monitorRows.get(row)
        if (item && item.key) root.openReaderRow(item.key)
    }
    function stateColor(state) {
        return state === "ok" ? c.success : state === "warn" || state === "silent" ? c.warning
             : state === "offline" || state === "nolink" ? c.warning : c.textFaint
    }
    // clic su uno slave della striscia: la prima riga di quello slave
    function selectSlave(slave) {
        for (var i = 0; i < backend.monitorRows.count; i++) {
            if (backend.monitorRows.get(i).slave === slave) {
                table.currentRow = i
                return
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            id: monitorHeader
            Layout.fillWidth: true
            title: qsTr("Monitor")
            subtitle: qsTr("Polling di più slave e più valori, con grafico e soglie di allarme")
            AppButton {
                objectName: "monitorNextAlert"
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.monitorAlertCount > 0
                variant: "dangerSoft"; compact: true; iconName: "\ue002"
                text: qsTr("%1 fuori soglia").arg(backend.monitorAlertCount)
                accessibleName: text + ". " + qsTr("Vai alla prossima riga fuori soglia")
                ToolTip.visible: hovered; ToolTip.text: qsTr("Vai alla prossima riga fuori soglia")
                onClicked: {
                    var row = backend.nextMonitorAlert(table.currentRow)
                    if (row >= 0) {
                        if (row === table.currentRow) table.revealCurrentRow()
                        else table.currentRow = row
                        if (charts.visible) charts.positionViewAtIndex(row, ListView.Contain)
                    }
                }
            }
            // 7.13: un solo avviso (prima anche un pallino nel titolo e una riga in piu' sotto)
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.monitorDirty
                tone: "warning"
                text: qsTr("Modifiche non salvate")
            }
            // 7.14: in corsa e' uno stato (pastiglia verde che pulsa); fermo e' solo un conteggio, testo semplice
            readonly property string cycleText: backend.monitorRows.count + (backend.monitorRows.count === 1 ? qsTr(" riga") : qsTr(" righe"))
                      + " → " + backend.monitorTransactions
                      + (backend.monitorTransactions === 1 ? qsTr(" transazione") : qsTr(" transazioni")) + qsTr(" per ciclo")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.monitorRows.count > 0 && backend.monitorRunning
                tone: "success"
                pulse: true
                text: monitorHeader.cycleText
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.monitorRows.count > 0 && !backend.monitorRunning
                text: monitorHeader.cycleText
                color: theme.c.textMuted
                font.pixelSize: 12
            }
        }

        // ------------------------------------------------ comandi
        // 7.18-beta1 (grafica): il modulo della riga nuova si apre con "Aggiungi riga" (resta aperto
        // per aggiungerne altre); intervallo e pausa sono in Opzioni. La tabella e i grafici hanno
        // tutta l'altezza.
        Card {
            cardKey: "monitor/params"
            cardLabel: qsTr("Comandi del monitor")
            Layout.fillWidth: true
            padding: 16

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                OptionsButton {
                    id: addRow
                    objectName: "monitorAddRow"
                    // 7.21: tutta la riga sulla linea dei campi (Grafici ha l'etichetta sopra)
                    Layout.alignment: Qt.AlignBottom
                    alignRight: false
                    variant: "secondary"
                    iconName: "\ue145"
                    text: qsTr("Aggiungi riga")
                    // 7.18.2 (P5): lo stesso modulo modifica una riga gia' nell'elenco
                    readonly property bool editing: backend.monitorEditing.length > 0
                    panelTitle: editing ? qsTr("Modifica: %1").arg(backend.monitorEditingTitle) : qsTr("Nuova riga del monitor")
                    panelWidth: 800
                    // dal pulsante si apre per una riga nuova; chiuso, la modifica non salvata si lascia
                    onOpening: backend.cancelMonitorEdit()
                    onOpenedChanged: if (!opened) backend.cancelMonitorEdit()
                    // cosa leggere
                    RowLayout {
                        spacing: 12
                        AppField {
                            id: slaveField
                            label: qsTr("Slave")
                            value: root.f.slave
                            placeholder: "1-10, 12"
                            fieldWidth: 110
                            mono: true
                            error: backend.monitorError.indexOf(qsTr("Slave")) >= 0
                            onEdited: root.set("slave", text)
                            onAccepted: backend.addMonitorRow()
                        }
                        AppCombo {
                            label: qsTr("Tabella")
                            fieldWidth: 170
                            model: backend.monitorTypes
                            value: root.f.regtype
                            onActivated: function(v) { root.set("regtype", v) }
                        }
                        AppCombo {
                            label: qsTr("Notazione")
                            fieldWidth: 112
                            model: backend.addressStyles
                            value: root.f.addrStyle
                            onActivated: function(v) { root.set("addrStyle", v) }
                        }
                        AppField {
                            label: qsTr("Indirizzo")
                            value: root.f.address
                            fieldWidth: 90
                            mono: true
                            error: backend.monitorError.indexOf(qsTr("ndirizzo")) >= 0
                            onEdited: root.set("address", text)
                            onAccepted: backend.addMonitorRow()
                        }
                        AppCombo {
                            label: qsTr("Tipo")
                            fieldWidth: 116
                            mono: true
                            enabled: !root.bitTable
                            model: root.bitTable ? ["BIT"] : backend.monitorSigns
                            value: root.bitTable ? "BIT" : root.f.type
                            onActivated: function(v) { root.set("type", v) }
                        }
                        AppCombo {
                            label: qsTr("Ordine")
                            fieldWidth: 90
                            mono: true
                            enabled: root.wideType
                            model: backend.byteOrders
                            value: root.f.order
                            onActivated: function(v) { root.set("order", v) }
                        }
                    }

                    // come mostrarlo: il nome sempre; conversione e soglie in una sezione che si
                    // apre (7.18.2, P7), chiusa con il riepilogo di cio' che non e' quello di partenza
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        AppField {
                            label: qsTr("Nome")
                            value: root.f.label
                            placeholder: qsTr("Temperatura mandata")
                            fieldWidth: 220
                            onEdited: root.set("label", text)
                            onAccepted: backend.addMonitorRow()
                        }
                        AppButton {
                            objectName: "monitorConversionToggle"
                            Layout.alignment: Qt.AlignBottom
                            variant: "ghost"
                            iconName: root.conversionOpen ? "\ue5ce" : "\ue5cf"
                            text: qsTr("Conversione e soglie")
                            onClicked: backend.setMonitorFormExpanded(!backend.monitorFormExpanded)
                            Accessible.name: text + (root.conversionOpen ? qsTr(", aperta") : qsTr(", chiusa"))
                        }
                        Text {
                            objectName: "monitorConversionSummary"
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignBottom
                            Layout.bottomMargin: 9
                            visible: !root.conversionOpen
                            text: root.conversionSummary
                            color: root.conversionSummary === root.noConversion ? root.c.textFaint : root.c.accent
                            font.pixelSize: 12; font.family: theme.mono
                            elide: Text.ElideRight
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        visible: root.conversionOpen
                        AppField {
                            label: qsTr("Scala ×")
                            value: root.f.scale
                            fieldWidth: 80
                            mono: true
                            enabled: root.numeric
                            error: backend.monitorError.indexOf(qsTr("Scala")) >= 0
                            onEdited: root.set("scale", text)
                        }
                        AppField {
                            label: qsTr("Offset +")
                            value: root.f.offset
                            fieldWidth: 80
                            mono: true
                            enabled: root.numeric
                            error: backend.monitorError.indexOf(qsTr("Offset")) >= 0
                            onEdited: root.set("offset", text)
                        }
                        AppField {
                            label: qsTr("Unità")
                            value: root.f.unit
                            placeholder: qsTr("°C")
                            fieldWidth: 74
                            enabled: root.numeric
                            onEdited: root.set("unit", text)
                        }
                        // 7.18.1: le cifre a video; Copia valore e CSV hanno sempre tutte le cifre
                        DecimalsCombo {
                            objectName: "monitorDecimals"
                            enabled: root.numeric
                            value: root.f.decimals || "auto"
                            onActivated: function(v) { root.set("decimals", v) }
                        }
                        AppField {
                            label: qsTr("Soglia min")
                            value: root.f.low
                            fieldWidth: 88
                            mono: true
                            error: backend.monitorError.indexOf(qsTr("minima")) >= 0
                            onEdited: root.set("low", text)
                        }
                        AppField {
                            label: qsTr("Soglia max")
                            value: root.f.high
                            fieldWidth: 88
                            mono: true
                            error: backend.monitorError.indexOf(qsTr("massima")) >= 0
                            onEdited: root.set("high", text)
                        }
                    }
                    // gli indirizzi nelle tre notazioni, o l'errore dell'ultima aggiunta
                    Text {
                        objectName: "monitorAddHint"
                        Layout.fillWidth: true
                        text: backend.monitorError.length ? backend.monitorError : backend.monitorAddressHint
                        color: backend.monitorError.length ? root.c.danger : root.c.textFaint
                        font.pixelSize: 11
                        font.family: backend.monitorError.length ? theme.sans : theme.mono
                        elide: Text.ElideRight
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        // le voci di una mappa o di un profilo usano Slave e Tabella qui sopra: per
                        // questo stanno nel pannello e non nella barra. Si chiude se va bene, per
                        // vedere le righe nuove; con un errore resta aperto e lo mostra.
                        AppButton {
                            objectName: "monitorFromMap"
                            visible: !addRow.editing
                            variant: "ghost"
                            iconName: "\ue55b"
                            text: qsTr("Dalla mappa")
                            onClicked: { backend.addMonitorFromMap(); if (!backend.monitorError.length) addRow.close() }
                            ToolTip.visible: hovered
                            ToolTip.delay: 600
                            ToolTip.text: qsTr("Le voci della mappa di decodifica (Lettura registri) su ogni slave del campo Slave")
                        }
                        AppButton {
                            variant: "ghost"
                            visible: !addRow.editing
                            iconName: "\ue2c8"
                            text: qsTr("Da un profilo .json…")
                            onClicked: profileDialog.open()
                            ToolTip.visible: hovered
                            ToolTip.delay: 600
                            ToolTip.text: qsTr("Le voci di un profilo salvato su ogni slave del campo Slave, nella Tabella scelta")
                        }
                        Item { Layout.fillWidth: true }
                        AppButton {
                            objectName: "monitorEditCancel"
                            visible: addRow.editing
                            variant: "ghost"
                            text: qsTr("Annulla")
                            onClicked: addRow.close()
                        }
                        AppButton {
                            objectName: "monitorAddConfirm"
                            variant: "primary"
                            iconName: addRow.editing ? "\ue161" : "\ue145"
                            text: addRow.editing ? qsTr("Salva modifiche") : qsTr("Aggiungi")
                            onClicked: {
                                var editing = addRow.editing
                                backend.addMonitorRow()
                                if (editing && !backend.monitorError.length) addRow.close()
                            }
                            ToolTip.visible: hovered && !addRow.editing
                            ToolTip.delay: 600
                            ToolTip.text: qsTr("Aggiunge il valore a ogni slave del campo Slave (es. 1-10, 12)")
                        }
                    }
                }
                // 7.18.2 (P2): quanti grafici (come nel Monitor COV); con "Nessuno" la tabella ha tutta
                // la larghezza, con "Riga scelta" un grafico grande e il dettaglio della riga
                Segmented {
                    objectName: "monitorChartMode"
                    Layout.alignment: Qt.AlignBottom
                    label: qsTr("Grafici")
                    options: ["Riga scelta", "Tutte", "Nessuno"]
                    current: backend.monitorChartMode
                    onPicked: function(v) { backend.setMonitorChartMode(v) }
                }
                AppButton {
                    id: listButton
                    Layout.alignment: Qt.AlignBottom
                    variant: "ghost"
                    iconName: "\ue896"
                    text: qsTr("Elenco")
                    onClicked: listMenu.popup(listButton, 0, listButton.height + 4)
                }
                Item { Layout.fillWidth: true }
                OptionsButton {
                    objectName: "monitorOptions"
                    Layout.alignment: Qt.AlignBottom
                    panelTitle: qsTr("Opzioni del monitor")
                    panelWidth: 380
                    changed: (parseInt(root.f.pause) || 0) > 0     // vuota o "0": nessuna pausa
                    RowLayout {
                        spacing: 12
                        AppField {
                            label: qsTr("Intervallo")
                            value: root.f.interval
                            suffix: "ms"
                            fieldWidth: 96
                            mono: true
                            onEdited: root.set("interval", text)
                        }
                        AppField {
                            label: qsTr("Pausa fra letture")
                            value: root.f.pause
                            suffix: "ms"
                            fieldWidth: 96
                            mono: true
                            onEdited: root.set("pause", text)
                        }
                    }
                    HintText {
                        text: qsTr("L'intervallo è ogni quanto ricomincia il giro di tutte le righe; la pausa è fra una domanda e l'altra, per i dispositivi lenti o i gateway.")
                    }
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: backend.monitorRunning ? "dangerSoft" : "primary"
                    iconName: backend.monitorRunning ? "\ue047" : "\ue037"
                    text: backend.monitorRunning ? qsTr("Ferma") : qsTr("Avvia monitor")
                    enabled: backend.connected && backend.monitorRows.count > 0
                    onClicked: backend.toggleMonitor()
                }
            }
        }

        // ------------------------------------------------ tabella + grafici
        PaneSplit {
            id: panels
            settingsKey: "monitor"
            defaultWidth: 430
            Layout.fillWidth: true
            Layout.fillHeight: true

            Card {
                cardKey: "monitor/table"
                cardLabel: qsTr("Valori")
                SplitView.fillWidth: true
                SplitView.minimumWidth: 320
                padding: 12

                // uno per slave: in linea (tempo di risposta), eccezioni, offline
                RowLayout {
                    Layout.fillWidth: true
                    visible: backend.monitorSlaves.count > 0
                    spacing: 10
                    Text {
                        text: backend.monitorSlavesText
                        color: root.c.textMuted
                        font.pixelSize: 12
                        font.weight: Font.Medium
                        Layout.maximumWidth: 260
                        elide: Text.ElideRight
                    }
                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 26
                        ListView {
                            id: strip
                            objectName: "monitorSlaveStrip"
                            anchors.fill: parent
                            orientation: ListView.Horizontal
                            spacing: 6
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            model: backend.monitorSlaves
                            delegate: Rectangle {
                                id: chip
                                required property var model
                                required property int index
                                height: 26
                                width: chipRow.implicitWidth + 18
                                radius: 13
                                color: chipArea.containsMouse ? root.c.hover : chip.model.state === "offline" || chip.model.state === "nolink" ? root.c.warningSoft : root.c.surface2
                                border.color: chip.model.state === "offline" || chip.model.state === "nolink" ? root.c.warning : root.c.border
                                // 7.18.4: anche da tastiera e per i lettori di schermo (lo stato a parole)
                                activeFocusOnTab: true
                                Accessible.role: Accessible.Button
                                Accessible.name: qsTr("Slave ") + chip.model.slave + ": " + chip.model.text
                                Accessible.description: chip.model.detail
                                Accessible.onPressAction: root.selectSlave(chip.model.slave)
                                Keys.onSpacePressed: root.selectSlave(chip.model.slave)
                                Keys.onReturnPressed: root.selectSlave(chip.model.slave)
                                onActiveFocusChanged: if (activeFocus) ListView.view.positionViewAtIndex(chip.index, ListView.Contain)
                                FocusRing {}
                                Row {
                                    id: chipRow
                                    anchors.centerIn: parent
                                    spacing: 6
                                    Rectangle {
                                        width: 8; height: 8; radius: 4
                                        anchors.verticalCenter: parent.verticalCenter
                                        color: root.stateColor(chip.model.state)
                                    }
                                    Text {
                                        text: chip.model.slave
                                        color: root.c.text
                                        font.family: theme.mono
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                    }
                                    Text {
                                        text: chip.model.text
                                        color: chip.model.state === "offline" || chip.model.state === "nolink" ? root.c.warning : root.c.textMuted
                                        font.family: theme.mono
                                        font.pixelSize: 11
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                }
                                MouseArea {
                                    id: chipArea
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.selectSlave(chip.model.slave)
                                }
                                ToolTip.visible: chipArea.containsMouse || chip.activeFocus
                                ToolTip.delay: 400
                                ToolTip.text: qsTr("Slave ") + chip.model.slave + " · " + chip.model.detail
                            }
                        }
                        // 7.14.2: con molti slave (o la finestra stretta) l'elenco scorre di lato: una
                        // sfumatura sul bordo dice che ce ne sono altri, invece di una pastiglia tagliata a meta'
                        Rectangle {
                            objectName: "monitorStripMore"
                            anchors.right: parent.right
                            width: 36; height: strip.height
                            visible: strip.contentWidth > strip.width + 1 && !strip.atXEnd
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: "transparent" }
                                GradientStop { position: 1; color: root.c.surface }
                            }
                        }
                        Rectangle {
                            anchors.left: parent.left
                            width: 36; height: strip.height
                            visible: strip.contentWidth > strip.width + 1 && !strip.atXBeginning
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: root.c.surface }
                                GradientStop { position: 1; color: "transparent" }
                            }
                        }
                    }
                }

                // 7.18.2 (BS-05): fermato il Monitor i valori restano, ma si dice che sono fermi e da quando
                Rectangle {
                    objectName: "monitorStale"
                    Layout.fillWidth: true
                    visible: backend.monitorStaleText.length > 0
                    implicitHeight: staleRow.implicitHeight + 12
                    radius: 8
                    color: root.c.surface2
                    RowLayout {
                        id: staleRow
                        anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                        spacing: 8
                        Icon { name: "\ue034"; size: 15; color: root.c.warning }
                        Text {
                            Layout.fillWidth: true
                            text: backend.monitorStaleText
                            color: root.c.text; font.pixelSize: 12
                            elide: Text.ElideRight
                            ToolTip.visible: staleHover.hovered && truncated; ToolTip.delay: 500; ToolTip.text: text
                            HoverHandler { id: staleHover }
                        }
                    }
                }

                DataTable {
                settingsKey: "Monitor/0"
                    id: table
                    objectName: "monitorTable"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: backend.monitorRows
                    emptyIcon: ""
                    emptyTitle: qsTr("Nessuna riga")
                    emptyText: qsTr("Apri Aggiungi riga e scegli slave, tabella e indirizzo. \"1-10, 12\" nel campo Slave ")
                             + qsTr("aggiunge lo stesso valore a ogni slave; Dalla mappa aggiunge tutte le voci della ")
                             + qsTr("mappa di decodifica. I valori vicini dello stesso slave vengono letti insieme.")
                    readonly property bool stale: backend.monitorStaleText.length > 0
                    readonly property var valueColor: function(v, row) {
                        // fermo: tutto in grigio, anche una soglia superata (e' storica, non di adesso)
                        return table.stale ? root.c.textMuted
                               : row.state === "offline" ? root.c.warning
                               : row.state === "alarm" || row.state === "error"
                               ? root.c.danger : root.c.accent
                    }
                    rowOffline: function(row) { return !table.stale && row.state === "offline" }
                    rowWarning: function(row) {
                        if (table.stale) return ""
                        if (row.state === "alarm") return qsTr("Fuori soglia")
                        if (row.state === "offline") return qsTr("Nessuna risposta")
                        return row.state === "error" ? qsTr("Errore") : ""
                    }
                    rowNote: function(row) {
                        if (!table.stale && row.state === "alarm")
                            return qsTr("Fuori soglia") + " · " + row.fullText + "  " + row.limitsText
                        return row.errorDetail || (table.stale && row.sampleAt ? qsTr("Ultimo campione alle %1, monitor fermo").arg(row.sampleAt) : "")
                    }
                    readonly property var rawColor: function(v, row) {
                        return table.stale ? root.c.textMuted : row.state === "offline" ? root.c.warning
                             : row.state === "error" ? root.c.danger : root.c.textMuted
                    }
                    readonly property var muted: function(v) { return root.c.textMuted }
                    // finestra stretta (grafici accanto): prima sparisce il tipo, poi il grezzo
                    columns: width >= 760 ? [
                        { title: qsTr("SLAVE"), role: "slave", width: 60, mono: true, strong: true, align: "right" },
                        { title: qsTr("NOME"), role: "name", flex: 1, min: 100 },
                        { title: qsTr("INDIRIZZO"), role: "addressText", width: 96, mono: true, align: "right" },
                        { title: qsTr("TIPO"), role: "typeText", width: 118, mono: true, color: muted },
                        { title: qsTr("GREZZO"), role: "rawText", width: 124, mono: true, align: "right", color: rawColor },
                        { title: qsTr("VALORE"), role: "valueText", flex: 1, min: 90, mono: true, strong: true,
                          align: "right", color: valueColor },
                        { title: qsTr("UNITÀ"), role: "unit", width: 56, color: muted },
                        // 7.18.2 (BS-05): l'ora dell'ultimo campione della riga
                        { title: qsTr("ORA"), role: "sampleAt", width: 84, mono: true, color: muted,
                          tip: qsTr("Ora dell'ultimo campione letto") }
                    ] : width >= 640 ? [
                        { title: qsTr("SLAVE"), role: "slave", width: 60, mono: true, strong: true, align: "right" },
                        { title: qsTr("NOME"), role: "name", flex: 1, min: 100 },
                        { title: qsTr("INDIRIZZO"), role: "addressText", width: 96, mono: true, align: "right" },
                        { title: qsTr("TIPO"), role: "typeText", width: 118, mono: true, color: muted },
                        { title: qsTr("GREZZO"), role: "rawText", width: 124, mono: true, align: "right", color: rawColor },
                        { title: qsTr("VALORE"), role: "valueText", flex: 1, min: 90, mono: true, strong: true,
                          align: "right", color: valueColor },
                        { title: qsTr("UNITÀ"), role: "unit", width: 56, color: muted }
                    ] : width >= 520 ? [
                        { title: qsTr("SLAVE"), role: "slave", width: 60, mono: true, strong: true, align: "right" },
                        { title: qsTr("NOME"), role: "name", flex: 1, min: 90 },
                        { title: qsTr("INDIRIZZO"), role: "addressText", width: 92, mono: true, align: "right" },
                        { title: qsTr("GREZZO"), role: "rawText", width: 118, mono: true, align: "right", color: rawColor },
                        { title: qsTr("VALORE"), role: "valueText", flex: 1, min: 90, mono: true, strong: true,
                          align: "right", color: valueColor },
                        { title: qsTr("UNITÀ"), role: "unit", width: 52, color: muted }
                    ] : [
                        { title: qsTr("SLAVE"), role: "slave", width: 54, mono: true, strong: true, align: "right" },
                        { title: qsTr("NOME"), role: "name", flex: 1, min: 70 },
                        { title: qsTr("INDIRIZZO"), role: "addressText", width: 90, mono: true, align: "right" },
                        { title: qsTr("VALORE"), role: "valueText", flex: 1, min: 80, mono: true, strong: true,
                          align: "right", color: valueColor },
                        { title: qsTr("UNITÀ"), role: "unit", width: 50, color: muted }
                    ]
                    onActivated: function(row) { root.openRowInReader(row) }
                    onContextRequested: function(row, x, y) { rowMenu.row = row; rowMenu.popup() }
                }
            }

            Card {
                cardKey: "monitor/charts"
                shown: backend.monitorChartMode !== "Nessuno"
                SplitView.preferredWidth: panels.savedWidth
                SplitView.minimumWidth: 320
                SplitView.maximumWidth: Math.max(320, panels.width - 336)
                padding: 12
                title: qsTr("Grafici")
                subtitle: backend.monitorRows.count === 0 ? ""
                          : backend.monitorChartMode === "Riga scelta" ? qsTr("Clic su una riga della tabella: il suo grafico")
                          : qsTr("Ultimi 60 campioni · Soglie tratteggiate")
                clip: true

                Item {
                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    // "Riga scelta": un grafico grande della riga selezionata (la prima se nessuna)
                    ColumnLayout {
                        id: selectedPane
                        objectName: "monitorSelectedChart"
                        anchors.fill: parent
                        visible: backend.monitorChartMode === "Riga scelta" && backend.monitorRows.count > 0
                        spacing: 8
                        readonly property int row: table.currentRow >= 0 && table.currentRow < backend.monitorRows.count ? table.currentRow : 0
                        // RI-03 (ricontrollo della 7.18.2): get(row) e' una copia della riga. Prima
                        // dipendeva solo da count e indice, e valore, nome, ora e stato restavano
                        // quelli del momento della scelta: ora si rilegge a ogni cambio del modello
                        property int revision: 0
                        readonly property var item: (revision, backend.monitorRows.count, backend.monitorRows.get(row))
                        Connections {
                            target: backend.monitorRows
                            function onDataChanged() { selectedPane.revision++ }
                            function onRowsInserted() { selectedPane.revision++ }
                            function onRowsRemoved() { selectedPane.revision++ }
                            function onRowsMoved() { selectedPane.revision++ }
                            function onModelReset() { selectedPane.revision++ }
                        }
                        LiveChart {
                            id: selectedChart
                            objectName: "monitorSelectedLiveChart"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            rowKey: selectedPane.item ? selectedPane.item.key || "" : ""
                            title: selectedPane.item ? selectedPane.item.title || "" : ""
                            unit: selectedPane.item ? selectedPane.item.unit || "" : ""
                            limitsText: selectedPane.item ? selectedPane.item.limitsText || "" : ""
                            valueText: selectedPane.item ? selectedPane.item.valueText || "—" : "—"
                            rowState: selectedPane.item ? selectedPane.item.state || "idle" : "idle"
                            staleAt: table.stale && selectedPane.item ? selectedPane.item.sampleAt || "" : ""
                            low: selectedPane.item ? selectedPane.item.low : undefined
                            high: selectedPane.item ? selectedPane.item.high : undefined
                            stepped: !!selectedPane.item && (selectedPane.item.regtype === "Coils" || selectedPane.item.regtype === "Discrete Inputs")
                            onRowKeyChanged: reload()
                            Connections {
                                target: backend
                                function onMonitorSample(key, value, alarm) { if (key === selectedChart.rowKey) selectedChart.push(value) }
                                function onMonitorHistoryReset(key) { if (key === selectedChart.rowKey) selectedChart.reload() }
                            }
                        }
                        // il dettaglio della riga: tutto quello che in tabella, alla finestra stretta, non sta
                        Text {
                            objectName: "monitorSelectedDetail"
                            Layout.fillWidth: true
                            readonly property var it: selectedPane.item || ({})
                            // il nome intero (nel grafico si taglia), poi tutto quello che in tabella,
                            // alla finestra stretta, non sta
                            text: [it.name || "", qsTr("Slave %1").arg(it.slave), it.addressText, it.typeText,
                                   qsTr("grezzo %1").arg(it.rawText || "—"),
                                   it.sampleAt ? qsTr("ultimo campione %1").arg(it.sampleAt) : qsTr("nessun campione")].filter(function(t) { return t && t.length }).join("   ·   ")
                            color: root.c.textMuted; font.pixelSize: 11; font.family: theme.mono
                            wrapMode: Text.WordWrap
                        }
                    }

                    ListView {
                        id: charts
                        anchors.fill: parent
                        visible: backend.monitorChartMode === "Tutte"
                        model: backend.monitorRows
                        spacing: 6
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        cacheBuffer: 4000
                        ScrollBar.vertical: AppScrollBar {}

                        delegate: LiveChart {
                            id: chart
                            objectName: "monitorCompactChart"
                            required property int index
                            required property var model
                            width: charts.width
                            compact: true
                            maxPoints: 60
                            address: model.addressText
                            rowKey: model.key
                            title: model.title
                            unit: model.unit
                            limitsText: model.limitsText
                            valueText: model.valueText
                            rowState: model.state
                            staleAt: table.stale ? model.sampleAt : ""
                            low: model.low
                            high: model.high
                            stepped: model.regtype === "Coils" || model.regtype === "Discrete Inputs"
                            selected: index === table.currentRow

                            MouseArea {
                                anchors.fill: parent
                                onClicked: table.currentRow = chart.index
                            }
                            // 7.18.4: i campioni arrivano dal dispatcher della pagina (chartsByKey),
                            // non piu' da una Connections per grafico che guardava ogni campione
                            property string registeredKey: ""
                            onRowKeyChanged: root.registerChart(chart)
                            Component.onCompleted: root.registerChart(chart)
                            Component.onDestruction: root.unregisterChart(chart)
                        }
                    }

                    // 7.18.4: con piu' grafici di quanti ne stanno, una sfumatura in fondo dice che ce ne
                    // sono altri sotto (prima l'ultimo era tagliato a meta' sul bordo, senza segno)
                    Rectangle {
                        objectName: "monitorChartsMore"
                        anchors.left: charts.left
                        anchors.right: charts.right
                        anchors.rightMargin: 10
                        anchors.bottom: charts.bottom
                        height: 40
                        visible: charts.visible && charts.contentHeight > charts.height + 1 && !charts.atYEnd
                        gradient: Gradient {
                            GradientStop { position: 0; color: "transparent" }
                            GradientStop { position: 1; color: root.c.surface }
                        }
                    }

                    Column {
                        anchors.centerIn: parent
                        spacing: 4
                        visible: charts.count === 0
                        width: Math.min(300, parent.width - 30)
                        Text {
                            text: qsTr("Nessun grafico")
                            color: root.c.textMuted
                            font.pixelSize: 13
                            font.weight: Font.Medium
                            anchors.horizontalCenter: parent.horizontalCenter
                        }
                        Text {
                            width: parent.width
                            text: qsTr("Un grafico per riga, con le soglie tratteggiate.")
                            color: root.c.textMuted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                            horizontalAlignment: Text.AlignHCenter
                        }
                    }
                }
            }
        }
    }

    Connections {
        target: backend.monitorRows
        function onCountChanged() {
            if (table.currentRow >= backend.monitorRows.count) table.currentRow = -1
        }
    }

    AppMenu {
        id: rowMenu
        property int row: -1
        // 7.18.2 (P5): il modulo di Aggiungi riga, compilato con questa riga
        Action { text: qsTr("Modifica…"); onTriggered: root.editRow(rowMenu.row) }
        Action { text: qsTr("Rimuovi riga"); onTriggered: backend.removeMonitorRow(rowMenu.row) }
        Action { text: qsTr("Apri in Lettura registri"); onTriggered: root.openRowInReader(rowMenu.row) }
        // il valore con tutte le cifre, anche se a video e' arrotondato
        Action { text: qsTr("Copia valore"); onTriggered: backend.copyText(backend.monitorRows.get(rowMenu.row).fullText) }
        Action {
            text: qsTr("Decimali…")
            enabled: rowMenu.row >= 0 && String(backend.monitorRows.get(rowMenu.row).decimals || "") !== ""
            onTriggered: { decimalsMenu.row = rowMenu.row; decimalsMenu.popup() }
        }
    }

    // 7.18.1: i decimali di una riga gia' nell'elenco
    AppMenu {
        id: decimalsMenu
        objectName: "monitorDecimalsMenu"
        checks: true
        property int row: -1
        property string current: "auto"
        onAboutToShow: current = row >= 0 ? String(backend.monitorRows.get(row).decimals || "auto") : "auto"
        function choose(value) { backend.setMonitorDecimals(row, value) }
        Action { text: qsTr("Automatici"); checked: decimalsMenu.current === "auto"; onTriggered: decimalsMenu.choose("auto") }
        MenuSeparator {}
        Action { text: qsTr("Nessun decimale"); checked: decimalsMenu.current === "0"; onTriggered: decimalsMenu.choose("0") }
        Action { text: qsTr("1 decimale"); checked: decimalsMenu.current === "1"; onTriggered: decimalsMenu.choose("1") }
        Action { text: qsTr("%1 decimali").arg(2); checked: decimalsMenu.current === "2"; onTriggered: decimalsMenu.choose("2") }
        Action { text: qsTr("%1 decimali").arg(3); checked: decimalsMenu.current === "3"; onTriggered: decimalsMenu.choose("3") }
        Action { text: qsTr("%1 decimali").arg(4); checked: decimalsMenu.current === "4"; onTriggered: decimalsMenu.choose("4") }
        Action { text: qsTr("%1 decimali").arg(5); checked: decimalsMenu.current === "5"; onTriggered: decimalsMenu.choose("5") }
        Action { text: qsTr("%1 decimali").arg(6); checked: decimalsMenu.current === "6"; onTriggered: decimalsMenu.choose("6") }
    }

    AppMenu {
        id: listMenu
        Action { text: qsTr("Apri elenco…"); onTriggered: openListDialog.open() }
        Action { text: qsTr("Salva elenco…"); enabled: backend.monitorRows.count > 0; onTriggered: saveListDialog.open() }
        Action { text: qsTr("Esporta i campioni in CSV…"); enabled: backend.monitorRows.count > 0; onTriggered: {
            const summary = backend.prepareMonitorCsv()
            if (summary) {
                csvPreview.text = summary
                csvPreview.open()
            }
        } }
        MenuSeparator {}
        Action { text: qsTr("Rimuovi la riga selezionata"); enabled: table.currentRow >= 0
                 onTriggered: backend.removeMonitorRow(table.currentRow) }
        Action { text: qsTr("Svuota l'elenco"); enabled: backend.monitorRows.count > 0; onTriggered: backend.clearMonitorRows() }
    }

    MessageDialog {
        id: csvPreview
        title: qsTr("Esporta i campioni del Monitor")
        buttons: MessageDialog.Ok | MessageDialog.Cancel
        onAccepted: saveDialog.open()
        onRejected: backend.cancelMonitorCsv()
    }

    FileDialog {
        id: saveDialog
        onRejected: backend.cancelMonitorCsv()
        title: qsTr("Esporta i campioni del Monitor")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File CSV (*.csv)")]
        defaultSuffix: "csv"
        onAccepted: backend.exportMonitorCsv(selectedFile)
    }

    FileDialog {
        id: saveListDialog
        title: qsTr("Salva l'elenco del Monitor")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Elenco del Monitor (*.json)")]
        defaultSuffix: "json"
        onAccepted: backend.saveMonitorConfig(selectedFile)
    }

    FileDialog {
        id: openListDialog
        title: qsTr("Apri un elenco del Monitor")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Elenco del Monitor (*.json)"), qsTr("Tutti i file (*)")]
        onAccepted: backend.loadMonitorConfig(selectedFile)
    }

    FileDialog {
        id: profileDialog
        title: qsTr("Aggiungi le voci di un profilo")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Profilo di decodifica (*.json)"), qsTr("Tutti i file (*)")]
        onAccepted: { backend.addMonitorFromProfile(selectedFile); if (!backend.monitorError.length) addRow.close() }
    }
}
