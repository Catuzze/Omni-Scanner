import QtQuick
import QtQuick.Controls.Basic

ScrollBar {
    id: bar
    // 7.14.2: sempre un po' visibile (per esempio nella barra laterale, dove senza la barra non si
    // capiva che l'elenco delle pagine continua sotto)
    property bool alwaysShown: false
    minimumSize: 0.08
    contentItem: Rectangle {
        implicitWidth: 6; implicitHeight: 6
        radius: 3
        color: bar.pressed ? theme.c.textMuted : theme.c.borderStrong
        opacity: bar.active || bar.hovered ? 1 : bar.alwaysShown ? 0.7 : 0.0
        Behavior on opacity { NumberAnimation { duration: 200 } }
    }
    background: Item {}
}
