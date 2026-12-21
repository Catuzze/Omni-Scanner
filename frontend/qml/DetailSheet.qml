import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.33: i dettagli di una riga (doppio clic) in un pannello di vetro che entra dal bordo destro,
// alto quanto la finestra: la tabella resta visibile a sinistra. rows = [{label, value, mono}];
// i valori arrivano da dispositivi e pacchetti, quindi sempre testo semplice. Copia copia
// "etichetta: valore" una riga per voce. Prima prova nello Scanner IP; le altre pagine lo possono
// usare al posto dei loro dialoghi.
Popup {
    id: sheet
    property string title: qsTr("Dettaglio")
    property string subtitle: ""
    property var rows: []
    readonly property var c: theme.c
    readonly property real gap: 12
    readonly property Item host: Overlay.overlay
    readonly property string plainText: rows.map(function(r) { return (r.label ? r.label + ": " : "") + (r.value || "—") }).join("\n")

    parent: host
    modal: true
    focus: true
    width: Math.min(440, Math.max(320, (host ? host.width : 900) * 0.4))
    height: (host ? host.height : 700) - 2 * gap
    x: (host ? host.width : 900) - width - gap
    y: gap
    padding: 20
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: theme.dark ? "#59000000" : "#33000000" }
    background: GlassPanel { radius: 16 }

    enter: Transition {
        NumberAnimation { property: "x"; from: (sheet.host ? sheet.host.width : 900); to: (sheet.host ? sheet.host.width : 900) - sheet.width - sheet.gap
                          duration: theme.reduceMotion ? 0 : 170; easing.type: Easing.OutCubic }
        NumberAnimation { property: "opacity"; from: 0.6; to: 1; duration: theme.reduceMotion ? 0 : 120 }
    }
    exit: Transition {
        NumberAnimation { property: "x"; to: (sheet.host ? sheet.host.width : 900); duration: theme.reduceMotion ? 0 : 130; easing.type: Easing.InCubic }
        NumberAnimation { property: "opacity"; to: 0.6; duration: theme.reduceMotion ? 0 : 130 }
    }

    contentItem: ColumnLayout {
        spacing: 14
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    text: sheet.title
                    textFormat: Text.PlainText
                    color: sheet.c.text; font.pixelSize: 17; font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: sheet.subtitle
                    textFormat: Text.PlainText
                    color: sheet.c.textMuted; font.pixelSize: 12
                    elide: Text.ElideRight
                }
            }
            AppButton {
                objectName: "detailSheetClose"
                Layout.alignment: Qt.AlignTop
                variant: "ghost"; compact: true; iconName: "\ue5cd"
                accessibleName: qsTr("Chiudi")
                onClicked: sheet.close()
            }
        }
        Flickable {
            id: flick
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: list.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar {}
            Column {
                id: list
                width: flick.width
                spacing: 0
                Repeater {
                    model: sheet.rows
                    delegate: Column {
                        required property var modelData
                        required property int index
                        width: list.width
                        topPadding: 10
                        bottomPadding: 10
                        spacing: 3
                        Text {
                            visible: !!modelData.label
                            width: parent.width
                            text: modelData.label || ""
                            textFormat: Text.PlainText
                            color: sheet.c.textMuted; font.pixelSize: 11; font.weight: Font.Medium
                        }
                        TextEdit {
                            width: parent.width
                            text: modelData.value === undefined || modelData.value === null || modelData.value === "" ? "—" : String(modelData.value)
                            readOnly: true
                            selectByMouse: true
                            textFormat: TextEdit.PlainText
                            wrapMode: TextEdit.Wrap
                            color: sheet.c.text
                            selectionColor: sheet.c.accent
                            selectedTextColor: sheet.c.onAccent
                            font.pixelSize: 13
                            font.family: modelData.mono ? theme.mono : theme.sans
                        }
                        Rectangle {
                            visible: index < sheet.rows.length - 1
                            width: parent.width; height: 1
                            color: sheet.c.border
                            opacity: 0.6
                        }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppButton { objectName: "detailSheetCopy"; variant: "secondary"; text: qsTr("Copia"); onClicked: backend.copyText(sheet.plainText) }
            AppButton { variant: "ghost"; text: qsTr("Chiudi"); onClicked: sheet.close() }
        }
    }
}
