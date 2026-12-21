import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

Rectangle {
    id: root
    objectName: "logPanel"
    property bool expanded: false
    readonly property var c: theme.c
    readonly property var levels: [["", qsTr("Tutti")], ["info", qsTr("Info")], ["success", qsTr("OK")], ["warning", qsTr("Avvisi")], ["error", qsTr("Errori")]]
    // 7.0: le righe di un protocollo solo (quelle dell'app, come avvio e aggiornamenti, restano)
    readonly property var sources: [["", qsTr("Tutto")], ["modbus", qsTr("Modbus")], ["bacnet", qsTr("BACnet")]]
    readonly property var sourceNames: ({ "modbus": "Modbus", "bacnet": "BACnet", "app": "" })
    // 7.33: chiuso, mostra l'ultima riga della sezione aperta (section: "modbus", "bacnet", "" per
    // Panoramica e Rete). Un errore o un avviso di un'altra sezione resta in vista finche' non ne
    // arriva un'altra riga: non si perde. Prima (7.18.2, P9) sempre l'ultima riga, di qualsiasi sezione.
    property string section: ""
    readonly property var line: {
        var global = { text: backend.status, level: backend.statusLevel, source: backend.statusSource }
        var own = backend.statusBySection[root.section]
        if (!own || global.source === root.section) return global
        if (global.level === "error" || global.level === "warning") return global
        return own
    }
    function levelColor(l) { return l === "error" ? c.danger : l === "warning" ? c.warning : l === "success" ? c.success : c.textFaint }

    // 7.13.1: aperto, si alza trascinando il bordo in alto (doppio clic: l'altezza di partenza)
    readonly property var lay: backend.layout
    readonly property int savedHeight: !!lay ? (lay.revision, lay.heightRevision, lay.panelHeight("log")) : 0
    readonly property int maxHeight: parent ? Math.max(220, parent.height * 0.7) : 600
    function clampHeight(h) { return Math.round(Math.min(maxHeight, Math.max(120, h))) }

    // 7.14: aperto, il log e' sotto gli occhi: gli errori nuovi contano come visti
    onExpandedChanged: if (expanded) backend.markErrorsSeen()
    Connections {
        target: backend
        function onErrorCountChanged() { if (root.expanded && backend.unseenErrors > 0) Qt.callLater(backend.markErrorsSeen) }
    }
    function showErrors() {
        backend.logModel.level = "error"
        backend.logModel.source = ""
        root.expanded = true
        backend.markErrorsSeen()
    }

    color: c.surface
    border.color: c.border
    radius: 12
    implicitHeight: expanded ? (savedHeight > 0 ? Math.min(savedHeight, maxHeight) : 220) : 40
    Behavior on implicitHeight { enabled: !logGrip.pressed; NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
    clip: true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 1
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 38
            Layout.maximumHeight: 38
            Layout.fillHeight: false
            Layout.leftMargin: 12; Layout.rightMargin: 8
            spacing: 10

            MouseArea {
                Layout.preferredHeight: 38
                Layout.preferredWidth: titleRow.width
                cursorShape: Qt.PointingHandCursor
                onClicked: root.expanded = !root.expanded
                Row {
                    id: titleRow
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    Icon { name: root.expanded ? "\ue5cf" : "\ue5ce"; size: 18; color: root.c.textMuted }
                    Text { text: qsTr("Log"); color: root.c.text; font.pixelSize: 13; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                    // 7.14: gli errori non ancora visti (aprendo il log si azzerano); un clic apre
                    // il log gia' filtrato sugli errori
                    Rectangle {
                        objectName: "logErrorBadge"
                        visible: backend.unseenErrors > 0
                        anchors.verticalCenter: parent.verticalCenter
                        height: 18; radius: 9; width: errText.width + 12
                        color: root.c.dangerSoft
                        // RI-05: anche da tastiera (Tab, poi Invio o Spazio)
                        activeFocusOnTab: visible
                        Accessible.role: Accessible.Button
                        Accessible.name: errText.text + ": " + qsTr("Mostra solo gli errori")
                        Accessible.focusable: true
                        Keys.onReturnPressed: root.showErrors()
                        Keys.onEnterPressed: root.showErrors()
                        Keys.onSpacePressed: root.showErrors()
                        FocusRing {}
                        Text { id: errText; anchors.centerIn: parent; text: backend.unseenErrors + (backend.unseenErrors === 1 ? qsTr(" errore nuovo") : qsTr(" errori nuovi")); color: root.c.danger; font.pixelSize: 11; font.weight: Font.DemiBold }
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.showErrors()
                            ToolTip.visible: containsMouse
                            ToolTip.delay: 400
                            ToolTip.text: qsTr("Mostra solo gli errori")
                        }
                    }
                }
            }
            // 7.18.2 (P9): di che sezione e' l'ultima riga (anche guardando un'altra sezione), e il
            // suo livello; un clic apre il log gia' filtrato su quella sezione
            Rectangle {
                objectName: "logStatusSource"
                visible: !root.expanded && (root.line.source === "modbus" || root.line.source === "bacnet")
                Layout.preferredHeight: 18
                Layout.preferredWidth: statusSourceText.implicitWidth + 16
                radius: 9
                color: root.c.surface2
                border.color: root.c.border
                // RI-05: anche da tastiera (Tab, poi Invio o Spazio)
                function openFiltered() { backend.logModel.level = ""; backend.logModel.source = root.line.source; root.expanded = true }
                activeFocusOnTab: visible
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Apri il log di %1").arg(statusSourceText.text)
                Accessible.focusable: true
                Keys.onReturnPressed: openFiltered()
                Keys.onEnterPressed: openFiltered()
                Keys.onSpacePressed: openFiltered()
                FocusRing {}
                Row {
                    anchors.centerIn: parent
                    spacing: 4
                    Rectangle { width: 6; height: 6; radius: 3; anchors.verticalCenter: parent.verticalCenter
                                color: root.levelColor(root.line.level) }
                    Text { id: statusSourceText; text: root.sourceNames[root.line.source] || ""
                           color: root.line.source === "bacnet" ? root.c.info : root.c.textMuted
                           font.pixelSize: 11; font.weight: Font.Medium }
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: parent.openFiltered()
                }
            }
            // Ultimo messaggio quando il pannello è chiuso
            Text {
                Layout.fillWidth: true
                objectName: "logStatusLine"
                visible: !root.expanded
                text: root.line.text
                textFormat: Text.PlainText
                color: root.c.textMuted
                font.family: theme.mono
                font.pixelSize: 12
                elide: Text.ElideRight
            }
            // 7.21: il nome dei due gruppi di filtri
            Text { visible: root.expanded && root.width >= 1000; text: qsTr("Sezione"); color: root.c.textFaint; font.pixelSize: 11; font.weight: Font.Medium }
            FilterChips {
                objectName: "logSourceFilter"
                visible: root.expanded
                options: root.sources
                current: backend.logModel.source
                accessibleName: qsTr("Sezione del log")
                onPicked: function(value) { backend.logModel.source = value }
            }
            Item { visible: root.expanded; Layout.preferredWidth: 10 }
            Text { visible: root.expanded && root.width >= 1000; text: qsTr("Livello"); color: root.c.textFaint; font.pixelSize: 11; font.weight: Font.Medium }
            FilterChips {
                objectName: "logLevelFilter"
                visible: root.expanded
                options: root.levels
                current: backend.logModel.level
                accessibleName: qsTr("Livello del log")
                onPicked: function(value) { backend.logModel.level = value }
            }
            Item { visible: root.expanded; Layout.fillWidth: true }
            // 7.29 (Search Expand): cerca nei messaggi; si allarga solo quando ci scrivi
            SearchField {
                objectName: "logSearch"
                visible: root.expanded
                expandedWidth: root.width >= 1100 ? 220 : 170
                restingWidth: root.width >= 1100 ? 150 : 112
                placeholder: qsTr("Cerca nel log")
                onEdited: backend.logModel.text = text
                field.Accessible.name: qsTr("Cerca nel log")
                Keys.onEscapePressed: { text = ""; backend.logModel.text = "" }
            }
            AppButton { visible: root.expanded; variant: "ghost"; compact: true; iconName: "\ue14d"; ToolTip.visible: hovered; ToolTip.text: qsTr("Copia log")
                onClicked: backend.copyText(root.logText()) }
            AppButton { visible: root.expanded; variant: "ghost"; compact: true; iconName: "\ue2c8"; ToolTip.visible: hovered
                ToolTip.text: qsTr("Apri la cartella dei log (un file al giorno, da allegare alle segnalazioni)")
                onClicked: backend.openLogFolder() }
            AppButton { visible: root.expanded; variant: "ghost"; compact: true; iconName: "\ue16c"; ToolTip.visible: hovered; ToolTip.text: qsTr("Svuota log"); onClicked: backend.clearLog() }
            AppButton { variant: "ghost"; compact: true; iconName: root.expanded ? "\ue5cf" : "\ue5ce"
                accessibleName: root.expanded ? qsTr("Comprimi il log") : qsTr("Espandi il log")
                onClicked: root.expanded = !root.expanded }
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border; visible: root.expanded }
        ListView {
            id: logList
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.expanded
            clip: true
            model: backend.logModel
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar {}
            property bool follow: true
            onMovementEnded: follow = atYEnd
            onCountChanged: if (follow) Qt.callLater(positionViewAtEnd)
            // messaggi a larghezza fissa e mai tagliati: indirizzi (1..4), valori
            // esadecimali e percorsi devono leggersi interi, come in un terminale
            delegate: Rectangle {
                id: eventRow
                readonly property color ink: root.levelColor(model.level)
                readonly property bool urgent: model.level === "error" || model.level === "warning"
                x: 8; width: logList.width - 16
                height: Math.max(34, message.implicitHeight + 12)
                radius: 9
                color: urgent ? Qt.alpha(ink, 0.09) : "transparent"

                Row {
                    x: 10; y: 6; spacing: 14
                    Text {
                        text: model.time; color: root.c.textMuted
                        font.family: theme.mono; font.pixelSize: 12
                        height: 22; verticalAlignment: Text.AlignVCenter
                    }
                    Rectangle {
                        width: 80; height: 22; radius: 7
                        color: model.level === "info" ? root.c.surface2 : Qt.alpha(eventRow.ink, 0.13)
                        Row {
                            anchors.centerIn: parent
                            spacing: 5
                            Icon {
                                anchors.verticalCenter: parent.verticalCenter
                                name: model.level === "error" ? "\ue000" : model.level === "warning" ? "\ue002"
                                    : model.level === "success" ? "\ue5ca" : "\ue88e"
                                size: 14; color: eventRow.ink
                            }
                            Text {
                                objectName: "logLevelLabel"
                                text: model.level === "error" ? qsTr("Errore") : model.level === "warning" ? qsTr("Avviso")
                                    : model.level === "success" ? qsTr("OK") : qsTr("Info")
                                color: eventRow.ink
                                font.pixelSize: 11; font.weight: Font.DemiBold
                            }
                        }
                    }
                    Text {
                        width: 54; height: 22; verticalAlignment: Text.AlignVCenter
                        text: root.sourceNames[model.source] || qsTr("App")
                        color: model.source === "bacnet" ? root.c.info : root.c.textMuted
                        font.pixelSize: 12; font.weight: Font.Medium
                    }
                    Text {
                        id: message
                        text: model.message; textFormat: Text.PlainText
                        color: eventRow.urgent ? eventRow.ink : root.c.text
                        font.family: theme.mono; font.pixelSize: 12
                        width: eventRow.width - x - 20
                        height: Math.max(22, implicitHeight)
                        verticalAlignment: Text.AlignVCenter
                        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    }
                }
            }
        }
    }
    function logText() {
        var lines = []
        var m = backend.logModel
        for (var i = 0; i < m.count; i++) {
            var idx = m.index(i, 0)
            var source = root.sourceNames[m.data(idx, 259)] || ""
            lines.push(m.data(idx, 256) + "  " + m.data(idx, 257).toUpperCase() + "  " + (source ? source + "  " : "") + m.data(idx, 258))
        }
        return lines.join("\n")
    }

    MouseArea {
        id: logGrip
        objectName: "logGrip"
        visible: root.expanded && !!root.lay
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: root.radius
        anchors.rightMargin: root.radius
        height: 6
        hoverEnabled: true
        preventStealing: true
        cursorShape: Qt.SizeVerCursor
        property real startY: 0
        property real startHeight: 0
        property bool moved: false
        // 7.18.1: pixel della finestra per pixel del pannello (lo zoom dell'interfaccia)
        property real unit: 1
        function sceneY(mouse) { return mapToItem(null, mouse.x, mouse.y).y }
        // di quanto e' salito il bordo, in pixel del pannello
        function dy(mouse) { return (sceneY(mouse) - startY) / unit }
        onPressed: function(mouse) {
            unit = (mapToItem(null, 0, 1).y - mapToItem(null, 0, 0).y) || 1
            startY = sceneY(mouse); startHeight = root.height; moved = false
        }
        onPositionChanged: function(mouse) {
            if (!pressed) return
            var d = dy(mouse)
            if (Math.abs(d) >= 3) moved = true
            if (moved) root.lay.previewPanelHeight("log", root.clampHeight(startHeight - d))
        }
        onReleased: function(mouse) { if (moved) root.lay.setPanelHeight("log", root.clampHeight(startHeight - dy(mouse))) }
        onDoubleClicked: root.lay.setPanelHeight("log", 0)
        ToolTip.visible: containsMouse && !pressed
        ToolTip.delay: 700
        ToolTip.text: qsTr("Trascina per cambiare l'altezza · doppio clic: altezza di partenza")
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 2
            width: 44; height: 4; radius: 2
            color: logGrip.pressed ? root.c.accent : root.c.textMuted
            opacity: logGrip.pressed || logGrip.containsMouse ? 0.9 : 0
            Behavior on opacity { NumberAnimation { duration: 120 } }
        }
    }
}
