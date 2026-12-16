import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Barra di connessione sempre visibile: la usano lettura, scansione e (poi) monitor e bus.
Rectangle {
    id: root
    // 7.22: lo stato si vede anche nelle finestre staccate (DetachedWindow.qml)
    readonly property alias statusText: statusPill.text
    readonly property alias statusTone: statusPill.tone
    readonly property alias statusPulse: statusPill.pulse
    readonly property var c: theme.c
    readonly property bool locked: backend.connectionState !== "disconnected"
    readonly property bool rtu: modeSeg.current === "RTU"
    // sotto questa larghezza (portatili a 1280 px) si nasconde il riepilogo
    // sotto lo stato: ripete cio' che e' gia' scritto nei campi
    readonly property bool narrow: width < 1080
    // 7.14.2: ancora piu' stretta (finestra al minimo con Personalizza aperto) lo stato si toglie:
    // lo dice gia' il pulsante (Connetti, Connessione…, Disconnetti). Prima in RTU il pulsante
    // finiva fuori dalla finestra
    readonly property bool tight: width < 920
    readonly property real statusWidth: Math.max(150, statusPill.fullWidth)
    // 7.18-beta1 (grafica 3): da connessi (o mentre si connette) i campi spenti lasciano il posto a
    // un riepilogo: protocollo, indirizzo o porta seriale, timeout. Riconnessione auto resta.
    readonly property bool compact: root.locked
    // lo dice il backend, dall'inizio della connessione ("TCP 192.168.1.10:502", "RTU COM3 9600 8N1",
    // "Demo, slave simulati …"); i campi solo se manca
    readonly property string summaryText: (backend.endpoint.length ? backend.endpoint
        : root.rtu ? "RTU " + root.comPort() + " " + (baud.editText || baud.currentText) + " " + bytesize.current
                     + parity.current + stopbits.current
        : "TCP " + host.editText + ":" + port.text)
        + "  ·  " + qsTr("timeout %1 s").arg(root.rtu ? rtuTimeout.text : tcpTimeout.text)
    color: c.surface
    implicitHeight: backend.rtuDetecting ? 94 : 72
    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: root.c.border }

    function config() {
        return {
            mode: modeSeg.current, demo: demoSwitch.checked,
            host: host.editText, port: port.text,
            timeout: rtu ? rtuTimeout.text : tcpTimeout.text,
            com: root.comPort(), baud: baud.editText || baud.currentText,
            parity: parity.current, stopbits: stopbits.current, bytesize: bytesize.current
        }
    }
    function save() {
        var cfg = config()
        for (var k in cfg) backend.setSetting("conn/" + k, cfg[k])
    }
    function load(key, fallback) {
        var v = backend.setting("conn/" + key)
        return v === undefined || v === null || v === "" ? fallback : String(v)
    }
    property var recentHosts: []
    function rememberHost(address) {
        address = address.trim()
        if (!address || address.length > 253 || /\s/.test(address)) return
        recentHosts = [address].concat(recentHosts.filter(function(v) {
            return typeof v === "string" && v && v.toLowerCase() !== address.toLowerCase()
        })).slice(0, 12)
        host.select(address)
    }
    function toggle() {
        if (!locked && !rtu && !demoSwitch.checked) {
            rememberHost(host.editText)
            backend.setSetting("conn/recentHosts", JSON.stringify(recentHosts))
        }
        save()
        backend.toggleConnection(config())
    }
    function comPort() { return com.port }

    Component.onCompleted: {
        modeSeg.current = load("mode", "TCP")
        var lastHost = load("host", "192.168.1.10")
        try {
            var history = JSON.parse(load("recentHosts", "[]"))
            if (Array.isArray(history)) recentHosts = history.slice(0, 12)
        } catch (e) { recentHosts = [] }
        rememberHost(lastHost)
        host.editText = lastHost
        port.text = load("port", "502")
        tcpTimeout.text = load("timeout", "1")
        rtuTimeout.text = load("timeout", "1")
        com.select(load("com", "COM3"))
        baud.select(load("baud", "9600"))
        parity.current = load("parity", "N")
        stopbits.current = load("stopbits", "1")
        bytesize.current = load("bytesize", "8")
        demoSwitch.checked = load("demo", "false") === "true"
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: root.narrow ? 14 : 20; anchors.rightMargin: root.narrow ? 14 : 20
        // 7.21: alta quanto i campi con l'etichetta (i pulsanti allineati in basso stanno sulla loro linea)
        anchors.topMargin: 10
        anchors.bottomMargin: backend.rtuDetecting ? 32 : 10
        spacing: root.narrow ? 8 : 12

        Segmented { id: modeSeg; objectName: "modeSeg"; visible: !root.compact; label: qsTr("Protocollo"); options: ["TCP", "RTU"]; segmentWidth: 48; enabled: !root.locked; opacity: enabled ? 1 : 0.6 }

        Rectangle { visible: !root.compact; width: 1; height: 36; color: root.c.border; Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 0 }

        // da connessi: cosa e come, in due righe come i campi
        Column {
            objectName: "connectionSummary"
            visible: root.compact
            Layout.fillWidth: true
            Layout.minimumWidth: 120
            spacing: 4
            Text { text: "Modbus"; color: root.c.textMuted; font.pixelSize: 11; font.weight: Font.Medium }
            Text {
                width: parent.width
                text: root.summaryText
                color: root.c.text
                font.pixelSize: 13
                font.family: theme.mono
                elide: Text.ElideRight
            }
        }

        // --- TCP
        AppCombo {
            id: host
            objectName: "tcpHost"
            visible: !root.rtu && !root.compact
            label: qsTr("Indirizzo IP / host")
            fieldWidth: root.narrow ? 166 : 190
            mono: true
            editable: true
            model: root.recentHosts
            enabled: !root.locked
            onAccepted: root.toggle()
        }
        AppField { id: port; visible: !root.rtu && !root.compact; label: qsTr("Porta"); fieldWidth: 70; mono: true; enabled: !root.locked; onAccepted: root.toggle()
                   validator: IntValidator { bottom: 1; top: 65535 } }
        AppField { id: tcpTimeout; visible: !root.rtu && !root.compact; label: qsTr("Timeout"); suffix: "s"; fieldWidth: 70; mono: true; enabled: !root.locked }

        // --- RTU
        SerialPortCombo { id: com; objectName: "comCombo"; visible: root.rtu && !root.compact; enabled: !root.locked; fieldWidth: root.narrow ? 84 : 100 }
        AppCombo { id: baud; visible: root.rtu && !root.compact; label: qsTr("Baud"); editable: true; fieldWidth: root.narrow ? 80 : 100; mono: true; enabled: !root.locked
                   model: ["1200", "2400", "4800", "9600", "19200", "38400", "57600", "115200"] }
        AppField { id: rtuTimeout; visible: root.rtu && !root.compact; label: qsTr("Timeout"); suffix: "s"; fieldWidth: root.narrow ? 56 : 70; mono: true; enabled: !root.locked }
        Column {
            visible: root.rtu && !root.compact
            spacing: 4
            Text { text: qsTr("Formato"); color: root.c.textMuted; font.pixelSize: 11; font.weight: Font.Medium }
            Row {
                spacing: 6
                AppButton {
                    id: serialButton
                    compact: true
                    implicitHeight: 32
                    enabled: !root.locked
                    text: bytesize.current + parity.current + stopbits.current
                    iconName: "\ue429"
                    onClicked: serialPopup.open()
                    OriginPopup {
                        id: serialPopup
                        objectName: "serialPopup"
                        focus: true          // 7.18.4: senza, Esc non chiudeva il dialogo
                        y: parent.height + 6
                        padding: 16
                        background: Rectangle { radius: 10; color: root.c.surface; border.color: root.c.border }
                        Column {
                            spacing: 12
                            Text { text: qsTr("Parametri seriali"); color: root.c.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                            Segmented { id: parity; label: qsTr("Parità"); options: ["N", "E", "O"]; segmentWidth: 40; mono: true }
                            Segmented { id: stopbits; label: qsTr("Bit di stop"); options: ["1", "1.5", "2"]; segmentWidth: 40; mono: true }
                            Segmented { id: bytesize; label: qsTr("Bit di dati"); options: ["7", "8"]; segmentWidth: 40; mono: true }
                            Text { width: 200; wrapMode: Text.WordWrap; color: root.c.textMuted; font.pixelSize: 11
                                   text: qsTr("Stesso formato per tutti i dispositivi della linea RS-485. Tipico: 8N1 o 8E1.") }
                            AppButton {
                                width: 200
                                compact: true
                                text: backend.rtuDetecting ? qsTr("Ferma il rilevamento") : qsTr("Rileva parametri")
                                variant: backend.rtuDetecting ? "dangerSoft" : "secondary"
                                onClicked: { serialPopup.close(); backend.detectRtu(root.comPort(), "") }
                            }
                        }
                    }
                }
                AppButton {
                    id: detectButton
                    compact: true
                    implicitHeight: 32
                    variant: backend.rtuDetecting ? "dangerSoft" : "secondary"
                    enabled: !root.locked
                    iconName: backend.rtuDetecting ? "" : ""
                    onClicked: backend.detectRtu(root.comPort(), "")
                    ToolTip.visible: hovered
                    ToolTip.delay: 400
                    ToolTip.text: backend.rtuDetecting ? qsTr("Ferma il rilevamento")
                        : qsTr("Rileva parametri: prova baud e formati fino a una risposta confermata, poi compila ")
                        + qsTr("i campi. Da pochi secondi a qualche minuto.")
                }
            }
        }

        Item { visible: !root.compact; Layout.fillWidth: true }

        Column {
            spacing: 6
            // da connessi la Demo la dice il riepilogo
            AppSwitch { id: demoSwitch; visible: !root.compact; text: qsTr("Demo"); enabled: !root.locked; onToggled: root.save() }
            AppSwitch { text: qsTr("Riconnessione auto"); checked: backend.autoReconnect; onToggled: backend.autoReconnect = checked }
        }

        // da connessi c'e' spazio (niente campi): lo stato si vede sempre, intero
        Rectangle { visible: !root.tight || root.compact; width: 1; height: 36; color: root.c.border }

        Column {
            id: status
            visible: !root.tight || root.compact
            spacing: 3
            // 7.6.2: in RTU con la finestra al minimo "Connetti" toccava il bordo: stretta,
            // lo stato si accorcia con i puntini (intero al passaggio del mouse)
            // 7.14.2: ma non sotto la sua larghezza piena, che "Connesso" diventava "Conness…" in
            // Personalizza (barra laterale piu' larga): si stringe il campo dell'indirizzo
            Layout.fillWidth: root.narrow && !root.compact
            Layout.minimumWidth: root.compact ? Math.ceil(statusPill.fullWidth) + 1 : Math.min(Math.ceil(statusPill.fullWidth) + 1, 140)
            Layout.preferredWidth: root.narrow || root.compact ? statusPill.fullWidth : root.statusWidth
            Layout.maximumWidth: root.narrow || root.compact ? statusPill.fullWidth : root.statusWidth
            Pill {
                id: statusPill
                maxWidth: status.width
                // 7.18.2 (BS-04): connessi ma con il collegamento caduto (socket chiuso dal
                // dispositivo, adattatore tolto) non e' verde: lo dice finche' una risposta non arriva
                text: backend.reconnecting ? qsTr("Riconnessione…")
                    : backend.linkLost ? qsTr("Collegamento perso")
                    : backend.connectionState === "connected" ? qsTr("Connesso")
                    : backend.connectionState === "connecting" ? qsTr("Connessione…")
                    : backend.connectionState === "disconnecting" ? qsTr("Disconnessione…") : qsTr("Non connesso")
                tone: backend.linkLost && !backend.reconnecting ? "danger"
                    : backend.connected && !backend.reconnecting ? "success" : root.locked ? "warning" : "neutral"
                pulse: backend.connectionState === "connecting" || backend.reconnecting || backend.readerRunning
                HoverHandler { id: pillHover }
                ToolTip.visible: pillHover.hovered && backend.linkLost
                ToolTip.delay: 300
                ToolTip.text: backend.linkError + ". " + qsTr("La prossima richiesta riprova a collegarsi; Riconnetti lo fa subito.")
            }
            Text {
                visible: !root.narrow && !root.compact
                width: root.statusWidth
                text: backend.connected ? backend.endpoint : (root.rtu ? root.comPort() + " · " + (baud.editText || baud.currentText) + qsTr(" baud") : host.editText + ":" + port.text)
                color: root.c.textMuted; font.pixelSize: 11; font.family: theme.mono; elide: Text.ElideRight
                // 7.14: tagliato con i puntini, al passaggio del mouse si legge intero
                HoverHandler { id: endpointHover; enabled: parent.truncated }
                ToolTip.visible: endpointHover.hovered && truncated
                ToolTip.delay: 300
                ToolTip.text: text
            }
        }

        AppButton {
            objectName: "reconnectButton"
            visible: backend.linkLost || backend.reconnecting
            implicitHeight: 38
            variant: "secondary"
            iconName: "\ue5d5"
            text: qsTr("Riconnetti")
            enabled: !backend.reconnecting
            onClicked: backend.reconnectNow()
        }
        AppButton {
            Layout.preferredWidth: 132
            implicitHeight: 38
            variant: backend.connected ? "dangerSoft" : "primary"
            iconName: backend.connected ? "\ue5cd" : "\ue157"
            working: backend.connectionState === "connecting"
            text: backend.connected ? qsTr("Disconnetti") : backend.connectionState === "connecting" ? qsTr("Connessione…") : qsTr("Connetti")
            enabled: backend.connectionState === "connected" || backend.connectionState === "disconnected"
            onClicked: root.toggle()
        }
    }

    // Riga di stato del rilevamento: compare solo mentre la ricerca è in corso
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 22
        visible: backend.rtuDetecting
        color: root.c.accentSoft
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            spacing: 8
            Icon { name: ""; size: 14; color: root.c.accent }
            Text {
                Layout.fillWidth: true
                text: backend.rtuDetectStatus
                color: root.c.accent
                font.pixelSize: 11
                font.family: theme.mono
                elide: Text.ElideRight
            }
            Text {
                visible: backend.rtuFound.count > 0
                text: backend.rtuFound.count + qsTr(" trovati")
                color: root.c.success
                font.pixelSize: 11
                font.weight: Font.DemiBold
            }
        }
    }

    Connections {
        target: backend
        function onRtuParamsDetected(params) {
            baud.select(params.baud)
            parity.current = params.parity
            stopbits.current = params.stopbits
            bytesize.current = params.bytesize
            root.save()
        }
    }
}
