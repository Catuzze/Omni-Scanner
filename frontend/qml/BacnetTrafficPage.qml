import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// BACnet (7.0-beta2): il traffico dell'app, pacchetto per pacchetto
// (livello applicazione: servizio, invoke id, oggetto, errore), come il
// Traffico bus del Modbus. Per vedere tutta la rete c'è la pagina Cattura.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    property var toast: null

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Traffico BACnet")
            subtitle: qsTr("Le richieste di %1 e le risposte dei dispositivi, con servizio, oggetto ed errori").arg(theme.edition.name)
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.trafficOn
                tone: "success"
                pulse: true
                text: qsTr("In cattura")
            }
        }

        Card {
            cardKey: "traffic/table"
            cardLabel: qsTr("Pacchetti BACnet")
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                AppButton {
                    variant: bacnet.trafficOn ? "dangerSoft" : "primary"
                    iconName: bacnet.trafficOn ? "" : ""
                    text: bacnet.trafficOn ? qsTr("Ferma la cattura") : qsTr("Avvia la cattura")
                    onClicked: bacnet.toggleTraffic()
                }
                SearchField {
                    expandedWidth: 240
                    placeholder: qsTr("Filtra: indirizzo, servizio, oggetto")
                    value: root.f.trafficFilter
                    onEdited: bacnet.setField("trafficFilter", text)
                }
                Text {
                    Layout.fillWidth: true
                    text: bacnet.trafficTotal === 0 ? (bacnet.trafficOn ? qsTr("In attesa di pacchetti…") : qsTr("Avvia la cattura, poi usa le altre pagine: qui compare ogni pacchetto"))
                          : bacnet.traffic.count + qsTr(" mostrati di ") + bacnet.trafficTotal + qsTr(" catturati")
                    color: root.c.textMuted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                AppButton {
                    compact: true; variant: "ghost"; iconName: ""; text: qsTr("Esporta CSV")
                    enabled: bacnet.trafficTotal > 0
                    onClicked: csvDialog.open()
                }
                AppButton {
                    compact: true; variant: "ghost"; iconName: ""; text: qsTr("Svuota")
                    enabled: bacnet.trafficTotal > 0
                    onClicked: bacnet.clearTraffic()
                }
            }

            DataTable {
                settingsKey: "BacnetTraffic/0"
                id: table
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: bacnet.traffic
                rowHeight: 28
                emptyIcon: ""
                emptyTitle: qsTr("Nessun pacchetto")
                emptyText: bacnet.trafficOn ? qsTr("Fare una lettura o un Who-Is: i pacchetti compaiono qui.") : qsTr("La cattura è ferma.")
                readonly property var muted: function(v) { return root.c.textMuted }
                readonly property var dirColor: function(v) { return v === "→" ? root.c.accent : root.c.success }
                readonly property var kindColor: function(v) { return v === "errore" ? root.c.danger : root.c.textMuted }
                readonly property var serviceColor: function(v, row) { return row.kind === "errore" ? root.c.danger : root.c.text }
                columns: width >= 900 ? [
                    { title: qsTr("ORA"), role: "time", width: 110, mono: true, color: muted },
                    { title: "", role: "dir", width: 28, strong: true, color: dirColor },
                    { title: qsTr("INDIRIZZO"), role: "peer", width: 150, mono: true },
                    { title: qsTr("SERVIZIO"), role: "service", width: 230, strong: true, color: serviceColor },
                    { title: qsTr("ID"), role: "invoke", width: 44, mono: true, align: "right", color: muted },
                    { title: qsTr("TIPO"), role: "kind", width: 120, color: kindColor, translate: true },
                    { title: qsTr("DETTAGLIO"), role: "detail", flex: 1, min: 160, mono: true }
                ] : [
                    { title: qsTr("ORA"), role: "time", width: 100, mono: true, color: muted },
                    { title: "", role: "dir", width: 24, strong: true, color: dirColor },
                    { title: qsTr("INDIRIZZO"), role: "peer", width: 110, mono: true },
                    { title: qsTr("SERVIZIO"), role: "service", width: 190, strong: true, color: serviceColor },
                    { title: qsTr("DETTAGLIO"), role: "detail", flex: 1, min: 120, mono: true }
                ]
                onContextRequested: function(row, x, y) {
                    var r = bacnet.traffic.get(row)
                    backend.copyText([r.time, r.dir, r.peer, r.service, r.invoke, qsTr(r.kind), r.detail].join("\t"))
                    if (root.toast) root.toast.show(qsTr("Pacchetto copiato"), "success")
                }
            }
            Text {
                Layout.fillWidth: true
                text: qsTr("→ in uscita da %1, ← in arrivo. ID = invoke id: lega una richiesta confermata alla sua risposta. Clic destro: copia la riga.").arg(theme.edition.name)
                color: root.c.textFaint
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }
        }
    }

    // la tabella segue i pacchetti nuovi finché si è in fondo
    Connections {
        target: bacnet.traffic
        function onCountChanged() {
            var v = table.view
            if (!table.sorted && (v.atYEnd || v.contentHeight <= v.height + 40)) v.positionViewAtEnd()
        }
    }

    FileDialog {
        id: csvDialog
        title: qsTr("Esporta il traffico in CSV")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("CSV (*.csv)")]
        defaultSuffix: "csv"
        onAccepted: bacnet.exportTraffic(selectedFile)
    }
}
