import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.17: i termini d'uso e le licenze dei componenti di terze parti (backend.aiuto, core/legale.py).
// I testi si leggono in sottofondo alla prima apertura.
OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    objectName: "legalDialog"
    readonly property var c: theme.c
    readonly property var aiuto: backend.aiuto
    property string page: "terms"         // terms | licenses

    function show(which) {
        page = which || "terms"
        open()
    }

    anchors.centerIn: Overlay.overlay
    modal: true
    // misure dell'Overlay, non della finestra: con lo zoom (7.18.1) e' in scala
    width: Math.min(760, (Overlay.overlay ? Overlay.overlay.width : 800) - 40)
    height: Math.min(640, (Overlay.overlay ? Overlay.overlay.height : 700) - 40)
    padding: 22
    background: Rectangle { radius: 16; color: dlg.c.surface; border.color: dlg.c.border }
    Overlay.modal: Rectangle { color: "#99000000" }
    onOpened: { dlg.aiuto.loadLegal(); legalFlick.contentY = 0 }
    onPageChanged: legalFlick.contentY = 0

    ColumnLayout {
        anchors.fill: parent
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Rectangle { width: 36; height: 36; radius: 9; color: dlg.c.accentSoft
                Icon { anchors.centerIn: parent; name: ""; size: 19; color: dlg.c.accent } }
            Text {
                Layout.fillWidth: true
                text: qsTr("Termini e licenze")
                color: dlg.c.text; font.pixelSize: 16; font.weight: Font.Bold
                elide: Text.ElideRight
            }
            AppButton { variant: "ghost"; compact: true; iconName: ""; accessibleName: qsTr("Chiudi"); onClicked: dlg.close() }
        }

        Segmented {
            objectName: "legalPages"
            options: ["terms", "licenses"]
            labels: [qsTr("Termini d'uso"), qsTr("Componenti di terze parti")]
            current: dlg.page
            onPicked: function(value) { dlg.page = value }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 10
            color: dlg.c.surface2
            border.color: dlg.c.border
            clip: true

            Flickable {
                id: legalFlick
                objectName: "legalScroll"
                anchors.fill: parent
                anchors.margins: 1
                contentHeight: legalText.implicitHeight + 28
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar { alwaysShown: true }

                TextEdit {
                    id: legalText
                    objectName: "legalText"
                    x: 14; y: 14
                    width: legalFlick.width - 40
                    readOnly: true
                    selectByMouse: true
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                    color: dlg.c.text
                    selectionColor: dlg.c.accentSoft
                    selectedTextColor: dlg.c.text
                    // i termini sono prosa; le licenze vanno a capo a 80 colonne, in monospazio
                    font.family: dlg.page === "terms" ? theme.sans : theme.mono
                    font.pixelSize: dlg.page === "terms" ? 13 : 12
                    text: dlg.aiuto.legalLoading && !dlg.aiuto.termsText ? qsTr("Caricamento…")
                        : dlg.page === "terms" ? dlg.aiuto.termsText : dlg.aiuto.thirdPartyText
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Text {
                Layout.fillWidth: true
                text: qsTr("Gli stessi testi sono nella cartella del programma.")
                color: dlg.c.textMuted; font.pixelSize: 12
                elide: Text.ElideRight
            }
            AppButton {
                variant: "secondary"
                iconName: ""
                text: qsTr("Copia")
                onClicked: backend.copyText(legalText.text)
            }
            AppButton { variant: "primary"; text: qsTr("Chiudi"); onClicked: dlg.close() }
        }
    }
}
