import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Mappa di decodifica multi-tipo: dice, indirizzo per indirizzo, come leggere
// quel pezzo della lettura corrente. Salvata su file diventa il profilo del
// device, da riusare la volta dopo senza rifare il lavoro.
ColumnLayout {
    id: root
    readonly property var c: theme.c
    readonly property var f: backend.decodeFields
    readonly property bool bitfield: f.type === "BITFIELD"
    readonly property bool multiWord: ["INT32", "UINT32", "FLOAT32", "INT64", "UINT64", "FLOAT64"].indexOf(f.type) >= 0
    property int current: -1
    spacing: 10

    function set(key, value) { backend.setDecodeField(key, String(value)) }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            text: qsTr("Mappa di decodifica") + (backend.decodeDirty ? " •" : "")
            font.pixelSize: 12
            font.weight: Font.Medium
            color: root.c.textMuted
        }
        Item { Layout.fillWidth: true }
        Text {
            text: backend.decodeMap.count + (backend.decodeMap.count === 1 ? qsTr(" voce") : qsTr(" voci"))
            color: root.c.textMuted
            font.pixelSize: 11
        }
    }

    Text {
        visible: backend.decodeDirty
        text: qsTr("Modifiche non salvate")
        color: root.c.warning; font.pixelSize: 11
    }
    // ------------------------------------------------ nuova voce
    Flow {
        Layout.fillWidth: true
        spacing: 8
        AppField {
            // stessa notazione della tabella dei registri (0-based, 1-based o PLC)
            label: qsTr("Indirizzo ") + backend.readerFields.addrStyle
            value: root.f.address
            fieldWidth: 112
            mono: true
            onEdited: root.set("address", text)
            onAccepted: backend.addDecodeEntry()
        }
        AppCombo {
            label: qsTr("Tipo")
            fieldWidth: 128
            mono: true
            model: backend.mapTypes
            value: root.f.type
            onActivated: function(v) { root.set("type", v) }
        }
        AppCombo {
            label: qsTr("Ordine")
            fieldWidth: 90
            mono: true
            model: backend.byteOrders
            value: root.f.order
            enabled: root.multiWord
            onActivated: function(v) { root.set("order", v) }
        }
        AppField {
            label: qsTr("Gain ×")
            value: root.f.scale
            fieldWidth: 76
            mono: true
            enabled: !root.bitfield
            onEdited: root.set("scale", text)
        }
        AppField {
            label: qsTr("Offset +")
            value: root.f.offset
            fieldWidth: 76
            mono: true
            enabled: !root.bitfield
            onEdited: root.set("offset", text)
        }
        AppField {
            label: qsTr("Unità")
            value: root.f.unit
            fieldWidth: 70
            enabled: !root.bitfield
            onEdited: root.set("unit", text)
        }
        DecimalsCombo {
            objectName: "mapDecimals"
            enabled: !root.bitfield
            value: root.f.decimals || "auto"
            onActivated: function(v) { root.set("decimals", v) }
        }
    }

    AppField {
        Layout.fillWidth: true
        label: root.bitfield ? qsTr("Etichetta | nomi dei bit") : qsTr("Etichetta")
        value: root.f.label
        fieldWidth: root.width
        placeholder: root.bitfield ? qsTr("Stato | 0=Marcia, 3=Guasto") : qsTr("Tensione L1")
        onEdited: root.set("label", text)
        onAccepted: backend.addDecodeEntry()
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        AppButton {
            compact: true
            variant: "primary"
            iconName: ""
            text: qsTr("Aggiungi")
            onClicked: backend.addDecodeEntry()
        }
        AppButton {
            compact: true
            variant: "ghost"
            iconName: ""
            enabled: root.current >= 0
            onClicked: { backend.removeDecodeEntry(root.current); root.current = -1 }
            ToolTip.visible: hovered
            ToolTip.delay: 600
            ToolTip.text: qsTr("Rimuovi la voce selezionata")
        }
        Item { Layout.fillWidth: true }
        AppButton {
            compact: true
            variant: "ghost"
            iconName: ""
            onClicked: loadDialog.open()
            ToolTip.visible: hovered
            ToolTip.delay: 600
            ToolTip.text: qsTr("Carica un profilo device")
        }
        AppButton {
            compact: true
            variant: "ghost"
            iconName: ""
            enabled: backend.decodeMap.count > 0
            onClicked: saveDialog.open()
            ToolTip.visible: hovered
            ToolTip.delay: 600
            ToolTip.text: qsTr("Salva il profilo device")
        }
        // 7.22: CSV, profilo LogicMachine ed EBO in un menu (tre pulsanti non stavano nella riga)
        AppButton {
            id: exportButton
            objectName: "mapExport"
            compact: true
            variant: "ghost"
            iconName: "\uf090"
            accessibleName: qsTr("Esporta la mappa")
            enabled: backend.decodeMap.count > 0
            onClicked: exportMenu.popup(exportButton, 0, exportButton.height)
            ToolTip.visible: hovered && !exportMenu.visible
            ToolTip.delay: 600
            ToolTip.text: qsTr("Esporta la mappa: CSV, profilo LogicMachine, dispositivo per EBO")
        }
    }

    Text {
        Layout.fillWidth: true
        visible: backend.decodeError.length > 0
        text: backend.decodeError
        color: root.c.danger
        font.pixelSize: 11
        wrapMode: Text.WordWrap
    }

    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }

    // ------------------------------------------------ voci
    ListView {
        id: entries
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 96     // almeno due voci visibili
        model: backend.decodeMap
        clip: true
        spacing: 4
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        // 7.18.4: la voce si sceglie anche da tastiera (Tab sulla lista, frecce su e giu')
        activeFocusOnTab: count > 0
        Accessible.role: Accessible.List
        Accessible.name: qsTr("Voci della mappa")
        Keys.onUpPressed: if (root.current > 0) { root.current--; positionViewAtIndex(root.current, ListView.Contain) }
        Keys.onDownPressed: if (root.current < count - 1) { root.current++; positionViewAtIndex(root.current, ListView.Contain) }

        delegate: Rectangle {
            id: entry
            required property int index
            required property var model
            width: entries.width
            height: 46
            radius: 8
            color: index === root.current ? root.c.accentSoft
                 : entryArea.containsMouse ? root.c.hover : root.c.surface2
            border.color: index === root.current ? root.c.accent : "transparent"
            // 7.18.4: con la lista scelta da tastiera la voce corrente ha il bordo del focus
            border.width: index === root.current && entries.activeFocus ? 2 : 1

            ColumnLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                spacing: 0
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        Layout.fillWidth: true
                        text: entry.model.label
                        color: root.c.text
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    Text {
                        text: entry.model.valueText
                        color: entry.model.valueText === "fuori lettura" || entry.model.valueText === "ERR"
                             ? root.c.textFaint : root.c.accent
                        font.pixelSize: 13
                        font.family: theme.mono
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        Layout.maximumWidth: entry.width * 0.62
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        text: "@" + entry.model.addressText + "  ·  " + entry.model.typeName
                        color: root.c.textFaint
                        font.pixelSize: 10
                        font.family: theme.mono
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: entry.model.scalingText
                        color: root.c.textFaint
                        font.pixelSize: 10
                        font.family: theme.mono
                    }
                }
            }
            MouseArea {
                id: entryArea
                anchors.fill: parent
                hoverEnabled: true
                onClicked: root.current = entry.index
            }
        }

        Column {
            anchors.centerIn: parent
            width: parent.width - 20
            spacing: 6
            visible: entries.count === 0
            Text {
                text: qsTr("Mappa vuota")
                color: root.c.text
                font.pixelSize: 13
                font.weight: Font.DemiBold
                anchors.horizontalCenter: parent.horizontalCenter
            }
            Text {
                width: parent.width
                text: qsTr("Una voce per ogni valore descritto nel manuale del dispositivo: indirizzo, tipo, ")
                    + qsTr("fattore e unità. Il profilo si salva in un file .json e si riusa.")
                color: root.c.textMuted
                font.pixelSize: 11
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }

    FileDialog {
        id: saveDialog
        title: qsTr("Salva il profilo device")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Profilo %1 (*.json)").arg(theme.edition.name)]
        defaultSuffix: "json"
        onAccepted: backend.saveDecodeProfile(selectedFile)
    }
    FileDialog {
        id: loadDialog
        title: qsTr("Carica un profilo device")
        nameFilters: [qsTr("Profilo %1 (*.json)").arg(theme.edition.name), qsTr("Tutti i file (*)")]
        onAccepted: backend.loadDecodeProfile(selectedFile)
    }
    FileDialog {
        id: csvDialog
        title: qsTr("Esporta la mappa in CSV")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("File CSV (*.csv)")]
        defaultSuffix: "csv"
        onAccepted: backend.exportDecodeCsv(selectedFile)
    }
    LmExportDialog { id: lmDialog; objectName: "lmDialog" }
    EboExportDialog { id: eboDialog; objectName: "eboDialog" }
    // il menu del pulsante Esporta: qui, come gli altri menu, non dentro il pulsante
    AppMenu {
        id: exportMenu
        objectName: "mapExportMenu"
        margins: 8                  // dentro la finestra anche a 1180 px (il pulsante e' sul bordo)
        Action { text: qsTr("Mappa in CSV…"); onTriggered: csvDialog.open() }
        Action { text: qsTr("Profilo Modbus LogicMachine…"); onTriggered: lmDialog.openDialog() }
        Action { text: qsTr("Dispositivo Modbus per EBO…"); onTriggered: eboDialog.openDialog() }
    }
}
