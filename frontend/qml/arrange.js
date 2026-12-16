// 7.13 (Personalizza): l'ordine delle schede (Card con cardKey) dentro il loro contenitore.
// Le schede sorelle sono i figli dello stesso genitore con un cardKey; il gruppo si riconosce
// dalle loro chiavi in ordine alfabetico, cosi' non dipende dall'ordine attuale. Gli altri figli
// del contenitore (intestazioni, testi) restano al loro posto: si spostano solo le schede.
.pragma library

function isCard(item) {
    return item && item.cardKey !== undefined && item.cardKey.length > 0
}

function siblings(card) {
    var p = card.parent, out = []
    if (!p) return out
    for (var i = 0; i < p.children.length; i++)
        if (isCard(p.children[i])) out.push(p.children[i])
    return out
}

function childIndex(card) {
    var p = card.parent
    if (!p) return -1
    for (var i = 0; i < p.children.length; i++)
        if (p.children[i] === card) return i
    return -1
}

function groupId(cards) {
    return cards.map(function(c) { return c.cardKey }).slice().sort().join("|")
}

// in un separatore trascinabile (SplitView) l'ordine non si cambia: lo tiene lui
function movable(card) {
    for (var p = card.parent, depth = 0; p && depth < 3; p = p.parent, depth++)
        if (p.resizing !== undefined && p.orientation !== undefined) return false
    return siblings(card).length > 1
}

// affiancate (stessa riga) o una sotto l'altra
function horizontal(cards) {
    var shown = cards.filter(function(c) { return c.visible })
    for (var i = 1; i < shown.length; i++)
        if (Math.abs(shown[i].y - shown[0].y) < 4 && Math.abs(shown[i].x - shown[0].x) > 4) return true
    return false
}

// mette le schede di parent nell'ordine ordered, lasciando gli altri figli dove sono
function reorder(parent, ordered) {
    var kids = [], slots = []
    for (var i = 0; i < parent.children.length; i++) {
        kids.push(parent.children[i])
        if (isCard(parent.children[i])) slots.push(i)
    }
    if (slots.length !== ordered.length) return false
    var target = kids.slice()
    for (var k = 0; k < slots.length; k++) target[slots[k]] = ordered[k]
    var first = -1
    for (var m = 0; m < kids.length; m++)
        if (kids[m] !== target[m]) { first = m; break }
    if (first < 0) return false
    // i figli si rimettono in fila: un passaggio dal contenitore sopra, poi di nuovo dentro
    var holder = parent.parent || parent
    for (var n = first; n < target.length; n++) target[n].parent = holder
    for (var q = first; q < target.length; q++) target[q].parent = parent
    return true
}

function ordered(cards, saved) {
    var out = []
    if (saved && saved.length) {
        for (var i = 0; i < saved.length; i++)
            for (var j = 0; j < cards.length; j++)
                if (cards[j].cardKey === saved[i] && out.indexOf(cards[j]) < 0) out.push(cards[j])
    }
    var rest = cards.filter(function(c) { return out.indexOf(c) < 0 })
    rest.sort(function(a, b) { return a.originalIndex - b.originalIndex })
    return out.concat(rest)
}

// l'ordine salvato (o quello d'origine, dopo un ripristino)
function apply(card, layout) {
    if (!card.parent || !movable(card)) return
    var cards = siblings(card)
    reorder(card.parent, ordered(cards, layout.groupOrder(groupId(cards))))
}

// sposta la scheda di delta posti fra le sorelle e salva l'ordine
function move(card, delta, layout) {
    var cards = siblings(card)
    var i = cards.indexOf(card), j = i + delta
    if (i < 0 || j < 0 || j >= cards.length) return
    var t = cards[i]; cards[i] = cards[j]; cards[j] = t
    layout.setGroupOrder(groupId(cards), cards.map(function(c) { return c.cardKey }))
    reorder(card.parent, cards)
}

// 7.13.1: il contenitore che si allunga per le schede allungate (ScrollPage, con setGrowth)
function growthHost(card) {
    for (var p = card.parent; p; p = p.parent)
        if (p.growthHost === true) return p
    return null
}

// 7.13.2: la vista che scorre attorno alla scheda (per lo scorrimento mentre la si allunga)
function scroller(card) {
    for (var p = card.parent; p; p = p.parent)
        if (p.contentY !== undefined && p.flickableDirection !== undefined) return p
    return null
}
