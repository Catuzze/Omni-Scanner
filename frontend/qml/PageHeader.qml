import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

RowLayout {
    id: root
    property string title: ""
    property string subtitle: ""
    default property alias trailing: trail.data
    spacing: 16
    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text { text: root.title; color: theme.c.text; font.pixelSize: 24; font.weight: Font.DemiBold
               elide: Text.ElideRight; Layout.fillWidth: true }
        // 7.21: una riga sola anche in una finestra stretta o in inglese (le pillole a destra non
        // la spingono su due righe); intera passando sopra
        Text {
            id: subtitleText
            text: root.subtitle; color: theme.c.textMuted; font.pixelSize: 13; visible: text.length > 0
            elide: Text.ElideRight; Layout.fillWidth: true
            HoverHandler { id: subtitleHover; enabled: subtitleText.truncated }
            ToolTip.visible: subtitleHover.hovered && subtitleText.truncated
            ToolTip.delay: 400
            ToolTip.text: root.subtitle
        }
    }
    Row { id: trail; spacing: 10; Layout.alignment: Qt.AlignVCenter }
}
