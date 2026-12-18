import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

OriginPopup {
    id: about
    // 7.18.2 (BS-11): con il fuoco il dialogo riceve Esc (prima Informazioni restava aperta)
    focus: true
    readonly property var c: theme.c
    anchors.centerIn: Overlay.overlay
    modal: true
    width: 620          // 7.29: Manuale, Termini, Cartella log e Ko-fi su una riga (IT e EN)
    padding: 26
    background: GlassPanel { radius: 16; border.color: about.c.border }
    Overlay.modal: Rectangle { color: "#99000000" }
    // 7.17: le finestre stanno in Main.qml, che le apre anche dalla palette dei comandi
    signal openLegal()
    signal openReport()

    // misure dell'Overlay, non della finestra: con lo zoom (7.18.1) e' in scala
    height: Math.min(implicitHeight, (Overlay.overlay ? Overlay.overlay.height : 700) - 40)

    // 7.17.1 (richiesta dell'utente): la X nell'angolo in alto a destra della finestra. Prima stava
    // in fondo alla riga del titolo, che non arrivava al bordo (43 px dentro, a meta' del logo).
    // Sta sul riquadro, sopra il contenuto (z), cosi' resta ferma anche quando Informazioni scorre.
    AppButton {
        objectName: "aboutClose"
        parent: about.contentItem ? about.contentItem.parent : null
        z: 2
        x: parent ? parent.width - width - 12 : 0
        y: 12
        variant: "ghost"; compact: true; iconName: ""
        ToolTip.visible: hovered; ToolTip.delay: 400
        ToolTip.text: qsTr("Chiudi")
        onClicked: about.close()
    }

    // 7.15: con la riga della licenza, alla finestra minima (600 px) i pulsanti in fondo uscivano:
    // il contenuto scorre, con la barra sempre visibile quando non ci sta
    contentItem: ColumnLayout {
        spacing: 10
        Flickable {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 0
            id: aboutFlick
            objectName: "aboutScroll"
            readonly property bool scrolls: contentHeight > height + 1
            implicitHeight: aboutCol.implicitHeight
            contentHeight: aboutCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            // la barra parte sotto la X dell'angolo (7.17.1)
            ScrollBar.vertical: AppScrollBar { visible: aboutFlick.scrolls; alwaysShown: true; topPadding: 22 }

            ColumnLayout {
                id: aboutCol
                width: aboutFlick.width - (aboutFlick.scrolls ? 12 : 0)
                spacing: 16

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14
                    Image {
                        source: theme.edition.logo
                        sourceSize: Qt.size(112, 112)
                        Layout.preferredWidth: 56; Layout.preferredHeight: 56
                        smooth: true; mipmap: true
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { text: theme.edition.name; color: about.c.text; font.pixelSize: 20; font.weight: Font.DemiBold }
                        Text { text: qsTr("Versione ") + backend.version + qsTr("  ·  Modbus TCP/RTU e BACnet/IP"); color: about.c.textMuted; font.pixelSize: 12 }
                    }
                }

                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: about.c.textMuted
                    font.pixelSize: 12
                    text: qsTr("Client, simulatore e analizzatore Modbus TCP/RTU: scansione, lettura e scrittura ")
                        + qsTr("registri, monitor, server simulato, cattura del traffico. BACnet/IP: ")
                        + qsTr("dispositivi, oggetti, scrittura con priorità, COV, EDE, simulatore.")
                }

                // 7.25.1: il copyright dell'autore, anche nell'edizione distribuita da un altro
                Text {
                    objectName: "aboutCopyright"
                    text: "© 2026 " + theme.edition.author + " · GNU GPL v3 (GPL-3.0-only)"
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    color: about.c.textMuted
                    font.pixelSize: 12
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: about.c.border }

                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 18
                    rowSpacing: 7
                    Repeater {
                        model: [
                            // 7.15.1: l'autore; "per <editore>" quando a distribuire l'edizione e' un altro
                            { k: qsTr("Sviluppato da"), v: theme.edition.author === theme.edition.publisher
                                  ? theme.edition.author : qsTr("%1 per %2").arg(theme.edition.author).arg(theme.edition.publisher) },
                            { k: qsTr("Interfaccia"), v: "PySide6 · Qt Quick" },
                            { k: qsTr("Protocolli"), v: "pymodbus · BACpypes3" },
                            { k: qsTr("Caratteri"), v: "Poppins · JetBrains Mono · Material Icons Outlined" }
                        ]
                        delegate: RowLayout {
                            Layout.fillWidth: true
                            Layout.columnSpan: 2
                            // 7.25: in alto, accanto alla prima riga di un valore su due righe (era a meta')
                            Text { text: modelData.k; color: about.c.textMuted; font.pixelSize: 12; Layout.preferredWidth: 130; Layout.alignment: Qt.AlignTop }
                            Text { text: modelData.v; color: about.c.text; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        }
                    }
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: about.c.border }


                // aggiornamenti dalle release pubblicate su GitHub (core/updates.py)
                ColumnLayout {
                    id: upd
                    Layout.fillWidth: true
                    spacing: 8
                    readonly property string st: backend.updateState
                    readonly property bool busy: st === "checking" || st === "downloading" || st === "installing"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Icon {
                            name: "\ue923"; size: 18
                            color: upd.st === "available" ? about.c.accent : upd.st === "error" ? about.c.danger : about.c.textMuted
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text { text: qsTr("Aggiornamenti"); color: about.c.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                            Text {
                                objectName: "aboutUpdateText"
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                color: upd.st === "error" ? about.c.danger : about.c.textMuted
                                font.pixelSize: 12
                                text: backend.updateMessage || qsTr("Controlla se su GitHub c'è una versione più recente")
                            }
                        }
                        AppButton {
                            objectName: "aboutUpdateButton"
                            working: upd.busy
                            variant: upd.st === "available" ? "primary" : "secondary"
                            compact: true
                            iconName: upd.st === "available" ? "\uf053" : "\ue923"
                            enabled: (backend.portable || backend.updateConfigured) && !upd.busy
                            text: backend.portable ? "GitHub" : upd.st === "checking" ? qsTr("Controllo…")
                                : upd.busy ? qsTr("Aggiornamento…")
                                : upd.st === "available" ? (backend.platform.autoUpdate ? qsTr("Aggiorna e riavvia") : qsTr("Apri la pagina delle release"))
                                : qsTr("Controlla")
                            onClicked: upd.st === "available" ? (backend.platform.autoUpdate
                                                                  ? win.guardUnsaved(function() { backend.installUpdate() }, qsTr("Aggiorna senza salvare"))
                                                                  : backend.openUpdatePage())
                                                               : backend.checkUpdates(true)
                        }
                    }
                    AppSwitch {
                        objectName: "aboutUpdateAuto"
                        visible: !backend.portable
                        Layout.leftMargin: 28        // 7.21: sotto il testo, non sotto l'icona
                        text: qsTr("Controlla gli aggiornamenti all'avvio")
                        checked: backend.updateAuto
                        enabled: backend.updateConfigured
                        onToggled: backend.updateAuto = checked
                    }
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: about.c.border }

                // 7.17: manuale, termini e licenze dei componenti, log
                Flow {
                    objectName: "aboutHelp"
                    Layout.fillWidth: true
                    spacing: 6
                    AppButton {
                        objectName: "aboutManual"
                        visible: backend.aiuto.manualAvailable
                        variant: "ghost"; compact: true; iconName: "\uea19"; text: qsTr("Manuale")
                        ToolTip.visible: hovered; ToolTip.delay: 400
                        ToolTip.text: qsTr("Apri il manuale PDF di questa versione")
                        onClicked: backend.aiuto.openManual()
                    }
                    AppButton {
                        objectName: "aboutLegal"
                        variant: "ghost"; compact: true; iconName: "\ue90e"; text: qsTr("Termini e licenze")
                        ToolTip.visible: hovered; ToolTip.delay: 400
                        ToolTip.text: qsTr("Termini d'uso e licenze dei componenti di terze parti")
                        onClicked: about.openLegal()
                    }
                    AppButton {
                        objectName: "aboutLogFolder"
                        variant: "ghost"; compact: true; iconName: "\ue2c8"; text: qsTr("Cartella log")
                        ToolTip.visible: hovered; ToolTip.delay: 400
                        ToolTip.text: qsTr("Un file al giorno con tutto il log")
                        onClicked: backend.openLogFolder()
                    }
                    AppButton {
                        objectName: "aboutKoFi"
                        variant: "ghost"; compact: true; iconName: "\ue541"
                        text: qsTr("Offrimi un caffè")
                        ToolTip.visible: hovered; ToolTip.delay: 400
                        ToolTip.text: qsTr("Sostieni lo sviluppo su Ko-fi (si apre nel browser)")
                        onClicked: backend.aiuto.openKoFi()
                    }
                }

            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "aboutReport"
                variant: "secondary"; iconName: "\ue868"; text: qsTr("Segnala un problema")
                ToolTip.visible: hovered; ToolTip.delay: 400
                ToolTip.text: qsTr("Prepara un file con la descrizione, la diagnostica e il log da mandare")
                onClicked: about.openReport()
            }
            AppButton { variant: "secondary"; text: qsTr("Chiudi"); onClicked: about.close() }   // revamp: il contorno sfumato resta ad "Aggiorna e riavvia"
        }
    }
}
