import QtQuick

Rectangle {
    id: root
    property string tone: "success"
    readonly property var c: theme.c
    function show(text, t) { label.text = text; tone = t || "success"; opacity = 1; timer.restart() }
    width: row.width + 28; height: 38; radius: 10
    color: c.surface; border.color: c.border
    opacity: 0
    visible: opacity > 0
    Behavior on opacity { NumberAnimation { duration: 180 } }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 8
        Icon { name: root.tone === "error" ? "\ue000" : root.tone === "warning" ? "\ue002" : "\ue86c"; size: 18
               color: root.tone === "error" ? root.c.danger : root.tone === "warning" ? root.c.warning : root.c.success }
        Text { id: label; color: root.c.text; font.pixelSize: 13; anchors.verticalCenter: parent.verticalCenter }
    }
    // 7.18.4: 2.2 s erano pochi per leggere, soprattutto un errore: 4 s, 8 s per gli errori, e con
    // il mouse sopra il messaggio resta. Per i lettori di schermo e' un avviso (AlertMessage)
    Accessible.role: Accessible.AlertMessage
    Accessible.name: label.text
    Timer { id: timer; interval: root.tone === "error" ? 8000 : 4000; onTriggered: if (!hover.hovered) root.opacity = 0 }
    HoverHandler { id: hover; onHoveredChanged: if (!hovered && root.opacity > 0) timer.restart() }
}
