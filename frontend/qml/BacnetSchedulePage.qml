import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic

// BACnet (7.0-beta2): orari (Schedule) e calendari (Calendar) di un dispositivo,
// da leggere e modificare: la settimana con le sue fasce, le
// eccezioni (festivi, periodi, calendari) e le date dei calendari.
Item {
    id: root
    readonly property var c: theme.c
    readonly property var sd: bacnet.scheduleData
    readonly property bool isCalendar: sd.type === "calendar"
    readonly property bool isSchedule: sd.type === "schedule"
    readonly property var labels: bacnet.scheduleObjects.map(function(o) { return o.label })
    readonly property var dayNames: [qsTr("Lunedì"), qsTr("Martedì"), qsTr("Mercoledì"), qsTr("Giovedì"), qsTr("Venerdì"), qsTr("Sabato"), qsTr("Domenica")]
    property var toast: null
    // 7.0-beta4: dentro Esplora (dettaglio dell'oggetto) senza testata e senza scelta dell'orario
    property bool embedded: false
    readonly property bool wide: width >= 820

    // copie locali da modificare: si scrivono sul dispositivo solo con "Scrivi"
    property var days: []
    property var exceptions: []
    property var entries: []
    property bool weekDirty: false
    property bool exceptionsDirty: false
    property bool calendarDirty: false
    property int day: 0
    readonly property bool dirty: weekDirty || exceptionsDirty || calendarDirty
                                  || (isSchedule && defaultField.text !== (sd.default || ""))
    Component.onCompleted: reset()

    function clone(x) { return JSON.parse(JSON.stringify(x || [])) }
    function reset() {
        var data = bacnet.scheduleData
        days = clone(data.weekly)
        exceptions = clone(data.exceptions)
        entries = clone(data.entries)
        defaultField.text = data.default || ""
        weekDirty = exceptionsDirty = calendarDirty = false
    }
    function keyAt(i) { return i >= 0 && i < bacnet.scheduleObjects.length ? bacnet.scheduleObjects[i].key : "" }
    function open(key) {
        for (var i = 0; i < bacnet.scheduleObjects.length; i++)
            if (bacnet.scheduleObjects[i].key === key) picker.currentIndex = i
        bacnet.openSchedule(key)
    }
    function editDays(fn) { var d = clone(days); fn(d); days = d; weekDirty = true }
    function minutes(t) { var p = String(t).split(":"); return parseInt(p[0] || 0) * 60 + parseInt(p[1] || 0) }
    // valori distinti, in ordine: l'intensità del colore dice il valore (più alto = più pieno)
    readonly property var distinct: {
        var seen = {}, out = []
        for (var d = 0; d < days.length; d++)
            for (var i = 0; i < days[d].length; i++) {
                var v = days[d][i].value
                if (v !== "null" && !seen[v]) { seen[v] = true; out.push(v) }
            }
        out.sort(function(a, b) { var x = parseFloat(a), y = parseFloat(b); return isNaN(x) || isNaN(y) ? (a < b ? -1 : 1) : x - y })
        return out
    }
    // Due coppie di colori opachi garantiscono il contrasto anche sul giorno selezionato.
    function strongBand(v) { return distinct.indexOf(v) >= Math.floor(distinct.length / 2) }
    function parseValues(text) {
        // "08:00 = 21; 18:00 = null" -> [{time, value}]
        var out = []
        var parts = String(text).split(";")
        for (var i = 0; i < parts.length; i++) {
            var p = parts[i].trim()
            if (!p.length) continue
            var m = p.match(/^(\d{1,2}[:.]\d{2}(?::\d{2})?)\s*(?:=|→|->|\s)\s*(.+)$/)
            if (!m) return null
            out.push({ time: m[1].replace(".", ":"), value: m[2].trim() })
        }
        return out
    }
    function valuesText(values) {
        var out = []
        for (var i = 0; i < values.length; i++) out.push(values[i].time + " → " + values[i].value)
        return out.join(",  ")
    }

    Connections {
        target: bacnet
        function onScheduleChanged() { root.reset() }
        function onScheduleSaved(ok, message) { if (root.toast && root.visible) root.toast.show(message, ok ? "success" : "danger") }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            visible: !root.embedded
            title: qsTr("Orari e calendari")
            subtitle: bacnet.device >= 0 ? qsTr("Schedule e Calendar di ") + bacnet.deviceTitle
                                         : qsTr("Apri prima un dispositivo nella pagina Dispositivi")
            Pill {
                anchors.verticalCenter: parent.verticalCenter
                visible: root.dirty
                tone: "warning"
                text: qsTr("Modifiche non scritte")
            }
        }

        // dentro Esplora: solo gli avvisi (modifiche da scrivere, lettura)
        RowLayout {
            Layout.fillWidth: true
            visible: root.embedded && (root.dirty || bacnet.scheduleLoading)
            Text {
                Layout.fillWidth: true
                text: bacnet.deviceTitle + "  ·  " + bacnet.scheduleKey
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: root.c.textMuted
                font.pixelSize: 12
            }
            Pill {
                visible: root.dirty
                tone: "warning"
                text: qsTr("Modifiche non scritte")
            }
            Pill {
                visible: bacnet.scheduleLoading
                tone: "neutral"
                text: qsTr("Lettura in corso")
            }
        }

        Card {
            cardKey: "schedule/read"
            cardLabel: qsTr("Lettura dell'orario")
            Layout.fillWidth: true
            shown: !root.embedded || bacnet.schedulePhase.indexOf(qsTr("Non letto")) === 0
            padding: 16
            RowLayout {
                Layout.fillWidth: true
                visible: !root.embedded
                spacing: 12
                AppCombo {
                    id: picker
                    label: qsTr("Orario o calendario")
                    fieldWidth: 320
                    model: root.labels
                    enabled: root.labels.length > 0
                    onActivated: bacnet.openSchedule(root.keyAt(currentIndex))
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    Layout.alignment: Qt.AlignBottom
                    variant: "primary"
                    iconName: ""
                    text: bacnet.scheduleKey.length ? qsTr("Rileggi") : qsTr("Leggi")
                    enabled: bacnet.running && root.labels.length > 0 && !bacnet.scheduleLoading
                    onClicked: bacnet.openSchedule(root.keyAt(Math.max(0, picker.currentIndex)))
                }
            }
            Text {
                Layout.fillWidth: true
                text: root.embedded ? bacnet.schedulePhase
                      : bacnet.device < 0 ? qsTr("Apri un dispositivo in Esplora: qui compaiono i suoi orari e calendari.")
                      : root.labels.length === 0 ? qsTr("Il dispositivo aperto non ha Schedule né Calendar.")
                      : bacnet.schedulePhase.length ? bacnet.schedulePhase
                      : qsTr("Scegli un orario o un calendario e premi Leggi.")
                color: bacnet.schedulePhase.indexOf(qsTr("Non letto")) === 0 ? root.c.danger : root.c.textMuted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
        }

        // ------------------------------------------------------------ orario
        // due colonne; una sola quando lo spazio è stretto (dentro Esplora)
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            columnSpacing: 16
            rowSpacing: 16
            visible: root.isSchedule

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 16

                Card {
                    cardKey: "schedule/week"
                    Layout.fillWidth: true
                    padding: 16
                    title: qsTr("Settimana")
                    subtitle: qsTr("Clic su un giorno per cambiarne le fasce. Prima della prima fascia vale il predefinito (") + (root.sd.default || "—") + ")"
                    actions: [
                        AppButton {
                            compact: true; variant: "ghost"; iconName: ""; text: qsTr("Annulla")
                            enabled: root.weekDirty
                            onClicked: root.reset()
                        },
                        AppButton {
                            compact: true; variant: "primary"; iconName: ""; text: qsTr("Scrivi la settimana")
                            enabled: root.weekDirty && bacnet.scheduleReady
                            onClicked: bacnet.saveWeekly(root.days)
                        }
                    ]
                    Repeater {
                        model: root.days.length
                        delegate: Rectangle {
                            id: dayRow
                            readonly property var entries: root.days[index] || []
                            // 7.18.4: il giorno si sceglie anche da tastiera (Tab, frecce, Spazio/Invio)
                            activeFocusOnTab: true
                            Accessible.role: Accessible.RadioButton
                            Accessible.name: root.dayNames[index] + ": " + (entries.length ? root.valuesText(entries) : qsTr("nessuna fascia"))
                            Accessible.checkable: true
                            Accessible.checked: root.day === index
                            Accessible.onPressAction: root.day = index
                            Keys.onSpacePressed: root.day = index
                            Keys.onReturnPressed: root.day = index
                            Keys.onUpPressed: if (index > 0) { root.day = index - 1; nextItemInFocusChain(false).forceActiveFocus() }
                            Keys.onDownPressed: if (index < root.days.length - 1) { root.day = index + 1; nextItemInFocusChain(true).forceActiveFocus() }
                            FocusRing {}
                            Layout.fillWidth: true
                            implicitHeight: 34
                            radius: 8
                            color: root.day === index ? root.c.selection : dayArea.containsMouse ? root.c.hover : "transparent"
                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10; anchors.rightMargin: 10
                                spacing: 10
                                Text {
                                    text: root.dayNames[index]; color: root.c.text; font.pixelSize: 12
                                    font.weight: root.day === index ? Font.DemiBold : Font.Normal
                                    Layout.preferredWidth: 76
                                }
                                Item {
                                    id: bar
                                    Layout.fillWidth: true
                                    height: 22
                                    Rectangle { anchors.fill: parent; radius: 4; color: root.c.surface2; border.color: root.c.border }
                                    Repeater {
                                        model: dayRow.entries
                                        delegate: Item {
                                            readonly property int start: root.minutes(modelData.time)
                                            readonly property int end: index + 1 < dayRow.entries.length ? root.minutes(dayRow.entries[index + 1].time) : 1440
                                            visible: modelData.value !== "null"
                                            x: bar.width * start / 1440
                                            width: Math.max(2, bar.width * (end - start) / 1440 - 2)
                                            height: bar.height
                                            readonly property bool strong: root.strongBand(modelData.value)
                                            Rectangle {
                                                anchors.fill: parent; radius: 4
                                                color: parent.strong ? root.c.accent : root.c.accentSoft
                                                border.color: root.c.accent
                                            }
                                            Text {
                                                anchors.centerIn: parent
                                                visible: parent.width > implicitWidth + 8
                                                text: modelData.value
                                                color: parent.strong ? root.c.onAccent : root.c.text
                                                font.pixelSize: 12
                                                font.family: theme.mono
                                                font.weight: Font.DemiBold
                                            }
                                        }
                                    }
                                }
                                Text {
                                    Layout.preferredWidth: root.width < 590 ? 162 : 210
                                    text: dayRow.entries.length ? root.valuesText(dayRow.entries) : qsTr("nessuna fascia")
                                    color: dayRow.entries.length ? root.c.text : root.c.textMuted
                                    font.pixelSize: 12
                                    font.family: theme.mono
                                    elide: Text.ElideRight
                                    HoverHandler { id: timeHover }
                                    ToolTip.visible: timeHover.hovered && truncated
                                    ToolTip.text: text
                                }
                            }
                            MouseArea { id: dayArea; anchors.fill: parent; hoverEnabled: true; onClicked: root.day = index }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Item { Layout.preferredWidth: 86 }
                        Repeater {
                            model: ["0", "6", "12", "18", "24"]
                            delegate: Text {
                                Layout.fillWidth: index < 4
                                text: modelData + ":00"
                                color: root.c.textFaint
                                font.pixelSize: 10
                            }
                        }
                        Item { Layout.preferredWidth: root.width < 590 ? 162 : 210 }
                    }
                }

                Card {
                    cardKey: "schedule/day"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    padding: 16
                    // il giorno minuscolo in italiano ("Fasce di lunedì"), maiuscolo in inglese
                    title: qsTr("Fasce di %1").arg(qsTr(["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"][root.day] || ""))
                    subtitle: qsTr("Valori: ") + (root.sd.kindText || "") + qsTr(". \"null\" rilascia: vale il predefinito")
                    actions: [
                        AppButton {
                            compact: true; variant: "ghost"; iconName: ""; text: qsTr("Copia su lun–ven")
                            onClicked: root.editDays(function(d) { for (var i = 0; i < 5; i++) d[i] = root.clone(d[root.day]) })
                        },
                        AppButton {
                            compact: true; variant: "ghost"; iconName: ""; text: qsTr("Su tutti")
                            onClicked: root.editDays(function(d) { for (var i = 0; i < 7; i++) d[i] = root.clone(d[root.day]) })
                        },
                        AppButton {
                            compact: true; variant: "ghost"; iconName: ""; text: qsTr("Svuota")
                            onClicked: root.editDays(function(d) { d[root.day] = [] })
                        }
                    ]
                    Repeater {
                        model: (root.days[root.day] || []).length
                        delegate: RowLayout {
                            id: slotRow
                            spacing: 10
                            readonly property var entry: (root.days[root.day] || [])[index] || { time: "", value: "" }
                            AppField {
                                label: index === 0 ? qsTr("Dalle") : ""
                                fieldWidth: 90
                                mono: true
                                value: slotRow.entry.time
                                onEdited: { var i = index, t = text; root.editDays(function(d) { d[root.day][i].time = t }) }
                            }
                            AppField {
                                label: index === 0 ? qsTr("Valore") : ""
                                fieldWidth: 120
                                mono: true
                                value: slotRow.entry.value
                                onEdited: { var i = index, t = text; root.editDays(function(d) { d[root.day][i].value = t }) }
                            }
                            AppButton {
                                Layout.alignment: Qt.AlignBottom
                                compact: true; variant: "ghost"; iconName: ""
                                onClicked: { var i = index; root.editDays(function(d) { d[root.day].splice(i, 1) }) }
                            }
                        }
                    }
                    AppButton {
                        compact: true; variant: "secondary"; iconName: ""; text: qsTr("Aggiungi una fascia")
                        onClicked: root.editDays(function(d) {
                            var list = d[root.day]
                            var last = list.length ? root.minutes(list[list.length - 1].time) : 420
                            var next = Math.min(1439, last + (list.length ? 60 : 0))
                            list.push({ time: (next / 60 < 10 ? "0" : "") + Math.floor(next / 60) + ":" + (next % 60 < 10 ? "0" : "") + next % 60,
                                        value: root.sd.default || "" })
                        })
                    }
                    Item { Layout.fillHeight: true }
                }
            }

            ColumnLayout {
                Layout.fillWidth: !root.wide     // i layout annidati riempiono di default: a due colonne no
                Layout.preferredWidth: root.wide ? Math.min(440, Math.max(340, parent.width * 0.34)) : -1
                Layout.fillHeight: true
                spacing: 16

                Card {
                    cardKey: "schedule/info"
                    Layout.fillWidth: true
                    padding: 16
                    title: root.sd.name || qsTr("Orario")
                    subtitle: root.sd.description || ""
                    GridLayout {
                        columns: 2
                        columnSpacing: 12; rowSpacing: 6
                        Layout.fillWidth: true
                        Repeater {
                            model: [
                                [qsTr("Valore adesso"), root.sd.present || "—"],
                                [qsTr("Periodo di validità"), root.sd.period || "sempre"],
                                [qsTr("Comanda"), (root.sd.references || []).join(", ") || qsTr("nessun oggetto")],
                                [qsTr("Scrive con priorità"), String(root.sd.priority || "")],
                                [qsTr("Tipo dei valori"), root.sd.kindText || ""]
                            ]
                            delegate: Item {
                                Layout.columnSpan: 2
                                Layout.fillWidth: true
                                implicitHeight: kv.implicitHeight
                                RowLayout {
                                    id: kv
                                    width: parent.width
                                    Text { text: modelData[0]; color: root.c.textMuted; font.pixelSize: 12; Layout.preferredWidth: 130 }
                                    Text { text: modelData[1]; color: root.c.text; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                }
                            }
                        }
                    }
                    RowLayout {
                        spacing: 10
                        AppField {
                            id: defaultField
                            label: qsTr("Predefinito (schedule-default)")
                            fieldWidth: 150
                            mono: true
                            value: root.sd.default || ""
                        }
                        AppButton {
                            Layout.alignment: Qt.AlignBottom
                            compact: true; variant: "secondary"; iconName: ""; text: qsTr("Scrivi")
                            enabled: bacnet.scheduleReady && defaultField.text !== (root.sd.default || "")
                            onClicked: bacnet.saveScheduleDefault(defaultField.text)
                        }
                    }
                }

                Card {
                    cardKey: "schedule/exceptions"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    padding: 16
                    title: qsTr("Eccezioni")
                    subtitle: qsTr("Festivi, periodi e calendari: vincono sulla settimana (priorità 1 = la più forte)")
                    actions: [
                        AppButton {
                            compact: true; variant: "primary"; iconName: ""; text: qsTr("Scrivi")
                            enabled: root.exceptionsDirty && bacnet.scheduleReady
                            onClicked: bacnet.saveExceptions(root.exceptions)
                        }
                    ]
                    Repeater {
                        model: root.exceptions.length
                        delegate: Rectangle {
                            id: exRow
                            readonly property var item: root.exceptions[index]
                            Layout.fillWidth: true
                            implicitHeight: exCol.implicitHeight + 14
                            radius: 8
                            color: root.c.surface2
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 7; anchors.leftMargin: 10
                                ColumnLayout {
                                    id: exCol
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text { text: exRow.item.text + qsTr("  ·  priorità ") + exRow.item.priority; color: root.c.text; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                    Text { text: root.valuesText(exRow.item.values) || qsTr("nessun valore"); color: root.c.textMuted; font.pixelSize: 11; font.family: theme.mono; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                }
                                AppButton {
                                    compact: true; variant: "ghost"; iconName: ""
                                    onClicked: { var e = root.clone(root.exceptions); e.splice(index, 1); root.exceptions = e; root.exceptionsDirty = true }
                                }
                            }
                        }
                    }
                    Text {
                        visible: root.exceptions.length === 0
                        text: qsTr("Nessuna eccezione")
                        color: root.c.textFaint
                        font.pixelSize: 12
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: root.c.border }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: 3
                        columnSpacing: 8; rowSpacing: 8
                        AppCombo {
                            id: exKind
                            label: qsTr("Nuova eccezione")
                            fieldWidth: 150
                            model: ["Data", "Periodo", "Ricorrenza", "Calendario"]
                        }
                        AppField {
                            id: exA
                            label: exKind.currentIndex === 3 ? qsTr("Calendario n.") : exKind.currentIndex === 2 ? qsTr("Mese (1-12, *)") : exKind.currentIndex === 1 ? qsTr("Dal") : qsTr("Data")
                            fieldWidth: 110
                            mono: true
                            placeholder: exKind.currentIndex === 3 ? (bacnet.calendarNumbers[0] || "1") : exKind.currentIndex === 2 ? "*" : "25/12/*"
                        }
                        AppField {
                            id: exB
                            visible: exKind.currentIndex === 1 || exKind.currentIndex === 2
                            label: exKind.currentIndex === 2 ? qsTr("Giorno (1=lun…7, *)") : qsTr("Al")
                            fieldWidth: 110
                            mono: true
                            placeholder: exKind.currentIndex === 2 ? "7" : "31/12/2026"
                        }
                        AppField {
                            id: exValues
                            Layout.columnSpan: 2
                            label: qsTr("Fasce (ora = valore; …)")
                            fieldWidth: 210
                            mono: true
                            placeholder: "00:00 = " + (root.sd.default || "0")
                        }
                        AppField {
                            id: exPriority
                            label: qsTr("Priorità")
                            fieldWidth: 60
                            mono: true
                            value: "10"
                        }
                    }
                    RowLayout {
                        Text {
                            id: exError
                            Layout.fillWidth: true
                            color: root.c.danger
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                        }
                        AppButton {
                            compact: true; variant: "secondary"; iconName: ""; text: qsTr("Aggiungi")
                            onClicked: {
                                var values = root.parseValues(exValues.text.length ? exValues.text : exValues.placeholder)
                                if (values === null) { exError.text = qsTr("Fasce: scrivi per esempio 00:00 = 16; 18:00 = null"); return }
                                var kinds = ["date", "range", "weeknday", "calendar"]
                                var k = kinds[exKind.currentIndex]
                                var a = exA.text.length ? exA.text : exA.placeholder
                                var item = { kind: k, priority: exPriority.text || "10", values: values, date: "", end: "", month: "", week: "*", day: "", calendar: -1 }
                                if (k === "date") { item.date = a; item.text = a }
                                else if (k === "range") { item.date = a; item.end = exB.text || exB.placeholder; item.text = qsTr("dal ") + a + qsTr(" al ") + item.end }
                                else if (k === "weeknday") { item.month = a; item.day = exB.text || exB.placeholder; item.text = qsTr("mese ") + a + qsTr(", giorno ") + item.day }
                                else { item.calendar = parseInt(a); item.text = qsTr("calendario ") + a }
                                var e = root.clone(root.exceptions); e.push(item); root.exceptions = e
                                root.exceptionsDirty = true
                                exError.text = ""
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }

        // ------------------------------------------------------------ calendario
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            columnSpacing: 16
            rowSpacing: 16
            visible: root.isCalendar

            Card {
                cardKey: "schedule/calendar"
                Layout.fillWidth: true
                Layout.fillHeight: true
                padding: 16
                title: (root.sd.name || qsTr("Calendario")) + (root.sd.present === true ? qsTr("  ·  oggi è nel calendario") : root.sd.present === false ? qsTr("  ·  oggi no") : "")
                subtitle: qsTr("Date, periodi e ricorrenze in cui gli orari collegati applicano la loro eccezione")
                actions: [
                    AppButton {
                        compact: true; variant: "ghost"; iconName: ""; text: qsTr("Annulla")
                        enabled: root.calendarDirty
                        onClicked: root.reset()
                    },
                    AppButton {
                        compact: true; variant: "primary"; iconName: ""; text: qsTr("Scrivi il calendario")
                        enabled: root.calendarDirty && bacnet.scheduleReady
                        onClicked: bacnet.saveCalendar(root.entries)
                    }
                ]
                Flickable {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentHeight: entryCol.height
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: AppScrollBar {}
                    Column {
                        id: entryCol
                        width: parent.width
                        spacing: 6
                        Repeater {
                            model: root.entries.length
                            delegate: Rectangle {
                                width: entryCol.width
                                height: 36
                                radius: 8
                                color: root.c.surface2
                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 4
                                    Text {
                                        text: { var k = root.entries[index].kind; return k === "date" ? qsTr("Data") : k === "range" ? qsTr("Periodo") : qsTr("Ricorrenza") }
                                        color: root.c.textMuted; font.pixelSize: 11; Layout.preferredWidth: 80
                                    }
                                    Text { text: root.entries[index].text; color: root.c.text; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
                                    AppButton {
                                        compact: true; variant: "ghost"; iconName: ""
                                        onClicked: { var e = root.clone(root.entries); e.splice(index, 1); root.entries = e; root.calendarDirty = true }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Card {
                cardKey: "schedule/new"
                Layout.fillWidth: !root.wide
                Layout.preferredWidth: root.wide ? Math.min(440, Math.max(340, parent.width * 0.34)) : -1
                Layout.alignment: Qt.AlignTop
                padding: 16
                title: qsTr("Nuova voce")
                subtitle: qsTr("Date come 25/12/2026, oppure 25/12/* per ogni anno")
                AppCombo {
                    id: calKind
                    label: qsTr("Tipo")
                    fieldWidth: 200
                    model: ["Data", "Periodo", "Ricorrenza settimanale"]
                }
                RowLayout {
                    spacing: 8
                    AppField {
                        id: calA
                        label: calKind.currentIndex === 2 ? qsTr("Mese (1-12, *)") : calKind.currentIndex === 1 ? qsTr("Dal") : qsTr("Data")
                        fieldWidth: 110
                        mono: true
                        placeholder: calKind.currentIndex === 2 ? "*" : "25/12/*"
                    }
                    AppField {
                        id: calB
                        visible: calKind.currentIndex > 0
                        label: calKind.currentIndex === 2 ? qsTr("Settimana (1-6, *)") : qsTr("Al")
                        fieldWidth: 110
                        mono: true
                        placeholder: calKind.currentIndex === 2 ? "*" : "31/12/2026"
                    }
                    AppField {
                        id: calC
                        visible: calKind.currentIndex === 2
                        label: qsTr("Giorno (1=lun…7)")
                        fieldWidth: 100
                        mono: true
                        placeholder: "7"
                    }
                }
                AppButton {
                    compact: true; variant: "secondary"; iconName: ""; text: qsTr("Aggiungi")
                    onClicked: {
                        var k = ["date", "range", "weeknday"][calKind.currentIndex]
                        var a = calA.text.length ? calA.text : calA.placeholder
                        var b = calB.text.length ? calB.text : calB.placeholder
                        var item = { kind: k, date: "", end: "", month: "", week: "", day: "" }
                        if (k === "date") { item.date = a; item.text = a }
                        else if (k === "range") { item.date = a; item.end = b; item.text = qsTr("dal ") + a + qsTr(" al ") + b }
                        else { item.month = a; item.week = b; item.day = calC.text.length ? calC.text : calC.placeholder
                               item.text = qsTr("mese ") + item.month + qsTr(", settimana ") + item.week + qsTr(", giorno ") + item.day }
                        var e = root.clone(root.entries); e.push(item); root.entries = e
                        root.calendarDirty = true
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTr("Ricorrenza: mese 13 = dispari, 14 = pari; settimana 1 = giorni 1–7 … 6 = ultimi 7 giorni del mese; giorno 1 = lunedì … 7 = domenica.")
                    color: root.c.textFaint
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !root.isCalendar && !root.isSchedule
            Column {
                anchors.centerIn: parent
                spacing: 8
                Icon { anchors.horizontalCenter: parent.horizontalCenter; name: ""; size: 30; color: root.c.textFaint }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: bacnet.scheduleLoading ? qsTr("Lettura in corso") : qsTr("Nessun orario aperto")
                    color: root.c.textMuted
                    font.pixelSize: 13
                }
            }
        }
    }
}
