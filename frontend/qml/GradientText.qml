import QtQuick
import QtQuick.Shapes

// Scritta con la sfumatura del marchio (azzurro -> verde), come le etichette
// del sito ("BENEFICI", "CHI SIAMO"). Disegnata con QtQuick.Shapes perché gli
// effetti grafici (QtQuick.Effects) non sono inclusi nel pacchetto.
Item {
    id: root
    property string text: ""
    property int pixelSize: 11
    property int weight: Font.DemiBold
    property real letterSpacing: 0
    property string family: theme.sans
    property color from: theme.c.brandA
    property color to: theme.c.brandB
    implicitWidth: metrics.advanceWidth + Math.max(0, root.text.length - 1) * root.letterSpacing
    implicitHeight: metrics.height

    FontMetrics {
        id: fm
        font.family: root.family
        font.pixelSize: root.pixelSize
        font.weight: root.weight
    }
    TextMetrics {
        id: metrics
        text: root.text
        font.family: root.family
        font.pixelSize: root.pixelSize
        font.weight: root.weight
    }
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: "transparent"
            fillGradient: LinearGradient {
                x1: 0; y1: 0; x2: root.width; y2: 0
                GradientStop { position: 0; color: root.from }
                GradientStop { position: 1; color: root.to }
            }
            PathText {
                // PathText mette in y la cima del disegno: la linea di base va ad
                // ascent come in un Text normale, così si allinea ai testi vicini
                y: fm.ascent + theme.glyphTop(root.text, root.family, root.pixelSize, root.weight)
                text: root.text
                font.family: root.family
                font.pixelSize: root.pixelSize
                font.weight: root.weight
                font.letterSpacing: root.letterSpacing
            }
        }
    }
}
