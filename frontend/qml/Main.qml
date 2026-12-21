import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

ApplicationWindow {
    id: win
    visible: true
    width: 1440
    height: 900
    // 600 e non 720: su un portatile 1366x768 restano ~690 px utili. Le pagine
    // scorrono (ScrollPage), quindi anche una finestra bassa resta usabile.
    // 7.18.1: l'impaginazione e' pensata per 1180x600 punti; con lo zoom la finestra minima
    // si ingrandisce con lei
    minimumWidth: Math.round(1180 * zoom)
    minimumHeight: Math.round(600 * zoom)
    title: theme.edition.name + " " + backend.version
    color: theme.c.bg
    font.family: theme.sans
    font.pixelSize: 13

    property int page: 0
    // 7.18.2 (BS-02): con l'elenco del Monitor o la mappa non salvati la finestra chiede prima di
    // chiudersi (Salva, Chiudi senza salvare, Annulla); `closeConfirmed` dopo la risposta
    property bool closeConfirmed: false
    onClosing: function(close) {
        if (closeConfirmed || backend.unsavedDocuments.length === 0) { closeDetached(); return }
        close.accepted = false
        unsavedDialog.ask(function() { win.closeConfirmed = true; win.close() })
    }
    // lo stesso prima di un comando che chiude l'app (Aggiorna e riavvia, Riavvia come
    // amministratore). In Qt 6 quit() chiede di nuovo alle finestre di chiudersi, e senza
    // `closeConfirmed` la domanda tornerebbe e l'app non uscirebbe piu'. Revisione 7.18.4:
    // `closeConfirmed` si mette solo quando l'uscita e' decisa davvero (`exitDecided`); prima si
    // metteva alla risposta e, se l'aggiornamento non partiva, la chiusura dopo perdeva il lavoro
    // senza domanda
    function guardUnsaved(fn, label) {
        if (backend.unsavedDocuments.length === 0) { if (fn) fn() }
        else unsavedDialog.ask(function() { if (fn) fn() }, label)
    }
    Connections {
        target: backend
        function onExitDecided() { win.closeConfirmed = true }
    }
    Connections {
        target: backend.network.capture
        function onExitDecided() { win.closeConfirmed = true }
    }
    readonly property var modbusPages: [
        { key: "scan", page: 1, title: qsTr("Scansione"), icon: "" },
        { key: "reader", page: 2, title: qsTr("Lettura registri"), icon: "" },
        { key: "monitor", page: 3, title: qsTr("Monitor"), icon: "" },
        { key: "server", page: 4, title: qsTr("Server"), icon: "" },
        { key: "bus", page: 5, title: qsTr("Traffico bus"), icon: "" },
        { key: "sniffer", page: win.pageSniffer, title: qsTr("Ascolto bus"), icon: "\ue310",
          badge: backend.sniffer.running ? "REC" : "", badgeTone: "danger" },
        { key: "mbexplore", page: 6, title: qsTr("Esplora dispositivo"), icon: "\ue2db" },
        { key: "diagnosis", page: 7, title: qsTr("Diagnosi linea"), icon: "\uf1a2" }
    ]
    // La pagina 0 è globale; le pagine Modbus occupano gli indici 1..7. L'8 era l'Assistente (7.18,
    // tolto nella 7.25): il posto resta vuoto, cosi' gli indici delle pagine dopo non cambiano.
    // 7.0-beta4: da 10 a 6 pagine. Dispositivi, oggetti, registri, orari e file
    // stanno tutti in Esplora, in un albero.
    readonly property int bacnetOffset: 9
    readonly property var bacnetPages: [
        { key: "bnexplore", title: qsTr("Esplora"), icon: "\ue97a" },
        { key: "cov", title: qsTr("Monitor COV"), icon: "\ue7f7", badge: bacnet.covActive > 0 ? String(bacnet.covActive) : "", badgeTone: "info" },
        { key: "alarms", title: qsTr("Allarmi"), icon: "\ue7f4", badge: (bacnet.unackedCount + bacnet.unreadNotifications) > 0 ? String(bacnet.unackedCount + bacnet.unreadNotifications) : "" },
        { key: "tools", title: qsTr("Strumenti"), icon: "\ue869" },
        { key: "traffic", title: qsTr("Traffico"), icon: "\ue915", badge: bacnet.trafficOn ? "REC" : "", badgeTone: "danger" },
        { key: "sim", title: qsTr("Simulatore"), icon: "\ue30d", badge: bacnet.simActive > 0 ? String(bacnet.simActive) : "", badgeTone: "success" }
    ]
    readonly property int pageBacnetExplore: bacnetOffset
    readonly property int pageBacnetCov: bacnetOffset + 1
    readonly property int pageBacnetAlarms: bacnetOffset + 2
    readonly property int pageBacnetTools: bacnetOffset + 3
    // 7.33: la vista scelta in Strumenti BACnet (Ricerca e reti, BBMD, Controllo, Scritture)
    property string bacnetToolsTab: "search"
    function openBacnetTools(tab) { bacnetToolsTab = tab; go(pageBacnetTools) }
    readonly property int pageBacnetTraffic: bacnetOffset + 4
    readonly property int pageBacnetSim: bacnetOffset + 5
    // apre un dispositivo o un oggetto in Esplora (dalle altre pagine)
    function showInExplorer(instance, key) { go(pageBacnetExplore); bacnet.revealObject(instance, key || "") }
    property string section: "modbus"
    readonly property int networkOffset: 15
    // 7.4: la Cattura fra lo scanner e l'attività dell'app
    readonly property int pageCapture: networkOffset + 1
    readonly property int pageActivity: networkOffset + 2
    // 7.19: l'ordine nella barra e' indipendente dagli indici delle pagine gia' esistenti.
    // Ascolto bus e' dopo Traffico bus nel menu; le destinazioni precedenti restano stabili.
    readonly property int pageSniffer: networkOffset + networkPages.length
    readonly property int lastPageIndex: pageSniffer
    function showPackets(ip) { go(pageCapture); capturePage.item.showHost(ip) }
    readonly property var networkPages: [
        { key: "scanner", title: qsTr("Scanner IP"), icon: "\ue8b6" },
        { key: "capture", title: qsTr("Cattura"), icon: "\ue1b8", badge: backend.network.capture.running ? "REC" : "", badgeTone: "danger" },
        { key: "activity", title: qsTr("Attività"), icon: "\ue915" }
    ]
    readonly property var pages: section === "network" ? networkPages : section === "bacnet" ? bacnetPages : modbusPages
    readonly property int offset: section === "network" ? networkOffset : section === "bacnet" ? bacnetOffset : 1

    // --- 7.13: Personalizza. Le pagine della sezione nell'ordine scelto, con local (il posto
    // d'origine, per go) e hidden; nella barra solo quelle visibili, tutte mentre si modifica.
    readonly property var lay: backend.layout || noLayout
    QtObject {
        id: noLayout
        readonly property bool editing: false
        readonly property bool customized: false
        readonly property bool sidebarAuto: false
        readonly property int revision: 0
        function setSidebarAuto(on) {}
        function pageOrder(s) { return [] }
        function hiddenPages(s) { return [] }
        function setEditing(on) {}
        function setPageOrder(s, k) {}
        function setPageHidden(s, k, h) {}
        function resetPage(k) {}
        function resetSection(s) {}
        function resetAll() {}
    }
    function arranged(sectionKey, list) {
        var order = (lay.revision, lay.pageOrder(sectionKey)), hidden = lay.hiddenPages(sectionKey)
        var off = sectionOffset(sectionKey)
        var items = list.map(function(p, i) {
            var local = p.page === undefined ? i : p.page - 1
            return Object.assign({}, p, {
                local: local, initialOrder: i, hidden: hidden.indexOf(p.key) >= 0, detached: isDetached(off + local)
            })
        })
        function rank(item) { var r = order.indexOf(item.key); return r < 0 ? 1000 + item.initialOrder : r }
        items.sort(function(a, b) { return rank(a) - rank(b) })
        var shownAt = 0
        items.forEach(function(item) { item.position = item.hidden ? -1 : shownAt++ })
        return items
    }
    readonly property var arrangedPages: arranged(section, pages)
    readonly property var visiblePages: arrangedPages.filter(function(p) { return !p.hidden })
    readonly property var sidebarPages: lay.editing ? arrangedPages : visiblePages
    // la chiave della pagina aperta (per Ripristina la pagina); in Esplora BACnet anche gli
    // orari e i registri che ci stanno dentro
    readonly property string pageKey: keyOf(page)
    // 7.22: sezione, voce della barra (titolo, icona) e chiave di qualsiasi pagina
    function sectionOf(i) {
        return i === 0 ? "" : i === pageSniffer ? "modbus" : i >= networkOffset ? "network" : i >= bacnetOffset ? "bacnet" : "modbus"
    }
    function sectionPages(s) { return s === "network" ? networkPages : s === "bacnet" ? bacnetPages : modbusPages }
    function sectionOffset(s) { return s === "network" ? networkOffset : s === "bacnet" ? bacnetOffset : 1 }
    function pageEntry(i) {
        if (i === 0) return { key: "overview", title: qsTr("Panoramica"), icon: "" }
        var s = sectionOf(i)
        if (s === "modbus") return modbusPages.find(function(p) { return p.page === i }) || {}
        return sectionPages(s)[i - sectionOffset(s)] || {}
    }
    function sectionLabel(s) { return s === "network" ? qsTr("Rete") : s === "bacnet" ? qsTr("BACnet") : qsTr("Modbus") }
    function keyOf(i) { return pageEntry(i).key || "" }
    function titleOf(i) { return pageEntry(i).title || "" }
    function indexOfKey(key) {
        for (var i = 0; i <= lastPageIndex; i++) if (keyOf(i) === key) return i
        return -1
    }
    function resetCurrentPage() {
        var keys = pageKey === "bnexplore" ? ["bnexplore", "schedule", "trend"] : [pageKey]
        keys.forEach(function(k) { lay.resetPage(k) })
        lay.resetSection(section)
    }
    function movePage(index, delta) {
        var items = arrangedPages.slice(), j = index + delta
        if (index < 0 || j < 0 || j >= items.length) return
        var t = items[index]; items[index] = items[j]; items[j] = t
        lay.setPageOrder(section, items.map(function(p) { return p.key }))
    }
    function togglePage(index) {
        var item = arrangedPages[index]
        if (!item) return
        if (!item.hidden && visiblePages.length <= 1) {
            toast.show(qsTr("Almeno una pagina della sezione resta nella barra"))
            return
        }
        lay.setPageHidden(section, item.key, !item.hidden)
    }
    function askResetAll() {
        resetConfirm.ask(qsTr("Ripristinare pagine e schede come in origine?"),
                         qsTr("Tornano tutte le pagine nella barra e tutte le schede, nell'ordine e nella forma di partenza, in tutte le sezioni."),
                         qsTr("Ripristina"), function() { lay.resetAll() })
    }
    property var lastPage: ({ "modbus": 1, "bacnet": 9, "network": 15 })
    // 7.13.1: le pagine si costruiscono in sottofondo dopo l'apertura (la finestra c'e' subito:
    // prima le 17 pagine insieme tenevano ferma l'apertura un secondo e mezzo); la prima volta
    // che se ne apre una non ancora pronta, la si finisce subito
    // le pagine costruite dai Loader vedono le loro proprieta' prima degli id di questa finestra
    property alias toastPopup: toast
    property var visited: ({ "0": true })
    function markVisited(i) {
        if (visited[i]) return
        var v = Object.assign({}, visited)
        v[i] = true
        visited = v
    }
    onPageChanged: markVisited(page)
    // il lavoro comincia dopo il primo fotogramma della finestra: partendo subito, al primo avvio
    // a freddo (runner della build) il primo fotogramma arrivava oltre i 2 s che main_qt.py
    // aspetta sotto il radar. Se il fotogramma non arriva si parte comunque dopo 3 s.
    property bool pagesStarted: false
    Connections {
        target: win
        enabled: !win.pagesStarted
        function onFrameSwapped() { win.pagesStarted = true }    // dal thread di disegno, in coda
    }
    Timer { interval: 3000; running: !win.pagesStarted; onTriggered: win.pagesStarted = true }
    component LazyPage: Loader {
        property int pageIndex: -1
        anchors.fill: parent
        active: win.pagesStarted || !!win.visited[pageIndex]
        asynchronous: !win.visited[pageIndex]
    }
    // 7.22: il posto di una pagina nella StackLayout. La pagina sta in `host`, che si sposta
    // nella finestra staccata e torna qui; il posto resta (gli indici della StackLayout non
    // cambiano) e, mentre la pagina e' fuori, dice dove e' andata
    component PageSlot: Item {
        id: slot
        property int pageIndex: -1
        default property alias content: host.data
        property alias hostItem: host
        readonly property bool away: win.isDetached(pageIndex)
        Item {
            id: host
            objectName: "pageHost"
            readonly property int pageIndex: slot.pageIndex
            anchors.fill: parent
        }
        Component.onCompleted: {
            win.slots[pageIndex] = slot
            for (var i = 0; i < host.children.length; i++) host.children[i].anchors.fill = host
        }
        ColumnLayout {
            objectName: "detachedPlaceholder"
            visible: slot.away
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 520)
            spacing: 6
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: qsTr("%1 è in un'altra finestra").arg(win.titleOf(slot.pageIndex))
                color: theme.c.textMuted
                font.pixelSize: 15
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: qsTr("Chiudendo quella finestra la pagina torna qui.")
                color: theme.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 10
                spacing: 8
                AppButton {
                    objectName: "placeholderShow"
                    variant: "primary"; iconName: ""
                    text: qsTr("Mostra la finestra")
                    onClicked: win.showDetached(slot.pageIndex)
                }
                AppButton {
                    objectName: "placeholderReturn"
                    variant: "secondary"; iconName: ""
                    text: qsTr("Riporta qui")
                    onClicked: win.attach(slot.pageIndex)
                }
            }
        }
    }
    // 7.22: una pagina staccata si apre nella sua finestra (portata davanti), la principale
    // resta dov'e'
    function go(i) {
        if (i < 0 || i > lastPageIndex || !slots[i]) return
        if (isDetached(i)) { showDetached(i); return }
        goMain(i)
    }
    function goMain(i) {
        if (i < 0 || i > lastPageIndex || !slots[i]) return
        markVisited(i)
        page = i
        if (i === 0) return
        var s = i === pageSniffer ? "modbus" : i >= networkOffset ? "network" : i >= bacnetOffset ? "bacnet" : "modbus"
        if (s !== section) { section = s; backend.setSetting("app/section", s) }
        lastPage[s] = i
    }
    // Alt+1..9, Alt+0 e la barra laterale: pagina n della sezione aperta
    function goLocal(i) { if (i >= 0 && i < visiblePages.length) go(offset + visiblePages[i].local) }
    function modbusShortcut(key) {
        if (section !== "modbus") return ""
        var i = visiblePages.findIndex(function(p) { return p.key === key })
        return i >= 0 && i < 10 ? "Alt+" + ((i + 1) % 10) : ""
    }
    function switchSection(s) {
        if (lastPage[s] === undefined) return
        // la sezione si apre nella finestra principale: se l'ultima pagina aperta e' staccata, la
        // prima della sezione che e' rimasta qui (se sono tutte fuori, il posto vuoto)
        var target = lastPage[s]
        if (isDetached(target)) {
            var off = sectionOffset(s)
            var free = arranged(s, sectionPages(s)).filter(function(p) { return !p.hidden && !p.detached })[0]
            if (free) target = off + free.local
        }
        goMain(target)
    }

    // --- 7.22: pagine in una finestra a parte. La pagina (ScrollPage e Loader, gia' costruita
    // o costruita subito) si sposta nella finestra staccata (DetachedWindow.qml) e torna al suo
    // posto quando questa si chiude; al posto suo resta una riga con "Mostra la finestra" e
    // "Riporta qui". Pagine e posizioni si ricordano (ui/detachedPages) e si riaprono all'avvio.
    property var slots: ({})                 // indice -> PageSlot (registrato da ognuno)
    property var detachedWindows: ({})       // indice -> DetachedWindow
    property int detachedRev: 0              // cresce a ogni stacco o ritorno (per i binding)
    property bool quitting: false            // l'app si chiude: le finestre staccate restano ricordate
    readonly property var detachedPages: {
        var list = []
        for (var k in detachedWindows) if (detachedWindows[k]) list.push(Number(k))
        return (detachedRev, list.sort(function(a, b) { return a - b }))
    }
    function isDetached(i) { return detachedRev >= 0 && !!detachedWindows[i] }
    function windowOf(i) { return detachedRev >= 0 ? detachedWindows[i] || null : null }
    Component { id: detachedComponent; DetachedWindow {} }
    function detach(i, geometry) {
        if (i < 0 || i > lastPageIndex || !slots[i]) return null
        if (isDetached(i)) { showDetached(i); return detachedWindows[i] }
        markVisited(i)                       // la pagina si costruisce adesso, se non c'e' ancora
        var entry = pageEntry(i)
        var g = fitGeometry(geometry)
        var w = detachedComponent.createObject(win, {
            main: win, pageIndex: i, pageKey: entry.key || "", section: sectionOf(i),
            x: g.x, y: g.y, width: g.w, height: g.h
        })
        if (!w) return null
        slots[i].hostItem.parent = w.slot
        var map = Object.assign({}, detachedWindows)
        map[i] = w
        detachedWindows = map
        detachedRev++
        w.geometryMoved.connect(saveDetachedSoon)
        w.bringToFront()
        saveDetached()
        return w
    }
    function attach(i, closing) {
        var w = windowOf(i)
        if (!w) return
        if (slots[i]) slots[i].hostItem.parent = slots[i]
        var map = Object.assign({}, detachedWindows)
        delete map[i]
        detachedWindows = map
        detachedRev++
        saveDetached()
        w.geometryMoved.disconnect(saveDetachedSoon)
        if (!closing) w.close()             // dalla X la finestra si sta gia' chiudendo
        w.destroy()
    }
    function attachAll() { detachedPages.forEach(function(i) { attach(i) }) }
    function showDetached(i) { var w = windowOf(i); if (w) w.bringToFront() }
    function showMain() {
        if (win.visibility === Window.Minimized) win.showNormal()
        win.raise()
        win.requestActivate()
    }
    // chiusa dalla persona: la pagina torna; chiusa perche' l'app esce: resta ricordata
    function detachedClosing(w) {
        if (quitting || closeConfirmed) return
        if (windowOf(w.pageIndex) === w) attach(w.pageIndex, true)
    }
    function closeDetached() {
        quitting = true
        saveDetached()
        detachedPages.forEach(function(i) { var w = windowOf(i); if (w) w.close() })
    }
    // la finestra nuova accanto alla principale, o dove era, se e' ancora su uno schermo
    function fitGeometry(g) {
        var minW = Math.round(880 * zoom), minH = Math.round(480 * zoom)
        var r = g && g.w > 0 && g.h > 0 ? { x: g.x, y: g.y, w: Math.max(minW, g.w), h: Math.max(minH, g.h) }
              : { x: win.x + 60 + 30 * detachedPages.length, y: win.y + 60 + 30 * detachedPages.length,
                  w: Math.max(minW, Math.min(1100, win.width - 120)), h: Math.max(minH, Math.min(760, win.height - 120)) }
        var screens = Qt.application.screens, onScreen = screens.length === 0
        for (var s = 0; s < screens.length; s++) {
            var sc = screens[s]
            // almeno 120x60 px della barra del titolo dentro uno schermo
            if (r.x + r.w - 120 >= sc.virtualX && r.x + 120 <= sc.virtualX + sc.width
                    && r.y >= sc.virtualY - 10 && r.y + 60 <= sc.virtualY + sc.height) { onScreen = true; break }
        }
        if (!onScreen) { r.x = win.x + 60; r.y = win.y + 60 }
        return r
    }
    function saveDetached() {
        var list = detachedPages.map(function(i) {
            var w = detachedWindows[i]
            return { key: keyOf(i), x: w.x, y: w.y, w: w.width, h: w.height }
        })
        backend.setSetting("ui/detachedPages", JSON.stringify(list))
    }
    Timer { id: saveDetachedTimer; interval: 400; onTriggered: if (!win.quitting) win.saveDetached() }
    function saveDetachedSoon() { saveDetachedTimer.restart() }
    property bool detachedRestored: false
    function restoreDetached() {
        if (detachedRestored) return
        detachedRestored = true
        var list = []
        try { list = JSON.parse(backend.setting("ui/detachedPages") || "[]") } catch (e) { list = [] }
        if (!Array.isArray(list)) return
        list.forEach(function(d) {
            var i = indexOfKey(d && d.key)
            if (i >= 0) detach(i, d)
        })
        if (isDetached(page)) switchSection(section)
        showMain()
    }
    // dopo il radar e la comparsa della finestra (mai finestre staccate sopra il radar)
    readonly property bool readyForDetached: pagesStarted && visible && curtain === 0
    onReadyForDetachedChanged: if (readyForDetached) restoreDetached()
    function detachCurrent() {
        if (isDetached(page)) showDetached(page)
        else detach(page)
    }
    // le funzioni che servono alle finestre staccate
    function toastAt(i) { var w = windowOf(i); return w ? w.toast : toast }
    function activeToast() {
        for (var i = 0; i < detachedPages.length; i++) {
            var w = detachedWindows[detachedPages[i]]
            if (w && w.active) return w.toast
        }
        return toast
    }
    function openPaletteHere() { showMain(); cmdPalette.open() }
    function openFieldTools() {
        fieldLoader.active = true
        if (fieldLoader.item) fieldLoader.item.open()
    }
    Loader { id: fieldLoader; active: false; source: "FieldTools.qml" }
    Shortcut { sequence: "Ctrl+Shift+T"; onActivated: win.openFieldTools() }
    function openAbout() { aboutDialog.open() }
    function focusExplorerSearch() { if (bacnetExplorerPage.item) bacnetExplorerPage.item.focusSearch() }
    function sectionStatus(s) {
        if (s === "modbus") return { text: connBar.statusText, tone: connBar.statusTone, pulse: connBar.statusPulse }
        if (s === "bacnet") return { text: bacnetBar.statusText, tone: bacnetBar.statusTone, pulse: bacnetBar.statusPulse }
        return null
    }
    function sectionError(s) {
        if (s === "modbus") return backend.connectionError.length > 0 && !backend.connected ? backend.connectionError : ""
        if (s === "bacnet") return bacnet.error.length > 0 && !bacnet.running ? bacnet.error : ""
        return ""
    }
    Component.onCompleted: {
        var saved = backend.setting("app/section")
        if (saved === "bacnet" || saved === "network") section = saved
        var savedZoom = parseFloat(backend.setting("ui/zoom"))      // in INI torna come testo
        if (!isNaN(savedZoom)) zoomChoice = savedZoom
        zoom = fitZoom(zoomChoice)
        zoomOverlay()
    }

    // --- 7.18.1: zoom dell'interfaccia (Ctrl+ / Ctrl-), per i testi piu' grandi sui portatili.
    // Tutto il contenuto (e l'Overlay dei popup) si disegna in scala: le pagine restano
    // impaginate per una finestra di (larghezza / zoom) punti, quindi a ogni zoom valgono le
    // stesse regole della finestra minima 1180x600.
    property real zoom: 1
    readonly property var zoomSteps: [0.9, 1.0, 1.1, 1.25, 1.4, 1.5]
    // lo schermo deve contenere la finestra minima ingrandita (80 px per la barra di Windows)
    property real maxZoom: Math.max(1, Math.min(1.5, Screen.width / 1180, (Screen.height - 80) / 600))
    // lo zoom scelto (salvato); quello in uso e' il gradino piu' vicino che lo schermo permette
    property real zoomChoice: 1
    function fitZoom(z) {
        var best = zoomSteps[0]
        for (var i = 0; i < zoomSteps.length; i++)
            if (zoomSteps[i] <= Math.min(z, maxZoom) + 0.001) best = zoomSteps[i]
        return best
    }
    function zoomText(z) { return Math.round(z * 100) + "%" }
    function setZoom(z) {
        zoomChoice = z
        zoom = fitZoom(z)
        backend.setSetting("ui/zoom", zoom)
        toast.show(qsTr("Zoom %1").arg(zoomText(zoom)))
    }
    function zoomIn() {
        var next = zoomSteps.filter(function(s) { return s > zoom + 0.001 })[0]
        if (next === undefined) toast.show(qsTr("Zoom massimo: %1").arg(zoomText(zoom)), "warning")
        else if (next > maxZoom + 0.001) toast.show(qsTr("Zoom massimo per questo schermo: %1").arg(zoomText(zoom)), "warning")
        else setZoom(next)
    }
    function zoomOut() {
        var lower = zoomSteps.filter(function(s) { return s < zoom - 0.001 })
        if (!lower.length) toast.show(qsTr("Zoom minimo: %1").arg(zoomText(zoom)), "warning")
        else setZoom(lower[lower.length - 1])
    }
    // spostata su uno schermo piu' piccolo (o piu' grande) la finestra torna allo zoom possibile
    onMaxZoomChanged: zoom = fitZoom(zoomChoice)
    // i popup (dialoghi, menu, suggerimenti) stanno nell'Overlay: stessa scala del contenuto.
    // L'Overlay si rimette alla grandezza della finestra a ogni ridimensionamento (anche dopo
    // il segnale della finestra): quando succede, la sua misura si riapplica subito.
    readonly property Item popupLayer: Overlay.overlay       // qui l'Overlay e' quello della finestra
    function zoomOverlay() {
        var o = popupLayer
        if (!o || !o.parent) return
        o.transformOrigin = Item.TopLeft
        o.scale = zoom
        var w = o.parent.width / zoom, h = o.parent.height / zoom
        if (o.width !== w) o.width = w
        if (o.height !== h) o.height = h
    }
    onZoomChanged: zoomOverlay()
    Connections {
        target: win.popupLayer
        function onWidthChanged() { win.zoomOverlay() }
        function onHeightChanged() { win.zoomOverlay() }
    }
    Shortcut { sequences: [StandardKey.ZoomIn, "Ctrl+="]; onActivated: win.zoomIn() }
    Shortcut { sequences: [StandardKey.ZoomOut]; onActivated: win.zoomOut() }

    Shortcut { sequences: ["Alt+1"]; onActivated: win.goLocal(0) }
    Shortcut { sequences: ["Alt+2"]; onActivated: win.goLocal(1) }
    Shortcut { sequences: ["Alt+3"]; onActivated: win.goLocal(2) }
    Shortcut { sequences: ["Alt+4"]; onActivated: win.goLocal(3) }
    Shortcut { sequences: ["Alt+5"]; onActivated: win.goLocal(4) }
    Shortcut { sequences: ["Alt+6"]; onActivated: win.goLocal(5) }
    Shortcut { sequences: ["Alt+7"]; onActivated: win.goLocal(6) }
    Shortcut { sequences: ["Alt+8"]; onActivated: win.goLocal(7) }
    Shortcut { sequences: ["Alt+9"]; onActivated: win.goLocal(8) }
    Shortcut { sequences: ["Alt+0"]; onActivated: win.goLocal(9) }
    // Panoramica globale e sezioni
    Shortcut { sequence: "Ctrl+0"; onActivated: win.go(0) }
    Shortcut { sequence: "Ctrl+1"; onActivated: win.switchSection("modbus") }
    Shortcut { sequence: "Ctrl+2"; onActivated: win.switchSection("bacnet") }
    Shortcut { sequence: "Ctrl+3"; onActivated: win.switchSection("network") }
    Shortcut { sequence: "F5"; onActivated: { win.go(2); backend.readOnce() } }
    // 7.18.1: nella Lettura registri il blocco prima e dopo (stessa quantita')
    Shortcut { sequence: StandardKey.MoveToPreviousPage; enabled: win.page === 2 && !win.isDetached(2); onActivated: backend.stepReaderBlock(-1) }
    Shortcut { sequence: StandardKey.MoveToNextPage; enabled: win.page === 2 && !win.isDetached(2); onActivated: backend.stepReaderBlock(1) }
    // 7.22: la pagina aperta in una finestra a parte (o, se e' gia' fuori, la sua finestra davanti)
    Shortcut { sequence: "Ctrl+Shift+N"; onActivated: win.detachCurrent() }
    Shortcut { sequence: "Ctrl+L"; onActivated: logPanel.expanded = !logPanel.expanded }
    Shortcut { sequences: ["Ctrl+K", "Ctrl+P"]; onActivated: cmdPalette.open() }
    Shortcut { sequence: "F1"; onActivated: aboutDialog.open() }
    Shortcut { sequence: "Ctrl+D"; onActivated: theme.toggle() }
    Shortcut { sequence: "Escape"; enabled: win.lay.editing; onActivated: win.lay.setEditing(false) }
    // 7.0-beta4: Ctrl+F in Esplora porta alla ricerca nell'albero
    Shortcut {
        sequence: "Ctrl+F"
        enabled: win.page === win.pageBacnetExplore && !win.isDetached(win.pageBacnetExplore)
        onActivated: bacnetExplorerPage.item.focusSearch()
    }

    // La barra superiore continua la sfumatura della barra laterale.
    Rectangle {
        anchors.fill: parent
        gradient: sidebar.navigationGradient

        // Gli altri tre angoli restano fuori dalla finestra anche con lo zoom.
        Rectangle {
            objectName: "workspaceBackground"
            x: sideSlot.width * win.zoom
            y: (connBar.visible ? connBar.height : bacnetBar.visible ? bacnetBar.height
                : networkBar.visible ? networkBar.height : 0) * win.zoom
            width: parent.width - x + radius
            height: parent.height - y + radius
            radius: 26 * win.zoom
            color: theme.c.bg
        }
    }

    // 7.18.1: zoom. Il contenuto e' grande (finestra / zoom) e si disegna in scala dall'angolo
    // in alto a sinistra: riempie la finestra e si impagina come in una finestra piu' piccola
    RowLayout {
        id: zoomRoot
        objectName: "zoomRoot"
        width: parent.width / win.zoom
        height: parent.height / win.zoom
        scale: win.zoom
        transformOrigin: Item.TopLeft
        spacing: 0

        // 7.17.1: il posto della barra laterale. Fissa occupa tutta la sua larghezza; a comparsa solo
        // la striscia delle icone, e aperta si allarga sopra la pagina (z), che non si sposta.
        Item {
            id: sideSlot
            objectName: "sideSlot"
            Layout.fillHeight: true
            Layout.preferredWidth: sidebar.docked ? sidebar.implicitWidth : sidebar.railWidth
            z: 5
            Sidebar {
                id: sidebar
                objectName: "sidebar"
                height: parent.height
                width: implicitWidth
                availableWindowWidth: zoomRoot.width
                Behavior on width { enabled: sidebar.autoHide && !theme.reduceMotion; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                autoHide: win.lay.sidebarAuto
                onToggleAutoHide: win.lay.setSidebarAuto(!win.lay.sidebarAuto)
                current: win.page === 0 ? -1 : win.page - win.offset
                overviewActive: win.page === 0
                onOpenOverview: win.go(0)
                pages: win.sidebarPages
                editing: win.lay.editing
                section: win.section
                onNavigate: function(i) { var item = win.sidebarPages[i]; if (item) win.go(win.offset + item.local) }
                onMovePage: function(i, delta) { win.movePage(i, delta) }
                onTogglePage: function(i) { win.togglePage(i) }
                onCustomize: win.lay.setEditing(!win.lay.editing)
                onSectionPicked: function(s) { win.switchSection(s) }
                onOpenPalette: cmdPalette.open()
                onOpenAbout: aboutDialog.open()
                overviewDetached: win.isDetached(0)
                function pageAt(i) { var item = win.sidebarPages[i]; return i < 0 ? 0 : item ? win.offset + item.local : -1 }
                onOpenPageWindow: function(i) { var p = pageAt(i); if (win.isDetached(p)) win.showDetached(p); else win.detach(p) }
                onReturnPage: function(i) { win.attach(pageAt(i)) }
            }
            // aperta sopra la pagina: un'ombra sul bordo destro la stacca dal contenuto
            Rectangle {
                visible: sidebar.overlay
                x: sidebar.width
                width: 14
                height: parent.height
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: theme.dark ? "#55000000" : "#26000000" }
                    GradientStop { position: 1; color: "transparent" }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            ConnectionBar { id: connBar; Layout.fillWidth: true; visible: win.page !== 0 && win.section === "modbus" }
            BacnetBar { id: bacnetBar; Layout.fillWidth: true; visible: win.page !== 0 && win.section === "bacnet" }
            NetworkBar { id: networkBar; Layout.fillWidth: true; visible: win.page !== 0 && win.section === "network" }

            ErrorStrip {
                objectName: "bacnetErrorBar"
                visible: win.page !== 0 && win.section === "bacnet" && bacnet.error.length > 0 && !bacnet.running
                message: bacnet.error
            }
            ErrorStrip {
                objectName: "modbusErrorBar"
                visible: win.page !== 0 && win.section === "modbus" && backend.connectionError.length > 0 && !backend.connected
                message: backend.connectionError
            }

            // versione nuova su GitHub: avvisa e aggiorna con un clic (core/updates.py)
            Rectangle {
                id: updateBar
                objectName: "updateBar"
                readonly property bool failed: backend.updateState === "error"
                readonly property bool busy: backend.updateState === "downloading" || backend.updateState === "installing"
                Layout.fillWidth: true
                visible: backend.updateConfigured && backend.updateBanner
                implicitHeight: 44
                color: failed ? theme.c.dangerSoft : theme.c.accentSoft
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 20; anchors.rightMargin: 12
                    spacing: 10
                    Icon { name: updateBar.busy ? "" : ""; size: 18; color: updateBar.failed ? theme.c.danger : theme.c.accent }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Text {
                            text: backend.updateMessage
                            color: updateBar.failed ? theme.c.danger : theme.c.text
                            font.pixelSize: 12
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                        }
                        Rectangle {
                            visible: backend.updateState === "downloading"
                            Layout.preferredWidth: 260; implicitHeight: 4; radius: 2
                            color: theme.c.border
                            Rectangle {
                                width: parent.width * backend.updateProgress; height: parent.height; radius: 2
                                color: theme.c.accent
                            }
                        }
                    }
                    AppButton {
                        variant: "ghost"; compact: true; iconName: ""; text: qsTr("Novità")
                        onClicked: backend.openUpdatePage()
                    }
                    AppButton {
                        objectName: "updateInstall"
                        variant: "primary"; compact: true; iconName: ""
                        text: updateBar.failed ? qsTr("Riprova") : qsTr("Aggiorna e riavvia")
                        enabled: !updateBar.busy
                        onClicked: win.guardUnsaved(function() { backend.installUpdate() }, qsTr("Aggiorna senza salvare"))
                    }
                    AppButton {
                        variant: "ghost"; compact: true; iconName: ""
                        enabled: !updateBar.busy
                        ToolTip.visible: hovered
                        ToolTip.delay: 400
                        ToolTip.text: qsTr("Più tardi")
                        onClicked: backend.dismissUpdate()
                    }
                }
            }

            // 7.13: Personalizza, la barra delle istruzioni e del ripristino
            Rectangle {
                objectName: "customizeBar"
                Layout.fillWidth: true
                Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.topMargin: 14
                visible: win.lay.editing
                implicitHeight: customizeRow.implicitHeight + 20
                radius: 12
                color: theme.c.accentSoft
                border.color: theme.c.accent
                RowLayout {
                    id: customizeRow
                    anchors.fill: parent; anchors.margins: 10; anchors.leftMargin: 14
                    spacing: 10
                    Icon { name: "\ue429"; size: 20; color: theme.c.accent }
                    HintText {
                        Layout.alignment: Qt.AlignVCenter
                        text: qsTr("Personalizza: nella barra a sinistra nascondi (occhio) o sposta (frecce) le pagine; in ogni scheda le frecce la spostano, l'altra freccia la comprime, l'occhio la nasconde, il bordo in basso si trascina per allungarla. I pannelli affiancati si allargano trascinando il separatore.")
                        color: theme.c.text
                        pixelSize: 12
                    }
                    AppButton {
                        objectName: "customizeResetPage"
                        compact: true; variant: "ghost"; iconName: "\ue042"
                        text: qsTr("Ripristina la pagina")
                        ToolTip.visible: hovered; ToolTip.delay: 400
                        ToolTip.text: qsTr("Le schede di questa pagina e le pagine di questa sezione come in origine")
                        onClicked: win.resetCurrentPage()
                    }
                    AppButton {
                        objectName: "customizeResetAll"
                        compact: true; variant: "ghost"
                        text: qsTr("Ripristina tutto")
                        enabled: win.lay.customized
                        onClicked: win.askResetAll()
                    }
                    AppButton {
                        objectName: "customizeDone"
                        compact: true; variant: "primary"; iconName: "\ue876"
                        text: qsTr("Fatto")
                        onClicked: win.lay.setEditing(false)
                    }
                }
            }

            PageStack {
                id: stack
                objectName: "mainPageStack"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: 24
                Layout.bottomMargin: 12
                currentIndex: win.page

                PageSlot {
                    pageIndex: 0
                    OverviewPage {
                        onOpenFieldTools: win.openFieldTools()
                        pageBacnetExplore: win.pageBacnetExplore
                        pageAlarms: win.pageBacnetAlarms
                        pageTools: win.pageBacnetTools
                        pageScanner: win.networkOffset
                        pageCapture: win.pageCapture
                        pageActivity: win.pageActivity
                        onOpenSection: function(s) { win.switchSection(s) }
                        onOpenBbmd: win.openBacnetTools("bbmd")
                        onOpenTool: function(i) { if (i === win.pageBacnetTools) win.openBacnetTools("bbmd"); else win.go(i) }
                        onOpenDevice: function(s, key) {
                            if (s === "modbus") { backend.openInReader(Number(key)); win.go(2) }
                            else if (s === "bacnet") { win.showInExplorer(Number(key), "") }
                            else { win.go(win.networkOffset); networkScannerPage.item.showHost(key) }
                        }
                    }
                }
                // minContentHeight: sotto questa altezza la pagina scorre (vedi ScrollPage)
                PageSlot {
                    pageIndex: 1
                    ScrollPage {
                        minContentHeight: 520
                        LazyPage {
                            pageIndex: 1
                            sourceComponent: Component {
                                ScanPage {
                                    onOpenReader: function(slave) { backend.openInReader(slave); win.go(2); win.toastAt(2).show(qsTr("Slave ") + slave + qsTr(" caricato in Lettura registri")) }
                                    onOpenDiagnosis: { win.go(7); win.toastAt(7).show(qsTr("Slave trovati nella Diagnosi linea: premi Prova la linea")) }
                                }
                            }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 2
                    ScrollPage {
                        minContentHeight: 700
                        LazyPage { id: readerPage; pageIndex: 2
                            sourceComponent: Component { ReaderPage { toast: win.toastAt(2) } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 3
                    ScrollPage {
                        minContentHeight: 700
                        LazyPage {
                            id: monitorPage
                            pageIndex: 3
                            sourceComponent: Component {
                                MonitorPage {
                                    toast: win.toastAt(3)
                                    onOpenReaderRow: function(key) { var text = backend.monitorRowToReader(key); win.go(2); if (text) toast.show(text) }
                                }
                            }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 4
                    ScrollPage {
                        // 7.18-beta1 (grafica 3): una riga in alto e il datastore; modulo e generatore
                        // sono a comparsa
                        minContentHeight: 520
                        LazyPage { id: serverPage; pageIndex: 4
                            sourceComponent: Component { ServerPage { toast: win.toastAt(4) } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 5
                    ScrollPage {
                        minContentHeight: 480
                        LazyPage { id: busPage; pageIndex: 5
                            sourceComponent: Component { BusPage { toast: win.toastAt(5) } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 6
                    ScrollPage {
                        minContentHeight: 560
                        LazyPage {
                            id: explorePage
                            pageIndex: 6
                            sourceComponent: Component {
                                ExplorePage {
                                    toast: win.toastAt(6)
                                    onOpenReader: { win.go(2); toast.show(qsTr("Proposta aperta in Lettura registri, con il tipo proposto")) }
                                }
                            }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 7
                    ScrollPage {
                        minContentHeight: 600
                        LazyPage { id: diagnosisPage; pageIndex: 7
                            sourceComponent: Component { DiagnosisPage { toast: win.toastAt(7) } }
                        }
                    }
                }
                Item {}         // 8: era l'Assistente (tolto nella 7.25), il posto resta per gli indici
                // --- BACnet (7.0; 7.0-beta4: Esplora al posto di Panoramica, Dispositivi, Oggetti, Registri e Orari)
                PageSlot {
                    pageIndex: 9
                    ScrollPage {
                        minContentHeight: 560
                        LazyPage { id: bacnetExplorerPage; pageIndex: 9
                            sourceComponent: Component { BacnetExplorerPage { objectName: "bacnetExplorer"; toast: win.toastAt(9) } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 10
                    ScrollPage {
                        minContentHeight: 560
                        LazyPage {
                            id: bacnetCovPage
                            pageIndex: 10
                            sourceComponent: Component {
                                BacnetCovPage {
                                    toast: win.toastAt(10)
                                    onReveal: function(instance, key) { win.showInExplorer(instance, key) }
                                }
                            }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 11
                    ScrollPage {
                        minContentHeight: 560
                        LazyPage {
                            id: bacnetAlarmsPage
                            pageIndex: 11
                            sourceComponent: Component {
                                BacnetAlarmsPage {
                                    toast: win.toastAt(11)
                                    onReveal: function(instance, key) { win.showInExplorer(instance, key) }
                                }
                            }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 12
                    ScrollPage {
                        // neededHeight misura gia' le schede allungate: non si contano due volte
                        minContentHeight: bacnetToolsPage.item ? bacnetToolsPage.item.neededHeight - extraHeight : 560
                        LazyPage {
                            id: bacnetToolsPage
                            pageIndex: 12
                            sourceComponent: Component {
                                BacnetToolsPage {
                                    objectName: "bacnetTools"
                                    toast: win.toastAt(12)
                                    tab: win.bacnetToolsTab
                                    onTabPicked: function(name) { win.bacnetToolsTab = name }
                                    onReveal: function(instance, key) { win.showInExplorer(instance, key) }
                                }
                            }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 13
                    ScrollPage {
                        minContentHeight: 480
                        LazyPage { id: bacnetTrafficPage; pageIndex: 13
                            sourceComponent: Component { BacnetTrafficPage { toast: win.toastAt(13) } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 14
                    ScrollPage {
                        // con i punti del profilo personalizzato serve piu' altezza (campi e tabella)
                        minContentHeight: bacnetSimPage.item ? bacnetSimPage.item.neededHeight : 560
                        LazyPage { id: bacnetSimPage; pageIndex: 14
                            sourceComponent: Component { BacnetSimPage { toast: win.toastAt(14) } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 15
                    ScrollPage {
                        minContentHeight: 570
                        LazyPage {
                            id: networkScannerPage
                            pageIndex: 15
                            sourceComponent: Component {
                                NetworkPage {
                                    toast: win.toastAt(15)
                                    onOpenTraffic: function(b) { win.go(b ? win.pageBacnetTraffic : 5) }
                                    onShowPackets: function(ip) { win.showPackets(ip) }
                                }
                            }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 16
                    ScrollPage {
                        // elenco e dettaglio sotto: sotto questa altezza la pagina scorre
                        minContentHeight: 780
                        LazyPage { id: capturePage; pageIndex: 16
                            sourceComponent: Component { CapturePage { toast: win.toastAt(16) } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: 17
                    ScrollPage {
                        minContentHeight: 500
                        LazyPage { pageIndex: 17
                            sourceComponent: Component { NetworkPage { activityView: true; onOpenTraffic: function(b) { win.go(b ? win.pageBacnetTraffic : 5) } } }
                        }
                    }
                }
                PageSlot {
                    pageIndex: win.pageSniffer
                    ScrollPage {
                        id: snifferScroll
                        objectName: "snifferScroll"
                        minContentHeight: 800
                        ScrollBar.vertical: AppScrollBar { objectName: "snifferScrollBar"; alwaysShown: snifferScroll.interactive }
                        LazyPage { id: snifferPage; pageIndex: win.pageSniffer
                            sourceComponent: Component { SnifferPage {} }
                        }
                    }
                }
            }

            LogPanel {
                id: logPanel
                Layout.fillWidth: true
                section: win.page === 0 || win.section === "network" ? "" : win.section
                Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 16
            }
        }
    }

    ConfirmDialog { id: resetConfirm; danger: false }
    UnsavedDialog { id: unsavedDialog }
    Toast {
        id: toast
        objectName: "mainToast"
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 76 * win.zoom     // 7.18.1: sopra il log, che con lo zoom e' piu' alto
        z: 100
        scale: win.zoom                         // e cresce verso l'alto dal suo bordo in basso
        transformOrigin: Item.Bottom
    }
    Connections {
        target: backend
        function onToast(text, tone) { win.activeToast().show(text, tone) }
    }

    AboutDialog {
        id: aboutDialog
        objectName: "aboutDialog"
        onOpenLegal: { aboutDialog.close(); legalDialog.show("terms") }
        onOpenReport: { aboutDialog.close(); reportDialog.open() }
    }
    // 7.17: termini d'uso e licenze dei componenti; Segnala un problema (backend.aiuto)
    LegalDialog { id: legalDialog }
    ReportDialog { id: reportDialog }

    // Velo del colore di fondo, sopra tutto. Con il radar di caricamento
    // main_qt.py lo mette a 1 prima di mostrare la finestra. Al primo fotogramma,
    // reveal() la fa comparire e il contenuto sfuma dentro dal fondo.
    property real curtain: 0
    function reveal() { curtainFade.start() }
    NumberAnimation { id: curtainFade; target: win; property: "curtain"; to: 0; duration: 320; easing.type: Easing.OutCubic }
    Rectangle {
        objectName: "curtain"
        anchors.fill: parent
        z: 2000
        color: theme.c.bg
        opacity: win.curtain
        visible: opacity > 0
        MouseArea { anchors.fill: parent; hoverEnabled: true }   // niente clic sull'app ancora coperta
    }

    // il radar di caricamento (Splash.qml) lo apre main_qt.py all'avvio; da qui
    // si rivede con la palette comandi, per un paio di giri
    Component { id: splashComponent; Splash {} }
    function replaySplash() {
        var s = splashComponent.createObject(win, { version: backend.version, minShow: 5000 })
        s.x = win.x + (win.width - s.width) / 2
        s.y = win.y + (win.height - s.height) / 2
        s.done.connect(function() { s.destroy() })
        s.show()
        s.finish()
    }

    CommandPalette {
        id: cmdPalette
        objectName: "cmdPalette"
        // i comandi della sezione aperta vengono prima (7.0)
        readonly property var modbusCommands: [
            { title: qsTr("Vai a Scansione slave"), group: qsTr("Modbus"), icon: "", hint: win.modbusShortcut("scan"), action: function() { win.go(1) } },
            { title: qsTr("Vai a Lettura registri"), group: qsTr("Modbus"), icon: "", hint: win.modbusShortcut("reader"), action: function() { win.go(2) } },
            { title: qsTr("Vai a Monitor"), group: qsTr("Modbus"), icon: "", hint: win.modbusShortcut("monitor"), action: function() { win.go(3) } },
            { title: qsTr("Vai a Server simulato"), group: qsTr("Modbus"), icon: "", hint: win.modbusShortcut("server"), action: function() { win.go(4) } },
            { title: qsTr("Vai a Traffico bus"), group: qsTr("Modbus"), icon: "", hint: win.modbusShortcut("bus"), action: function() { win.go(5) } },
            { title: qsTr("Vai ad Ascolto bus"), group: qsTr("Modbus"), icon: "\ue310", hint: win.modbusShortcut("sniffer"), action: function() { win.go(win.pageSniffer) } },
            { title: qsTr("Vai a Esplora dispositivo"), group: qsTr("Modbus"), icon: "\ue2db", hint: win.modbusShortcut("mbexplore"), action: function() { win.go(6) } },
            { title: qsTr("Vai a Diagnosi linea"), group: qsTr("Modbus"), icon: "\uf1a2", hint: win.modbusShortcut("diagnosis"), action: function() { win.go(7) } },

            { title: backend.connected ? qsTr("Disconnetti") : qsTr("Connetti"), group: qsTr("Modbus · connessione"), icon: "",
              action: function() { connBar.toggle() } },
            { title: qsTr("Rileva i parametri RTU"), group: qsTr("Modbus · connessione"), icon: "",
              action: function() { backend.detectRtu(backend.setting("conn/com") || "", "") } },

            { title: qsTr("Lettura singola"), group: qsTr("Lettura registri"), icon: "", hint: "F5",
              action: function() { win.go(2); backend.readOnce() } },
            { title: backend.readerRunning ? qsTr("Ferma la lettura continua") : qsTr("Avvia la lettura continua"),
              group: qsTr("Lettura registri"), icon: "", action: function() { win.go(2); backend.toggleReader() } },
            { title: qsTr("Leggi il blocco successivo"), group: qsTr("Lettura registri"), icon: "\ue5cc", hint: qsTr("Pag Giù"),
              action: function() { win.go(2); backend.stepReaderBlock(1) } },
            { title: qsTr("Leggi il blocco precedente"), group: qsTr("Lettura registri"), icon: "\ue5cb", hint: qsTr("Pag Su"),
              action: function() { win.go(2); backend.stepReaderBlock(-1) } },
            { title: qsTr("Copia la tabella dei registri"), group: qsTr("Lettura registri"), icon: "",
              action: function() { backend.copyText(backend.tableAsText(true)) } },

            { title: qsTr("Avvia la scansione del bus"), group: qsTr("Scansione"), icon: "",
              action: function() { win.go(1); backend.toggleScan(backend.setting("scan/start") || "1", backend.setting("scan/end") || "247") } },

            { title: backend.monitorRunning ? qsTr("Ferma il monitor") : qsTr("Avvia il monitor"), group: qsTr("Monitor"), icon: "",
              action: function() { win.go(3); backend.toggleMonitor() } },
            { title: qsTr("Svuota le righe del monitor"), group: qsTr("Monitor"), icon: "",
              action: function() { backend.clearMonitorRows() } },
            { title: qsTr("Aggiungi al monitor le voci della mappa"), group: qsTr("Monitor"), icon: "\ue55b",
              action: function() { win.go(3); backend.addMonitorFromMap() } },
            { title: qsTr("Apri un elenco del monitor…"), group: qsTr("Monitor"), icon: "\ue2c8",
              action: function() { win.go(3); monitorPage.item.openList() } },
            { title: qsTr("Salva l'elenco del monitor…"), group: qsTr("Monitor"), icon: "\ue161",
              action: function() { win.go(3); monitorPage.item.saveList() } },

            { title: backend.serverTcpRunning ? qsTr("Ferma il server TCP") : qsTr("Avvia il server TCP"), group: qsTr("Server simulato"),
              icon: "", action: function() { win.go(4); backend.toggleServerTcp() } },
            { title: qsTr("Ferma la simulazione di segnale"), group: qsTr("Server simulato"), icon: "",
              action: function() { backend.stopSimulation() } },
            { title: qsTr("Carica un clone nel server simulato…"), group: qsTr("Server simulato"), icon: "\ue173",
              action: function() { win.go(4); serverPage.item.openClone() } },

            { title: backend.exploreRunning ? qsTr("Ferma l'esplorazione") : qsTr("Esplora il dispositivo (mappa automatica)"),
              group: qsTr("Esplora dispositivo"), icon: "\ue2db", action: function() { win.go(6); backend.toggleExplore() } },
            { title: backend.diagnosisRunning ? qsTr("Ferma la prova della linea") : qsTr("Prova la linea (diagnosi)"),
              group: qsTr("Diagnosi linea"), icon: "\uf1a2", action: function() { win.go(7); backend.toggleLineTest() } },
            { title: qsTr("Copia il referto della diagnosi"), group: qsTr("Diagnosi linea"), icon: "\ue14d",
              action: function() { backend.refreshDiagnosis(); backend.copyDiagnosis() } },

            { title: backend.busCapturing ? qsTr("Ferma la cattura del traffico") : qsTr("Avvia la cattura del traffico"),
              group: qsTr("Traffico bus"), icon: "", action: function() { win.go(5); backend.toggleBusCapture() } },
            { title: qsTr("Svuota la cattura"), group: qsTr("Traffico bus"), icon: "", action: function() { backend.clearBus() } }
        ]
        readonly property var bacnetCommands: [
            { title: qsTr("Vai a BACnet: Esplora (dispositivi e oggetti)"), group: qsTr("BACnet"), icon: "\ue97a",
              hint: win.section === "bacnet" ? "Alt+1" : "", action: function() { win.go(win.pageBacnetExplore) } },
            { title: qsTr("Vai a BACnet: Monitor COV"), group: qsTr("BACnet"), icon: "\ue7f7",
              hint: win.section === "bacnet" ? "Alt+2" : "", action: function() { win.go(win.pageBacnetCov) } },
            { title: qsTr("Vai a BACnet: Allarmi"), group: qsTr("BACnet"), icon: "\ue7f4",
              hint: win.section === "bacnet" ? "Alt+3" : "", action: function() { win.go(win.pageBacnetAlarms) } },
            { title: qsTr("Vai a BACnet: Strumenti"), group: qsTr("BACnet"), icon: "\ue869",
              hint: win.section === "bacnet" ? "Alt+4" : "", action: function() { win.go(win.pageBacnetTools) } },
            { title: qsTr("Vai a BACnet: Traffico"), group: qsTr("BACnet"), icon: "\ue915",
              hint: win.section === "bacnet" ? "Alt+5" : "", action: function() { win.go(win.pageBacnetTraffic) } },
            { title: qsTr("Vai a BACnet: Simulatore"), group: qsTr("BACnet"), icon: "\ue30d",
              hint: win.section === "bacnet" ? "Alt+6" : "", action: function() { win.go(win.pageBacnetSim) } },
            { title: bacnet.running ? qsTr("Ferma BACnet") : qsTr("Avvia BACnet"), group: qsTr("BACnet"), icon: "\ue037",
              action: function() { win.go(win.pageBacnetExplore); bacnet.toggle() } },
            { title: qsTr("Cerca i dispositivi BACnet (Who-Is)"), group: qsTr("BACnet"), icon: "\ue8b6",
              action: function() { win.go(win.pageBacnetExplore); bacnet.discover() } },
            { title: qsTr("Leggi gli oggetti di tutti i dispositivi BACnet"), group: qsTr("BACnet"), icon: "\uf090",
              action: function() { win.go(win.pageBacnetExplore); bacnet.loadAllObjects() } },
            { title: qsTr("Cerca nell'albero BACnet…"), group: qsTr("BACnet"), icon: "\ue8b6",
              action: function() { win.go(win.pageBacnetExplore); bacnetExplorerPage.item.focusSearch() } },
            { title: bacnet.fields.autoRefresh !== "0" ? qsTr("Ferma l'aggiornamento automatico dei valori BACnet") : qsTr("Aggiorna i valori BACnet ogni 5 s"),
              group: qsTr("BACnet"), icon: "\ue863",
              action: function() { bacnet.setField("autoRefresh", bacnet.fields.autoRefresh !== "0" ? "0" : "5") } },
            { title: qsTr("Esporta i punti BACnet in EDE…"), group: qsTr("BACnet"), icon: "\ue2c4",
              action: function() { win.go(win.pageBacnetExplore); bacnetExplorerPage.item.saveEde() } },
            { title: qsTr("Leggi gli allarmi BACnet"), group: qsTr("BACnet"), icon: "\ue7f4",
              action: function() { win.go(win.pageBacnetAlarms); bacnet.refreshAlarms() } },
            { title: qsTr("Riconosci tutti gli allarmi BACnet"), group: qsTr("BACnet"), icon: "\ue877",
              action: function() { win.go(win.pageBacnetAlarms); bacnet.acknowledgeAll() } },
            { title: bacnet.trafficOn ? qsTr("Ferma la cattura del traffico BACnet") : qsTr("Avvia la cattura del traffico BACnet"),
              group: qsTr("BACnet"), icon: "\ue915", action: function() { win.go(win.pageBacnetTraffic); bacnet.toggleTraffic() } },
            { title: qsTr("Cerca un oggetto BACnet (Who-Has)"), group: qsTr("BACnet"), icon: "\ue8b6",
              action: function() { win.openBacnetTools("search") } },
            { title: qsTr("Sincronizza l'ora dei dispositivi BACnet (broadcast)"), group: qsTr("BACnet"), icon: "\ue627",
              action: function() { win.openBacnetTools("search"); bacnet.timeSync("", false, true) } },
            { title: qsTr("Cerca i router BACnet"), group: qsTr("BACnet"), icon: "\ue328",
              action: function() { win.openBacnetTools("search"); bacnet.findRouters() } }
        ]
        readonly property var networkCommands: [
            { title: qsTr("Scanner IP"), group: qsTr("Rete"), icon: "\ue8b6", hint: "Ctrl+3",
              action: function() { win.go(win.networkOffset) } },
            { title: qsTr("Cattura pacchetti"), group: qsTr("Rete"), icon: "\ue1b8",
              action: function() { win.go(win.pageCapture) } },
            { title: backend.network.capture.running ? qsTr("Ferma la cattura dei pacchetti") : qsTr("Apri un file di cattura (PCAP)…"),
              group: qsTr("Rete"), icon: backend.network.capture.running ? "\ue047" : "\ue2c8",
              action: function() {
                  win.go(win.pageCapture)
                  if (backend.network.capture.running) backend.network.capture.stop()
                  else capturePage.item.openFile()
              } },
            { title: qsTr("Attività di rete"), group: qsTr("Rete"), icon: "\ue915",
              action: function() { win.go(win.pageActivity) } }
        ]
        // 7.17: il manuale solo se l'edizione ce l'ha (manuale in edizione.ini)
        readonly property var helpCommands: backend.aiuto.manualAvailable ? [
            { title: qsTr("Apri il manuale"), group: qsTr("Aiuto"), icon: "\uea19",
              action: function() { backend.aiuto.openManual() } }
        ] : []
        readonly property var commonCommands: [
            { title: qsTr("Strumenti rapidi"), group: qsTr("Generale"), hint: "Ctrl+Shift+T", icon: "\ue8b8",
              keywords: qsTr("conversione HEX BIN DEC PLC scala confronto errori"), action: function() { win.openFieldTools() } },
            { title: qsTr("Vai a Panoramica"), group: qsTr("Generale"), icon: "", hint: "Ctrl+0", action: function() { win.go(0) } },
            // 7.22: pagine in una finestra a parte
            { title: win.isDetached(win.page) ? qsTr("Mostra la finestra di questa pagina") : qsTr("Apri questa pagina in una finestra"),
              group: qsTr("Finestre"), icon: "", hint: "Ctrl+Shift+N", keywords: qsTr("stacca sgancia monitor schermo"),
              action: function() { win.detachCurrent() } },
            { title: qsTr("Riporta tutte le pagine nella finestra principale"), group: qsTr("Finestre"), icon: "",
              keywords: qsTr("stacca sgancia monitor schermo"),
              action: function() { if (win.detachedPages.length) win.attachAll(); else toast.show(qsTr("Nessuna pagina in un'altra finestra"), "warning") } },
            // 7.18.1: zoom dell'interfaccia (Ctrl+0 resta la Panoramica)
            { title: qsTr("Ingrandisci l'interfaccia"), group: qsTr("Aspetto"), icon: "\ue8ff", hint: "Ctrl++", keywords: "zoom",
              action: function() { win.zoomIn() } },
            { title: qsTr("Riduci l'interfaccia"), group: qsTr("Aspetto"), icon: "\ue900", hint: "Ctrl+−", keywords: "zoom",
              action: function() { win.zoomOut() } },
            { title: qsTr("Zoom al 100%"), group: qsTr("Aspetto"), icon: "\ue56b",
              action: function() { win.setZoom(1) } },
            { title: win.section === "bacnet" ? qsTr("Passa alla sezione Modbus") : qsTr("Passa alla sezione BACnet"),
              group: qsTr("Sezioni"), icon: "\ue8d4", hint: win.section === "bacnet" ? "Ctrl+1" : "Ctrl+2",
              action: function() { win.switchSection(win.section === "bacnet" ? "modbus" : "bacnet") } },
            { title: backend.i18n.lang === "en" ? "Passa all'italiano (Italiano)" : "Switch to English (Inglese)",
              group: qsTr("Aspetto"), icon: "", action: function() { backend.i18n.toggle() } },
            { title: theme.dark ? qsTr("Passa al tema chiaro") : qsTr("Passa al tema scuro"), group: qsTr("Aspetto"), icon: "",
              hint: "Ctrl+D", action: function() { theme.toggle() } },
            { title: logPanel.expanded ? qsTr("Chiudi il log") : qsTr("Apri il log"), group: qsTr("Aspetto"), icon: "",
              hint: "Ctrl+L", action: function() { logPanel.expanded = !logPanel.expanded } },
            { title: qsTr("Svuota il log"), group: qsTr("Aspetto"), icon: "", action: function() { backend.clearLog() } },
            { title: win.lay.sidebarAuto ? qsTr("Barra laterale fissa") : qsTr("Barra laterale a comparsa"),
              group: qsTr("Aspetto"), icon: "\uf10d", action: function() { win.lay.setSidebarAuto(!win.lay.sidebarAuto) } },
            { title: win.lay.editing ? qsTr("Fine della personalizzazione") : qsTr("Personalizza pagine e schede"),
              group: qsTr("Aspetto"), icon: "\ue429", action: function() { win.lay.setEditing(!win.lay.editing) } },
            { title: qsTr("Ripristina pagine e schede come in origine"), group: qsTr("Aspetto"), icon: "\ue042",
              action: function() { win.askResetAll() } },
            { title: theme.intro ? qsTr("Disattiva l'animazione di apertura") : qsTr("Attiva l'animazione di apertura"),
              group: qsTr("Aspetto"), icon: "\uf04e", action: function() { theme.intro = !theme.intro } },
            { title: qsTr("Riproduci l'animazione di apertura"), group: qsTr("Aspetto"), icon: "\ue042",
              action: function() { win.replaySplash() } },
            { title: qsTr("Informazioni su %1").arg(theme.edition.name), group: qsTr("Aiuto"), icon: "", hint: "F1",
              action: function() { aboutDialog.open() } },
            { title: qsTr("Controlla gli aggiornamenti"), group: qsTr("Aiuto"), icon: "",
              action: function() { backend.checkUpdates(true); aboutDialog.open() } },
            { title: qsTr("Segnala un problema"), group: qsTr("Aiuto"), icon: "\ue868",
              action: function() { reportDialog.open() } },
            { title: qsTr("Termini d'uso e licenze"), group: qsTr("Aiuto"), icon: "\ue90e",
              action: function() { legalDialog.show("terms") } },
            { title: qsTr("Apri la cartella dei log"), group: qsTr("Aiuto"), icon: "\ue2c8",
              action: function() { backend.openLogFolder() } },
            { title: qsTr("Copia la diagnostica"), group: qsTr("Aiuto"), icon: "",
              action: function() { backend.copyText(backend.diagnostics()); toast.show(qsTr("Diagnostica copiata"), "success") } }
        ].concat(helpCommands)
        sourceCommands: win.section === "network" ? networkCommands.concat(commonCommands, modbusCommands, bacnetCommands)
                : win.section === "bacnet" ? bacnetCommands.concat(commonCommands, modbusCommands, networkCommands)
                                           : modbusCommands.concat(commonCommands, bacnetCommands, networkCommands)
    }
}
