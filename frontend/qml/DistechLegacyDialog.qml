import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.32: su questo PC c'e' un accesso Distech salvato da una versione precedente in forma leggibile.
// Si toglie solo se la persona conferma; Annulla lascia il file com'e' (l'avviso torna alla prossima apertura).
OriginPopup {
    id: root
    objectName: "distechLegacyDialog"
    readonly property var c: theme.c
    focus: true
    anchors.centerIn: Overlay.overlay
    modal: true
    width: Math.min(480, Overlay.overlay ? Overlay.overlay.width - 32 : 480)
    padding: 22
    closePolicy: Popup.CloseOnEscape
    onClosed: bacnet.dismissDistechLegacy()

    background: GlassPanel { radius: 14; border.color: root.c.border }
    Overlay.modal: Rectangle { color: "#80000000" }
    ColumnLayout {
        width: parent.width
        spacing: 14
        Text {
            Layout.fillWidth: true
            text: qsTr("Accesso Distech salvato in forma leggibile")
            color: root.c.text; font.pixelSize: 16; font.weight: Font.Bold
            wrapMode: Text.WordWrap
        }
        Text {
            Layout.fillWidth: true
            objectName: "distechLegacyText"
            text: qsTr("Su questo PC c'è un accesso Distech salvato da una versione precedente in forma leggibile: chiunque apra il file può ricavarne la password. Questa versione non lo usa più. Togliere il vecchio accesso salvato? Dovrai scrivere di nuovo l'accesso quando ti serve.")
            color: root.c.textMuted
            font.pixelSize: 13
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
        }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "distechLegacyKeep"
                variant: "ghost"
                text: qsTr("Annulla")
                onClicked: root.close()
            }
            AppButton {
                objectName: "distechLegacyRemove"
                variant: "primary"
                text: qsTr("Togli")
                onClicked: { bacnet.removeDistechLegacy(); root.close() }
            }
        }
    }
}
