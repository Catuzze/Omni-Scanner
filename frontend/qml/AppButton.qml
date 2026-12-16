import QtQuick
import QtQuick.Controls.Basic

// variant: primary (contorno sfumato, per l'azione principale) | secondary | ghost | danger | dangerSoft
// 7.14.2: com'era nella 7.13. La 7.14 aveva il primary pieno con la sfumatura, dangerSoft a
// contorno rosso e gli spenti senza fondo: all'utente non piacevano ("tornare a quelli di prima")
Button {
    id: control
    property string variant: "secondary"
    property string iconName: ""
    property bool compact: false
    // 7.18.4: il nome per lettori di schermo e comandi vocali di un pulsante con la sola icona;
    // senza, si usa il testo del tooltip (prima il pulsante era solo "pulsante")
    property string accessibleName: ""
    Accessible.role: Accessible.Button
    Accessible.name: text.length ? text : accessibleName.length ? accessibleName : ToolTip.text
    readonly property var c: theme.c
    readonly property color fg: !enabled ? c.textFaint
        : variant === "danger" ? c.onDanger
        : variant === "dangerSoft" ? c.danger : c.text
    readonly property bool branded: variant === "primary" && enabled
    readonly property color bgBase: variant === "primary" ? c.accent
        : variant === "danger" ? c.danger
        : variant === "dangerSoft" ? c.dangerSoft
        : variant === "ghost" ? "transparent" : c.surface2

    implicitHeight: compact ? 30 : 34
    leftPadding: text.length ? (compact ? 10 : 14) : 8
    rightPadding: text.length ? (compact ? 12 : 16) : 8
    font.pixelSize: 13
    font.weight: Font.DemiBold
    hoverEnabled: true
    focusPolicy: Qt.TabFocus

    contentItem: Row {
        spacing: 6
        Icon {
            visible: control.iconName.length > 0 && !control.branded
            name: control.iconName
            size: control.compact ? 16 : 18
            color: control.fg
            anchors.verticalCenter: parent.verticalCenter
        }
        GradientIcon {
            visible: control.iconName.length > 0 && control.branded
            name: control.iconName
            size: control.compact ? 16 : 18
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

    // il pulsante principale ha un contorno con la sfumatura del marchio
    // (brandA -> brandB dell'edizione), come le card del sito: la sfumatura riempie il fondo
    // esterno e un rettangolo interno, rientrato di 1.5 px, lascia vedere solo il bordo
    Gradient {
        id: brandGradient
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: control.c.brandA }
        GradientStop { position: 1; color: control.c.brandB }
    }

    background: Rectangle {
        radius: 8
        gradient: control.branded ? brandGradient : null
        color: !control.enabled ? (control.variant === "ghost" ? "transparent" : control.c.surface2)
             : control.down ? Qt.darker(control.bgBase === "transparent" ? control.c.hover : control.bgBase, 1.12)
             : control.hovered ? (control.variant === "ghost" || control.variant === "secondary" ? control.c.hover
                                  : Qt.lighter(control.bgBase, 1.1))
             : control.bgBase
        // 7.13: spento, anche un pulsante "ghost" tiene il contorno: si capisce che e' un pulsante
        // (in attesa di una selezione o di una connessione), non una scritta
        border.width: control.variant === "secondary" || (control.variant === "ghost" && (control.hovered || !control.enabled)) ? 1 : 0
        border.color: control.c.border
        opacity: control.enabled ? 1 : 0.7
        Behavior on color { ColorAnimation { duration: 90 } }
        Rectangle {
            anchors.fill: parent; anchors.margins: 1.5; radius: parent.radius - 1.5
            visible: control.branded
            color: control.down ? control.c.surface2 : control.hovered ? control.c.hover : control.c.surface
            Behavior on color { ColorAnimation { duration: 90 } }
        }
        Rectangle {
            anchors.fill: parent; anchors.margins: -3; radius: 10
            color: "transparent"; border.width: 2; border.color: control.c.accent
            visible: control.visualFocus; opacity: 0.6
        }
    }
}
