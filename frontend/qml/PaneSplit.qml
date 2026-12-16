import QtQuick
import QtQuick.Controls.Basic

// Separatore comune per due pannelli: conserva la larghezza del dettaglio.
SplitView {
    id: root
    property string settingsKey: ""
    property real defaultWidth: 320
    property real savedWidth: defaultWidth
    orientation: Qt.Horizontal
    Component.onCompleted: {
        var saved = Number(backend.setting("panels/" + settingsKey))
        if (isFinite(saved) && saved > 0) savedWidth = saved
    }
    // la larghezza del pannello a destra (l'ultimo: 7.13, anche con un pannello nascosto in mezzo)
    onResizingChanged: {
        if (!resizing && contentChildren.length >= 2) {
            savedWidth = contentChildren[contentChildren.length - 1].width
            backend.setSetting("panels/" + settingsKey, String(savedWidth))
        }
    }
    handle: Rectangle {
        implicitWidth: 16
        color: "transparent"
        Rectangle {
            anchors.centerIn: parent
            width: 2; height: 32; radius: 1
            color: SplitHandle.hovered ? theme.c.accent : theme.c.border
        }
    }
}
