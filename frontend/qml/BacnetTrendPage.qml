import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// BACnet (7.0-beta2): i registri (trend log) di un dispositivo, letti con
// ReadRange: grafico, tabella dei record ed export CSV.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: bacnet.fields
    readonly property var info: bacnet.trendInfo
    readonly property var labels: bacnet.trendObjects.map(function(o) { return o.label })
    property var toast: null
    // 7.0-beta4: dentro Esplora (dettaglio dell'oggetto) senza testata e senza scelta del registro
    property bool embedded: false
    readonly property bool wide: width >= 760

    function keyAt(i) { return i >= 0 && i < bacnet.trendObjects.length ? bacnet.trendObjects[i].key : "" }
    function open(key) {
        for (var i = 0; i < bacnet.trendObjects.length; i++)
            if (bacnet.trendObjects[i].key === key) picker.currentIndex = i
        bacnet.openTrend(key)
    }
    function saveCsv() { csvDialog.open() }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            visible: !root.embedded
            title: qsTr("Registri")
            subtitle: bacnet.device >= 0 ? qsTr("Trend log di ") + bacnet.deviceTitle
                                         : qsTr("Apri prima un dispositivo nella pagina Dispositivi")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: bacnet.trendLoading
                tone: "success"
                pulse: true
                text: qsTr("Lettura in corso")
            }
        }

        Card {
            cardKey: "trend/picker"
            cardLabel: qsTr("Registro da leggere")
            Layout.fillWidth: true
            padding: 16
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                AppCombo {
                    id: picker
                    visible: !root.embedded
                    label: qsTr("Registro")
                    fieldWidth: 320
                    model: root.labels
                    enabled: root.labels.length > 0
                    onActivated: bacnet.openTrend(root.keyAt(currentIndex))
                }
                AppField {
                    label: qsTr("Record da leggere (gli ultimi)")
                    fieldWidth: 110
                    mono: true
                    value: root.f.trendLimit
                    onEdited: bacnet.setField("trendLimit", text)
                    onAccepted: bacnet.openTrend(root.embedded ? bacnet.objectKey : root.keyAt(picker.currentIndex))
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "primary"
                    iconName: ""
                    text: bacnet.trendKey.length ? qsTr("Rileggi") : qsTr("Leggi")
                    enabled: bacnet.running && root.labels.length > 0 && !bacnet.trendLoading
                    onClicked: bacnet.openTrend(root.embedded ? bacnet.objectKey : root.keyAt(Math.max(0, picker.currentIndex)))
                }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Esporta CSV")
                    enabled: bacnet.trendRows.count > 0
                    onClicked: root.saveCsv()
                }
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                text: root.embedded ? bacnet.trendPhase
                      : bacnet.device < 0 ? qsTr("Apri un dispositivo in Esplora: qui compaiono i suoi trend log.")
                      : root.labels.length === 0 ? qsTr("Il dispositivo aperto non ha trend log.")
                      : bacnet.trendPhase.length ? bacnet.trendPhase
                      : qsTr("Scegli un registro e premi Leggi: si leggono gli ultimi record con ReadRange (a blocchi).")
                color: bacnet.trendPhase.indexOf(qsTr("non letto")) >= 0 ? root.c.danger : root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                visible: bacnet.trendKey.length > 0 && root.info.name !== undefined
                Repeater {
                    model: root.info.name === undefined ? [] : [
                        qsTr("Registra: ") + (root.info.seriesText || "—"),
                        qsTr("Ogni ") + (root.info.intervalText || "—") + " · " + (root.info.logging || ""),
                        qsTr("Memoria: ") + root.info.recordCount + qsTr(" di ") + root.info.bufferSize + qsTr(" record")
                            + (root.info.stopWhenFull ? qsTr(" (si ferma quando è piena)") : qsTr(" (ad anello)")),
                        qsTr("Totale registrati: ") + root.info.total,
                        root.info.enabled === false ? qsTr("Registrazione ferma") : qsTr("Registrazione attiva")
                    ]
                    delegate: Rectangle {
                        height: 26
                        width: chip.implicitWidth + 20
                        radius: 13
                        color: root.c.surface2
                        border.color: root.c.border
                        Text {
                            id: chip
                            anchors.centerIn: parent
                            text: modelData
                            color: modelData === qsTr("Registrazione ferma") ? root.c.warning : root.c.textMuted
                            font.pixelSize: 11
                        }
                    }
                }
            }
        }

        // grafico e record affiancati; su una colonna quando lo spazio è stretto (Esplora)
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            columnSpacing: 16
            rowSpacing: 16

            Card {
                cardKey: "trend/chart"
                Layout.fillWidth: true
                Layout.fillHeight: true
                // 7.14.2: almeno quanto serve al grafico con gli orari sotto (in Esplora, su una colonna,
                // la scheda restava a 240 e il grafico finiva tagliato, con lo scorrimento dentro)
                minHeight: implicitHeight
                padding: 16
                title: qsTr("Andamento")
                subtitle: bacnet.trendSeries.length > 1 ? qsTr("Un grafico per grandezza: ognuna con la sua scala")
                                                        : qsTr("Passa col mouse sul grafico per leggere il valore")
                Flickable {
                    id: charts
                    objectName: "trendCharts"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 220
                    clip: true
                    contentHeight: chartCol.height
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: AppScrollBar {}
                    Column {
                        id: chartCol
                        width: charts.width
                        spacing: 18
                        Repeater {
                            model: bacnet.trendSeries
                            delegate: TimeChart {
                                width: chartCol.width
                                height: bacnet.trendSeries.length === 1 ? Math.max(220, charts.height) : Math.max(170, (charts.height - 18 * (bacnet.trendSeries.length - 1)) / bacnet.trendSeries.length)
                                title: modelData.label
                                unit: modelData.units
                                points: modelData.points
                                stepped: !!modelData.stepped
                                compact: bacnet.trendSeries.length > 1
                            }
                        }
                    }
                    Column {
                        anchors.centerIn: parent
                        visible: bacnet.trendSeries.length === 0
                        spacing: 8
                        Icon { anchors.horizontalCenter: parent.horizontalCenter; name: ""; size: 30; color: root.c.textFaint }
                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: bacnet.trendLoading ? qsTr("Lettura in corso") : qsTr("Nessun registro letto")
                            color: root.c.textMuted
                            font.pixelSize: 13
                        }
                    }
                }
            }

            Card {
                cardKey: "trend/records"
                Layout.fillWidth: !root.wide
                Layout.preferredWidth: root.wide ? Math.min(root.info.multiple ? 520 : 430, Math.max(330, parent.width * (root.info.multiple ? 0.4 : 0.32))) : -1
                Layout.fillHeight: true
                minHeight: root.wide ? 0 : 260
                padding: 12
                title: qsTr("Record")
                subtitle: bacnet.trendRows.count > 0 ? bacnet.trendRows.count + qsTr(" record, dal più recente") : qsTr("La tabella dei valori registrati")
                DataTable {
                settingsKey: "BacnetTrend/0"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: bacnet.trendRows
                    rowHeight: 28
                    emptyIcon: ""
                    emptyTitle: qsTr("Nessun record")
                    emptyText: ""
                    readonly property var muted: function(v) { return root.c.textMuted }
                    readonly property var valueColor: function(v, row) {
                        return row.kind === "error" ? root.c.danger : row.kind === "status" ? root.c.warning : root.c.text
                    }
                    readonly property var flagColor: function(v) { return root.c.danger }
                    columns: root.info.multiple ? [
                        { title: qsTr("DATA E ORA"), role: "time", width: 172, mono: true, color: muted },
                        { title: qsTr("VALORI"), role: "value", flex: 1, min: 120, mono: true, color: valueColor }
                    ] : [
                        { title: qsTr("DATA E ORA"), role: "time", width: 172, mono: true, color: muted },
                        { title: qsTr("VALORE"), role: "value", flex: 1, min: 90, mono: true, strong: true, color: valueColor },
                        { title: qsTr("STATO"), role: "flags", width: 70, color: flagColor }
                    ]
                    onContextRequested: function(row, x, y) {
                        var r = bacnet.trendRows.get(row)
                        backend.copyText(r.time + "\t" + r.value)
                        if (root.toast) root.toast.show(qsTr("Record copiato"), "success")
                    }
                }
            }
        }
    }

    FileDialog {
        id: csvDialog
        title: qsTr("Esporta il registro in CSV")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("CSV (*.csv)")]
        defaultSuffix: "csv"
        onAccepted: bacnet.exportTrendCsv(selectedFile)
    }
}
