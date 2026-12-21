import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// 7.33: barra in alto della sezione Rete, alta come quelle di Modbus e BACnet: prima la sezione
// non ne aveva e il titolo delle pagine saliva di 72 px passando da BACnet a Rete. Le schede di
// rete del PC e lo stato di scansione e cattura; i comandi restano nelle pagine.
Rectangle {
    id: root
    readonly property var c: theme.c
    readonly property var net: backend.network
    readonly property var cap: backend.network.capture
    readonly property alias statusText: statusPill.text
    readonly property alias statusTone: statusPill.tone
    readonly property alias statusPulse: statusPill.pulse
    readonly property string summaryText: {
        var list = root.net.interfaces || []
        if (!list.length) return qsTr("nessuna scheda con un indirizzo IPv4")
        var names = list.slice(0, 2).map(function(item) { return item.label })
        return names.join("  ·  ") + (list.length > 2 ? "  ·  " + qsTr("altre %1").arg(list.length - 2) : "")
    }
    color: "transparent"
    implicitHeight: 72

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 20; anchors.rightMargin: 20
        anchors.topMargin: 10; anchors.bottomMargin: 10
        spacing: 12

        SummaryCapsule {
            objectName: "networkSummary"
            Layout.fillWidth: true
            Layout.minimumWidth: 120
            Layout.maximumWidth: implicitWidth
            Layout.alignment: Qt.AlignVCenter
            label: root.net.interfaces.length === 1 ? qsTr("Rete IP · scheda del PC") : qsTr("Rete IP · schede del PC")
            text: root.summaryText
        }
        Item { Layout.fillWidth: true }
        AppButton {
            objectName: "networkRefresh"
            Layout.alignment: Qt.AlignVCenter
            compact: true
            variant: "ghost"
            iconName: "\ue5d5"      // refresh
            accessibleName: qsTr("Aggiorna le schede di rete")
            ToolTip.visible: hovered
            ToolTip.text: qsTr("Aggiorna le schede di rete")
            enabled: !root.net.busy && !root.cap.running
            onClicked: { root.net.refreshInterfaces(); root.cap.refreshInterfaces() }
        }
        Rectangle { width: 1; height: 28; color: root.c.border; Layout.alignment: Qt.AlignVCenter }
        Pill {
            id: statusPill
            objectName: "networkStatus"
            Layout.alignment: Qt.AlignVCenter
            Layout.preferredWidth: width
            text: root.cap.running && root.net.busy ? qsTr("Scansione e cattura")
                : root.cap.running ? qsTr("Cattura accesa · %1 pacchetti").arg(root.cap.total)
                : root.net.busy ? qsTr("Scansione %1/%2").arg(root.net.done).arg(root.net.total)
                : root.cap.loading ? qsTr("Apertura del file…")
                : qsTr("Ferma", "stato")
            tone: root.cap.running || root.net.busy || root.cap.loading ? "success" : "neutral"
            pulse: root.cap.running || root.net.busy
        }
    }
}
