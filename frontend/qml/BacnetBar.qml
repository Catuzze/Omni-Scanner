import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Barra in alto della sezione BACnet (7.0): scheda di rete, porta, BBMD, avvio.
Rectangle {
    id: root
    // 7.22: lo stato si vede anche nelle finestre staccate (DetachedWindow.qml)
    readonly property alias statusText: statusPill.text
    readonly property alias statusTone: statusPill.tone
    readonly property alias statusPulse: statusPill.pulse
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    readonly property bool locked: bacnet.state !== "stopped"
    readonly property bool demoOn: root.f.demo === "true"
    // 7.33: BACnet MS/TP dalla seriale (la Demo resta una rete virtuale)
    readonly property bool mstpOn: root.f.link === "mstp" && !root.demoOn
    readonly property string protocolText: root.demoOn ? qsTr("BACnet/IP · Demo") : root.mstpOn ? qsTr("BACnet MS/TP") : qsTr("BACnet/IP")
    // 7.6.2: la barra intera solo se ci sta tutta. Prima la soglia era fissa (1080 px), ma
    // con "Condividi porta" (7.6) la barra intera voleva ~1260 px e a 1366 e 1440 px "Avvia"
    // usciva dalla finestra. wideWidth somma le larghezze della barra intera (margini 20,
    // spazi 12, dieci spazi fra undici elementi); senza "Protocollo" servono 135 px in meno,
    // sotto ancora si stringono i campi e l'indirizzo sotto lo stato sparisce.
    readonly property real statusWidth: Math.max(170, statusPill.fullWidth)
    readonly property real wideWidth: 2 * 20 + 10 * 12 + 110 + 1 + 250 + portField.implicitWidth + 160
        + timeoutField.implicitWidth + switches.implicitWidth + 1 + statusWidth + 132
    // 7.33: il protocollo si sceglie qui (IP o MS/TP), quindi c'e' sempre; per fargli posto
    // nella barra stretta si stringono scheda e BBMD
    readonly property bool showProtocol: true
    readonly property bool narrow: width < wideWidth - (110 + 1 + 2 * 12)
    readonly property bool tight: width < wideWidth - 220
    // fra la barra intera e quella stretta la scheda di rete cede i px del protocollo
    readonly property int ifaceWidth: root.tight ? 130 : root.narrow ? 160
        : Math.max(120, Math.min(250, 250 - Math.ceil(wideWidth - width)))
    // 7.18-beta1 (grafica 3): avviato (o in avvio, in arresto) i campi spenti e gli interruttori
    // lasciano il posto a un riepilogo: indirizzo e porta (o la rete virtuale), BBMD, timeout
    readonly property bool compact: root.locked
    readonly property string summaryText: (bacnet.running && bacnet.endpoint.length ? bacnet.endpoint
        : root.mstpOn ? root.f.mstpPort + " · " + root.f.mstpBaud + " baud · MAC " + root.f.mstpMac
        : root.demoOn ? qsTr("rete virtuale, ") + bacnet.demoDevices + qsTr(" dispositivi")
        : root.f.interface + ":" + root.f.port + (root.f.bbmd.length ? " via BBMD " + root.f.bbmd : ""))
        + "  ·  " + qsTr("timeout %1 s").arg(root.f.timeout)
    color: "transparent"
    implicitHeight: 72

    function set(key, value) { bacnet.setField(key, String(value)) }
    function toggle() { bacnet.toggle() }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: root.narrow ? 14 : 20; anchors.rightMargin: root.narrow ? 14 : 20
        // 7.21: alta quanto i campi con l'etichetta, cosi' i pulsanti allineati in basso stanno
        // sulla linea dei campi (prima scendevano fino al bordo della barra)
        anchors.topMargin: 10; anchors.bottomMargin: 10
        spacing: root.narrow ? 8 : 12

        AppCombo {
            objectName: "bacnetLink"
            visible: !root.compact
            label: qsTr("Protocollo")
            fieldWidth: root.tight ? 100 : 110
            enabled: !root.locked && !root.demoOn
            model: ["ip", "mstp"]
            labels: [qsTr("BACnet/IP"), qsTr("MS/TP")]
            value: root.demoOn ? "ip" : root.f.link
            onActivated: function(v) { root.set("link", v) }
        }

        Rectangle { visible: !root.compact; width: 1; height: 36; color: root.c.border; Layout.alignment: Qt.AlignBottom }

        // avviato: cosa e come, in due righe come i campi
        Column {
            objectName: "bacnetSummary"
            visible: root.compact
            Layout.fillWidth: true
            Layout.minimumWidth: 120
            spacing: 4
            Text { text: root.protocolText; color: root.c.textMuted; font.pixelSize: 11; font.weight: Font.Medium }
            Text {
                width: parent.width
                text: root.summaryText
                color: root.c.text
                font.pixelSize: 13
                font.family: theme.mono
                elide: Text.ElideRight
            }
        }

        AppCombo {
            id: iface
            visible: !root.compact && !root.mstpOn
            label: qsTr("Scheda di rete")
            fieldWidth: root.ifaceWidth
            mono: true
            enabled: !root.locked && !root.demoOn
            model: bacnet.interfaces.map(function(i) { return i.value })
            details: bacnet.interfaces.map(function(i) { return i.label.split("  ·  ")[1] || "" })
            popupWidth: 340
            editable: true
            value: root.f.interface
            onAboutToOpen: bacnet.refreshInterfaces()
            onActivated: function(v) { root.set("interface", v) }
        }
        AppField {
            id: portField
            visible: !root.compact && !root.mstpOn
            label: qsTr("Porta")
            fieldWidth: 74
            mono: true
            value: root.f.port
            enabled: !root.locked && !root.demoOn
            validator: IntValidator { bottom: 1; top: 65535 }
            onEdited: root.set("port", text)
            onAccepted: root.toggle()
        }
        AppField {
            visible: !root.compact && !root.mstpOn
            label: qsTr("BBMD remoto")
            fieldWidth: root.tight ? 100 : root.narrow ? 120 : 160
            mono: true
            placeholder: qsTr("IP[:porta]")
            value: root.f.bbmd
            enabled: !root.locked && !root.demoOn
            onEdited: root.set("bbmd", text)
            onAccepted: root.toggle()
        }
        // 7.33: MS/TP: porta dell'adattatore RS-485, velocita', MAC del PC e max master
        SerialPortCombo {
            objectName: "bacnetMstpPort"
            visible: !root.compact && root.mstpOn
            fieldWidth: 115
            value: root.f.mstpPort
            enabled: !root.locked
            onEditTextChanged: if (!root.locked && root.mstpOn) root.set("mstpPort", editText.trim())
        }
        AppCombo {
            visible: !root.compact && root.mstpOn
            label: qsTr("Velocità")
            fieldWidth: 96
            mono: true
            enabled: !root.locked
            model: ["9600", "19200", "38400", "57600", "76800", "115200"]
            value: root.f.mstpBaud
            onActivated: function(v) { root.set("mstpBaud", v) }
        }
        AppField {
            visible: !root.compact && root.mstpOn
            label: qsTr("MAC del PC")
            fieldWidth: 64
            mono: true
            value: root.f.mstpMac
            enabled: !root.locked
            validator: IntValidator { bottom: 0; top: 127 }
            onEdited: root.set("mstpMac", text)
            onAccepted: root.toggle()
            HoverHandler { id: macHover }
            ToolTip.visible: macHover.hovered
            ToolTip.delay: 500
            ToolTip.text: qsTr("Un indirizzo MS/TP libero (0–127), non più alto del max master dei dispositivi: se no il token non arriva al PC.")
        }
        AppField {
            visible: !root.compact && root.mstpOn
            label: qsTr("Max master")
            fieldWidth: 64
            mono: true
            value: root.f.mstpMaxMaster
            enabled: !root.locked
            validator: IntValidator { bottom: 0; top: 127 }
            onEdited: root.set("mstpMaxMaster", text)
            onAccepted: root.toggle()
        }
        AppField {
            id: timeoutField
            visible: !root.compact
            label: qsTr("Timeout")
            suffix: "s"
            fieldWidth: 64
            mono: true
            value: root.f.timeout
            enabled: !root.locked
            onEdited: root.set("timeout", text)
        }

        Item { visible: !root.compact; Layout.fillWidth: true }

        // 7.6: "Condividi porta": la porta BACnet resta anche agli altri
        // programmi (solo per i broadcast), l'app parla da una porta sua
        Column {
            id: switches
            visible: !root.compact            // avviato: Demo e porta condivisa le dice il riepilogo
            spacing: 6
            AppSwitch {
                text: qsTr("Demo")
                checked: root.demoOn
                enabled: !root.locked
                onToggled: root.set("demo", checked ? "true" : "false")
            }
            AppSwitch {
                id: shareSwitch
                text: qsTr("Condividi porta")
                checked: root.f.sharePort === "true"
                enabled: !root.locked && !root.demoOn && !root.mstpOn
                onToggled: root.set("sharePort", checked ? "true" : "false")
                ToolTip.visible: hovered
                ToolTip.delay: 500
                ToolTip.text: qsTr("La porta BACnet (di solito 47808) resta usabile anche da un altro client BACnet o da un supervisore sullo stesso PC. L'app la usa solo per i broadcast e parla con i dispositivi da una porta sua.")
            }
        }

        Rectangle { width: 1; height: 36; color: root.c.border }

        Column {
            id: status
            spacing: 3
            // stretta e con la finestra al minimo, uno stato lungo ("BBMD: iscrizione rifiutata")
            // si accorcia con i puntini invece di spingere "Avvia" fuori
            // 7.18-beta1: avviato c'e' spazio (niente campi): lo stato e' sempre intero, si stringe il riepilogo
            Layout.fillWidth: root.narrow && !root.compact
            // 7.14.2: lo stato intero ("Demo atti…" alla finestra minima): si stringono scheda e BBMD.
            // Solo con Personalizza aperto alla finestra minima (barra sotto 920 px) puo' accorciarsi
            Layout.minimumWidth: root.compact ? Math.min(Math.ceil(statusPill.fullWidth) + 1, 260)
                                 : root.width < 920 ? 90 : Math.min(Math.ceil(statusPill.fullWidth) + 1, 140)
            Layout.preferredWidth: root.narrow || root.compact ? statusPill.fullWidth : root.statusWidth
            Layout.maximumWidth: root.narrow || root.compact ? statusPill.fullWidth : root.statusWidth
            // 7.5: entrati via BBMD, com'e' andata l'iscrizione (senza, i Who-Is non partono)
            Pill {
                id: statusPill
                maxWidth: status.width
                readonly property bool viaBbmd: bacnet.foreignStatus.length > 0
                text: viaBbmd ? bacnet.foreignStatus
                    : bacnet.state === "running" ? (bacnet.demo ? qsTr("Demo attiva") : qsTr("Attivo"))
                    : bacnet.state === "starting" ? qsTr("Avvio…") : bacnet.state === "stopping" ? qsTr("Arresto…") : qsTr("Fermo")
                tone: viaBbmd ? (bacnet.foreignTone === "neutral" ? "info" : bacnet.foreignTone)
                    : bacnet.running ? "success" : root.locked ? "warning" : "neutral"
                pulse: bacnet.state === "starting" || bacnet.discovering || (viaBbmd && bacnet.foreignTone === "neutral")
            }
            Text {
                visible: !root.narrow && !root.compact
                width: root.statusWidth
                text: bacnet.running ? bacnet.endpointShort : root.demoOn ? qsTr("rete virtuale, ") + bacnet.demoDevices + qsTr(" dispositivi")
                    : root.mstpOn ? (root.f.mstpPort || "COM?") + " · MAC " + root.f.mstpMac : root.f.interface + ":" + root.f.port
                color: root.c.textMuted; font.pixelSize: 11; font.family: theme.mono; elide: Text.ElideRight
                // 7.14: tagliato con i puntini, al passaggio del mouse si legge intero
                HoverHandler { id: endpointHover; enabled: parent.truncated }
                ToolTip.visible: endpointHover.hovered && truncated
                ToolTip.delay: 300
                ToolTip.text: text
            }
        }

        AppButton {
            Layout.preferredWidth: root.narrow ? 112 : 132     // "Avvia" e "Ferma" sono corti
            implicitHeight: 38
            variant: bacnet.running ? "dangerSoft" : "primary"
            iconName: bacnet.running ? "" : ""
            text: bacnet.running ? qsTr("Ferma") : bacnet.state === "starting" ? qsTr("Avvio…") : qsTr("Avvia")
            working: bacnet.state === "starting"
            enabled: bacnet.state === "running" || bacnet.state === "stopped"
            onClicked: root.toggle()
        }
    }
}
