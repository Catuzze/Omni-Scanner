import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    property int row: -1
    property var rowData: ({})
    property bool busy: false
    property string error: ""
    readonly property var c: theme.c
    readonly property var f: backend.readerFields
    readonly property bool coil: dlg.target.regtype === "Coils"
    property string kind: "Raw"
    // 7.18.2 (BS-01): il destinatario fissato all'apertura (connessione, slave, tabella, offset).
    // La scrittura va solo li'; se intanto cambiano connessione o lettura in tabella, non parte
    property var target: ({})
    readonly property string refusal: {
        backend.readerOrigin; backend.readerSnapshotState; backend.readerPaused; backend.connected
        return dlg.target && dlg.target.offset !== undefined ? backend.writeRefusal(dlg.target)
                                                             : (dlg.target.reason || "")
    }

    property var snapshot: []
    readonly property var diff: backend.writeComparison(snapshot, kind, valueField.text, f.order)
    function openFor(r) {
        snapshot = backend.writeSnapshot(r)
        row = r
        target = backend.writeTarget(r)
        rowData = backend.registers.get(r)
        kind = f.kind
        kindCombo.select(kind)
        error = ""
        busy = false
        // 7.18.1: il valore pieno, non quello arrotondato della tabella (231.205597, non
        // 231.21): confermando senza toccarlo non si scrive un valore diverso
        valueField.text = coil ? (rowData.decimal === "1" ? "1" : "0")
                        : (kind === "Raw" ? rowData.int16 : (rowData.interpretedFull || ""))
        open()
        valueField.field.forceActiveFocus()
        valueField.field.selectAll()
    }
    function submit() {
        if (refusal.length) { error = refusal; return }
        busy = true; error = ""
        backend.writeValueTo(target, valueField.text, kind)
    }

    anchors.centerIn: Overlay.overlay
    modal: true
    // RI-01: mentre scrive il dialogo resta aperto fino all'esito (come Scrivi FC06): l'esito
    // non finisce in un dialogo riaperto per un'altra riga
    closePolicy: busy ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
    width: 524
    padding: 22
    background: GlassPanel { radius: 14; border.color: dlg.c.border }
    Overlay.modal: Rectangle { color: "#80000000" }

    Connections {
        target: backend
        function onWriteFinished(ok, message) {
            if (!dlg.visible || !dlg.busy) return
            dlg.busy = false
            if (ok) dlg.close(); else dlg.error = message
        }
    }

    ColumnLayout {
        width: parent.width
        spacing: 16
        RowLayout {
            spacing: 10
            Rectangle { width: 36; height: 36; radius: 9; color: dlg.c.accentSoft
                Icon { anchors.centerIn: parent; name: "\ue3c9"; size: 19; color: dlg.c.accent } }
            Column {
                Layout.fillWidth: true
                spacing: 2
                Text { text: qsTr("Scrivi ") + (dlg.coil ? "coil" : "registro") + " " + (dlg.rowData.address || ""); color: dlg.c.text; font.pixelSize: 16; font.weight: Font.Bold }
                Text { text: qsTr("Slave ") + dlg.target.slave + " · " + dlg.target.regtype + qsTr(" · offset ") + dlg.target.offset; color: dlg.c.textMuted; font.pixelSize: 12 }
                // il dispositivo che riceve la scrittura, per esteso
                Text { objectName: "writeTargetEndpoint"; text: qsTr("Su %1").arg(dlg.target.endpoint || "—"); color: dlg.c.textMuted; font.pixelSize: 12; font.family: theme.mono }
            }
            AppButton { variant: "ghost"; compact: true; iconName: "\ue5cd"; accessibleName: qsTr("Chiudi"); enabled: !dlg.busy; onClicked: dlg.close() }
        }

        Rectangle {
            Layout.fillWidth: true
            visible: dlg.coil
            height: 44; radius: 8
            color: dlg.c.surface2
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                // "letto alle", non "attuale": e' il valore dell'ultima lettura, con la sua ora
                Text { text: qsTr("Letto alle %1").arg(dlg.target.at || "—"); color: dlg.c.textMuted; font.pixelSize: 12; Layout.fillWidth: true }
                Text { text: dlg.coil ? (dlg.rowData.decimal === "1" ? qsTr("ON") : qsTr("OFF"))
                             : (dlg.kind === "Raw" ? dlg.rowData.decimal + "  (" + dlg.rowData.hex + ")" : (dlg.rowData.interpretedFull || "—"))
                       color: dlg.c.text; font.family: theme.mono; font.pixelSize: 13; font.weight: Font.DemiBold }
            }
        }

        RowLayout {
            visible: !dlg.coil
            Layout.fillWidth: true
            spacing: 12
            Repeater {
                model: 2
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 220
                    implicitHeight: 82
                    radius: 12
                    color: index ? dlg.c.accentSoft : dlg.c.surface2
                    Column {
                        x: 14
                        width: parent.width - 28
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 3
                        Text {
                            text: index ? qsTr("Valore da inviare") : qsTr("Letto alle %1").arg(dlg.target.at || "—")
                            color: index ? dlg.c.accent : dlg.c.textMuted
                            font.pixelSize: 12
                        }
                        Text {
                            width: parent.width
                            text: index ? dlg.diff.after : dlg.diff.before
                            textFormat: Text.PlainText
                            font.pixelSize: 23
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: 12
                            elide: Text.ElideRight
                            font.family: theme.mono
                            font.weight: Font.DemiBold
                            color: index ? dlg.c.accent : dlg.c.text
                            HoverHandler { id: hover }
                            ToolTip.visible: truncated && hover.hovered
                            ToolTip.text: text
                        }
                    }
                }
            }
        }
        RowLayout {
            spacing: 12
            visible: !dlg.coil
            AppCombo { id: kindCombo; label: qsTr("Tipo"); fieldWidth: 120; model: ["Raw", "INT32", "UINT32", "FLOAT32", "INT64", "UINT64", "FLOAT64", "ASCII"]
                       onActivated: function(v) { dlg.kind = v } }
            AppField { id: valueField; objectName: "writeValue"; label: dlg.kind === "Raw" ? qsTr("Nuovo valore (INT16 / UINT16 / 0x…)") : qsTr("Nuovo valore")
                       Layout.fillWidth: true; fieldWidth: 250; mono: true; error: dlg.error.length > 0
                       onAccepted: if (!dlg.busy && dlg.refusal.length === 0) dlg.submit() }
        }
        RowLayout {
            visible: dlg.coil
            spacing: 10
            Repeater {
                model: [["0", "OFF"], ["1", "ON"]]
                delegate: Rectangle {
                    readonly property bool active: valueField.text === modelData[0]
                    Layout.fillWidth: true
                    height: 52; radius: 10
                    color: active ? (modelData[0] === "1" ? dlg.c.successSoft : dlg.c.surface2) : dlg.c.surface
                    border.width: active ? 2 : 1
                    border.color: active ? (modelData[0] === "1" ? dlg.c.success : dlg.c.borderStrong) : dlg.c.border
                    Text { anchors.centerIn: parent; text: modelData[1]; font.pixelSize: 16; font.weight: Font.Bold; font.family: theme.mono
                           color: active ? (modelData[0] === "1" ? dlg.c.success : dlg.c.text) : dlg.c.textMuted }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: valueField.text = modelData[0] }
                }
            }
        }

        ColumnLayout {
            visible: !dlg.coil
            Layout.fillWidth: true
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: dlg.diff.error || (qsTr("Registri da scrivere:  ") + dlg.diff.rows.length
                          + (dlg.kind !== "Raw" && dlg.kind !== "ASCII" ? qsTr("   (ordine ") + dlg.f.order + ")" : ""))
                    color: dlg.diff.error ? dlg.c.warning : dlg.c.text
                    font.pixelSize: 12
                    wrapMode: Text.WrapAnywhere
                }
                Text {
                    text: dlg.diff.delta ? "Δ " + dlg.diff.delta : ""
                    color: dlg.c.accent
                    font.family: theme.mono
                    font.pixelSize: 12
                }
            }
            ListView {
                objectName: "writeChanges"
                Layout.fillWidth: true
                implicitHeight: Math.min(count, 3) * 34
                clip: true
                model: dlg.diff.rows
                spacing: 4
                ScrollBar.vertical: AppScrollBar {}
                delegate: Rectangle {
                    width: ListView.view.width - 10
                    height: 30
                    radius: 8
                    color: dlg.c.surface2
                    readonly property bool changed: modelData.old !== modelData.new
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        Text { text: "HR " + (dlg.target.offset + index); font.family: theme.mono; color: dlg.c.text; Layout.preferredWidth: 90 }
                        Text { text: modelData.old; font.family: theme.mono; color: dlg.c.textMuted }
                        Icon { name: "\ue5c8"; size: 17; color: dlg.c.textMuted; Layout.leftMargin: 10; Layout.rightMargin: 10 }
                        Text { text: modelData.new; font.family: theme.mono; color: changed ? dlg.c.accent : dlg.c.textMuted; Layout.fillWidth: true }
                        Text {
                            text: modelData.old === "—" ? qsTr("Non letto") : changed ? qsTr("Cambia") : qsTr("Invariato")
                            font.pixelSize: 12
                            color: changed ? dlg.c.accent : dlg.c.textMuted
                        }
                    }
                }
            }
        }
        Text { objectName: "writeRefusal"; Layout.fillWidth: true; visible: dlg.refusal.length > 0 && dlg.error !== dlg.refusal
               text: dlg.refusal; color: dlg.c.warning; font.pixelSize: 12; wrapMode: Text.WordWrap }
        Text { Layout.fillWidth: true; visible: dlg.error.length > 0; text: dlg.error; color: dlg.c.danger; font.pixelSize: 12; wrapMode: Text.WordWrap }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Text { text: qsTr("Invio per confermare · Esc per annullare"); color: dlg.c.textFaint; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideRight }
            AppButton { text: qsTr("Annulla"); enabled: !dlg.busy; onClicked: dlg.close() }
            AppButton { objectName: "writeConfirm"; variant: "primary"; iconName: "\ue3c9"; text: dlg.busy ? qsTr("Scrittura…") : qsTr("Scrivi")
                        enabled: !dlg.busy && dlg.refusal.length === 0; onClicked: dlg.submit() }
        }
    }
}
