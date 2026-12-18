import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

Item {
    id: root
    objectName: "networkPage"
    function showHost(ip) { hostFilter.text = ip; root.net.filterHosts(ip) }
    property bool activityView: false
    property var toast: null
    readonly property var net: backend.network
    readonly property var c: theme.c
    readonly property bool beforeScan: !activityView && !net.busy && !net.total && !net.found && !net.error
    signal openTraffic(bool bacnetTraffic)
    signal showPackets(string ip)          // 7.4: i pacchetti di un dispositivo, nella Cattura

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        // revamp: la stessa intestazione delle pagine Modbus e BACnet (prima un titolo a 26 px fatto
        // a mano e la spiegazione lunga a vista); la spiegazione in una riga con "Altro"
        PageHeader {
            Layout.fillWidth: true
            title: root.activityView ? qsTr("Attività di rete") : qsTr("Scanner IP")
        }
        HintText {
            text: root.activityView
                ? qsTr("Operazioni dello scanner e messaggi Modbus/BACnet dell'app. Ultime 3000 righe; la registrazione continua nelle altre schede.")
                : qsTr("Trova i dispositivi che rispondono al ping o a una porta TCP, fino a 1024 indirizzi. Con la Cattura accesa compaiono anche quelli che mandano pacchetti.")
            color: root.c.textMuted
            pixelSize: 12
        }
        Card {
            cardKey: (root.activityView ? "activity" : "scanner") + "/controls"
            cardLabel: qsTr("Scansione della rete")
            Layout.fillWidth: true
            shown: !root.activityView
            padding: 14
            RowLayout {
                Layout.fillWidth: true
                AppCombo {
                    id: iface
                    label: qsTr("Scheda di rete")
                    fieldWidth: 290
                    model: [qsTr("Routing automatico")].concat(root.net.interfaces.map(function(x) { return x.label }))
                    enabled: !root.net.busy
                    onActivated: {
                        if (currentIndex > 0) subnetField.text = root.net.interfaces[currentIndex - 1].subnet
                    }
                }
                AppField {
                    id: subnetField
                    objectName: "networkSubnet"
                    label: qsTr("Indirizzo o sottorete")
                    fieldWidth: 215; mono: true
                    placeholder: "192.168.1.0/24"
                    enabled: !root.net.busy
                    Component.onCompleted: {
                        if (root.net.interfaces.length) {
                            text = root.net.interfaces[0].subnet
                            iface.currentIndex = 1
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: root.net.busy ? qsTr("Ferma") : qsTr("Scansiona")
                    objectName: "networkScan"
                    working: root.net.busy
                    taskProgress: root.net.total ? root.net.done / root.net.total : -1
                    variant: root.net.busy ? "dangerSoft" : "primary"
                    iconName: root.net.busy ? "" : ""
                    Layout.alignment: Qt.AlignBottom
                    onClicked: {
                        if (root.net.busy) root.net.stop()
                        else root.net.start(subnetField.text, ports.text, timeout.text,
                            iface.currentIndex > 0 ? root.net.interfaces[iface.currentIndex - 1].ip : "")
                    }
                }
            }
            RowLayout {
                // a 1180 px piu' stretto: accanto c'e' lo stato della scansione
                AppField { id: ports; label: qsTr("Porte TCP"); text: "80,443,502,22,8080"; fieldWidth: root.width < 1100 ? 220 : 290; mono: true; enabled: !root.net.busy }
                AppField { id: timeout; label: qsTr("Timeout (s)"); text: "0.4"; fieldWidth: 100; enabled: !root.net.busy }
                Text {
                    Layout.fillWidth: true; Layout.alignment: Qt.AlignBottom
                    text: root.beforeScan ? qsTr("In attesa") : (root.net.total > 0 ? root.net.done + " / " + root.net.total + " · " : "")
                          + (root.net.busy ? qsTr("Scansione in corso") : qsTr("Pronto"))
                          + " · " + qsTr("%1 trovati").arg(root.net.found)
                          + (root.net.foundInTraffic > 0 ? " " + qsTr("(%1 solo dal traffico)").arg(root.net.foundInTraffic) : "")
                    color: root.c.textMuted; horizontalAlignment: Text.AlignRight
                    elide: Text.ElideLeft
                }
            }
            ProgressBar { Layout.fillWidth: true; from: 0; to: Math.max(1, root.net.total); value: root.net.done; visible: root.net.total > 0 }
        }
        Text { text: root.net.error; visible: text.length > 0; color: root.c.danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Card {
            cardKey: (root.activityView ? "activity" : "scanner") + "/hosts"
            cardLabel: qsTr("Host")
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 12
            RowLayout {
                Layout.fillWidth: true
                SearchField {
                    id: hostFilter
                    expandedWidth: 245
                    placeholder: qsTr("Filtra indirizzo, porta o testo")
                    onEdited: root.activityView ? root.net.filterActivity(text) : root.net.filterHosts(text)
                }
                AppButton {
                    visible: root.activityView
                    text: root.net.recording ? qsTr("Pausa") : qsTr("Registra")
                    onClicked: root.net.toggleRecording()
                }
                AppButton { visible: root.activityView; text: qsTr("Svuota"); variant: "ghost"; onClicked: root.net.clearActivity() }
                Pill {
                    visible: !root.activityView && root.net.capture.running
                    tone: "success"; pulse: true
                    text: qsTr("Cattura accesa")
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    text: qsTr("Esporta CSV")
                    enabled: table.model.count > 0
                    onClicked: csvDialog.open()
                }
            }
            DataTable {
                settingsKey: root.activityView ? "network/activity" : "network/hosts"
                id: table
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 160
                model: root.activityView ? root.net.activity : root.net.hosts
                emptyContent: root.beforeScan ? scanSummary : null
                Component {
                    id: scanSummary
                    ScanSummary {
                        subnet: subnetField.text
                        portCount: root.net.portCount(ports.text)
                        timeoutText: timeout.text
                    }
                }
                emptyTitle: root.activityView ? qsTr("Nessuna attività")
                          : root.net.found ? qsTr("Nessun risultato per il filtro")
                          : root.net.busy ? qsTr("Scansione in corso")
                          : root.net.error ? qsTr("Errore") : qsTr("Nessun dispositivo")
                emptyText: root.activityView ? qsTr("Avvia una scansione o usa Modbus e BACnet")
                         : root.net.found ? qsTr("Modifica o cancella il filtro.")
                         : root.net.busy || root.net.error ? ""
                         : root.net.done < root.net.total ? qsTr("Scansione interrotta")
                         : qsTr("Nessun indirizzo ha risposto. Controlla la sottorete e la scheda di rete.")
                readonly property var warnColor: function(v, row) { return row.tone === "warning" ? root.c.warning : root.c.text }
                readonly property var muted: function(v) { return root.c.textMuted }
                columns: root.activityView ? [
                    { title: qsTr("ORA"), role: "time", width: 105, mono: true },
                    { title: qsTr("PROTOCOLLO"), role: "protocol", width: 90 },
                    { title: qsTr("INDIRIZZO"), role: "peer", width: 160, mono: true },
                    { title: qsTr("ESITO"), role: "result", width: 145 },
                    { title: qsTr("DETTAGLIO"), role: "detail", flex: 1, min: 120 }
                ] : [
                    { title: "IP", role: "ip", width: 130, mono: true, strong: true, color: warnColor },
                    { title: qsTr("NOME"), role: "name", flex: 1, min: 110 },
                    { title: "MAC", role: "mac", width: 160, mono: true, color: warnColor },     // il MAC intero anche a 1180 px
                    { title: qsTr("PRODUTTORE"), role: "vendor", width: 130,
                      tip: qsTr("Produttore della scheda di rete, dal prefisso del MAC (elenco pubblico IEEE). Un MAC casuale o virtuale non dice il produttore.") },
                    { title: "RTT", role: "rtt", width: 75, mono: true, color: muted },
                    { title: qsTr("PORTE E SERVIZI"), role: "services", flex: 1, min: 110,
                      tip: qsTr("Porte TCP aperte (il servizio seguito da ? è suggerito dalla porta)") },
                    { title: qsTr("TROVATO CON"), role: "evidence", width: 120, color: muted }
                ]
                onActivated: function(row) {
                    var item = table.model.get(row)
                    if (root.activityView) {
                        details.text = Object.keys(item).map(function(k) { return k + ": " + item[k] }).join("\n")
                    } else {
                        details.text = [
                            "IP: " + item.ip,
                            qsTr("Nome") + ": " + (item.name || "—"),
                            "MAC: " + (item.mac || "—"),
                            qsTr("Produttore") + ": " + (item.vendor || "—"),
                            "RTT: " + item.rtt,
                            qsTr("Porte TCP") + ": " + (item.ports || "—"),
                            qsTr("Trovato con") + ": " + item.evidence
                        ].concat(item.note ? [item.note] : []).join("\n")
                    }
                    detailDialog.open()
                }
                onContextRequested: function(row, x, y) {
                    if (root.activityView) {
                        var item = table.model.get(row)
                        backend.copyText(Object.keys(item).map(function(k) { return item[k] }).join("\t"))
                        return
                    }
                    hostMenu.row = row
                    hostMenu.popup()
                }
            }
            Text {
                Layout.fillWidth: true
                text: root.activityView
                    ? qsTr("Questo registro descrive le operazioni dell'app. I pacchetti della rete sono nella pagina Cattura.")
                    : qsTr("Chi non risponde non compare, ma non per forza è spento. Il servizio seguito da ? è suggerito dalla porta. MAC dalla cache ARP o dal traffico. Doppio clic: dettagli; clic destro: pacchetti e copia.")
                color: root.c.textFaint; font.pixelSize: 11; wrapMode: Text.WordWrap
            }
            RowLayout {
                visible: root.activityView
                AppButton { text: qsTr("Traffico Modbus"); variant: "ghost"; onClicked: root.openTraffic(false) }
                AppButton { text: qsTr("Traffico BACnet"); variant: "ghost"; onClicked: root.openTraffic(true) }
            }
        }
    }
    AppMenu {
        id: hostMenu
        property int row: -1
        Action {
            text: qsTr("Mostra i pacchetti di questo dispositivo")
            onTriggered: root.showPackets(root.net.hosts.get(hostMenu.row).ip)
        }
        Action {
            text: qsTr("Copia l'indirizzo IP")
            onTriggered: backend.copyText(root.net.hosts.get(hostMenu.row).ip)
        }
        Action {
            text: qsTr("Copia la riga")
            onTriggered: {
                var r = root.net.hosts.get(hostMenu.row)
                backend.copyText([r.ip, r.name, r.mac, r.vendor, r.rtt, r.services, r.evidence].join("\t"))
            }
        }
    }
    FileDialog {
        id: csvDialog
        title: qsTr("Esporta CSV")
        fileMode: FileDialog.SaveFile
        nameFilters: ["CSV (*.csv)"]; defaultSuffix: "csv"
        onAccepted: root.net.exportCsv(selectedFile, root.activityView)
    }
    // dettaglio di una riga (doppio clic): con i colori del tema (il Dialog di base aveva intestazione e
    // pulsante bianchi anche nel tema scuro); i testi lunghi scorrono dentro
    OriginPopup {
        id: detailDialog
        objectName: "networkDetail"
        focus: true
        anchors.centerIn: Overlay.overlay
        modal: true
        width: Math.min(650, (Overlay.overlay ? Overlay.overlay.width : 800) - 80)
        height: Math.min(details.implicitHeight + 130, (Overlay.overlay ? Overlay.overlay.height : 700) - 60)
        padding: 20
        background: GlassPanel { radius: 14; border.color: root.c.border }
        Overlay.modal: Rectangle { color: "#80000000" }
        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Dettaglio")
                    color: root.c.text; font.pixelSize: 16; font.weight: Font.Bold
                    elide: Text.ElideRight
                }
                AppButton { variant: "ghost"; compact: true; iconName: ""; accessibleName: qsTr("Chiudi"); onClicked: detailDialog.close() }
            }
            Flickable {
                id: detailFlick
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: details.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar {}
                TextEdit {
                    id: details
                    width: detailFlick.width
                    readOnly: true
                    selectByMouse: true
                    textFormat: TextEdit.PlainText          // nomi e dati che arrivano dalla rete
                    wrapMode: TextEdit.Wrap
                    color: root.c.text
                    selectionColor: root.c.accent
                    selectedTextColor: root.c.onAccent
                    font.pixelSize: 13
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                AppButton { variant: "ghost"; text: qsTr("Copia"); onClicked: backend.copyText(details.text) }
                AppButton { variant: "primary"; text: qsTr("Chiudi"); onClicked: detailDialog.close() }
            }
        }
    }
}
