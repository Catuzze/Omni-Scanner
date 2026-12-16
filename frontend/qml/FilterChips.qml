import QtQuick

// Ricontrollo della 7.18.2 (RI-05): i filtri a pillole del Log (sezione e livello). Prima solo
// col mouse; ora il gruppo e' una fermata del Tab, frecce, Home e Fine cambiano la scelta (subito,
// come il clic), l'anello del focus si vede, e nome, ruolo e scelta valgono anche per le
// tecnologie assistive. options = [[valore, testo], ...].
Item {
    id: root
    property var options: []
    property string current: ""
    property string accessibleName: ""
    readonly property var c: theme.c
    signal picked(string value)
    implicitWidth: row.width
    implicitHeight: row.height
    width: implicitWidth
    height: implicitHeight

    function textOf(value) {
        for (var i = 0; i < options.length; i++) if (options[i][0] === value) return options[i][1]
        return ""
    }
    function step(delta) {
        var i = -1
        for (var k = 0; k < options.length; k++) if (options[k][0] === current) i = k
        var next = Math.max(0, Math.min(options.length - 1, (i < 0 ? 0 : i) + delta))
        if (options[next][0] !== current) picked(options[next][0])
    }

    activeFocusOnTab: visible && options.length > 1
    Accessible.role: Accessible.PageTabList
    Accessible.name: accessibleName + ": " + textOf(current)
    Accessible.focusable: true
    Keys.onLeftPressed: step(-1)
    Keys.onRightPressed: step(1)
    Keys.onUpPressed: step(-1)
    Keys.onDownPressed: step(1)
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Home) { step(-options.length); event.accepted = true }
        else if (event.key === Qt.Key_End) { step(options.length); event.accepted = true }
    }

    Row {
        id: row
        spacing: 4
        Repeater {
            model: root.options
            delegate: Rectangle {
                readonly property bool active: root.current === modelData[0]
                height: 24; radius: 12
                width: chip.width + 20
                color: active ? root.c.accentSoft : chipArea.containsMouse ? root.c.hover : "transparent"
                Accessible.role: Accessible.PageTab
                Accessible.name: modelData[1]
                Accessible.checkable: true
                Accessible.checked: active
                Text { id: chip; anchors.centerIn: parent; text: modelData[1]; font.pixelSize: 12; font.weight: Font.Medium
                       color: active ? root.c.accent : root.c.textMuted }
                MouseArea { id: chipArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: root.picked(modelData[0]) }
            }
        }
    }
    FocusRing { radius: 12 }
}
