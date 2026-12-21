import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// 7.4: la cattura dei pacchetti. In alto la scheda e i file,
// poi il filtro, l'elenco dei pacchetti e, sotto, i livelli del pacchetto
// scelto accanto all'esadecimale: un clic su un campo ne evidenzia i byte.
Item {
    id: root
    objectName: "capturePage"
    property var toast: null
    readonly property var cap: backend.network.capture
    readonly property var c: theme.c
    property int hlStart: 0
    property int hlLength: 0
    property int treeIndex: -1
    property var openLayers: ({})
    property real share: 0.56               // parte dell'altezza per l'elenco
    property string filterProblem: ""

    function applyFilter(text) {
        filterField.text = text
        root.cap.setFilter(text)
        root.filterProblem = root.cap.filterError
        table.currentRow = -1
    }
    // dallo scanner IP: i pacchetti di un dispositivo
    function showHost(ip) { applyFilter("ip.addr == " + ip) }
    function openFile() { openDialog.open() }

    readonly property var treeRows: {
        var d = root.cap.detail, out = []
        for (var i = 0; i < d.length; i++) {
            var layer = d[i]
            // aperto solo il protocollo più in alto, gli altri a richiesta
            var open = root.openLayers[i] !== undefined ? root.openLayers[i] : i === d.length - 1
            out.push({ kind: "layer", layer: i, text: layer.title, start: layer.start, length: layer.length, open: open })
            if (!open) continue
            for (var j = 0; j < layer.fields.length; j++) {
                var f = layer.fields[j]
                out.push({ kind: "field", layer: i, text: f.name + ": " + f.value, start: f.start, length: f.length, open: false })
            }
        }
        return out
    }
    function toggleLayer(i, open) {
        var o = Object.assign({}, root.openLayers)
        o[i] = !open
        root.openLayers = o
    }

    Connections {
        target: root.cap
        function onMessage(text, tone) { if (root.toast) root.toast.show(text, tone) }
        function onDetailChanged() { root.hlStart = 0; root.hlLength = 0; root.treeIndex = -1 }
    }
    Connections {
        target: table
        function onCurrentRowChanged() { root.cap.select(table.currentRow) }
    }
    // l'elenco segue i pacchetti nuovi finché si è in fondo e non se ne sta guardando uno
    Connections {
        target: root.cap.packets
        function onCountChanged() {
            var v = table.view
            if (table.currentRow < 0 && !table.sorted && (v.atYEnd || v.contentHeight <= v.height + 40)) v.positionViewAtEnd()
        }
        // oltre il limite i pacchetti più vecchi escono: la riga scelta resta sullo stesso pacchetto
        function onShifted(count) {
            if (table.currentRow >= 0) table.currentRow = Math.max(-1, table.currentRow - count)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Cattura pacchetti")
            subtitle: root.cap.source.length ? root.cap.source : qsTr("Il traffico della rete pacchetto per pacchetto")
            Pill { anchors.verticalCenter: parent.verticalCenter; visible: root.cap.running && !root.cap.waitingPermission; tone: "danger"; pulse: true; text: qsTr("In cattura") }
            Pill { objectName: "captureWaiting"; anchors.verticalCenter: parent.verticalCenter; visible: root.cap.waitingPermission; tone: "info"; pulse: true; text: qsTr("In attesa della password di amministratore…") }
            Pill { anchors.verticalCenter: parent.verticalCenter; visible: root.cap.loading; tone: "info"; pulse: true; text: qsTr("Apertura del file…") }
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: root.cap.canCapture && !root.cap.running && !root.cap.loading
                tone: "neutral"
                text: root.cap.engineText
            }
        }

        Card {
            cardKey: "capture/controls"
            cardLabel: qsTr("Scheda e cattura")
            Layout.fillWidth: true
            padding: 14
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                AppCombo {
                    id: ifaceCombo
                    objectName: "captureInterface"
                    label: qsTr("Scheda di rete")
                    fieldWidth: 330
                    popupWidth: 460
                    model: root.cap.interfaces.map(function(x) { return x.label })
                    labels: root.cap.interfaces.map(function(x) { return x.label })
                    details: root.cap.interfaces.map(function(x) { return x.detail })
                    enabled: root.cap.canCapture && !root.cap.running
                }
                AppButton {
                    objectName: "captureStart"
                    Layout.alignment: Qt.AlignBottom
                    text: root.cap.running ? qsTr("Ferma") : qsTr("Avvia")
                    iconName: root.cap.running ? "" : ""
                    variant: root.cap.running ? "dangerSoft" : "primary"
                    enabled: root.cap.running || (root.cap.canCapture && root.cap.interfaces.length > 0 && !root.cap.loading)
                    onClicked: root.cap.running ? root.cap.stop() : root.cap.start(ifaceCombo.currentIndex)
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "ghost"; iconName: ""; text: qsTr("Apri…")
                    enabled: !root.cap.loading
                    onClicked: openDialog.open()
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "ghost"; iconName: ""; text: qsTr("Salva…")
                    enabled: root.cap.packets.count > 0
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                    ToolTip.text: qsTr("Salva in PCAP i pacchetti mostrati (tutti, se il filtro è vuoto): il formato standard delle catture")
                    onClicked: saveDialog.open()
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "ghost"; iconName: ""; text: qsTr("Svuota")
                    enabled: root.cap.total > 0
                    onClicked: root.cap.clear()
                }
            }
            // senza Npcap e senza amministratore si aprono solo i file
            Rectangle {
                Layout.fillWidth: true
                visible: !root.cap.canCapture
                radius: 10
                color: root.c.warningSoft
                implicitHeight: noCapture.implicitHeight + 24
                RowLayout {
                    id: noCapture
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 12
                    Icon { name: ""; size: 22; color: root.c.warning }
                    Text {
                        Layout.fillWidth: true
                        text: backend.platform.isLinux
                              ? qsTr("Per catturare serve la libreria libpcap: installala con il gestore dei pacchetti (su Debian e Ubuntu è libpcap0.8). Intanto si aprono i file PCAP e PCAPNG.")
                              : qsTr("Per catturare serve Npcap, il driver gratuito per la cattura dei pacchetti, oppure avvia %1 come amministratore. Intanto si aprono i file PCAP e PCAPNG.").arg(theme.edition.name)
                        color: root.c.text
                        wrapMode: Text.WordWrap
                        font.pixelSize: 12
                    }
                    AppButton { compact: true; variant: "secondary"; visible: !backend.platform.isLinux; iconName: ""; text: qsTr("Scarica Npcap"); onClicked: Qt.openUrlExternally(root.cap.npcapUrl) }
                    AppButton { compact: true; variant: "ghost"; iconName: ""; text: qsTr("Controlla di nuovo"); onClicked: root.cap.refreshInterfaces() }
                    AppButton {
                        compact: true; variant: "secondary"; iconName: ""
                        visible: !root.cap.isAdmin && !backend.platform.isLinux
                        text: qsTr("Riavvia come amministratore")
                        // revisione 7.18.4: prima la domanda sul lavoro non salvato, poi l'avvio della
                        // seconda istanza (prima partiva subito e con Annulla restavano due app)
                        onClicked: win.guardUnsaved(function() { root.cap.restartAsAdmin() }, qsTr("Riavvia senza salvare"))
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                text: root.cap.error
                color: root.c.danger
                wrapMode: Text.WordWrap
                font.pixelSize: 12
            }
        }

        Card {
            cardKey: "capture/list"
            cardLabel: qsTr("Pacchetti")
            id: listCard
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 12

            // filtro: campo e pulsanti ancorati a mano (un campo largo "riga meno pulsanti"
            // dentro un RowLayout con uno spaziatore blocca l'impaginazione)
            Item {
                Layout.fillWidth: true
                implicitHeight: 32
                AppField {
                    id: filterField
                    objectName: "captureFilter"
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    fieldWidth: Math.max(160, parent.width - filterButtons.width - 10)
                    value: root.cap.filterText         // anche quando il filtro arriva da una pastiglia o dal menu
                    mono: true
                    placeholder: qsTr("Filtro: modbus, bacnet, ip.addr == 192.168.1.10, tcp.port == 502 …")
                    error: root.filterProblem.length > 0
                    onEdited: root.filterProblem = root.cap.checkFilter(text)
                    onAccepted: root.applyFilter(text)
                }
                Row {
                    id: filterButtons
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    AppButton { compact: true; variant: "primary"; iconName: ""; text: qsTr("Applica"); onClicked: root.applyFilter(filterField.text) }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: qsTr("Togli")
                        enabled: filterField.text.length > 0 || root.cap.filterText.length > 0
                        onClicked: root.applyFilter("")
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                visible: root.filterProblem.length > 0
                text: root.filterProblem
                color: root.c.danger
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }
            // i protocolli visti, dal più frequente: un clic li filtra
            Flow {
                Layout.fillWidth: true
                spacing: 6
                visible: root.cap.total > 0
                Repeater {
                    model: root.cap.stats
                    delegate: Rectangle {
                        id: protoChip
                        required property var modelData
                        readonly property bool active: root.cap.filterText === modelData.key
                        // 7.18.4: anche da tastiera (Tab, Spazio/Invio) e per i lettori di schermo
                        function toggle() { root.applyFilter(active ? "" : modelData.key) }
                        activeFocusOnTab: visible
                        Accessible.role: Accessible.CheckBox
                        Accessible.name: modelData.name + " " + modelData.count
                        Accessible.checkable: true
                        Accessible.checked: active
                        Accessible.onToggleAction: toggle()
                        Accessible.onPressAction: toggle()
                        Keys.onSpacePressed: toggle()
                        Keys.onReturnPressed: toggle()
                        FocusRing {}
                        visible: modelData.key.length > 0
                        height: 24
                        width: chipText.implicitWidth + 20
                        radius: 12
                        color: active ? root.c.accentSoft : chipArea.containsMouse ? root.c.hover : root.c.surface2
                        border.color: active ? root.c.accent : "transparent"
                        Text {
                            id: chipText
                            anchors.centerIn: parent
                            text: modelData.name + "  " + modelData.count
                            color: parent.active ? root.c.accent : root.c.textMuted
                            font.pixelSize: 11
                            font.weight: Font.Medium
                        }
                        MouseArea {
                            id: chipArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: protoChip.toggle()
                        }
                    }
                }
                Text {
                    height: 24
                    verticalAlignment: Text.AlignVCenter
                    leftPadding: 6
                    text: qsTr("%1 mostrati di %2").arg(root.cap.packets.count).arg(root.cap.total)
                          + (root.cap.dropped > 0 ? " · " + qsTr("%1 più vecchi usciti dalla memoria").arg(root.cap.dropped) : "")
                    color: root.c.textFaint
                    font.pixelSize: 11
                }
            }

            // elenco sopra, dettaglio sotto; la maniglia in mezzo sposta il confine
            Item {
                id: split
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 300

                DataTable {
                settingsKey: "Capture/0"
                    id: table
                    width: parent.width
                    height: Math.max(110, Math.round(split.height * root.share) - 5)
                    model: root.cap.packets
                    rowHeight: 26
                    emptyIcon: ""
                    emptyTitle: root.cap.total > 0 ? qsTr("Nessun pacchetto con questo filtro") : qsTr("Nessun pacchetto")
                    emptyText: root.cap.running ? qsTr("In attesa di pacchetti…")
                             : root.cap.canCapture ? qsTr("Scegli la scheda e premi Avvia, oppure apri un file PCAP")
                             : qsTr("Apri un file PCAP o PCAPNG, salvato da questa pagina o da un altro programma")
                    readonly property var muted: function(v) { return root.c.textMuted }
                    readonly property var protoColor: function(v, row) {
                        return row.tone === "error" ? root.c.danger : row.tone === "warning" ? root.c.warning
                             : row.tone === "ot" ? root.c.accent : root.c.text
                    }
                    readonly property var infoColor: function(v, row) {
                        return row.tone === "error" ? root.c.danger : row.tone === "warning" ? root.c.warning : root.c.text
                    }
                    columns: width >= 880 ? [
                        { title: qsTr("N."), role: "no", width: 62, mono: true, align: "right", color: muted },
                        { title: qsTr("TEMPO"), role: "time", width: 100, mono: true, color: muted },
                        { title: qsTr("ORIGINE"), role: "src", flex: 1, min: 120, mono: true },
                        { title: qsTr("DESTINAZIONE"), role: "dst", flex: 1, min: 120, mono: true },
                        { title: qsTr("PROTOCOLLO"), role: "protocol", width: 112, strong: true, color: protoColor },
                        { title: qsTr("LUNGH."), role: "length", width: 64, mono: true, align: "right", color: muted },
                        { title: qsTr("INFO"), role: "info", flex: 2.4, min: 200, color: infoColor }
                    ] : [
                        { title: qsTr("N."), role: "no", width: 54, mono: true, align: "right", color: muted },
                        { title: qsTr("ORIGINE"), role: "src", flex: 1, min: 100, mono: true },
                        { title: qsTr("DESTINAZIONE"), role: "dst", flex: 1, min: 100, mono: true },
                        { title: qsTr("PROTOCOLLO"), role: "protocol", width: 100, strong: true, color: protoColor },
                        { title: qsTr("INFO"), role: "info", flex: 2, min: 160, color: infoColor }
                    ]
                    onContextRequested: function(row, x, y) {
                        packetMenu.row = row
                        packetMenu.item = root.cap.packets.get(row)
                        packetMenu.popup()
                    }
                }

                Rectangle {
                    id: handle
                    y: table.height
                    width: parent.width
                    height: 10
                    color: "transparent"
                    Rectangle {
                        anchors.centerIn: parent
                        width: 44; height: 4; radius: 2
                        color: handleArea.containsMouse || handleArea.pressed ? root.c.accent : root.c.borderStrong
                    }
                    MouseArea {
                        id: handleArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.SizeVerCursor
                        onPositionChanged: function(mouse) {
                            if (!pressed) return
                            var y = handle.mapToItem(split, 0, mouse.y).y
                            root.share = Math.max(0.2, Math.min(0.8, y / Math.max(1, split.height)))
                        }
                    }
                }

                Item {
                    id: detailArea
                    y: handle.y + handle.height
                    width: parent.width
                    height: parent.height - y
                    // 16 byte per riga, con i caratteri: ~72 colonne a larghezza fissa
                    readonly property bool compactHex: width < 1100
                    readonly property int hexWidth: compactHex ? 500 : Math.min(580, Math.max(545, width * 0.46))

                    // livelli del pacchetto
                    Rectangle {
                        id: treeBox
                        width: parent.width - detailArea.hexWidth - 10
                        height: parent.height
                        radius: 10
                        color: root.c.surface2
                        border.color: root.c.border
                        ListView {
                            id: tree
                            objectName: "captureTree"
                            anchors.fill: parent
                            anchors.margins: 6
                            clip: true
                            model: root.treeRows
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: AppScrollBar {}
                            delegate: Rectangle {
                                id: treeRow
                                required property var modelData
                                required property int index
                                width: tree.width
                                height: 22
                                radius: 4
                                color: index === root.treeIndex ? root.c.selection : rowArea.containsMouse ? root.c.hover : "transparent"
                                Icon {
                                    id: chevron
                                    visible: treeRow.modelData.kind === "layer"
                                    x: 2
                                    anchors.verticalCenter: parent.verticalCenter
                                    name: treeRow.modelData.open ? "" : ""
                                    size: 16
                                    color: root.c.textMuted
                                }
                                Text {
                                    x: treeRow.modelData.kind === "layer" ? 20 : 28
                                    width: parent.width - x - 6
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: treeRow.modelData.text
                                    color: treeRow.modelData.kind === "layer" ? root.c.text : root.c.textMuted
                                    font.pixelSize: 12
                                    font.weight: treeRow.modelData.kind === "layer" ? Font.DemiBold : Font.Normal
                                    font.family: treeRow.modelData.kind === "layer" ? theme.sans : theme.mono
                                    elide: Text.ElideRight
                                }
                                MouseArea {
                                    id: rowArea
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                                    onClicked: function(mouse) {
                                        var r = treeRow.modelData
                                        if (mouse.button === Qt.RightButton) {
                                            backend.copyText(r.text)
                                            return
                                        }
                                        if (r.kind === "layer" && mouse.x < 22) { root.toggleLayer(r.layer, r.open); return }
                                        root.treeIndex = treeRow.index
                                        root.hlStart = r.start
                                        root.hlLength = r.length
                                    }
                                    onDoubleClicked: {
                                        var r = treeRow.modelData
                                        if (r.kind === "layer") root.toggleLayer(r.layer, r.open)
                                    }
                                }
                            }
                        }
                        Text {
                            anchors.centerIn: parent
                            visible: tree.count === 0
                            width: parent.width - 40
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            text: qsTr("Scegli un pacchetto: qui compaiono i suoi livelli, dal collegamento al protocollo")
                            color: root.c.textFaint
                            font.pixelSize: 12
                        }
                    }

                    // esadecimale
                    Rectangle {
                        x: parent.width - width
                        width: detailArea.hexWidth
                        height: parent.height
                        radius: 10
                        color: root.c.surface2
                        border.color: root.c.border
                        Flickable {
                            id: hexView
                            anchors.fill: parent
                            anchors.margins: 8
                            clip: true
                            contentWidth: hexText.implicitWidth
                            contentHeight: hexText.implicitHeight
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: AppScrollBar {}
                            Text {
                                id: hexText
                                objectName: "captureHex"
                                textFormat: Text.RichText
                                font.family: theme.mono
                                font.pixelSize: detailArea.compactHex ? 11 : 12
                                color: root.c.text
                                text: root.cap.detailRevision >= 0 && root.cap.selectedNumber >= 0
                                      ? root.cap.hexHtml(root.hlStart, root.hlLength, root.c.selection, root.c.text, root.c.textFaint) : ""
                            }
                        }
                        Text {
                            anchors.centerIn: parent
                            visible: hexText.text.length === 0
                            text: qsTr("Byte del pacchetto")
                            color: root.c.textFaint
                            font.pixelSize: 12
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                text: qsTr("Clic destro su un pacchetto: filtri e copia. Clic su un campo: i suoi byte a destra. Il servizio indicato solo dalla porta è un'ipotesi.")
                color: root.c.textFaint
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }
        }
    }

    AppMenu {
        id: packetMenu
        property int row: -1
        property var item: ({})
        Action {
            text: qsTr("Filtra: questo dispositivo (%1)").arg(packetMenu.item.srcIp || packetMenu.item.src || "")
            onTriggered: root.applyFilter(packetMenu.item.srcIp ? "ip.addr == " + packetMenu.item.srcIp
                                                                : "eth.addr == " + packetMenu.item.src)
        }
        Action {
            text: qsTr("Filtra: questa conversazione")
            enabled: !!packetMenu.item.srcIp && !!packetMenu.item.dstIp
            onTriggered: root.applyFilter("ip.addr == " + packetMenu.item.srcIp + " && ip.addr == " + packetMenu.item.dstIp)
        }
        Action {
            text: qsTr("Filtra: questo protocollo (%1)").arg(packetMenu.item.protocol || "")
            enabled: !!packetMenu.item.key
            onTriggered: root.applyFilter(packetMenu.item.key)
        }
        Action {
            text: qsTr("Copia la riga")
            onTriggered: {
                var r = packetMenu.item
                backend.copyText([r.no, r.time, r.src, r.dst, r.protocol, r.length, r.info].join("\t"))
            }
        }
    }
    FileDialog {
        id: openDialog
        title: qsTr("Apri una cattura")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Catture (*.pcap *.pcapng *.cap)"), qsTr("Tutti i file (*)")]
        onAccepted: root.cap.openFile(selectedFile)
    }
    FileDialog {
        id: saveDialog
        title: qsTr("Salva la cattura")
        fileMode: FileDialog.SaveFile
        nameFilters: ["PCAP (*.pcap)", "PCAPNG (*.pcapng)"]
        defaultSuffix: "pcap"
        onAccepted: root.cap.saveFile(selectedFile)
    }
}
