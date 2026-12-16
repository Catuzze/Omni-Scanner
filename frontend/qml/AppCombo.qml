import QtQuick
import QtQuick.Controls.Basic

Column {
    id: root
    property string label: ""
    property alias model: combo.model
    property alias currentIndex: combo.currentIndex
    property alias currentText: combo.currentText
    property alias editable: combo.editable
    property alias editText: combo.editText
    property alias combo: combo
    property int fieldWidth: 140
    property bool mono: false
    property string value: ""
    property var details: []        // testo secondario per voce, allineato a model
    property var labels: []         // 7.0: i testi da mostrare (lingua scelta); model resta il valore
    property int popupWidth: 0      // 0 = larga quanto il campo
    onValueChanged: if (value.length) select(value)
    Component.onCompleted: if (value.length) select(value)
    readonly property var c: theme.c
    signal activated(string value)
    signal accepted()
    TextMetrics { id: labelMeasure; font: combo.font }
    TextMetrics { id: detailMeasure; font.family: theme.sans; font.pixelSize: 11 }
    function optionLabel(i) {
        return root.labels[i] !== undefined ? root.labels[i] : qsTr(combo.textAt(i))
    }
    function measureOptions() {
        var widest = 0
        for (var i = 0; i < combo.count; i++) {
            labelMeasure.text = optionLabel(i)
            detailMeasure.text = root.details[i] || ""
            widest = Math.max(widest, labelMeasure.advanceWidth + detailMeasure.advanceWidth)
        }
        return Math.ceil(widest) + 52
    }
    signal aboutToOpen()            // per aggiornare model subito prima di mostrarlo
    spacing: 4
    opacity: enabled ? 1 : 0.45

    function openPopup() { combo.popup.open() }
    function select(value) {
        var i = combo.find(value)
        if (i >= 0) combo.currentIndex = i
        // 7.11: modificabile, il testo scritto restava anche con una voce dell'elenco dello
        // stesso indice (Simulatore: si passava a un'altra voce e restava l'IP di prima)
        if (combo.editable) combo.editText = value
    }

    Text {
        visible: root.label.length > 0
        text: root.label
        color: root.c.textMuted
        font.pixelSize: 11
        font.weight: Font.Medium
    }
    ComboBox {
        id: combo
        width: root.fieldWidth
        implicitHeight: 32
        // 7.25: i margini li tiene solo il testo (10 a sinistra, 28 per la freccia). Lo stile Basic
        // toglieva in piu' padding e larghezza della freccia: in un campo stretto il testo aveva
        // meno di 30 px e scorreva sulla fine (barra RTU a 1180 px: ":OM3" e "600" invece di
        // "COM3" e "9600")
        // 7.25.1: i 28 px della freccia restano fuori dal testo (rightPadding del ComboBox, non del
        // TextField). Con il TextField fino al bordo il clic sulla freccia di un campo modificabile
        // (porta seriale, IP della scheda BACnet, baud) andava al testo e la tendina non si apriva
        padding: 0; leftPadding: 0; rightPadding: 28
        font.pixelSize: 13
        font.family: root.mono ? theme.mono : theme.sans
        hoverEnabled: true
        onActivated: root.activated(currentText)
        onAccepted: root.activated(editText)

        contentItem: TextField {
            ToolTip.visible: combo.hovered && contentWidth > width - leftPadding - rightPadding && !combo.popup.visible
            ToolTip.delay: 400
            ToolTip.text: text
            enabled: combo.editable
            readOnly: !combo.editable
            text: combo.editable ? combo.editText
                  : root.labels[combo.currentIndex] !== undefined ? root.labels[combo.currentIndex] : qsTr(combo.displayText)
            font: combo.font
            color: root.c.text
            leftPadding: 10; rightPadding: 0
            verticalAlignment: Text.AlignVCenter
            selectByMouse: combo.editable
            background: Item {}
            onTextEdited: combo.editText = text
            onAccepted: root.accepted()
            // Senza questo, un testo più largo del campo resta scorrito sulla
            // fine e la prima lettera sparisce (era il caso di "Holding Registers").
            // 7.25: anche modificabile, se il testo cambia da fuori (non mentre si scrive)
            onTextChanged: if (!combo.editable || !activeFocus) cursorPosition = 0
            MouseArea {
                anchors.fill: parent
                enabled: !combo.editable
                onClicked: combo.popup.visible ? combo.popup.close() : combo.popup.open()
            }
        }
        indicator: Icon {
            name: "\ue5cf"; size: 18; color: root.c.textMuted
            x: combo.width - width - 8
            anchors.verticalCenter: parent.verticalCenter
        }
        background: Rectangle {
            radius: 6
            color: root.c.input
            border.width: combo.activeFocus || combo.popup.visible ? 2 : 1
            border.color: combo.activeFocus || combo.popup.visible ? root.c.accent
                        // 7.18.4: il bordo e' l'unico segno del campo: almeno 3:1 sul fondo (inputBorder)
                        : combo.hovered ? root.c.textMuted : root.c.inputBorder
        }
        delegate: ItemDelegate {
            width: combo.popup.availableWidth
            height: Math.max(30, contentItem.implicitHeight + 10)
            padding: 6
            rightPadding: 12
            highlighted: combo.highlightedIndex === index
            contentItem: Item {
                implicitHeight: Math.max(mainText.implicitHeight, detailText.implicitHeight)
                Text {
                    id: mainText
                    width: detailText.text ? Math.min(implicitWidth, Math.max(parent.width / 2, parent.width - detailText.implicitWidth - 10)) : parent.width
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.optionLabel(index)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    font: combo.font
                    color: modelData === (combo.editable ? combo.editText : combo.currentText) ? root.c.accent : root.c.text
                }
                Text {
                    id: detailText
                    width: Math.max(0, parent.width - mainText.width - 10)
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.details[index] || ""
                    textFormat: Text.PlainText
                    color: root.c.textMuted
                    font.pixelSize: 11
                    font.family: theme.sans
                    wrapMode: Text.Wrap
                }
            }
            background: Rectangle {
                radius: 5
                color: parent.highlighted ? root.c.hover : "transparent"
            }
        }
        popup: OriginPopup {
            id: choices
            objectName: "comboPopup"
            property real measuredWidth: 0
            property real roomAbove: 0
            property real roomBelow: 320
            property real leftEdge: 0
            readonly property bool above: roomBelow < implicitHeight && roomAbove > roomBelow
            y: above ? -height - 4 : combo.height + 4
            x: Math.max(6 - leftEdge, Math.min(0, (Overlay.overlay ? Overlay.overlay.width : width) - 6 - leftEdge - width))
            width: Math.min(Overlay.overlay ? Overlay.overlay.width - 12 : 1200,
                            Math.max(combo.width, root.popupWidth, combo.count ? measuredWidth : 210))
            implicitHeight: Math.min(contentItem.implicitHeight + 8, 320)
            height: Math.min(implicitHeight, Math.max(40, above ? roomAbove : roomBelow))
            padding: 4
            onAboutToShow: {
                root.aboutToOpen()
                measuredWidth = root.measureOptions()
                const overlay = Overlay.overlay
                if (!overlay) return
                const pos = combo.mapToItem(overlay, 0, 0)
                leftEdge = pos.x
                roomAbove = pos.y - 10
                roomBelow = overlay.height - pos.y - combo.height - 10
            }
            contentItem: ListView {
                clip: true
                implicitHeight: combo.count ? contentHeight : 30
                Text {
                    anchors.centerIn: parent
                    visible: !combo.count
                    text: qsTr("Nessuna voce disponibile")
                    font.pixelSize: 12
                    color: root.c.textMuted
                }
                model: combo.popup.visible ? combo.delegateModel : null
                currentIndex: combo.highlightedIndex
                ScrollIndicator.vertical: ScrollIndicator {}
            }
            background: Rectangle {
                radius: 8
                color: root.c.surface
                border.color: root.c.border
            }
        }
    }
}
