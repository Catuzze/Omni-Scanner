import QtQuick
import QtQuick.Controls.Basic

// Etichetta di stato con pallino: tone = success | warning | danger | info | neutral
Rectangle {
    id: root
    property string text: ""
    property string tone: "neutral"
    property bool pulse: false
    // 7.6.2: con maxWidth (> 0) il testo che non ci sta finisce con i puntini e al passaggio
    // del mouse si legge intero; fullWidth e' la larghezza senza limite
    property real maxWidth: 0
    readonly property real fullWidth: label.implicitWidth + 31      // pallino 7, spazio 6, bordi 18
    readonly property var c: theme.c
    readonly property color fg: tone === "success" ? c.success : tone === "warning" ? c.warning
                              : tone === "danger" ? c.danger : tone === "info" ? c.accent : c.textMuted
    readonly property color bg: tone === "success" ? c.successSoft : tone === "warning" ? c.warningSoft
                              // 7.21: neutra su hover, non su surface2: nel tema chiaro surface2 e' il
                              // colore del fondo della pagina e la pillola non si vedeva
                              : tone === "danger" ? c.dangerSoft : tone === "info" ? c.accentSoft : c.hover
    height: 24
    width: maxWidth > 0 ? Math.min(fullWidth, maxWidth) : fullWidth
    radius: 12
    color: bg
    border.width: tone === "neutral" ? 1 : 0
    border.color: c.border
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 6
        Rectangle {
            width: 7; height: 7; radius: 4; color: root.fg
            anchors.verticalCenter: parent.verticalCenter
            SequentialAnimation on opacity {
                running: root.pulse && !theme.reduceMotion; loops: Animation.Infinite   // 7.18.4
                NumberAnimation { to: 0.25; duration: 650 }
                NumberAnimation { to: 1; duration: 650 }
            }
        }
        Text {
            id: label
            width: Math.max(0, root.width - 31)
            elide: Text.ElideRight
            text: root.text
            color: root.fg
            font.pixelSize: 12
            font.weight: Font.DemiBold
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    HoverHandler { id: hover; enabled: label.truncated }
    ToolTip.visible: hover.hovered && label.truncated
    ToolTip.text: root.text
    ToolTip.delay: 300
}
