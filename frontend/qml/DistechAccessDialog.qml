import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.22: l'accesso ai controller Distech per EC-gfxProgram (utente, password, HTTPS, porta).
// Si scrive una volta e vale per tutti; "Ricorda su questo PC" lo salva cifrato.
// La password non torna mai dal backend: il campo vuoto vuol dire "lascia quella di prima".
OriginPopup {
    id: root
    objectName: "distechAccessDialog"
    readonly property var c: theme.c
    readonly property var access: bacnet.distechAccess
    property int instance: -1            // il controller da aprire dopo il salvataggio (-1: nessuno)
    property bool https: true
    property string error: ""
    signal accessReady(int instance)
    focus: true
    anchors.centerIn: Overlay.overlay
    modal: true
    width: 460
    padding: 22
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    function openFor(device) {
        instance = device === undefined ? -1 : device
        error = ""
        https = access.https
        userField.text = access.username
        passwordField.text = ""
        portField.text = access.port
        rememberSwitch.checked = backend.platform.dpapi && (access.set ? access.saved : true)
        open()
        if (access.set) passwordField.field.forceActiveFocus()
        else userField.field.forceActiveFocus()
    }
    function confirm() {
        error = bacnet.setDistechAccess(userField.text, passwordField.text, https, portField.text,
                                        rememberSwitch.checked, access.set && access.hasPassword)
        if (error.length) return
        var device = instance
        close()
        if (device >= 0) accessReady(device)
    }

    background: GlassPanel { radius: 14; border.color: root.c.border }
    Overlay.modal: Rectangle { color: "#80000000" }
    ColumnLayout {
        width: parent.width
        spacing: 14
        Text { text: qsTr("Accesso ai controller Distech"); color: root.c.text; font.pixelSize: 16; font.weight: Font.Bold }
        HintText {
            Layout.fillWidth: true
            text: qsTr("Lo stesso utente vale per tutti i controller: EC-gfxProgram si apre già collegato. Senza password te la chiede EC-gfxProgram.")
        }
        RowLayout {
            spacing: 10
            AppField {
                id: userField
                objectName: "distechUser"
                label: qsTr("Utente")
                fieldWidth: 200
                onAccepted: root.confirm()
            }
            AppField {
                id: passwordField
                objectName: "distechPassword"
                label: qsTr("Password")
                fieldWidth: 200
                field.echoMode: TextInput.Password
                placeholder: root.access.set && root.access.hasPassword ? qsTr("lascia quella salvata") : ""
                onAccepted: root.confirm()
            }
        }
        RowLayout {
            spacing: 10
            Segmented {
                label: qsTr("Collegamento")
                options: ["HTTPS", "HTTP"]
                current: root.https ? "HTTPS" : "HTTP"
                onPicked: function(v) {
                    var wasDefault = portField.text === (root.https ? "443" : "80")
                    root.https = v === "HTTPS"
                    if (wasDefault || portField.text === "") portField.text = root.https ? "443" : "80"
                }
            }
            AppField {
                id: portField
                objectName: "distechPort"
                label: qsTr("Porta")
                fieldWidth: 90
                mono: true
                onAccepted: root.confirm()
            }
        }
        RowLayout {
            spacing: 8
            AppSwitch { id: rememberSwitch; objectName: "distechRemember"; visible: backend.platform.dpapi }
            Text {
                Layout.fillWidth: true
                visible: backend.platform.dpapi
                text: rememberSwitch.checked ? qsTr("Ricorda su questo PC (password cifrata per il tuo utente di Windows)")
                                             : qsTr("Solo fino alla chiusura dell'app")
                color: root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
        }
        Text {
            Layout.fillWidth: true
            visible: text.length > 0
            text: root.error
            color: root.c.danger
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
        RowLayout {
            Layout.fillWidth: true
            AppButton {
                objectName: "distechForget"
                visible: root.access.set
                variant: "ghost"
                text: qsTr("Dimentica")
                onClicked: { bacnet.forgetDistechAccess(); root.close() }
            }
            Item { Layout.fillWidth: true }
            AppButton { variant: "ghost"; text: qsTr("Annulla"); onClicked: root.close() }
            AppButton {
                objectName: "distechConfirm"
                variant: "primary"
                text: root.instance >= 0 ? qsTr("Salva e apri") : qsTr("Salva")
                enabled: userField.text.trim().length > 0
                onClicked: root.confirm()
            }
        }
    }
}
