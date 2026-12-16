import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

OriginPopup {
    id: dlg
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    objectName: "directWriteDialog"
    readonly property var c: theme.c
    property string error: ""
    readonly property bool busy: backend.directWriteBusy

    function prepare() {
        if (busy) return
        error = ""
        slaveField.text = backend.readerFields.slave
        styleCombo.select(backend.readerFields.addrStyle)
        // L'indirizzo del lettore puo' appartenere a un'altra tabella: in PLC ha un prefisso diverso.
        addressField.text = backend.readerFields.regtype === "Holding Registers"
                          ? backend.readerFields.address : (styleCombo.currentText === "PLC" ? "40001"
                          : styleCombo.currentText === "1-based" ? "1" : "0")
        valueField.text = ""
        open()
        valueField.field.forceActiveFocus()
    }
    function submit() {
        if (busy) return
        error = ""
        backend.writeRegisterDirect(slaveField.text, addressField.text, valueField.text, styleCombo.currentText)
    }

    anchors.centerIn: Overlay.overlay
    modal: true
    width: 480
    padding: 22
    closePolicy: busy ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
    background: GlassPanel { radius: 14; border.color: dlg.c.border }
    Overlay.modal: Rectangle { color: "#80000000" }

    Connections {
        target: backend
        function onDirectWriteFinished(ok, message) {
            if (!dlg.visible) return
            if (ok) dlg.close(); else dlg.error = message
        }
    }

    ColumnLayout {
        width: parent.width
        spacing: 16
        // 7.25: intestazione come Scrivi registro (icona, titolo e riga sotto)
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Rectangle { width: 36; height: 36; radius: 9; color: dlg.c.accentSoft
                Icon { anchors.centerIn: parent; name: "\ue3c9"; size: 19; color: dlg.c.accent } }
            Column {
                Layout.fillWidth: true
                spacing: 2
                Text { width: parent.width; text: qsTr("Scrivi senza leggere · FC06"); color: dlg.c.text
                       font.pixelSize: 16; font.weight: Font.Bold; elide: Text.ElideRight }
                Text { width: parent.width; text: qsTr("Un solo holding register, senza letture prima o dopo")
                       color: dlg.c.textMuted; font.pixelSize: 12; wrapMode: Text.WordWrap }
            }
            AppButton { variant: "ghost"; compact: true; iconName: "\ue5cd"; accessibleName: qsTr("Chiudi"); enabled: !dlg.busy; onClicked: dlg.close() }
        }
        RowLayout {
            spacing: 16
            enabled: !dlg.busy
            AppField { id: slaveField; objectName: "directWriteSlave"; label: qsTr("Slave"); fieldWidth: 70; mono: true }
            AppField { id: addressField; objectName: "directWriteAddress"; label: qsTr("Indirizzo"); fieldWidth: 110; mono: true }
            AppCombo { id: styleCombo; objectName: "directWriteStyle"; label: qsTr("Notazione indirizzi")
                       fieldWidth: 160; model: backend.addressStyles }
        }
        AppField { id: valueField; objectName: "directWriteValue"; label: qsTr("Nuovo valore (INT16 / UINT16 / 0x…)")
                   Layout.fillWidth: true; fieldWidth: parent.width; mono: true; enabled: !dlg.busy
                   error: dlg.error.length > 0; onAccepted: dlg.submit() }
        Text { Layout.fillWidth: true; text: qsTr("Valori ammessi: -32768..65535, oppure esadecimale (es. 0x1234).")
               color: dlg.c.textMuted; font.pixelSize: 11; wrapMode: Text.WordWrap }
        Text { Layout.fillWidth: true; visible: dlg.error.length > 0; text: dlg.error
               color: dlg.c.danger; font.pixelSize: 12; wrapMode: Text.WordWrap }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton { text: qsTr("Annulla"); enabled: !dlg.busy; onClicked: dlg.close() }
            AppButton { objectName: "directWriteSubmit"; variant: "primary"; iconName: "\ue3c9"
                        working: dlg.busy
                        text: dlg.busy ? qsTr("Scrittura…") : qsTr("Scrivi FC06"); enabled: !dlg.busy && backend.connected
                        onClicked: dlg.submit() }
        }
    }
}
