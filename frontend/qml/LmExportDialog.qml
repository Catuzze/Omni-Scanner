import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Esporta la mappa di decodifica come profilo Modbus LogicMachine: chiede
// tabella, produttore e modello, poi il file. Il produttore resta ricordato.
OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    readonly property var c: theme.c
    readonly property var tables: ["Holding Registers", "Input Registers"]

    function openDialog() {
        table.current = backend.lmTable
        manufacturer.text = backend.lmManufacturer
        open()
        if (manufacturer.text.length) modelField.field.forceActiveFocus()
        else manufacturer.field.forceActiveFocus()
    }
    function next() { fileDialog.open() }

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
            Rectangle { width: 36; height: 36; radius: 9; color: dlg.c.accentSoft
                Icon { anchors.centerIn: parent; name: ""; size: 19; color: dlg.c.accent } }
            Column {
                Layout.fillWidth: true
                spacing: 2
                Text { text: qsTr("Profilo LogicMachine"); color: dlg.c.text; font.pixelSize: 16; font.weight: Font.Bold }
                Text { text: backend.decodeMap.count + (backend.decodeMap.count === 1 ? qsTr(" voce") : qsTr(" voci")) + qsTr(" della mappa → datapoint Modbus")
                       color: dlg.c.textMuted; font.pixelSize: 12 }
            }
            AppButton { variant: "ghost"; compact: true; iconName: ""; accessibleName: qsTr("Chiudi"); onClicked: dlg.close() }
        }

        Segmented {
            id: table
            label: qsTr("Tabella")
            options: dlg.tables
        }
        AppField {
            id: manufacturer
            Layout.fillWidth: true
            fieldWidth: dlg.availableWidth
            label: qsTr("Produttore")
            placeholder: qsTr("es. il marchio sulla targhetta")
            onAccepted: modelField.field.forceActiveFocus()
        }
        AppField {
            id: modelField
            Layout.fillWidth: true
            fieldWidth: dlg.availableWidth
            label: qsTr("Descrizione / modello del device")
            placeholder: qsTr("es. il modello sulla targhetta")
            onAccepted: dlg.next()
        }
        Text {
            Layout.fillWidth: true
            text: qsTr("L'ordine dei byte viene sempre indicato (altrimenti LogicMachine usa il word swap). ")
                + qsTr("I BITFIELD escono come registro intero, i bit si configurano in LogicMachine. ")
                + qsTr("uint64 e float64 diventano int64 e float32.")
            color: dlg.c.textFaint
            font.pixelSize: 11
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Text { text: qsTr("Invio per continuare · Esc per annullare"); color: dlg.c.textFaint; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideRight }
            AppButton { text: qsTr("Annulla"); onClicked: dlg.close() }
            AppButton { variant: "primary"; iconName: ""; text: qsTr("Esporta…"); onClicked: dlg.next() }
        }
    }

    FileDialog {
        id: fileDialog
        title: qsTr("Esporta profilo LogicMachine")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Profilo LogicMachine (*.json)")]
        defaultSuffix: "json"
        onAccepted: {
            backend.exportLogicMachine(selectedFile, table.current, manufacturer.text, modelField.text)
            dlg.close()
        }
    }
}
