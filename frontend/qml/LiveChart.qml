import QtQuick
import QtQuick.Controls.Basic
import "chartscale.js" as ChartScale

// Grafico live di una riga del Monitor. Disegnato a mano su Canvas: niente
// dipendenze esterne e colori sempre coerenti con theme.c.*
// 7.14.2: numeri della griglia tondi (chartscale.js) e in textMuted; passando col mouse una riga
// verticale e l'etichetta con valore e ora del campione; in allarme la scritta "sopra max" /
// "sotto min" accanto al valore (il rosso da solo non basta); linea 2 px, ultimo punto con bordo.
Item {
    id: root
    property string rowKey: ""
    property string title: ""
    property string unit: ""
    property string limitsText: ""
    property string valueText: "—"
    property string rowState: "idle"          // idle | ok | alarm | error | offline
    property var low: undefined               // soglia minima, undefined = disattivata
    property var high: undefined
    property int maxPoints: 180
    property bool selected: false
    property bool stepped: false              // 7.13.2: bobine e ingressi digitali, a gradino
    // 7.18.2 (BS-05): Monitor fermo, l'ora dell'ultimo campione: valore in grigio, "fermo alle"
    // e la soglia superata detta al passato (era sopra max), che non sembri un allarme di adesso
    property string staleAt: ""
    readonly property bool stale: staleAt.length > 0

    readonly property var c: theme.c
    readonly property bool hasLow: typeof low === "number" && isFinite(low)
    readonly property bool hasHigh: typeof high === "number" && isFinite(high)
    readonly property color lineColor: stale ? c.textMuted : rowState === "alarm" ? c.danger
                                     : rowState === "error" ? c.textFaint : c.accent
    property var points: []
    property var times: []                    // l'ora di ogni campione ("14:32:05"), come points
    // `points` viene mutato in place (niente riassegnazione a ogni campione):
    // questo contatore è ciò a cui si agganciano i binding.
    property int pointCount: 0
    property int revision: 0                  // cresce a ogni campione, anche a serie piena
    property bool dirty: true

    // da che parte e' uscito dalle soglie l'ultimo valore
    readonly property real lastValue: (revision, pointCount > 0 ? points[pointCount - 1] : NaN)
    readonly property string alarmText: rowState !== "alarm" ? ""
                                      : stale ? (hasHigh && lastValue > high ? qsTr("era sopra max")
                                                 : hasLow && lastValue < low ? qsTr("era sotto min") : qsTr("era fuori soglia"))
                                      : hasHigh && lastValue > high ? qsTr("sopra max")
                                      : hasLow && lastValue < low ? qsTr("sotto min") : qsTr("fuori soglia")

    // geometria condivisa fra disegno e mouse
    property real x0: 0
    property real x1: 0
    property real vLo: 0
    property real vHi: 1
    property real mouseX: -1                  // -1 = mouse fuori dal grafico
    // il campione sotto il mouse: segue i campioni nuovi anche col mouse fermo
    readonly property int hover: indexAt(mouseX, pointCount, x0, x1)

    property bool compact: false
    property string address: ""
    readonly property bool inAlarm: rowState === "alarm" && !stale
    readonly property int labelWidth: Math.round(width * 0.32)
    readonly property int valueWidth: Math.round(width * 0.24)
    implicitHeight: compact ? 58 : 148

    function push(value) {
        var series = points
        series.push(value)
        times.push(Qt.formatTime(new Date(), "HH:mm:ss"))
        while (series.length > maxPoints) { series.shift(); times.shift() }
        pointCount = series.length
        revision++
        dirty = true
    }

    function reload() {
        var values = backend.monitorSeries(rowKey)
        var clock = backend.monitorTimes(rowKey)
        points = values.slice(-maxPoints)
        times = clock.slice(-maxPoints)
        pointCount = points.length
        revision++
        dirty = true
    }

    function indexAt(x, n, left, right) {
        if (x < 0 || n === 0 || right <= left) return -1
        var f = (x - left) / (right - left) * (n - 1)
        // a gradino vale il campione prima del mouse, fino al cambio dopo
        var i = n <= 1 ? 0 : stepped ? Math.floor(f) : Math.round(f)
        return Math.max(0, Math.min(n - 1, i))
    }

    function fmt(v) {
        if (v === undefined || v === null || !isFinite(v)) return "—"
        if (stepped) return v ? "ON" : "OFF"
        // 7.18.1: con i decimali della riga, come il valore in alto
        return backend.monitorValueText(rowKey, v)
    }

    Component.onCompleted: reload()
    onCChanged: dirty = true
    onRowStateChanged: dirty = true
    onStaleChanged: dirty = true
    onSteppedChanged: dirty = true
    onHoverChanged: dirty = true
    onSelectedChanged: dirty = true

    // Ridisegno a ~8 fps invece che a ogni campione: con molte righe a
    // intervallo breve il costo del disegno si somma e l'interfaccia si impasta.
    Timer {
        interval: 120
        repeat: true
        running: root.visible
        onTriggered: if (root.dirty) { root.dirty = false; plot.requestPaint() }
    }

    Rectangle {
        anchors.fill: parent
        radius: 10
        color: root.compact && root.inAlarm ? root.c.dangerSoft
             : root.compact || root.selected ? root.c.surface2 : "transparent"
        border.color: root.selected ? root.c.accent : "transparent"

        Item {
            id: head
            height: root.compact ? parent.height : Math.max(labels.height, value.height)
            anchors.left: parent.left; anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: 12; anchors.rightMargin: 12; anchors.topMargin: root.compact ? 0 : 10
            Column {
                id: labels
                anchors.verticalCenter: parent.verticalCenter
                width: root.compact ? root.labelWidth - 14 : parent.width - value.width - 8
                spacing: 2
                Text {
                    id: titleText
                    objectName: "chartTitle"
                    width: parent.width
                    text: root.title
                    color: root.c.text
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                    // ricontrollo 7.18.2 (P2): il nome lungo tagliato si legge intero al passaggio
                    HoverHandler { id: titleHover }
                    ToolTip.visible: titleHover.hovered && (titleText.truncated || root.compact)
                    ToolTip.delay: 450
                    ToolTip.text: root.title + (root.compact ? "\n" + limits.text : "")
                }
                Text {
                    id: limits
                    objectName: "chartLimits"
                    width: parent.width
                    text: root.stale ? qsTr("fermo alle %1").arg(root.staleAt) + (root.limitsText.length ? " · " + root.limitsText : "")
                                     : [root.address, root.limitsText].filter(Boolean).join(" · ")
                    visible: text.length > 0
                    color: root.c.textMuted
                    font.pixelSize: 10
                    font.family: theme.mono
                    elide: Text.ElideRight
                }
            }
            Row {
                id: value
                visible: !root.compact
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 3
                Rectangle {
                    objectName: root.compact ? "" : "chartAlarm"
                    visible: root.alarmText.length > 0
                    width: alarmLabel.implicitWidth + 12
                    height: alarmLabel.implicitHeight + 4
                    radius: height / 2
                    color: root.stale ? root.c.surface2 : root.c.dangerSoft
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 2
                    Text {
                        id: alarmLabel
                        anchors.centerIn: parent
                        text: root.alarmText
                        color: root.stale ? root.c.textMuted : root.c.danger
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                    }
                }
                Item { width: 3; height: 1; visible: root.alarmText.length > 0 }
                Text {
                    text: root.valueText
                    color: root.stale ? root.c.textMuted : root.rowState === "alarm" ? root.c.danger
                         : root.rowState === "error" ? root.c.textFaint : root.c.text
                    font.pixelSize: 17
                    font.family: theme.mono
                    font.weight: Font.DemiBold
                    anchors.bottom: parent.bottom
                }
                Text {
                    text: root.unit
                    visible: text.length > 0
                    color: root.c.textMuted
                    font.pixelSize: 11
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 2
                }
            }
            Column {
                visible: root.compact
                width: root.valueWidth
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 2
                Text {
                    width: parent.width
                    text: root.valueText + (root.unit ? " " + root.unit : "")
                    textFormat: Text.PlainText
                    horizontalAlignment: Text.AlignRight
                    font.family: theme.mono
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: 11
                    elide: Text.ElideRight
                    color: root.lineColor
                    HoverHandler { id: valueHover }
                    ToolTip.visible: valueHover.hovered && truncated
                    ToolTip.text: text
                }
                Text {
                    objectName: root.compact ? "chartAlarm" : ""
                    width: parent.width
                    visible: text.length > 0
                    text: root.alarmText
                    color: root.stale ? root.c.textMuted : root.c.danger
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignRight
                    wrapMode: Text.WordWrap
                }
            }
        }

        Canvas {
            id: plot
            objectName: "chartPlot"
            anchors.left: parent.left; anchors.right: parent.right
            anchors.top: root.compact ? parent.top : head.bottom; anchors.bottom: parent.bottom
            anchors.leftMargin: root.compact ? root.labelWidth + 4 : 12
            anchors.rightMargin: root.compact ? root.valueWidth + 16 : 12
            anchors.topMargin: 8; anchors.bottomMargin: 10
            onPaint: root.paint(getContext("2d"))
            onWidthChanged: root.dirty = true
            onHeightChanged: root.dirty = true

            // solo il passaggio del mouse: il clic resta alla riga del Monitor (MonitorPage)
            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                acceptedButtons: Qt.NoButton
                onExited: root.mouseX = -1
                onPositionChanged: function(mouse) {
                    root.mouseX = mouse.x >= root.x0 - 4 && mouse.x <= root.x1 + 4 ? mouse.x : -1
                }
            }
        }

        Text {
            anchors.centerIn: plot
            width: plot.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            visible: root.pointCount === 0
            text: qsTr("nessun campione")
            color: root.c.textMuted
            font.pixelSize: 11
        }

        // etichetta del campione sotto il mouse: prima il valore, poi l'ora
        Rectangle {
            id: tip
            objectName: "chartTip"
            visible: root.hover >= 0 && root.hover < root.pointCount
            readonly property real px: plot.x + root.xOf(root.hover)
            readonly property real py: plot.y + (visible ? (root.revision, root.vLo, root.vHi, root.yOf(root.points[root.hover])) : 0)
            x: Math.max(0, Math.min(parent.width - width, px + 12 + width > parent.width ? px - width - 12 : px + 12))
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
                    objectName: "chartTipValue"
                    text: tip.visible ? (root.revision, root.fmt(root.points[root.hover])) + (root.unit ? " " + root.unit : "") : ""
                    color: root.c.text
                    font.pixelSize: 12
                    font.family: theme.mono
                    font.weight: Font.DemiBold
                }
                Text {
                    text: tip.visible && (root.revision, root.times[root.hover]) !== undefined ? root.times[root.hover] : ""
                    visible: text.length > 0
                    color: root.c.textMuted
                    font.pixelSize: 10
                }
            }
        }
    }

    function xOf(i) { return pointCount <= 1 ? x1 : x0 + i / (pointCount - 1) * (x1 - x0) }
    function yOf(v) { return plot.height - 4 - (v - vLo) / (vHi - vLo) * (plot.height - 8) }

    // Tratteggio a mano: setLineDash non è garantito su tutti i backend di Canvas.
    function dashed(ctx, x0, x1, y) {
        var x = x0
        while (x < x1) {
            ctx.moveTo(x, y)
            ctx.lineTo(Math.min(x + 5, x1), y)
            x += 9
        }
    }

    function paint(ctx) {
        var w = plot.width, h = plot.height
        ctx.reset()
        ctx.clearRect(0, 0, w, h)

        var series = points
        var n = series.length
        var lo = Infinity, hi = -Infinity
        for (var i = 0; i < n; i++) {
            if (series[i] < lo) lo = series[i]
            if (series[i] > hi) hi = series[i]
        }
        // Senza campioni le soglie da sole danno una scala sensata: partire da
        // 0..1 le schiacciava tutte sul bordo alto.
        if (n === 0) {
            if (hasLow || hasHigh) { lo = hasLow ? low : high; hi = hasHigh ? high : low }
            else { lo = 0; hi = 1 }
        }
        // Le soglie rientrano nell'asse: una soglia lontana dai valori misurati
        // resterebbe fuori dall'area visibile e non si vedrebbe.
        if (hasLow) { lo = Math.min(lo, low); hi = Math.max(hi, low) }
        if (hasHigh) { lo = Math.min(lo, high); hi = Math.max(hi, high) }
        var scale = ChartScale.range(lo, hi, stepped, stepped ? 0.18 : 0.12, 2)   // bit: 0 e 1
        vLo = scale.lo; vHi = scale.hi

        // il margine sinistro segue l'etichetta più larga, altrimenti su scale
        // grandi (migliaia di giri) il numero veniva tagliato
        ctx.font = '10px "' + theme.mono + '"'
        var values = compact ? [] : scale.values
        var texts = values.map(function(x) { return ChartScale.text(x, scale) })
        var gutter = 0
        for (i = 0; i < texts.length; i++) gutter = Math.max(gutter, ctx.measureText(texts[i]).width)
        gutter = compact ? 3 : Math.min(Math.round(gutter) + 12, w * 0.4)

        var pad = 4
        x0 = gutter; x1 = w - pad
        var y0 = pad, y1 = h - pad
        if (x1 - x0 < 20 || y1 - y0 < 20) return

        // griglia orizzontale con etichette
        ctx.lineWidth = 1
        ctx.strokeStyle = c.border
        ctx.fillStyle = c.textMuted
        ctx.textAlign = "right"
        ctx.beginPath()
        for (var g = 0; g < values.length; g++) {
            var gy = Math.round(yOf(values[g])) + 0.5
            ctx.moveTo(x0, gy)
            ctx.lineTo(x1, gy)
        }
        ctx.stroke()
        for (var t = 0; t < values.length; t++) {
            ctx.fillText(texts[t], x0 - 8, yOf(values[t]) + 3)
        }

        // soglie
        ctx.strokeStyle = c.warning
        ctx.beginPath()
        if (hasLow) dashed(ctx, x0, x1, Math.round(yOf(low)) + 0.5)
        if (hasHigh) dashed(ctx, x0, x1, Math.round(yOf(high)) + 0.5)
        ctx.stroke()

        if (n === 0) return

        // area leggera sotto la curva
        ctx.beginPath()
        ctx.moveTo(xOf(0), y1)
        for (i = 0; i < n; i++) {
            if (stepped && i > 0) ctx.lineTo(xOf(i), yOf(series[i - 1]))
            ctx.lineTo(xOf(i), yOf(series[i]))
        }
        ctx.lineTo(xOf(n - 1), y1)
        ctx.closePath()
        ctx.globalAlpha = 0.10
        ctx.fillStyle = lineColor
        ctx.fill()
        ctx.globalAlpha = 1

        // curva
        ctx.beginPath()
        for (i = 0; i < n; i++) {
            var px = xOf(i), py = yOf(series[i])
            if (i === 0) ctx.moveTo(px, py)
            else {
                if (stepped) ctx.lineTo(px, yOf(series[i - 1]))     // fermo fino al cambio, poi in verticale
                ctx.lineTo(px, py)
            }
        }
        ctx.lineWidth = 2
        ctx.strokeStyle = lineColor
        ctx.lineJoin = stepped ? "miter" : "round"
        ctx.stroke()

        // riga verticale sul campione sotto il mouse
        if (hover >= 0 && hover < n) {
            var hx = Math.round(xOf(hover)) + 0.5
            ctx.strokeStyle = c.borderStrong
            ctx.lineWidth = 1
            ctx.beginPath(); ctx.moveTo(hx, y0); ctx.lineTo(hx, y1); ctx.stroke()
        }

        // il campione sotto il mouse, oppure l'ultimo, con un bordo del colore del fondo
        var mark = hover >= 0 && hover < n ? hover : n - 1
        ctx.beginPath()
        ctx.arc(xOf(mark), yOf(series[mark]), 4, 0, Math.PI * 2)
        ctx.fillStyle = lineColor
        ctx.fill()
        ctx.lineWidth = 2
        ctx.strokeStyle = selected ? c.surface2 : c.surface
        ctx.stroke()
    }
}
