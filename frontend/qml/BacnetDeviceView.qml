import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Esplora (7.0-beta4): il dispositivo scelto nell'albero (o un suo gruppo).
// Schede: gli oggetti con i valori, le proprietà del dispositivo, i comandi
// (ora, riavvio, comunicazione) e le viste strutturate, se ne ha.
Rectangle {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    readonly property var info: bacnet.deviceInfo
    readonly property var sel: bacnet.selection
    readonly property bool groupMode: sel.kind === "group"
    readonly property var tabs: groupMode ? ["Oggetti"]
                                          : info.views ? ["Oggetti", "Dispositivo", "Comandi", "Viste"]
                                                       : ["Oggetti", "Dispositivo", "Comandi"]
    property string tab: "Oggetti"
    property var toast: null
    signal exportEde()
    signal gfxRequested(int instance)      // 7.22: EC-gfxProgram su un controller Distech
    signal accessRequested()
    readonly property var refreshLabels: ["a mano", "ogni 5 s", "ogni 10 s", "ogni 30 s"]
    readonly property var refreshValues: ["0", "5", "10", "30"]
    readonly property string target: "device," + info.instance
    readonly property bool narrow: width < 660
    color: c.surface
    radius: 16
    border.color: c.cardBorder

    function objectAt(row) { return row >= 0 && row < bacnet.objects.count ? bacnet.objects.get(row) : ({}) }
    function isBusy(name) { return bacnet.toolBusy.indexOf(name) >= 0 }
    function tone(t) { return (t || "").indexOf(qsTr("Non riuscito")) === 0 ? c.danger : c.textMuted }
    function openDeviceProperties() {
        if (tab === "Dispositivo" && bacnet.running && info.instance !== undefined && bacnet.objectKey !== "device," + info.instance)
            bacnet.openObject("device," + info.instance)
    }
    onTabChanged: openDeviceProperties()
    onGroupModeChanged: if (groupMode) tab = "Oggetti"
    Connections {
        target: bacnet
        function onSelectionChanged() {
            if (root.tabs.indexOf(root.tab) < 0) root.tab = "Oggetti"
            Qt.callLater(root.openDeviceProperties)
        }
    }

    component Chip: Rectangle {
        property string text
        property string label
        visible: text.length > 0
        height: 24
        width: chipRow.implicitWidth + 18
        radius: 12
        color: root.c.surface2
        border.color: root.c.border
        Row {
            id: chipRow
            anchors.centerIn: parent
            spacing: 5
            Text { visible: parent.parent.label.length > 0; text: parent.parent.label; color: root.c.textFaint; font.pixelSize: 11 }
            Text { text: parent.parent.text; color: root.c.textMuted; font.pixelSize: 11; font.weight: Font.Medium }
        }
    }
    component ToolResult: Text {
        property string name
        Layout.fillWidth: true
        visible: text.length > 0
        text: bacnet.toolText[name] || ""
        color: root.tone(text)
        font.pixelSize: 12
        wrapMode: Text.WordWrap
    }
    component SectionTitle: Text { color: root.c.text; font.pixelSize: 13; font.weight: Font.DemiBold }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        // --- testata
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Rectangle {
                width: 42; height: 42; radius: 11
                color: root.c.accentSoft
                Icon {
                    anchors.centerIn: parent
                    name: root.groupMode && root.sel.groupIcon ? root.sel.groupIcon : ""
                    size: 22
                    color: root.c.accent
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Text {
                        // per eccesso: il layout arrotonda la larghezza e per mezzo pixel il nome si tronca
                        Layout.maximumWidth: Math.ceil(implicitWidth) + 1
                        Layout.fillWidth: true
                        text: root.groupMode ? qsTr(root.sel.groupLabel) : (root.info.name || root.target)
                        textFormat: Text.PlainText
                        color: root.c.text
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    // 7.13.3: il nome del dispositivo (object-name del Device) si cambia da qui
                    AppButton {
                        objectName: "renameDeviceButton"
                        visible: !root.groupMode
                        enabled: bacnet.running && root.info.instance !== undefined
                        compact: true; variant: "ghost"; iconName: "\ue3c9"      // edit
                        onClicked: renameDialog.openFor()
                        ToolTip.visible: hovered; ToolTip.delay: 500
                        ToolTip.text: qsTr("Rinomina il dispositivo (scrive object-name, se il dispositivo lo permette)")
                    }
                    Item { Layout.fillWidth: true }
                }
                Text {
                    Layout.fillWidth: true
                    text: root.groupMode ? (root.info.name || root.target) + "  ·  " + root.target
                                         : root.target + "  ·  " + (root.info.address || "")
                    textFormat: Text.PlainText
                    color: root.c.textMuted
                    font.pixelSize: 12
                    font.family: root.groupMode ? theme.sans : theme.mono
                    elide: Text.ElideRight
                }
            }
            Pill {
                visible: bacnet.objectsLoading
                tone: "success"
                pulse: true
                text: qsTr("Lettura")
            }
            Pill {
                visible: !bacnet.objectsLoading && root.info.alarms > 0 && !root.narrow
                tone: "danger"
                text: root.info.alarms + qsTr(" in allarme")
            }
            AppButton {
                compact: true
                variant: "secondary"
                iconName: ""
                text: root.narrow ? "" : qsTr("Aggiorna")
                enabled: bacnet.running && bacnet.objectsTotal > 0 && !bacnet.objectsLoading
                onClicked: bacnet.refreshValues()
                ToolTip.visible: hovered
                ToolTip.delay: 500
                ToolTip.text: qsTr("Rileggi adesso i valori e lo stato di tutti gli oggetti")
            }
            AppCombo {
                id: autoCombo
                objectName: "autoRefresh"
                fieldWidth: 116
                model: root.refreshLabels
                value: root.refreshLabels[Math.max(0, root.refreshValues.indexOf(root.f.autoRefresh))]
                onActivated: bacnet.setField("autoRefresh", root.refreshValues[currentIndex])
                ToolTip.visible: combo.hovered
                ToolTip.delay: 500
                ToolTip.text: qsTr("Aggiornamento automatico dei valori del dispositivo aperto (ReadPropertyMultiple)")
            }
        }

        // dati del dispositivo
        Flow {
            Layout.fillWidth: true
            visible: !root.groupMode
            spacing: 6
            Chip { label: ""; text: root.info.vendor || "" }
            Chip { label: qsTr("modello"); text: root.info.modelName || "" }
            Chip { label: qsTr("firmware"); text: root.info.firmware || "" }
            Chip { label: qsTr("APDU"); text: root.info.apdu || "" }
            Chip { label: qsTr("luogo"); text: root.info.location || "" }
            Chip { label: qsTr("stato"); text: root.info.state && root.info.state !== "ok" ? root.info.state : "" }
            // 7.22: controller Distech su BACnet/IP: EC-gfxProgram gia' collegato (i due pulsanti vanno a capo insieme)
            Row {
                visible: root.info.distech === true && backend.platform.distechOpen
                spacing: 2
                AppButton {
                    objectName: "openGfxButton"
                    enabled: (root.info.gfxHost || "").length > 0 && bacnet.gfxInstalled
                    compact: true
                    variant: "secondary"
                    iconName: ""      // open_in_new
                    text: qsTr("EC-gfxProgram")
                    accessibleName: qsTr("Apri in EC-gfxProgram")
                    onClicked: root.gfxRequested(root.info.instance)
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                    ToolTip.text: !bacnet.gfxInstalled ? qsTr("EC-gfxProgram non è installato su questo PC")
                                : !(root.info.gfxHost || "").length ? qsTr("Si apre solo per un controller su BACnet/IP, non dietro un router")
                                : qsTr("Apri EC-gfxProgram collegato a ") + root.info.gfxHost
                }
                AppButton {
                    objectName: "distechAccessButton"
                    compact: true
                    variant: "ghost"
                    iconName: ""      // vpn_key
                    accessibleName: qsTr("Accesso ai controller Distech")
                    onClicked: root.accessRequested()
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                    ToolTip.text: bacnet.distechAccess.set ? qsTr("Accesso Distech: utente ") + bacnet.distechAccess.username
                                                           : qsTr("Accesso ai controller Distech: utente e password")
                }
            }
        }

        Segmented {
            visible: root.tabs.length > 1
            options: root.tabs
            current: root.tab
            onPicked: function(v) { root.tab = v }
        }

        PageStack {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: Math.max(0, ["Oggetti", "Dispositivo", "Comandi", "Viste"].indexOf(root.tab))

            // ------------------------------------------------------------ oggetti
            ColumnLayout {
                spacing: 8
                RowLayout {
                    id: toolbar
                    readonly property bool wide: width > 700
                    Layout.fillWidth: true
                    spacing: 6
                    SearchField {
                        expandedWidth: toolbar.wide ? 200 : 150
                        placeholder: qsTr("Filtra per nome o tipo")
                        value: root.f.filter
                        onEdited: bacnet.setField("filter", text)
                    }
                    Text {
                        Layout.fillWidth: true
                        text: bacnet.objectsPhase
                        color: bacnet.objectsPhase.indexOf(qsTr("non letti")) >= 0 || bacnet.objectsPhase.indexOf(qsTr("non riletti")) >= 0
                               ? root.c.danger : root.c.textFaint
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: toolbar.wide ? qsTr("Al monitor") : ""
                        enabled: bacnet.running && table.currentRow >= 0 && root.objectAt(table.currentRow).watchable === true
                        onClicked: bacnet.watch(root.objectAt(table.currentRow).key)
                        ToolTip.visible: hovered; ToolTip.delay: 500
                        ToolTip.text: qsTr("Aggiungi l'oggetto scelto al monitor COV")
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: toolbar.wide ? qsTr("Nuovo…") : ""
                        visible: !root.groupMode
                        enabled: bacnet.running && root.info.loaded === true
                        onClicked: newDialog.open()
                        ToolTip.visible: hovered; ToolTip.delay: 500
                        ToolTip.text: qsTr("Crea un oggetto nel dispositivo (CreateObject), se lo permette")
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: toolbar.wide ? qsTr("Scrivi più…") : ""
                        enabled: bacnet.running && bacnet.objects.count > 0
                        onClicked: multiDialog.openFor()
                        ToolTip.visible: hovered; ToolTip.delay: 500
                        ToolTip.text: qsTr("Lo stesso valore su più oggetti in una richiesta (WritePropertyMultiple)")
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""; text: qsTr("EDE")
                        enabled: root.info.loaded === true
                        onClicked: root.exportEde()
                        ToolTip.visible: hovered; ToolTip.delay: 500
                        ToolTip.text: qsTr("Esporta i punti dei dispositivi letti nel formato EDE (per supervisori e integratori)")
                    }
                }
                DataTable {
                settingsKey: "BacnetDevice/0"
                    id: table
                    objectName: "deviceObjects"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.objects
                    emptyIcon: ""
                    emptyTitle: bacnet.objectsLoading ? qsTr("Lettura in corso") : qsTr("Nessun oggetto")
                    emptyText: bacnet.objectsLoading ? bacnet.objectsPhase
                               : root.f.filter.length ? qsTr("Nessun oggetto corrisponde al filtro.")
                               : root.info.error ? qsTr("Oggetti non letti: ") + root.info.error
                               : !bacnet.running ? qsTr("Avvia BACnet per leggere gli oggetti.") : ""
                    readonly property var muted: function(v) { return root.c.textMuted }
                    readonly property var valueColor: function(v, row) { return row.alarm ? root.c.danger : root.c.accent }
                    readonly property var flagColor: function(v) { return root.c.danger }
                    columns: width >= 760 ? [
                        { title: qsTr("OGGETTO"), role: "short", width: 90, mono: true, strong: true },
                        { title: qsTr("NOME"), role: "name", flex: 1.3, min: 150 },
                        { title: qsTr("VALORE"), role: "value", flex: 1, min: 110, mono: true, strong: true, color: valueColor },
                        { title: qsTr("UNITÀ"), role: "units", width: 64, color: muted },
                        { title: qsTr("STATO"), role: "flags", width: 110, color: flagColor },
                        { title: qsTr("DESCRIZIONE"), role: "description", flex: 1, min: 100, color: muted }
                    ] : [
                        { title: qsTr("OGGETTO"), role: "short", width: 80, mono: true, strong: true },
                        { title: qsTr("NOME"), role: "name", flex: 1.3, min: 120 },
                        { title: qsTr("VALORE"), role: "value", flex: 1, min: 90, mono: true, strong: true, color: valueColor },
                        { title: qsTr("UNITÀ"), role: "units", width: 56, color: muted }
                    ]
                    onActivated: function(row) { var o = root.objectAt(row); if (o.key) bacnet.revealObject(root.info.instance, o.key) }
                    onContextRequested: function(row, x, y) { objectMenu.row = row; objectMenu.popup() }
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Doppio clic: apre l'oggetto nell'albero. Clic destro: altre azioni.")
                    color: root.c.textFaint
                    font.pixelSize: 11
                }
            }

            // ------------------------------------------------------------ proprietà del dispositivo
            ColumnLayout {
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: bacnet.propertiesLoading ? qsTr("Lettura delle proprietà del dispositivo…")
                              : qsTr("Tutte le proprietà dell'oggetto ") + root.target + qsTr(". Doppio clic: il valore intero (per esempio tutto l'elenco degli oggetti).")
                        color: root.c.textMuted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""; text: qsTr("Rileggi")
                        enabled: bacnet.running && !bacnet.propertiesLoading
                        onClicked: bacnet.openObject(root.target)
                    }
                }
                DataTable {
                settingsKey: "BacnetDevice/1"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.objectKey === root.target ? bacnet.properties : null
                    rowHeight: 30
                    emptyIcon: ""
                    emptyTitle: bacnet.propertiesLoading ? qsTr("Lettura in corso") : qsTr("Nessuna proprietà")
                    emptyText: bacnet.running ? "" : qsTr("Avvia BACnet per leggere le proprietà.")
                    readonly property var nameColor: function(v, row) { return row.kind === "proprietary" ? root.c.accent : root.c.textMuted }
                    readonly property var valueColor: function(v, row) { return row.kind === "error" ? root.c.danger : root.c.text }
                    columns: [
                        { title: qsTr("PROPRIETÀ"), role: "name", width: 250, mono: true, color: nameColor },
                        { title: qsTr("VALORE"), role: "value", flex: 1, min: 160, mono: true, color: valueColor }
                    ]
                    onActivated: function(row) {
                        var p = bacnet.properties.get(row)
                        valueDialog.show(p.name, root.target + (root.info.name ? "  ·  " + root.info.name : ""), p.full)
                    }
                    onContextRequested: function(row, x, y) { devicePropMenu.row = row; devicePropMenu.popup() }
                }
                // 7.13.3: scrivere una proprietà del dispositivo (il nome passa da Rinomina)
                Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }
                Flow {
                    id: deviceWriteForm
                    Layout.fillWidth: true
                    spacing: 10
                    enabled: bacnet.running && root.info.instance !== undefined
                    opacity: enabled ? 1 : 0.5
                    function write() {
                        var prop = devProp.editText.trim()
                        if (prop === "object-name") { renameDialog.openFor(devValue.text); return }
                        if (prop === "object-identifier") {          // con i controlli, in Comandi
                            devIdField.text = (devValue.text.match(/\d+/) || [""])[0]
                            root.tab = "Comandi"
                            return
                        }
                        bacnet.writeIndexed(root.target, prop, devValue.text, "", "")
                    }
                    AppCombo {
                        id: devProp
                        objectName: "devicePropCombo"
                        label: qsTr("Proprietà", "campo")
                        fieldWidth: 200
                        mono: true
                        editable: true
                        model: ["object-name", "location", "description", "apdu-timeout", "number-of-apdu-retries",
                                "utc-offset", "daylight-savings-status", "backup-failure-timeout"]
                    }
                    AppField {
                        id: devValue
                        objectName: "devicePropValue"
                        label: qsTr("Valore")
                        fieldWidth: 220
                        mono: true
                        onAccepted: deviceWriteForm.write()
                    }
                    Item {
                        width: devWrite.width; height: 50
                        AppButton {
                            id: devWrite
                            anchors.bottom: parent.bottom
                            compact: true; variant: "primary"; iconName: "\ue3c9"; text: qsTr("Scrivi")
                            onClicked: deviceWriteForm.write()
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Clic destro su una proprietà: preparala per scriverla. Non tutti i dispositivi permettono di cambiarle dall'esterno.")
                    color: root.c.textFaint
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
            }

            // ------------------------------------------------------------ comandi
            Flickable {
                id: commands
                clip: true
                contentHeight: commandCol.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar {}
                ColumnLayout {
                    id: commandCol
                    width: commands.width - 12
                    spacing: 12

                    SectionTitle { text: qsTr("Ora del dispositivo") }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        AppButton {
                            compact: true; variant: "secondary"; iconName: ""; text: qsTr("Leggi l'ora")
                            working: root.isBusy("time")
                            enabled: bacnet.running && !root.isBusy("time")
                            onClicked: bacnet.readDeviceTime(String(root.info.instance))
                        }
                        AppButton {
                            compact: true; variant: "secondary"; iconName: ""; text: qsTr("Sincronizza con il PC")
                            enabled: bacnet.running && !root.isBusy("time")
                            onClicked: bacnet.timeSync(String(root.info.instance), utcSeg.current === "UTC", false)
                        }
                        Segmented {
                            id: utcSeg
                            options: ["Ora locale", "UTC"]
                            current: "Ora locale"
                            ToolTip.visible: utcHover.hovered
                            ToolTip.delay: 500
                            ToolTip.text: qsTr("UTC: l'ora universale, per i dispositivi che la chiedono così")
                            HoverHandler { id: utcHover }
                        }
                    }
                    ToolResult { name: "time" }

                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }
                    SectionTitle { text: qsTr("Riavvio (ReinitializeDevice)") }
                    RowLayout {
                        spacing: 10
                        AppCombo {
                            id: reinitState
                            label: qsTr("Tipo")
                            fieldWidth: 170
                            mono: true
                            model: ["warmstart", "coldstart", "start-backup", "end-backup", "start-restore", "end-restore",
                                    "abort-restore", "activate-changes"]
                        }
                        AppField { id: reinitPassword; label: qsTr("Password"); fieldWidth: 130; field.echoMode: TextInput.Password }
                        AppButton {
                            Layout.alignment: Qt.AlignBottom
                            compact: true; variant: "dangerSoft"; iconName: ""; text: qsTr("Invia")
                            enabled: bacnet.running && !root.isBusy("reinit")
                            working: root.isBusy("reinit")
                            onClicked: confirm.ask(qsTr("Riavviare ") + root.target + "?",
                                                   reinitState.currentText === "coldstart"
                                                   ? qsTr("Riavvio a freddo: il dispositivo riparte da zero, le uscite tornano ai valori di partenza e l'impianto si ferma per qualche secondo.")
                                                   : qsTr("Il dispositivo esegue ") + reinitState.currentText + qsTr(": di solito smette di rispondere per qualche secondo."),
                                                   qsTr("Invia"), function() { bacnet.reinitialize(String(root.info.instance), reinitState.currentText, reinitPassword.text) })
                        }
                    }
                    ToolResult { name: "reinit" }

                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }
                    SectionTitle { text: qsTr("Comunicazione (DeviceCommunicationControl)") }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 10
                        AppCombo {
                            id: dccState
                            label: qsTr("Stato")
                            fieldWidth: 170
                            mono: true
                            model: ["enable", "disable", "disable-initiation"]
                        }
                        AppField { id: dccMinutes; label: qsTr("Per minuti (0 = sempre)"); fieldWidth: 140; mono: true; value: "10" }
                        AppField { id: dccPassword; label: qsTr("Password"); fieldWidth: 130; field.echoMode: TextInput.Password }
                        Item {
                            width: dccSend.width; height: 50
                            AppButton {
                                id: dccSend
                                anchors.bottom: parent.bottom
                                compact: true; variant: dccState.currentText === "enable" ? "secondary" : "dangerSoft"; iconName: ""; text: qsTr("Invia")
                                enabled: bacnet.running && !root.isBusy("dcc")
                                working: root.isBusy("dcc")
                                onClicked: {
                                    var run = function() { bacnet.communicationControl(String(root.info.instance), dccState.currentText, dccMinutes.text, dccPassword.text) }
                                    if (dccState.currentText === "enable") run()
                                    else confirm.ask(qsTr("Zittire ") + root.target + "?",
                                                     dccState.currentText === "disable"
                                                     ? qsTr("Il dispositivo smette di rispondere (tranne a questo comando e al riavvio)")
                                                       + (dccMinutes.text !== "0" && dccMinutes.text.length ? qsTr(" per ") + dccMinutes.text + qsTr(" minuti.") : qsTr(" finché non lo si riattiva."))
                                                     : qsTr("Il dispositivo risponde ancora, ma non manda più niente da solo (COV, allarmi, I-Am)."),
                                                     qsTr("Invia"), run)
                                }
                            }
                        }
                    }
                    ToolResult { name: "dcc" }

                    // 7.13.4: il numero del dispositivo (object-identifier del Device)
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }
                    SectionTitle { text: qsTr("Device ID (numero del dispositivo)") }
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Scrive object-identifier dell'oggetto Device, se il dispositivo lo permette. Il numero deve essere unico in tutta la rete BACnet (da 0 a 4194302): prima l'app controlla che nessun altro dispositivo risponda già con quel numero.")
                        color: root.c.textMuted
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    RowLayout {
                        spacing: 10
                        AppField {
                            id: devIdField
                            objectName: "deviceIdField"
                            label: qsTr("Nuovo Device ID")
                            fieldWidth: 140
                            mono: true
                            placeholder: root.info.instance !== undefined ? String(root.info.instance) : ""
                            onAccepted: devIdButton.ask()
                        }
                        AppButton {
                            id: devIdButton
                            objectName: "deviceIdButton"
                            Layout.alignment: Qt.AlignBottom
                            compact: true; variant: "dangerSoft"; iconName: ""; text: qsTr("Cambia…")
                            enabled: bacnet.running && !root.isBusy("devid") && devIdField.text.trim().length > 0
                            working: root.isBusy("devid")
                            function ask() {
                                if (!enabled) return
                                var id = devIdField.text.trim()
                                confirm.ask(qsTr("Cambiare il Device ID di ") + root.target + "?",
                                            qsTr("Il dispositivo diventa device,") + id + qsTr(". Il supervisore e gli altri sistemi che lo usano con il numero vecchio (grafiche, registri, orari, allarmi) lo perdono finché non vengono aggiornati."),
                                            qsTr("Cambia"), function() { bacnet.changeDeviceId(String(root.info.instance), id) })
                            }
                            onClicked: ask()
                        }
                    }
                    ToolResult { name: "devid" }

                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Per l'ora a tutti i dispositivi insieme (broadcast), Who-Has, router e BBMD: pagina Strumenti.")
                        color: root.c.textFaint
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                    }
                }
            }

            // ------------------------------------------------------------ viste strutturate
            ColumnLayout {
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: bacnet.treePhase.length ? bacnet.treePhase : qsTr("Le Structured View del dispositivo: come l'integratore ha ordinato i punti (piani, stanze, impianti).")
                        color: root.c.textMuted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""; text: bacnet.tree.count ? qsTr("Rileggi") : qsTr("Leggi le viste")
                        enabled: bacnet.running && !bacnet.treeLoading
                        onClicked: bacnet.loadTree()
                    }
                }
                ListView {
                    id: viewList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: bacnet.tree
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: AppScrollBar {}
                    delegate: Rectangle {
                        required property var model
                        required property int index
                        width: viewList.width
                        height: 30
                        radius: 6
                        color: nodeArea.containsMouse ? root.c.hover : "transparent"
                        Row {
                            x: 8 + model.depth * 20
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 8
                            Icon {
                                name: model.kind === "view" ? "" : model.kind === "remote" ? "" : ""
                                size: 16
                                color: model.kind === "view" ? root.c.accent : root.c.textFaint
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                text: model.label
                                textFormat: Text.PlainText
                                color: model.kind === "remote" ? root.c.textFaint : root.c.text
                                font.pixelSize: 13
                                font.weight: model.kind === "view" ? Font.DemiBold : Font.Normal
                                font.family: model.kind === "view" ? theme.sans : theme.mono
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                        MouseArea {
                            id: nodeArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: model.kind === "object" ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: if (model.kind === "object") bacnet.revealObject(root.info.instance, model.key)
                        }
                    }
                    Column {
                        anchors.centerIn: parent
                        visible: viewList.count === 0
                        spacing: 8
                        width: Math.min(360, viewList.width - 40)
                        Icon { anchors.horizontalCenter: parent.horizontalCenter; name: ""; size: 28; color: root.c.textFaint }
                        Text {
                            width: parent.width
                            text: bacnet.treeLoading ? qsTr("Lettura delle viste…") : qsTr("Premi Leggi le viste.")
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

    AppMenu {
        id: objectMenu
        property int row: -1
        readonly property var obj: root.objectAt(row)
        Action { text: qsTr("Apri nell'albero"); onTriggered: bacnet.revealObject(root.info.instance, objectMenu.obj.key) }
        Action {
            text: qsTr("Aggiungi al monitor COV")
            enabled: bacnet.running && objectMenu.obj.watchable === true
            onTriggered: bacnet.watch(objectMenu.obj.key)
        }
        Action {
            text: qsTr("Tutti gli oggetti con valore nel monitor")
            enabled: bacnet.running
            onTriggered: {
                var keys = []
                for (var i = 0; i < bacnet.objects.count; i++) {
                    var o = bacnet.objects.get(i)
                    if (o.watchable && o.value.length) keys.push(o.key)
                }
                bacnet.watchMany(keys)
            }
        }
        Action { text: qsTr("Copia il valore"); onTriggered: backend.copyText(objectMenu.obj.value) }
        Action { text: qsTr("Copia l'oggetto (tipo,istanza)"); onTriggered: backend.copyText(objectMenu.obj.key) }
        Action { text: qsTr("Rileggi l'elenco degli oggetti"); enabled: bacnet.running; onTriggered: bacnet.reloadObjects() }
        Action {
            text: qsTr("Elimina l'oggetto…")
            enabled: bacnet.running && objectMenu.obj.type !== "device" && objectMenu.obj.type !== undefined
            onTriggered: {
                var o = objectMenu.obj
                confirm.ask(qsTr("Eliminare ") + o.short + (o.name ? " \"" + o.name + "\"" : "") + "?",
                            qsTr("L'oggetto viene cancellato dal dispositivo (DeleteObject). Di solito si possono eliminare solo gli oggetti creati dall'esterno."),
                            qsTr("Elimina"), function() { bacnet.deleteObject(o.key) })
            }
        }
    }

    ConfirmDialog { id: confirm }
    ValueDialog { id: valueDialog; toast: root.toast }

    AppMenu {
        id: devicePropMenu
        property int row: -1
        readonly property var p: row >= 0 && row < bacnet.properties.count ? bacnet.properties.get(row) : ({})
        Action {
            text: qsTr("Copia il valore")
            onTriggered: { backend.copyText(devicePropMenu.p.full); if (root.toast) root.toast.show(qsTr("Valore copiato"), "success") }
        }
        Action {
            text: qsTr("Vedi il valore intero…")
            onTriggered: valueDialog.show(devicePropMenu.p.name, root.target + (root.info.name ? "  ·  " + root.info.name : ""), devicePropMenu.p.full)
        }
        Action { text: qsTr("Copia il nome della proprietà"); onTriggered: backend.copyText(devicePropMenu.p.prop) }
        Action {
            text: qsTr("Scrivi questa proprietà…")
            enabled: bacnet.running
            onTriggered: {
                if (devicePropMenu.p.prop === "object-name") { renameDialog.openFor(); return }
                devProp.select(devicePropMenu.p.prop)
                devValue.text = devicePropMenu.p.full || ""
                devValue.field.forceActiveFocus()
                devValue.field.selectAll()
            }
        }
    }

    // --- 7.13.3: rinomina il dispositivo
    OriginPopup {
        id: renameDialog
        focus: true          // 7.18.4: senza, Esc non chiudeva il dialogo
        objectName: "renameDeviceDialog"
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 460
        padding: 22
        property bool busy: false
        // come WriteDialog: mentre scrive non si chiude (Esc o clic fuori)
        closePolicy: busy ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
        property string error: ""
        function openFor(name) {
            busy = false
            error = ""
            renameField.text = name !== undefined && name !== "" ? name : (root.info.name || "")
            open()
            renameField.field.forceActiveFocus()
            renameField.field.selectAll()
        }
        function confirm() {
            error = bacnet.renameDevice(root.info.instance, renameField.text)
            busy = error.length === 0
        }
        Connections {
            target: bacnet
            function onRenameFinished(instance, ok, text) {
                if (!renameDialog.opened || instance !== root.info.instance) return
                renameDialog.busy = false
                if (ok) {
                    renameDialog.close()
                    if (root.toast) root.toast.show(text, "success")
                } else {
                    renameDialog.error = text
                }
            }
        }
        background: GlassPanel { radius: 14; border.color: root.c.border }
        Overlay.modal: Rectangle { color: "#80000000" }
        ColumnLayout {
            width: parent.width
            spacing: 14
            Text { text: qsTr("Rinomina ") + root.target; color: root.c.text; font.pixelSize: 16; font.weight: Font.Bold }
            Text {
                Layout.fillWidth: true
                text: qsTr("Scrive il nome (object-name) dell'oggetto Device. In BACnet il nome deve essere unico in tutta la rete; alcuni dispositivi non permettono di cambiarlo dall'esterno, e si cambia con il loro programma di configurazione.")
                color: root.c.textMuted; font.pixelSize: 12; wrapMode: Text.WordWrap
            }
            AppField {
                id: renameField
                objectName: "renameDeviceField"
                label: qsTr("Nome nuovo")
                fieldWidth: 410
                enabled: !renameDialog.busy
                onAccepted: renameDialog.confirm()
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                text: renameDialog.busy ? qsTr("Scrittura in corso…") : renameDialog.error
                color: renameDialog.busy ? root.c.textMuted : root.c.danger
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton { variant: "ghost"; text: qsTr("Annulla"); onClicked: renameDialog.close() }
                AppButton {
                    objectName: "renameDeviceConfirm"
                    variant: "primary"
                    text: qsTr("Rinomina")
                    enabled: !renameDialog.busy && renameField.text.trim().length > 0
                    onClicked: renameDialog.confirm()
                }
            }
        }
    }

    // --- nuovo oggetto (CreateObject)
    OriginPopup {
        id: newDialog
        focus: true          // 7.18.4: senza, Esc non chiudeva il dialogo
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 440
        padding: 22
        background: GlassPanel { radius: 14; border.color: root.c.border }
        Overlay.modal: Rectangle { color: "#80000000" }
        ColumnLayout {
            width: parent.width
            spacing: 14
            Text { text: qsTr("Nuovo oggetto in ") + root.target; color: root.c.text; font.pixelSize: 16; font.weight: Font.Bold }
            Text {
                Layout.fillWidth: true
                text: qsTr("CreateObject: il dispositivo lo accetta solo se permette di creare oggetti dall'esterno (di solito valori: AV, BV, MSV).")
                color: root.c.textMuted; font.pixelSize: 12; wrapMode: Text.WordWrap
            }
            RowLayout {
                spacing: 10
                AppCombo {
                    id: newType
                    label: qsTr("Tipo")
                    fieldWidth: 190
                    mono: true
                    editable: true
                    model: ["analog-value", "binary-value", "multi-state-value", "character-string-value", "integer-value",
                            "positive-integer-value", "date-value", "time-value"]
                }
                AppField { id: newNumber; label: qsTr("Istanza (vuoto: la sceglie lui)"); fieldWidth: 150; mono: true }
            }
            AppField { id: newName; label: qsTr("Nome"); fieldWidth: 360; placeholder: qsTr("Setpoint da supervisore") }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton { variant: "ghost"; text: qsTr("Annulla"); onClicked: newDialog.close() }
                AppButton {
                    variant: "primary"
                    text: qsTr("Crea")
                    onClicked: { bacnet.createObject(newType.editText, newNumber.text, newName.text); newDialog.close() }
                }
            }
        }
    }

    // --- scrittura multipla (WritePropertyMultiple)
    OriginPopup {
        id: multiDialog
        focus: true          // 7.18.4: senza, Esc non chiudeva il dialogo
        property var picked: ({})
        property var rows: []
        function openFor() {
            var out = []
            for (var i = 0; i < bacnet.objects.count; i++) {
                var o = bacnet.objects.get(i)
                if (o.settable) out.push({ key: o.key, label: o.short + "  " + o.name, value: o.value })
            }
            rows = out
            picked = {}
            open()
        }
        readonly property int count: { var n = 0; for (var k in picked) if (picked[k]) n++; return n }
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 560
        height: Math.min(640, (Overlay.overlay ? Overlay.overlay.height : 700) - 60)
        padding: 22
        background: GlassPanel { radius: 14; border.color: root.c.border }
        Overlay.modal: Rectangle { color: "#80000000" }
        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            Text { text: qsTr("Scrivi lo stesso valore su più oggetti"); color: root.c.text; font.pixelSize: 16; font.weight: Font.Bold }
            Text {
                Layout.fillWidth: true
                text: qsTr("Una sola richiesta WritePropertyMultiple (se il dispositivo non la ha, una scrittura per oggetto). Per esempio: spegnere tutte le luci di un piano.")
                color: root.c.textMuted; font.pixelSize: 12; wrapMode: Text.WordWrap
            }
            RowLayout {
                spacing: 8
                AppButton {
                    compact: true; variant: "ghost"; text: qsTr("Tutti")
                    onClicked: { var p = {}; for (var i = 0; i < multiDialog.rows.length; i++) p[multiDialog.rows[i].key] = true; multiDialog.picked = p }
                }
                AppButton { compact: true; variant: "ghost"; text: qsTr("Nessuno"); onClicked: multiDialog.picked = {} }
                Text { text: multiDialog.count + qsTr(" scelti"); color: root.c.textMuted; font.pixelSize: 12 }
            }
            ListView {
                id: multiList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: multiDialog.rows
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar {}
                delegate: CheckBox {
                    id: check
                    width: multiList.width
                    text: modelData.label + (modelData.value ? "   (" + modelData.value + ")" : "")
                    checked: multiDialog.picked[modelData.key] === true
                    onToggled: { var p = Object.assign({}, multiDialog.picked); p[modelData.key] = checked; multiDialog.picked = p }
                    contentItem: Text {
                        leftPadding: check.indicator.width + 8
                        text: check.text
                        color: root.c.text
                        font.pixelSize: 12
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                    }
                }
            }
            RowLayout {
                spacing: 10
                AppField { id: multiProp; label: qsTr("Proprietà", "campo"); fieldWidth: 150; mono: true; value: "present-value" }
                AppField { id: multiValue; label: qsTr("Valore"); fieldWidth: 120; mono: true; placeholder: "inactive" }
                AppCombo {
                    id: multiPriority
                    label: qsTr("Priorità")
                    fieldWidth: 70
                    mono: true
                    model: ["—"].concat(bacnet.priorities)
                    value: root.f.priority
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton { variant: "ghost"; text: qsTr("Annulla"); onClicked: multiDialog.close() }
                AppButton {
                    variant: "primary"
                    text: qsTr("Scrivi su ") + multiDialog.count
                    enabled: multiDialog.count > 0
                    onClicked: {
                        var keys = []
                        for (var k in multiDialog.picked) if (multiDialog.picked[k]) keys.push(k)
                        bacnet.writeMultiple(keys, multiProp.text, multiValue.text, multiPriority.currentText === "—" ? "" : multiPriority.currentText)
                        multiDialog.close()
                    }
                }
            }
        }
    }
}
