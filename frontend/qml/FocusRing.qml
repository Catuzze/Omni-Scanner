import QtQuick

// 7.18.2 (BS-10): l'anello del focus da tastiera, come quello di AppButton, per gli elementi
// fatti a mano (voci della barra laterale, controlli a segmenti). `shown`: quando si vede.
Rectangle {
    property bool shown: parent ? parent.activeFocus : false
    anchors.fill: parent
    anchors.margins: -2
    radius: (parent && parent.radius !== undefined ? parent.radius : 8) + 2
    color: "transparent"
    border.width: 2
    border.color: theme.c.accent
    opacity: 0.6
    visible: shown
    z: 10
}
