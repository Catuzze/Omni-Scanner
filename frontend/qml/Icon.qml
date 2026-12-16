import QtQuick

// Icona Material (font incluso nell'app): name = codepoint, es. "\ue88a"
Text {
    property string name: ""
    property int size: 18
    text: name
    font.family: theme.icons
    font.pixelSize: size
    color: theme.c.text
    horizontalAlignment: Text.AlignHCenter
    verticalAlignment: Text.AlignVCenter
    renderType: Text.QtRendering
}
