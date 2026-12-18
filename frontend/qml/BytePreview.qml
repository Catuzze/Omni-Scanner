import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

ColumnLayout {
    id: preview
    objectName: "bytePreview"
    // Mantieni gli stessi pulsanti (e il focus) durante la lettura continua.
    readonly property var orders: backend.orderPreview
    readonly property var words: backend.byteWords
    readonly property var c: theme.c
    readonly property bool wideValue: words.length === 4
    signal picked(string order)
    spacing: 9

    function tint(word) {
        return [c.accent, c.info, theme.dark ? "#c1abff" : "#6950a3", c.warning][word]
    }

    GridLayout {
        Layout.fillWidth: true
        columns: 2
        columnSpacing: 8
        rowSpacing: 6
        uniformCellWidths: true
        Repeater {
            model: preview.words.length
            delegate: Rectangle {
                id: word
                required property int index
                readonly property var modelData: preview.words[index] || { address: "", hex: "" }
                readonly property color ink: preview.tint(index)
                Layout.fillWidth: true
                implicitHeight: 82
                radius: 11
                color: Qt.tint(preview.c.surface, Qt.rgba(ink.r, ink.g, ink.b, 0.11))
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 7
                    text: word.modelData.address
                    color: word.ink
                    font.pixelSize: 11; font.weight: Font.DemiBold
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 27; spacing: 5
                    Repeater {
                        model: 2
                        Column {
                            required property int index
                            spacing: 3
                            Rectangle {
                                width: Math.min(47, (word.width - 14) / 2)
                                height: 29; radius: 7; color: preview.c.surface
                                Text {
                                    anchors.centerIn: parent
                                    text: word.modelData.hex.slice(index * 2, index * 2 + 2)
                                    font.family: theme.mono; font.pixelSize: 17; font.weight: Font.DemiBold
                                    color: preview.c.text
                                }
                            }
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: "ABCDEFGH"[word.index * 2 + index]
                                color: word.ink
                                font.family: theme.mono; font.pixelSize: 12; font.weight: Font.Bold
                            }
                        }
                    }
                }
            }
        }
    }

    Text {
        text: qsTr("Ordine dei byte")
        font.pixelSize: 13; font.weight: Font.DemiBold; color: preview.c.text
    }
    Repeater {
        model: preview.orders.length
        delegate: Button {
            id: choice
            required property int index
            readonly property var modelData: preview.orders[index] || { order: "", sequence: "", value: "", active: false }
            objectName: "byteOrder_" + modelData.order
            Layout.fillWidth: true
            hoverEnabled: true
            Accessible.name: modelData.order + " · " + modelData.sequence + " · " + modelData.value
            Accessible.checked: modelData.active
            padding: 6
            background: Rectangle {
                radius: 8
                color: choice.modelData.active ? preview.c.accentSoft : choice.hovered ? preview.c.hover : preview.c.surface2
                border.color: choice.modelData.active ? preview.c.accent : "transparent"
                FocusRing { shown: choice.visualFocus }
            }
            contentItem: GridLayout {
                columns: preview.wideValue || choice.width < 242 || number.implicitWidth + sequence.implicitWidth + 26 > choice.width ? 1 : 2
                rowSpacing: 4
                Row {
                    id: sequence
                    spacing: 2
                    Repeater {
                        model: choice.modelData.sequence.split("")
                        Rectangle {
                            required property string modelData
                            readonly property color ink: preview.tint(Math.floor("ABCDEFGH".indexOf(modelData) / 2))
                            width: preview.wideValue ? 17 : 19
                            height: 22; radius: 5
                            color: Qt.rgba(ink.r, ink.g, ink.b, 0.13)
                            Text {
                                anchors.centerIn: parent
                                text: parent.modelData; color: parent.ink
                                font.family: theme.mono; font.pixelSize: 12; font.weight: Font.Bold
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        visible: preview.wideValue
                        text: choice.modelData.order
                        color: preview.c.textMuted; font.pixelSize: 11
                    }
                    Text {
                        id: number
                        text: choice.modelData.value
                        color: preview.c.text
                        font.family: theme.mono; font.pixelSize: 13
                        horizontalAlignment: Text.AlignRight
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.WrapAnywhere
                    }
                }
            }
            onClicked: preview.picked(modelData.order)
        }
    }
}
