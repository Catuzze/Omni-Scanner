import QtQuick
import QtQuick.Layouts

Card {
    id: root
    padding: 16
    body.spacing: 8
    property string symbol: ""
    property string status: ""
    property string tone: "neutral"
    property string detail: ""
    property string error: ""
    property var metrics: []
    property string secondaryLabel: ""
    property string secondaryStatus: ""
    property string secondaryTone: "neutral"
    property string secondaryAction: ""
    signal secondaryClicked()
    signal openSection()
    required property color ink
    required property string heading
    radius: 16
    gradient: Gradient {
        GradientStop { position: 0; color: Qt.tint(root.c.surface, Qt.alpha(root.ink, 0.09)) }
        GradientStop { position: 0.72; color: root.c.surface }
    }
    border.color: Qt.tint(c.cardBorder, Qt.alpha(ink, 0.2))

    RowLayout {
        Layout.fillWidth: true
        spacing: 9
        Rectangle {
            implicitWidth: 36; implicitHeight: 36; radius: 12
            color: Qt.alpha(root.ink, 0.14)
            Icon { anchors.centerIn: parent; name: root.symbol; color: root.ink; size: 22 }
        }
        Text {
            Layout.fillWidth: true
            text: root.heading
            font.pixelSize: 17; font.weight: Font.DemiBold
            color: root.c.text
        }
        Pill {
            objectName: root.objectName + "Status"
            text: root.status; tone: root.tone; radius: 12
            Layout.preferredWidth: fullWidth
        }
    }
    Text {
        Layout.fillWidth: true
        text: root.detail
        textFormat: Text.PlainText
        color: root.c.textMuted
        font.pixelSize: 12
        wrapMode: Text.Wrap
        maximumLineCount: 2
        elide: Text.ElideRight
    }
    // 7.21: ogni misura su una riga "nome ... valore", anche lo stato del BBMD (prima una pillola
    // sotto il nome, su una riga a parte); un valore con un tono ha il pallino e il colore del tono
    function toneColor(tone) {
        return tone === "success" ? c.success : tone === "warning" ? c.warning : tone === "danger" ? c.danger
             : tone === "info" ? c.accent : c.text
    }
    component MetricRow: RowLayout {
        id: metricRow
        property string label: ""
        property string value: ""
        property string tone: ""
        Layout.fillWidth: true
        spacing: 8
        Text { Layout.fillWidth: true; text: metricRow.label; color: root.c.textMuted; font.pixelSize: 12; elide: Text.ElideRight }
        Rectangle {
            visible: metricRow.tone.length > 0 && metricRow.tone !== "neutral"
            width: 8; height: 8; radius: 4
            color: root.toneColor(metricRow.tone)
        }
        Text {
            text: metricRow.value
            color: metricRow.tone.length > 0 && metricRow.tone !== "neutral" ? root.toneColor(metricRow.tone) : root.c.text
            font.family: /^\d+$/.test(text) ? theme.mono : theme.sans
            font.pixelSize: 13; font.weight: Font.Medium
            textFormat: Text.PlainText
            elide: Text.ElideRight
            Layout.maximumWidth: root.width * 0.55
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        Layout.topMargin: 3
        Layout.bottomMargin: 4
        Text {
            objectName: root.objectName + "Count"
            text: root.metrics.length ? String(root.metrics[0].value) : "0"
            color: root.ink; font.family: theme.mono; font.pixelSize: 33; font.weight: Font.DemiBold
        }
        Text {
            Layout.fillWidth: true
            text: root.metrics.length ? root.metrics[0].label : ""
            color: root.c.text; font.pixelSize: 13; font.weight: Font.Medium
            wrapMode: Text.Wrap
        }
    }
    Repeater {
        model: root.metrics.slice(1)
        delegate: MetricRow { required property var modelData; label: modelData.label; value: String(modelData.value); tone: modelData.tone || "" }
    }
    MetricRow {
        objectName: root.objectName + "SecondaryStatus"
        visible: root.secondaryLabel.length > 0
        label: root.secondaryLabel
        value: root.secondaryStatus
        tone: root.secondaryTone
    }
    Text {
        Layout.fillWidth: true
        visible: text.length > 0
        text: root.error
        textFormat: Text.PlainText
        color: root.c.danger
        font.pixelSize: 12
        wrapMode: Text.Wrap
    }
    Item { Layout.fillHeight: true; implicitHeight: 0 }
    AppButton {
        visible: root.secondaryAction.length > 0
        Layout.fillWidth: true
        text: root.secondaryAction
        onClicked: root.secondaryClicked()
    }
    AppButton {
        Layout.fillWidth: true
        id: openButton
        background: Rectangle {
            radius: 10
            color: Qt.alpha(root.ink, openButton.down ? 0.22 : openButton.hovered ? 0.16 : 0.09)
            FocusRing { shown: openButton.visualFocus }
        }
        contentItem: Text {
            text: openButton.text; color: root.ink; font: openButton.font
            verticalAlignment: Text.AlignVCenter
        }
        text: qsTr("Apri %1").arg(root.heading)
        onClicked: root.openSection()
        Icon {
            anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter
            name: "\ue5c8"; size: 17; color: root.ink
        }
    }
}
