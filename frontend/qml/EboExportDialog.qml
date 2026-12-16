import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// 7.22: esporta la mappa di decodifica come dispositivo Modbus da importare in EBO (core/ebo.py):
// tabella, tipo di dispositivo, nome, slave (IP e porta per il TCP), versione di EBO e server,
// poi il file. Versione, server e tipo restano ricordati; slave, IP e porta partono dalla
// connessione di adesso.
OriginPopup {
    id: dlg
    focus: true
    readonly property var c: theme.c
    readonly property bool tcp: family.current === "tcp"
    property string error: ""

    function settings() {
        return { family: family.current, name: nameField.text, description: descrField.text,
                 slave: slave.text, ip: ip.text, port: port.text, version: version.text,
                 server: server.text, outputs: table.current === "Holding Registers" && outputs.checked }
    }
    function openDialog() {
        var s = backend.eboSettings
        table.current = s.table
        family.current = s.family
        slave.text = s.slave
        ip.text = s.ip
        port.text = s.port
        version.text = s.version
        server.text = s.server
        outputs.checked = s.outputs
        error = ""
        open()
        nameField.field.forceActiveFocus()
    }
    function next() {
        error = backend.checkEbo(settings())
        if (!error.length) fileDialog.open()
    }

    anchors.centerIn: Overlay.overlay
    modal: true
    width: Math.min(520, (Overlay.overlay ? Overlay.overlay.width : 800) - 40)
    padding: 22
    background: Rectangle { radius: 14; color: dlg.c.surface; border.color: dlg.c.border }
    Overlay.modal: Rectangle { color: "#80000000" }

    ColumnLayout {
        width: parent.width
        spacing: 14
        RowLayout {
            spacing: 10
            // 7.25: con l'icona come le altre finestre (Profilo LogicMachine, Scrivi registro)
            Rectangle { width: 36; height: 36; radius: 9; color: dlg.c.accentSoft
                Icon { anchors.centerIn: parent; name: ""; size: 19; color: dlg.c.accent } }
            Column {
                Layout.fillWidth: true
                spacing: 2
                Text { text: qsTr("Esporta per EBO"); color: dlg.c.text; font.pixelSize: 16; font.weight: Font.Bold }
                Text { text: backend.decodeMap.count + (backend.decodeMap.count === 1 ? qsTr(" voce") : qsTr(" voci")) + qsTr(" della mappa → punti Modbus di un dispositivo")
                       color: dlg.c.textMuted; font.pixelSize: 12 }
            }
            AppButton { variant: "ghost"; compact: true; iconName: ""; accessibleName: qsTr("Chiudi"); onClicked: dlg.close() }
        }

        // una sotto l'altra: affiancate non stanno nel dialogo
        ColumnLayout {
            spacing: 12
            Segmented {
                id: table
                objectName: "eboTable"
                label: qsTr("Tabella")
                options: ["Holding Registers", "Input Registers"]
            }
            Segmented {
                id: family
                objectName: "eboFamily"
                label: qsTr("Dispositivo")
                options: ["tcp", "rtu", "mpx"]
                labels: [qsTr("Modbus TCP"), qsTr("Seriale"), qsTr("Seriale MPX")]
                onPicked: dlg.error = ""
            }
        }
        AppField {
            id: nameField
            objectName: "eboName"
            Layout.fillWidth: true
            fieldWidth: dlg.availableWidth
            label: qsTr("Nome del dispositivo in EBO")
            placeholder: qsTr("es. Pompa EP-04")
            onAccepted: descrField.field.forceActiveFocus()
        }
        AppField {
            id: descrField
            Layout.fillWidth: true
            fieldWidth: dlg.availableWidth
            label: qsTr("Descrizione (facoltativa)")
            placeholder: qsTr("es. UTA laboratori")
            onAccepted: dlg.next()
        }
        RowLayout {
            spacing: 12
            AppField { id: slave; objectName: "eboSlave"; label: qsTr("Slave"); fieldWidth: 70; mono: true; onAccepted: dlg.next() }
            AppField { id: ip; visible: dlg.tcp; label: qsTr("Indirizzo IP"); fieldWidth: 170; mono: true; onAccepted: dlg.next() }
            AppField { id: port; visible: dlg.tcp; label: qsTr("Porta"); fieldWidth: 80; mono: true; onAccepted: dlg.next() }
        }
        RowLayout {
            spacing: 12
            AppField {
                id: version
                objectName: "eboVersion"
                label: qsTr("Versione di EBO")
                placeholder: "3.2.1.630"
                fieldWidth: 130
                mono: true
                onAccepted: dlg.next()
            }
            AppField {
                id: server
                objectName: "eboServer"
                Layout.fillWidth: true
                fieldWidth: 220
                label: qsTr("Server")
                placeholder: qsTr("es. /AS-P-1")
                mono: true
                onAccepted: dlg.next()
            }
        }
        AppSwitch {
            id: outputs
            objectName: "eboOutputs"
            visible: table.current === "Holding Registers"
            text: qsTr("Holding come uscite scrivibili (FC06, FC16 per più registri)")
        }
        HintText {
            Layout.fillWidth: true
            text: qsTr("La versione e il server sono quelli scritti nelle esportazioni del vostro EBO. Gli ordini BADC e DCBA non esistono in EBO: quelle voci non si esportano. I BITFIELD escono come registro intero e l'unità va nel nome.")
            pixelSize: 11
        }
        Text {
            objectName: "eboError"
            Layout.fillWidth: true
            visible: dlg.error.length > 0
            text: dlg.error
            textFormat: Text.PlainText
            color: dlg.c.danger
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton { text: qsTr("Annulla"); onClicked: dlg.close() }
            AppButton { objectName: "eboNext"; variant: "primary"; iconName: ""; text: qsTr("Esporta…"); onClicked: dlg.next() }
        }
    }

    FileDialog {
        id: fileDialog
        title: qsTr("Esporta per EBO")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File EBO (*.xml)")]
        defaultSuffix: "xml"
        onAccepted: {
            backend.exportEbo(selectedFile, table.current, dlg.settings())
            dlg.close()
        }
    }
}
