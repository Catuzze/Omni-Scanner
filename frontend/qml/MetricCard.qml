import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Rectangle {
    id: root
    property string icon: ""
    property string caption: ""
    property string value: ""
    property string detail: ""
    property color accent: theme.c.accent
    readonly property var c: theme.c
    // 7.21: stretta (quattro in fila a 1180 px) margini e icona piu' piccoli, e i testi che non ci
    // stanno finiscono con i puntini (prima uscivano dal bordo: "Dispositivi che trasmetton");
    // passando sopra si leggono interi
    readonly property bool narrow: width < 240
    color: c.surface
    radius: 16
    border.color: c.cardBorder
    implicitHeight: 104
    HoverHandler { id: hover }
    ToolTip.visible: hover.hovered && (captionText.truncated || detailText.truncated)
    ToolTip.delay: 400
    ToolTip.text: root.caption + (root.detail.length ? "\n" + root.detail : "")
    RowLayout {
        anchors.fill: parent
        anchors.margins: root.narrow ? 14 : 18
        spacing: root.narrow ? 10 : 14
        Rectangle {
            width: root.narrow ? 34 : 40; height: width; radius: 10
            color: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.14)
            Layout.alignment: Qt.AlignTop
            Icon { anchors.centerIn: parent; name: root.icon; size: root.narrow ? 19 : 21; color: root.accent }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 3
            Text { id: captionText; text: root.caption; color: root.c.textMuted; font.pixelSize: 12; font.weight: Font.Medium; elide: Text.ElideRight; Layout.fillWidth: true }
            Text { text: root.value; color: root.c.text; font.pixelSize: 22; font.weight: Font.Bold; elide: Text.ElideRight; Layout.fillWidth: true }
            Text { id: detailText; text: root.detail; color: root.c.textFaint; font.pixelSize: 11; visible: text.length > 0; elide: Text.ElideRight; Layout.fillWidth: true }
        }
    }
}
