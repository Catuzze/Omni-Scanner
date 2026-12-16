import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

Rectangle {
    id: root
    property bool overviewActive: false
    signal openOverview()
    property int current: 0
    property var pages: []
    property string section: "modbus"
    readonly property var c: theme.c
    signal navigate(int index)
    signal sectionPicked(string section)
    // 7.13: Personalizza (le pagine si spostano e si nascondono dalla barra)
    property bool editing: false
    signal movePage(int index, int delta)
    signal togglePage(int index)
    signal customize()
    signal openPalette()
    signal openAbout()
    // 7.22: pagine in una finestra a parte; index e' quello di `pages`, -1 la Panoramica
    property bool overviewDetached: false
    signal openPageWindow(int index)
    signal returnPage(int index)
    // 7.17.1 (richiesta dell'utente): barra a comparsa. Con autoHide a riposo resta la striscia
    // delle icone (railWidth); passandoci sopra si apre dopo un attimo, sopra la pagina (Main.qml
    // tiene il posto della sola striscia), e si richiude uscendo. In Personalizza resta aperta.
    property bool autoHide: false
    signal toggleAutoHide()
    readonly property int railWidth: 64
    property bool hoverOpen: false
    readonly property bool docked: !autoHide || editing        // occupa tutta la sua larghezza
    readonly property bool compact: !docked && !hoverOpen
    readonly property bool overlay: !docked && hoverOpen       // aperta sopra la pagina
    onAutoHideChanged: hoverOpen = autoHide && sideHover.hovered
    property real availableWindowWidth: 1180
    readonly property int expandedWidth: 224 + Math.min(44, Math.max(0, Math.round((availableWindowWidth - 1180) / 4)))
    clip: autoHide
    // Keep an opaque base even when the sidebar slides over a busy table.
    gradient: Gradient {
        GradientStop { position: 0; color: Qt.tint(root.c.sidebar, theme.dark ? "#1410c4bd" : "#1211aaa3") }
        GradientStop { position: 0.46; color: root.c.sidebar }
        GradientStop { position: 1; color: Qt.tint(root.c.sidebar, theme.dark ? "#0e679bb4" : "#0c408698") }
    }

    HoverHandler {
        id: sideHover
        onHoveredChanged: {
            if (hovered) {
                closeTimer.stop()
                if (root.autoHide && !root.hoverOpen) openTimer.restart()
            } else {
                openTimer.stop()
                if (root.hoverOpen) closeTimer.restart()
            }
        }
    }
    // un attimo prima di aprire: passando col mouse verso il bordo sinistro non si apre per sbaglio
    Timer { id: openTimer; objectName: "sidebarOpenTimer"; interval: 300; onTriggered: root.hoverOpen = true }
    Timer { id: closeTimer; interval: 250; onTriggered: root.hoverOpen = false }

    // Lightweight layered highlights also work with the software renderer.
    component GlassSelection: Rectangle {
        id: glass
        property bool raised: false
        radius: height / 2
        border.color: raised ? (theme.dark ? "#667be3dc" : "#7057a69f")
                             : (theme.dark ? "#3949cfc5" : "#414caaa2")
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.tint(root.c.selection, glass.raised ?
                            (theme.dark ? "#3461dad1" : "#acffffff") : (theme.dark ? "#1461dad1" : "#55ffffff")) }
            GradientStop { position: 1; color: root.c.selection }
        }
        Rectangle {
            anchors.fill: parent
            anchors.margins: 1
            color: "transparent"
            radius: parent.radius - 1
            border.color: theme.dark ? (glass.raised ? "#1dffffff" : "#09ffffff") : "#99ffffff"
        }
    }
    component FooterButton: Rectangle {
        id: footerItem
        property string what: ""
        property string iconName: ""
        property string label: ""
        property string hint: ""
        property bool wide: false            // con il nome accanto all'icona
        Layout.fillWidth: wide || root.compact
        Layout.preferredWidth: wide || root.compact ? -1 : 36
        Layout.preferredHeight: 34
        radius: 8
        objectName: "sidebar_" + what
        color: footerArea.containsMouse ? root.c.hover : what === "customize" && root.editing ? root.c.accentSoft : "transparent"
        function run() {
            if (what === "customize") root.customize()
            else if (what === "palette") root.openPalette()
            else if (what === "about") root.openAbout()
            else theme.toggle()
        }
        // 7.18.2 (BS-10): anche da tastiera
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: label
        Keys.onReturnPressed: run()
        Keys.onEnterPressed: run()
        Keys.onSpacePressed: run()
        FocusRing {}
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: footerItem.wide || root.compact ? 10 : 0; anchors.rightMargin: footerItem.wide ? 10 : 0
            spacing: 10
            Icon { name: footerItem.iconName; size: 18; color: footerArea.containsMouse ? root.c.text : root.c.textMuted
                   Layout.alignment: footerItem.wide || root.compact ? Qt.AlignLeft | Qt.AlignVCenter : Qt.AlignCenter }
            Text { visible: footerItem.wide && !root.compact; text: footerItem.label; color: root.c.textMuted; font.pixelSize: 13; font.weight: Font.Medium; Layout.fillWidth: true; elide: Text.ElideRight }
            Text { visible: footerItem.wide && footerArea.containsMouse && !root.compact && footerItem.hint.length > 0; text: footerItem.hint; color: root.c.textFaint; font.pixelSize: 10; font.family: theme.mono }
        }
        MouseArea {
            id: footerArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: footerItem.run()
            ToolTip.visible: containsMouse && (!footerItem.wide || root.compact)
            ToolTip.delay: 500
            ToolTip.text: footerItem.label + (footerItem.hint.length ? "  ·  " + footerItem.hint : "")
        }
    }
    // 7.22: il pulsante "Apri in una finestra" di una voce; con la pagina fuori resta in vista (in
    // azzurro) e la riporta nella finestra principale
    component WindowButton: Rectangle {
        id: wb
        property string key: ""
        property int pageIndex: -1
        property bool detached: false
        property bool hovering: false
        objectName: "pageWindow_" + key
        visible: !root.editing && !root.compact && (detached || hovering || wbArea.containsMouse)
        implicitWidth: 24; implicitHeight: 24
        width: 24; height: 24; radius: 6
        color: wbArea.containsMouse ? root.c.hover : "transparent"
        Accessible.role: Accessible.Button
        Accessible.name: wbArea.tip
        Icon { anchors.centerIn: parent; name: "\ue89e"; size: 15; color: wb.detached ? root.c.accent : wbArea.containsMouse ? root.c.text : root.c.textMuted }
        MouseArea {
            id: wbArea
            readonly property string tip: wb.detached ? qsTr("In un'altra finestra: clic per riportarla qui")
                                                      : qsTr("Apri in una finestra (Ctrl+Shift+N per la pagina aperta)")
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: wb.detached ? root.returnPage(wb.pageIndex) : root.openPageWindow(wb.pageIndex)
            ToolTip.visible: containsMouse
            ToolTip.delay: 400
            ToolTip.text: tip
        }
    }
    // il menu del tasto destro sulle voci (anche nella striscia delle icone)
    AppMenu {
        id: windowMenu
        objectName: "sidebarWindowMenu"
        property int target: -1
        property bool targetDetached: false
        function show(index, isDetached, item, x, y) {
            target = index
            targetDetached = isDetached
            popup(item, x, y)
        }
        Action {
            text: windowMenu.targetDetached ? qsTr("Mostra la finestra") : qsTr("Apri in una finestra")
            onTriggered: root.openPageWindow(windowMenu.target)
        }
        Action {
            text: qsTr("Riporta nella finestra principale")
            enabled: windowMenu.targetDetached
            onTriggered: root.returnPage(windowMenu.target)
        }
    }
    // 7.13: in Personalizza piu' larga, per le frecce e l'occhio accanto ai nomi
    implicitWidth: editing ? 300 : compact ? railWidth : expandedWidth
    Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: root.c.border }

    // 7.14.2: in una finestra bassa (fino a 1180x600) il contenuto non stava: l'elenco delle pagine
    // scorreva senza farlo vedere (Esplora dispositivo e Diagnosi linea sparite) e Lingua usciva
    // dal fondo. Ora scorre l'elenco, con la barra di scorrimento visibile, finche' ne restano in
    // vista almeno tre voci; se non basta, l'elenco torna intero e scorre tutta la barra.
    Flickable {
        id: sideScroll
        objectName: "sideScroll"
        anchors.fill: parent
        anchors.margins: root.compact ? 8 : 14
        anchors.rightMargin: 4             // la barra di scorrimento sta nel margine, non sui testi
        contentWidth: width
        contentHeight: Math.max(height, sideColumn.whole ? sideColumn.implicitHeight : sideColumn.squeezed)
        interactive: contentHeight > height + 0.5
        clip: interactive
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar { alwaysShown: sideScroll.interactive }

        ColumnLayout {
            id: sideColumn
            width: sideScroll.width - 10
            height: sideScroll.contentHeight
            spacing: 4
            // l'altezza che serve con tre voci dell'elenco in vista; se manca anche questa scorre tutto
            readonly property real listMin: Math.min(navList.contentHeight, 3 * 40 + 2 * navList.spacing)
            readonly property real squeezed: implicitHeight - navList.implicitHeight + listMin
            readonly property bool whole: sideScroll.height < squeezed

            // --- logo
            RowLayout {
                Layout.fillWidth: true
                Layout.bottomMargin: root.height < 670 ? 10 : 18
                Layout.topMargin: 4
                spacing: 10
                Image {
                    source: theme.edition.logo
                    sourceSize: Qt.size(76, 76)
                    Layout.preferredWidth: 38; Layout.preferredHeight: 38
                    Layout.alignment: root.compact ? Qt.AlignHCenter : Qt.AlignLeft
                    smooth: true; mipmap: true
                }
                Column {
                    visible: !root.compact
                    Layout.fillWidth: true
                    spacing: 1
                    Text { text: theme.edition.name; color: root.c.text; font.pixelSize: 15; font.weight: Font.DemiBold }
                    Text {
                        width: parent.width
                        // una beta ("7.0-beta1") e' lunga: solo la versione, i protocolli sono nel selettore sotto
                        text: backend.version.indexOf("-") >= 0 ? qsTr("Versione ") + backend.version
                                                                : qsTr("Modbus · BACnet  ·  v") + backend.version
                        color: root.c.textFaint
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                }
            }

            Rectangle {
                id: overview
                objectName: "overviewButton"
                Layout.fillWidth: true
                Layout.bottomMargin: 12
                Layout.preferredHeight: 40
                radius: 13
                color: overviewArea.containsMouse ? root.c.hover : "transparent"
                GlassSelection { anchors.fill: parent; radius: parent.radius; visible: root.overviewActive }
                // 7.18.2 (BS-10): anche da tastiera (Tab, poi Invio o Spazio)
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: qsTr("Panoramica")
                Keys.onReturnPressed: root.openOverview()
                Keys.onEnterPressed: root.openOverview()
                Keys.onSpacePressed: root.openOverview()
                FocusRing {}
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 10; anchors.rightMargin: 10
                    spacing: 10
                    Icon { name: "\ue88a"; size: 20; color: root.overviewActive ? root.c.accent : root.c.textMuted }
                    Text { visible: !root.compact; text: qsTr("Panoramica"); color: root.overviewActive ? root.c.text : root.c.textMuted; font.pixelSize: 13
                           font.weight: root.overviewActive ? Font.DemiBold : Font.Medium; Layout.fillWidth: true }
                }
                MouseArea {
                    id: overviewArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    onClicked: function(mouse) {
                        if (mouse.button === Qt.RightButton) windowMenu.show(-1, root.overviewDetached, overview, mouse.x, mouse.y)
                        else root.openOverview()
                    }
                }
                WindowButton {
                    anchors.right: parent.right; anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    key: "overview"
                    pageIndex: -1
                    detached: root.overviewDetached
                    hovering: overviewArea.containsMouse
                }
            }

            // The indicator and the three hit targets share the same geometry.
            Rectangle {
                id: sectionSwitch
                objectName: "sectionSwitch"
                Layout.fillWidth: true
                Layout.leftMargin: -4
                Layout.rightMargin: -4
                Layout.bottomMargin: 12
                Layout.preferredHeight: root.compact ? 104 : 52
                readonly property int inset: 4
                readonly property real cellWidth: (width - 2 * inset) / (root.compact ? 1 : 3)
                readonly property real cellHeight: (height - 2 * inset) / (root.compact ? 3 : 1)
                radius: Math.min(width, height) / 2
                border.color: theme.dark ? "#394f656c" : "#45628084"
                gradient: Gradient {
                    GradientStop { position: 0; color: theme.dark ? "#0b1518" : "#dce9ea" }
                    GradientStop { position: 1; color: theme.dark ? "#182629" : "#edf5f5" }
                }
                // 7.18.2 (BS-10): una fermata del Tab; le frecce passano da una sezione all'altra
                readonly property var keys: ["modbus", "bacnet", "network"]
                activeFocusOnTab: true
                Accessible.role: Accessible.PageTabList
                Accessible.name: qsTr("Sezione: %1").arg(root.section === "network" ? qsTr("Rete") : root.section === "bacnet" ? qsTr("BACnet") : qsTr("Modbus"))
                function step(delta) {
                    var i = Math.max(0, keys.indexOf(root.section))
                    var next = Math.max(0, Math.min(keys.length - 1, i + delta))
                    if (next !== i || root.overviewActive) root.sectionPicked(keys[next])
                }
                Keys.onLeftPressed: step(-1)
                Keys.onRightPressed: step(1)
                Keys.onUpPressed: step(-1)
                Keys.onDownPressed: step(1)
                FocusRing {}
                GlassSelection {
                    objectName: "sectionPill"
                    raised: true
                    readonly property int positionIndex: Math.max(0, sectionSwitch.keys.indexOf(root.section))
                    visible: !root.overviewActive
                    width: sectionSwitch.cellWidth
                    height: sectionSwitch.cellHeight
                    x: sectionSwitch.inset + (root.compact ? 0 : positionIndex * width)
                    y: sectionSwitch.inset + (root.compact ? positionIndex * height : 0)
                    Behavior on x { NumberAnimation { duration: theme.reduceMotion ? 0 : 185; easing.type: Easing.OutCubic } }
                    Behavior on y { NumberAnimation { duration: theme.reduceMotion ? 0 : 185; easing.type: Easing.OutCubic } }
                }
                Grid {
                    anchors.fill: parent
                    anchors.margins: sectionSwitch.inset
                    columns: root.compact ? 1 : 3
                    Repeater {
                        model: [{ key: "modbus", text: qsTr("Modbus"), short: "MB", hint: "Ctrl+1" }, { key: "bacnet", text: qsTr("BACnet"), short: "BAC", hint: "Ctrl+2" }, { key: "network", text: qsTr("Rete"), short: "IP", hint: "Ctrl+3" }]
                        delegate: Rectangle {
                            id: seg
                            required property var modelData
                            readonly property bool active: !root.overviewActive && root.section === modelData.key
                            // acceso o in avvio: si vede anche dall'altra sezione
                            readonly property string state: modelData.key === "modbus"
                                ? (backend.connected ? "on" : backend.connectionState === "disconnected" ? "off" : "busy")
                                : modelData.key === "network" ? (backend.network.capture.running ? "on" : backend.network.busy ? "busy" : "off")
                                : (bacnet.running ? "on" : bacnet.state === "stopped" ? "off" : "busy")
                            objectName: "section_" + modelData.key
                            width: sectionSwitch.cellWidth
                            height: sectionSwitch.cellHeight
                            radius: height / 2
                            color: !active && segArea.containsMouse ? root.c.hover : "transparent"
                            Text {
                                anchors.centerIn: parent
                                anchors.verticalCenterOffset: -1
                                text: root.compact ? seg.modelData.short : seg.modelData.text
                                font.pixelSize: root.compact ? 11 : seg.width >= 75 ? 14 : 12
                                font.weight: seg.active ? Font.DemiBold : Font.Medium
                                color: seg.active ? root.c.text : root.c.textMuted
                            }
                            Rectangle {
                                visible: seg.state !== "off"
                                anchors.horizontalCenter: parent.horizontalCenter
                                anchors.bottom: parent.bottom
                                anchors.bottomMargin: root.compact ? 3 : 6
                                width: root.compact ? 5 : 6
                                height: width
                                radius: width / 2
                                color: seg.state === "on" ? root.c.success : root.c.warning
                            }
                            MouseArea {
                                id: segArea
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.sectionPicked(seg.modelData.key)
                                ToolTip.visible: containsMouse
                                ToolTip.delay: 600
                                ToolTip.text: seg.modelData.text + " (" + seg.modelData.hint + ")"
                                    + (seg.state === "on" ? (seg.modelData.key === "modbus" ? qsTr(": connesso") : qsTr(": attivo")) : "")
                            }
                        }
                    }
                }
            }

            Text { visible: !root.compact; text: root.section === "network" ? qsTr("Rete IP") : root.section === "bacnet" ? "BACnet/IP" : "Modbus TCP · RTU"; font.pixelSize: 12; font.weight: Font.Medium; color: root.c.textMuted; Layout.leftMargin: 10; Layout.bottomMargin: 6 }

            // In una finestra bassa l'elenco scorre senza spingere giù i comandi.
            ListView {
                id: navList
                objectName: "navList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.maximumHeight: contentHeight
                Layout.minimumHeight: sideColumn.whole ? contentHeight : sideColumn.listMin
                implicitHeight: contentHeight
                clip: true
                interactive: contentHeight > height
                boundsBehavior: Flickable.StopAtBounds
                spacing: 4
                model: root.pages
                ScrollBar.vertical: AppScrollBar { visible: navList.interactive; alwaysShown: true }
                // 7.18.2 (BS-10): l'elenco delle pagine e' una fermata del Tab: frecce su e giu' per
                // scegliere, Invio o Spazio per aprire (come il clic); parte dalla pagina aperta
                activeFocusOnTab: true
                keyNavigationEnabled: true
                Accessible.role: Accessible.List
                Accessible.name: qsTr("Pagine")
                onActiveFocusChanged: if (activeFocus) {
                    for (var i = 0; i < root.pages.length; i++)
                        if (root.pages[i].local === root.current) { currentIndex = i; break }
                }
                Keys.onReturnPressed: if (currentIndex >= 0) root.navigate(currentIndex)
                Keys.onEnterPressed: if (currentIndex >= 0) root.navigate(currentIndex)
                Keys.onSpacePressed: if (currentIndex >= 0) root.navigate(currentIndex)
                // 7.22: tasto Menu o Maiusc+F10, il menu della voce (Apri in una finestra), come nelle tabelle
                Keys.onPressed: function(event) {
                    if (currentIndex < 0 || !currentItem) return
                    if (event.key === Qt.Key_Menu || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                        windowMenu.show(currentIndex, !!root.pages[currentIndex].detached, currentItem, 24, currentItem.height / 2)
                        event.accepted = true
                    }
                }
                // la pagina aperta resta in vista anche quando l'elenco scorre
                function revealCurrent() {
                    for (var i = 0; i < root.pages.length; i++)
                        if (root.pages[i].local === root.current) { positionViewAtIndex(i, ListView.Contain); return }
                }
                onHeightChanged: Qt.callLater(revealCurrent)
                Connections {
                    target: root
                    function onCurrentChanged() { Qt.callLater(navList.revealCurrent) }
                    function onPagesChanged() { Qt.callLater(navList.revealCurrent) }
                }
                delegate: Rectangle {
                    id: nav
                    required property var modelData
                    required property int index
                    // modelData.local: il posto d'origine della pagina (le pagine si possono riordinare)
                    readonly property bool active: modelData.local === root.current
                    opacity: modelData.hidden ? 0.45 : 1
                    width: navList.width
                    height: root.height < 670 || root.pages.length > 8 ? 36 : 40
                    radius: 13
                    color: navArea.containsMouse ? root.c.hover : "transparent"
                    GlassSelection { anchors.fill: parent; radius: parent.radius; visible: nav.active }
                    Accessible.role: Accessible.ListItem
                    Accessible.name: modelData.title + (nav.active ? qsTr(", aperta") : "")
                    FocusRing { shown: nav.ListView.isCurrentItem && navList.activeFocus; anchors.margins: 0 }
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10; anchors.rightMargin: 10
                        spacing: 10
                        z: 1                    // sopra navArea: i pulsanti della riga hanno il loro clic
                        Icon { name: modelData.icon; size: 20; color: nav.active ? root.c.accent : root.c.textMuted }
                        Text { id: navTitle; visible: !root.compact; text: modelData.title; color: nav.active ? root.c.text : root.c.textMuted; font.pixelSize: 13; font.weight: nav.active ? Font.DemiBold : Font.Medium; Layout.fillWidth: true; elide: Text.ElideRight }
                        Text { visible: !!modelData.soon && !root.editing && !root.compact; text: qsTr("presto"); color: root.c.textFaint; font.pixelSize: 10 }
                        // pastiglia: rossa (allarmi, cattura), azzurra (oggetti nel monitor), verde (simulatore acceso)
                        Rectangle {
                            readonly property string tone: modelData.badgeTone || "danger"
                            visible: !!modelData.badge && !navArea.containsMouse && !root.editing && !root.compact
                            height: 18; width: Math.max(18, badgeText.implicitWidth + 10); radius: 9
                            color: tone === "info" ? root.c.accentSoft : tone === "success" ? root.c.successSoft : root.c.dangerSoft
                            Text {
                                id: badgeText
                                anchors.centerIn: parent
                                text: modelData.badge || ""
                                color: parent.tone === "info" ? root.c.accent : parent.tone === "success" ? root.c.success : root.c.danger
                                font.pixelSize: 10
                                font.weight: Font.DemiBold
                            }
                        }
                        Text {
                            id: altHint
                            // 7.22: accanto c'e' anche il pulsante della finestra; se il nome non ci sta
                            // piu' intero la scorciatoia lascia il posto (resta nel menu Comandi)
                            visible: !modelData.soon && navArea.containsMouse && !root.editing && !root.compact && modelData.position >= 0 && modelData.position < 10
                                     && navTitle.implicitWidth + implicitWidth + 19 + 24 + 3 * 10 + 20 <= nav.width
                            text: "Alt+" + (modelData.position === 9 ? 0 : modelData.position + 1)
                            color: root.c.textFaint; font.pixelSize: 10; font.family: theme.mono
                        }
                        // 7.22: apri in una finestra (al passaggio del mouse); staccata resta in vista
                        WindowButton {
                            key: nav.modelData.key
                            pageIndex: nav.index
                            detached: !!nav.modelData.detached
                            hovering: navArea.containsMouse
                        }
                        // 7.13: in Personalizza, su / giu' / nascondi
                        Repeater {
                            model: root.editing ? [
                                { icon: "\ue5d8", tip: qsTr("Sposta su"), on: index > 0, act: -1 },
                                { icon: "\ue5db", tip: qsTr("Sposta giù"), on: index < root.pages.length - 1, act: 1 },
                                { icon: modelData.hidden ? "\ue8f4" : "\ue8f5", tip: modelData.hidden ? qsTr("Mostra nella barra") : qsTr("Nascondi dalla barra"), on: true, act: 0 }
                            ] : []
                            delegate: Rectangle {
                                id: editButton
                                required property var modelData
                                objectName: "pageEdit_" + nav.modelData.key + "_" + modelData.act
                                width: 24; height: 24; radius: 6
                                color: editArea.containsMouse && modelData.on ? root.c.hover : "transparent"
                                opacity: modelData.on ? 1 : 0.3
                                Icon { anchors.centerIn: parent; name: editButton.modelData.icon; size: 15; color: root.c.textMuted }
                                MouseArea {
                                    id: editArea
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    enabled: editButton.modelData.on
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: editButton.modelData.act === 0 ? root.togglePage(nav.index) : root.movePage(nav.index, editButton.modelData.act)
                                    ToolTip.visible: containsMouse
                                    ToolTip.delay: 400
                                    ToolTip.text: editButton.modelData.tip
                                }
                            }
                        }
                    }
                    // nella striscia delle icone la pastiglia diventa un pallino sull'angolo dell'icona
                    Rectangle {
                        objectName: "railBadge"
                        visible: root.compact && !!modelData.badge
                        x: 25; y: 6
                        width: 9; height: 9; radius: 4.5
                        color: (modelData.badgeTone || "danger") === "info" ? root.c.accent
                             : modelData.badgeTone === "success" ? root.c.success : root.c.danger
                        border.width: 1.5
                        border.color: root.c.sidebar
                    }
                    MouseArea {
                        id: navArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        onClicked: function(mouse) {
                            if (mouse.button === Qt.RightButton) windowMenu.show(nav.index, !!nav.modelData.detached, nav, mouse.x, mouse.y)
                            else root.navigate(nav.index)
                        }
                    }
                }
            }

            // quando l'elenco continua sopra o sotto, una sfumatura sul bordo (ferma: figlia del
            // ListView, non del suo contenuto che scorre)
            Rectangle {
                parent: navList
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                height: 24
                visible: navList.interactive && !navList.atYBeginning
                gradient: Gradient {
                    GradientStop { position: 0; color: root.c.sidebar }
                    GradientStop { position: 1; color: "transparent" }
                }
            }
            Rectangle {
                parent: navList
                anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                height: 24
                visible: navList.interactive && !navList.atYEnd
                gradient: Gradient {
                    GradientStop { position: 0; color: "transparent" }
                    GradientStop { position: 1; color: root.c.sidebar }
                }
            }

            Item { Layout.fillHeight: true; Layout.minimumHeight: 4 }

            // --- BACnet in corso
            Rectangle {
                Layout.fillWidth: true
                visible: !root.compact && root.section === "bacnet" && (bacnet.discovering || bacnet.covActive > 0 || bacnet.simActive > 0 || bacnet.trafficOn)
                height: 54; radius: 10
                color: root.c.surface
                border.color: root.c.border
                Column {
                    anchors.fill: parent; anchors.margins: 10
                    spacing: 3
                    Text { text: bacnet.discovering ? qsTr("Who-Is in corso") : bacnet.covActive > 0 ? qsTr("Monitor COV attivo")
                                : bacnet.trafficOn ? qsTr("Traffico in cattura") : qsTr("Simulatore in rete")
                           color: root.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                    Text { text: bacnet.discovering ? bacnet.devices.count + qsTr(" dispositivi finora")
                                : bacnet.covActive > 0 ? bacnet.covActive + (bacnet.covActive === 1 ? qsTr(" oggetto") : qsTr(" oggetti"))
                                : bacnet.trafficOn ? bacnet.trafficTotal + qsTr(" pacchetti")
                                : bacnet.simSummary
                           color: root.c.textMuted; font.pixelSize: 11; elide: Text.ElideRight; width: parent.width }
                }
            }

            // --- stato lettura / scansione
            Rectangle {
                Layout.fillWidth: true
                visible: !root.compact && root.section === "modbus" && (backend.readerRunning || backend.scanning || backend.monitorRunning)
                height: 54; radius: 10
                color: root.c.surface
                border.color: root.c.border
                Column {
                    anchors.fill: parent; anchors.margins: 10
                    spacing: 3
                    Text { text: backend.scanning ? qsTr("Scansione in corso") : backend.monitorRunning ? qsTr("Monitor attivo") : qsTr("Lettura continua attiva")
                           color: root.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                    Text { text: backend.scanning ? backend.scanDone + " / " + backend.scanTotal + qsTr(" · trovati ") + backend.scanFound
                                : backend.monitorRunning ? backend.monitorRows.count + qsTr(" righe · ") + backend.monitorTransactions + qsTr(" transazioni/ciclo")
                                : qsTr("ultima risposta ") + backend.lastReadAt
                           color: root.c.textMuted; font.pixelSize: 11 }
                }
            }

            // --- comandi, informazioni, tema
            // 7.21: Personalizza resta una riga con il nome; Comandi, Informazioni, Tema e Lingua stanno
            // su una riga sola di icone (il nome e la scorciatoia nel suggerimento). Prima erano
            // cinque righe da 34 px: a 600 px di altezza l'elenco delle pagine doveva scorrere.
            FooterButton {
                what: "customize"; wide: true; iconName: "\ue429"
                label: root.editing ? qsTr("Fine personalizzazione") : qsTr("Personalizza")
            }
            GridLayout {
                objectName: "sidebarTools"
                Layout.fillWidth: true
                columns: root.compact ? 1 : 5
                columnSpacing: 2
                rowSpacing: 4
                FooterButton { what: "palette"; iconName: "\ue8b6"; label: qsTr("Comandi"); hint: "Ctrl+K" }
                FooterButton { what: "about"; iconName: "\ue88e"; label: qsTr("Informazioni"); hint: "F1" }
                FooterButton { what: "theme"; iconName: theme.dark ? "\ue518" : "\ue51c"; label: theme.dark ? qsTr("Tema chiaro") : qsTr("Tema scuro"); hint: "Ctrl+D" }
                Item { visible: !root.compact; Layout.fillWidth: true }
                // --- lingua (7.0): un interruttore IT | EN, il cursore scorre sulla lingua scelta
                Rectangle {
                    id: langRow
                    objectName: "languageSwitch"
                    Layout.fillWidth: root.compact
                    Layout.preferredWidth: root.compact ? -1 : langTrack.width + 8
                    Layout.preferredHeight: 34
                    radius: 8
                    color: langArea.containsMouse ? root.c.hover : "transparent"
                    activeFocusOnTab: true
                    Accessible.role: Accessible.Button
                    Accessible.name: qsTr("Lingua")
                    Keys.onReturnPressed: backend.i18n.toggle()
                    Keys.onEnterPressed: backend.i18n.toggle()
                    Keys.onSpacePressed: backend.i18n.toggle()
                    FocusRing {}
                    Icon { visible: root.compact; anchors.left: parent.left; anchors.leftMargin: 10; anchors.verticalCenter: parent.verticalCenter
                           name: "\ue894"; size: 18; color: root.c.textMuted }
                    Rectangle {
                        id: langTrack
                        visible: !root.compact
                        anchors.centerIn: parent
                        readonly property bool english: backend.i18n.lang === "en"
                        width: root.expandedWidth >= 248 ? 80 : 68
                        height: 28
                        radius: 14
                        color: root.c.surface2
                        border.color: root.c.border
                        GlassSelection {
                            width: parent.width / 2 - 2
                            height: parent.height - 4
                            y: 2
                            x: langTrack.english ? parent.width / 2 : 2
                            raised: true
                            Behavior on x { NumberAnimation { duration: theme.reduceMotion ? 0 : 160; easing.type: Easing.OutCubic } }
                        }
                        Row {
                            anchors.fill: parent
                            Repeater {
                                model: ["IT", "EN"]
                                delegate: Text {
                                    required property string modelData
                                    required property int index
                                    width: langTrack.width / 2
                                    height: langTrack.height
                                    text: modelData
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                    color: (index === 1) === langTrack.english ? root.c.text : root.c.textMuted
                                }
                            }
                        }
                    }
                    MouseArea {
                        id: langArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: backend.i18n.toggle()
                        ToolTip.visible: containsMouse
                        ToolTip.delay: 600
                        ToolTip.text: qsTr("Lingua") + ": Italiano · English"
                    }
                }
            }
            Text { visible: !root.compact; text: theme.edition.signature; color: root.c.textFaint; font.pixelSize: 10; Layout.leftMargin: 10; Layout.topMargin: 4 }
        }
    }

    // 7.17.1: la puntina, fissa (come in origine) o a comparsa. Nell'angolo in alto a destra, fuori
    // dalla riga del logo: li' toglieva spazio e la versione si tagliava.
    Rectangle {
        id: pin
        objectName: "sidebarPin"
        visible: !root.compact && !root.editing
        z: 2
        anchors.top: parent.top; anchors.topMargin: 8
        anchors.right: parent.right; anchors.rightMargin: 8
        width: 24; height: 24; radius: 6
        color: pinArea.containsMouse ? root.c.hover : "transparent"
        Icon {
            anchors.centerIn: parent
            name: "\uf10d"
            size: 15
            rotation: root.autoHide ? 45 : 0
            color: pinArea.containsMouse ? root.c.text : root.c.textFaint
        }
        MouseArea {
            id: pinArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.toggleAutoHide()
            ToolTip.visible: containsMouse
            ToolTip.delay: 400
            ToolTip.text: root.autoHide ? qsTr("Fissa la barra aperta")
                                        : qsTr("Barra a comparsa: resta solo con le icone e si apre passandoci sopra")
        }
    }
}
