import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Palette dei comandi (Ctrl+K): un solo posto da cui raggiungere tutto, senza
// ricordare dove sta il pulsante. L'id non può chiamarsi "palette": è già una
// proprietà dei Control di Qt e vincerebbe sulla nostra nella risoluzione.
OriginPopup {
    id: cmdPalette
    focus: true
    property var sourceCommands: []
    // Mantiene la priorità della sezione corrente e l'ordine interno di ogni gruppo.
    readonly property var commands: {
        const groups = new Map()
        for (const command of sourceCommands) {
            if (!groups.has(command.group)) groups.set(command.group, [])
            groups.get(command.group).push(command)
        }
        return [].concat(...groups.values())
    }

    function keysFor(hint) {
        if (!hint) return []
        // Il secondo + di Ctrl++ è il tasto, non un separatore.
        if (hint.endsWith("++")) return hint.slice(0, -2).split("+").concat("+")
        return hint.split("+")
    }

    readonly property var c: theme.c
    readonly property var matches: {
        var query = search.text.trim().toLowerCase()
        if (!query.length) return commands
        var out = []
        for (var i = 0; i < commands.length; i++) {
            var cmd = commands[i]
            // keywords: parole in piu' per la ricerca, che non si vedono (7.18.1: "zoom")
            var hay = (cmd.title + " " + (cmd.hint || "") + " " + (cmd.group || "") + " " + (cmd.keywords || "")).toLowerCase()
            if (hay.indexOf(query) >= 0) out.push(cmd)
        }
        return out
    }

    anchors.centerIn: Overlay.overlay
    modal: true
    width: 600
    padding: 0
    background: GlassPanel { radius: 20; border.color: cmdPalette.c.borderStrong }
    Overlay.modal: Rectangle { color: "#99000000" }

    onOpened: {
        search.text = ""
        list.currentIndex = 0
        search.forceActiveFocus()
    }

    function run(index) {
        var cmd = matches[index]
        if (!cmd) return
        cmdPalette.close()
        cmd.action()
    }

    ColumnLayout {
        width: parent.width
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.margins: 14
            spacing: 10
            Icon { name: ""; size: 20; color: cmdPalette.c.accent }
            TextField {
                id: search
                objectName: "commandSearch"
                Layout.fillWidth: true
                placeholderText: qsTr("Cerca un comando…")
                placeholderTextColor: cmdPalette.c.textFaint
                color: cmdPalette.c.text
                font.pixelSize: 15
                background: Item {}
                selectByMouse: true
                selectionColor: cmdPalette.c.accent
                selectedTextColor: cmdPalette.c.onAccent
                onTextChanged: list.currentIndex = 0
                Keys.onDownPressed: list.currentIndex = Math.min(list.count - 1, list.currentIndex + 1)
                Keys.onUpPressed: list.currentIndex = Math.max(0, list.currentIndex - 1)
                Keys.onReturnPressed: cmdPalette.run(list.currentIndex)
                Keys.onEscapePressed: cmdPalette.close()
            }
            Text {
                text: cmdPalette.matches.length + " / " + cmdPalette.commands.length
                color: cmdPalette.c.textFaint
                font.pixelSize: 11
                font.family: theme.mono
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: cmdPalette.c.border }

        ListView {
            id: list
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(Math.max(60, contentHeight), 360)
            Layout.margins: 8
            model: cmdPalette.matches
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar {}

            delegate: Item {
                id: entry
                required property int index
                required property var modelData
                readonly property bool active: index === list.currentIndex
                readonly property bool first: index === 0 || cmdPalette.matches[index - 1]?.group !== modelData.group
                width: list.width
                height: 40 + (first ? 32 : 0)
                Text {
                    visible: entry.first
                    text: entry.modelData.group || ""
                    font.capitalization: Font.AllUppercase
                    x: 14; y: 6
                    font.pixelSize: 11; font.letterSpacing: 1.2; font.weight: Font.DemiBold
                    color: cmdPalette.c.textMuted
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width; height: 40; radius: 11
                    color: entry.active ? cmdPalette.c.selection : entryArea.containsMouse ? cmdPalette.c.hover : "transparent"
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 14; anchors.rightMargin: 12
                        spacing: 12
                        Icon {
                            name: entry.modelData.icon || ""; size: 19
                            color: entry.active ? cmdPalette.c.accent : cmdPalette.c.textMuted
                        }
                        Text {
                            Layout.fillWidth: true
                            text: entry.modelData.title.replace(/^(Vai ad? |Go to )(BACnet: )?/, "")
                            textFormat: Text.PlainText
                            font.pixelSize: 14
                            font.weight: entry.active ? Font.DemiBold : Font.Medium
                            color: cmdPalette.c.text
                            elide: Text.ElideRight
                            ToolTip.visible: truncated && entryArea.containsMouse
                            ToolTip.text: text
                        }
                        Row {
                            spacing: 5
                            Repeater {
                                model: cmdPalette.keysFor(entry.modelData.hint)
                                KeyCap {
                                    required property string modelData
                                    label: modelData
                                    highlighted: entry.active
                                }
                            }
                        }
                    }
                    MouseArea {
                        id: entryArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: cmdPalette.run(entry.index)
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                visible: list.count === 0
                text: qsTr("Nessun comando")
                color: cmdPalette.c.textMuted
                font.pixelSize: 13
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: cmdPalette.c.border }

        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            Layout.margins: 12
            spacing: 28
            Repeater {
                model: [["↑ ↓", qsTr("Scegli")], [qsTr("Invio"), qsTr("Esegui")], ["Esc", qsTr("Chiudi")]]
                Row {
                    spacing: 8
                    KeyCap { label: modelData[0] }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData[1]
                        font.pixelSize: 12
                        color: cmdPalette.c.textMuted
                    }
                }
            }
        }
    }

    component KeyCap: Rectangle {
        required property string label
        property bool highlighted: false
        width: keyName.implicitWidth + 16; height: 23; radius: 6
        color: cmdPalette.c.surface
        border.color: cmdPalette.c.border
        Text {
            id: keyName
            anchors.centerIn: parent
            text: parent.label
            font.pixelSize: 12; font.family: theme.mono
            color: parent.highlighted ? cmdPalette.c.accent : cmdPalette.c.textMuted
        }
    }
}
