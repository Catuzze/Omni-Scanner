import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.21: una sola forma per l'errore di collegamento delle tre sezioni: testo intero su
// due righe al massimo (prima una riga con i puntini, il motivo si perdeva) e, se non
// ci sta, intero passando sopra. 7.22: in un file suo, la usano anche le finestre staccate
Rectangle {
    id: strip
    property string message: ""
    Layout.fillWidth: true
    implicitHeight: Math.max(34, stripText.implicitHeight + 16)
    color: theme.c.dangerSoft
    RowLayout {
        anchors.fill: parent; anchors.leftMargin: 20; anchors.rightMargin: 12
        spacing: 10
        Icon { name: ""; size: 17; color: theme.c.danger; Layout.alignment: Qt.AlignVCenter }
        Text {
            id: stripText
            text: strip.message
            textFormat: Text.PlainText
            color: theme.c.danger
            font.pixelSize: 12
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            HoverHandler { id: stripHover }
            ToolTip.visible: stripHover.hovered && stripText.truncated
            ToolTip.delay: 300
            ToolTip.text: strip.message
        }
    }
}
