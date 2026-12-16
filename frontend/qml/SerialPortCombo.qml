import QtQuick
import QtQuick.Controls.Basic

// Porta seriale scelta da un elenco delle porte presenti sul PC, con la loro
// descrizione. L'elenco si rilegge a ogni apertura (gli adattatori USB-RS485
// si collegano anche ad app già aperta) e si può sempre scrivere una porta a
// mano, per esempio quella di un adattatore non ancora collegato.
AppCombo {
    id: root
    readonly property string port: editText.trim()
    label: qsTr("Porta seriale")
    editable: true
    mono: true
    fieldWidth: 100
    popupWidth: 280

    // Rilegge le porte senza perdere quella scritta o scelta.
    function refresh() {
        var keep = port
        var list = backend.serialPorts()
        model = list.map(function(p) { return p.port })
        details = list.map(function(p) { return p.detail })
        select(keep)
    }

    onAboutToOpen: refresh()
    Component.onCompleted: refresh()

    ToolTip.visible: combo.hovered && combo.currentIndex >= 0 && !!details[combo.currentIndex]
                     && editText === currentText
    ToolTip.delay: 600
    ToolTip.text: details[combo.currentIndex] || ""
}
