import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Conferma prima di un comando che cambia il dispositivo (riavvio, BDT, file...).
OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    property string title: ""
    property string message: ""
    property string confirmText: qsTr("Conferma")
    property bool danger: true
    property var action: null
    readonly property var c: theme.c

    function ask(t, m, label, fn) {
        title = t; message = m; confirmText = label || qsTr("Conferma"); action = fn
        open()
    }

    anchors.centerIn: Overlay.overlay
    modal: true
    width: 460
    padding: 22
    background: Rectangle { radius: 14; color: dlg.c.surface; border.color: dlg.c.border }
    Overlay.modal: Rectangle { color: "#80000000" }

    ColumnLayout {
        width: parent.width
        spacing: 16
        RowLayout {
            spacing: 10
            Rectangle {
                width: 36; height: 36; radius: 9
                color: dlg.danger ? dlg.c.dangerSoft : dlg.c.accentSoft
                Icon { anchors.centerIn: parent; name: ""; size: 19; color: dlg.danger ? dlg.c.danger : dlg.c.accent }
            }
            Text {
                Layout.fillWidth: true
                text: dlg.title
                color: dlg.c.text
                font.pixelSize: 16
                font.weight: Font.Bold
                wrapMode: Text.WordWrap
            }
        }
        Text {
            Layout.fillWidth: true
            text: dlg.message
            color: dlg.c.textMuted
            font.pixelSize: 13
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText      // 7.20: i nomi possono arrivare da fuori
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton { variant: "ghost"; text: qsTr("Annulla"); onClicked: dlg.close() }
            AppButton {
                objectName: "confirmButton"
                variant: dlg.danger ? "danger" : "primary"
                text: dlg.confirmText
                onClicked: { var fn = dlg.action; dlg.close(); if (fn) fn() }
            }
        }
    }
}
