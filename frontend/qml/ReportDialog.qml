import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.17: Segnala un problema. Il tecnico scrive cosa è successo; l'app prepara uno zip con la
// descrizione, la diagnostica e i log degli ultimi giorni (backend.aiuto, core/segnalazione.py)
// e apre la cartella. Non manda niente da sola.
OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    objectName: "reportDialog"
    readonly property var c: theme.c
    readonly property var aiuto: backend.aiuto
    readonly property string st: aiuto.reportState

    anchors.centerIn: Overlay.overlay
    modal: true
    // misure dell'Overlay, non della finestra: con lo zoom (7.18.1) e' in scala
    width: Math.min(520, (Overlay.overlay ? Overlay.overlay.width : 600) - 40)
    height: Math.min(implicitHeight, (Overlay.overlay ? Overlay.overlay.height : 700) - 40)
    padding: 22
    background: Rectangle { radius: 16; color: dlg.c.surface; border.color: dlg.c.border }
    Overlay.modal: Rectangle { color: "#99000000" }
    onAboutToShow: { dlg.aiuto.resetReport(); description.text = "" }
    onOpened: description.forceActiveFocus()

    contentItem: ColumnLayout {
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Rectangle { width: 36; height: 36; radius: 9; color: dlg.c.accentSoft
                Icon { anchors.centerIn: parent; name: ""; size: 19; color: dlg.c.accent } }
            Text {
                Layout.fillWidth: true
                text: qsTr("Segnala un problema")
                color: dlg.c.text; font.pixelSize: 16; font.weight: Font.Bold
                elide: Text.ElideRight
            }
            AppButton { variant: "ghost"; compact: true; iconName: ""; accessibleName: qsTr("Chiudi"); onClicked: dlg.close() }
        }

        HintText {
            Layout.fillWidth: true
            pixelSize: 12
            color: dlg.c.textMuted
            text: qsTr("Preparo sul Desktop un file zip con la tua descrizione, la diagnostica e il log degli ultimi giorni.")
                + " " + qsTr("Il file resta sul tuo PC: decidi tu se mandarlo e a chi, per esempio allegato a una mail. Nel log ci sono gli indirizzi e i nomi dei dispositivi con cui hai lavorato.")
        }

        Text {
            text: qsTr("Cosa è successo?")
            color: dlg.c.textMuted; font.pixelSize: 11; font.weight: Font.Medium
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 130
            radius: 8
            color: dlg.c.input
            border.color: description.activeFocus ? dlg.c.accent : dlg.c.border
            border.width: description.activeFocus ? 2 : 1
            ScrollView {
                anchors.fill: parent
                anchors.margins: 8
                TextArea {
                    id: description
                    objectName: "reportDescription"
                    enabled: dlg.st !== "working"
                    wrapMode: TextArea.Wrap
                    color: dlg.c.text
                    font.pixelSize: 13
                    placeholderText: qsTr("Per esempio: leggendo gli holding register dello slave 3 la tabella resta vuota…")
                    placeholderTextColor: dlg.c.textFaint
                    selectionColor: dlg.c.accent
                    selectedTextColor: dlg.c.onAccent
                    background: Item {}
                }
            }
        }

        Text {
            objectName: "reportMessage"
            Layout.fillWidth: true
            visible: text.length > 0
            wrapMode: Text.WordWrap
            color: dlg.st === "error" ? dlg.c.danger : dlg.st === "done" ? dlg.c.text : dlg.c.textMuted
            font.pixelSize: 12
            text: dlg.aiuto.reportMessage
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "ghost"
                text: dlg.st === "done" ? qsTr("Chiudi") : qsTr("Annulla")
                onClicked: dlg.close()
            }
            AppButton {
                objectName: "reportCreate"
                variant: "primary"
                iconName: ""
                enabled: dlg.st !== "working"
                text: dlg.st === "working" ? qsTr("Preparo…") : dlg.st === "done" ? qsTr("Crea di nuovo") : qsTr("Crea il file")
                onClicked: dlg.aiuto.createReport(description.text)
            }
        }
    }
}
