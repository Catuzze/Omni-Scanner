import QtQuick

// 7.29 (Liquid Glass): fondo di menu, tendine e pannelli a comparsa. Il fondo resta pieno
// (i contrasti dei testi non cambiano); il vetro e' una luce in alto e un riflesso sul bordo.
Rectangle {
    id: panel
    readonly property var c: theme.c
    readonly property bool plain: theme.plainGlass
    radius: 10
    color: c.surface
    border.color: c.border
    Rectangle {
        visible: !panel.plain
        anchors.fill: parent
        anchors.margins: 1
        radius: Math.max(0, panel.radius - 1)
        border.color: theme.dark ? "#14ffffff" : "#b3ffffff"
        gradient: Gradient {
            GradientStop { position: 0; color: theme.dark ? "#0dffffff" : "#66ffffff" }
            GradientStop { position: 0.35; color: "#00ffffff" }
        }
    }
}
