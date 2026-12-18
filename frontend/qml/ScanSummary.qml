import QtQuick

// Stato iniziale della tabella host. Nessuna attività di rete.
Item {
    id: summary
    objectName: "scanSummary"
    required property string subnet
    required property int portCount
    required property string timeoutText
    readonly property var c: theme.c
    readonly property real seconds: Number(timeoutText.replace(",", "."))
    readonly property bool validTimeout: seconds >= 0.1 && seconds <= 3

    Column {
        anchors.centerIn: parent
        width: parent.width - 24
        spacing: summary.height > 200 ? 14 : 6
        Item {
            visible: summary.height >= 245
            width: 220; height: 98
            anchors.horizontalCenter: parent.horizontalCenter
            Rectangle {
                x: 19; y: 53
                width: 182; height: 35; radius: 9
                color: "transparent"; border.color: summary.c.borderStrong
                Rectangle { y: 18; width: parent.width; height: 18; color: summary.c.surface }
            }
            Rectangle { x: 109; y: 43; width: 1; height: 30; color: summary.c.borderStrong }
            Rectangle {
                width: 48; height: 44; radius: 14; x: 86
                color: summary.c.accentSoft
                Icon { anchors.centerIn: parent; name: "\ue8b6"; size: 24; color: summary.c.accent }
            }
            Repeater {
                model: ["\ue30a", "\ue875", "\ue2db"]
                Rectangle {
                    x: index * 90 + 2; y: 67; width: 36; height: 31; radius: 9
                    color: summary.c.surface2; border.color: summary.c.border
                    Icon { anchors.centerIn: parent; name: modelData; size: 18; color: summary.c.textMuted }
                }
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: qsTr("Scansione da avviare")
            color: summary.c.text; font.pixelSize: 19; font.weight: Font.DemiBold
        }
        Row {
            visible: summary.height >= 115 && implicitWidth < parent.width
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 8
            Repeater {
                model: [summary.subnet.trim() || qsTr("Indirizzo mancante"),
                        !summary.portCount ? qsTr("Porte non valide") : summary.portCount === 1 ? qsTr("1 porta TCP")
                                            : qsTr("%1 porte TCP").arg(summary.portCount),
                        summary.validTimeout ? qsTr("Timeout %1 s").arg(backend.i18n.lang === "it"
                                             ? String(summary.seconds).replace(".", ",") : String(summary.seconds))
                                             : qsTr("Timeout non valido")]
                Rectangle {
                    width: label.implicitWidth + 22; height: 29; radius: 14
                    color: summary.c.surface2
                    Text {
                        id: label
                        anchors.centerIn: parent
                        text: modelData; textFormat: Text.PlainText
                        color: summary.c.textMuted; font.pixelSize: 12; font.family: theme.mono
                    }
                }
            }
        }
        Text {
            visible: summary.height >= 78
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: qsTr("Verifica le impostazioni e premi Scansiona in alto a destra.")
            wrapMode: Text.Wrap
            color: summary.c.textMuted; font.pixelSize: 13
        }
    }
}
