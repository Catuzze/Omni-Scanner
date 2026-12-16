import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Il valore intero di una proprietà (7.0): gli elenchi lunghi (object-list,
// state-text, proprietà del costruttore) un elemento per riga, da leggere o copiare.
OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    property string title: ""
    property string subtitle: ""
    property string text: ""
    property var toast: null
    readonly property var c: theme.c
    readonly property int lines: text.length ? text.split("\n").length : 0

    function show(t, s, value) { title = t; subtitle = s; text = value; open() }

    anchors.centerIn: Overlay.overlay
    modal: true
    width: Math.min(720, (Overlay.overlay ? Overlay.overlay.width : 800) - 80)
    height: Math.min(560, (Overlay.overlay ? Overlay.overlay.height : 700) - 80)
    padding: 20
    background: Rectangle { radius: 14; color: dlg.c.surface; border.color: dlg.c.border }
    Overlay.modal: Rectangle { color: "#80000000" }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            Text {
                Layout.fillWidth: true
                text: dlg.title
                color: dlg.c.text
                font.pixelSize: 16
                font.weight: Font.Bold
                font.family: theme.mono
                elide: Text.ElideRight
            }
            Text {
                Layout.fillWidth: true
                text: dlg.subtitle + (dlg.lines > 1 ? "  ·  " + dlg.lines + qsTr(" elementi") : "")
                color: dlg.c.textMuted
                font.pixelSize: 12
                elide: Text.ElideRight
            }
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 8
            color: dlg.c.input
            border.color: dlg.c.border
            Flickable {
                id: flick
                anchors.fill: parent
                anchors.margins: 1
                clip: true
                contentWidth: width
                contentHeight: area.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar {}
                TextEdit {
                    id: area
                    width: flick.width
                    padding: 12
                    text: dlg.text
                    readOnly: true
                    selectByMouse: true
                    wrapMode: TextEdit.WrapAnywhere
                    color: dlg.c.text
                    selectionColor: dlg.c.accent
                    selectedTextColor: dlg.c.onAccent
                    font.family: theme.mono
                    font.pixelSize: 12
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton {
                variant: "ghost"; iconName: ""; text: qsTr("Copia")
                onClicked: { backend.copyText(dlg.text); if (dlg.toast) dlg.toast.show(qsTr("Valore copiato"), "success") }
            }
            AppButton { variant: "primary"; text: qsTr("Chiudi"); onClicked: dlg.close() }
        }
    }
}
