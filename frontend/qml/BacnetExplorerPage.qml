import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// BACnet (7.0-beta4): Esplora, tutto in una pagina. A sinistra
// l'albero della rete (reti, dispositivi, gruppi per tipo, oggetti con il
// valore); a destra il dettaglio di quello che si sceglie: la rete con i suoi
// dispositivi, il dispositivo con oggetti, proprietà e comandi, l'oggetto con
// valore, priorità, proprietà e, per registri, orari e file, la loro vista.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    readonly property var sel: bacnet.selection
    property var toast: null
    // larghezza dell'albero: proporzionale alla finestra finché non la si sceglie
    // trascinando la maniglia (allora resta quella, fino al 55% della pagina)
    property int savedTreeWidth: parseInt(backend.setting("bacnet/treeWidth") || "0") || 0
    readonly property int treeWidth: savedTreeWidth > 0 ? Math.max(260, Math.min(savedTreeWidth, width * 0.55))
                                                        : Math.round(Math.max(280, Math.min(380, width * 0.34)))
    property bool treeHidden: false
    function saveEde() { edeDialog.open() }
    function discover() { bacnet.discover() }
    function focusSearch() { treeHidden = false; tree.focusSearch() }

    Connections {
        target: bacnet
        function onWriteFinished(ok, message) { if (root.toast && root.visible) root.toast.show(message, ok ? "success" : "danger") }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Esplora")
            subtitle: !bacnet.running && bacnet.devices.count === 0 ? qsTr("Avvia BACnet dalla barra in alto, poi cerca i dispositivi")
                      : qsTr("Dispositivi, oggetti e proprietà in un albero, con i valori dal vivo")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.discovering
                tone: "success"
                pulse: true
                text: qsTr("Who-Is in corso")
            }
            OptionsButton {
                objectName: "treeViewOptions"
                anchors.verticalCenter: parent.verticalCenter
                text: qsTr("Vista")
                panelTitle: qsTr("Vista dispositivi")
                panelWidth: 384
                changed: bacnet.fields.treeGroup !== "network" || bacnet.fields.treeSort !== "instance"
                         || bacnet.fields.treeStatus !== "all" || bacnet.fields.treeOrder !== "asc"
                         || bacnet.fields.treeObjects !== "type"
                GridLayout {
                    columns: 2
                    columnSpacing: 12
                    rowSpacing: 12
                    AppCombo {
                        objectName: "treeGroup"
                        label: qsTr("Raggruppa per")
                        fieldWidth: 168
                        model: bacnet.treeChoices.treeGroup
                        labels: [qsTr("Rete"), qsTr("Produttore"), qsTr("Modello"), qsTr("Posizione"), qsTr("Nessun gruppo")]
                        value: bacnet.fields.treeGroup
                        onActivated: function(value) { bacnet.setField("treeGroup", value) }
                    }
                    AppCombo {
                        objectName: "treeStatus"
                        label: qsTr("Mostra")
                        fieldWidth: 168
                        model: bacnet.treeChoices.treeStatus
                        labels: [qsTr("Tutti"), qsTr("Già letti"), qsTr("Da leggere"), qsTr("Con errori"), qsTr("Con allarmi")]
                        value: bacnet.fields.treeStatus
                        onActivated: function(value) { bacnet.setField("treeStatus", value) }
                    }
                    AppCombo {
                        objectName: "treeSort"
                        label: qsTr("Ordina per")
                        fieldWidth: 168
                        model: bacnet.treeChoices.treeSort
                        labels: [qsTr("Istanza"), qsTr("Nome"), qsTr("Indirizzo"), qsTr("Produttore"), qsTr("Modello"), qsTr("Posizione")]
                        value: bacnet.fields.treeSort
                        onActivated: function(value) { bacnet.setField("treeSort", value) }
                    }
                    AppCombo {
                        objectName: "treeOrder"
                        label: qsTr("Ordine")
                        fieldWidth: 168
                        model: bacnet.treeChoices.treeOrder
                        labels: [qsTr("Crescente"), qsTr("Decrescente")]
                        value: bacnet.fields.treeOrder
                        onActivated: function(value) { bacnet.setField("treeOrder", value) }
                    }
                    AppCombo {
                        objectName: "treeObjects"
                        label: qsTr("Oggetti dei dispositivi")
                        fieldWidth: 168
                        model: bacnet.treeChoices.treeObjects
                        labels: [qsTr("Raggruppati per tipo"), qsTr("Elenco unico")]
                        value: bacnet.fields.treeObjects
                        onActivated: function(value) { bacnet.setField("treeObjects", value) }
                    }
                }
                AppButton {
                    text: qsTr("Ripristina vista")
                    compact: true
                    onClicked: {
                        bacnet.setField("treeStatus", "all")
                        bacnet.setField("treeFilter", "")
                        bacnet.setField("treeGroup", "network")
                        bacnet.setField("treeSort", "instance")
                        bacnet.setField("treeOrder", "asc")
                        bacnet.setField("treeObjects", "type")
                    }
                }
            }
            AppButton {
                id: optionsButton
                anchors.verticalCenter: parent.verticalCenter
                variant: "ghost"
                iconName: ""
                text: qsTr("Opzioni Who-Is")
                onClicked: whoPopup.open()
                ToolTip.visible: hovered
                ToolTip.delay: 500
                ToolTip.text: qsTr("Intervallo di istanze, indirizzo di un dispositivo, attesa delle risposte")
            }
            AppButton {
                objectName: "discoverButton"
                working: bacnet.discovering
                anchors.verticalCenter: parent.verticalCenter
                variant: "primary"
                iconName: ""
                text: bacnet.discovering ? qsTr("Ricerca…") : qsTr("Cerca dispositivi")
                enabled: bacnet.running && !bacnet.discovering
                onClicked: root.discover()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            BacnetTree {
                id: tree
                beforeLeaving: function(action) { detailView.beforeLeaving(action) }
                visible: !root.treeHidden
                Layout.preferredWidth: root.treeWidth
                Layout.fillHeight: true
                onHideRequested: root.treeHidden = true
                onGfxRequested: function(instance) { root.openGfx(instance) }
                onDiscoverRequested: root.discover()
                onExportEde: root.saveEde()
            }

            // albero nascosto: una striscia per riaprirlo
            Rectangle {
                visible: root.treeHidden
                Layout.preferredWidth: 38
                Layout.fillHeight: true
                radius: 12
                // 7.18.4: "Mostra l'albero" anche da tastiera
                activeFocusOnTab: visible
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Mostra l'albero")
                Accessible.onPressAction: root.treeHidden = false
                Keys.onSpacePressed: root.treeHidden = false
                Keys.onReturnPressed: root.treeHidden = false
                FocusRing {}
                color: showArea.containsMouse ? root.c.hover : root.c.surface
                border.color: root.c.cardBorder
                Icon {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 12
                    name: ""
                    size: 20
                    color: root.c.textMuted
                }
                Text {
                    anchors.centerIn: parent
                    rotation: -90
                    text: qsTr("Albero")
                    color: root.c.textMuted
                    font.pixelSize: 12
                    font.weight: Font.Medium
                }
                MouseArea {
                    id: showArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.treeHidden = false
                    ToolTip.visible: containsMouse
                    ToolTip.delay: 400
                    ToolTip.text: qsTr("Mostra l'albero")
                }
            }

            // maniglia per allargare o stringere l'albero
            Item {
                objectName: "treeHandle"
                Layout.preferredWidth: 16
                Layout.fillHeight: true
                Rectangle {
                    anchors.centerIn: parent
                    visible: !root.treeHidden
                    width: 4; height: 40; radius: 2
                    color: handle.pressed ? root.c.accent : handle.containsMouse ? root.c.borderStrong : root.c.border
                }
                MouseArea {
                    id: handle
                    anchors.fill: parent
                    enabled: !root.treeHidden
                    hoverEnabled: true
                    cursorShape: Qt.SplitHCursor
                    property real startX: 0
                    property int startWidth: 0
                    onPressed: function(mouse) { startX = mapToItem(root, mouse.x, 0).x; startWidth = tree.width }
                    onPositionChanged: function(mouse) {
                        if (pressed)
                            root.savedTreeWidth = Math.round(Math.max(260, Math.min(root.width * 0.55, startWidth + mapToItem(root, mouse.x, 0).x - startX)))
                    }
                    onReleased: backend.setSetting("bacnet/treeWidth", String(root.savedTreeWidth))
                    onDoubleClicked: { root.savedTreeWidth = 0; backend.setSetting("bacnet/treeWidth", "") }
                    ToolTip.visible: containsMouse && !pressed
                    ToolTip.delay: 800
                    ToolTip.text: qsTr("Trascina per allargare l'albero (doppio clic: larghezza normale)")
                }
            }

            // --- dettaglio
            PageStack {
                id: detail
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: root.sel.kind === "network" ? 1
                            : root.sel.kind === "device" || root.sel.kind === "group" ? 2
                            : root.sel.kind === "object" ? 3 : 0

                // niente di scelto: cosa fare, riga per riga. 7.18: senza il cerchio grande con
                // l'icona e le tappe numerate nei cerchietti (sembravano un modello "per iniziare")
                Rectangle {
                    color: root.c.surface
                    radius: 16
                    border.color: root.c.cardBorder
                    ColumnLayout {
                        anchors.centerIn: parent
                        width: Math.min(460, parent.width - 48)
                        spacing: 10
                        Text {
                            Layout.fillWidth: true
                            text: bacnet.devices.count > 0 ? qsTr("Scegli un dispositivo o un oggetto nell'albero") : qsTr("Nessun dispositivo trovato")
                            color: root.c.text
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                            wrapMode: Text.WordWrap
                        }
                        Repeater {
                            model: bacnet.devices.count > 0 ? [
                                [qsTr("Clic su un dispositivo"), qsTr("si apre con gli oggetti divisi per tipo, e i valori accanto")],
                                [qsTr("Clic su un oggetto"), qsTr("valore, stato, priorità e proprietà; registri, orari e file hanno la loro vista")],
                                [qsTr("Clic destro"), qsTr("le altre azioni: monitor COV, ora, riavvio, copia, EDE")]
                            ] : [
                                [qsTr("Avvia BACnet"), qsTr("dalla barra in alto: scheda di rete e porta, oppure la Demo con otto dispositivi simulati")],
                                [qsTr("Cerca dispositivi"), qsTr("il Who-Is trova i dispositivi della rete, anche quelli dietro un router (MS/TP)")],
                                [qsTr("Clic su un dispositivo"), qsTr("nell'albero si apre con i suoi oggetti e i loro valori")]
                            ]
                            delegate: ColumnLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 1
                                Text { text: modelData[0]; color: root.c.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                                Text { Layout.fillWidth: true; text: modelData[1]; color: root.c.textMuted; font.pixelSize: 12; wrapMode: Text.WordWrap }
                            }
                        }
                        AppButton {
                            Layout.topMargin: 4
                            visible: bacnet.running && bacnet.devices.count === 0
                            variant: "primary"; iconName: ""; text: qsTr("Cerca dispositivi")
                            enabled: !bacnet.discovering
                            working: bacnet.discovering
                            onClicked: root.discover()
                        }
                    }
                }

                // la rete: i suoi dispositivi
                Rectangle {
                    id: netView
                    color: root.c.surface
                    radius: 16
                    border.color: root.c.cardBorder
                    readonly property var row: bacnet.selectedRow >= 0 ? bacnet.explorer.get(bacnet.selectedRow) : ({})
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 16
                        spacing: 12
                        RowLayout {
                            spacing: 12
                            Rectangle {
                                width: 42; height: 42; radius: 11
                                color: root.c.accentSoft
                                Icon { anchors.centerIn: parent; name: root.sel.network === "local" ? "" : ""; size: 22; color: root.c.accent }
                            }
                            ColumnLayout {
                                spacing: 1
                                Text {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                    text: netView.row.label || qsTr("Rete")
                                    color: root.c.text; font.pixelSize: 17; font.weight: Font.DemiBold
                                }
                                Text {
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                    text: bacnet.fields.treeGroup !== "network" ? (netView.row.value || "")
                                          : root.sel.network === "local"
                                          ? (bacnet.demo ? qsTr("Rete virtuale: nessuna porta di rete aperta") : qsTr("La sottorete della scheda scelta: ") + (bacnet.endpoint || ""))
                                          : qsTr("Dispositivi raggiungibili attraverso un router BACnet (per esempio un bus MS/TP)")
                                    color: root.c.textMuted; font.pixelSize: 12
                                }
                            }
                        }
                        DataTable {
                settingsKey: "BacnetExplorer/0"
                            id: netTable
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            model: bacnet.networkDevices
                            emptyIcon: ""
                            emptyTitle: qsTr("Nessun dispositivo")
                            readonly property var muted: function(v) { return root.c.textMuted }
                            readonly property var stateColor: function(v, row) { return row.state === "ok" ? root.c.text : root.c.warning }
                            columns: width >= 900 ? [
                                { title: qsTr("ISTANZA"), role: "instance", width: 90, mono: true, strong: true, align: "right" },
                                { title: qsTr("NOME"), role: "name", flex: 1.4, min: 160, color: stateColor },
                                { title: qsTr("INDIRIZZO"), role: "address", width: 180, mono: true, color: muted },
                                { title: qsTr("PRODUTTORE"), role: "vendor", flex: 1, min: 110 },
                                { title: qsTr("MODELLO"), role: "modelName", width: 130 },
                                { title: qsTr("OGGETTI"), role: "objects", width: 80, mono: true, align: "right", color: muted }
                            ] : [
                                { title: qsTr("ISTANZA"), role: "instance", width: 80, mono: true, strong: true, align: "right" },
                                { title: qsTr("NOME"), role: "name", flex: 1.4, min: 130, color: stateColor },
                                { title: qsTr("INDIRIZZO"), role: "address", width: 150, mono: true, color: muted },
                                { title: qsTr("OGGETTI"), role: "objects", width: 76, mono: true, align: "right", color: muted }
                            ]
                            onActivated: function(row) { bacnet.selectNode("dev:" + bacnet.networkDevices.get(row).instance) }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: qsTr("Doppio clic: apre il dispositivo nell'albero.")
                            color: root.c.textFaint
                            font.pixelSize: 11
                        }
                    }
                }

                BacnetDeviceView {
                    toast: root.toast
                    onExportEde: root.saveEde()
                    onGfxRequested: function(instance) { root.openGfx(instance) }
                    onAccessRequested: distechDialog.openFor()
                }

                BacnetObjectView {
                    id: detailView
                    toast: root.toast
                }
            }
        }
    }

    // --- 7.22: EC-gfxProgram sui controller Distech
    function openGfx(instance) {
        var reason = bacnet.openGfx(instance)
        if (reason === "access") distechDialog.openFor(instance)
        else if (reason.length && root.toast) root.toast.show(reason, "danger")
    }
    Connections {
        target: bacnet
        function onGfxOpened(instance, ok, message) { if (root.toast && root.visible) root.toast.show(message, ok ? "success" : "danger") }
    }
    DistechAccessDialog {
        id: distechDialog
        onAccessReady: function(instance) { root.openGfx(instance) }
    }
    // 7.32: vecchio accesso salvato in forma leggibile: si propone di toglierlo (una volta per sessione)
    DistechLegacyDialog { id: distechLegacyDialog }
    Connections {
        target: bacnet
        function onDistechLegacyChanged() { if (bacnet.distechLegacy && !distechLegacyDialog.opened) distechLegacyDialog.open() }
        function onDistechLegacyRemoved(ok, message) { if (root.toast) root.toast.show(message, ok ? "success" : "danger") }
    }
    Component.onCompleted: if (bacnet.distechLegacy) distechLegacyDialog.open()

    // --- opzioni del Who-Is
    OriginPopup {
        id: whoPopup
        parent: optionsButton
        x: optionsButton.width - width
        y: optionsButton.height + 6
        width: 440
        padding: 18
        modal: false
        focus: true
        background: GlassPanel { radius: 12; border.color: root.c.border }
        ColumnLayout {
            width: parent.width
            spacing: 12
            Text { text: qsTr("Opzioni della ricerca (Who-Is)"); color: root.c.text; font.pixelSize: 15; font.weight: Font.DemiBold }
            RowLayout {
                spacing: 10
                AppField {
                    label: qsTr("Istanze da")
                    fieldWidth: 150
                    mono: true
                    placeholder: qsTr("tutte")
                    value: root.f.whoLow
                    onEdited: bacnet.setField("whoLow", text)
                    onAccepted: { whoPopup.close(); root.discover() }
                }
                AppField {
                    label: qsTr("a")
                    fieldWidth: 100
                    mono: true
                    placeholder: qsTr("tutte")
                    value: root.f.whoHigh
                    onEdited: bacnet.setField("whoHigh", text)
                    onAccepted: { whoPopup.close(); root.discover() }
                }
                AppField {
                    label: qsTr("Attesa")
                    suffix: "s"
                    fieldWidth: 80
                    mono: true
                    value: root.f.whoWait
                    onEdited: bacnet.setField("whoWait", text)
                }
            }
            AppField {
                label: qsTr("Indirizzo (facoltativo)")
                fieldWidth: 220
                mono: true
                placeholder: "broadcast"
                value: root.f.whoAddress
                onEdited: bacnet.setField("whoAddress", text)
                onAccepted: { whoPopup.close(); root.discover() }
            }
            Text {
                Layout.fillWidth: true
                text: qsTr("Senza indirizzo il Who-Is va in broadcast sulla sottorete della scheda scelta; con un indirizzo ")
                      + qsTr("(192.168.1.20 oppure 192.168.1.20:47809) si interroga un dispositivo solo, anche su un'altra ")
                      + qsTr("sottorete. Le istanze limitano chi risponde. Per le altre sottoreti c'è anche il BBMD nella barra in alto.")
                      + " " + qsTr("In «Istanze da», con «a» vuoto, va anche un elenco: 4, 8-10, 56.")
                color: root.c.textFaint
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                AppButton {
                    compact: true; variant: "ghost"; text: qsTr("Tutte le istanze")
                    enabled: root.f.whoLow.length > 0 || root.f.whoHigh.length > 0 || root.f.whoAddress.length > 0
                    onClicked: { bacnet.setField("whoLow", ""); bacnet.setField("whoHigh", ""); bacnet.setField("whoAddress", "") }
                }
                AppButton {
                    compact: true; variant: "ghost"; iconName: ""; text: qsTr("Manda I-Am")
                    ToolTip.visible: hovered; ToolTip.delay: 500
                    ToolTip.text: qsTr("Annuncia questo PC (I-Am) all'indirizzo scritto sopra o in broadcast: router e BBMD imparano dov'è")
                    enabled: bacnet.running
                    onClicked: bacnet.sendIAm()
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    compact: true; variant: "primary"; iconName: ""; text: qsTr("Cerca")
                    enabled: bacnet.running && !bacnet.discovering
                    working: bacnet.discovering
                    onClicked: { whoPopup.close(); root.discover() }
                }
            }
        }
    }

    FileDialog {
        id: edeDialog
        title: qsTr("Esporta i punti in formato EDE")
        fileMode: FileDialog.SaveFile
        nameFilters: ["EDE (*.csv)"]
        defaultSuffix: "csv"
        onAccepted: bacnet.exportEde(selectedFile)
    }
}
