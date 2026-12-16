import QtQuick
import QtQuick.Shapes

// Icona Material con la sfumatura del marchio, come le icone delle card del sito.
Item {
    id: root
    property string name: ""
    property int size: 18
    property color from: theme.c.brandA
    property color to: theme.c.brandB
    implicitWidth: size
    implicitHeight: size

    // PathText mette in y la cima del disegno del simbolo, non la riga di testo:
    // si ricalcola la posizione che avrebbe in un'Icon normale (centrata sulla
    // riga, con la linea di base ad ascent), così le due si allineano.
    FontMetrics {
        id: fm
        font.family: theme.icons
        font.pixelSize: root.size
    }
    TextMetrics {
        id: glyph
        text: root.name
        font.family: theme.icons
        font.pixelSize: root.size
    }

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: "transparent"
            fillGradient: LinearGradient {
                x1: 0; y1: 0; x2: root.size; y2: root.size
                GradientStop { position: 0; color: root.from }
                GradientStop { position: 1; color: root.to }
            }
            PathText {
                x: (root.size - glyph.advanceWidth) / 2
                y: (root.size - fm.height) / 2 + fm.ascent + theme.glyphTop(root.name, theme.icons, root.size, Font.Normal)
                text: root.name
                font.family: theme.icons
                font.pixelSize: root.size
            }
        }
    }
}
