import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

Item {
    id: root
    readonly property var c: theme.c
    property var toast: null
    property bool autoScroll: true

    function toneColor(tone) {
        return tone === "exc" ? c.danger : tone === "tx" ? c.accent : c.success
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Traffico bus")
            subtitle: qsTr("Messaggi Modbus inviati e ricevuti, byte per byte")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                tone: backend.busCapturing ? "success" : "neutral"
                pulse: backend.busCapturing
                text: backend.busCapturing ? qsTr("Cattura attiva · ") + backend.busFrames.count + qsTr(" frame")
                                           : qsTr("Cattura ferma")
            }
        }

        Card {
            cardKey: "bus/controls"
            cardLabel: qsTr("Cattura del bus")
            Layout.fillWidth: true
            padding: 16
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                AppButton {
                    variant: backend.busCapturing ? "dangerSoft" : "primary"
                    iconName: backend.busCapturing ? "" : ""
                    text: backend.busCapturing ? qsTr("Ferma cattura") : qsTr("Avvia cattura")
                    onClicked: backend.toggleBusCapture()
                    ToolTip.visible: hovered
                    ToolTip.delay: 600
                    ToolTip.text: qsTr("Con la cattura ferma il traffico non viene registrato e l'app non rallenta")
                }
                AppButton {
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Svuota")
                    enabled: backend.busFrames.count > 0
                    onClicked: backend.clearBus()
                }
                AppButton {
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Esporta CSV")
                    enabled: backend.busFrames.count > 0
                    onClicked: saveDialog.open()
                }
                AppSwitch {
                    text: qsTr("Scorrimento automatico")
                    checked: root.autoScroll
                    onToggled: root.autoScroll = checked
                }
                // la legenda prende lo spazio che resta e a 1180 px si accorcia con i puntini
                // (prima usciva dal bordo della scheda); intera nel suggerimento
                Text {
                    id: busLegend
                    objectName: "busLegend"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    horizontalAlignment: Text.AlignRight
                    elide: Text.ElideRight
                    text: qsTr("CLI = lato client  ·  SRV = server simulato  ·  TX inviato / RX ricevuto")
                    color: root.c.textMuted
                    font.pixelSize: 11
                    font.family: theme.mono
                    HoverHandler { id: legendHover }
                    ToolTip.visible: legendHover.hovered && busLegend.truncated
                    ToolTip.delay: 400
                    ToolTip.text: busLegend.text
                }
            }
        }

        Card {
            cardKey: "bus/table"
            cardLabel: qsTr("Frame del bus")
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 12
            DataTable {
                settingsKey: "Bus/0"
                id: busTable
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: backend.busFrames
                rowHeight: 30
                emptyIcon: ""
                emptyTitle: backend.busCapturing ? qsTr("Cattura attiva") : qsTr("Nessun messaggio")
                emptyText: backend.busCapturing
                    ? qsTr("Ancora nessun messaggio: qui compaiono richieste e risposte.")
                    : qsTr("Avvia la cattura: richieste e risposte di Lettura, Scansione e Monitor vengono registrate.")
                columns: [
                    { title: qsTr("ORA"), role: "time", width: 86, mono: true,
                      color: function(v) { return root.c.textMuted } },
                    { title: qsTr("ORIGINE"), role: "src", width: 76, mono: true,
                      color: function(v) { return root.c.textMuted } },
                    { title: qsTr("DIR"), role: "dir", width: 56, mono: true, strong: true,
                      color: function(v, row) { return root.toneColor(row.tone) } },
                    { title: qsTr("BYTE"), role: "bytes", width: 60, mono: true, align: "right",
                      color: function(v) { return root.c.textMuted } },
                    { title: qsTr("DESCRIZIONE"), role: "info", width: 230,
                      color: function(v, row) { return row.tone === "exc" ? root.c.danger : root.c.text } },
                    { title: qsTr("FRAME"), role: "hex", flex: 1, min: 220, mono: true,
                      color: function(v, row) { return root.toneColor(row.tone) } }
                ]
                onContextRequested: function(row, x, y) { busMenu.row = row; busMenu.popup() }
            }
        }
        Card {
            id: details
            objectName: "busDetails"
            shown: busTable.currentRow >= 0 && busTable.currentRow < backend.busFrames.count
            Layout.fillWidth: true
            padding: 12
            readonly property var decoded: {
                backend.i18n.lang
                return shown ? backend.frameDetail(backend.busFrames.get(busTable.currentRow).hex || "") : ({title:"", fields:[]})
            }
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: details.decoded.title
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: root.c.text
                    wrapMode: Text.WordWrap
                }
                AppButton {
                    variant: "ghost"; compact: true; iconName: "\ue5cd"
                    accessibleName: qsTr("Chiudi")
                    onClicked: busTable.currentRow = -1
                }
            }
            ListView {
                Layout.fillWidth: true
                implicitHeight: 86
                orientation: ListView.Horizontal
                clip: true
                spacing: 8
                model: details.decoded.fields
                ScrollBar.horizontal: AppScrollBar {}
                delegate: Rectangle {
                    required property var modelData
                    height: 76
                    width: Math.max(134, (ListView.view.width + 8) / Math.max(1, ListView.view.count) - 8)
                    radius: 10
                    color: modelData.tone ? root.c[modelData.tone + "Soft"] : root.c.surface2
                    Column {
                        x: 12
                        width: parent.width - 24
                        anchors.verticalCenter: parent.verticalCenter
                        Text { text: modelData.label; font.pixelSize: 12; color: root.c.textMuted }
                        Text {
                            width: parent.width
                            text: modelData.hex
                            elide: Text.ElideRight
                            font.pixelSize: 17; font.family: theme.mono; font.weight: Font.DemiBold
                            color: modelData.tone ? root.c[modelData.tone] : root.c.text
                            HoverHandler { id: hexHover }
                            ToolTip.visible: truncated && hexHover.hovered
                            ToolTip.text: text
                        }
                        Text { text: modelData.value; font.pixelSize: 12; color: root.c.text }
                    }
                }
            }
        }
    }

    // Lo scorrimento automatico va tenuto sull'ultima riga solo se l'utente
    // non si è spostato a mano indietro a guardare un frame.
    Connections {
        target: backend.busFrames
        function onModelReset() { busTable.currentRow = -1 }
        function onRowsRemoved(parent, first, last) {
            if (first === 0) busTable.currentRow = Math.max(-1, busTable.currentRow - last - 1)
        }
        function onCountChanged() {
            // con la tabella ordinata (clic sull'intestazione) i frame nuovi non sono in fondo
            if (root.autoScroll && !busTable.sorted && busTable.view.count > 0)
                busTable.view.positionViewAtEnd()
        }
    }

    AppMenu {
        id: busMenu
        property int row: -1
        Action { text: qsTr("Copia riga"); onTriggered: backend.copyText(backend.busFrameAsText(busMenu.row)) }
        Action { text: qsTr("Copia messaggio (hex)"); onTriggered: backend.copyText(backend.busFrames.get(busMenu.row).hex) }
    }

    FileDialog {
        id: saveDialog
        title: qsTr("Esporta la cattura in CSV")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File CSV (*.csv)")]
        defaultSuffix: "csv"
        onAccepted: backend.exportBusCsv(selectedFile)
    }
}
