import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.22: una pagina staccata dalla finestra principale, per tenerne due a schermo insieme (per
// esempio il Traffico accanto a Esplora BACnet, su un secondo monitor). La pagina non si
// duplica: Main.qml sposta qui la stessa pagina (con i suoi campi, la tabella, lo scorrimento)
// e chiudendo la finestra la riporta al suo posto. I dati sono dei view-model, comuni a tutte
// le finestre. Una finestra propria (niente transientParent): ha il suo posto nella barra delle
// applicazioni di Windows e non si riduce a icona con la principale.
ApplicationWindow {
    id: dw
    objectName: "detachedWindow"
    property var main: null                  // la finestra principale (Main.qml)
    property int pageIndex: -1
    property string pageKey: ""
    // dalla voce della barra: seguono la lingua
    readonly property string pageTitle: main ? main.titleOf(pageIndex) : ""
    readonly property string pageIcon: main ? main.pageEntry(pageIndex).icon || "" : ""
    property string section: ""              // modbus | bacnet | network | "" (Panoramica)
    readonly property alias slot: pageSlot   // qui Main.qml mette la pagina
    readonly property alias toast: toast
    transientParent: null
    title: qsTr("%1 - %2").arg(pageTitle).arg(theme.edition.name)
    color: theme.c.bg
    font.family: theme.sans
    font.pixelSize: 13
    LinuxPalette { target: dw }
    // la pagina e' larga quanto nella finestra principale a 1180 px con Personalizza aperto
    // (barra laterale di 300 px): la misura piu' stretta per cui sono gia' impaginate tutte
    readonly property int baseMinimumWidth: 880
    readonly property int baseMinimumHeight: 480
    readonly property real zoom: main ? main.zoom : 1
    minimumWidth: Math.round(baseMinimumWidth * zoom)
    minimumHeight: Math.round(baseMinimumHeight * zoom)

    signal geometryMoved()
    onXChanged: geometryMoved()
    onYChanged: geometryMoved()
    onWidthChanged: geometryMoved()
    onHeightChanged: geometryMoved()
    // chiusa con la X (o Ctrl+W): la pagina torna nella finestra principale; se e' l'app che si
    // chiude, la pagina resta staccata per la prossima apertura (Main.qml decide)
    onClosing: if (main) main.detachedClosing(dw)

    function bringToFront() {
        if (visibility === Window.Minimized) showNormal()
        show()
        raise()
        requestActivate()
    }

    // lo zoom come nella finestra principale: contenuto e popup disegnati in scala
    readonly property Item popupLayer: Overlay.overlay
    function zoomOverlay() {
        var o = popupLayer
        if (!o || !o.parent) return
        o.transformOrigin = Item.TopLeft
        o.scale = zoom
        var w = o.parent.width / zoom, h = o.parent.height / zoom
        if (o.width !== w) o.width = w
        if (o.height !== h) o.height = h
    }
    onZoomChanged: zoomOverlay()
    Component.onCompleted: zoomOverlay()
    Connections {
        target: dw.popupLayer
        function onWidthChanged() { dw.zoomOverlay() }
        function onHeightChanged() { dw.zoomOverlay() }
    }

    // le scorciatoie di tutta l'app; quelle di una pagina valgono se la pagina e' qui
    Shortcut { sequences: [StandardKey.ZoomIn, "Ctrl+="]; onActivated: dw.main.zoomIn() }
    Shortcut { sequences: [StandardKey.ZoomOut]; onActivated: dw.main.zoomOut() }
    Shortcut { sequence: "Ctrl+D"; onActivated: theme.toggle() }
    Shortcut { sequence: "Ctrl+W"; onActivated: dw.main.attach(dw.pageIndex) }
    Shortcut { sequences: ["Ctrl+K", "Ctrl+P"]; onActivated: dw.main.openPaletteHere() }
    Shortcut { sequence: "F1"; onActivated: { dw.main.showMain(); dw.main.openAbout() } }
    Shortcut { sequence: "Ctrl+0"; onActivated: { dw.main.showMain(); dw.main.go(0) } }
    Shortcut { sequence: "Ctrl+1"; onActivated: { dw.main.showMain(); dw.main.switchSection("modbus") } }
    Shortcut { sequence: "Ctrl+2"; onActivated: { dw.main.showMain(); dw.main.switchSection("bacnet") } }
    Shortcut { sequence: "Ctrl+3"; onActivated: { dw.main.showMain(); dw.main.switchSection("network") } }
    Shortcut { sequence: "F5"; enabled: dw.pageIndex === 2; onActivated: backend.readOnce() }
    Shortcut { sequence: StandardKey.MoveToPreviousPage; enabled: dw.pageIndex === 2; onActivated: backend.stepReaderBlock(-1) }
    Shortcut { sequence: StandardKey.MoveToNextPage; enabled: dw.pageIndex === 2; onActivated: backend.stepReaderBlock(1) }
    Shortcut {
        sequence: "Ctrl+F"
        enabled: !!dw.main && dw.pageIndex === dw.main.pageBacnetExplore
        onActivated: dw.main.focusExplorerSearch()
    }
    Shortcut { sequence: "Escape"; enabled: !!dw.main && dw.main.lay.editing; onActivated: dw.main.lay.setEditing(false) }

    ColumnLayout {
        id: zoomRoot
        objectName: "detachedZoomRoot"
        width: parent.width / dw.zoom
        height: parent.height / dw.zoom
        scale: dw.zoom
        transformOrigin: Item.TopLeft
        spacing: 0

        // in alto la pagina, lo stato della sua sezione (la barra di collegamento resta nella
        // finestra principale) e il comando per riportarla indietro
        Rectangle {
            objectName: "detachedHeader"
            Layout.fillWidth: true
            implicitHeight: 48
            color: theme.c.sidebar
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: theme.c.border }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 24; anchors.rightMargin: 12
                spacing: 10
                Icon { visible: dw.pageIcon.length > 0; name: dw.pageIcon; size: 19; color: theme.c.textMuted }
                Text {
                    objectName: "detachedTitle"
                    // la sezione davanti: la pillola accanto e' il suo stato
                    text: dw.section.length && dw.main ? dw.main.sectionLabel(dw.section) + "  ·  " + dw.pageTitle : dw.pageTitle
                    color: theme.c.text
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                    Layout.maximumWidth: Math.ceil(implicitWidth) + 1
                    Layout.fillWidth: true
                }
                Pill {
                    objectName: "detachedStatus"
                    readonly property var st: dw.main ? dw.main.sectionStatus(dw.section) : null
                    visible: !!st
                    text: st ? st.text : ""
                    tone: st ? st.tone : "neutral"
                    pulse: !!st && st.pulse
                    maxWidth: 260
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    objectName: "detachedReturn"
                    variant: "ghost"
                    compact: true
                    iconName: ""
                    text: qsTr("Riporta nella finestra principale")
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                    ToolTip.text: qsTr("La pagina torna al suo posto (Ctrl+W)")
                    onClicked: dw.main.attach(dw.pageIndex)
                }
            }
        }
        ErrorStrip {
            objectName: "detachedErrorBar"
            message: dw.main ? dw.main.sectionError(dw.section) : ""
            visible: message.length > 0
        }
        Rectangle {
            objectName: "detachedCustomizeBar"
            Layout.fillWidth: true
            Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.topMargin: 14
            visible: !!dw.main && dw.main.lay.editing
            implicitHeight: 40
            radius: 12
            color: theme.c.accentSoft
            border.color: theme.c.accent
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 10
                spacing: 10
                Icon { name: ""; size: 20; color: theme.c.accent }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Personalizza: le schede di questa pagina si spostano, comprimono e nascondono anche qui.")
                    color: theme.c.text; font.pixelSize: 12; elide: Text.ElideRight
                }
                AppButton {
                    compact: true; variant: "primary"; iconName: ""
                    text: qsTr("Fatto")
                    onClicked: dw.main.lay.setEditing(false)
                }
            }
        }
        Item {
            id: pageSlot
            objectName: "detachedPageSlot"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: 24
            Layout.bottomMargin: 16
        }
    }

    Toast {
        id: toast
        objectName: "detachedToast"
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 28 * dw.zoom
        z: 100
        scale: dw.zoom
        transformOrigin: Item.Bottom
    }
}
