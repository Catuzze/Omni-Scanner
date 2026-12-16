import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Diagnosi della linea (6.5, versione di prova): dai sintomi alle cause.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: backend.diagnosisFields
    property var toast: null

    function set(key, value) { backend.setDiagnosisField(key, String(value)) }
    function severityColor(s) {
        return s === "error" ? c.danger : s === "warning" ? c.warning : s === "ok" ? c.success : c.info
    }
    function severityLabel(s) {
        return s === "error" ? qsTr("PROBLEMA") : s === "warning" ? qsTr("AVVISO") : s === "ok" ? qsTr("OK") : qsTr("INFO")
    }

    // la diagnosi della sessione si aggiorna da sola mentre la pagina e' aperta
    Timer {
        interval: 2000
        repeat: true
        triggeredOnStart: true
        running: root.visible && backend.diagnosisSource === "sessione" && !backend.diagnosisRunning
        onTriggered: backend.refreshDiagnosis()
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Diagnosi linea")
            subtitle: qsTr("Dai sintomi (risposte illeggibili, silenzi, ritardi, eccezioni) alle cause probabili")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                tone: "warning"
                text: qsTr("Versione di prova")
            }
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.diagnosisSummary.length > 0
                tone: backend.diagnosisFindings.length && backend.diagnosisFindings[0].severity === "error" ? "danger"
                      : backend.diagnosisFindings.length && backend.diagnosisFindings[0].severity === "warning" ? "warning"
                      : "success"
                text: backend.diagnosisSummary
            }
        }

        // ------------------------------------------------ prova attiva
        Card {
            cardKey: "diagnosis/test"
            cardLabel: qsTr("Prova della linea")
            Layout.fillWidth: true
            padding: 16
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                AppField {
                    label: qsTr("Slave")
                    value: root.f.slaves
                    placeholder: "1-10, 17"
                    fieldWidth: 130
                    mono: true
                    enabled: !backend.diagnosisRunning
                    error: backend.diagnosisError.indexOf(qsTr("Slave")) >= 0
                    onEdited: root.set("slaves", text)
                    onAccepted: backend.startLineTest()
                }
                AppCombo {
                    label: qsTr("Tabella")
                    fieldWidth: 170
                    model: ["Holding Registers", "Input Registers"]
                    value: root.f.regtype
                    enabled: !backend.diagnosisRunning
                    onActivated: function(v) { root.set("regtype", v) }
                }
                AppField {
                    label: qsTr("Indirizzo")
                    value: root.f.address
                    fieldWidth: 80
                    mono: true
                    enabled: !backend.diagnosisRunning
                    error: backend.diagnosisError.indexOf(qsTr("Indirizzo")) >= 0
                    onEdited: root.set("address", text)
                }
                AppField {
                    label: qsTr("Letture per slave")
                    value: root.f.count
                    fieldWidth: 90
                    mono: true
                    enabled: !backend.diagnosisRunning
                    error: backend.diagnosisError.indexOf(qsTr("Letture")) >= 0
                    onEdited: root.set("count", text)
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    working: backend.diagnosisRunning
                    taskProgress: backend.diagnosisProgress
                    variant: backend.diagnosisRunning ? "dangerSoft" : "primary"
                    iconName: backend.diagnosisRunning ? "" : ""
                    text: backend.diagnosisRunning ? qsTr("Ferma") : qsTr("Prova la linea")
                    enabled: backend.connected || backend.diagnosisRunning
                    onClicked: backend.toggleLineTest()
                }
            }
            Text {
                Layout.fillWidth: true
                visible: !backend.diagnosisRunning && backend.diagnosisError.length > 0
                text: backend.diagnosisError
                color: root.c.danger
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }
            // 7.14: la spiegazione su una riga, intera con "Altro"
            HintText {
                visible: !backend.diagnosisRunning && backend.diagnosisError.length === 0
                text: qsTr("La prova legge 4 registri da ogni slave molte volte di fila: conta risposte illeggibili, ")
                      + qsTr("silenzi e tempi, e cerca gli ID duplicati. Senza prova, la diagnosi usa le letture della ")
                      + qsTr("sessione (scansione, Lettura, Monitor). Sono indizi dai sintomi, non misure elettriche.")
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: backend.diagnosisRunning
                spacing: 6
                Text { text: backend.diagnosisPhase; color: root.c.textMuted; font.pixelSize: 12 }
                Rectangle {
                    Layout.fillWidth: true
                    height: 4; radius: 2
                    color: root.c.surface2
                    Rectangle {
                        width: parent.width * backend.diagnosisProgress
                        height: parent.height; radius: 2
                        color: root.c.accent
                        Behavior on width { NumberAnimation { duration: 180 } }
                    }
                }
            }
        }

        // ------------------------------------------------ diagnosi + slave
        PaneSplit {
            id: panels
            settingsKey: "diagnosis"
            defaultWidth: Math.min(470, Math.max(360, width * 0.42))
            Layout.fillWidth: true
            Layout.fillHeight: true

            Card {
                cardKey: "diagnosis/report"
                cardLabel: qsTr("Referto")
                SplitView.fillWidth: true
                SplitView.minimumWidth: 320
                padding: 12
                clip: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Segmented {
                        options: ["Sessione", "Ultima prova"]
                        current: backend.diagnosisSource === "prova" ? "Ultima prova" : "Sessione"
                        onPicked: function(v) { backend.setDiagnosisSource(v === "Ultima prova" ? "prova" : "sessione") }
                        enabled: backend.diagnosisHasTest || backend.diagnosisSource === "prova"
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: parent.width > 560
                        text: backend.diagnosisSource === "prova" ? backend.diagnosisPhase
                              : qsTr("Letture fatte finora in questa connessione")
                        color: root.c.textMuted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    Item { Layout.fillWidth: true; visible: parent.width <= 560 }
                    AppButton {
                        compact: true
                        variant: "ghost"
                        iconName: ""
                        text: qsTr("Copia referto")
                        enabled: backend.diagnosisFindings.length > 0
                        onClicked: backend.copyDiagnosis()
                    }
                    AppButton {
                        compact: true
                        variant: "ghost"
                        iconName: ""
                        text: qsTr("Azzera")
                        enabled: backend.diagnosisSource === "sessione"
                        onClicked: backend.resetDiagnosisStats()
                        ToolTip.visible: hovered
                        ToolTip.delay: 600
                        ToolTip.text: qsTr("Azzera i contatori della sessione, per ripartire dopo aver sistemato qualcosa")
                    }
                }

                ListView {
                    id: findings
                    objectName: "diagnosisFindings"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 10
                    boundsBehavior: Flickable.StopAtBounds
                    model: backend.diagnosisFindings
                    ScrollBar.vertical: AppScrollBar {}
                    delegate: Rectangle {
                        id: finding
                        required property var modelData
                        width: findings.width - 12
                        height: body.implicitHeight + 24
                        radius: 10
                        color: root.c.surface2
                        Rectangle {
                            width: 4; height: parent.height - 16
                            anchors.verticalCenter: parent.verticalCenter
                            x: 6; radius: 2
                            color: root.severityColor(finding.modelData.severity)
                        }
                        ColumnLayout {
                            id: body
                            x: 20; y: 12
                            width: parent.width - 32
                            spacing: 6
                            RowLayout {
                                spacing: 8
                                Text {
                                    text: root.severityLabel(finding.modelData.severity)
                                    color: root.severityColor(finding.modelData.severity)
                                    font.pixelSize: 10
                                    font.weight: Font.Bold
                                    font.letterSpacing: 0.8
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: finding.modelData.title
                                    color: root.c.text
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.WordWrap
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: finding.modelData.detail
                                color: root.c.textMuted
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: finding.modelData.causes.length > 0
                                text: qsTr("<b>Cause probabili</b><br>• ") + finding.modelData.causes.join(qsTr("<br>• "))
                                textFormat: Text.StyledText
                                color: root.c.text
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: finding.modelData.checks.length > 0
                                text: qsTr("<b>Da controllare</b><br>• ") + finding.modelData.checks.join(qsTr("<br>• "))
                                textFormat: Text.StyledText
                                color: root.c.text
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }
            }

            Card {
                cardKey: "diagnosis/slaves"
                SplitView.preferredWidth: panels.savedWidth
                SplitView.minimumWidth: 360
                SplitView.maximumWidth: Math.max(360, panels.width - 336)
                padding: 12
                title: qsTr("Slave")
                // 7.25: sottotitolo corto (andava su due righe); la spiegazione del tempo e' nel suggerimento
                subtitle: qsTr("Risposte, errori CRC, silenzi e tempi di ogni slave")
                DataTable {
                settingsKey: "Diagnosis/0"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: backend.diagnosisRows
                    emptyIcon: ""
                    emptyTitle: qsTr("Nessuno slave")
                    emptyText: qsTr("Compaiono gli slave interrogati in questa connessione, o nella prova.")
                    readonly property var stateColor: function(v, row) {
                        return row.state === "bad" ? root.c.danger : row.state === "warn" ? root.c.warning
                             : row.state === "ok" ? root.c.success : root.c.textFaint
                    }
                    readonly property var muted: function(v) { return root.c.textMuted }
                    // finestra stretta: risposte e silenzi restano nell'esito e nella diagnosi
                    columns: width >= 420 ? [
                        { title: qsTr("SLAVE"), role: "slave", width: 52, mono: true, strong: true, align: "right" },
                        { title: qsTr("RISP."), role: "answered", width: 54, mono: true, align: "right" },
                        { title: qsTr("CRC"), role: "crc", width: 50, mono: true, align: "right", color: muted },
                        { title: qsTr("SILENZI"), role: "timeouts", width: 74, mono: true, align: "right", color: muted },
                        { title: qsTr("TEMPO"), role: "times", tip: qsTr("Tempo di risposta: tipico / una risposta su venti"), width: 90, mono: true, align: "right", color: muted },
                        { title: qsTr("ESITO"), role: "verdict", flex: 1, min: 70, color: stateColor }
                    ] : [
                        { title: qsTr("SLAVE"), role: "slave", width: 58, mono: true, strong: true, align: "right" },
                        { title: qsTr("CRC"), role: "crc", width: 56, mono: true, align: "right", color: muted },
                        { title: qsTr("TEMPO"), role: "times", tip: qsTr("Tempo di risposta: tipico / una risposta su venti"), width: 100, mono: true, align: "right", color: muted },
                        { title: qsTr("ESITO"), role: "verdict", flex: 1, min: 90, color: stateColor }
                    ]
                }
            }
        }
    }
}
