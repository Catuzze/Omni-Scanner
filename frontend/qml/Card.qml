import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "arrange.js" as Arrange

// Superficie con titolo opzionale. I figli vanno nel corpo (ColumnLayout).
// 7.13 (Personalizza): con cardKey ("pagina/nome") la scheda si nasconde, si comprime e si sposta
// fra le schede sorelle dello stesso contenitore, come decide l'utente (backend.layout). La
// visibilita' decisa dalla pagina va in `shown`, non in `visible`.
// 7.13.1: il bordo in basso si trascina per allungare la scheda (doppio clic: com'era); la pagina
// (ScrollPage) si allunga di altrettanto e scorre. L'altezza minima decisa dalla pagina va in
// `minHeight`, non in Layout.minimumHeight.
Rectangle {
    id: root
    property string title: ""
    property string subtitle: ""
    property int padding: 18
    default property alias content: body.data
    property alias actions: actionRow.data
    property alias body: body
    readonly property var c: theme.c

    property string cardKey: ""
    property string cardLabel: ""        // il nome nella riga di personalizzazione, se manca il titolo
    property bool shown: true
    readonly property var lay: backend.layout
    readonly property bool custom: cardKey.length > 0
    readonly property bool editing: custom && !!lay && lay.editing
    readonly property bool userHidden: custom && !!lay && (lay.revision, lay.cardHidden(cardKey))
    // 7.18.2 (P8): una scheda puo' partire compressa (`defaultCollapsed`, finche' il tecnico non
    // sceglie lui) e comprimersi anche fuori da Personalizza (`collapsible`), con un riepilogo
    // accanto al nome (`collapsedSummary`)
    property bool defaultCollapsed: false
    property bool collapsible: false
    property string collapsedSummary: ""
    readonly property int collapsedState: custom && !!lay && lay.cardCollapsedState ? (lay.revision, lay.cardCollapsedState(cardKey)) : -1
    readonly property bool collapsed: custom && !!lay && (collapsedState === -1 ? defaultCollapsed : collapsedState === 1)
    readonly property string label: title.length ? title : cardLabel
    property int originalIndex: -1       // il posto d'origine fra i figli (per Ripristina)
    property int siblings: 0             // schede che si possono scambiare con questa
    property int place: -1
    property bool sideBySide: false
    property real minHeight: 0
    readonly property int userHeight: custom && !!lay ? (lay.revision, lay.heightRevision, lay.cardHeight(cardKey)) : 0
    readonly property int userBase: custom && !!lay ? (lay.revision, lay.heightRevision, lay.cardBase(cardKey)) : 0
    // quanto la scheda allungata chiede in piu' alla pagina
    readonly property real growth: visible && !collapsed && userHeight > userBase ? userHeight - userBase : 0
    property Item growthHost: null
    // 7.13.2: il corpo riempie l'altezza solo se dentro c'e' qualcosa che la riempie (tabelle,
    // grafici); altrimenti resta alto quanto il contenuto e lo spazio in piu' (scheda allungata,
    // o piu' alta di quanto serve) resta sotto. Prima il contenuto finiva centrato o sparso.
    readonly property bool bodyFills: {
        var kids = body.children
        for (var i = 0; i < kids.length; i++)
            if (kids[i].visible && kids[i].Layout.fillHeight) return true
        return false
    }

    visible: shown && (!userHidden || editing)
    opacity: userHidden ? 0.5 : 1
    // compressa: solo la riga del nome, anche in una colonna che riempie l'altezza
    Layout.maximumHeight: collapsed ? strip.implicitHeight + padding * 2 : Number.POSITIVE_INFINITY
    Layout.minimumHeight: collapsed ? 0 : Math.max(minHeight, userHeight)

    color: c.surface
    radius: 16
    border.color: editing ? c.accent : c.cardBorder
    border.width: editing ? 1.5 : 1
    implicitHeight: col.implicitHeight + padding * 2

    function refreshPlace() {
        var cards = Arrange.siblings(root)
        siblings = Arrange.movable(root) ? cards.length : 0
        place = cards.indexOf(root)
        sideBySide = Arrange.horizontal(cards)
    }
    function move(delta) {
        Arrange.move(root, delta, lay)
        Qt.callLater(refreshPlace)
    }
    // l'altezza che chiede alla pagina: a ScrollPage (setGrowth), con il gruppo della riga
    // se e' affiancata ad altre (nella riga conta la piu' alta)
    function reportGrowth() {
        if (!custom || !lay) return
        if (!growthHost) growthHost = Arrange.growthHost(root)
        if (growthHost) growthHost.setGrowth(cardKey, growth, growth > 0 ? lay.cardRow(cardKey) : "")
    }
    onGrowthChanged: reportGrowth()
    // trascinando il bordo: h in pixel; sotto l'altezza di prima la scheda torna com'era
    function stretchTo(h, save) {
        var b = Math.round(grip.base)
        h = Math.round(h)
        if (h <= b + 4) h = 0
        if (save) lay.setCardHeight(cardKey, h, h ? b : 0, h ? grip.row : "")
        else lay.previewCardHeight(cardKey, h, h ? b : 0, h ? grip.row : "")
    }
    Timer { id: arrangeTimer; interval: 0; onTriggered: { if (!root.lay) return; Arrange.apply(root, root.lay); if (root.editing) root.refreshPlace() } }
    Component.onCompleted: {
        if (!custom || !parent || !lay) return
        originalIndex = Arrange.childIndex(root)
        arrangeTimer.start()
        if (growth > 0) reportGrowth()
    }
    Connections {
        target: root.custom && root.lay ? root.lay : null
        function onChanged() { arrangeTimer.restart() }
        function onEditingChanged() { if (root.lay.editing) arrangeTimer.restart() }
    }

    ColumnLayout {
        id: col
        anchors.fill: parent
        anchors.margins: root.padding
        spacing: 14

        // 7.13: la riga della personalizzazione; per una scheda compressa, il suo nome
        RowLayout {
            id: strip
            objectName: "cardStrip_" + root.cardKey
            visible: root.editing || root.collapsed
            Layout.fillWidth: true
            spacing: 4
            Text {
                text: root.label
                color: root.editing ? root.c.text : root.c.textMuted
                font.pixelSize: 13
                font.weight: Font.DemiBold
                elide: Text.ElideRight
                Layout.fillWidth: !summaryText.visible
                Layout.maximumWidth: summaryText.visible ? Math.ceil(implicitWidth) + 1 : Number.POSITIVE_INFINITY
            }
            Text {
                id: summaryText
                objectName: "cardSummary_" + root.cardKey
                visible: root.collapsed && root.collapsedSummary.length > 0
                text: "·  " + root.collapsedSummary
                color: root.c.textMuted
                font.pixelSize: 12
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            Pill { visible: root.editing && root.userHidden; text: qsTr("Nascosta"); tone: "neutral" }
            AppButton {
                objectName: "cardMoveBack_" + root.cardKey
                visible: root.editing && root.siblings > 1
                enabled: root.place > 0
                compact: true; variant: "ghost"
                iconName: root.sideBySide ? "" : ""       // arrow_back / arrow_upward
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: root.sideBySide ? qsTr("Sposta a sinistra") : qsTr("Sposta su")
                onClicked: root.move(-1)
            }
            AppButton {
                objectName: "cardMoveForward_" + root.cardKey
                visible: root.editing && root.siblings > 1
                enabled: root.place >= 0 && root.place < root.siblings - 1
                compact: true; variant: "ghost"
                iconName: root.sideBySide ? "" : ""       // arrow_forward / arrow_downward
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: root.sideBySide ? qsTr("Sposta a destra") : qsTr("Sposta giù")
                onClicked: root.move(1)
            }
            AppButton {
                objectName: "cardCollapse_" + root.cardKey
                visible: root.custom
                compact: true; variant: "ghost"
                iconName: root.collapsed ? "" : ""          // expand_more / expand_less
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: root.collapsed ? qsTr("Espandi") : qsTr("Comprimi")
                onClicked: root.collapsed && root.defaultCollapsed && root.lay.setCardOpen ? root.lay.setCardOpen(root.cardKey)
                                                                                            : root.lay.setCardCollapsed(root.cardKey, !root.collapsed)
            }
            AppButton {
                objectName: "cardHide_" + root.cardKey
                visible: root.editing
                compact: true; variant: "ghost"
                iconName: root.userHidden ? "" : ""         // visibility / visibility_off
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: root.userHidden ? qsTr("Mostra") : qsTr("Nascondi")
                onClicked: root.lay.setCardHidden(root.cardKey, !root.userHidden)
            }
        }

        RowLayout {
            visible: (root.title.length > 0 || actionRow.children.length > 0) && !root.collapsed
            Layout.fillWidth: true
            spacing: 10
            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                Text {
                    // in modifica il nome e' gia' nella riga sopra. 7.18: largo quanto la colonna,
                    // se no senza sottotitolo la colonna non si allargava e i pulsanti finivano
                    // attaccati al titolo invece che a destra
                    text: root.title; visible: text.length > 0 && !root.editing
                    textFormat: Text.PlainText      // 7.18.4: titoli e sottotitoli da dati esterni, mai HTML
                    color: root.c.text; font.pixelSize: 15; font.weight: Font.DemiBold
                    Layout.fillWidth: true; elide: Text.ElideRight
                }
                // 7.13: al massimo due righe (accanto ai pulsanti, in una finestra stretta, andava
                // su cinque); il testo intero passando sopra
                Text {
                    id: subtitleText
                    text: root.subtitle; visible: text.length > 0; color: root.c.textMuted; font.pixelSize: 12
                    textFormat: Text.PlainText
                    wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight; Layout.fillWidth: true
                    HoverHandler { id: subtitleHover }
                    ToolTip.visible: subtitleHover.hovered && subtitleText.truncated
                    ToolTip.delay: 400
                    ToolTip.text: root.subtitle
                }
            }
            // 7.25: con il sottotitolo su due righe i pulsanti restano all'altezza del titolo e della
            // prima riga (centrati sul blocco intero scendevano rispetto alle schede accanto)
            Row {
                id: actionRow; spacing: 8; Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                Layout.bottomMargin: subtitleText.visible && subtitleText.lineCount > 1
                                     ? subtitleText.height * (subtitleText.lineCount - 1) / subtitleText.lineCount : 0
            }
            AppButton {
                objectName: "cardFold_" + root.cardKey
                visible: root.collapsible && root.custom && !root.editing
                Layout.alignment: Qt.AlignRight | Qt.AlignTop
                compact: true; variant: "ghost"
                iconName: "\ue5ce"                // expand_less
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: qsTr("Comprimi")
                Accessible.name: qsTr("Comprimi") + " " + root.label
                onClicked: root.lay.setCardCollapsed(root.cardKey, true)
            }
        }
        // il corpo e, se non riempie lui, lo spazio in piu' sotto (senza spaziatura in mezzo: la
        // scheda alta quanto il contenuto resta alta come prima)
        ColumnLayout {
            visible: !root.collapsed
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0
            ColumnLayout {
                id: body
                Layout.fillWidth: true
                Layout.fillHeight: root.bodyFills
                spacing: 12
            }
            Item {
                visible: !root.bodyFills
                Layout.fillWidth: true
                Layout.fillHeight: true
            }
        }
    }

    // 7.13.1: la maniglia sul bordo in basso (la barretta si vede passando sopra e in Personalizza)
    MouseArea {
        id: grip
        objectName: "cardGrip_" + root.cardKey
        visible: root.custom && !!root.lay && !root.collapsed
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: root.radius
        anchors.rightMargin: root.radius
        anchors.bottomMargin: -5
        height: 10
        hoverEnabled: true
        preventStealing: true
        cursorShape: Qt.SizeVerCursor
        property real startY: 0
        property real startHeight: 0
        property real base: 0
        property string row: ""
        property bool moved: false           // un clic senza trascinare non cambia niente
        // 7.13.2: la pagina che scorre (ScrollPage o un altro Flickable); trascinando vicino al
        // bordo in basso (o in alto) della vista scorre da sola e la scheda continua a seguire
        property Item scroller: null
        property real startScroll: 0
        property real lastY: 0
        // in coordinate della finestra: il bordo scende con il mouse
        function sceneY(mouse) { return mapToItem(null, mouse.x, mouse.y).y }
        // 7.18.1: pixel della finestra per pixel della scheda (lo zoom dell'interfaccia),
        // misurato alla pressione
        property real unit: 1
        // l'altezza che fa stare il bordo sotto il mouse, contando quanto la pagina e' scorsa
        function heightNow() { return startHeight + (lastY - startY) / unit + (scroller ? scroller.contentY - startScroll : 0) }
        onPressed: function(mouse) {
            unit = (mapToItem(null, 0, 1).y - mapToItem(null, 0, 0).y) || 1
            startY = lastY = sceneY(mouse)
            startHeight = root.height
            moved = false
            base = root.userHeight > root.userBase ? root.userBase : root.height
            var cards = Arrange.siblings(root)
            row = cards.length > 1 && Arrange.horizontal(cards) ? Arrange.groupId(cards) : ""
            scroller = Arrange.scroller(root)
            startScroll = scroller ? scroller.contentY : 0
        }
        onPositionChanged: function(mouse) {
            if (!pressed) return
            lastY = sceneY(mouse)
            if (Math.abs(heightNow() - startHeight) >= 3) moved = true
            if (moved) root.stretchTo(heightNow(), false)
        }
        onReleased: function(mouse) {
            lastY = sceneY(mouse)
            if (moved) root.stretchTo(heightNow(), true)
        }
        Timer {
            interval: 16
            repeat: true
            running: grip.pressed && grip.moved && grip.scroller !== null
            onTriggered: {
                // nella fascia di 24 px al bordo della vista, o oltre: piu' in la' e' il mouse, piu'
                // in fretta; solo nel verso in cui si trascina (in giu' allunga, in su accorcia)
                var f = grip.scroller, zone = 24
                var y = f.mapFromItem(null, 0, grip.lastY).y          // il mouse nella vista
                var step = 0
                if (grip.lastY > grip.startY && y > f.height - zone) step = Math.min(25, Math.max(1, (y - f.height + zone) / 4))
                else if (grip.lastY < grip.startY && y < zone) step = -Math.min(25, Math.max(1, (zone - y) / 4))
                if (step === 0) return
                root.stretchTo(grip.heightNow() + step, false)      // prima la pagina si allunga...
                var top = Math.max(0, f.contentHeight - f.height)
                f.contentY = Math.max(0, Math.min(top, f.contentY + step))   // ...poi scorre
                root.stretchTo(grip.heightNow(), false)             // se non e' scorsa tutta
            }
        }
        onDoubleClicked: root.lay.setCardHeight(root.cardKey, 0, 0, "")
        ToolTip.visible: containsMouse && !pressed
        ToolTip.delay: 700
        ToolTip.text: root.userHeight > root.userBase
            ? qsTr("Trascina per cambiare l'altezza · doppio clic: altezza di partenza")
            : qsTr("Trascina in basso per allungare la scheda")
        Rectangle {
            anchors.centerIn: parent
            width: 44; height: 4; radius: 2
            color: grip.pressed ? root.c.accent : root.c.textMuted
            opacity: grip.pressed || grip.containsMouse ? 0.9 : root.editing ? 0.45 : 0
            Behavior on opacity { NumberAnimation { duration: 120 } }
        }
    }
}
