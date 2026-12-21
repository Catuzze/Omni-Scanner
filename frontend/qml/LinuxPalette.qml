import QtQuick

// Su Linux i suggerimenti prendono i colori dalla palette della finestra: qui seguono il tema
// dell'app, se no con il tema scuro restano bianchi. Solo questi due ruoli: con tutta la palette
// scura la finestra Apri di riserva di Qt (dove manca il portale del desktop) ha la barra delle
// cartelle illeggibile, perche' li' il fondo bianco e' fisso. Su Windows non cambia niente.
QtObject {
    id: root
    required property var target
    readonly property color base: theme.c.surface2
    readonly property color text: theme.c.text
    onBaseChanged: apply()
    onTextChanged: apply()
    Component.onCompleted: apply()

    function apply() {
        if (Qt.platform.os !== "linux" || !root.target)
            return
        root.target.palette.toolTipBase = root.base
        root.target.palette.toolTipText = root.text
    }
}
