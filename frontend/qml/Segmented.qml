import QtQuick

// Controllo a segmenti: options = ["TCP", "RTU"], current = testo selezionato.
// labels (7.0, facoltativo): i testi da mostrare, nella lingua scelta; options
// resta il valore che si confronta e si passa al backend.
Column {
    id: root
    property string label: ""
    property var options: []
    property var labels: []
    property string current: options.length ? options[0] : ""
    property bool mono: false
    property int segmentWidth: 0
    readonly property var c: theme.c
    signal picked(string value)
    function shown(value) {
        var i = options.indexOf(value)
        return i >= 0 && labels[i] !== undefined ? labels[i] : qsTr(String(value))
    }
    spacing: 4
    opacity: enabled ? 1 : 0.45

    Text {
        visible: root.label.length > 0
        text: root.label
        color: root.c.textMuted
        font.pixelSize: 11
        font.weight: Font.Medium
    }
    Rectangle {
        id: bar
        objectName: "segmentedBar"
        height: 32
        width: row.width + 6
        radius: 8
        color: root.c.surface2
        border.color: root.c.border
        // 7.18.2 (BS-10): una fermata del Tab per tutto il gruppo; frecce, Home e Fine cambiano la
        // scelta (subito, come il clic); l'anello si vede solo arrivando con la tastiera
        activeFocusOnTab: root.enabled && root.options.length > 1
        Accessible.role: Accessible.PageTabList
        Accessible.name: (root.label.length ? root.label + ": " : "") + root.shown(root.current)
        Accessible.focusable: true
        function step(delta) {
            var i = root.options.indexOf(root.current)
            var next = Math.max(0, Math.min(root.options.length - 1, (i < 0 ? 0 : i) + delta))
            if (root.options[next] !== root.current) { root.current = root.options[next]; root.picked(root.current) }
        }
        Keys.onLeftPressed: step(-1)
        Keys.onRightPressed: step(1)
        Keys.onUpPressed: step(-1)
        Keys.onDownPressed: step(1)
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Home) { step(-root.options.length); event.accepted = true }
            else if (event.key === Qt.Key_End) { step(root.options.length); event.accepted = true }
        }
        Rectangle {
            anchors.fill: parent; anchors.margins: -3; radius: 10
            color: "transparent"; border.width: 2; border.color: root.c.accent
            visible: bar.activeFocus; opacity: 0.6
        }
        // 7.29 (Tap Pill Glide): una sola pillola di vetro che scivola sotto la scelta
        // (posizione e larghezza), invece del segmento che cambia colore sul posto
        GlassPill {
            id: pill
            objectName: "segmentedPill"
            readonly property int activeIndex: root.options.indexOf(root.current)
            readonly property Item target: segments.count, activeIndex >= 0 ? segments.itemAt(activeIndex) : null
            property bool settled: false
            visible: target !== null
            raised: true
            radius: 6
            height: 26
            y: (bar.height - height) / 2
            x: target ? row.x + target.x : row.x
            width: target ? target.width : 0
            Behavior on x { enabled: pill.settled; NumberAnimation { duration: theme.reduceMotion ? 0 : 180; easing.type: Easing.OutCubic } }
            Behavior on width { enabled: pill.settled; NumberAnimation { duration: theme.reduceMotion ? 0 : 180; easing.type: Easing.OutCubic } }
            Component.onCompleted: Qt.callLater(function() { pill.settled = true })
        }
        Row {
            id: row
            x: 3; anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Repeater {
                id: segments
                model: root.options
                delegate: Rectangle {
                    readonly property bool active: modelData === root.current
                    width: root.segmentWidth > 0 ? root.segmentWidth : label.implicitWidth + 22
                    height: 26
                    radius: 6
                    color: !active && area.containsMouse ? root.c.hover : "transparent"
                    scale: area.pressed ? 0.96 : 1
                    Behavior on scale { NumberAnimation { duration: theme.reduceMotion ? 0 : 90 } }
                    Accessible.role: Accessible.PageTab
                    Accessible.name: label.text
                    Accessible.checkable: true
                    Accessible.checked: active
                    Text {
                        id: label
                        anchors.centerIn: parent
                        // il valore resta modelData; si mostra nella lingua scelta (i valori tecnici non hanno traduzione)
                        text: root.labels[index] !== undefined ? root.labels[index] : qsTr(String(modelData))
                        font.pixelSize: 12
                        font.weight: active ? Font.DemiBold : Font.Medium
                        font.family: root.mono ? theme.mono : theme.sans
                        color: active ? root.c.text : root.c.textMuted
                    }
                    MouseArea {
                        id: area
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: { root.current = modelData; root.picked(modelData) }
                    }
                }
            }
        }
    }
}
