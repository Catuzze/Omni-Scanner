import QtQuick
import QtQuick.Controls.Basic

Switch {
    id: control
    readonly property var c: theme.c
    font.pixelSize: 12
    hoverEnabled: true
    spacing: 8
    padding: 0
    indicator: Rectangle {
        implicitWidth: 34; implicitHeight: 20
        x: control.leftPadding
        anchors.verticalCenter: parent.verticalCenter
        radius: 10
        color: control.checked ? control.c.accent : control.c.inputBorder     // 7.18.4: spento almeno 3:1
        Behavior on color { ColorAnimation { duration: 120 } }
        Rectangle {
            width: 14; height: 14; radius: 7
            y: 3
            x: control.checked ? parent.width - width - 3 : 3
            color: "#ffffff"
            Behavior on x { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        }
    }
    contentItem: Text {
        leftPadding: control.indicator.width + control.spacing
        text: control.text
        font: control.font
        color: control.enabled ? control.c.text : control.c.textFaint
        verticalAlignment: Text.AlignVCenter
    }
}
