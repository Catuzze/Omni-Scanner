import QtQuick

AppField {
    property int expandedWidth: 240
    property int restingWidth: Math.max(130, expandedWidth - 46)
    fieldWidth: field.activeFocus || text.length ? expandedWidth : restingWidth
    Behavior on fieldWidth {
        NumberAnimation { duration: theme.reduceMotion ? 0 : 155; easing.type: Easing.OutCubic }
    }
}
