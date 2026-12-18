import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

Item {
    id: root
    signal openReader(int slave)
    signal openDiagnosis()
    readonly property var c: theme.c
    readonly property int selectedSlave: table.currentRow >= 0 && table.currentRow < backend.devices.count
                                         ? backend.devices.get(table.currentRow).slave : -1
    function levelColor(level) {
        return level === "none" ? c.textFaint : level === "ok" ? c.success : level === "low" ? c.success : level === "mid" ? c.warning
             : level === "high" ? c.warning : c.danger         // 7.18.4: era un arancione fisso a 2.7:1 nel tema chiaro
    }

    Component.onCompleted: {
        var s = backend.setting("scan/start"); if (s) startField.text = s
        var e = backend.setting("scan/end"); if (e) endField.text = e
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Scansione slave")
            subtitle: qsTr("Trova i dispositivi presenti provando ogni ID dell'intervallo")
        }

        Card {
            cardKey: "scan/params"
            cardLabel: qsTr("Parametri di scansione")
            Layout.fillWidth: true
            padding: 16
            RowLayout {
                spacing: 12
                AppField { id: startField; label: qsTr("Da ID"); text: "1"; fieldWidth: 80; mono: true; validator: IntValidator { bottom: 0; top: 247 } }
                AppField { id: endField; label: qsTr("A ID"); text: "247"; fieldWidth: 80; mono: true; validator: IntValidator { bottom: 0; top: 247 } }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    working: backend.scanning
                    taskProgress: backend.scanTotal ? backend.scanDone / backend.scanTotal : 0
                    variant: backend.scanning ? "dangerSoft" : "primary"
                    iconName: backend.scanning ? "\ue047" : "\ue037"
                    text: backend.scanning ? qsTr("Ferma") : qsTr("Avvia scansione")
                    enabled: backend.connected
                    onClicked: {
                        backend.setSetting("scan/start", startField.text)
                        backend.setSetting("scan/end", endField.text)
                        backend.toggleScan(startField.text, endField.text)
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignBottom
                    Layout.leftMargin: 12
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: backend.scanTotal === 0 ? (backend.connected ? qsTr("Pronto") : qsTr("Non connesso"))
                                 : backend.scanning ? qsTr("ID ") + backend.scanDone + " / " + backend.scanTotal
                                 : qsTr("Completata: ") + backend.scanDone + qsTr(" ID interrogati")
                            color: root.c.textMuted; font.pixelSize: 12
                            Layout.fillWidth: true
                        }
                        Text { text: backend.scanFound + (backend.scanFound === 1 ? qsTr(" trovato") : qsTr(" trovati")); visible: backend.scanTotal > 0; color: root.c.success; font.pixelSize: 12; font.weight: Font.DemiBold }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 6; radius: 3
                        color: root.c.surface2
                        Rectangle {
                            height: parent.height; radius: 3
                            width: backend.scanTotal ? parent.width * backend.scanDone / backend.scanTotal : 0
                            color: root.c.accent
                            Behavior on width { NumberAnimation { duration: 120 } }
                        }
                    }
                }
            }
        }

        Card {
            id: mapCard
            objectName: "scanMap"
            shown: backend.scanTotal > 0
            Layout.fillWidth: true
            padding: 12
            property bool expanded: true
            readonly property var dataMap: backend.scanMap
            readonly property var labels: ({
                data: qsTr("Con dati"), exception: qsTr("Eccezione"), silent: qsTr("Senza risposta"),
                other: qsTr("Incerto"), pending: qsTr("Da interrogare")
            })
            RowLayout {
                Layout.fillWidth: true
                Text { text: qsTr("Mappa degli ID"); font.pixelSize: 15; font.weight: Font.DemiBold; color: root.c.text }
                Item { Layout.fillWidth: true }
                Repeater {
                    model: ["data", "exception", "other", "silent", "pending"]
                    Text {
                        visible: mapCard.dataMap.counts[modelData] > 0
                        Layout.leftMargin: 8
                        text: mapCard.labels[modelData] + "  " + mapCard.dataMap.counts[modelData]
                        font.pixelSize: 12
                        color: modelData === "data" ? root.c.accent : ["other","exception"].includes(modelData) ? root.c.warning : root.c.textMuted
                    }
                }
                AppButton {
                    compact: true
                    variant: "ghost"
                    iconName: mapCard.expanded ? "\ue316" : "\ue313"
                    accessibleName: mapCard.expanded ? qsTr("Comprimi") : qsTr("Espandi")
                    onClicked: mapCard.expanded = !mapCard.expanded
                }
            }
            GridView {
                id: ids
                visible: mapCard.expanded
                Layout.fillWidth: true
                readonly property int columns: Math.max(1, Math.min(16, Math.floor(width / 52)))
                cellWidth: width / columns
                cellHeight: 36
                implicitHeight: Math.min(root.height < 550 ? 2 : 4, Math.ceil(count / columns)) * cellHeight
                clip: true
                model: backend.scanTotal
                ScrollBar.vertical: AppScrollBar {}
                delegate: Rectangle {
                    required property int index
                    readonly property int slave: mapCard.dataMap.start + index
                    readonly property string status: mapCard.dataMap.states[index] || "pending"
                    readonly property bool ok: status === "data"
                    readonly property bool warn: status === "exception" || status === "other"
                    width: ids.cellWidth - 6
                    height: ids.cellHeight - 5
                    radius: 8
                    color: ok ? root.c.accentSoft : warn ? root.c.warningSoft : status === "pending" ? "transparent" : root.c.surface2
                    border.color: status === "pending" ? root.c.border : "transparent"
                    Accessible.name: slave + " · " + mapCard.labels[status]
                    HoverHandler { id: hover }
                    ToolTip.visible: hover.hovered
                    ToolTip.text: Accessible.name
                    Text {
                        anchors.centerIn: parent
                        text: (ok ? "✓ " : status === "exception" ? "! " : status === "other" ? "? " : "") + slave
                        font.family: theme.mono
                        font.pixelSize: 12
                        color: ok ? root.c.accent : warn ? root.c.warning : root.c.textMuted
                    }
                }
            }
        }

        Card {
            cardKey: "scan/devices"
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 16
            title: qsTr("Dispositivi trovati")
            subtitle: qsTr("Doppio clic: apre in Lettura. Clic destro: altre azioni")
            actions: [
                AppButton { compact: true; iconName: "\ue90d"; text: qsTr("Identifica"); enabled: root.selectedSlave >= 0 && backend.connected
                            onClicked: backend.identifyDevice(root.selectedSlave) },
                AppButton { compact: true; variant: "primary"; iconName: "\ue265"; text: qsTr("Apri in lettura"); enabled: root.selectedSlave >= 0
                            onClicked: root.openReader(root.selectedSlave) }
            ]
            DataTable {
                settingsKey: "Scan/0"
                id: table
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: backend.devices
                emptyIcon: "\uf04e"
                emptyTitle: backend.scanning ? qsTr("Scansione in corso") : qsTr("Nessun dispositivo")
                emptyText: backend.scanning ? qsTr("Gli ID che rispondono compaiono qui.")
                                            : qsTr("Imposta l'intervallo di ID. Di solito: TCP da 1 a 10 (molti dispositivi TCP ignorano l'ID), RTU da 1 a 247.")
                columns: [
                    { title: qsTr("SLAVE"), role: "slave", width: 90, mono: true, strong: true },
                    // "Online · ecc. 02": ha risposto con un'eccezione, e' vivo ma il registro 0 non si legge
                    // 7.18.4: lo spazio libero si divide fra le colonne (prima andava tutto a "Errori /
                    // richieste", che occupava mezza tabella per "0 / 1 (0%)")
                    { title: qsTr("STATO"), role: "status", flex: 1, min: 140, color: function(v, row) { return row.answer === "exception" ? root.c.warning : root.c.success } },
                    { title: qsTr("TEMPO DI RISPOSTA"), role: "response", flex: 1, min: 170, mono: true },
                    { title: qsTr("ERRORI / RICHIESTE"), role: "errorsText", flex: 1, min: 150, mono: true },
                    { title: qsTr("QUALITÀ"), role: "quality", flex: 1, min: 140, strong: true, color: function(v, row) { return root.levelColor(row.level) } }
                ]
                onActivated: function(row) { root.openReader(backend.devices.get(row).slave) }
                onContextRequested: function(row, x, y) { menu.row = row; menu.popup() }
            }
        }
    }

    // Etichette leggibili per le colonne numeriche (il modello tiene i numeri grezzi)
    Connections {
        target: backend.devices
        function onCountChanged() { if (table.currentRow >= backend.devices.count) table.currentRow = -1 }
    }

    AppMenu {
        id: menu
        property int row: -1
        Action { text: qsTr("Apri in Lettura registri"); onTriggered: root.openReader(backend.devices.get(menu.row).slave) }
        Action { text: qsTr("Identifica dispositivo (FC43)"); onTriggered: backend.identifyDevice(backend.devices.get(menu.row).slave) }
        Action { text: qsTr("Copia ID slave"); onTriggered: backend.copyText(String(backend.devices.get(menu.row).slave)) }
        Action { text: qsTr("Prova la linea su questi slave (Diagnosi)"); onTriggered: { backend.scanToDiagnosis(); root.openDiagnosis() } }
    }

    OriginPopup {
        id: infoDialog
        focus: true          // 7.18.4: senza, Esc non chiudeva il dialogo
        property int slave: 0
        property var info: ({})
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 440
        padding: 22
        background: GlassPanel { radius: 14; border.color: root.c.border }
        Overlay.modal: Rectangle { color: "#80000000" }
        ColumnLayout {
            width: parent.width
            spacing: 14
            RowLayout {
                spacing: 10
                Icon { name: "\ue90d"; size: 22; color: root.c.accent }
                Text { text: qsTr("Slave ") + infoDialog.slave; color: root.c.text; font.pixelSize: 16; font.weight: Font.Bold; Layout.fillWidth: true }
                AppButton { variant: "ghost"; compact: true; iconName: "\ue5cd"; accessibleName: qsTr("Chiudi"); onClicked: infoDialog.close() }
            }
            Repeater {
                model: Object.keys(infoDialog.info)
                delegate: RowLayout {
                    Layout.fillWidth: true
                    Text { text: qsTr(modelData); color: root.c.textMuted; font.pixelSize: 12; Layout.preferredWidth: 130 }
                    Text { text: infoDialog.info[modelData]; color: root.c.text; font.pixelSize: 13; font.family: theme.mono; Layout.fillWidth: true; wrapMode: Text.WrapAnywhere }
                }
            }
        }
    }
    Connections {
        target: backend
        function onDeviceInfoReady(slave, info) { infoDialog.slave = slave; infoDialog.info = info; infoDialog.open() }
    }
}
