import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// BACnet (7.0): monitor dal vivo con le notifiche COV (o lettura periodica).
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    property var toast: null
    signal reveal(int instance, string key)     // mostra l'oggetto in Esplora
    property string chartMode: "Riga scelta"
    // RI-04 (ricontrollo della 7.18.2): get(i) e' una copia della riga. Riprendi cambia la chiave
    // dell'iscrizione (covKey) e lo stato senza cambiare numero di righe o scelta: prima il grafico
    // restava sulla chiave vecchia ("nessun valore") finche' non si cambiava modo. Ora le righe si
    // rileggono a ogni cambio del modello.
    // Revisione 7.18.4: il modello del Repeater erano le copie delle righe, rifatte a ogni valore
    // arrivato, e ogni valore distruggeva e ricreava tutti i grafici (sfarfallio, scorrimento che
    // tornava in cima). Ora il Repeater ha gli indici delle righe, che cambiano solo con righe
    // aggiunte o tolte (covStructure); ogni grafico rilegge la sua riga con covRevision.
    property int covRevision: 0
    property int covStructure: 0
    Connections {
        target: bacnet.cov
        function onDataChanged() { root.covRevision++ }
        function onRowsInserted() { root.covRevision++; root.covStructure++ }
        function onRowsRemoved() { root.covRevision++; root.covStructure++ }
        function onRowsMoved() { root.covRevision++; root.covStructure++ }
        function onModelReset() { root.covRevision++; root.covStructure++ }
    }
    // le righe da disegnare: quella scelta, oppure tutte (al massimo 8, una per grafico)
    readonly property var chartRows: {
        var out = []
        var structure = root.covStructure
        var n = bacnet.cov.count
        if (chartMode === "Nessuno") return out
        for (var i = 0; i < n; i++) {
            if (chartMode === "Tutte" ? out.length < 8 : i === Math.max(0, table.currentRow)) out.push(i)
        }
        return out
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Monitor COV")
            subtitle: qsTr("I valori arrivano quando cambiano (Change Of Value), senza interrogare di continuo")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.covActive > 0
                tone: "success"
                pulse: true
                text: bacnet.covActive + (bacnet.covActive === 1 ? qsTr(" oggetto") : qsTr(" oggetti"))
            }
            // 7.18.2 (BS-07): le righe ferme (BACnet fermato) si contano a parte e si riprendono
            Pill {
                objectName: "covStopped"
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.covStopped > 0
                tone: "neutral"
                text: bacnet.covStopped + (bacnet.covStopped === 1 ? qsTr(" fermo") : qsTr(" fermi"))
            }
        }

        Card {
            cardKey: "cov/table"
            cardLabel: qsTr("Oggetti nel monitor")
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                // 7.25: una riga con "Altro" (prima quattro righe a capo a 1180 px, che toglievano
                // spazio alla tabella), sulla linea dei campi accanto
                HintText {
                    objectName: "covHint"
                    Layout.alignment: Qt.AlignBottom
                    Layout.bottomMargin: 8
                    text: qsTr("Gli oggetti si aggiungono da Esplora (Al monitor, o clic destro su un oggetto o un gruppo). Se un dispositivo ")
                          + qsTr("non accetta l'iscrizione COV, il valore si legge ogni ") + root.f.covPoll + qsTr(" s.")
                    color: root.c.textMuted
                    pixelSize: 12
                }
                AppField {
                    label: qsTr("Lettura se niente COV")
                    suffix: "s"
                    fieldWidth: 70
                    mono: true
                    value: root.f.covPoll
                    onEdited: bacnet.setField("covPoll", text)
                }
                Segmented {
                    label: qsTr("Grafico")
                    options: ["Riga scelta", "Tutte", "Nessuno"]
                    current: root.chartMode
                    onPicked: function(v) { root.chartMode = v }
                }
                AppButton {
                    objectName: "covResumeAll"
                    Layout.alignment: Qt.AlignBottom
                    compact: true
                    visible: bacnet.covStopped > 0
                    variant: "secondary"
                    iconName: "\ue037"
                    text: qsTr("Riprendi")
                    enabled: bacnet.running
                    onClicked: bacnet.resumeAllCov()
                    ToolTip.visible: hovered; ToolTip.delay: 500
                    ToolTip.text: bacnet.running ? qsTr("Riprende le righe ferme, con il loro storico")
                                                 : qsTr("Avvia BACnet dalla barra in alto, poi Riprendi")
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    compact: true
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Togli")
                    enabled: table.currentRow >= 0
                    onClicked: { bacnet.unwatch(table.currentRow); table.currentRow = -1 }
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    compact: true
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Svuota")
                    enabled: bacnet.cov.count > 0
                    onClicked: bacnet.clearCov()
                }
            }

            DataTable {
                settingsKey: "BacnetCov/0"
                id: table
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: bacnet.cov
                emptyIcon: ""
                emptyTitle: qsTr("Nessun oggetto nel monitor")
                emptyText: qsTr("In Esplora: clic destro su un oggetto (o su un gruppo) e Aggiungi al monitor COV.")
                readonly property var muted: function(v) { return root.c.textMuted }
                // una riga ferma ha il valore dell'ultimo aggiornamento: in grigio, non come una misura di adesso
                readonly property var accent: function(v, row) { return row && row.mode === qsTr("fermo") ? root.c.textMuted : root.c.accent }
                readonly property var flagColor: function(v) { return root.c.danger }
                readonly property var modeColor: function(v, row) {
                    return row.error.length ? root.c.warning : v === "COV" ? root.c.success : root.c.textMuted
                }
                columns: width >= 1000 ? [
                    { title: qsTr("DISPOSITIVO"), role: "device", width: 110, mono: true, align: "right" },
                    { title: qsTr("OGGETTO"), role: "object", width: 90, mono: true, strong: true },
                    { title: qsTr("NOME"), role: "name", flex: 1.2, min: 150 },
                    { title: qsTr("VALORE"), role: "value", flex: 1, min: 120, mono: true, strong: true, color: accent },
                    { title: qsTr("UNITÀ"), role: "units", width: 60, color: muted },
                    { title: qsTr("STATO"), role: "flags", width: 110, color: flagColor },
                    { title: qsTr("MODO"), role: "mode", width: 130, color: modeColor },
                    { title: qsTr("AGGIORNATO"), role: "updated", width: 100, mono: true, color: muted },
                    { title: qsTr("N."), role: "count", width: 56, mono: true, align: "right", color: muted }
                ] : [
                    { title: qsTr("DISP."), role: "device", width: 70, mono: true, align: "right" },
                    { title: qsTr("OGGETTO"), role: "object", width: 80, mono: true, strong: true },
                    { title: qsTr("NOME"), role: "name", flex: 1, min: 120 },
                    { title: qsTr("VALORE"), role: "value", flex: 1, min: 100, mono: true, strong: true, color: accent },
                    { title: qsTr("MODO"), role: "mode", width: 110, color: modeColor },
                    { title: qsTr("AGG."), role: "updated", width: 80, mono: true, color: muted }
                ]
                onContextRequested: function(row, x, y) { menu.row = row; menu.popup() }
                onActivated: function(row) { var r = bacnet.cov.get(row); root.reveal(r.device, r.key || "") }
                Connections {
                    target: bacnet
                    // la riga aggiunta o ripresa e' quella del grafico (prima restava il grafico vecchio)
                    function onCovFocus(row) { table.currentRow = row }
                }
            }

            // grafici: uno per oggetto, ognuno con la sua scala
            Flickable {
                id: charts
                Layout.fillWidth: true
                Layout.preferredHeight: root.chartRows.length === 0 ? 0 : Math.min(root.height * 0.42, root.chartRows.length > 1 ? 380 : 230)
                visible: root.chartRows.length > 0
                clip: true
                contentHeight: chartGrid.height
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar {}
                Grid {
                    id: chartGrid
                    width: charts.width
                    columns: root.chartRows.length > 1 && charts.width > 900 ? 2 : 1
                    columnSpacing: 18
                    rowSpacing: 14
                    Repeater {
                        model: root.chartRows
                        delegate: TimeChart {
                            // la riga, riletta a ogni cambio del modello (RI-04): modelData e' l'indice
                            readonly property var row: root.covRevision >= 0 && modelData < bacnet.cov.count
                                                       ? bacnet.cov.get(modelData) : ({})
                            width: (chartGrid.width - (chartGrid.columns - 1) * chartGrid.columnSpacing) / chartGrid.columns
                            height: root.chartRows.length > 1 ? 170 : Math.max(170, charts.height)
                            compact: root.chartRows.length > 1
                            title: "device," + row.device + "  " + row.object + "  " + row.name
                                   + (row.mode === qsTr("fermo") ? qsTr("  ·  fermo, ultimo valore alle %1").arg(row.updated || "—") : "")
                            objectName: "covChart"
                            unit: row.units
                            stepped: !!row.stepped
                            stale: row.mode === qsTr("fermo")
                            revision: bacnet.covHistoryRevision
                            points: bacnet.covHistoryRevision >= 0 ? bacnet.covHistory(row.covKey) : []
                        }
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                visible: table.currentRow >= 0 && table.currentRow < bacnet.cov.count && bacnet.cov.get(table.currentRow).error.length > 0
                text: visible ? bacnet.cov.get(table.currentRow).error : ""
                color: root.c.warning
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }
        }
    }

    AppMenu {
        id: menu
        property int row: -1
        Action { text: qsTr("Mostra in Esplora"); onTriggered: { var r = bacnet.cov.get(menu.row); root.reveal(r.device, r.key || "") } }
        Action { text: qsTr("Riprendi"); enabled: bacnet.running && menu.row >= 0 && menu.row < bacnet.cov.count
                                                   && bacnet.cov.get(menu.row).mode === qsTr("fermo")
                 onTriggered: bacnet.resumeCov(menu.row) }
        Action { text: qsTr("Togli dal monitor"); onTriggered: bacnet.unwatch(menu.row) }
        Action { text: qsTr("Copia il valore"); onTriggered: backend.copyText(bacnet.cov.get(menu.row).value) }
    }
}
