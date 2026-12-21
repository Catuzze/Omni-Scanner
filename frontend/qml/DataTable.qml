import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Scanner

// Tabella leggera: columns = [{title, role, width | flex, mono, strong, color: function(value,row),
// sortable (false: niente ordinamento su quella colonna), align ("left", "right", "center")}].
// 7.33: senza align i testi vanno a sinistra e i numeri a destra (si leggono in colonna); una
// colonna e' "di numeri" quando tutti i valori del campione misurato lo sono (anche 0x..).
// Dalla 7.10.1 alla 7.32 era tutto centrato: con le righe fra le colonne il testo a sinistra
// sembrava disallineato, ma dalla 7.30 le tabelle non hanno piu' la griglia.
// 7.10: tasto destro sull'intestazione per ordinare e scegliere le colonne (prima un pulsante
// "Colonne"), clic sull'intestazione per ordinare (crescente, decrescente, ordine originale),
// le colonne riempiono sempre la larghezza senza separatori.
// Le righe che la tabella da' fuori (currentRow, activated, contextRequested) sono sempre
// quelle del modello, anche con la tabella ordinata.
Item {
    id: root
    property var columns: []
    property string settingsKey: ""
    property string accessibleName: ""          // 7.18.4: il nome della tabella per i lettori di schermo
    property var hiddenColumns: []
    readonly property var visibleColumns: columns.filter(function(column, index) {
        return index === 0 || root.columnChoices !== null || hiddenColumns.indexOf(column.role) < 0
    })
    // chi decide da se' quali colonne mostrare (Lettura registri) passa qui le colonne da
    // scegliere e quelle mostrate, e riceve la scelta con columnChoiceToggled
    property var columnChoices: null
    property var shownChoices: []
    signal columnChoiceToggled(string role, bool visible)
    property var rowOffline: null
    property var rowWarning: null   // testo di stato anche senza colore
    property var rowNote: function(row) { return row.errorDetail || row.error || row.detail || "" }

    // ordinamento: per ruolo, solo in questa sessione; "" = l'ordine del modello
    property string sortRole: ""
    property bool sortDescending: false
    readonly property bool sorted: sortRole.length > 0 && root.model !== null && root.model !== undefined

    function loadColumns() {
        try {
            var saved = JSON.parse(backend.setting("tables/" + settingsKey + "/hiddenColumns") || "[]")
            hiddenColumns = Array.isArray(saved) ? saved : []
        } catch (error) { hiddenColumns = [] }
    }
    function setColumnVisible(role, visible) {
        if (!columns.length || role === columns[0].role) return
        var hidden = hiddenColumns.filter(function(value) { return value !== role })
        if (!visible) hidden.push(role)
        hiddenColumns = hidden
        if (settingsKey.length) backend.setSetting("tables/" + settingsKey + "/hiddenColumns", JSON.stringify(hidden))
    }
    function resetColumns() {
        if (columnChoices !== null) {
            for (var i = 0; i < columnChoices.length; i++)
                if (shownChoices.indexOf(columnChoices[i].role) < 0) columnChoiceToggled(columnChoices[i].role, true)
            return
        }
        hiddenColumns = []
        if (settingsKey.length) backend.setSetting("tables/" + settingsKey + "/hiddenColumns", "[]")
    }
    // clic sull'intestazione: crescente, poi decrescente, poi l'ordine del modello
    function sortBy(role) {
        if (sortRole !== role) { sortDescending = false; sortRole = role }
        else if (!sortDescending) sortDescending = true
        else { sortRole = ""; sortDescending = false }
    }
    function setSort(role, descending) { sortDescending = descending; sortRole = role }
    function sourceRow(row) { return root.sorted ? sorter.sourceRow(row) : row }
    function viewRow(row) { return root.sorted ? sorter.viewRow(row) : row }
    function openHeaderMenu(role, x, y) {
        headerMenu.role = role
        headerMenu.popup(root, x, y)
    }
    onSettingsKeyChanged: if (settingsKey.length) loadColumns()
    Component.onCompleted: if (settingsKey.length) loadColumns()
    // la colonna dell'ordinamento sparita (tolta o finestra stretta): torna l'ordine del modello
    onVisibleColumnsChanged: {
        if (sortRole.length && !visibleColumns.some(function(column) { return column.role === root.sortRole }))
            sortRole = ""
    }

    property var model: null
    property alias view: list
    property int currentRow: -1
    property string groupRole: ""
    property Component emptyContent: null
    property string emptyTitle: qsTr("Nessun dato")
    property string emptyText: ""
    property string emptyIcon: ""
    property int rowHeight: 34
    property string cellNote: ""
    clip: true
    readonly property var c: theme.c
    signal activated(int row)
    signal contextRequested(int row, real x, real y)

    SortedRows {
        id: sorter
        source: root.sorted ? root.model : null
        role: root.sorted ? root.sortRole : ""
        descending: root.sortDescending
    }

    // 7.13: quanto chiede il contenuto di ogni colonna: l'intestazione e i valori di un campione di
    // righe (le prime e le ultime), misurati con il carattere della cella. Cresce soltanto (le
    // colonne non ballano mentre i valori cambiano) e riparte quando la tabella si svuota.
    property var contentWidths: ({})
    property var numericColumns: ({})
    function isNumber(value) {
        if (typeof value === "number") return isFinite(value)
        var text = String(value).trim()
        if (!text.length) return false
        return /^[-+]?(0x[0-9a-f]+|(\d+([.,]\d*)?|[.,]\d+)(e[-+]?\d+)?)\s*%?$/i.test(text)
    }
    function alignOf(column) {
        if (column.align === "right") return Text.AlignRight
        if (column.align === "center") return Text.AlignHCenter
        if (column.align === "left") return Text.AlignLeft
        return numericColumns[column.role] ? Text.AlignRight : Text.AlignLeft
    }
    readonly property int measureSample: 120
    FontMetrics { id: fmSans; font.family: theme.sans; font.pixelSize: 13 }
    FontMetrics { id: fmSansStrong; font.family: theme.sans; font.pixelSize: 13; font.weight: Font.DemiBold }
    FontMetrics { id: fmMono; font.family: theme.mono; font.pixelSize: 13 }
    FontMetrics { id: fmMonoStrong; font.family: theme.mono; font.pixelSize: 13; font.weight: Font.DemiBold }
    FontMetrics { id: fmHead; font.family: theme.sans; font.pixelSize: 11; font.weight: Font.DemiBold }
    function measureColumns() {
        var m = root.model
        var count = m && m.count !== undefined ? m.count : 0
        var rows = []
        if (count > 0 && typeof m.get === "function") {
            for (var r = 0; r < Math.min(count, measureSample); r++) rows.push(m.get(r))
            for (var t = Math.max(measureSample, count - 40); t < count; t++) rows.push(m.get(t))
        }
        var out = {}
        var numeric = {}
        for (var i = 0; i < columns.length; i++) {
            var col = columns[i]
            var title = String(col.title || "")
            var need = fmHead.advanceWidth(title) + title.length * 0.4 + 22
            var fm = col.mono ? (col.strong ? fmMonoStrong : fmMono) : (col.strong ? fmSansStrong : fmSans)
            var numbers = 0, others = 0
            for (var k = 0; k < rows.length; k++) {
                var value = rows[k][col.role]
                if (value === undefined || value === null || value === "" || value === "—" || value === "-") continue
                if (isNumber(value)) numbers++
                else others++
                need = Math.max(need, fm.advanceWidth(col.translate ? qsTr(String(value)) : String(value)) + 18)
            }
            out[col.role] = Math.max(count > 0 ? (contentWidths[col.role] || 0) : 0, Math.ceil(need))
            numeric[col.role] = numbers > 0 && others === 0
        }
        contentWidths = out
        numericColumns = numeric
    }
    Timer { id: measureTimer; interval: 300; onTriggered: root.measureColumns() }
    Connections {
        target: root.model
        ignoreUnknownSignals: true
        // con righe che arrivano di continuo (Cattura, Traffico) il timer non si riparte da capo,
        // se no non scatterebbe mai: al massimo una misura ogni 300 ms
        function onCountChanged() { if (!measureTimer.running) measureTimer.start() }
        function onModelReset() { measureTimer.restart() }
        function onRowsInserted() { if (!measureTimer.running) measureTimer.start() }
        function onDataChanged() { if (!measureTimer.running) measureTimer.start() }
    }
    onModelChanged: { contentWidths = ({}); measureTimer.restart() }
    onColumnsChanged: measureTimer.restart()

    // larghezze (7.13): ogni colonna almeno quanto chiede il contenuto (fino a un tetto), poi lo
    // spazio libero alle colonne flex; senza colonne flex (per esempio tolte dal menu) a tutte, cosi'
    // la tabella riempie sempre la larghezza. Se non ci sta: prima le colonne piu' larghe del loro
    // contenuto scendono fino al contenuto, poi quelle con il contenuto lungo tornano alla
    // larghezza di base (testo con i puntini), e solo allora la tabella scorre di lato.
    readonly property var widths: {
        var cols = visibleColumns
        var room = Math.max(0, width - 24)
        var base = [], fit = [], want = [], flex = 0, total = 0
        for (var i = 0; i < cols.length; i++) {
            var b = cols[i].flex ? (cols[i].min || 80) : (cols[i].width || 100)
            var measured = Math.min(contentWidths[cols[i].role] || 0, cols[i].flex ? 640 : 380)
            base.push(b)
            fit.push(measured > 0 ? Math.max(40, measured) : b)     // quanto basta al contenuto
            want.push(Math.max(b, fit[i]))
            total += want[i]
            if (cols[i].flex) flex += cols[i].flex
        }
        var out = want.slice()
        if (total <= room) {
            for (var j = 0; j < cols.length; j++)
                out[j] = flex > 0 ? want[j] + (cols[j].flex ? (room - total) * cols[j].flex / flex : 0)
                                  : want[j] * room / Math.max(total, 1)
        } else {
            var over = total - room
            var steps = [function(k) { return want[k] - fit[k] },              // larghe piu' del contenuto
                         function(k) { return Math.max(0, fit[k] - base[k]) }]   // contenuto lungo: alla base
            for (var step = 0; step < steps.length && over > 0; step++) {
                var slack = 0
                for (var a = 0; a < cols.length; a++) slack += steps[step](a)
                if (slack <= 0) continue
                var share = Math.min(1, over / slack)
                for (var z = 0; z < cols.length; z++) out[z] -= steps[step](z) * share
                over -= Math.min(over, slack)
            }
        }
        return out.map(Math.floor)
    }

    AppMenu {
        id: headerMenu
        objectName: "tableHeaderMenu_" + root.settingsKey
        checks: true
        property string role: ""
        readonly property var column: {
            for (var i = 0; i < root.visibleColumns.length; i++)
                if (root.visibleColumns[i].role === role) return root.visibleColumns[i]
            return null
        }
        readonly property bool sortable: column !== null && column.sortable !== false
        Action {
            text: headerMenu.column ? headerMenu.column.title : qsTr("Colonne")
            enabled: false
        }
        Action {
            objectName: "tableSortAscending_" + root.settingsKey
            text: qsTr("Crescente (0→9, A→Z)")
            checked: root.sortRole === headerMenu.role && !root.sortDescending
            enabled: headerMenu.sortable
            onTriggered: root.setSort(headerMenu.role, false)
        }
        Action {
            objectName: "tableSortDescending_" + root.settingsKey
            text: qsTr("Decrescente (9→0, Z→A)")
            checked: root.sortRole === headerMenu.role && root.sortDescending
            enabled: headerMenu.sortable
            onTriggered: root.setSort(headerMenu.role, true)
        }
        Action {
            objectName: "tableSortNone_" + root.settingsKey
            text: qsTr("Ordine originale")
            enabled: root.sortRole.length > 0
            onTriggered: root.setSort("", false)
        }
        MenuSeparator {}
        Instantiator {
            // la prima colonna resta sempre (identifica la riga)
            model: root.columnChoices !== null
                   ? (root.columns.length ? [root.columns[0]] : []).concat(root.columnChoices)
                   : root.columns
            delegate: Action {
                required property int index
                required property var modelData
                objectName: "tableColumn_" + root.settingsKey + "_" + modelData.role
                text: modelData.title
                enabled: index > 0
                checked: index === 0 || (root.columnChoices !== null ? root.shownChoices.indexOf(modelData.role) >= 0
                                                                    : root.hiddenColumns.indexOf(modelData.role) < 0)
                onTriggered: {
                    if (root.columnChoices !== null) root.columnChoiceToggled(modelData.role, !checked)
                    else root.setColumnVisible(modelData.role, !checked)
                }
            }
            onObjectAdded: function(index, object) { headerMenu.insertAction(5 + index, object) }
            onObjectRemoved: function(index, object) { headerMenu.removeAction(object) }
        }
        MenuSeparator {}
        Action { objectName: "tableColumnsReset_" + root.settingsKey; text: "    " + qsTr("Ripristina colonne"); onTriggered: root.resetColumns() }
    }

    Rectangle {
        id: header
        objectName: "tableHeader"
        x: -list.contentX
        width: list.contentWidth
        height: 34
        color: root.c.surface2
        radius: height / 2
        // tasto destro anche dopo l'ultima colonna
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.RightButton
            onClicked: function(mouse) { var p = mapToItem(root, mouse.x, mouse.y); root.openHeaderMenu("", p.x, p.y) }
        }
        Row {
            x: 4
            height: parent.height
            Repeater {
                model: root.visibleColumns
                delegate: Item {
                    id: headCell
                    required property int index
                    required property var modelData
                    readonly property bool sortable: modelData.sortable !== false
                    readonly property bool active: root.sortRole === modelData.role
                    objectName: "tableHead_" + modelData.role
                    width: root.widths[index] || 80
                    height: header.height
                    // 7.33: il titolo segue i valori (testo a sinistra, numeri a destra)
                    readonly property int align: root.alignOf(modelData)
                    Row {
                        id: headRow
                        anchors.verticalCenter: parent.verticalCenter
                        x: headCell.align === Text.AlignRight ? headCell.width - width - 8
                         : headCell.align === Text.AlignHCenter ? (headCell.width - width) / 2 : 8
                        layoutDirection: headCell.align === Text.AlignRight ? Qt.RightToLeft : Qt.LeftToRight
                        spacing: 2
                        Text {
                            id: headTitle
                            width: Math.min(implicitWidth, headCell.width - 16 - (arrow.visible ? arrow.width + 2 : 0))
                            height: headCell.height
                            text: headCell.modelData.title
                            color: headCell.active || headArea.containsMouse && headCell.sortable ? root.c.text : root.c.textMuted
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                        }
                        Icon {
                            id: arrow
                            visible: headCell.active
                            height: headCell.height
                            name: root.sortDescending ? "" : ""     // arrow_downward / arrow_upward
                            size: 13
                            color: root.c.accent
                        }
                    }
                    MouseArea {
                        id: headArea
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: headCell.sortable ? Qt.PointingHandCursor : Qt.ArrowCursor
                        // 7.17: il titolo intero se e' tagliato, e la spiegazione della colonna (tip)
                        ToolTip.visible: containsMouse && (headTitle.truncated || !!headCell.modelData.tip)
                        ToolTip.delay: 450
                        ToolTip.text: headCell.modelData.tip || headCell.modelData.title
                        onClicked: function(mouse) {
                            if (mouse.button === Qt.RightButton) {
                                var p = mapToItem(root, mouse.x, mouse.y)
                                root.openHeaderMenu(headCell.modelData.role, p.x, p.y)
                            } else if (headCell.sortable) {
                                root.sortBy(headCell.modelData.role)
                            }
                        }
                    }
                }
            }
        }
    }

    ListView {
        id: list
        anchors.top: header.bottom
        anchors.topMargin: 5
        anchors.bottom: parent.bottom
        width: parent.width
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        contentWidth: Math.max(width, root.widths.reduce(function(total, w) { return total + w }, 24))
        flickableDirection: Flickable.AutoFlickDirection
        reuseItems: true
        model: root.sorted ? sorter : root.model
        ScrollBar.vertical: AppScrollBar {}
        ScrollBar.horizontal: AppScrollBar {}

        delegate: Rectangle {
            id: rowItem
            required property int index
            required property var model
            // la riga del modello (con la tabella ordinata non e' index)
            readonly property int sourceRow: root.sorted ? (sorter.revision, sorter.sourceRow(index)) : index
            readonly property bool selected: sourceRow === root.currentRow
            readonly property bool offline: root.rowOffline ? root.rowOffline(model) : false
            readonly property string warning: root.rowWarning ? root.rowWarning(model) : ""
            width: list.contentWidth
            height: root.rowHeight
            radius: 8
            color: selected ? root.c.selection
                 : offline ? root.c.warningSoft : warning ? root.c.dangerSoft
                 : area.containsMouse ? root.c.hover
                 // i gruppi (registri di un valore a 32 o 64 bit) hanno senso solo nell'ordine del modello
                 : root.groupRole.length && !root.sorted ? ((model[root.groupRole] % 2) ? root.c.groupA : root.c.groupB)
                 : (index % 2 ? root.c.rowAlt : "transparent")
            Rectangle { visible: rowItem.selected; width: 3; x: 2; y: 6; radius: 1.5; height: parent.height - 12; color: root.c.accent }
            Icon {
                visible: !!rowItem.warning
                name: rowItem.offline ? "\ue16f" : "\ue002"; size: 14
                color: rowItem.offline ? root.c.warning : root.c.danger
                x: 6; anchors.verticalCenter: parent.verticalCenter
                Accessible.name: rowItem.warning
            }

            Row {
                x: 4
                height: parent.height
                Repeater {
                    model: root.visibleColumns
                    delegate: Text {
                        id: cellText
                        required property int index
                        required property var modelData
                        readonly property var value: rowItem.model[modelData.role]
                        readonly property string note: root.cellNote || root.rowNote(rowItem.model) || ""
                        width: root.widths[index] || 80
                        height: rowItem.height
                        // translate: valori fissi in italiano (tipo, livello) mostrati nella lingua scelta
                        text: value === undefined || value === null ? "" : modelData.translate ? qsTr(String(value)) : value
                        // 7.18.4: i valori arrivano da dispositivi e pacchetti (nomi BACnet, hostname
                        // DHCP, LLDP): sempre testo semplice, mai HTML interpretato
                        textFormat: Text.PlainText
                        color: modelData.color ? modelData.color(value, rowItem.model) : root.c.text
                        font.pixelSize: 13
                        font.family: modelData.mono ? theme.mono : theme.sans
                        font.weight: modelData.strong ? Font.DemiBold : Font.Normal
                        horizontalAlignment: root.alignOf(modelData)
                        verticalAlignment: Text.AlignVCenter
                        leftPadding: index === 0 && rowItem.warning ? 19 : 8
                        rightPadding: index === 0 && rowItem.warning ? 5 : 8
                        elide: Text.ElideRight
                        HoverHandler { id: cellHover }
                        ToolTip.visible: cellHover.hovered && (cellText.truncated || cellText.note.length > 0)
                        ToolTip.delay: 450
                        ToolTip.text: cellText.text + (cellText.note.length ? "\n" + cellText.note : "")
                    }
                }
            }
            MouseArea {
                id: area
                anchors.fill: parent
                hoverEnabled: true
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                onPressed: function(mouse) { root.currentRow = rowItem.sourceRow; list.forceActiveFocus() }
                onClicked: function(mouse) {
                    if (mouse.button === Qt.RightButton) {
                        var p = mapToItem(root, mouse.x, mouse.y)
                        root.contextRequested(rowItem.sourceRow, p.x, p.y)
                    }
                }
                onDoubleClicked: function(mouse) { if (mouse.button === Qt.LeftButton) root.activated(rowItem.sourceRow) }
            }
        }
        // su e giu' nell'ordine che si vede
        Keys.onUpPressed: root.currentRow = root.sourceRow(Math.max(0, root.viewRow(root.currentRow) - 1))
        Keys.onDownPressed: root.currentRow = root.sourceRow(Math.min(count - 1, root.viewRow(root.currentRow) + 1))
        Keys.onReturnPressed: if (root.currentRow >= 0) root.activated(root.currentRow)
        Keys.onEnterPressed: if (root.currentRow >= 0) root.activated(root.currentRow)
        // 7.18.4: la tabella si raggiunge con Tab (prima solo con un clic), Home/Fine/PagSu/PagGiu'
        // per spostarsi e il tasto Menu (o Maiusc+F10) per le azioni della riga, come il tasto destro
        activeFocusOnTab: count > 0
        onActiveFocusChanged: if (activeFocus && root.currentRow < 0 && count > 0) root.currentRow = root.sourceRow(0)
        Accessible.role: Accessible.Table
        Accessible.name: root.accessibleName
        Keys.onPressed: function(event) {
            var page = Math.max(1, Math.floor(height / root.rowHeight) - 1)
            var at = root.viewRow(root.currentRow)
            var to = -1
            if (event.key === Qt.Key_Home) to = 0
            else if (event.key === Qt.Key_End) to = count - 1
            else if (event.key === Qt.Key_PageUp) to = Math.max(0, at - page)
            else if (event.key === Qt.Key_PageDown) to = Math.min(count - 1, at + page)
            else if ((event.key === Qt.Key_Menu || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)))
                     && root.currentRow >= 0) {
                var item = itemAtIndex(at)
                var p = item ? item.mapToItem(root, 40, item.height / 2) : Qt.point(40, header.height + 20)
                root.contextRequested(root.currentRow, p.x, p.y)
                event.accepted = true
                return
            }
            if (to >= 0 && count > 0) {
                root.currentRow = root.sourceRow(to)
                event.accepted = true
            }
        }
    }
    FocusRing { anchors.fill: list; shown: list.activeFocus; radius: 6 }
    onCurrentRowChanged: revealCurrentRow()
    function revealCurrentRow() {
        var row = viewRow(currentRow)
        if (row >= 0) list.positionViewAtIndex(row, ListView.Contain)
    }

    Loader {
        anchors.fill: list
        active: list.count === 0 && root.emptyContent !== null
        sourceComponent: root.emptyContent
    }

    // stato vuoto: titolo con l'icona piccola accanto e sotto la spiegazione, sottovoce.
    // 7.18: senza il cerchio grande con l'icona e il titolo in evidenza, da segnaposto di modello.
    // 7.33: uguale in tutte le tabelle e vicino a quello dello Scanner IP: l'icona in una piastrella
    // piccola sopra il titolo, al massimo tre righe di spiegazione (il resto al passaggio del mouse)
    Column {
        id: emptyState
        objectName: "tableEmptyState"
        anchors.centerIn: list
        spacing: 6
        visible: list.count === 0 && !root.emptyContent
        width: Math.min(380, root.width - 40)
        Rectangle {
            visible: root.emptyIcon.length > 0 && list.height >= 120
            anchors.horizontalCenter: parent.horizontalCenter
            width: 36; height: 36; radius: 11
            color: root.c.surface2
            border.color: root.c.border
            Icon { anchors.centerIn: parent; name: root.emptyIcon; size: 18; color: root.c.textMuted }
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: root.emptyTitle
            color: root.c.text
            font.pixelSize: 14
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        Text {
            id: emptyHint
            text: root.emptyText
            textFormat: Text.PlainText
            visible: text.length > 0 && list.height >= 90
            color: root.c.textMuted
            font.pixelSize: 12
            width: parent.width
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter
            HoverHandler { id: emptyHover; enabled: emptyHint.truncated }
            ToolTip.visible: emptyHover.hovered && emptyHint.truncated
            ToolTip.delay: 400
            ToolTip.text: root.emptyText
        }
    }
}
