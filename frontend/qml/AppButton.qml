import QtQuick
import QtQuick.Controls.Basic

Button {
    id: control
    property string variant: "secondary"
    property string iconName: ""
    property bool compact: false
    property bool working: false
    property real taskProgress: -1
    // 7.18.4: il nome per lettori di schermo e comandi vocali di un pulsante con la sola icona;
    // senza, si usa il testo del tooltip (prima il pulsante era solo "pulsante")
    property string accessibleName: ""
    Accessible.role: Accessible.Button
    Accessible.name: text.length ? text : accessibleName.length ? accessibleName : ToolTip.text
    readonly property var c: theme.c
    readonly property color fg: !enabled ? c.textFaint
        : variant === "primary" ? c.onAccent
        : variant === "danger" ? c.onDanger
        : variant === "dangerSoft" ? c.danger : c.text
    readonly property color bgBase: variant === "primary" ? c.accent
        : variant === "danger" ? c.danger
        : variant === "dangerSoft" ? c.dangerSoft
        : variant === "ghost" ? "transparent" : c.surface2

    // 7.33: alti come i campi (32), cosi' in una riga con un campo stanno sulla stessa linea
    implicitHeight: compact ? 30 : 32
    leftPadding: text.length ? (compact ? 10 : 14) : 8
    rightPadding: text.length ? (compact ? 12 : 16) : 8
    font.pixelSize: 13
    font.weight: Font.DemiBold
    hoverEnabled: true
    focusPolicy: Qt.TabFocus

    // 7.29 (richiesta dell'utente): icona e testo al centro anche quando il pulsante e' piu' largo
    // del contenuto (Avvia/Connetti a larghezza fissa); contentAlign: Qt.AlignLeft per tenerli a sinistra
    property int contentAlign: Qt.AlignHCenter
    contentItem: Item {
        implicitWidth: content.implicitWidth
        implicitHeight: content.implicitHeight
        Row {
            id: content
            spacing: 6
            x: control.contentAlign === Qt.AlignLeft ? 0 : Math.max(0, Math.round((parent.width - width) / 2))
            anchors.verticalCenter: parent.verticalCenter
            Icon {
                visible: control.iconName.length > 0
                name: control.iconName
                size: control.compact ? 16 : 18
                color: control.fg
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                visible: control.text.length > 0
                text: control.text
                font: control.font
                color: control.fg
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }


    background: Rectangle {
        radius: 6
        color: !control.enabled ? (control.variant === "ghost" ? "transparent" : control.c.surface2)
             : control.down ? Qt.darker(control.bgBase === "transparent" ? control.c.hover : control.bgBase, 1.12)
             : control.hovered && control.variant === "primary" ? control.c.accentHover
             : control.hovered ? (control.variant === "ghost" || control.variant === "secondary" ? control.c.hover
                                  : Qt.lighter(control.bgBase, 1.1))
             : control.bgBase
        // 7.13: spento, anche un pulsante "ghost" tiene il contorno: si capisce che e' un pulsante
        // (in attesa di una selezione o di una connessione), non una scritta
        border.width: control.variant === "secondary" || (control.variant === "ghost" && (control.hovered || !control.enabled)) ? 1 : 0
        border.color: control.c.border
        opacity: control.enabled ? 1 : 0.7
        Rectangle {
            visible: control.working
            x: 6
            y: parent.height - 5
            width: parent.width - 12
            height: 3
            radius: 1.5
            color: Qt.rgba(control.fg.r, control.fg.g, control.fg.b, 0.18)
            Rectangle {
                height: parent.height
                radius: parent.radius
                color: control.enabled ? control.fg : control.c.accent
                width: parent.width * (control.taskProgress < 0 ? 0.36 : Math.min(1, control.taskProgress))
                x: control.taskProgress < 0 ? (parent.width - width) * phase : 0
                property real phase: 0
                SequentialAnimation on phase {
                    running: control.visible && control.working && control.taskProgress < 0 && !theme.reduceMotion
                    loops: Animation.Infinite
                    NumberAnimation { to: 1; duration: 620; easing.type: Easing.InOutSine }
                    NumberAnimation { to: 0; duration: 620; easing.type: Easing.InOutSine }
                }
            }
        }
        Behavior on color { ColorAnimation { duration: theme.reduceMotion ? 0 : 100 } }
        Rectangle {
            anchors.fill: parent; anchors.margins: -3; radius: 9
            color: "transparent"; border.width: 2; border.color: control.c.accent
            visible: control.visualFocus; opacity: 0.6
        }
    }
}
