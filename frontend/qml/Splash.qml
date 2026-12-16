import QtQuick
import QtQuick.Shapes

// Schermata di caricamento: il radar del logo gira mentre l'app si apre.
// main_qt.py la mostra prima di importare il backend e di caricare Main.qml,
// e chiama finish() quando la finestra dell'app ha disegnato (nascosta) il
// primo fotogramma. L'uscita (leaving) ingrandisce e sfuma il radar fino a
// lasciare solo il colore di fondo; alla fine done() fa comparire l'app, il
// cui contenuto sfuma dentro dallo stesso colore (Main.qml, reveal()).
//
// Si anima SOLO con Animator singoli (Opacity/Scale/RotationAnimator), fuori da
// SequentialAnimation e senza PauseAnimation: con il render loop a thread
// (Windows, Direct3D 11) girano nel thread di disegno e vanno avanti anche
// mentre il thread principale è bloccato a caricare. Gruppi, pause, bindings e
// NumberAnimation resterebbero fermi fino alla fine del caricamento (provato).
// Ritardi e lampi si fanno con le curve di andamento (spline()); quando serve
// un valore che torna uguale a fine giro si moltiplicano le opacità di due
// oggetti annidati, ognuno con il suo Animator. Fa eccezione solo l'uscita
// (leaving), che parte a caricamento finito e usa NumberAnimation.
Window {
    id: splash
    objectName: "splash"
    readonly property var c: theme.c
    readonly property color brandA: c.brandA
    readonly property color brandB: c.brandB
    property string version: ""
    readonly property int period: 2500      // un giro del radar, in ms (come un radar navale)
    property int minShow: 1000              // resta almeno tanto, anche se l'app è già pronta
    property double shownAt: 0
    signal done()

    function tint(col, alpha) { return Qt.rgba(col.r, col.g, col.b, alpha) }
    // curva Easing.BezierSpline da punti chiave [x, y, "out"?]: parte da (0, 0),
    // l'ultimo punto deve essere [1, 1]; "out" rallenta alla fine del tratto
    function spline(keys) {
        var pts = [], x0 = 0, y0 = 0
        for (var i = 0; i < keys.length; i++) {
            var x1 = keys[i][0], y1 = keys[i][1], dx = x1 - x0, dy = y1 - y0
            if (keys[i][2] === "out")
                pts.push(x0 + 0.33 * dx, y1, x0 + 0.68 * dx, y1, x1, y1)
            else
                pts.push(x0 + dx / 3, y0 + dy / 3, x0 + 2 * dx / 3, y0 + 2 * dy / 3, x1, y1)
            x0 = x1; y0 = y1
        }
        return pts
    }
    function step(at) { return spline([[at, 0], [at + 0.004, 1], [1, 1]]) }
    // l'app è pronta: dopo minShow il radar esce, poi done() e la finestra si chiude
    function finish() {
        if (waitMin.running || leaving.running)
            return
        waitMin.interval = Math.max(1, minShow - (Date.now() - shownAt))
        waitMin.start()
    }

    title: qsTr("%1 - caricamento").arg(theme.edition.name)
    width: 420
    height: 440
    color: c.bg
    flags: Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    onVisibleChanged: if (visible && shownAt === 0) shownAt = Date.now()

    Timer { id: waitMin; onTriggered: leaving.start() }
    SequentialAnimation {
        id: leaving
        // NumberAnimation e non Animator: dentro un gruppo gli Animator finiscono
        // subito (provato: 0,09 s invece di 0,42) e il radar spariva di colpo.
        // Qui il thread principale e' libero, il caricamento e' finito.
        ParallelAnimation {
            NumberAnimation { target: radar; property: "scale"; to: 1.3; duration: 420; easing.type: Easing.InCubic }
            NumberAnimation { target: radar; property: "opacity"; to: 0; duration: 420; easing.type: Easing.InQuad }
            NumberAnimation { target: title; property: "opacity"; to: 0; duration: 220; easing.type: Easing.InQuad }
            NumberAnimation { target: frame; property: "opacity"; to: 0; duration: 420 }
        }
        // prima l'app (main_qt la fa comparire), poi via il radar: mai un
        // istante senza niente a schermo
        ScriptAction { script: { splash.done(); splash.close() } }
    }

    Rectangle {   // cornice
        id: frame
        anchors.fill: parent
        z: 1
        color: "transparent"
        border.width: 1
        border.color: splash.c.border
    }

    Item {
        id: content
        anchors.fill: parent

        Item {
            id: radar
            readonly property real r: width / 2
            width: 250
            height: 250
            x: (parent.width - width) / 2
            y: 48
            opacity: 0

            Rectangle {   // fondo del radar, come la piastrella del logo
                anchors.fill: parent
                radius: width / 2
                color: splash.tint(splash.brandA, theme.dark ? 0.06 : 0.05)
            }
            Rectangle { x: 0; y: radar.r; width: radar.width; height: 1; color: splash.tint(splash.brandA, 0.16) }
            Rectangle { x: radar.r; y: 0; width: 1; height: radar.height; color: splash.tint(splash.brandA, 0.16) }
            Repeater {
                model: 4
                delegate: Rectangle {
                    required property int index
                    visible: index !== 0 || !theme.edition.splashLogo
                    width: radar.width * (index + 1) / 4
                    height: width
                    radius: width / 2
                    anchors.centerIn: parent
                    color: "transparent"
                    border.width: index === 3 ? 1.5 : 1
                    border.color: splash.tint(splash.brandA, index === 3 ? 0.55 : 0.24)
                }
            }

            // onda che parte dal centro a ogni giro
            Rectangle {
                id: ping
                width: radar.width
                height: width
                radius: width / 2
                anchors.centerIn: parent
                color: "transparent"
                border.width: 2
                border.color: splash.brandA
                opacity: 0
                scale: 0.04
            }

            // il raggio che gira, con la scia che sfuma
            Item {
                id: beam
                anchors.fill: parent
                Shape {
                    anchors.fill: parent
                    preferredRendererType: Shape.CurveRenderer
                    ShapePath {
                        strokeColor: "transparent"
                        fillGradient: ConicalGradient {
                            centerX: radar.r; centerY: radar.r
                            angle: 90
                            GradientStop { position: 0.0; color: splash.tint(splash.brandB, 0.5) }
                            GradientStop { position: 0.07; color: splash.tint(splash.brandA, 0.3) }
                            GradientStop { position: 0.22; color: splash.tint(splash.brandA, 0) }
                            GradientStop { position: 1.0; color: splash.tint(splash.brandA, 0) }
                        }
                        startX: radar.r; startY: radar.r
                        PathAngleArc {
                            centerX: radar.r; centerY: radar.r
                            radiusX: radar.r; radiusY: radar.r
                            startAngle: -90; sweepAngle: -80
                        }
                        PathLine { x: radar.r; y: radar.r }
                    }
                }
                Rectangle {
                    x: radar.r - 1; y: 0
                    width: 2; height: radar.r
                    radius: 1
                    gradient: Gradient {
                        GradientStop { position: 0; color: splash.brandB }
                        GradientStop { position: 1; color: splash.tint(splash.brandB, 0.15) }
                    }
                }
                // Il punto sulla circonferenza segue il raggio nello stesso thread di disegno.
                Rectangle {
                    width: 10; height: 10; radius: 5
                    x: radar.r - radius; y: -radius
                    color: splash.brandA
                }
            }

            // gli slave trovati: si accendono quando il raggio ci passa sopra.
            // d = frazione del giro in cui il raggio arriva al punto.
            // Punto: seen (spento fino al primo passaggio) × lit (0,35, poi 1 al
            // passaggio) × dot (1, poi sfuma a 0,35 fino a fine giro): a fine
            // giro lit torna 0,35 e dot torna 1, il prodotto resta 0,35.
            // Eco: gate (0, poi 1 al passaggio) × echo (sfuma in f).
            Repeater {
                model: [
                    { a: 38, r: 0.56, s: 12, secondary: true },
                    { a: 112, r: 0.8, s: 8, secondary: false },
                    { a: 198, r: 0.64, s: 9, secondary: false },
                    { a: 256, r: 0.38, s: 10, secondary: false },
                    { a: 318, r: 0.78, s: 8, secondary: true }
                ]
                delegate: Item {
                    id: blip
                    required property var modelData
                    readonly property real d: modelData.a / 360
                    readonly property real f: Math.min(0.26, 0.97 - d)
                    readonly property color col: modelData.secondary ? splash.brandB : splash.brandA
                    x: radar.r + Math.sin(modelData.a * Math.PI / 180) * modelData.r * radar.r
                    y: radar.r - Math.cos(modelData.a * Math.PI / 180) * modelData.r * radar.r

                    Item {
                        id: gate
                        opacity: 0
                        Rectangle {
                            id: echo
                            width: 44; height: 44; radius: 22
                            x: -22; y: -22
                            color: "transparent"
                            border.width: 1.5
                            border.color: blip.col
                            scale: 0.25
                        }
                    }
                    Item {
                        id: seen
                        opacity: 0
                        Item {
                            id: lit
                            opacity: 0.35
                            Rectangle {
                                id: dot
                                width: blip.modelData.s
                                height: width
                                radius: width / 2
                                x: -width / 2; y: -height / 2
                                color: blip.col
                            }
                        }
                    }

                    OpacityAnimator { target: seen; from: 0; to: 1; duration: splash.period; running: true
                                      easing.type: Easing.BezierSpline; easing.bezierCurve: splash.step(blip.d) }
                    OpacityAnimator { target: lit; from: 0.35; to: 1; duration: splash.period; loops: Animation.Infinite; running: true
                                      easing.type: Easing.BezierSpline; easing.bezierCurve: splash.step(blip.d) }
                    OpacityAnimator { target: dot; from: 1; to: 0.35; duration: splash.period; loops: Animation.Infinite; running: true
                                      easing.type: Easing.BezierSpline; easing.bezierCurve: splash.spline([[blip.d, 0], [1, 1]]) }
                    OpacityAnimator { target: gate; from: 0; to: 1; duration: splash.period; loops: Animation.Infinite; running: true
                                      easing.type: Easing.BezierSpline; easing.bezierCurve: splash.step(blip.d) }
                    OpacityAnimator { target: echo; from: 0.8; to: 0; duration: splash.period; loops: Animation.Infinite; running: true
                                      easing.type: Easing.BezierSpline; easing.bezierCurve: splash.spline([[blip.d, 0], [blip.d + blip.f, 1], [1, 1]]) }
                    ScaleAnimator { target: echo; from: 0.25; to: 1; duration: splash.period; loops: Animation.Infinite; running: true
                                    easing.type: Easing.BezierSpline; easing.bezierCurve: splash.spline([[blip.d, 0], [blip.d + blip.f, 1, "out"], [1, 1]]) }
                }
            }

            // al centro un punto, oppure il logo (voce logo_avvio dell'edizione)
            Rectangle {
                visible: !theme.edition.splashLogo
                width: 10; height: 10; radius: 5
                anchors.centerIn: parent
                color: splash.c.text
            }
            // Il solo segno del radar, senza la piastrella dell'icona Windows.
            Canvas {
                visible: theme.edition.splashLogo
                width: 208; height: 208
                anchors.centerIn: parent
                scale: 0.25
                property color ink: splash.c.accent
                property color hub: splash.c.text
                onInkChanged: requestPaint()
                onHubChanged: requestPaint()
                onPaint: {
                    const ctx = getContext("2d")
                    ctx.reset()
                    ctx.scale(canvasSize.width / 256, canvasSize.height / 256)
                    ctx.strokeStyle = ink
                    ctx.lineWidth = 17
                    ctx.beginPath()
                    ctx.arc(128, 128, 88, -0.47, 1.65 * Math.PI)
                    ctx.stroke()
                    ctx.lineWidth = 12
                    ctx.beginPath()
                    ctx.arc(128, 128, 54, Math.PI, 1.5 * Math.PI)
                    ctx.moveTo(128, 128)
                    ctx.lineTo(206, 50)
                    ctx.stroke()
                    ctx.fillStyle = ink
                    ctx.beginPath()
                    ctx.arc(206, 50, 15, 0, 2 * Math.PI)
                    ctx.fill()
                    ctx.fillStyle = hub
                    ctx.beginPath()
                    ctx.arc(128, 128, 15, 0, 2 * Math.PI)
                    ctx.fill()
                }
            }
        }

        Column {
            id: title
            anchors.horizontalCenter: parent.horizontalCenter
            y: radar.y + radar.height + 26
            spacing: 6
            opacity: 0
            Text {
                color: splash.c.text
                anchors.horizontalCenter: parent.horizontalCenter
                text: theme.edition.name
                font.pixelSize: 30
                font.weight: Font.DemiBold
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: qsTr("Versione ") + splash.version + qsTr("  ·  Modbus e BACnet/IP")
                color: splash.c.textMuted
                font.pixelSize: 13
            }
            Text {
                visible: theme.edition.splashSignature
                anchors.horizontalCenter: parent.horizontalCenter
                text: theme.edition.signature
                color: splash.c.textFaint
                font.pixelSize: 11
                font.letterSpacing: 0.5
            }
        }
    }

    // partono tutte insieme al primo fotogramma, ognuna per conto suo
    OpacityAnimator { target: radar; from: 0; to: 1; duration: 350; running: true }
    ScaleAnimator { target: radar; from: 0.9; to: 1; duration: 450; easing.type: Easing.OutCubic; running: true }
    OpacityAnimator { target: title; from: 0; to: 1; duration: 650; running: true
                      easing.type: Easing.BezierSpline; easing.bezierCurve: splash.spline([[0.3, 0], [1, 1, "out"]]) }
    RotationAnimator { target: beam; from: 0; to: 360; duration: splash.period; loops: Animation.Infinite; running: true }
    // l'onda dal centro: si allarga e sfuma nel 70% del giro, poi aspetta invisibile
    ScaleAnimator { target: ping; from: 0.04; to: 1; duration: splash.period; loops: Animation.Infinite; running: true
                    easing.type: Easing.BezierSpline; easing.bezierCurve: splash.spline([[0.7, 1, "out"], [1, 1]]) }
    OpacityAnimator { target: ping; from: 0.7; to: 0; duration: splash.period; loops: Animation.Infinite; running: true
                      easing.type: Easing.BezierSpline; easing.bezierCurve: splash.spline([[0.7, 1], [1, 1]]) }
}
