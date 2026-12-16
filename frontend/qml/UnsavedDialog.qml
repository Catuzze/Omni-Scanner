import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// 7.18.2 (BS-02 del controllo della 7.18.1): prima di chiudere la finestra (o di riavviare per
// un aggiornamento) con l'elenco del Monitor o la mappa di decodifica non salvati. Ogni documento
// ha il suo Salva…; quando sono tutti salvati la chiusura continua da sola. Chiudere senza
// salvare e' un pulsante a parte; Annulla (o Esc) lascia la finestra aperta e il lavoro com'e'.
// Un salvataggio annullato o non riuscito lascia il documento nell'elenco: niente si chiude.
OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    objectName: "unsavedDialog"
    property var action: null
    property string discardText: qsTr("Chiudi senza salvare")
    readonly property var c: theme.c
    readonly property var docs: backend.unsavedDocuments

    function ask(fn, label) {
        action = fn
        discardText = label || qsTr("Chiudi senza salvare")
        open()
    }
    function proceed() {
        var fn = action
        action = null
        close()
        if (fn) fn()
    }

    // tutti salvati: si fa quello che si era chiesto (chiudere, aggiornare)
    onDocsChanged: if (visible && action && docs.length === 0) proceed()
    onClosed: action = null

    anchors.centerIn: Overlay.overlay
    modal: true
    closePolicy: Popup.CloseOnEscape
    width: Math.min(500, Overlay.overlay ? Overlay.overlay.width - 32 : 500)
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
                color: dlg.c.warningSoft
                Icon { anchors.centerIn: parent; name: ""; size: 19; color: dlg.c.warning }
            }
            Text {
                Layout.fillWidth: true
                text: qsTr("Modifiche non salvate")
                color: dlg.c.text; font.pixelSize: 16; font.weight: Font.Bold
                wrapMode: Text.WordWrap
            }
        }
        Text {
            Layout.fillWidth: true
            text: qsTr("Se continui senza salvare, queste modifiche vanno perse:")
            color: dlg.c.textMuted; font.pixelSize: 13; wrapMode: Text.WordWrap
        }
        Repeater {
            model: dlg.docs
            delegate: Rectangle {
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: 52
                radius: 10
                color: dlg.c.surface2
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 8
                    spacing: 10
                    Column {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { text: modelData.title; color: dlg.c.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                        Text { text: modelData.detail; color: dlg.c.textMuted; font.pixelSize: 11 }
                    }
                    AppButton {
                        objectName: "unsavedSave_" + modelData.id
                        compact: true; variant: "secondary"; iconName: ""; text: qsTr("Salva…")
                        onClicked: modelData.id === "monitor" ? saveMonitor.open() : saveMap.open()
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton { objectName: "unsavedCancel"; variant: "ghost"; text: qsTr("Annulla"); onClicked: dlg.close() }
            AppButton { objectName: "unsavedDiscard"; variant: "dangerSoft"; text: dlg.discardText; onClicked: dlg.proceed() }
        }
    }

    FileDialog {
        id: saveMonitor
        title: qsTr("Salva l'elenco del Monitor")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Elenco del Monitor (*.json)")]
        defaultSuffix: "json"
        onAccepted: backend.saveMonitorConfig(selectedFile)
    }
    FileDialog {
        id: saveMap
        title: qsTr("Salva il profilo device")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Profilo %1 (*.json)").arg(theme.edition.name)]
        defaultSuffix: "json"
        onAccepted: backend.saveDecodeProfile(selectedFile)
    }
}
