import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// BACnet (7.0-beta2): allarmi ed eventi: riepilogo dei dispositivi
// (GetEventInformation), riconoscimento (AcknowledgeAlarm) e notifiche ricevute
// dopo l'iscrizione alle notification class del dispositivo.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    property var toast: null
    signal reveal(int instance, string key)     // mostra l'oggetto in Esplora

    onVisibleChanged: if (visible) bacnet.markNotificationsRead()
    Connections {
        target: bacnet
        function onNotificationsChanged() { if (root.visible) bacnet.markNotificationsRead() }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Allarmi")
            subtitle: qsTr("Allarmi attivi e da riconoscere, riconoscimento e notifiche in arrivo")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.alarmCount > 0
                tone: "danger"
                text: bacnet.alarmCount + (bacnet.alarmCount === 1 ? qsTr(" attivo") : qsTr(" attivi"))
            }
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.unackedCount > 0
                tone: "warning"
                text: bacnet.unackedCount + qsTr(" da riconoscere")
            }
            // 7.18.2 (BS-08): quanti dispositivi hanno risposto all'ultima lettura
            Pill {
                objectName: "alarmsCoverage"
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.alarmsCoverage.length > 0
                tone: bacnet.alarmsStatus === "failed" ? "danger" : bacnet.alarmsStatus === "partial" ? "warning" : "neutral"
                text: bacnet.alarmsStatus === "failed" ? qsTr("Esito sconosciuto · %1").arg(bacnet.alarmsCoverage)
                      : bacnet.alarmsStatus === "partial" ? qsTr("Incompleta · %1").arg(bacnet.alarmsCoverage)
                      : bacnet.alarmsCoverage
            }
        }

        Card {
            cardKey: "alarms/filter"
            cardLabel: qsTr("Filtro e azioni")
            Layout.fillWidth: true
            padding: 16
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Segmented {
                    label: qsTr("Dispositivi")
                    options: ["tutti", "dispositivo aperto"]
                    current: root.f.alarmScope
                    onPicked: function(v) { bacnet.setField("alarmScope", v) }
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "ghost"
                    iconName: bacnet.subscriptions[String(bacnet.device)] ? "" : ""
                    text: bacnet.subscriptions[String(bacnet.device)] ? qsTr("Non ricevere più le notifiche") : qsTr("Ricevi le notifiche")
                    enabled: bacnet.running && bacnet.device >= 0
                    onClicked: bacnet.subscribeAlarms(!bacnet.subscriptions[String(bacnet.device)])
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                    ToolTip.text: qsTr("Aggiunge %1 fra i destinatari delle notification class del dispositivo aperto").arg(theme.edition.name)
                                  + (bacnet.device >= 0 ? qsTr(" (device,") + bacnet.device + ")" : "")
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Riconosci tutti")
                    enabled: bacnet.running && bacnet.unackedCount > 0
                    onClicked: bacnet.acknowledgeAll()
                }
                // lettura non riuscita o incompleta: spesso dopo un riavvio di BACnet i dispositivi
                // vanno cercati di nuovo; il comando e' qui, non solo in Esplora
                AppButton {
                    objectName: "alarmsDiscover"
                    Layout.alignment: Qt.AlignBottom
                    visible: bacnet.alarmsStatus === "failed" || bacnet.alarmsStatus === "partial"
                    variant: "secondary"
                    iconName: "\ue8b6"
                    text: bacnet.discovering ? qsTr("Ricerca…") : qsTr("Cerca i dispositivi")
                    working: bacnet.discovering
                    enabled: bacnet.running && !bacnet.discovering
                    onClicked: bacnet.discover()
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "primary"
                    iconName: ""
                    text: bacnet.alarmsLoading ? qsTr("Lettura…") : qsTr("Leggi gli allarmi")
                    enabled: bacnet.running && !bacnet.alarmsLoading
                    onClicked: bacnet.refreshAlarms()
                }
            }
            Text {
                Layout.fillWidth: true
                text: !bacnet.running ? qsTr("Avvia BACnet dalla barra in alto e cerca i dispositivi (Who-Is).")
                      : bacnet.alarmsPhase.length ? bacnet.alarmsPhase
                      : qsTr("Leggi gli allarmi chiede a ogni dispositivo trovato quali oggetti sono in allarme o hanno ")
                        + qsTr("transizioni da riconoscere (GetEventInformation, o GetAlarmSummary se non lo ha).")
                color: !bacnet.running ? root.c.textMuted : bacnet.alarmsStatus === "failed" ? root.c.danger
                       : bacnet.alarmsStatus === "partial" ? root.c.warning : root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            Text {
                Layout.fillWidth: true
                visible: Object.keys(bacnet.subscriptions).length > 0
                text: {
                    var out = []
                    for (var k in bacnet.subscriptions) out.push("device," + k + qsTr(" (classi ") + bacnet.subscriptions[k] + ")")
                    return qsTr("Notifiche in arrivo da: ") + out.join(", ")
                }
                color: root.c.success
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
        }

        // 7.13: i pannelli si allargano trascinando il separatore (la larghezza resta)
        PaneSplit {
            id: alarmPanels
            settingsKey: "alarms"
            defaultWidth: 400
            Layout.fillWidth: true
            Layout.fillHeight: true

            Card {
                cardKey: "alarms/list"
                SplitView.fillWidth: true
                SplitView.minimumWidth: 360
                padding: 12
                title: qsTr("Allarmi")
                subtitle: qsTr("Clic destro: riconosci, apri il dispositivo")
                actions: [
                    AppButton {
                        compact: true
                        variant: "secondary"
                        iconName: ""
                        text: qsTr("Riconosci")
                        enabled: bacnet.running && table.currentRow >= 0 && table.currentRow < bacnet.alarms.count
                                 && bacnet.alarms.get(table.currentRow).needsAck
                        onClicked: bacnet.acknowledgeAlarm(table.currentRow)
                    }
                ]
                DataTable {
                settingsKey: "BacnetAlarms/0"
                    id: table
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.alarms
                    emptyIcon: ""
                    // 7.18.2 (BS-08): "Nessun allarme" solo se i dispositivi hanno risposto
                    emptyTitle: bacnet.alarmsLoading ? qsTr("Lettura in corso")
                                : bacnet.alarmsStatus === "failed" ? qsTr("Esito sconosciuto") : qsTr("Nessun allarme")
                    emptyText: bacnet.alarmsStatus === "failed"
                               ? qsTr("Nessun dispositivo ha risposto: gli allarmi non si conoscono. Cerca i dispositivi e rileggi.")
                               : bacnet.alarmsStatus === "partial" ? qsTr("Nessun allarme nei dispositivi letti; gli altri non hanno risposto.")
                               : bacnet.alarmsPhase.length ? qsTr("Nessun oggetto in allarme o da riconoscere.") : qsTr("Premi Leggi gli allarmi.")
                    rowNote: function(row) { return row.stale ? qsTr("Non aggiornato: il dispositivo non ha risposto all'ultima lettura") : "" }
                    readonly property var muted: function(v) { return root.c.textMuted }
                    readonly property var stateColor: function(v, row) { return row.state === "normal" ? root.c.success : root.c.danger }
                    readonly property var ackColor: function(v, row) { return row.stale ? root.c.textMuted : row.needsAck ? root.c.warning : root.c.textMuted }
                    columns: width >= 900 ? [
                        { title: qsTr("DISPOSITIVO"), role: "device", width: 100, mono: true, align: "right" },
                        { title: qsTr("OGGETTO"), role: "short", width: 80, mono: true, strong: true },
                        { title: qsTr("NOME"), role: "name", flex: 1.2, min: 130 },
                        { title: qsTr("STATO"), role: "stateText", width: 130, color: stateColor },
                        { title: qsTr("VALORE"), role: "value", width: 90, mono: true },
                        { title: qsTr("DALLE"), role: "time", width: 150, mono: true, color: muted },
                        { title: qsTr("RICONOSCIMENTO"), role: "ackText", flex: 1, min: 150, color: ackColor }
                    ] : [
                        { title: qsTr("DISP."), role: "device", width: 70, mono: true, align: "right" },
                        { title: qsTr("OGGETTO"), role: "short", width: 70, mono: true, strong: true },
                        { title: qsTr("STATO"), role: "stateText", width: 120, color: stateColor },
                        { title: qsTr("RICONOSCIMENTO"), role: "ackText", flex: 1, min: 120, color: ackColor }
                    ]
                    onContextRequested: function(row, x, y) { menu.row = row; menu.popup() }
                    onActivated: function(row) { var r = bacnet.alarms.get(row); root.reveal(r.device, r.object) }
                }
            }

            Card {
                cardKey: "alarms/notifications"
                SplitView.preferredWidth: alarmPanels.savedWidth
                SplitView.minimumWidth: 300
                SplitView.maximumWidth: Math.max(300, alarmPanels.width - 376)
                padding: 12
                title: qsTr("Notifiche ricevute") + (bacnet.notifications.count ? " (" + bacnet.notifications.count + ")" : "")
                subtitle: qsTr("Arrivano dai dispositivi a cui ci si è iscritti (Ricevi le notifiche)")
                actions: [
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""; text: qsTr("Svuota")
                        enabled: bacnet.notifications.count > 0
                        onClicked: bacnet.clearNotifications()
                    }
                ]
                ListView {
                    id: notes
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 6
                    model: bacnet.notifications
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: AppScrollBar {}
                    delegate: Rectangle {
                        required property var model
                        width: notes.width
                        height: noteCol.implicitHeight + 14
                        radius: 8
                        color: root.c.surface2
                        Rectangle {
                            width: 3; height: parent.height - 12; y: 6; x: 4; radius: 2
                            color: model.tone === "success" ? root.c.success : model.tone === "danger" ? root.c.danger : root.c.warning
                        }
                        Column {
                            id: noteCol
                            x: 14; y: 7
                            width: parent.width - 22
                            spacing: 2
                            Text {
                                width: parent.width
                                text: model.time + qsTr("  ·  device,") + model.device + " " + model.object + (model.name ? "  " + model.name : "")
                                color: root.c.textMuted
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                text: model.notifyType + ": " + model.change
                                color: root.c.text
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                width: parent.width
                                visible: text.length > 0
                                text: [model.values, model.message].filter(function(s) { return s && s.length }).join("  ·  ")
                                color: root.c.textMuted
                                font.pixelSize: 11
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                    Column {
                        anchors.centerIn: parent
                        visible: notes.count === 0
                        spacing: 6
                        width: Math.min(300, notes.width - 20)
                        Icon { anchors.horizontalCenter: parent.horizontalCenter; name: ""; size: 26; color: root.c.textFaint }
                        Text {
                            width: parent.width
                            text: qsTr("Nessuna notifica. Apri un dispositivo e premi Ricevi le notifiche: %1 si aggiunge ai destinatari delle sue notification class.").arg(theme.edition.name)
                            color: root.c.textMuted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                            horizontalAlignment: Text.AlignHCenter
                        }
                    }
                }
            }
        }
    }

    AppMenu {
        id: menu
        property int row: -1
        Action {
            text: qsTr("Riconosci")
            enabled: menu.row >= 0 && menu.row < bacnet.alarms.count && bacnet.alarms.get(menu.row).needsAck
            onTriggered: bacnet.acknowledgeAlarm(menu.row)
        }
        Action { text: qsTr("Mostra in Esplora"); onTriggered: { var r = bacnet.alarms.get(menu.row); root.reveal(r.device, r.object) } }
        Action {
            text: qsTr("Copia la riga")
            onTriggered: {
                var r = bacnet.alarms.get(menu.row)
                backend.copyText("device," + r.device + "\t" + r.short + "\t" + r.name + "\t" + r.stateText + "\t" + r.value + "\t" + r.time + "\t" + r.ackText)
            }
        }
    }
}
