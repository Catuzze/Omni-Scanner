import QtQuick
import QtQuick.Layouts

StackLayout {
    id: stack
    property bool initialized: false
    property real progress: 1

    // Solo il contenuto in ingresso. Il layout e il focus cambiano subito.
    opacity: 0.6 + 0.4 * progress
    transform: Translate { y: 4 * (1 - stack.progress) }

    Component.onCompleted: initialized = true
    onCurrentIndexChanged: {
        if (initialized && visible && currentIndex >= 0 && !theme.reduceMotion)
            enter.restart()
    }
    onVisibleChanged: if (!visible && initialized) enter.complete()

    NumberAnimation {
        id: enter
        target: stack
        property: "progress"
        from: 0
        to: 1
        duration: 160
        easing.type: Easing.OutQuad
    }
}
