import QtQuick
import QtQuick.Controls.Basic

// Campo di testo con etichetta piccola sopra (opzionale)
Column {
    id: root
    property string label: ""
    property alias text: field.text
    property alias placeholder: field.placeholderText
    property alias validator: field.validator
    property alias field: field
    property bool mono: false
    property bool error: false
    property string suffix: ""
    property int fieldWidth: 120
    property string value: ""
    onValueChanged: if (field.text !== value) field.text = value
    Component.onCompleted: if (value.length) field.text = value
    readonly property var c: theme.c
    signal edited()
    signal accepted()
    spacing: 4
    opacity: enabled ? 1 : 0.45

    Text {
        visible: root.label.length > 0
        text: root.label
        color: root.c.textMuted
        font.pixelSize: 11
        font.weight: Font.Medium
    }
    TextField {
        id: field
        width: root.fieldWidth
        implicitHeight: 32
        color: root.c.text
        placeholderTextColor: root.c.textFaint
        selectionColor: root.c.accent
        selectedTextColor: root.c.onAccent
        font.pixelSize: 13
        font.family: root.mono ? theme.mono : theme.sans
        leftPadding: 10
        rightPadding: suffixText.visible ? suffixText.width + 14 : 10
        selectByMouse: true
        onTextEdited: root.edited()
        onAccepted: root.accepted()
        background: Rectangle {
            radius: 6
            color: field.enabled ? root.c.input : root.c.surface2
            border.width: field.activeFocus ? 2 : 1
            border.color: root.error ? root.c.danger : field.activeFocus ? root.c.accent
                        // 7.18.4: il bordo e' l'unico segno del campo: almeno 3:1 sul fondo (inputBorder)
                        : field.hovered ? root.c.textMuted : root.c.inputBorder
        }
        Text {
            id: suffixText
            visible: root.suffix.length > 0
            text: root.suffix
            color: root.c.textFaint
            font.pixelSize: 12
            anchors.right: parent.right; anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}
