import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Palette dei comandi (Ctrl+K): un solo posto da cui raggiungere tutto, senza
// ricordare dove sta il pulsante. L'id non può chiamarsi "palette": è già una
// proprietà dei Control di Qt e vincerebbe sulla nostra nella risoluzione.
OriginPopup {
    id: cmdPalette
    focus: true
    property var commands: []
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
    width: 560
    padding: 0
    background: Rectangle { radius: 14; color: cmdPalette.c.surface; border.color: cmdPalette.c.borderStrong }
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
            Icon { name: ""; size: 20; color: cmdPalette.c.textMuted }
            TextField {
                id: search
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
            Layout.preferredHeight: Math.min(contentHeight, 360)
            Layout.margins: 8
            model: cmdPalette.matches
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar {}

            delegate: Rectangle {
                id: entry
                required property int index
                required property var modelData
                width: list.width
                height: 46
                radius: 8
                color: index === list.currentIndex ? cmdPalette.c.accentSoft
                     : entryArea.containsMouse ? cmdPalette.c.hover : "transparent"
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    spacing: 12
                    Icon {
                        name: entry.modelData.icon || ""
                        size: 19
                        color: entry.index === list.currentIndex ? cmdPalette.c.accent : cmdPalette.c.textMuted
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Text {
                            text: entry.modelData.title
                            color: cmdPalette.c.text
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                        }
                        Text {
                            text: entry.modelData.group || ""
                            visible: text.length > 0
                            color: cmdPalette.c.textFaint
                            font.pixelSize: 11
                        }
                    }
                    Text {
                        text: entry.modelData.hint || ""
                        color: cmdPalette.c.textFaint
                        font.pixelSize: 11
                        font.family: theme.mono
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

            Text {
                anchors.centerIn: parent
                visible: list.count === 0
                text: qsTr("Nessun comando")
                color: cmdPalette.c.textMuted
                font.pixelSize: 13
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: cmdPalette.c.border }

        Text {
            Layout.fillWidth: true
            Layout.margins: 10
            text: qsTr("Frecce per scegliere   ·   Invio per eseguire   ·   Esc per chiudere")
            color: cmdPalette.c.textFaint
            font.pixelSize: 11
            horizontalAlignment: Text.AlignHCenter
        }
    }
}
