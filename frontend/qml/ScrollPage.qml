import QtQuick
import QtQuick.Controls.Basic

// Contenitore di una pagina: se la finestra è più bassa di minContentHeight la
// pagina scorre invece di schiacciarsi. Prima, su un portatile 1366×768 (o con
// il log aperto) i pulsanti del generatore di segnale e "Aggiungi" della mappa
// finivano fuori dalla card, irraggiungibili. Se lo spazio basta non cambia
// niente: la pagina riempie la vista e non c'è niente da scorrere.
// 7.13.1: le schede allungate dall'utente (Card) chiedono altezza in piu' con setGrowth; la
// pagina si allunga di tanto (per le schede affiancate in una riga, della piu' alta) e scorre.
Flickable {
    id: flick
    default property alias page: holder.data
    property int minContentHeight: 600
    readonly property bool growthHost: true
    property var growths: ({})              // cardKey -> [pixel, gruppo della riga o ""]
    readonly property real extraHeight: {
        var total = 0, rows = {}
        for (var key in growths) {
            var g = growths[key]
            if (g[1]) rows[g[1]] = Math.max(rows[g[1]] || 0, g[0])
            else total += g[0]
        }
        for (var r in rows) total += rows[r]
        return total
    }
    function setGrowth(key, px, row) {
        var old = growths[key]
        if (px > 0 ? (old && old[0] === px && old[1] === row) : !old) return
        var g = Object.assign({}, growths)
        if (px > 0) g[key] = [px, row]
        else delete g[key]
        growths = g
    }

    clip: true
    contentWidth: width
    contentHeight: holder.height
    boundsBehavior: Flickable.StopAtBounds
    interactive: contentHeight > height + 1
    // 7.21: quando la pagina scorre la barra si vede sempre e ha la sua corsia a destra; prima
    // compariva solo scorrendo e copriva il bordo delle schede e le pillole dell'intestazione
    readonly property int gutter: interactive ? 12 : 0
    ScrollBar.vertical: AppScrollBar { alwaysShown: flick.interactive }

    Item {
        id: holder
        width: flick.width - flick.gutter
        height: Math.max(flick.height, flick.minContentHeight) + flick.extraHeight
    }
}
