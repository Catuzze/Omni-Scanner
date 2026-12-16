import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Esplora dispositivo (6.5, versione di prova): mappa automatica di un
// dispositivo sconosciuto e clone per il server simulato.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var f: backend.exploreFields
    property var toast: null
    signal openReader()

    function set(key, value) { backend.setExploreField(key, String(value)) }
    function levelColor(level) {
        return level === "alta" ? c.success : level === "media" ? c.warning : c.textFaint
    }
    readonly property var levelLabels: ({ "alta": "Alta", "media": "Media e alta", "bassa": "Tutte" })

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Esplora dispositivo")
            subtitle: qsTr("Mappa automatica di un dispositivo sconosciuto, e clone per il server simulato")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                tone: "warning"
                text: qsTr("Versione di prova")
            }
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: backend.exploreRunning
                tone: "success"
                pulse: true
                text: qsTr("Esplorazione in corso")
            }
        }

        // ------------------------------------------------ cosa esplorare
        Card {
            cardKey: "mbexplore/params"
            cardLabel: qsTr("Cosa esplorare")
            Layout.fillWidth: true
            padding: 16

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                AppField {
                    label: qsTr("Slave")
                    value: root.f.slave
                    fieldWidth: 70
                    mono: true
                    enabled: !backend.exploreRunning
                    error: backend.exploreError.indexOf(qsTr("Slave")) >= 0
                    onEdited: root.set("slave", text)
                    onAccepted: backend.startExplore()
                }
                Column {
                    spacing: 4
                    enabled: !backend.exploreRunning
                    opacity: enabled ? 1 : 0.45
                    Text { text: qsTr("Tabelle"); color: root.c.textMuted; font.pixelSize: 11; font.weight: Font.Medium }
                    Row {
                        spacing: 6
                        Repeater {
                            model: [{ key: "holding", text: qsTr("Holding") }, { key: "input", text: qsTr("Input") },
                                    { key: "coil", text: qsTr("Coil") }, { key: "discrete", text: qsTr("Ingressi") }]
                            delegate: Rectangle {
                                id: chip
                                required property var modelData
                                readonly property bool on: root.f[modelData.key] === "1"
                                width: chipText.implicitWidth + 26
                                height: 32
                                radius: 8
                                color: on ? root.c.accentSoft : chipArea.containsMouse ? root.c.hover : root.c.surface2
                                border.color: on ? root.c.accent : root.c.border
                                // 7.18.4: anche da tastiera (Tab, Spazio/Invio) e per i lettori di schermo
                                function toggle() { root.set(chip.modelData.key, chip.on ? "0" : "1") }
                                activeFocusOnTab: true
                                Accessible.role: Accessible.CheckBox
                                Accessible.name: chip.modelData.text
                                Accessible.checkable: true
                                Accessible.checked: chip.on
                                Accessible.onToggleAction: chip.toggle()
                                Accessible.onPressAction: chip.toggle()
                                Keys.onSpacePressed: chip.toggle()
                                Keys.onReturnPressed: chip.toggle()
                                FocusRing {}
                                Text {
                                    id: chipText
                                    anchors.centerIn: parent
                                    text: chip.modelData.text
                                    color: chip.on ? root.c.accent : root.c.textMuted
                                    font.pixelSize: 12
                                    font.weight: chip.on ? Font.DemiBold : Font.Medium
                                }
                                MouseArea {
                                    id: chipArea
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: chip.toggle()
                                }
                            }
                        }
                    }
                }
                AppField {
                    label: qsTr("Indirizzi")
                    value: root.f.ranges
                    placeholder: "0-1999"
                    fieldWidth: 150
                    mono: true
                    enabled: !backend.exploreRunning
                    error: backend.exploreError.indexOf(qsTr("Indirizzi")) >= 0
                    onEdited: root.set("ranges", text)
                    onAccepted: backend.startExplore()
                }
                AppField {
                    label: qsTr("Letture")
                    value: root.f.samples
                    fieldWidth: 70
                    mono: true
                    enabled: !backend.exploreRunning
                    error: backend.exploreError.indexOf(qsTr("Letture")) >= 0
                    onEdited: root.set("samples", text)
                }
                AppField {
                    label: qsTr("Ogni")
                    value: root.f.interval
                    suffix: "ms"
                    fieldWidth: 96
                    mono: true
                    enabled: !backend.exploreRunning
                    error: backend.exploreError.indexOf(qsTr("Intervallo")) >= 0
                    onEdited: root.set("interval", text)
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    working: backend.exploreRunning
                    taskProgress: backend.exploreProgress
                    variant: backend.exploreRunning ? "dangerSoft" : "primary"
                    iconName: backend.exploreRunning ? "" : ""
                    text: backend.exploreRunning ? qsTr("Ferma") : qsTr("Esplora")
                    enabled: backend.connected || backend.exploreRunning
                    onClicked: backend.toggleExplore()
                }
            }

            Text {
                Layout.fillWidth: true
                visible: !backend.exploreRunning && backend.explorePhase.length === 0
                text: backend.exploreError.length ? backend.exploreError : backend.exploreHint
                color: backend.exploreError.length ? root.c.danger : root.c.textFaint
                font.pixelSize: 11
                wrapMode: Text.WordWrap
            }

            // avanzamento: esplorazione, letture, analisi
            ColumnLayout {
                Layout.fillWidth: true
                visible: backend.exploreRunning || backend.explorePhase.length > 0
                spacing: 6
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: backend.exploreError.length ? backend.exploreError : backend.explorePhase
                        color: backend.exploreError.length ? root.c.danger : root.c.textMuted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    Text {
                        visible: backend.exploreRunning
                        text: Math.round(backend.exploreProgress * 100) + "%"
                        color: root.c.textMuted
                        font.family: theme.mono
                        font.pixelSize: 12
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    height: 4
                    radius: 2
                    color: root.c.surface2
                    Rectangle {
                        width: parent.width * backend.exploreProgress
                        height: parent.height
                        radius: 2
                        color: root.c.accent
                        Behavior on width { NumberAnimation { duration: 180 } }
                    }
                }
            }
        }

        // ------------------------------------------------ proposte
        Card {
            cardKey: "mbexplore/proposals"
            cardLabel: qsTr("Proposte")
            Layout.fillWidth: true
            Layout.fillHeight: true
            padding: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Text {
                    Layout.fillWidth: true
                    text: backend.exploreSummary.length ? backend.exploreSummary
                          : qsTr("Le proposte vanno verificate: sono dedotte dai valori, non lette da una mappa.")
                    color: backend.exploreSummary.length ? root.c.text : root.c.textMuted
                    font.pixelSize: 12
                    font.weight: backend.exploreSummary.length ? Font.DemiBold : Font.Normal
                    elide: Text.ElideRight
                    // 7.14.2: tagliato con i puntini, al passaggio del mouse si legge intero
                    HoverHandler { id: summaryHover; enabled: parent.truncated }
                    ToolTip.visible: summaryHover.hovered && truncated
                    ToolTip.delay: 300
                    ToolTip.text: text
                }
                Segmented {
                    options: ["Alta", "Media e alta", "Tutte"]
                    current: root.levelLabels[root.f.level] || "Media e alta"
                    enabled: backend.exploreHasResult
                    onPicked: function(v) { root.set("level", v === "Alta" ? "alta" : v === "Tutte" ? "bassa" : "media") }
                }
                AppButton {
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Nella mappa")
                    enabled: backend.exploreHasResult && !backend.exploreRunning
                    onClicked: backend.exploreToMap()
                    ToolTip.visible: hovered
                    ToolTip.delay: 600
                    ToolTip.text: qsTr("Aggiunge le proposte di registri alla mappa di decodifica della Lettura registri")
                }
                AppButton {
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Al Monitor")
                    enabled: backend.exploreHasResult && !backend.exploreRunning
                    onClicked: backend.exploreToMonitor()
                }
                AppButton {
                    id: saveButton
                    variant: "ghost"
                    iconName: ""
                    text: qsTr("Salva")
                    enabled: backend.exploreHasResult && !backend.exploreRunning
                    onClicked: saveMenu.popup(saveButton, 0, saveButton.height + 4)
                }
            }

            DataTable {
                settingsKey: "Explore/0"
                id: table
                Layout.fillWidth: true
                Layout.fillHeight: true
                model: backend.exploreRows
                emptyIcon: ""
                emptyTitle: backend.exploreRunning ? qsTr("Esplorazione in corso") : qsTr("Nessuna esplorazione")
                emptyText: qsTr("Scegli lo slave, le tabelle e gli indirizzi (offset di protocollo), poi Esplora. ")
                         + qsTr("Il dispositivo si legge a blocchi per trovare gli indirizzi che esistono, poi i valori si ")
                         + qsTr("rileggono più volte per capire cosa sono: float, interi, contatori, testi, registri di stato. ")
                         + qsTr("Il risultato va nella mappa, nel Monitor, in un profilo o in un clone per il server simulato.")
                readonly property var levelColor: function(v, row) { return root.levelColor(row.level) }
                readonly property var muted: function(v) { return root.c.textMuted }
                readonly property var accent: function(v) { return root.c.accent }
                columns: width >= 900 ? [
                    { title: qsTr("TAB."), role: "table", width: 50, mono: true, color: muted },
                    { title: qsTr("INDIRIZZO"), role: "addressText", width: 130, mono: true },
                    { title: qsTr("TIPO"), role: "typeText", width: 140, mono: true },
                    { title: qsTr("VALORE"), role: "value", flex: 1, min: 110, mono: true, strong: true, color: accent },
                    { title: qsTr("ANDAMENTO"), role: "trend", width: 190, mono: true, color: muted },
                    { title: qsTr("AFFIDABILITÀ"), role: "level", width: 100, strong: true, color: levelColor, translate: true },
                    { title: qsTr("NOTE"), role: "note", flex: 1.4, min: 160, color: muted }
                ] : [
                    { title: qsTr("TAB."), role: "table", width: 46, mono: true, color: muted },
                    { title: qsTr("INDIRIZZO"), role: "addressText", width: 120, mono: true },
                    { title: qsTr("TIPO"), role: "typeText", width: 128, mono: true },
                    { title: qsTr("VALORE"), role: "value", flex: 1, min: 90, mono: true, strong: true, color: accent },
                    { title: qsTr("AFFID."), role: "level", width: 78, strong: true, color: levelColor, translate: true },
                    { title: qsTr("NOTE"), role: "note", flex: 1, min: 100, color: muted }
                ]
                onActivated: function(row) { backend.exploreRowToReader(row); root.openReader() }
                onContextRequested: function(row, x, y) { rowMenu.row = row; rowMenu.popup() }
            }
        }
    }

    AppMenu {
        id: rowMenu
        property int row: -1
        Action { text: qsTr("Apri in Lettura registri"); onTriggered: { backend.exploreRowToReader(rowMenu.row); root.openReader() } }
        Action { text: qsTr("Copia valore"); onTriggered: backend.copyText(backend.exploreRows.get(rowMenu.row).value) }
    }

    AppMenu {
        id: saveMenu
        Action { text: qsTr("Profilo della mappa (.json)…"); onTriggered: profileDialog.open() }
        Action { text: qsTr("Clone per il server simulato (.json)…"); onTriggered: cloneDialog.open() }
    }

    FileDialog {
        id: profileDialog
        title: qsTr("Salva la mappa proposta come profilo")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Profilo di decodifica (*.json)")]
        defaultSuffix: "json"
        onAccepted: backend.saveExploreProfile(selectedFile)
    }

    FileDialog {
        id: cloneDialog
        title: qsTr("Salva il clone del dispositivo")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Clone di %1 (*.json)").arg(theme.edition.name)]
        defaultSuffix: "json"
        onAccepted: backend.saveClone(selectedFile)
    }
}
