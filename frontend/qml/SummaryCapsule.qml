import QtQuick

// 7.33: il riepilogo delle barre in alto da collegati (protocollo sopra, destinazione e timeout
// sotto) in una capsula di vetro, come la pillola della barra laterale. I due testi sono figli
// diretti (le prove leggono l'ultimo testo della capsula).
GlassPanel {
    id: capsule
    property string label: ""
    property string text: ""
    implicitHeight: 46
    // misurato con due testi nascosti senza larghezza: l'implicitWidth di un Text con elide e
    // larghezza fissa (e FontMetrics con il carattere a spaziatura fissa) restava corto e il
    // riepilogo finiva con i puntini anche con spazio libero
    implicitWidth: Math.ceil(Math.max(labelMeasure.implicitWidth, valueMeasure.implicitWidth)) + 44
    radius: height / 2
    Accessible.role: Accessible.StaticText
    Accessible.name: label + " " + text
    Text { id: labelMeasure; visible: false; text: capsule.label; font: labelText.font }
    Text { id: valueMeasure; visible: false; text: capsule.text; textFormat: Text.PlainText; font: valueText.font }
    Text {
        id: labelText
        x: 20
        y: 6
        width: capsule.width - 40
        text: capsule.label
        color: capsule.c.textMuted
        font.pixelSize: 11
        font.weight: Font.Medium
        elide: Text.ElideRight
    }
    Text {
        id: valueText
        x: 20
        anchors.top: labelText.bottom
        anchors.topMargin: 2
        width: capsule.width - 40
        text: capsule.text
        textFormat: Text.PlainText
        color: capsule.c.text
        font.pixelSize: 13
        font.family: theme.mono
        elide: Text.ElideRight
    }
}
