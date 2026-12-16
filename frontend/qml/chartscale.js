// 7.13.2: la scala verticale dei grafici (TimeChart, LiveChart).
// Con `stepped` (punti a stati: binari, multistato, bobine) la scala va sugli interi, un binario
// sempre da 0 a 1, e le righe della griglia stanno sugli interi (fino a 9 stati).
// margin: lo spazio sopra e sotto, in frazione dell'intervallo.
// 7.14.2: le righe della griglia stanno su numeri tondi (passo 1, 2 o 5 per una potenza di 10:
// 21 · 21,5 · 22 e non 20,63 · 21,5 · 22,37), circa `ticks` intervalli e almeno due righe;
// timeTicks fa lo stesso per il tempo (10:00 · 10:15 · 10:30).
.pragma library

// il passo tondo (1, 2 o 5 per una potenza di 10) non piu' piccolo di raw
function niceStep(raw) {
    var mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10))
    var norm = raw / mag
    return (norm <= 1.000001 ? 1 : norm <= 2.000001 ? 2 : norm <= 5.000001 ? 5 : 10) * mag
}

// il passo tondo appena piu' piccolo (5 -> 2 -> 1 -> 0,5)
function smallerStep(step) {
    var mag = Math.pow(10, Math.floor(Math.log(step) / Math.LN10 + 1e-9))
    var norm = Math.round(step / mag)
    return norm >= 5 ? 2 * mag : norm >= 2 ? mag : mag / 2
}

// quanti decimali servono per scrivere i multipli di step
function decimalsOf(step) {
    return Math.max(0, Math.min(10, -Math.floor(Math.log(step) / Math.LN10 + 1e-9)))
}

// i multipli di step fra lo e hi, arrotondati (0,1 * 3 = 0,3 e non 0,30000000000000004)
function grid(lo, hi, step, decimals) {
    var values = []
    var first = Math.ceil(lo / step - 1e-9), last = Math.floor(hi / step + 1e-9)
    for (var k = first; k <= last && values.length < 60; k++)
        values.push(Number((k * step).toFixed(decimals)))
    return values
}

function range(lo, hi, stepped, margin, ticks) {
    if (stepped) {
        lo = Math.floor(lo); hi = Math.ceil(hi)
        if (lo >= 0 && hi <= 1) { lo = 0; hi = 1 }
    }
    if (lo === hi) { lo -= 1; hi += 1 }
    var values = []
    if (stepped && hi - lo <= 8)
        for (var v = lo; v <= hi; v++) values.push(v)
    var m = (hi - lo) * margin
    var out = { lo: lo - m, hi: hi + m, whole: values.length > 0, values: values, decimals: 0 }
    if (!out.whole) {
        var step = niceStep((out.hi - out.lo) / Math.max(1, ticks))
        if (stepped) step = Math.max(1, step)
        for (var tries = 0; tries < 6; tries++) {
            out.decimals = decimalsOf(step)
            out.values = grid(out.lo, out.hi, step, out.decimals)
            if (out.values.length >= 2 || (stepped && step <= 1)) break
            step = smallerStep(step)
        }
    }
    return out
}

// l'etichetta di una riga della griglia: i decimali del passo, l'esponente per valori enormi o minuscoli
function text(v, scale) {
    var a = Math.abs(v)
    if (a !== 0 && (a >= 1e6 || a < 1e-3)) return v.toExponential(1)
    return v.toFixed(scale.decimals)
}

// passi del tempo, in secondi: da 1 s a una settimana
var TIME_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800,
                  3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800]

// le righe del tempo fra t0 e t1 (secondi dal 1970): circa `count` intervalli, su orari tondi
// dell'ora locale (le 10:00 di qui, non di Greenwich)
function timeTicks(t0, t1, count) {
    if (!(t1 > t0)) return { step: 0, values: [] }
    var raw = (t1 - t0) / Math.max(1, count)
    var step = TIME_STEPS[TIME_STEPS.length - 1]
    for (var i = 0; i < TIME_STEPS.length; i++)
        if (TIME_STEPS[i] >= raw) { step = TIME_STEPS[i]; break }
    var off = -new Date(t0 * 1000).getTimezoneOffset() * 60
    var values = []
    for (var t = Math.ceil((t0 + off) / step) * step - off; t <= t1 + 1e-6 && values.length < 60; t += step)
        values.push(t)
    return { step: step, values: values }
}

function pad(n) { return (n < 10 ? "0" : "") + n }

// l'etichetta di un orario: con passo di giorni o a mezzanotte la data, sotto il minuto i secondi
function timeText(t, step) {
    var d = new Date(t * 1000)
    var date = pad(d.getDate()) + "/" + pad(d.getMonth() + 1)
    var hm = pad(d.getHours()) + ":" + pad(d.getMinutes())
    if (step >= 86400) return date
    if (step >= 3600 && d.getHours() === 0 && d.getMinutes() === 0) return date
    if (step < 60) return hm + ":" + pad(d.getSeconds())
    return hm
}
