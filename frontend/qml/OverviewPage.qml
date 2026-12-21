import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

Flickable {
    id: root
    objectName: "overviewPage"
    signal openFieldTools()
    signal openBbmd()
    signal openTool(int page)
    signal openDevice(string section, string key)
    signal openSection(string section)
    readonly property var c: theme.c
    // le pagine da aprire le dice Main.qml (7.18: con l'Assistente BACnet e Rete sono scalate di
    // uno, e qui c'erano ancora i numeri vecchi: Ricerca BACnet apriva l'Assistente)
    property int pageBacnetExplore: -1
    property int pageAlarms: -1
    property int pageTools: -1
    property int pageScanner: -1
    property int pageCapture: -1
    property int pageActivity: -1
    readonly property color networkInk: theme.dark ? "#c1abff" : "#6950a3"
    readonly property var quickActions: [
        {title: qsTr("Scansione Modbus"), detail: qsTr("Configura la linea"), icon: "\uf04e", page: 1, ink: root.c.accent},
        {title: qsTr("Ricerca BACnet"), detail: qsTr("Cerca dispositivi"), icon: "\ue97a", page: pageBacnetExplore, ink: root.c.info},
        {title: qsTr("Cattura pacchetti"), detail: qsTr("Scegli la scheda di rete"), icon: "\ue1b8", page: pageCapture, ink: root.networkInk},
        {title: qsTr("Strumenti BBMD"), detail: qsTr("Verifica le sottoreti"), icon: "\ue869", page: pageTools, ink: root.c.info}
    ]
    readonly property var issues: {
        var rows = []
        if (backend.monitorAlertCount > 0)
            rows.push({text: qsTr("Monitor Modbus · %1 fuori soglia").arg(backend.monitorAlertCount), page: 3})
        if (backend.connectionError) rows.push({text: backend.connectionError, page: 1})
        if (bacnet.error) rows.push({text: bacnet.error, page: pageTools})
        if (bacnet.foreignTone === "warning" || bacnet.foreignTone === "danger") rows.push({text: bacnet.foreignStatus + " · " + bacnet.foreignDetail, page: pageTools})
        if (bacnet.unackedCount > 0) rows.push({text: qsTr("%1 allarmi BACnet da confermare").arg(bacnet.unackedCount), page: pageAlarms})
        if (backend.network.error) rows.push({text: backend.network.error, page: pageScanner})
        if (backend.network.capture.error) rows.push({text: backend.network.capture.error, page: pageCapture})
        return rows
    }
    contentHeight: col.implicitHeight + 8
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    // 7.21: come ScrollPage, quando scorre la barra si vede sempre e ha la sua corsia (a 1180x600 le
    // schede in fondo erano sotto il bordo senza nessun segno)
    readonly property bool scrolls: contentHeight > height + 1
    readonly property int gutter: scrolls ? 12 : 0
    ScrollBar.vertical: AppScrollBar { alwaysShown: root.scrolls }

    ColumnLayout {
        id: col
        width: root.width - root.gutter
        // 7.18.4: alta almeno quanto la pagina, cosi' le schede in fondo (Dispositivi, Attivita')
        // prendono lo spazio libero invece di lasciare un vuoto sotto
        height: Math.max(implicitHeight, root.height - 8)
        spacing: 16
        PageHeader {
            Layout.fillWidth: true
            title: qsTr("Panoramica")
            AppButton {
                objectName: "openFieldTools"
                text: qsTr("Strumenti rapidi")
                onClicked: root.openFieldTools()
                ToolTip.visible: hovered
                ToolTip.text: "Ctrl+Shift+T"
            }
            subtitle: qsTr("Connessioni, dispositivi e attività di tutte le sezioni")
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: false        // 7.18.4: l'altezza libera va solo alle schede in fondo
            columns: root.width >= 850 ? 3 : 1
            columnSpacing: 16
            rowSpacing: 16
            OverviewSection {
                objectName: "overviewModbus"
                symbol: "\uf04e"
                Layout.fillWidth: true
                Layout.fillHeight: true
                ink: root.c.accent
                heading: qsTr("Modbus")
                status: backend.connected ? qsTr("Connesso") : backend.connectionState === "disconnected" ? qsTr("Non connesso") : qsTr("Connessione…")
                tone: backend.connected ? "success" : "neutral"
                detail: backend.connected ? backend.endpoint : qsTr("Nessuna connessione aperta")
                error: backend.connectionError
                metrics: [
                    // 7.33: anche gli slave che hanno risposto a Lettura e Monitor, non solo la Scansione
                    {label: qsTr("Slave che rispondono"), value: backend.modbusAnswering},
                    // 7.21: una riga per uno (prima "Lettura / Monitor: Ferma / Fermo")
                    {label: qsTr("Lettura continua"), value: backend.readerRunning ? qsTr("Attiva") : qsTr("Ferma", "stato"), tone: backend.readerRunning ? "success" : ""},
                    {label: qsTr("Monitor"), value: backend.monitorAlertCount ? qsTr("%1 fuori soglia").arg(backend.monitorAlertCount)
                                                              : backend.monitorRunning ? qsTr("Attivo") : qsTr("Fermo"),
                     tone: backend.monitorAlertCount ? "danger" : backend.monitorRunning ? "success" : ""}
                ]
                onOpenSection: root.openSection("modbus")
            }
            OverviewSection {
                objectName: "overviewBacnet"
                symbol: "\ue97a"
                Layout.fillWidth: true
                Layout.fillHeight: true
                ink: root.c.info
                heading: qsTr("BACnet")
                status: bacnet.running ? (bacnet.demo ? qsTr("Demo") : qsTr("Attivo")) : bacnet.state === "stopped" ? qsTr("Fermo") : qsTr("Avvio…")
                tone: bacnet.running ? "success" : "neutral"
                detail: bacnet.running ? bacnet.endpoint : qsTr("Nessuna connessione aperta")
                error: bacnet.error
                metrics: [
                    {label: qsTr("Dispositivi trovati"), value: bacnet.devices.count},
                    {label: qsTr("Oggetti nel monitor COV"), value: bacnet.covActive},
                    {label: qsTr("Allarmi da confermare"), value: bacnet.unackedCount, tone: bacnet.unackedCount > 0 ? "danger" : ""}
                ]
                secondaryLabel: "BBMD"
                secondaryStatus: bacnet.foreignStatus || qsTr("Non in uso")
                secondaryTone: bacnet.foreignTone || "neutral"
                onSecondaryClicked: root.openBbmd()
                onOpenSection: root.openSection("bacnet")
            }
            OverviewSection {
                objectName: "overviewNetwork"
                symbol: "\ue1b8"
                Layout.fillWidth: true
                Layout.fillHeight: true
                ink: root.networkInk
                heading: qsTr("Rete")
                status: backend.network.capture.running || backend.network.busy || backend.network.capture.loading ? qsTr("Attiva") : qsTr("Ferma", "stato")
                tone: backend.network.capture.running || backend.network.busy ? "success" : "neutral"
                detail: backend.network.busy ? qsTr("Scansione in corso") : backend.network.capture.running ? qsTr("Cattura accesa") : qsTr("Scanner IP e cattura dei pacchetti")
                error: backend.network.error || backend.network.capture.error
                metrics: [
                    {label: qsTr("Host rilevati"), value: backend.network.found},
                    {label: qsTr("Pacchetti acquisiti"), value: backend.network.capture.total},
                    // 7.33: tre righe come Modbus e BACnet (la scheda era mezza vuota)
                    {label: qsTr("Schede di rete"), value: backend.network.interfaces.length}
                ]
                onOpenSection: root.openSection("network")
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: false
            spacing: 12
            Text { text: qsTr("Azioni rapide"); color: root.c.text; font.pixelSize: 16; font.weight: Font.DemiBold }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 920 ? 4 : 2
                uniformCellWidths: true
                uniformCellHeights: true
                columnSpacing: 12
                rowSpacing: 12
                Repeater {
                    model: root.quickActions
                    delegate: Rectangle {
                        objectName: "overviewQuick_" + index
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        implicitHeight: quickRow.implicitHeight + 16
                        radius: 12
                        color: quickMouse.pressed ? root.c.selection : quickMouse.containsMouse || activeFocus ? root.c.hover : root.c.surface
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Button
                        Accessible.name: modelData.title
                        Accessible.onPressAction: root.openTool(modelData.page)
                        Keys.onReturnPressed: root.openTool(modelData.page)
                        Keys.onSpacePressed: root.openTool(modelData.page)
                        border.color: activeFocus ? root.c.accent : "transparent"
                        RowLayout {
                            id: quickRow
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 8
                            Rectangle {
                                implicitWidth: 36; implicitHeight: 36; radius: 12
                                color: Qt.alpha(modelData.ink, 0.1)
                                Icon { anchors.centerIn: parent; name: modelData.icon; size: 20; color: modelData.ink }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                Text { Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData.title; color: root.c.text; font.pixelSize: 13; font.weight: Font.Medium }
                                Text { Layout.fillWidth: true; text: modelData.detail; color: root.c.textMuted; font.pixelSize: 12; wrapMode: Text.Wrap }
                            }
                        }
                        MouseArea { id: quickMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.openTool(modelData.page) }
                    }
                }
            }
        }

        Card {
            cardKey: "overview/check"
            objectName: "overviewIssues"
            shown: root.issues.length > 0
            Layout.fillWidth: true
            title: qsTr("Da controllare")
            Repeater {
                model: root.issues
                delegate: RowLayout {
                    Layout.fillWidth: true
                    Icon { name: "\ue002"; size: 18; color: root.c.warning }
                    Text { Layout.fillWidth: true; text: modelData.text; color: root.c.text; font.pixelSize: 12; wrapMode: Text.Wrap }
                    AppButton { text: qsTr("Verifica"); compact: true; onClicked: root.openTool(modelData.page) }
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.width >= 850 ? 2 : 1
            columnSpacing: 16
            rowSpacing: 16
            Card {
                cardKey: "overview/devices"
                objectName: "overviewDevices"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.width * 0.55
                title: qsTr("Dispositivi della sessione")
                actions: AppButton { text: qsTr("Scanner IP"); compact: true; onClicked: root.openTool(root.pageScanner) }
                Repeater {
                    model: backend.overviewDevices
                    delegate: Rectangle {
                        objectName: "overviewDeviceRow"
                        Layout.fillWidth: true
                        implicitHeight: 54
                        color: deviceMouse.containsMouse ? root.c.surface2 : "transparent"
                        radius: 8
                        RowLayout {
                            anchors.fill: parent; anchors.margins: 8
                            spacing: 12
                            Icon { name: modelData.section === "modbus" ? "\ue2db" : modelData.section === "bacnet" ? "\ue97a" : "\ue8b6"; size: 22; color: root.c.accent }
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 2
                                Text { Layout.fillWidth: true; text: modelData.name; color: root.c.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideRight }
                                Text { Layout.fillWidth: true; text: modelData.detail; color: root.c.textMuted; font.pixelSize: 12; elide: Text.ElideRight }
                            }
                            Pill { text: modelData.section === "modbus" ? "Modbus" : modelData.section === "bacnet" ? "BACnet" : qsTr("Rete"); tone: modelData.tone === "error" ? "danger" : modelData.tone }
                            Icon { name: "\ue5c8"; size: 16; color: root.c.textFaint }
                        }
                        MouseArea { id: deviceMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.openDevice(modelData.section, modelData.key) }
                    }
                }
                Text {
                    objectName: "overviewGettingStarted"
                    visible: backend.overviewDevices.length === 0
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    text: qsTr("Ancora nessun dispositivo: fai una scansione o una lettura Modbus, una ricerca BACnet o una scansione IP.")
                    color: root.c.textMuted
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                Item { Layout.fillHeight: true }
            }
            Card {
                cardKey: "overview/activity"
                objectName: "overviewActivity"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.width * 0.45
                title: qsTr("Attività recenti")
                subtitle: backend.network.recording ? "" : qsTr("Registrazione in pausa: queste sono le ultime operazioni salvate.")
                actions: AppButton { text: qsTr("Tutte"); compact: true; onClicked: root.openTool(root.pageActivity) }
                Repeater {
                    model: backend.network.recentActivity
                    delegate: ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: modelData.time; color: root.c.textFaint; font.pixelSize: 11; font.family: theme.mono }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: modelData.protocol
                                color: modelData.result === "error" ? root.c.danger : modelData.result === "warning" ? root.c.warning : root.c.textMuted
                                font.pixelSize: 11
                                font.weight: Font.DemiBold
                            }
                        }
                        Text { Layout.fillWidth: true; text: modelData.detail; color: root.c.text; font.pixelSize: 12; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: root.c.border; Layout.topMargin: 6; Layout.bottomMargin: 6 }
                    }
                }
                Text {
                    visible: backend.network.recentActivity.length === 0
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    text: qsTr("Nessuna attività registrata")
                    color: root.c.textMuted
                    font.pixelSize: 12
                }
                Item { Layout.fillHeight: true }
            }
        }
    }
}
