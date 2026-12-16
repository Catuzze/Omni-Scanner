import QtQuick
import QtQuick.Controls.Basic

Menu {
    id: appMenu        // non "menu": dentro MenuItem quel nome e' la sua proprieta' (vuota all'inizio)
    // 7.16: checks = le voci hanno la spunta (Action.checked, legato al modello: niente checkable,
    // che al clic cambierebbe lo stato da se' e romperebbe il legame)
    property bool checks: false
    margins: 6
    enter: OriginEnter { panelItem: appMenu; contextMenu: true }
    width: Math.min(implicitWidth, Overlay.overlay ? Overlay.overlay.width - 12 : implicitWidth)
    height: Math.min(implicitHeight, Overlay.overlay ? Overlay.overlay.height - 12 : implicitHeight)
    padding: 4
    background: Rectangle {
        implicitWidth: 220
        radius: 9
        color: theme.c.surface
        border.color: theme.c.border
    }
    delegate: MenuItem {
        id: item
        implicitHeight: 32
        indicator: Item {}
        contentItem: Row {
            leftPadding: 8
            spacing: 6
            Icon {
                visible: appMenu.checks
                anchors.verticalCenter: parent.verticalCenter
                name: "\ue5ca"
                size: 16
                color: item.action && item.action.checked ? theme.c.accent : "transparent"
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, parent.width - (appMenu.checks ? 30 : 8))
                elide: Text.ElideRight
                ToolTip.visible: truncated && item.hovered
                ToolTip.text: text
                text: item.text
                color: item.enabled ? theme.c.text : theme.c.textFaint
                font.pixelSize: 13
            }
        }
        background: Rectangle {
            radius: 6
            color: item.highlighted ? theme.c.hover : "transparent"
        }
    }
}
