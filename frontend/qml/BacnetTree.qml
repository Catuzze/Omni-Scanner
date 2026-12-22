import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Esplora (7.0-beta4): l'albero della rete BACnet, con in più i
// valori dal vivo. Il modello è piatto (bacnet.explorer): ogni riga ha la sua
// profondità, e aprire o chiudere un ramo lo decide il backend.
// Clic: sceglie (e apre) la riga. Clic sulla riga già scelta o sulla freccia:
// apre o chiude. Frecce della tastiera: su/giù, destra apre, sinistra chiude.
Rectangle {
    id: root
    readonly property var c: theme.c
    signal hideRequested()
    signal discoverRequested()
    signal exportEde()
    signal gfxRequested(int instance)      // 7.22
    color: c.surface
    radius: 16
    border.color: c.cardBorder

    property var beforeLeaving: function(action) { action() }
    function choose(index, menu, expand) {
        // Il modello può cambiare durante la conferma. Ricerca per id prima di agire.
        var key = rowAt(index).id
        beforeLeaving(function() {
            var current = rowAt(index)
            if (!current || current.id !== key) {
                for (var i = 0; i < bacnet.explorer.count; i++) {
                    current = rowAt(i)
                    if (current.id === key) break
                }
                if (!current || current.id !== key) return
            }
            bacnet.selectNode(key)
            if (menu) root.openMenu(current)
            else if (expand && current.expandable && !current.expanded && current.kind !== "device")
                bacnet.setNodeOpen(key, true)
        })
    }
    function selectable(r) { return r && r.kind !== "info" && r.kind !== "error" && r.kind !== undefined }
    function rowAt(i) { return i >= 0 && i < bacnet.explorer.count ? bacnet.explorer.get(i) : null }
    function move(step) {
        var n = bacnet.explorer.count
        var i = bacnet.selectedRow
        if (i < 0) i = step > 0 ? -1 : n
        for (var k = i + step; k >= 0 && k < n; k += step) {
            var r = rowAt(k)
            if (selectable(r)) { root.choose(k, false, false); return }
        }
    }
    function parentIndex(i) {
        var r = rowAt(i)
        if (!r) return -1
        for (var k = i - 1; k >= 0; k--) if (rowAt(k).depth < r.depth) return k
        return -1
    }
    function valueColor(tone) {
        return tone === "alarm" ? c.danger : tone === "fault" || tone === "overridden" ? c.warning
             : tone === "oos" ? c.textMuted : c.accent
    }
    function toneText(tone) {
        return tone === "alarm" ? qsTr("in allarme") : tone === "fault" ? qsTr("guasto") : tone === "oos" ? qsTr("fuori servizio")
             : tone === "overridden" ? qsTr("forzato a mano") : tone === "error" ? qsTr("non risponde") : ""
    }
    function openMenu(r) {
        menuRow = r
        if (r.kind === "object") objectMenu.popup()
        else if (r.kind === "group") groupMenu.popup()
        else if (r.kind === "device") {
            menuDistech = bacnet.isDistech(r.device)      // 7.22: "Apri in EC-gfxProgram" solo per i Distech
            deviceMenu.popup()
        }
        else if (r.kind === "network") networkMenu.popup()
    }
    property var menuRow: ({})
    property bool menuDistech: false
    function focusSearch() { search.field.forceActiveFocus(); search.field.selectAll() }

    // la riga scelta resta in vista (solo quando cambia la scelta: un
    // aggiornamento dei valori non deve far saltare lo scorrimento)
    Connections {
        target: bacnet
        // un dispositivo o un gruppo aperto nella parte bassa sale in cima: si vedono i suoi figli
        function onSelectionChanged() {
            Qt.callLater(function() {
                var i = bacnet.selectedRow
                if (i < 0) return
                var r = bacnet.explorer.get(i)
                var y = i * 30 - list.contentY
                if ((r.kind === "device" || r.kind === "group") && r.expanded && y > list.height * 0.55)
                    list.positionViewAtIndex(i, ListView.Beginning)
                else
                    list.positionViewAtIndex(i, ListView.Contain)
            })
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 8

        // campo e pulsanti messi a mano, non con un RowLayout: la larghezza del
        // campo dipende da quella della riga, e in un layout si rincorrevano
        // (l'app restava bloccata aprendo la pagina)
        Item {
            id: searchRow
            Layout.fillWidth: true
            Layout.preferredHeight: 32
            SearchField {
                id: search
                objectName: "treeSearch"
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                expandedWidth: searchRow.width
                restingWidth: Math.max(80, searchRow.width - searchButtons.width - 6)
                fieldWidth: field.activeFocus ? expandedWidth : restingWidth
                placeholder: qsTr("Cerca: nome, AI 3, CO2…")
                value: bacnet.fields.treeFilter
                onEdited: bacnet.setField("treeFilter", text)
                Keys.onEscapePressed: { text = ""; bacnet.setField("treeFilter", ""); list.forceActiveFocus() }
                // una x per svuotare la ricerca
                Icon {
                    parent: search.field
                    visible: search.text.length > 0
                    anchors.right: parent.right; anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    name: ""; size: 16; color: clearArea.containsMouse ? root.c.text : root.c.textFaint
                    MouseArea {
                        id: clearArea
                        anchors.fill: parent; anchors.margins: -4
                        hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        onClicked: { search.text = ""; bacnet.setField("treeFilter", "") }
                    }
                }
            }
            Row {
                id: searchButtons
                visible: !search.field.activeFocus
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 2
            AppButton {
                compact: true; variant: "ghost"; iconName: ""
                enabled: bacnet.explorer.count > 0
                onClicked: bacnet.expandAll(true)
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: qsTr("Apri tutti i dispositivi già letti")
            }
            AppButton {
                compact: true; variant: "ghost"; iconName: ""
                enabled: bacnet.explorer.count > 0
                onClicked: bacnet.expandAll(false)
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: qsTr("Chiudi tutti i dispositivi")
            }
            AppButton {
                id: moreButton
                compact: true; variant: "ghost"; iconName: ""
                onClicked: treeMenu.popup(moreButton, 0, moreButton.height + 4)
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: qsTr("Altre azioni")
            }
            }
        }

        ListView {
            id: list
            objectName: "explorerTree"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: bacnet.explorer
            boundsBehavior: Flickable.StopAtBounds
            activeFocusOnTab: true
            ScrollBar.vertical: AppScrollBar {}
            highlightFollowsCurrentItem: false

            Keys.onUpPressed: root.move(-1)
            Keys.onDownPressed: root.move(1)
            Keys.onRightPressed: {
                var r = root.rowAt(bacnet.selectedRow)
                if (r && r.expandable && !r.expanded) bacnet.setNodeOpen(r.id, true)
                else root.move(1)
            }
            Keys.onLeftPressed: {
                var r = root.rowAt(bacnet.selectedRow)
                if (r && r.expandable && r.expanded) bacnet.setNodeOpen(r.id, false)
                else { var p = root.parentIndex(bacnet.selectedRow); if (p >= 0) root.choose(p, false, false) }
            }
            Keys.onReturnPressed: { var r = root.rowAt(bacnet.selectedRow); if (r && r.expandable) bacnet.toggleNode(r.id) }
            Keys.onSpacePressed: { var r = root.rowAt(bacnet.selectedRow); if (r && r.expandable) bacnet.toggleNode(r.id) }
            Keys.onMenuPressed: { var r = root.rowAt(bacnet.selectedRow); if (r) root.openMenu(r) }

            delegate: Rectangle {
                id: rowItem
                required property var model
                required property int index
                readonly property bool isMessage: model.kind === "info" || model.kind === "error"
                readonly property bool selected: model.id === bacnet.selectedNode
                readonly property bool isObject: model.kind === "object"
                // 7.18.4: lo stato a parole per i lettori di schermo (a video bastano colore e icona)
                Accessible.role: Accessible.ListItem
                Accessible.name: (model.label || "") + (root.toneText(model.tone || "") ? ", " + root.toneText(model.tone || "") : "")
                width: list.width
                height: 30
                radius: 7
                color: selected ? root.c.selection : area.containsMouse && !isMessage ? root.c.hover : "transparent"

                // la riga intera: sotto la freccia, che ha la sua area
                MouseArea {
                    id: area
                    anchors.fill: parent
                    hoverEnabled: true
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    cursorShape: rowItem.isMessage ? Qt.ArrowCursor : Qt.PointingHandCursor
                    onClicked: function(mouse) {
                        list.forceActiveFocus()
                        if (rowItem.isMessage) return
                        var m = rowItem.model
                        if (mouse.button === Qt.RightButton) {
                            if (!rowItem.selected) root.choose(rowItem.index, true, false)
                            else root.openMenu(bacnet.explorer.get(rowItem.index))
                            return
                        }
                        if (!rowItem.selected) {
                            root.choose(rowItem.index, false, true)
                        } else if (m.expandable) {
                            bacnet.toggleNode(m.id)
                        }
                    }
                    ToolTip.visible: containsMouse && rowItem.model.tone.length > 0 && !rowItem.isMessage
                    ToolTip.delay: 700
                    ToolTip.text: root.toneText(rowItem.model.tone)
                }

                Rectangle {
                    visible: rowItem.selected
                    x: 0; width: 3; height: 18; radius: 1.5
                    anchors.verticalCenter: parent.verticalCenter
                    color: root.c.accent
                }

                // gli oggetti non hanno la freccia: rientrano quanto basta per stare sotto l'icona del gruppo
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 4 + rowItem.model.depth * 14 + (rowItem.isObject ? 9 : 0)
                    anchors.rightMargin: 8
                    spacing: 5

                    // freccia per aprire e chiudere
                    Item {
                        visible: !rowItem.isObject
                        Layout.preferredWidth: 18
                        Layout.preferredHeight: 18
                        Icon {
                            anchors.centerIn: parent
                            visible: rowItem.model.expandable
                            name: ""
                            size: 18
                            color: chevronArea.containsMouse ? root.c.text : root.c.textFaint
                            rotation: rowItem.model.expanded ? 90 : 0
                            Behavior on rotation { NumberAnimation { duration: 110 } }
                        }
                        MouseArea {
                            id: chevronArea
                            anchors.fill: parent
                            anchors.margins: -5
                            enabled: rowItem.model.expandable
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: { list.forceActiveFocus(); bacnet.toggleNode(rowItem.model.id) }
                        }
                    }

                    // icona del tipo (o la rotella di lettura)
                    Item {
                        Layout.preferredWidth: 18
                        Layout.preferredHeight: 18
                        Icon {
                            anchors.centerIn: parent
                            visible: !rowItem.model.busy
                            name: rowItem.model.kind === "info" ? "" : rowItem.model.kind === "error" ? "" : rowItem.model.icon
                            size: rowItem.isObject ? 15 : 17
                            color: rowItem.model.kind === "error" || rowItem.model.tone === "error" ? root.c.danger
                                 : rowItem.model.kind === "network" ? root.c.accent
                                 : rowItem.model.kind === "device" ? (rowItem.selected ? root.c.accent : root.c.textMuted)
                                 : root.c.textFaint
                        }
                        Icon {
                            anchors.centerIn: parent
                            visible: rowItem.model.busy
                            name: ""
                            size: 16
                            color: root.c.accent
                            RotationAnimator on rotation { running: rowItem.model.busy && !theme.reduceMotion; from: 0; to: 360; duration: 1100; loops: Animation.Infinite }
                        }
                    }

                    // sigla dell'oggetto (AI 3), a larghezza fissa: i nomi restano in colonna
                    Text {
                        visible: rowItem.isObject
                        Layout.preferredWidth: 42
                        Layout.minimumWidth: 42
                        text: rowItem.model.sub
                        color: root.c.textFaint
                        font.family: theme.mono
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }

                    // nome, e per dispositivi e reti l'istanza o l'indirizzo accanto. Le
                    // larghezze si calcolano qui: il nome ha la precedenza e si taglia
                    // solo quando lo spazio manca davvero
                    Item {
                        id: labelBox
                        Layout.fillWidth: true
                        Layout.preferredHeight: 20
                        readonly property bool hasSub: (rowItem.model.kind === "device" || rowItem.model.kind === "network")
                                                       && rowItem.model.sub.length > 0
                        Text {
                            id: label
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, labelBox.width - (labelBox.hasSub ? Math.min(subText.implicitWidth, 44) + 7 : 0))
                            text: rowItem.model.label
                            textFormat: Text.PlainText
                            color: rowItem.isMessage ? (rowItem.model.kind === "error" ? root.c.danger : root.c.textMuted)
                                 : rowItem.model.tone === "error" ? root.c.danger
                                 : rowItem.model.tone === "oos" ? root.c.textMuted : root.c.text
                            font.pixelSize: rowItem.isMessage ? 12 : 13
                            font.italic: rowItem.isMessage
                            font.weight: rowItem.model.kind === "network" || rowItem.model.kind === "device" ? Font.DemiBold
                                       : rowItem.model.kind === "group" ? Font.Medium : Font.Normal
                            elide: Text.ElideRight
                            HoverHandler { id: labelHover }
                            ToolTip.visible: labelHover.hovered && label.truncated
                            ToolTip.delay: 500
                            ToolTip.text: label.text
                        }
                        Text {
                            id: subText
                            visible: labelBox.hasSub
                            anchors.verticalCenter: parent.verticalCenter
                            x: label.width + 7
                            width: Math.max(0, labelBox.width - x)
                            text: rowItem.model.sub
                            color: root.c.textFaint
                            font.family: theme.mono
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }

                    // pallino rosso con il numero di oggetti in allarme (sul ramo chiuso)
                    Rectangle {
                        visible: rowItem.model.alarms > 0 && !rowItem.isObject && !rowItem.model.expanded
                        Layout.preferredWidth: Math.max(16, alarmText.implicitWidth + 8)
                        Layout.preferredHeight: 16
                        radius: 8
                        color: root.c.dangerSoft
                        Text {
                            id: alarmText
                            anchors.centerIn: parent
                            text: rowItem.model.alarms
                            color: root.c.danger
                            font.pixelSize: 10
                            font.weight: Font.DemiBold
                        }
                    }
                    // 7.14: in allarme, guasto o forzato non lo dice solo il colore del valore
                    Icon {
                        readonly property string tone: rowItem.model.tone || ""
                        visible: rowItem.isObject && (tone === "alarm" || tone === "fault" || tone === "overridden")
                        name: "\ue002"
                        size: 14
                        color: root.valueColor(tone)
                        HoverHandler { id: toneHover }
                        ToolTip.visible: toneHover.hovered
                        ToolTip.delay: 300
                        ToolTip.text: root.toneText(tone)
                    }
                    // valore (oggetti) o conteggio (gruppi, dispositivi chiusi, reti)
                    Text {
                        id: valueText
                        readonly property real cap: rowItem.width * (rowItem.isObject ? 0.36 : 0.3)
                        visible: text.length > 0 && !rowItem.isMessage && !(rowItem.model.kind === "device" && rowItem.model.expanded)
                        Layout.preferredWidth: Math.min(implicitWidth, cap)
                        Layout.minimumWidth: Math.min(implicitWidth, cap)
                        text: rowItem.model.value
                        color: rowItem.isObject ? root.valueColor(rowItem.model.tone) : root.c.textFaint
                        font.family: rowItem.isObject ? theme.mono : theme.sans
                        font.pixelSize: rowItem.isObject ? 12 : 11
                        font.weight: rowItem.isObject ? Font.DemiBold : Font.Normal
                        horizontalAlignment: Text.AlignRight
                        elide: Text.ElideRight
                        HoverHandler { id: valueHover }
                        ToolTip.visible: valueHover.hovered && valueText.truncated
                        ToolTip.delay: 450
                        ToolTip.text: valueText.text
                    }
                    // 7.22 (segnalazione dell'utente): un'unita' lunga come "kilojoules-per-kilogram-dry-air"
                    // prendeva tutta la larghezza che voleva, il nome restava "B0..." e un'unita' ancora
                    // piu' lunga gli finiva sopra. Ora ha un tetto, i puntini e il testo intero sopra
                    Text {
                        id: unitText
                        objectName: "treeUnits"
                        readonly property real cap: rowItem.width * (rowItem.width < 360 ? 0.15 : 0.2)
                        visible: rowItem.isObject && text.length > 0
                        Layout.preferredWidth: Math.min(Math.ceil(implicitWidth) + 1, cap)
                        Layout.maximumWidth: Math.min(Math.ceil(implicitWidth) + 1, cap)
                        Layout.minimumWidth: Math.min(Math.ceil(implicitWidth) + 1, cap)
                        text: rowItem.model.units
                        textFormat: Text.PlainText
                        color: root.c.textMuted
                        font.pixelSize: 11
                        elide: Text.ElideRight
                        HoverHandler { id: unitHover }
                        ToolTip.visible: unitHover.hovered && unitText.truncated
                        ToolTip.delay: 450
                        ToolTip.text: unitText.text
                    }
                }
            }

            // niente dispositivi
            Column {
                anchors.centerIn: parent
                visible: list.count === 0
                width: Math.min(260, list.width - 30)
                spacing: 6
                Text {
                    width: parent.width
                    text: bacnet.fields.treeFilter.length || bacnet.fields.treeStatus !== "all" ? qsTr("Niente corrisponde alla ricerca")
                          : bacnet.discovering ? qsTr("Ricerca in corso…") : qsTr("Nessun dispositivo")
                    color: root.c.textMuted
                    font.pixelSize: 13
                    font.weight: Font.Medium
                    horizontalAlignment: Text.AlignHCenter
                }
                Text {
                    width: parent.width
                    text: bacnet.fields.treeStatus !== "all" ? qsTr("Cambia il filtro dal menu Vista.")
                          : bacnet.fields.treeFilter.length
                          ? qsTr("La ricerca guarda i dispositivi trovati e gli oggetti già letti: con Leggi tutti gli oggetti vale per tutta la rete.")
                          : !bacnet.running ? qsTr("Avvia BACnet dalla barra in alto (oppure la Demo), poi cerca i dispositivi.")
                          : qsTr("Premi Cerca dispositivi: il Who-Is trova i dispositivi della rete e quelli dietro i router.")
                    color: root.c.textMuted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                }
                AppButton {
                    anchors.horizontalCenter: parent.horizontalCenter
                    visible: bacnet.running && !bacnet.discovering && !bacnet.fields.treeFilter.length && bacnet.fields.treeStatus === "all"
                    compact: true; variant: "primary"; iconName: ""; text: qsTr("Cerca dispositivi")
                    onClicked: root.discoverRequested()
                }
            }
        }

        // stato in fondo: ricerca, letture, riepilogo
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Rectangle {
                width: 7; height: 7; radius: 3.5
                visible: bacnet.discovering || bacnet.explorerSummary.loading > 0
                color: root.c.success
                SequentialAnimation on opacity {
                    running: parent.visible && !theme.reduceMotion; loops: Animation.Infinite
                    NumberAnimation { to: 0.25; duration: 650 }
                    NumberAnimation { to: 1; duration: 650 }
                }
            }
            Text {
                Layout.fillWidth: true
                readonly property var s: bacnet.explorerSummary
                text: bacnet.discovering ? bacnet.discoveryPhase
                      : s.loading > 0 ? qsTr("Lettura degli oggetti di ") + s.loading + (s.loading === 1 ? qsTr(" dispositivo") : qsTr(" dispositivi")) + "…"
                      : s.devices > 0 ? s.devices + (s.devices === 1 ? qsTr(" dispositivo") : qsTr(" dispositivi")) + " · "
                                        + s.loaded + qsTr(" letti · ") + s.points + qsTr(" oggetti")
                      : bacnet.discoveryPhase
                color: bacnet.discoveryWarning ? root.c.warning : root.c.textFaint
                font.pixelSize: 11
                elide: Text.ElideRight
                HoverHandler { id: statusHover }
                ToolTip.visible: statusHover.hovered && truncated
                ToolTip.delay: 400
                ToolTip.text: text
            }
        }
    }

    // --- menu
    AppMenu {
        id: treeMenu
        Action { text: qsTr("Cerca dispositivi (Who-Is)"); enabled: bacnet.running && !bacnet.discovering; onTriggered: root.discoverRequested() }
        Action {
            text: qsTr("Leggi gli oggetti di tutti i dispositivi")
            enabled: bacnet.running && bacnet.explorerSummary.loaded < bacnet.explorerSummary.devices
            onTriggered: bacnet.loadAllObjects()
        }
        Action { text: qsTr("Esporta i punti letti in EDE…"); enabled: bacnet.explorerSummary.loaded > 0; onTriggered: root.exportEde() }
        Action { text: qsTr("Svuota l'elenco dei dispositivi"); enabled: bacnet.devices.count > 0 && !bacnet.discovering; onTriggered: bacnet.clearDevices() }
        Action { text: qsTr("Nascondi l'albero"); onTriggered: root.hideRequested() }
    }
    AppMenu {
        id: networkMenu
        Action { text: qsTr("Cerca dispositivi (Who-Is)"); enabled: bacnet.running && !bacnet.discovering; onTriggered: root.discoverRequested() }
        Action {
            text: qsTr("Leggi gli oggetti di tutti i dispositivi")
            enabled: bacnet.running && bacnet.explorerSummary.loaded < bacnet.explorerSummary.devices
            onTriggered: bacnet.loadAllObjects()
        }
        Action { text: qsTr("Apri tutti i dispositivi letti"); onTriggered: bacnet.expandAll(true) }
        Action { text: qsTr("Chiudi tutti i dispositivi"); onTriggered: bacnet.expandAll(false) }
    }
    AppMenu {
        id: deviceMenu
        MenuItem {
            id: gfxItem
            objectName: "gfxMenuItem"
            // in un Menu una voce nascosta deve anche avere altezza 0, se no resta il buco
            visible: root.menuDistech && backend.platform.distechOpen
            height: visible ? 32 : 0
            text: qsTr("Apri in EC-gfxProgram")
            enabled: bacnet.gfxInstalled && bacnet.gfxHost(root.menuRow.device === undefined ? -1 : root.menuRow.device).length > 0
            onTriggered: root.gfxRequested(root.menuRow.device)
            contentItem: Text {
                leftPadding: 8
                verticalAlignment: Text.AlignVCenter
                text: gfxItem.text
                color: gfxItem.enabled ? theme.c.text : theme.c.textFaint
                font.pixelSize: 13
            }
            background: Rectangle { radius: 6; color: gfxItem.highlighted ? theme.c.hover : "transparent" }
        }
        Action { text: qsTr("Aggiorna i valori"); enabled: bacnet.running && bacnet.objectsTotal > 0 && !bacnet.objectsLoading; onTriggered: bacnet.refreshValues() }
        Action { text: qsTr("Rileggi l'elenco degli oggetti"); enabled: bacnet.running && !bacnet.objectsLoading; onTriggered: bacnet.reloadDevice(root.menuRow.device) }
        Action {
            text: qsTr("Chiedi di nuovo solo a lui (Who-Is)")
            enabled: bacnet.running && !bacnet.discovering
            onTriggered: bacnet.discoverDevice(root.menuRow.device)     // senza toccare le opzioni del Who-Is
        }
        Action { text: qsTr("Leggi l'ora del dispositivo"); enabled: bacnet.running; onTriggered: bacnet.readDeviceTime(String(root.menuRow.device)) }
        Action { text: qsTr("Copia l'istanza"); onTriggered: backend.copyText(String(root.menuRow.device)) }
        Action {
            text: qsTr("Copia l'indirizzo")
            onTriggered: {
                for (var i = 0; i < bacnet.devices.count; i++)
                    if (bacnet.devices.get(i).instance === root.menuRow.device) backend.copyText(bacnet.devices.get(i).address)
            }
        }
        Action { text: qsTr("Togli dall'elenco"); onTriggered: bacnet.forgetDevice(root.menuRow.device) }
    }
    AppMenu {
        id: groupMenu
        Action {
            text: qsTr("Tutti gli oggetti del gruppo nel monitor COV")
            enabled: bacnet.running
            onTriggered: {
                var keys = []
                for (var i = 0; i < bacnet.objects.count; i++) {
                    var o = bacnet.objects.get(i)
                    if (o.watchable) keys.push(o.key)
                }
                if (keys.length) bacnet.watchMany(keys)
            }
        }
        Action { text: root.menuRow.expanded ? qsTr("Chiudi il gruppo") : qsTr("Apri il gruppo"); onTriggered: bacnet.toggleNode(root.menuRow.id) }
    }
    AppMenu {
        id: objectMenu
        Action {
            text: qsTr("Aggiungi al monitor COV")
            enabled: bacnet.running && ["analog-input", "analog-output", "analog-value", "binary-input", "binary-output",
                                        "binary-value", "multi-state-input", "multi-state-output", "multi-state-value",
                                        "integer-value", "positive-integer-value", "large-analog-value", "loop",
                                        "accumulator", "pulse-converter", "character-string-value"].indexOf(root.menuRow.type) >= 0
            onTriggered: bacnet.watch(root.menuRow.key)
        }
        Action {
            text: qsTr("Riconosci l'allarme")
            // il clic destro apre l'oggetto: si accende quando la lettura dice che c'è da riconoscere
            enabled: bacnet.running && !bacnet.propertiesLoading && bacnet.objectKey === root.menuRow.key
                     && (bacnet.objectDetail.unacked || "").length > 0
            onTriggered: bacnet.acknowledgeObject()
        }
        Action { text: qsTr("Rileggi le proprietà"); enabled: bacnet.running; onTriggered: bacnet.openObject(root.menuRow.key) }
        Action { text: qsTr("Copia il valore"); onTriggered: backend.copyText(root.menuRow.value + (root.menuRow.units ? " " + root.menuRow.units : "")) }
        Action { text: qsTr("Copia l'oggetto (tipo,istanza)"); onTriggered: backend.copyText(root.menuRow.key) }
        Action { text: qsTr("Copia il nome"); onTriggered: backend.copyText(root.menuRow.label) }
    }
}
