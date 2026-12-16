import QtQuick

// 7.29 (Liquid Glass): la pillola di vetro della scelta attiva, condivisa da barra laterale,
// controlli a segmenti e filtri. Solo rettangoli e sfumature: va anche con il disegno software
// (Windows 10 senza GPU). Con la trasparenza di Windows spenta resta il colore pieno.
Rectangle {
    id: glass
    property bool raised: false
    readonly property var c: theme.c
    readonly property bool plain: theme.plainGlass
    radius: height / 2
    color: c.selection
    border.color: plain ? c.inputBorder
                        : raised ? (theme.dark ? "#667be3dc" : "#7057a69f")
                                 : (theme.dark ? "#3949cfc5" : "#414caaa2")
    gradient: plain ? null : sheen
    Gradient {
        id: sheen
        GradientStop { position: 0; color: Qt.tint(glass.c.selection, glass.raised ?
                        (theme.dark ? "#3461dad1" : "#acffffff") : (theme.dark ? "#1461dad1" : "#55ffffff")) }
        GradientStop { position: 1; color: glass.c.selection }
    }
    // riflesso interno sul bordo
    Rectangle {
        visible: !glass.plain
        anchors.fill: parent
        anchors.margins: 1
        color: "transparent"
        radius: Math.max(0, parent.radius - 1)
        border.color: theme.dark ? (glass.raised ? "#1dffffff" : "#09ffffff") : "#99ffffff"
    }
}
