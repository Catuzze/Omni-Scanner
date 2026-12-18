import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// BACnet (7.0): dispositivi BACnet simulati sulla rete, per provare un
// supervisore o una LogicMachine senza l'impianto. Con il profilo
// "Personalizzato" i punti li sceglie il tecnico (o li copia da un
// dispositivo letto in Esplora), e restano per i prossimi avvii.
// 7.11: piu' voci, ognuna si avvia e si ferma da sola: un dispositivo per IP del PC,
// un router BACnet simulato e i dispositivi dietro di lui (rete virtuale, come MS/TP).
// I campi sotto l'elenco sono della voce scelta.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    property var toast: null
    readonly property string kind: bacnet.simKind            // ip | router | routed
    // editor dei punti: solo a voce ferma e con il profilo personalizzato
    readonly property bool editing: !bacnet.simRunning && root.kind !== "router" && root.kind !== "bbmd"
                                    && root.f.simProfile === bacnet.customProfile
    // 7.24: carico COV (un profilo) e BBMD (un tipo di voce)
    readonly property bool covLoad: root.kind !== "router" && root.kind !== "bbmd" && root.f.simProfile === bacnet.covLoadProfile
    readonly property var cov: bacnet.simCov
    readonly property bool covShown: !!root.cov.running && (!!root.cov.load || root.cov.subscriptions > 0)
    function rateText(v) { return v >= 100 || v === 0 ? String(Math.round(v)) : v.toFixed(1) }
    // l'altezza che serve alla pagina, per lo scorrimento (Main.qml, ScrollPage)
    // 7.18-beta1 (grafica 3): i campi della voce e il modulo dei punti sono a comparsa
    readonly property int neededHeight: 720 + (root.covShown ? 120 : 0)
    // 7.12: avviare voci con IP che il PC non ha ancora: prima si chiede, poi l'app li
    // aggiunge alla scheda (un solo permesso di Windows) e le avvia; row -1 = tutte
    function startRows(row) {
        var ips = bacnet.simMissingIps(row)
        if (ips.length === 0) {
            if (row < 0) bacnet.startAllSims()
            else bacnet.toggleSimDevice(row)
            return
        }
        // 7.32: su Linux niente IP aggiunti alla scheda: la voce non parte e il motivo si legge sotto l'elenco
        if (!backend.platform.ipAlias) { bacnet.startSimsAddingIps(row); return }
        confirmStart.ask(ips.length === 1 ? qsTr("Aggiungere %1 alla scheda di rete?").arg(ips[0])
                                     : qsTr("Aggiungere %1 indirizzi alla scheda di rete?").arg(ips.length),
                    ips.length === 1
                    ? qsTr("Il PC non ha ancora questo indirizzo. L'app controlla che nessun altro dispositivo della rete lo usi, lo aggiunge alla scheda (Windows chiede il permesso di amministratore) e avvia il dispositivo. Resta fino al riavvio del PC, o fino a «Togli gli IP aggiunti».")
                    : root.ipsText(ips) + ". " + qsTr("Il PC non li ha ancora. L'app controlla che nessun altro dispositivo della rete li usi, li aggiunge alla scheda (Windows chiede il permesso di amministratore una volta sola) e avvia i dispositivi. Restano fino al riavvio del PC, o fino a «Togli gli IP aggiunti»."),
                    qsTr("Aggiungi e avvia"), function() { bacnet.startSimsAddingIps(row) })
    }
    // pochi indirizzi per esteso, tanti in breve (come nel registro)
    function ipsText(ips) {
        return ips.length <= 3 ? ips.join(", ") : qsTr("%1 indirizzi, da %2 a %3").arg(ips.length).arg(ips[0]).arg(ips[ips.length - 1])
    }
    function startOrStop(row) {
        var item = bacnet.simDevices.get(row)
        if (item.running) bacnet.toggleSimDevice(row)
        else root.startRows(row)
    }

    // la voce scelta in una riga, sotto l'elenco: occupato, errore, in rete, l'IP che manca
    readonly property string statusText: bacnet.simBusy.length ? bacnet.simBusy
        : bacnet.simError.length ? bacnet.simError
        : bacnet.simRunning ? qsTr("In rete su ") + bacnet.simEndpoint
        : root.kind === "routed" && !bacnet.simHasRouter ? qsTr("Serve un router BACnet simulato: Nuovo › Router BACnet.")
        : root.kind === "ip" && bacnet.simMissingIp.length && !bacnet.simMissingAdapter.length
          ? qsTr("%1 non è un indirizzo del PC e non è nella rete di nessuna sua scheda: scegli un indirizzo libero della rete dell'impianto.").arg(bacnet.simMissingIp)
        : root.kind === "ip" && bacnet.simMissingIp.length && !backend.platform.ipAlias
          ? qsTr("%1 non è un indirizzo di questo PC: su Linux l'app non lo aggiunge alla scheda. Scegli un indirizzo del PC o aggiungilo tu.").arg(bacnet.simMissingIp)
        : root.kind === "ip" && bacnet.simMissingIp.length
          ? qsTr("%1 non è ancora un indirizzo del PC: Avvia controlla che sia libero e lo aggiunge alla scheda «%2» (Windows chiede il permesso di amministratore), fino al riavvio del PC.").arg(bacnet.simMissingIp).arg(bacnet.simMissingAdapter)
        : qsTr("Fermo: con Modifica scegli indirizzo, nome e profilo, poi Avvia.")
    // come funziona il tipo di voce scelto (nel pannello Modifica)
    readonly property string kindText: root.kind === "bbmd"
        ? qsTr("Il BBMD inoltra i broadcast della sua sottorete (Who-Is, I-Am...) agli altri BBMD della BDT e ai Foreign Device iscritti, e accetta le iscrizioni. Sulla stessa sottorete ne basta uno: con due i broadcast arrivano doppi. La BDT si cambia da qui, non dalla rete; funziona finché l'app resta aperta.")
        : root.kind === "router"
        ? qsTr("Il router risponde su IP e porta; i dispositivi «Dietro il router» stanno sulla rete %1 (MAC 2, 3, …) e un client li trova con un Who-Is normale, come quelli di un bus MS/TP.").arg(root.f.simNetwork)
        : root.kind === "routed"
          ? (bacnet.simHasRouter ? qsTr("Sulla rete %1 del router simulato, MAC %2. Avviandolo parte anche il router, se è fermo.").arg(bacnet.simRouterNetwork).arg(bacnet.simMac)
                                 : qsTr("Serve un router BACnet simulato: Nuovo › Router BACnet."))
          : qsTr("Ogni dispositivo vuole un suo indirizzo IP, sulla stessa porta (di solito 47808). Si può scrivere un indirizzo libero della rete del PC: Avvia lo aggiunge alla scheda. Per leggerli da questo PC avvia BACnet con «Condividi porta».")

    property var pt: root.blank("analog-input", null)
    property int editRow: -1                       // -1 = punto nuovo
    readonly property string family: bacnet.pointFamily(pt.type)
    readonly property var stateList: String(pt.states || "").split(",").map(function(s) { return s.trim() })
                                     .filter(function(s) { return s.length > 0 })

    function set(key, value) { bacnet.setField(key, String(value)) }

    // un punto nuovo del tipo scelto; dal punto di prima tiene unità, stati e
    // comportamento se è della stessa famiglia (per inserire in fretta punti simili)
    function blank(kind, from) {
        var fam = bacnet.pointFamily(kind)
        var o = { type: kind, instance: String(bacnet.nextPointInstance(kind)), name: "",
                  units: fam === "analog" ? "degrees-celsius" : "", states: "",
                  value: fam === "analog" ? "0" : fam === "binary" ? "inactive" : "1",
                  behaviour: "fisso", min: "", max: "", period: "60" }
        if (from && bacnet.pointFamily(from.type) === fam) {
            o.units = from.units; o.states = from.states; o.behaviour = from.behaviour
            o.min = from.min; o.max = from.max; o.period = from.period
        }
        return o
    }
    function setPt(key, value) { var o = Object.assign({}, pt); o[key] = value; pt = o }
    function changeType(kind) {
        var o = blank(kind, pt)
        o.name = pt.name
        if (editRow >= 0) o.instance = pt.instance
        if (bacnet.pointFamily(kind) === family) o.value = pt.value
        pt = o
    }
    function startNew() { editRow = -1; table.currentRow = -1; pt = blank(pt.type, pt) }
    function load(row) {
        var p = bacnet.customPoint(row)
        if (p.type) { pt = p; editRow = row }
    }
    function savePoint() {
        var o = Object.assign({}, pt)
        if (family === "analog") o.units = unitsCombo.editText.trim()
        var changing = editRow >= 0
        if (bacnet.saveCustomPoint(o, editRow)) {
            startNew()
            if (changing) pointPanel.close()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Simulatore BACnet")
            subtitle: qsTr("Dispositivi BACnet/IP finti sulla rete: rispondono a Who-Is, letture, scritture e COV")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.simActive > 0
                tone: "success"
                pulse: true
                text: bacnet.simActive === 1 ? qsTr("1 in rete") : qsTr("%1 in rete").arg(bacnet.simActive)
            }
        }

        // --- 7.11: le voci del simulatore
        // 7.18-beta1 (grafica 3): i campi della voce scelta (IP, porta, istanza, nome, profilo) si
        // aprono con Modifica, sotto l'elenco con lo stato e Avvia/Ferma: la scheda che li teneva
        // sempre in vista non c'e' piu', e oggetti e comandi hanno l'altezza
        Card {
            cardKey: "sim/devices"
            Layout.fillWidth: true
            padding: 16
            title: qsTr("Dispositivi simulati")
            subtitle: qsTr("Doppio clic per avviarne o fermarne uno, tasto destro per le altre azioni")
            actions: [
                AppButton {
                    id: newButton
                    objectName: "simNewButton"
                    compact: true; variant: "secondary"; iconName: "\ue145"
                    text: qsTr("Nuovo")
                    onClicked: newMenu.popup(newButton, 0, newButton.height)
                },
                AppButton {
                    compact: true; variant: "ghost"; iconName: "\ue037"
                    text: qsTr("Avvia tutti")
                    enabled: bacnet.simActive < bacnet.simDevices.count && !bacnet.simBusy.length && bacnet.simStarting === 0
                    onClicked: root.startRows(-1)
                },
                AppButton {
                    compact: true; variant: "ghost"; iconName: "\ue047"
                    text: qsTr("Ferma tutti")
                    enabled: bacnet.simActive > 0
                    onClicked: bacnet.stopAllSims()
                },
                // 7.13: le azioni che tolgono (meno usate) in un menu, per non affollare la riga
                AppButton {
                    id: moreButton
                    objectName: "simMoreButton"
                    compact: true; variant: "ghost"; iconName: "\ue5d3"
                    ToolTip.visible: hovered
                    ToolTip.delay: 400
                    ToolTip.text: qsTr("Altre azioni")
                    onClicked: moreMenu.popup(moreButton, 0, moreButton.height)
                }
            ]
            DataTable {
                id: devTable
                objectName: "simDevicesTable"
                settingsKey: "BacnetSim/devices"
                Layout.fillWidth: true
                Layout.preferredHeight: 166         // quattro voci; con di piu' scorre (o si allunga in Personalizza)
                model: bacnet.simDevices
                rowHeight: 30
                currentRow: bacnet.simSelected
                emptyIcon: "\ue30d"
                emptyTitle: qsTr("Nessun dispositivo")
                readonly property var stateColor: function(v, row) {
                    return row.tone === "success" ? root.c.success : row.tone === "danger" ? root.c.danger
                         : row.tone === "warning" ? root.c.warning : row.tone === "info" ? root.c.accent : root.c.textMuted
                }
                readonly property var muted: function(v) { return root.c.textMuted }
                columns: [
                    { title: qsTr("STATO"), role: "state", width: 110, strong: true, color: stateColor },
                    { title: qsTr("TIPO"), role: "kindText", width: 140, color: muted },
                    { title: qsTr("ISTANZA"), role: "instance", width: 90, mono: true, strong: true },
                    { title: qsTr("NOME"), role: "name", flex: 1.2, min: 160 },
                    { title: qsTr("INDIRIZZO"), role: "address", flex: 1, min: 170, mono: true },
                    { title: qsTr("PROFILO"), role: "profile", flex: 1, min: 140, color: muted }
                ]
                onCurrentRowChanged: if (currentRow >= 0 && currentRow !== bacnet.simSelected) bacnet.selectSimDevice(currentRow)
                onActivated: function(row) { root.startOrStop(row) }
                onContextRequested: function(row, x, y) { devMenu.row = row; devMenu.popup() }
            }
            // la voce scelta: come sta (una riga, "Altro" per i messaggi lunghi), Modifica, Avvia/Ferma
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                HintText {
                    objectName: "simStatus"
                    Layout.alignment: Qt.AlignVCenter
                    text: root.statusText
                    color: bacnet.simBusy.length ? root.c.accent : bacnet.simError.length ? root.c.danger : root.c.textMuted
                    pixelSize: 12
                }
                OptionsButton {
                    id: editPanel
                    objectName: "simEdit"
                    Layout.alignment: Qt.AlignVCenter
                    iconName: "\ue3c9"
                    text: qsTr("Modifica")
                    panelTitle: root.kind === "router" ? qsTr("Router BACnet") : root.kind === "routed" ? qsTr("Dispositivo dietro il router")
                                : root.kind === "bbmd" ? qsTr("BBMD") : qsTr("Dispositivo su un IP del PC")
                    panelWidth: 600
                    GridLayout {
                        columns: 3
                        columnSpacing: 12
                        rowSpacing: 10
                        AppCombo {
                            visible: root.kind !== "routed"
                            label: qsTr("Indirizzo IP (del PC o da aggiungere)")
                            fieldWidth: 200
                            mono: true
                            editable: true
                            enabled: !bacnet.simRunning
                            model: bacnet.interfaces.map(function(i) { return i.value })
                            details: bacnet.interfaces.map(function(i) { return i.label.split("  ·  ")[1] || "" })
                            popupWidth: 340
                            value: root.f.simInterface
                            onAboutToOpen: bacnet.refreshInterfaces()
                            onActivated: function(v) { root.set("simInterface", v) }
                        }
                        AppField {
                            visible: root.kind !== "routed"
                            label: qsTr("Porta")
                            fieldWidth: 74
                            mono: true
                            enabled: !bacnet.simRunning
                            value: root.f.simPort
                            validator: IntValidator { bottom: 1; top: 65535 }
                            onEdited: root.set("simPort", text)
                        }
                        AppField {
                            label: qsTr("Istanza")
                            fieldWidth: 90
                            mono: true
                            enabled: !bacnet.simRunning
                            value: root.f.simInstance
                            onEdited: root.set("simInstance", text)
                        }
                        AppField {
                            label: qsTr("Nome")
                            fieldWidth: 230
                            enabled: !bacnet.simRunning
                            value: root.f.simName
                            onEdited: root.set("simName", text)
                        }
                        AppCombo {
                            visible: root.kind !== "router" && root.kind !== "bbmd"
                            label: qsTr("Profilo")
                            fieldWidth: 210
                            enabled: !bacnet.simRunning
                            model: bacnet.profiles
                            labels: bacnet.profiles.map(function(p) { return qsTr(p) })
                            value: root.f.simProfile
                            onActivated: function(v) { root.set("simProfile", v) }
                        }
                        AppField {
                            visible: root.kind === "router"
                            label: qsTr("Rete dietro il router")
                            fieldWidth: 90
                            mono: true
                            enabled: !bacnet.simRunning
                            value: root.f.simNetwork
                            validator: IntValidator { bottom: 1; top: 65534 }
                            onEdited: root.set("simNetwork", text)
                        }
                        // 7.24: la BDT del BBMD (lui c'e' sempre, per primo)
                        AppField {
                            objectName: "simPeersField"
                            visible: root.kind === "bbmd"
                            Layout.columnSpan: 3
                            label: qsTr("Altri BBMD della BDT (IP o IP:porta, separati da virgole)")
                            fieldWidth: 560
                            mono: true
                            enabled: !bacnet.simRunning
                            placeholder: "192.168.2.10, 192.168.3.10:47808"
                            value: root.f.simPeers
                            onEdited: root.set("simPeers", text)
                        }
                    }
                    // 7.24: carico COV: punti (da fermo), ritmo e modo (anche in rete)
                    RowLayout {
                        visible: root.covLoad
                        spacing: 12
                        AppField {
                            objectName: "simCovPointsField"
                            label: qsTr("Punti")
                            fieldWidth: 74
                            mono: true
                            enabled: !bacnet.simRunning
                            value: root.f.simCovPoints
                            validator: IntValidator { bottom: 1; top: 500 }
                            onEdited: root.set("simCovPoints", text)
                        }
                        AppField {
                            id: covRateField
                            objectName: "simCovRateField"
                            label: qsTr("Cambi al secondo")
                            fieldWidth: 110
                            mono: true
                            value: root.f.simCovRate
                            error: bacnet.simCovError.length > 0
                            // da fermo vale subito; in rete quando si conferma (Invio o uscendo dal campo)
                            onEdited: if (!bacnet.simRunning) root.set("simCovRate", text)
                            onAccepted: if (bacnet.simRunning) root.set("simCovRate", text)
                        }
                        AppCombo {
                            objectName: "simCovModeCombo"
                            label: qsTr("Come arrivano")
                            fieldWidth: 150
                            model: bacnet.covModes.map(function(m) { return m.value })
                            labels: bacnet.covModes.map(function(m) { return m.label })
                            value: root.f.simCovMode
                            onActivated: function(v) { root.set("simCovMode", v) }
                        }
                        AppButton {
                            Layout.alignment: Qt.AlignBottom
                            variant: "ghost"
                            compact: true
                            text: qsTr("Uguale per tutti")
                            ToolTip.visible: hovered
                            ToolTip.delay: 400
                            ToolTip.text: qsTr("Stessi cambi al secondo e stesso modo per tutti i dispositivi Carico COV dell'elenco, anche quelli in rete")
                            onClicked: bacnet.applyCovRateToAll()
                        }
                    }
                    Connections {
                        target: covRateField.field
                        function onEditingFinished() {
                            if (bacnet.simRunning && covRateField.text !== root.f.simCovRate) root.set("simCovRate", covRateField.text)
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: root.covLoad && bacnet.simCovError.length > 0
                        text: bacnet.simCovError
                        color: root.c.danger
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                    }
                    HintText {
                        visible: root.covLoad
                        text: qsTr("Ogni cambio manda una notifica a ogni iscrizione a quel punto, confermata o no come la chiede il supervisore. Costante: i cambi distribuiti nel secondo, al massimo 50 per punto. A raffica: tutti insieme una volta al secondo, al massimo uno per punto. Il PC ne regge circa un migliaio al secondo in tutto.")
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: bacnet.simRunning
                        text: root.covLoad ? qsTr("In rete: cambi al secondo e modo valgono subito; per il resto fermalo.")
                                           : qsTr("In rete: fermalo per cambiare questi campi.")
                        color: root.c.warning
                        font.pixelSize: 11
                    }
                    // 7.16: come si comporta il profilo (l'impianto dietro i punti)
                    HintText {
                        objectName: "simBehaviour"
                        visible: bacnet.simBehaviour.length > 0
                        text: bacnet.simBehaviour
                        color: root.c.textMuted
                    }
                    HintText { text: root.kindText }
                    HintText {
                        text: qsTr("Su un IP: un dispositivo per indirizzo del PC. Dietro il router: sulla rete virtuale del router BACnet simulato, come un bus MS/TP. Con il tasto destro su uno in rete simuli anche i problemi: non risponde, lento, scritture rifiutate, senza COV.")
                        visible: root.kind !== "bbmd"
                    }
                }
                AppButton {
                    objectName: "simToggleButton"
                    Layout.alignment: Qt.AlignVCenter
                    variant: bacnet.simRunning ? "dangerSoft" : "primary"
                    iconName: bacnet.simRunning ? "\ue047" : "\ue037"
                    text: bacnet.simRunning ? qsTr("Ferma") : qsTr("Avvia")
                    // in avvio in sottofondo (Avvia tutti): si aspetta che sia in rete
                    enabled: bacnet.simRunning || (!bacnet.simBusy.length
                             && !(bacnet.simStarting > 0 && bacnet.simDevices.get(bacnet.simSelected).tone === "info"))
                    onClicked: bacnet.simRunning ? bacnet.toggleSimulator() : root.startRows(bacnet.simSelected)
                }
            }
        }

        // 7.24: le notifiche COV della voce scelta (carico COV, o un dispositivo con iscrizioni)
        RowLayout {
            objectName: "simCovMetrics"
            Layout.fillWidth: true
            visible: root.covShown
            spacing: 16
            MetricCard {
                Layout.fillWidth: true
                icon: "\ue9e4"
                caption: qsTr("Cambi al secondo")
                value: root.cov.measured ? root.rateText(root.cov.changeRate) : "…"
                accent: root.cov.slow ? root.c.warning : root.c.accent
                detail: !root.cov.load ? qsTr("dal profilo")
                        : root.cov.slow ? qsTr("voluti %1: il PC non regge il ritmo").arg(root.rateText(root.cov.target))
                        : root.cov.capped ? qsTr("voluti %1, al massimo %2 con questi punti").arg(root.rateText(root.cov.target)).arg(root.cov.maxRate)
                        : qsTr("voluti %1").arg(root.rateText(root.cov.target))
            }
            MetricCard {
                Layout.fillWidth: true
                icon: "\ue7f4"
                caption: qsTr("Notifiche al secondo")
                value: root.cov.measured ? root.rateText(root.cov.sentRate) : "…"
                detail: qsTr("tutti i simulati: %1/s").arg(root.rateText(bacnet.simCovTotal))
            }
            MetricCard {
                Layout.fillWidth: true
                icon: "\ue157"
                caption: qsTr("Iscrizioni COV")
                value: String(root.cov.subscriptions || 0)
                detail: root.cov.subscriptions > 0
                        ? qsTr("%1 confermate, da %2").arg(root.cov.confirmedSubscriptions)
                              .arg(root.cov.subscribers === 1 ? qsTr("1 supervisore") : qsTr("%1 supervisori").arg(root.cov.subscribers))
                        : qsTr("nessun supervisore iscritto: non parte niente")
                accent: root.cov.subscriptions > 0 ? root.c.accent : root.c.warning
            }
            MetricCard {
                Layout.fillWidth: true
                icon: "\ue425"
                caption: qsTr("Tempo di risposta")
                value: root.cov.ackMs >= 0 ? qsTr("%1 ms").arg(root.cov.ackMs < 10 ? root.cov.ackMs.toFixed(1) : Math.round(root.cov.ackMs)) : "–"
                accent: root.cov.failed > 0 || root.cov.skipped > 0 ? root.c.danger : root.c.accent
                // senza risposta: scadute dopo i tentativi; non inviate: gia' 250 in attesa verso lo stesso supervisore
                detail: root.cov.confirmedSubscriptions === 0 ? qsTr("solo per le confermate")
                        : root.cov.failed + root.cov.skipped === 0
                          ? (root.cov.pending > 0 ? qsTr("%1 in attesa di risposta").arg(root.cov.pending) : qsTr("tutte con risposta"))
                        : qsTr("%1 senza risposta, %2 non inviate").arg(root.cov.failed).arg(root.cov.skipped)
            }
        }

        // 7.13: i pannelli si allargano trascinando il separatore (la larghezza resta)
        PaneSplit {
            id: simPanels
            settingsKey: "simulator"
            defaultWidth: 340
            Layout.fillWidth: true
            Layout.fillHeight: true

            // --- simulatore in rete (o profilo della Demo): gli oggetti dal vivo
            Card {
                cardKey: "sim/objects"
                shown: !root.editing && root.kind !== "bbmd"
                SplitView.fillWidth: true
                SplitView.minimumWidth: 360
                padding: 12
                title: qsTr("Oggetti del dispositivo simulato")
                subtitle: root.kind === "router" ? qsTr("Il router ha solo il suo dispositivo: i punti stanno nei dispositivi dietro di lui")
                          : root.covLoad ? qsTr("I punti cambiano al ritmo scelto; ogni cambio va a chi è iscritto")
                          : qsTr("Le misure seguono comandi e setpoint come in un impianto; tasto destro su un oggetto per simulare un guasto")
                DataTable {
                    id: objTable
                    objectName: "simObjectsTable"
                    settingsKey: "BacnetSim/0"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.simRows
                    emptyIcon: ""
                    emptyTitle: bacnet.simRunning ? qsTr("Nessun oggetto") : qsTr("Simulatore fermo")
                    emptyText: bacnet.simRunning ? "" : qsTr("Scegli i dati del dispositivo con Modifica, poi Avvia.")
                    readonly property var muted: function(v) { return root.c.textMuted }
                    readonly property var accent: function(v) { return root.c.accent }
                    readonly property var warn: function(v) { return root.c.warning }
                    readonly property var danger: function(v) { return root.c.danger }
                    columns: [
                        { title: qsTr("OGGETTO"), role: "object", width: 90, mono: true, strong: true },
                        { title: qsTr("NOME"), role: "name", flex: 1.2, min: 160 },
                        { title: qsTr("VALORE"), role: "value", flex: 1, min: 140, mono: true, strong: true, color: accent },
                        // 7.16: subito dopo il valore, cosi' si vede anche con la finestra stretta
                        // 7.17: titoli corti (si tagliavano), la spiegazione nel suggerimento
                        { title: qsTr("PROBLEMA"), role: "fault", flex: 0.6, min: 110, color: danger,
                          tip: qsTr("Il problema simulato sull'oggetto: tasto destro per cambiarlo") },
                        { title: qsTr("PRIORITÀ: VALORE"), role: "commanded", flex: 1, min: 150, mono: true, color: warn,
                          tip: qsTr("Scritto da un client, con la sua priorità: vince il numero più basso") }
                    ]
                    onContextRequested: function(row, x, y) { objMenu.row = row; objMenu.popup() }
                }
            }

            // --- profilo personalizzato: i punti, da scegliere prima di Avvia
            // 7.24: le tabelle del BBMD simulato
            Card {
                cardKey: "sim/bbmd"
                shown: root.kind === "bbmd"
                SplitView.fillWidth: true
                SplitView.minimumWidth: 360
                padding: 12
                title: qsTr("Tabelle del BBMD")
                subtitle: qsTr("La BDT con gli altri BBMD e i Foreign Device iscritti, dal vivo")
                DataTable {
                    objectName: "simBdtTable"
                    settingsKey: "BacnetSim/bdt"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 130
                    model: bacnet.simBdt
                    rowHeight: 28
                    emptyIcon: ""
                    emptyTitle: bacnet.simRunning ? qsTr("BDT vuota") : qsTr("BBMD fermo")
                    emptyText: bacnet.simRunning ? "" : qsTr("Scrivi gli altri BBMD con Modifica, poi Avvia.")
                    readonly property var muted: function(v) { return root.c.textMuted }
                    columns: [
                        { title: qsTr("BDT"), role: "address", flex: 1, min: 170, mono: true, strong: true },
                        { title: qsTr("CHI È"), role: "role", flex: 1, min: 120, color: muted }
                    ]
                }
                DataTable {
                    objectName: "simFdtTable"
                    settingsKey: "BacnetSim/fdt"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.simFdt
                    rowHeight: 28
                    emptyIcon: ""
                    emptyTitle: qsTr("Nessun Foreign Device iscritto")
                    readonly property var muted: function(v) { return root.c.textMuted }
                    columns: [
                        { title: qsTr("FOREIGN DEVICE"), role: "address", flex: 1, min: 170, mono: true, strong: true },
                        { title: qsTr("DURATA"), role: "ttl", width: 90, mono: true, color: muted,
                          tip: qsTr("La durata dell'iscrizione chiesta dal Foreign Device") },
                        { title: qsTr("RESTA"), role: "remaining", width: 90, mono: true,
                          tip: qsTr("Fra quanto il BBMD lo toglie, se non rinnova l'iscrizione (la durata più 5 s)") }
                    ]
                }
            }

            Card {
                cardKey: "sim/points"
                id: editor
                objectName: "customPointsCard"
                shown: root.editing
                SplitView.fillWidth: true
                SplitView.minimumWidth: 360
                padding: 12
                title: qsTr("Punti del profilo personalizzato")
                subtitle: qsTr("Valgono dal prossimo Avvia e restano salvati")

                Flow {
                    // in una fila che va a capo: nell'intestazione a finestra stretta non ci stavano
                    Layout.fillWidth: true
                    spacing: 8
                    // 7.18-beta1 (grafica 3): il modulo del punto a comparsa. Dal pulsante parte vuoto;
                    // doppio clic su un punto (o Modifica nel menu) lo apre su quel punto
                    OptionsButton {
                        id: pointPanel
                        objectName: "customPointAdd"
                        compact: true
                        variant: "secondary"
                        iconName: "\ue145"
                        text: qsTr("Aggiungi punto")
                        alignRight: false
                        panelTitle: root.editRow >= 0 ? qsTr("Modifica il punto") : qsTr("Punto nuovo")
                        panelWidth: 660
                        onOpening: root.startNew()
                        Flow {
                            id: form
                            objectName: "customPointForm"
                            Layout.fillWidth: true
                            spacing: 12
                            AppCombo {
                                label: qsTr("Tipo")
                                fieldWidth: 180
                                mono: true
                                model: bacnet.pointTypes
                                value: root.pt.type
                                onActivated: function(v) { root.changeType(v) }
                            }
                            AppField {
                                label: qsTr("Istanza")
                                fieldWidth: 80
                                mono: true
                                value: root.pt.instance
                                validator: IntValidator { bottom: 0; top: 4194302 }
                                onEdited: root.setPt("instance", text)
                            }
                            AppField {
                                label: qsTr("Nome")
                                fieldWidth: 190
                                placeholder: qsTr("Temperatura mandata")
                                value: root.pt.name
                                onEdited: root.setPt("name", text)
                                onAccepted: root.savePoint()
                            }
                            AppCombo {
                                id: unitsCombo
                                visible: root.family === "analog"
                                label: qsTr("Unità")
                                fieldWidth: 200
                                mono: true
                                editable: true
                                popupWidth: 300
                                model: bacnet.unitChoices
                                details: bacnet.unitChoices.map(function(u) { return bacnet.unitSymbol(u) })
                                value: root.pt.units
                                onActivated: function(v) { root.setPt("units", v) }
                            }
                            AppField {
                                visible: root.family !== "analog"
                                label: root.family === "binary" ? qsTr("Testi: spento, acceso") : qsTr("Stati, separati da virgole")
                                fieldWidth: 220
                                placeholder: root.family === "binary" ? qsTr("Ferma, In marcia") : qsTr("Off, Auto, Manuale")
                                value: root.pt.states
                                onEdited: root.setPt("states", text)
                            }
                            AppField {
                                visible: root.family !== "binary"
                                label: qsTr("Valore iniziale")
                                fieldWidth: 110
                                mono: true
                                placeholder: root.family === "analog" ? "21.5" : "1"
                                suffix: root.family === "analog" ? bacnet.unitSymbol(root.pt.units) : ""
                                value: root.pt.value
                                onEdited: root.setPt("value", text)
                                onAccepted: root.savePoint()
                            }
                            AppCombo {
                                visible: root.family === "binary"
                                label: qsTr("Valore iniziale")
                                fieldWidth: 210
                                model: ["inactive", "active"]
                                labels: root.stateList.length === 2
                                        ? [root.stateList[0] + " (inactive)", root.stateList[1] + " (active)"] : []
                                value: root.pt.value
                                onActivated: function(v) { root.setPt("value", v) }
                            }
                            Repeater {
                                // un elenco di comportamenti per famiglia: il modello di una tendina non cambia mai
                                model: ["analog", "binary", "multi"]
                                delegate: AppCombo {
                                    required property string modelData
                                    visible: root.family === modelData
                                    label: qsTr("Comportamento")
                                    fieldWidth: 140
                                    model: bacnet.pointBehaviours[modelData]
                                    value: root.pt.behaviour
                                    onActivated: function(v) { root.setPt("behaviour", v) }
                                }
                            }
                            AppField {
                                visible: root.family === "analog" && root.pt.behaviour !== "fisso"
                                label: qsTr("Minimo")
                                fieldWidth: 80
                                mono: true
                                value: root.pt.min
                                onEdited: root.setPt("min", text)
                            }
                            AppField {
                                visible: root.family === "analog" && root.pt.behaviour !== "fisso"
                                label: qsTr("Massimo")
                                fieldWidth: 80
                                mono: true
                                value: root.pt.max
                                onEdited: root.setPt("max", text)
                            }
                            AppField {
                                visible: root.pt.behaviour !== "fisso"
                                label: qsTr("Periodo")
                                fieldWidth: 80
                                mono: true
                                suffix: "s"
                                value: root.pt.period
                                onEdited: root.setPt("period", text)
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: bacnet.customError.length ? bacnet.customError
                                  : root.family === "analog"
                                    ? qsTr("Sinusoide, rampa e casuale restano fra minimo e massimo e si ripetono ogni periodo. ")
                                      + qsTr("Uscite e valori sono comandabili: un client che scrive con una priorità vince sulla simulazione finché non rilascia.")
                                    : root.family === "binary"
                                      ? qsTr("Alterna: acceso per metà periodo, spento per l'altra metà. Senza testi valgono active e inactive.")
                                      : qsTr("Cicla: passa allo stato successivo a ogni periodo. Il valore iniziale è il numero dello stato o il suo nome.")
                            color: bacnet.customError.length ? root.c.danger : root.c.textFaint
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            AppButton {
                                visible: root.editRow >= 0
                                variant: "ghost"
                                iconName: "\ue5cd"
                                text: qsTr("Annulla")
                                onClicked: { root.startNew(); pointPanel.close() }
                            }
                            Item { Layout.fillWidth: true }
                            AppButton {
                                objectName: "savePointButton"
                                variant: "primary"
                                iconName: root.editRow >= 0 ? "\ue5ca" : "\ue145"
                                text: root.editRow >= 0 ? qsTr("Salva il punto") : qsTr("Aggiungi")
                                onClicked: root.savePoint()
                            }
                        }
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: qsTr("Apri…")
                        onClicked: openPointsDialog.open()
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: qsTr("Salva…")
                        enabled: bacnet.customPoints.count > 0
                        onClicked: savePointsDialog.open()
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: qsTr("Copia da Esplora")
                        enabled: bacnet.copyableDevice.length > 0
                        ToolTip.visible: hovered
                        ToolTip.delay: 500
                        ToolTip.text: bacnet.copyableDevice.length
                                      ? qsTr("Copia i punti di ") + bacnet.copyableDevice + qsTr(" con i valori di adesso")
                                      : qsTr("Apri un dispositivo in Esplora e leggine gli oggetti")
                        onClicked: {
                            if (bacnet.customPoints.count === 0) { bacnet.copyDeviceToCustom(); root.startNew(); return }
                            confirm.ask(qsTr("Copiare i punti del dispositivo?"),
                                        qsTr("I punti di ") + bacnet.copyableDevice + qsTr(" prendono il posto dei ")
                                        + bacnet.customPoints.count + qsTr(" punti di adesso."),
                                        qsTr("Copia"), function() { bacnet.copyDeviceToCustom(); root.startNew() })
                        }
                    }
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""
                        text: qsTr("Svuota")
                        enabled: bacnet.customPoints.count > 0
                        onClicked: confirm.ask(qsTr("Togliere tutti i punti?"),
                                               qsTr("Il profilo personalizzato resta senza punti."),
                                               qsTr("Svuota"), function() { bacnet.clearCustomPoints(); root.startNew() })
                    }
                }

                DataTable {
                settingsKey: "BacnetSim/1"
                    id: table
                    objectName: "customPointsTable"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.customPoints
                    emptyIcon: ""
                    emptyTitle: qsTr("Nessun punto")
                    emptyText: qsTr("Aggiungi i punti con Aggiungi punto, apri un file .json oppure copiali da un dispositivo letto in Esplora.")
                    readonly property var muted: function(v) { return root.c.textMuted }
                    readonly property var accent: function(v) { return root.c.accent }
                    columns: [
                        { title: qsTr("OGGETTO"), role: "object", width: 90, mono: true, strong: true },
                        { title: qsTr("NOME"), role: "name", flex: 1.2, min: 150 },
                        { title: qsTr("VALORE INIZIALE"), role: "value", flex: 1, min: 120, mono: true, color: accent },
                        { title: qsTr("COMPORTAMENTO"), role: "behaviour", flex: 1.2, min: 150, color: muted }
                    ]
                    onCurrentRowChanged: if (currentRow >= 0) root.load(currentRow)
                    onActivated: function(row) { root.load(row); pointPanel.open() }
                    onContextRequested: function(row, x, y) { pointMenu.row = row; pointMenu.popup() }
                }
            }

            Card {
                cardKey: "sim/commands"
                SplitView.preferredWidth: simPanels.savedWidth
                SplitView.minimumWidth: 260
                SplitView.maximumWidth: Math.max(260, simPanels.width - 376)
                padding: 12
                title: qsTr("Comandi ricevuti")
                subtitle: qsTr("Ora, riavvii, comunicazione, allarmi riconosciuti, file, oggetti creati")
                DataTable {
                settingsKey: "BacnetSim/2"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.simEvents
                    rowHeight: 28
                    emptyIcon: ""
                    emptyTitle: qsTr("Nessun comando")
                    readonly property var muted: function(v) { return root.c.textMuted }
                    columns: [
                        { title: qsTr("ORA"), role: "time", width: 70, mono: true, color: muted },
                        { title: qsTr("COMANDO"), role: "text", flex: 1, min: 140 }
                    ]
                }
            }
        }
    }

    // 7.11: le voci del simulatore
    AppMenu {
        id: newMenu
        objectName: "simNewMenu"
        Action { text: qsTr("Dispositivo su un IP del PC"); onTriggered: { bacnet.addSimDevice("ip"); editPanel.open() } }
        Action {
            text: qsTr("Più dispositivi su IP consecutivi…")
            onTriggered: { rangeDialog.error = ""; rangeFirst.value = bacnet.simNextIp; rangeDialog.open() }
        }
        Action { text: bacnet.simHasRouter ? qsTr("Router BACnet (c'è già)") : qsTr("Router BACnet"); onTriggered: { bacnet.addSimDevice("router"); editPanel.open() } }
        Action { text: qsTr("Dispositivo dietro il router"); onTriggered: { bacnet.addSimDevice("routed"); editPanel.open() } }
        Action { objectName: "simNewBbmd"; text: qsTr("BBMD"); onTriggered: { bacnet.addSimDevice("bbmd"); editPanel.open() } }
    }
    AppMenu {
        id: moreMenu
        objectName: "simMoreMenu"
        Action {
            objectName: "simRemoveAllAction"
            text: qsTr("Togli tutti i dispositivi…")
            enabled: bacnet.simDevices.count > 1 && !bacnet.simBusy.length
            onTriggered: confirm.ask(qsTr("Togliere tutti i dispositivi simulati?"),
                                     qsTr("%1 dispositivi: quelli in rete si fermano, e tutti spariscono dall'elenco con i loro punti. Ne resta uno nuovo, sull'IP del PC.").arg(bacnet.simDevices.count)
                                     + (bacnet.simAddedIps.length
                                        ? " " + qsTr("Gli IP aggiunti alla scheda restano fino a «Togli gli IP aggiunti» o al riavvio del PC.") : ""),
                                     qsTr("Togli tutti"), function() { bacnet.removeAllSimDevices() })
        }
        Action {
            objectName: "simRemoveIpsAction"
            property bool hidden: !backend.platform.ipAlias      // 7.32: su Linux l'app non aggiunge IP
            text: bacnet.simAddedIps.length ? qsTr("Togli gli IP aggiunti (%1)…").arg(bacnet.simAddedIps.length)
                                            : qsTr("Togli gli IP aggiunti")
            enabled: bacnet.simAddedIps.length > 0 && !bacnet.simBusy.length
            onTriggered: confirm.ask(qsTr("Togliere gli IP aggiunti dalla scheda di rete?"),
                                     root.ipsText(bacnet.simAddedIps) + ". "
                                     + qsTr("I dispositivi che li usano si fermano. Windows chiede il permesso di amministratore."),
                                     qsTr("Togli"), function() { bacnet.removeAddedIps() })
        }
    }
    AppMenu {
        id: devMenu
        objectName: "simDeviceMenu"
        checks: true
        property int row: -1
        // letto all'apertura: la riga cambia contenuto (stato, problemi) senza cambiare numero
        property var item: ({})
        onAboutToShow: item = row >= 0 && row < bacnet.simDevices.count ? bacnet.simDevices.get(row) : ({})
        function has(fault) { return !!item.faults && item.faults.indexOf(fault) >= 0 }
        Action { text: devMenu.item.running ? qsTr("Ferma") : qsTr("Avvia"); onTriggered: root.startOrStop(devMenu.row) }
        Action { text: qsTr("Duplica"); enabled: devMenu.item.kind !== "router"; onTriggered: bacnet.duplicateSimDevice(devMenu.row) }
        // 7.16: problemi del dispositivo, solo in rete
        MenuSeparator {}
        Action { text: qsTr("Non risponde"); enabled: !!devMenu.item.running
                 checked: devMenu.has("offline"); onTriggered: bacnet.simDeviceFault(devMenu.row, "offline", !devMenu.has("offline")) }
        Action { text: qsTr("Risponde lento"); enabled: !!devMenu.item.running
                 checked: devMenu.has("slow"); onTriggered: bacnet.simDeviceFault(devMenu.row, "slow", !devMenu.has("slow")) }
        Action { text: qsTr("Rifiuta le scritture"); enabled: !!devMenu.item.running
                 checked: devMenu.has("readonly"); onTriggered: bacnet.simDeviceFault(devMenu.row, "readonly", !devMenu.has("readonly")) }
        Action { text: qsTr("Senza COV"); enabled: !!devMenu.item.running
                 checked: devMenu.has("nocov"); onTriggered: bacnet.simDeviceFault(devMenu.row, "nocov", !devMenu.has("nocov")) }
        MenuSeparator {}
        Action {
            text: qsTr("Rimuovi")
            enabled: bacnet.simDevices.count > 1
            onTriggered: {
                var row = devMenu.row
                confirm.ask(qsTr("Togliere «%1»?").arg(devMenu.item.name || ""),
                            devMenu.item.kind === "router" ? qsTr("I dispositivi dietro il router restano nell'elenco, ma non partono finché non c'è di nuovo un router.")
                                                           : qsTr("Si ferma, se è in rete, e sparisce dall'elenco con i suoi punti."),
                            qsTr("Togli"), function() { bacnet.removeSimDevice(row) })
            }
        }
    }
    Connections {
        target: bacnet
        function onSimChanged() { if (devTable.currentRow !== bacnet.simSelected) devTable.currentRow = bacnet.simSelected }
    }

    AppMenu {
        id: pointMenu
        property int row: -1
        Action { text: qsTr("Modifica"); onTriggered: { table.currentRow = pointMenu.row; root.load(pointMenu.row); pointPanel.open() } }
        Action {
            text: qsTr("Duplica")
            onTriggered: {
                root.load(pointMenu.row)
                root.editRow = -1
                table.currentRow = -1
                root.setPt("instance", String(bacnet.nextPointInstance(root.pt.type)))
                pointPanel.open()
            }
        }
        Action { text: qsTr("Rimuovi"); onTriggered: { bacnet.removeCustomPoint(pointMenu.row); root.startNew() } }
    }

    // 7.16: guasti di un oggetto del simulatore in rete
    AppMenu {
        id: objMenu
        objectName: "simObjectMenu"
        checks: true
        property int row: -1
        property var item: ({})
        onAboutToShow: item = row >= 0 && row < bacnet.simRows.count ? bacnet.simRows.get(row) : ({})
        Action { text: qsTr("Guasto"); enabled: !!objMenu.item.io; checked: !!objMenu.item.isFault
                 onTriggered: bacnet.simObjectFault(objMenu.row, "fault", !objMenu.item.isFault) }
        Action { text: qsTr("Bloccato: non cambia più"); enabled: !!objMenu.item.io
                 checked: !!objMenu.item.isFrozen; onTriggered: bacnet.simObjectFault(objMenu.row, "frozen", !objMenu.item.isFrozen) }
        Action { text: qsTr("Fuori servizio"); enabled: !!objMenu.item.io; checked: !!objMenu.item.isOos
                 onTriggered: bacnet.simObjectFault(objMenu.row, "oos", !objMenu.item.isOos) }
    }

    ConfirmDialog { id: confirm }
    ConfirmDialog { id: confirmStart; danger: false }

    // 7.12: più dispositivi "su un IP" in una volta, con indirizzi consecutivi
    OriginPopup {
        id: rangeDialog
        focus: true          // 7.18.4: senza, Esc non chiudeva il dialogo
        objectName: "simRangeDialog"
        property string error: ""
        anchors.centerIn: Overlay.overlay
        modal: true
        width: 520
        padding: 22
        background: GlassPanel { radius: 14; border.color: root.c.border }
        Overlay.modal: Rectangle { color: "#80000000" }
        function create() {
            error = bacnet.addSimRange(rangeFirst.text, rangeCount.text, rangeProfile.currentText || bacnet.profiles[0])
            if (!error.length) close()
        }
        ColumnLayout {
            width: parent.width
            spacing: 14
            Text {
                text: qsTr("Più dispositivi su IP consecutivi")
                color: root.c.text
                font.pixelSize: 16
                font.weight: Font.Bold
            }
            Text {
                Layout.fillWidth: true
                text: qsTr("Un dispositivo per indirizzo, dal primo in su, con lo stesso profilo e istanze diverse. Gli indirizzi che il PC non ha si aggiungono alla scheda con Avvia tutti (Windows chiede il permesso una volta sola).")
                color: root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            RowLayout {
                spacing: 12
                AppField { id: rangeFirst; label: qsTr("Primo indirizzo IP"); fieldWidth: 170; mono: true; placeholder: "192.168.1.201"
                           onAccepted: rangeDialog.create() }
                AppField { id: rangeCount; label: qsTr("Quanti"); fieldWidth: 70; mono: true; value: "5"
                           validator: IntValidator { bottom: 1; top: 100 }
                           onAccepted: rangeDialog.create() }
                AppCombo { id: rangeProfile; label: qsTr("Profilo"); fieldWidth: 200; model: bacnet.profiles
                           labels: bacnet.profiles.map(function(p) { return qsTr(p) }) }
            }
            Text {
                Layout.fillWidth: true
                visible: rangeDialog.error.length > 0
                text: rangeDialog.error
                color: root.c.danger
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                AppButton { variant: "ghost"; text: qsTr("Annulla"); onClicked: rangeDialog.close() }
                AppButton { objectName: "simRangeCreate"; variant: "primary"; text: qsTr("Crea"); onClicked: rangeDialog.create() }
            }
        }
    }

    FileDialog {
        id: savePointsDialog
        title: qsTr("Salva i punti del simulatore")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Punti del simulatore (*.json)")]
        defaultSuffix: "json"
        onAccepted: bacnet.saveCustomPointsFile(selectedFile)
    }

    FileDialog {
        id: openPointsDialog
        title: qsTr("Apri i punti del simulatore")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Punti del simulatore (*.json)"), qsTr("Tutti i file (*)")]
        onAccepted: { bacnet.openCustomPointsFile(selectedFile); root.startNew() }
    }
}
