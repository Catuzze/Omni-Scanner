import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

OriginPopup {
    id: tools
    objectName: "fieldTools"
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    padding: 22
    width: Math.min(580, Overlay.overlay.width - 24)
    height: Math.min(col.implicitHeight + 44, Overlay.overlay.height - 24)
    readonly property var c: theme.c
    background: Rectangle { radius: 14; color: tools.c.surface; border.color: tools.c.border }
    Overlay.modal: Rectangle { color: "#99000000" }
    readonly property string mode: tabs.current
    readonly property var result: {
        const lang = backend.i18n.lang
        const data = mode === "number" ? [number.text, base.currentText, bits.currentText]
                   : mode === "address" ? [address.text, style.currentText, table.currentText]
                   : mode === "scale" ? [raw.text, gain.text, bias.text]
                   : mode === "compare" ? [ref.text, measured.text, ""]
                   : [code.text, protocol.currentText, radix.currentText]
        return backend.fieldCalculation(mode, data)
    }
    contentItem: Flickable {
        clip: true
        contentHeight: col.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        ColumnLayout {
            id: col
            width: parent.width - 10
            spacing: 16
            RowLayout {
                Layout.fillWidth: true
                Text { text: qsTr("Strumenti rapidi"); Layout.fillWidth: true; color: tools.c.text; font.pixelSize: 21; font.weight: Font.DemiBold }
                AppButton { text: qsTr("Chiudi"); compact: true; onClicked: tools.close() }
            }
            Segmented {
                id: tabs
                objectName: "toolTabs"
                options: ["number", "address", "scale", "compare", "error"]
                labels: [qsTr("Numeri"), qsTr("Indirizzi"), qsTr("Scala"), qsTr("Confronto"), qsTr("Errori")]
            }
            RowLayout {
                visible: tools.mode === "number"
                spacing: 12
                AppField { id: number; label: qsTr("Valore"); value: "255"; mono: true; fieldWidth: 236 }
                AppCombo { id: base; label: qsTr("Base"); model: ["DEC", "HEX", "BIN"]; fieldWidth: 112 }
                AppCombo { id: bits; label: "Bit"; model: ["16", "32", "64", "8"]; fieldWidth: 104 }
            }
            RowLayout {
                visible: tools.mode === "address"
                spacing: 12
                AppField { id: address; label: qsTr("Indirizzo"); value: "0"; fieldWidth: 120; mono: true }
                AppCombo { id: style; label: qsTr("Formato"); model: ["0-based", "1-based", "PLC"]; fieldWidth: 122 }
                AppCombo { id: table; label: qsTr("Tabella"); model: ["Holding Registers", "Input Registers", "Coils", "Discrete Inputs"]; fieldWidth: 202 }
            }
            RowLayout {
                visible: tools.mode === "scale"
                spacing: 12
                AppField { id: raw; label: qsTr("Grezzo"); value: "235"; fieldWidth: 160 }
                AppField { id: gain; label: qsTr("Scala"); value: "0.1"; fieldWidth: 150 }
                AppField { id: bias; label: "Offset"; value: "0"; fieldWidth: 150 }
            }
            RowLayout {
                visible: tools.mode === "compare"
                spacing: 12
                AppField { id: ref; label: qsTr("Riferimento"); value: "100"; fieldWidth: 220 }
                AppField { id: measured; label: qsTr("Misura"); value: "102"; fieldWidth: 220 }
            }
            RowLayout {
                visible: tools.mode === "error"
                spacing: 12
                AppField { id: code; label: qsTr("Codice"); value: "2"; fieldWidth: 112; mono: true }
                AppCombo { id: protocol; label: qsTr("Protocollo"); model: ["Modbus", "BACnet"]; fieldWidth: 170 }
                AppCombo { id: radix; label: qsTr("Base"); model: ["DEC", "HEX"]; fieldWidth: 120 }
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                color: tools.c.textMuted
                font.pixelSize: 12
                text: tools.mode === "number" ? qsTr("Interi con e senza segno. I negativi sono in complemento a due.")
                    : tools.mode === "address" ? qsTr("Lo stesso registro o bit nelle tre notazioni Modbus.")
                    : tools.mode === "scale" ? qsTr("Risultato = grezzo × scala + offset")
                    : tools.mode === "compare" ? qsTr("Misura meno riferimento. La percentuale usa il valore assoluto del riferimento.")
                    : qsTr("Eccezione Modbus oppure ErrorCode BACnet.")
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: tools.c.border }
            Text { Layout.fillWidth: true; visible: text.length > 0; wrapMode: Text.Wrap; text: tools.result.error; color: tools.c.danger; font.pixelSize: 13 }
            Repeater {
                model: tools.result.rows
                delegate: RowLayout {
                    Layout.fillWidth: true
                    Text { text: modelData.label; color: tools.c.textMuted; font.pixelSize: 12; Layout.preferredWidth: 108 }
                    Text { text: modelData.value; textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; color: tools.c.text; font.family: theme.mono; font.pixelSize: 14 }
                    AppButton { text: qsTr("Copia"); compact: true; onClicked: backend.copyText(modelData.value) }
                }
            }
        }
    }
}
