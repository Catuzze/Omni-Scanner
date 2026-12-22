import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Esplora (7.0-beta4): l'oggetto scelto nell'albero. In testata valore e
// stato; nelle schede la scrittura con l'array delle 16 priorità (cliccabile),
// tutte le proprietà, e per registri, orari, calendari e file la loro vista.
Rectangle {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    readonly property var info: bacnet.objectInfo
    readonly property var detail: bacnet.objectDetail
    readonly property string key: bacnet.objectKey
    readonly property string type: info.type || (key.length ? key.split(",")[0] : "")
    readonly property int device: bacnet.device
    readonly property var states: detail.states || []
    // binari: i due pulsanti anche senza active-text e inactive-text (valgono inactive e active);
    // il binary-lighting-output ha altri valori (off, on, warn...)
    readonly property bool isBinary: type.indexOf("binary") === 0 && type !== "binary-lighting-output"
    readonly property var binaryTexts: states.length === 2 ? states : ["inactive", "active"]
    readonly property bool isMulti: type.indexOf("multi-state") === 0 && states.length > 0
    readonly property bool isTrend: type === "trend-log" || type === "trend-log-multiple"
    readonly property bool isSchedule: type === "schedule" || type === "calendar"
    readonly property bool isFile: type === "file"
    readonly property bool hasValue: info.watchable === true
    readonly property bool commandable: detail.priorities !== undefined
    readonly property int priority: Math.max(1, Math.min(16, parseInt(f.priority) || 16))
    readonly property bool masked: commandable && detail.active > 0 && detail.active < priority
    readonly property var tabs: isTrend ? ["Registro", "Proprietà"]
                               : isSchedule ? [type === "calendar" ? "Calendario" : "Orario", "Proprietà"]
                               : isFile ? ["File", "Proprietà"]
                               : hasValue ? ["Valore", "Proprietà"] : ["Proprietà"]
    property string tab: "Proprietà"
    property string opened: ""               // registro/orario gia' chiesto per questo oggetto
    property bool preferProps: false         // scelta a mano la scheda Proprietà: resta passando da un oggetto all'altro
    property var toast: null
    signal openCov()
    // nomi dello standard: per esteso nei suggerimenti, corti nelle caselle
    readonly property var priorityNames: ({ 1: qsTr("Manual Life Safety"), 2: qsTr("Automatic Life Safety"),
                                             5: qsTr("Critical Equipment Control"), 6: qsTr("Minimum On/Off"),
                                             8: qsTr("Manual Operator"), 16: qsTr("la più bassa") })
    readonly property var priorityShort: ({ 1: qsTr("Sicurezza"), 2: qsTr("Sicur. auto"), 5: qsTr("Critico"), 6: qsTr("Min on/off"),
                                             8: qsTr("Operatore"), 16: qsTr("Minima") })
    color: c.surface
    radius: 16
    border.color: c.cardBorder

    readonly property var editor: weekLoader.item || calendarLoader.item
    function beforeLeaving(action) {
        if (editor && editor.dirty)
            discard.ask(qsTr("Modifiche non scritte"), qsTr("Se cambi selezione perderai le modifiche a %1.").arg(key),
                        qsTr("Scarta modifiche"), action)
        else action()
    }
    ConfirmDialog { id: discard; objectName: "scheduleDiscard" }
    function stateText(v) {
        if (isBinary && (v === "active" || v === "inactive")) return binaryTexts[v === "active" ? 1 : 0]
        if (isMulti) { var n = parseInt(v); if (n >= 1 && n <= states.length) return states[n - 1] }
        return v
    }
    function flagList() {
        var t = info.flags || ""
        var out = []
        if (t.indexOf("in-alarm") >= 0) out.push({ text: qsTr("In allarme"), tone: "danger" })
        if (t.indexOf("fault") >= 0) out.push({ text: qsTr("Guasto"), tone: "warning" })
        if (t.indexOf("overridden") >= 0) out.push({ text: qsTr("Forzato a mano"), tone: "warning" })
        if (t.indexOf("out-of-service") >= 0) out.push({ text: qsTr("Fuori servizio"), tone: "neutral" })
        if (!out.length && hasValue && info.flags !== undefined) out.push({ text: qsTr("Normale"), tone: "success" })
        return out
    }
    function writeValue(text) {
        bacnet.write(key, "present-value", text, commandable ? String(priority) : "")
    }
    function syncTab() {
        if (!bacnet.running || !key.length) return
        var id = device + "/" + key + "/" + tab
        if (opened === id) return
        if (tab === "Registro") { opened = id; bacnet.openTrend(key) }
        else if (tab === "Orario" || tab === "Calendario") { opened = id; bacnet.openSchedule(key) }
    }
    function firstTab() { return preferProps && tabs.indexOf("Proprietà") >= 0 ? "Proprietà" : tabs[0] }
    onKeyChanged: { opened = ""; Qt.callLater(function() { root.tab = root.firstTab(); root.syncTab() }) }
    onTabChanged: syncTab()
    onTabsChanged: if (tabs.indexOf(tab) < 0) tab = firstTab()
    Component.onCompleted: tab = firstTab()
    Connections {
        target: bacnet
        function onStateChanged() { if (bacnet.running) Qt.callLater(root.syncTab); else root.opened = "" }
    }

    component SectionTitle: Text { color: root.c.text; font.pixelSize: 13; font.weight: Font.DemiBold }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        // --- testata: nome, valore, stato
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Rectangle {
                Layout.alignment: Qt.AlignTop
                width: 42; height: 42; radius: 11
                color: root.c.accentSoft
                Icon {
                    anchors.centerIn: parent
                    name: root.info.icon || ""
                    size: 21
                    color: root.c.accent
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                RowLayout {
                    spacing: 8
                    Layout.fillWidth: true
                    Text {
                        text: root.info.short || root.key
                        color: root.c.textMuted
                        font.family: theme.mono
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: root.info.name || ""
                        textFormat: Text.PlainText
                        color: root.c.text
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: (root.info.description ? root.info.description + "  ·  " : "") + root.type + qsTr("  ·  device,") + root.device
                    textFormat: Text.PlainText
                    color: root.c.textMuted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                Flow {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 6
                    Repeater {
                        model: root.flagList()
                        delegate: Pill { text: modelData.text; tone: modelData.tone }
                    }
                    Pill {
                        visible: !bacnet.propertiesLoading && (root.detail.unacked || "").length > 0
                        tone: "warning"
                        text: qsTr("Da riconoscere: %1").arg(root.detail.unacked || "")
                    }
                    AppButton {
                        objectName: "acknowledgeObject"
                        compact: true; variant: "secondary"; iconName: "\ue876"; text: qsTr("Riconosci")
                        visible: (root.detail.unacked || "").length > 0
                        enabled: bacnet.running && !bacnet.propertiesLoading
                        onClicked: bacnet.acknowledgeObject()
                        ToolTip.visible: hovered; ToolTip.delay: 500
                        ToolTip.text: qsTr("Riconosci l'allarme di questo oggetto (AcknowledgeAlarm)")
                    }
                    Pill { visible: bacnet.propertiesLoading; tone: "info"; pulse: true; text: qsTr("Lettura") }
                }
            }
            // il valore, grande
            ColumnLayout {
                Layout.alignment: Qt.AlignTop | Qt.AlignRight
                visible: (root.info.value || "").length > 0
                spacing: 0
                Text {
                    Layout.alignment: Qt.AlignRight
                    Layout.maximumWidth: root.width * 0.4
                    text: root.info.value || ""
                    color: (root.info.flags || "").indexOf("in-alarm") >= 0 ? root.c.danger : root.c.accent
                    font.family: theme.mono
                    font.pixelSize: text.length > 14 ? 17 : 24
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    Layout.alignment: Qt.AlignRight
                    visible: text.length > 0
                    text: root.info.units || ""
                    color: root.c.textMuted
                    font.pixelSize: 12
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Segmented {
                visible: root.tabs.length > 1
                options: root.tabs
                current: root.tab
                onPicked: function(v) {
                    current = Qt.binding(function() { return root.tab })
                    if (v !== root.tab) root.beforeLeaving(function() { root.tab = v; root.preferProps = v === "Proprietà" })
                }
            }
            Item { Layout.fillWidth: true }
            AppButton {
                compact: true; variant: "ghost"; iconName: ""; text: qsTr("Al monitor")
                visible: root.hasValue
                enabled: bacnet.running
                onClicked: bacnet.watch(root.key)
                ToolTip.visible: hovered; ToolTip.delay: 500
                ToolTip.text: qsTr("Segui il valore nel monitor COV, con il grafico")
            }
            AppButton {
                compact: true; variant: "ghost"; iconName: ""; text: qsTr("Rileggi")
                visible: root.tab === "Valore" || root.tab === "Proprietà" || root.tab === "File"
                enabled: bacnet.running && !bacnet.propertiesLoading
                onClicked: bacnet.reloadObject()
                ToolTip.visible: hovered; ToolTip.delay: 500
                ToolTip.text: qsTr("Rileggi tutte le proprietà dell'oggetto")
            }
            AppButton {
                id: moreButton
                compact: true; variant: "ghost"; iconName: ""
                onClicked: moreMenu.popup(moreButton, 0, moreButton.height + 4)
            }
        }

        PageStack {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: ["Valore", "Proprietà", "Registro", "Orario", "Calendario", "File"].indexOf(root.tab)

            // ------------------------------------------------------------ valore e priorità
            Flickable {
                id: valueFlick
                clip: true
                contentHeight: valueCol.implicitHeight + 8
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar {}
                ColumnLayout {
                    id: valueCol
                    width: valueFlick.width - 12
                    spacing: 12

                    SectionTitle { text: qsTr("Scrivi il valore") }
                    Rectangle {
                        objectName: "priorityWarning"
                        visible: root.masked
                        Layout.fillWidth: true
                        implicitHeight: warningText.implicitHeight + 24
                        radius: 12
                        color: root.c.warningSoft
                        Icon { x: 12; y: 12; name: "\ue88e"; size: 20; color: root.c.warning }
                        Column {
                            id: warningText
                            x: 42
                            y: 12
                            width: parent.width - 56
                            spacing: 4
                            Text {
                                text: qsTr("La priorità %1 mantiene il controllo").arg(root.detail.active)
                                color: root.c.warning
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: parent.width
                                wrapMode: Text.WordWrap
                                textFormat: Text.PlainText
                                text: root.masked ? qsTr("Resta attivo %1. Il comando alla priorità %2 potrà avere effetto quando le priorità superiori saranno libere.")
                                      .arg(root.stateText(root.detail.priorities[root.detail.active - 1]) + " " + (root.info.units || "")).arg(root.priority) : ""
                                color: root.c.text
                                font.pixelSize: 13
                            }
                        }
                    }
                    Text {
                        visible: !root.masked
                        Layout.fillWidth: true
                        text: !bacnet.running ? qsTr("Avvia BACnet per scrivere.")
                              : root.type.indexOf("-input") > 0 && root.detail.outOfService === false
                                ? qsTr("Negli ingressi il valore viene dal campo (sensore, contatto): si scrive a mano solo con Fuori servizio acceso, qui sotto.")
                              : root.commandable ? qsTr("Il valore va alla priorità ") + root.priority + (root.priorityNames[root.priority] ? " (" + root.priorityNames[root.priority] + ")" : "")
                                                   + qsTr(": comanda la priorità occupata più forte, quella col numero più basso. Clic su una casella qui sotto per cambiarla.")
                              : qsTr("L'oggetto non ha l'array delle priorità: il valore si scrive direttamente.")
                        color: root.c.textMuted
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }

                    // binario: i due stati, con i loro testi
                    Flow {
                        Layout.fillWidth: true
                        visible: root.isBinary
                        spacing: 8
                        Repeater {
                            model: root.isBinary ? [{ value: "inactive", label: root.binaryTexts[0] }, { value: "active", label: root.binaryTexts[1] }] : []
                            delegate: AppButton {
                                required property var modelData
                                variant: root.info.raw === modelData.value ? "primary" : "secondary"
                                iconName: modelData.value === "active" ? "" : ""
                                text: modelData.label + (modelData.label !== modelData.value ? "  (" + modelData.value + ")" : "")
                                enabled: bacnet.running
                                onClicked: root.writeValue(modelData.value)
                            }
                        }
                    }
                    // multistato: gli stati per nome
                    RowLayout {
                        visible: root.isMulti
                        spacing: 8
                        AppCombo {
                            id: stateCombo
                            property string syncedKey: ""   // lo stato attuale si mette una volta per oggetto: l'aggiornamento automatico non cambia la scelta
                            fieldWidth: 260
                            model: root.states.map(function(s, i) { return (i + 1) + "  ·  " + s })
                            Connections {
                                target: bacnet
                                function onPropertiesChanged() {
                                    var n = parseInt(root.info.raw)
                                    if (root.isMulti && stateCombo.syncedKey !== root.key && n >= 1 && n <= root.states.length) {
                                        stateCombo.currentIndex = n - 1
                                        stateCombo.syncedKey = root.key
                                    }
                                }
                            }
                        }
                        AppButton {
                            variant: "primary"; iconName: ""; text: qsTr("Scrivi")
                            enabled: bacnet.running && stateCombo.currentIndex >= 0
                            onClicked: root.writeValue(String(stateCombo.currentIndex + 1))
                        }
                    }
                    // numeri e testi
                    RowLayout {
                        visible: !root.isBinary && !root.isMulti
                        spacing: 8
                        AppField {
                            id: valueInput
                            objectName: "presentValueInput"
                            fieldWidth: 180
                            mono: true
                            suffix: root.info.units || ""
                            placeholder: root.info.raw || ""
                            onAccepted: if (text.length) root.writeValue(text)
                        }
                        AppButton {
                            variant: "primary"; iconName: ""; text: qsTr("Scrivi")
                            enabled: bacnet.running && valueInput.text.length > 0
                            onClicked: root.writeValue(valueInput.text)
                        }
                    }
                    RowLayout {
                        spacing: 8
                        visible: root.commandable
                        AppButton {
                            compact: true; variant: "ghost"; iconName: ""
                            text: qsTr("Rilascia la priorità ") + root.priority
                            enabled: bacnet.running && (root.detail.priorities || [])[root.priority - 1] !== ""
                            onClicked: bacnet.release(root.key, String(root.priority))
                            ToolTip.visible: hovered; ToolTip.delay: 500
                            ToolTip.text: qsTr("Scrive null: comanda la priorità occupata successiva, o il relinquish-default")
                        }
                    }

                    // fuori servizio: il valore non segue piu' il campo e si puo' forzare
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border; visible: root.detail.outOfService !== undefined }
                    RowLayout {
                        Layout.fillWidth: true
                        visible: root.detail.outOfService !== undefined
                        spacing: 12
                        AppSwitch {
                            text: qsTr("Fuori servizio")
                            checked: root.detail.outOfService === true
                            enabled: bacnet.running
                            onToggled: bacnet.write(root.key, "out-of-service", checked ? "true" : "false", "")
                        }
                        HintText {
                            text: qsTr("Con out-of-service il valore non segue più il campo (sensore, uscita) e si può scrivere a mano: per prove e forzature. Ricordati di rimetterlo.")
                        }
                    }

                    // l'array delle priorità
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border; visible: root.commandable }
                    RowLayout {
                        visible: root.commandable
                        Layout.fillWidth: true
                        SectionTitle { text: qsTr("Array delle priorità") }
                        Item { Layout.fillWidth: true }
                        Text {
                            text: root.detail.active > 0
                                  ? qsTr("Comanda la priorità ") + root.detail.active + ": " + root.stateText(root.detail.priorities[root.detail.active - 1]) + (root.info.units ? " " + root.info.units : "")
                                  : qsTr("Tutte libere: vale il relinquish-default")
                            color: root.detail.active > 0 ? root.c.accent : root.c.textMuted
                            font.pixelSize: 12
                            font.weight: Font.Medium
                        }
                    }
                    // la griglia sta in un contenitore: le caselle prendono la larghezza
                    // dal contenitore, non dalla griglia (che la prenderebbe da loro:
                    // un giro di impaginazione senza fine, l'app si bloccava)
                    Item {
                        visible: root.commandable
                        Layout.fillWidth: true
                        implicitHeight: grid.height
                    Grid {
                        id: grid
                        objectName: "priorityGrid"
                        width: parent.width
                        columns: parent.width >= 640 ? 8 : 4
                        spacing: 6
                        Repeater {
                            model: root.commandable ? 16 : 0
                            delegate: Rectangle {
                                id: cell
                                required property int index
                                readonly property int level: index + 1
                                readonly property string v: (root.detail.priorities || [])[index] || ""
                                readonly property bool active: root.detail.active === level
                                readonly property bool chosen: root.priority === level
                                width: Math.floor((grid.width - (grid.columns - 1) * grid.spacing) / grid.columns)
                                height: 50
                                radius: 9
                                color: active ? root.c.accentSoft : cellArea.containsMouse ? root.c.hover
                                     : v.length ? root.c.surface2 : "transparent"
                                border.width: chosen ? 2 : 1
                                border.color: chosen ? root.c.info : active ? root.c.accent : root.c.border
                                // 7.18.4: la priorita' si sceglie anche da tastiera, e il lettore di schermo
                                // dice a parole se e' quella attiva o quella scelta (prima solo colore e bordo)
                                activeFocusOnTab: true
                                Accessible.role: Accessible.RadioButton
                                Accessible.name: qsTr("Priorità ") + cell.level + (root.priorityNames[cell.level] ? " (" + root.priorityNames[cell.level] + ")" : "")
                                                 + ": " + (cell.v.length ? root.stateText(cell.v) : qsTr("libera"))
                                                 + (cell.active ? qsTr(", attiva") : "")
                                Accessible.checkable: true
                                Accessible.checked: cell.chosen
                                Accessible.onPressAction: bacnet.setField("priority", String(cell.level))
                                Keys.onSpacePressed: bacnet.setField("priority", String(cell.level))
                                Keys.onReturnPressed: bacnet.setField("priority", String(cell.level))
                                FocusRing {}
                                Column {
                                    anchors.fill: parent
                                    anchors.margins: 7
                                    spacing: 2
                                    Text {
                                        width: parent.width
                                        text: cell.active ? qsTr("%1 · Attiva").arg(cell.level) : cell.chosen ? qsTr("%1 · Scelta").arg(cell.level)
                                              : cell.level + (root.priorityShort[cell.level] ? "  " + root.priorityShort[cell.level] : "")
                                        color: cell.active ? root.c.accent : cell.chosen ? root.c.info : root.c.textMuted
                                        font.pixelSize: 10
                                        font.weight: Font.Medium
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        width: parent.width
                                        text: cell.v.length ? root.stateText(cell.v) : qsTr("libera")
                                        color: cell.v.length ? root.c.text : root.c.textFaint
                                        font.family: cell.v.length ? theme.mono : theme.sans
                                        font.pixelSize: 13
                                        font.weight: cell.v.length ? Font.DemiBold : Font.Normal
                                        elide: Text.ElideRight
                                    }
                                }
                                MouseArea {
                                    id: cellArea
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: bacnet.setField("priority", String(cell.level))
                                    ToolTip.visible: containsMouse || cell.activeFocus
                                    ToolTip.delay: 500
                                    ToolTip.text: qsTr("Priorità ") + cell.level + (root.priorityNames[cell.level] ? " (" + root.priorityNames[cell.level] + ")" : "")
                                                  + (cell.v.length ? ": " + cell.v : qsTr(": libera")) + qsTr(". Clic: scrivi e rilascia qui")
                                }
                            }
                        }
                    }
                    }
                    RowLayout {
                        visible: root.commandable && root.detail.relinquish !== undefined
                        spacing: 6
                        Text { text: qsTr("Relinquish-default (quando tutte sono libere):"); color: root.c.textMuted; font.pixelSize: 12 }
                        Text {
                            text: root.stateText(root.detail.relinquish || "") + (root.info.units ? " " + root.info.units : "")
                            color: root.detail.active === 0 ? root.c.accent : root.c.text
                            font.family: theme.mono
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                        }
                    }
                }
            }

            // ------------------------------------------------------------ proprietà
            ColumnLayout {
                spacing: 8
                DataTable {
                settingsKey: "BacnetObject/0"
                    id: propTable
                    objectName: "objectProperties"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.properties
                    rowHeight: 30
                    emptyIcon: ""
                    emptyTitle: bacnet.propertiesLoading ? qsTr("Lettura in corso") : qsTr("Nessuna proprietà")
                    emptyText: bacnet.running ? "" : qsTr("Avvia BACnet per leggere le proprietà.")
                    // proprietarie del costruttore in azzurro, rifiutate dal dispositivo in rosso
                    readonly property var nameColor: function(v, row) { return row.kind === "proprietary" ? root.c.accent : root.c.textMuted }
                    readonly property var valueColor: function(v, row) { return row.kind === "error" ? root.c.danger : root.c.text }
                    columns: [
                        { title: qsTr("PROPRIETÀ"), role: "name", width: Math.min(250, Math.max(170, propTable.width * 0.32)), mono: true, color: nameColor },
                        { title: qsTr("VALORE"), role: "value", flex: 1, min: 140, mono: true, color: valueColor }
                    ]
                    function prepare(row) {
                        var p = bacnet.properties.get(row)
                        if (!p.prop) return
                        propCombo.select(p.prop)
                        propValue.text = p.kind === "error" ? "" : p.value
                        propValue.field.forceActiveFocus()
                        propValue.field.selectAll()
                    }
                    onActivated: function(row) { prepare(row) }
                    onContextRequested: function(row, x, y) { propMenu.row = row; propMenu.popup() }
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Doppio clic: prepara la proprietà per scriverla. Clic destro: copia o vedi il valore intero. ")
                          + qsTr("In azzurro le proprietà del costruttore, in rosso quelle che il dispositivo non ha dato.")
                    color: root.c.textFaint
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }
                Flow {
                    id: writeForm
                    Layout.fillWidth: true
                    spacing: 10
                    enabled: bacnet.running && root.key.length > 0
                    opacity: enabled ? 1 : 0.5
                    AppCombo {
                        id: propCombo
                        label: qsTr("Proprietà", "campo")
                        fieldWidth: 190
                        mono: true
                        editable: true
                        model: ["present-value", "out-of-service", "object-name", "description", "relinquish-default",
                                "cov-increment", "high-limit", "low-limit", "deadband", "state-text", "active-text",
                                "inactive-text", "event-enable", "notification-class", "limit-enable", "units"]
                    }
                    AppField {
                        id: propValue
                        label: qsTr("Valore")
                        fieldWidth: 150
                        mono: true
                        onAccepted: bacnet.writeIndexed(root.key, propCombo.editText, text, propPriority.currentText === "—" ? "" : propPriority.currentText, propIndex.text)
                    }
                    AppField {
                        id: propIndex
                        label: qsTr("Indice")
                        fieldWidth: 60
                        mono: true
                        placeholder: "—"
                        ToolTip.visible: field.hovered
                        ToolTip.delay: 500
                        ToolTip.text: qsTr("Un elemento di un array (per esempio state-text 2). Vuoto: la proprietà intera")
                    }
                    AppCombo {
                        id: propPriority
                        label: qsTr("Priorità")
                        fieldWidth: 72
                        mono: true
                        model: ["—"].concat(bacnet.priorities)
                        value: propCombo.editText === "present-value" && root.commandable ? String(root.priority) : "—"
                    }
                    Item {
                        width: writeButtons.width; height: 50
                        Row {
                            id: writeButtons
                            anchors.bottom: parent.bottom
                            spacing: 6
                            AppButton {
                                compact: true; variant: "primary"; iconName: ""; text: qsTr("Scrivi")
                                onClicked: bacnet.writeIndexed(root.key, propCombo.editText, propValue.text,
                                                               propPriority.currentText === "—" ? "" : propPriority.currentText, propIndex.text)
                            }
                            AppButton {
                                compact: true; variant: "ghost"; iconName: ""; text: qsTr("Rilascia")
                                enabled: propPriority.currentText !== "—"
                                onClicked: bacnet.release(root.key, propPriority.currentText)
                                ToolTip.visible: hovered; ToolTip.delay: 500
                                ToolTip.text: qsTr("Scrive null alla priorità scelta: comanda la priorità successiva o il relinquish-default")
                            }
                        }
                    }
                }
            }

            // ------------------------------------------------------------ registro (trend log)
            Loader {
                active: root.tab === "Registro"
                sourceComponent: ScrollPage {
                    minContentHeight: 520
                    BacnetTrendPage { anchors.fill: parent; embedded: true; toast: root.toast }
                }
            }
            // ------------------------------------------------------------ orario e calendario
            Loader {
                id: weekLoader
                active: root.tab === "Orario"
                sourceComponent: scheduleComponent
            }
            Loader {
                id: calendarLoader
                active: root.tab === "Calendario"
                sourceComponent: scheduleComponent
            }
            // ------------------------------------------------------------ file
            ColumnLayout {
                spacing: 12
                SectionTitle { text: qsTr("Contenuto del file") }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("AtomicReadFile e AtomicWriteFile: configurazioni, registri, programmi del dispositivo. Dimensione: ")
                          + (root.info.value || "sconosciuta") + "."
                    color: root.c.textMuted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                RowLayout {
                    spacing: 8
                    AppButton {
                        variant: "primary"; iconName: ""; text: qsTr("Scarica…")
                        enabled: bacnet.running && bacnet.toolBusy.indexOf("file") < 0
                        onClicked: saveDialog.open()
                    }
                    AppButton {
                        variant: "secondary"; iconName: ""; text: qsTr("Carica…")
                        enabled: bacnet.running && bacnet.toolBusy.indexOf("file") < 0
                        onClicked: openDialog.open()
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: bacnet.toolText["file"] || ""
                    color: (bacnet.toolText["file"] || "").indexOf(qsTr("Non riuscito")) === 0 ? root.c.danger : root.c.textMuted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                Item { Layout.fillHeight: true }
            }
        }
    }

    Component {
        id: scheduleComponent
        ScrollPage {
            minContentHeight: width >= 820 ? 860 : 1500
            readonly property bool dirty: schedule.dirty
            BacnetSchedulePage { id: schedule; anchors.fill: parent; embedded: true; toast: root.toast }
        }
    }

    AppMenu {
        id: moreMenu
        Action { text: qsTr("Copia il valore"); onTriggered: backend.copyText((root.info.value || "") + (root.info.units ? " " + root.info.units : "")) }
        Action { text: qsTr("Copia l'oggetto (tipo,istanza)"); onTriggered: backend.copyText(root.key) }
        Action {
            text: qsTr("Copia tutte le proprietà")
            onTriggered: {
                var lines = []
                for (var i = 0; i < bacnet.properties.count; i++) {
                    var p = bacnet.properties.get(i)
                    lines.push(p.name + "\t" + String(p.full).split("\n").join("; "))   // una riga per proprietà, anche gli elenchi interi
                }
                backend.copyText(lines.join("\n"))
                if (root.toast) root.toast.show(qsTr("Proprietà copiate"), "success")
            }
        }
        Action {
            text: qsTr("Elimina l'oggetto…")
            enabled: bacnet.running && root.type !== "device" && root.key.length > 0
            onTriggered: {
                var k = root.key, label = (root.info.short || k) + (root.info.name ? " \"" + root.info.name + "\"" : "")
                confirm.ask(qsTr("Eliminare ") + label + "?",
                            qsTr("L'oggetto viene cancellato dal dispositivo (DeleteObject). Di solito si possono eliminare solo gli oggetti creati dall'esterno."),
                            qsTr("Elimina"), function() { bacnet.deleteObject(k) })
            }
        }
    }

    ConfirmDialog { id: confirm }
    ValueDialog { id: valueDialog; toast: root.toast }

    AppMenu {
        id: propMenu
        property int row: -1
        readonly property var p: row >= 0 && row < bacnet.properties.count ? bacnet.properties.get(row) : ({})
        Action {
            text: qsTr("Copia il valore")
            onTriggered: { backend.copyText(propMenu.p.full); if (root.toast) root.toast.show(qsTr("Valore copiato"), "success") }
        }
        Action {
            text: qsTr("Vedi il valore intero…")
            onTriggered: valueDialog.show(propMenu.p.name, (root.info.short || root.key) + (root.info.name ? "  ·  " + root.info.name : ""), propMenu.p.full)
        }
        Action { text: qsTr("Prepara la scrittura"); enabled: !!propMenu.p.prop; onTriggered: propTable.prepare(propMenu.row) }
        Action { text: qsTr("Copia il nome della proprietà"); onTriggered: backend.copyText(propMenu.p.prop) }
    }

    FileDialog {
        id: saveDialog
        title: qsTr("Salva il file del dispositivo")
        fileMode: FileDialog.SaveFile
        onAccepted: bacnet.downloadFile(root.key, selectedFile)
    }
    FileDialog {
        id: openDialog
        title: qsTr("Scegli il file da caricare nel dispositivo")
        fileMode: FileDialog.OpenFile
        onAccepted: {
            var k = root.key
            var file = selectedFile
            confirm.ask(qsTr("Sostituire ") + (root.info.short || k) + (root.info.name ? " \"" + root.info.name + "\"" : "") + "?",
                        qsTr("Il contenuto del file nel dispositivo viene sostituito con quello scelto. Se è una configurazione, il dispositivo potrebbe usarla subito."),
                        qsTr("Carica"), function() { bacnet.uploadFile(k, file) })
        }
    }
}
