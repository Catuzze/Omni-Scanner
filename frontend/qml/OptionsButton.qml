import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// Pulsante con un pannello a comparsa sotto (7.18-beta1, grafica): le impostazioni che si cambiano
// di rado restano fuori dalla vista finche' non servono, come "Opzioni Who-Is" in Esplora BACnet.
// I figli vanno nel pannello (ColumnLayout). `changed`: qualcosa e' diverso dal solito, e il
// pallino sul pulsante lo dice senza aprirlo. Si chiude con Esc, con un clic fuori o con il
// pulsante stesso.
AppButton {
    id: root
    default property alias content: body.data
    property string panelTitle: ""
    property int panelWidth: 440
    property bool changed: false
    property bool alignRight: true          // false: il pannello si apre verso destra (pulsanti a sinistra)
    readonly property bool opened: popup.visible
    // aperto dal clic sul pulsante (non da open()): per esempio un modulo che deve partire vuoto,
    // mentre open() da fuori lo apre su una riga gia' caricata
    signal opening()
    function open() { popup.open() }
    function close() { popup.close() }

    variant: "ghost"
    iconName: ""
    text: qsTr("Opzioni")
    onClicked: {
        if (popup.visible) { popup.close(); return }
        root.opening()
        popup.open()
    }

    Rectangle {
        objectName: "optionsChanged"
        visible: root.changed
        width: 8; height: 8; radius: 4
        color: root.c.accent
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.rightMargin: 3
        anchors.topMargin: 3
    }

    OriginPopup {
        id: popup
        objectName: "optionsPanel"
        parent: root
        // allineato a un bordo del pulsante, dentro la finestra
        x: root.alignRight ? root.width - width : 0
        y: root.height + 6
        margins: 12
        width: Math.min(root.panelWidth, Overlay.overlay ? Overlay.overlay.width - 24 : root.panelWidth)
        padding: 18
        focus: true
        // il clic sul pulsante lo chiude da se' (onClicked): con CloseOnPressOutside si
        // richiuderebbe e riaprirebbe subito
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        background: Rectangle { radius: 12; color: root.c.surface; border.color: root.c.border }

        contentItem: Flickable {
            id: viewport
            implicitHeight: Math.min(body.implicitHeight, popup.Overlay.overlay ? popup.Overlay.overlay.height - 60 : body.implicitHeight)
            contentHeight: body.implicitHeight
            interactive: contentHeight > height
            boundsBehavior: Flickable.StopAtBounds
            clip: interactive
            ScrollBar.vertical: AppScrollBar {}
            ColumnLayout {
                id: body
                width: viewport.width
                spacing: 12
                Text {
                    visible: root.panelTitle.length > 0
                    text: root.panelTitle
                    color: root.c.text
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }
            }
        }
    }
}
