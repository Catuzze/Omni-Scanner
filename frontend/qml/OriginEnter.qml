import QtQuick
import QtQuick.Controls.Basic

Transition {
    id: motion
    required property QtObject panelItem
    property bool contextMenu: false

    // Pick the closest edge after Qt has fitted the panel into its window.
    function setOrigin() {
        const panel = panelItem
        const anchor = panel.parent
        if (!anchor || !panel.background) return
        let point = anchor.mapToItem(panel.background, anchor.width / 2, anchor.height / 2)
        // Context menus and centred dialogs often have a page as their parent.
        if (panel.modal || (contextMenu && (anchor.width > 128 || anchor.height > 64))) {
            const cursor = theme.popupPointer()
            const local = anchor.mapFromGlobal(cursor.x, cursor.y)
            if (contextMenu || anchor.contains(local))
                point = panel.background.mapFromGlobal(cursor.x, cursor.y)
        }
        const col = point.x < panel.width / 3 ? 0 : point.x > panel.width * 2 / 3 ? 2 : 1
        const row = point.y < panel.height / 3 ? 0 : point.y > panel.height * 2 / 3 ? 2 : 1
        panel.transformOrigin = [Item.TopLeft, Item.Top, Item.TopRight, Item.Left, Item.Center,
                                 Item.Right, Item.BottomLeft, Item.Bottom, Item.BottomRight][row * 3 + col]
    }
    SequentialAnimation {
        ScriptAction { script: motion.setOrigin() }
        ParallelAnimation {
            NumberAnimation { property: "scale"; from: 0.965; to: 1; duration: theme.reduceMotion ? 0 : 115; easing.type: Easing.OutCubic }
            NumberAnimation { property: "opacity"; from: 0.4; to: 1; duration: theme.reduceMotion ? 0 : 90 }
        }
    }
}
