import QtQuick
import "chartscale.js" as ChartScale

// Grafico nel tempo di una serie (BACnet 7.0-beta2: registri e monitor COV).
// Una serie per grafico: grandezze con unità diverse vanno in grafici diversi,
// mai due scale sullo stesso asse. Disegnato su Canvas come LiveChart, con i
// colori di theme.c; passando col mouse compare il valore più vicino.
// 7.13.2: `stepped` per i punti a stati (binari, multistato): il valore resta fermo fino al
// campione dopo e cambia in verticale, a gradino; la scala ha solo i valori interi.
// 7.14.2: numeri della griglia tondi e orari tondi sotto (chartscale.js), scritte degli assi in
// textMuted (textFaint era poco leggibile sul fondo della scheda).
Item {
    id: root
    property string title: ""
    property string unit: ""
    property var points: []                 // [[secondi dal 1970, valore], ...] in ordine di tempo
    property int revision: 0                // cambiarlo ridisegna (i punti possono cambiare in place)
    property bool compact: false
    property bool stepped: false
    readonly property var c: theme.c
    // ricontrollo 7.18.2 (RI-04): serie ferma (COV fermo): grigia come i grafici fermi del Monitor
    property bool stale: false
    readonly property color lineColor: stale ? c.textMuted : c.accent
    property int hover: -1
    property bool dirty: true

    implicitHeight: compact ? 150 : 260

    onPointsChanged: { hover = -1; dirty = true }
    onRevisionChanged: dirty = true
    onSteppedChanged: dirty = true
    onCChanged: dirty = true
    onStaleChanged: dirty = true

    Timer {
        interval: 100
        repeat: true
        running: root.visible
        onTriggered: if (root.dirty) { root.dirty = false; plot.requestPaint() }
    }

    // geometria condivisa fra disegno e mouse
    property real x0: 0
    property real x1: 0
    property real y0: 0
    property real y1: 0
    property real tMin: 0
    property real tMax: 1
    property real vLo: 0
    property real vHi: 1

    Row {
        id: head
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        spacing: 8
        Text {
            width: parent.width - last.width - parent.spacing
            text: root.title
            color: root.c.text
            font.pixelSize: 12
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        Text {
            id: last
            text: root.points.length ? root.fmt(root.points[root.points.length - 1][1]) + (root.unit ? " " + root.unit : "") : ""
            color: root.c.text
            font.pixelSize: 13
            font.family: theme.mono
            font.weight: Font.DemiBold
        }
    }

    Canvas {
        id: plot
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: head.bottom; anchors.bottom: parent.bottom
        anchors.topMargin: 6
        onPaint: root.paint(getContext("2d"))
        onWidthChanged: root.dirty = true
        onHeightChanged: root.dirty = true

        MouseArea {
            anchors.fill: parent
            hoverEnabled: true
            onExited: { root.hover = -1; root.dirty = true }
            onPositionChanged: function(mouse) {
                var n = root.points.length
                if (n === 0 || mouse.x < root.x0 || mouse.x > root.x1) { if (root.hover !== -1) { root.hover = -1; root.dirty = true } return }
                var t = root.tMin + (mouse.x - root.x0) / Math.max(1, root.x1 - root.x0) * (root.tMax - root.tMin)
                // ricerca binaria del punto più vicino nel tempo
                var lo = 0, hi = n - 1
                while (hi - lo > 1) {
                    var mid = (lo + hi) >> 1
                    if (root.points[mid][0] < t) lo = mid; else hi = mid
                }
                var best = Math.abs(root.points[lo][0] - t) <= Math.abs(root.points[hi][0] - t) ? lo : hi
                // a gradino vale l'ultimo campione prima del mouse (fino al cambio dopo)
                if (root.stepped) best = root.points[hi][0] <= t ? hi : lo
                if (best !== root.hover) { root.hover = best; root.dirty = true }
            }
        }
    }

    Text {
        anchors.centerIn: plot
        visible: root.points.length === 0
        text: qsTr("nessun valore")
        color: root.c.textMuted
        font.pixelSize: 11
    }

    // etichetta del punto sotto il mouse
    Rectangle {
        id: tip
        visible: root.hover >= 0 && root.hover < root.points.length
        readonly property var p: visible ? root.points[root.hover] : [0, 0]
        readonly property real px: plot.x + root.xOf(p[0])
        readonly property real py: plot.y + root.yOf(p[1])
        x: Math.max(0, Math.min(root.width - width, px + 12 + width > root.width ? px - width - 12 : px + 12))
        y: Math.max(plot.y, Math.min(plot.y + plot.height - height, py - height - 8))
        width: tipCol.implicitWidth + 16
        height: tipCol.implicitHeight + 10
        radius: 6
        color: root.c.surface2
        border.color: root.c.borderStrong
        Column {
            id: tipCol
            x: 8; y: 5
            spacing: 1
            Text {
                text: tip.visible ? root.fmt(tip.p[1]) + (root.unit ? " " + root.unit : "") : ""
                color: root.c.text
                font.pixelSize: 12
                font.family: theme.mono
                font.weight: Font.DemiBold
            }
            Text {
                text: tip.visible ? root.timeText(tip.p[0]) : ""
                color: root.c.textMuted
                font.pixelSize: 10
            }
        }
    }

    function fmt(v) {
        if (v === undefined || v === null || !isFinite(v)) return "—"
        var a = Math.abs(v)
        if (a !== 0 && (a >= 1e6 || a < 1e-3)) return v.toExponential(2)
        if (a >= 1000) return v.toFixed(1)
        if (a >= 100) return v.toFixed(2)
        return (Math.round(v * 1000) / 1000).toString()
    }

    function pad(n) { return (n < 10 ? "0" : "") + n }

    // data e ora complete, per l'etichetta sotto il mouse
    function timeText(t) {
        var d = new Date(t * 1000)
        return pad(d.getDate()) + "/" + pad(d.getMonth() + 1) + " " + pad(d.getHours()) + ":"
               + pad(d.getMinutes()) + ":" + pad(d.getSeconds())
    }

    function xOf(t) { return tMax === tMin ? x1 : x0 + (t - tMin) / (tMax - tMin) * (x1 - x0) }
    function yOf(v) { return y1 - (v - vLo) / (vHi - vLo) * (y1 - y0) }

    function paint(ctx) {
        var w = plot.width, h = plot.height
        ctx.reset()
        ctx.clearRect(0, 0, w, h)
        var pts = points
        var n = pts.length
        var lo = Infinity, hi = -Infinity
        for (var i = 0; i < n; i++) {
            if (pts[i][1] < lo) lo = pts[i][1]
            if (pts[i][1] > hi) hi = pts[i][1]
        }
        if (n === 0) { lo = 0; hi = 1 }
        var scale = ChartScale.range(lo, hi, stepped, stepped ? 0.15 : 0.1, compact ? 2 : 4)
        vLo = scale.lo; vHi = scale.hi
        tMin = n ? pts[0][0] : 0
        tMax = n ? pts[n - 1][0] : 1

        ctx.font = '10px "' + theme.mono + '"'
        var values = scale.values            // i valori delle righe della griglia
        var texts = values.map(function(x) { return ChartScale.text(x, scale) })
        var gutter = 0
        for (i = 0; i < texts.length; i++) gutter = Math.max(gutter, ctx.measureText(texts[i]).width)
        x0 = Math.min(Math.round(gutter) + 12, w * 0.3)
        x1 = w - 6
        y0 = 4
        y1 = h - 20
        if (x1 - x0 < 20 || y1 - y0 < 20) return

        // griglia orizzontale recessiva, con etichette
        ctx.lineWidth = 1
        ctx.strokeStyle = c.border
        ctx.beginPath()
        for (var k = 0; k < values.length; k++) {
            var gy = Math.round(yOf(values[k])) + 0.5
            ctx.moveTo(x0, gy); ctx.lineTo(x1, gy)
        }
        ctx.stroke()
        ctx.fillStyle = c.textMuted
        ctx.textAlign = "right"
        for (k = 0; k < values.length; k++) ctx.fillText(texts[k], x0 - 6, yOf(values[k]) + 3)

        // tempo: orari tondi in basso, con una tacca sull'asse; la scritta resta dentro il grafico
        if (n > 0) {
            var times = ChartScale.timeTicks(tMin, tMax, Math.max(2, Math.min(6, Math.floor((x1 - x0) / 110))))
            ctx.textAlign = "center"
            ctx.strokeStyle = c.border
            ctx.beginPath()
            for (k = 0; k < times.values.length; k++) {
                var tx = Math.round(xOf(times.values[k])) + 0.5
                ctx.moveTo(tx, y1); ctx.lineTo(tx, y1 + 4)
            }
            ctx.stroke()
            for (k = 0; k < times.values.length; k++) {
                var tt = ChartScale.timeText(times.values[k], times.step)
                var half = ctx.measureText(tt).width / 2
                ctx.fillText(tt, Math.max(half, Math.min(w - half, xOf(times.values[k]))), h - 5)
            }
            if (times.values.length === 0) {         // un campione solo: la sua ora
                ctx.textAlign = "right"
                ctx.fillText(ChartScale.timeText(tMin, 1), x1, h - 5)
            }
        }
        if (n === 0) return

        // area leggera sotto la curva
        ctx.beginPath()
        ctx.moveTo(xOf(pts[0][0]), y1)
        for (i = 0; i < n; i++) {
            if (stepped && i > 0) ctx.lineTo(xOf(pts[i][0]), yOf(pts[i - 1][1]))
            ctx.lineTo(xOf(pts[i][0]), yOf(pts[i][1]))
        }
        ctx.lineTo(xOf(pts[n - 1][0]), y1)
        ctx.closePath()
        ctx.globalAlpha = 0.10
        ctx.fillStyle = lineColor
        ctx.fill()
        ctx.globalAlpha = 1

        // la linea, 2 px
        ctx.beginPath()
        for (i = 0; i < n; i++) {
            var px = xOf(pts[i][0]), py = yOf(pts[i][1])
            if (i === 0) ctx.moveTo(px, py)
            else {
                if (stepped) ctx.lineTo(px, yOf(pts[i - 1][1]))     // fermo fino al cambio, poi in verticale
                ctx.lineTo(px, py)
            }
        }
        ctx.lineWidth = 2
        ctx.strokeStyle = lineColor
        ctx.lineJoin = stepped ? "miter" : "round"
        ctx.stroke()

        // mirino e punto sotto il mouse, oppure l'ultimo valore
        var mark = hover >= 0 && hover < n ? hover : n - 1
        if (hover >= 0 && hover < n) {
            var hx = Math.round(xOf(pts[hover][0])) + 0.5
            ctx.strokeStyle = c.borderStrong
            ctx.lineWidth = 1
            ctx.beginPath(); ctx.moveTo(hx, y0); ctx.lineTo(hx, y1); ctx.stroke()
        }
        ctx.beginPath()
        ctx.arc(xOf(pts[mark][0]), yOf(pts[mark][1]), 4, 0, Math.PI * 2)
        ctx.fillStyle = lineColor
        ctx.fill()
        ctx.lineWidth = 2
        ctx.strokeStyle = c.surface
        ctx.stroke()
    }
}
