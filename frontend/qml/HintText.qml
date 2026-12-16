import QtQuick
import QtQuick.Layouts

// 7.14: spiegazione lunga su una riga sola. Se non ci sta finisce con i puntini e accanto
// compare "Altro", che la apre intera ("Meno" la richiude). Chi conosce gia' la pagina vede una
// riga; chi la usa la prima volta ha tutto a un clic.
RowLayout {
    id: root
    property string text: ""
    property color color: theme.c.textFaint
    property int pixelSize: 11
    property bool expanded: false
    readonly property var c: theme.c
    Layout.fillWidth: true
    spacing: 8

    Text {
        id: body
        objectName: "hintBody"
        Layout.fillWidth: true
        Layout.alignment: Qt.AlignTop
        text: root.text
        textFormat: Text.PlainText      // 7.18.4: anche testi del modello (nota dell'Assistente): mai HTML
        Accessible.name: root.text      // 7.18.4: il lettore di schermo legge sempre il testo intero
        color: root.color
        font.pixelSize: root.pixelSize
        wrapMode: Text.WordWrap
        maximumLineCount: root.expanded ? 100 : 1
        elide: Text.ElideRight
    }
    Text {
        id: more
        objectName: "hintMore"
        Layout.alignment: Qt.AlignTop
        visible: body.truncated || root.expanded
        text: root.expanded ? qsTr("Meno") : qsTr("Altro")
        color: moreArea.containsMouse ? root.c.accentHover : root.c.accent
        font.pixelSize: root.pixelSize
        font.weight: Font.DemiBold
        // 7.18.4: anche da tastiera (Tab, Invio o Spazio) e per i lettori di schermo; prima solo mouse
        activeFocusOnTab: visible
        Accessible.role: Accessible.Button
        Accessible.name: text
        Accessible.onPressAction: root.expanded = !root.expanded
        Keys.onReturnPressed: root.expanded = !root.expanded
        Keys.onEnterPressed: root.expanded = !root.expanded
        Keys.onSpacePressed: root.expanded = !root.expanded
        FocusRing { anchors.margins: -3 }
        MouseArea {
            id: moreArea
            anchors.fill: parent
            anchors.margins: -6         // 7.18.4: bersaglio di almeno 24 px
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.expanded = !root.expanded
        }
    }
}
