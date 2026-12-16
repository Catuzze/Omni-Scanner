"""Modelli Qt generici per le tabelle QML."""
import bisect
import math
import re

from PySide6.QtCore import (QAbstractItemModel, QAbstractListModel, QModelIndex, QObject, QSortFilterProxyModel, Qt,
                            Property, Signal, Slot)
from PySide6.QtQml import QmlElement

# SortedRows si usa in QML con "import Scanner" (DataTable.qml)
QML_IMPORT_NAME = "Scanner"
QML_IMPORT_MAJOR_VERSION = 1


class ListModel(QAbstractListModel):
    """Lista di dict con ruoli fissi. `replace` aggiorna in place se la
    lunghezza non cambia: in lettura continua niente reset, niente sfarfallio,
    selezione e scroll restano dove sono."""

    countChanged = Signal()

    def __init__(self, roles, parent=None):
        super().__init__(parent)
        self._names = list(roles)
        self._roles = {Qt.UserRole + i: name for i, name in enumerate(self._names)}
        self.items = []

    def roleNames(self):
        return {value: name.encode() for value, name in self._roles.items()}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        name = self._roles.get(role)
        return self.items[index.row()].get(name) if name else None

    @Property(int, notify=countChanged)
    def count(self):
        return len(self.items)

    @Slot(int, result="QVariantMap")
    def get(self, row):
        return dict(self.items[row]) if 0 <= row < len(self.items) else {}

    def replace(self, items):
        # chi ha cambiato le righe sul posto e ripassa le stesse (replace(model.items)) non si
        # puo' confrontare con il prima: allora si segnala tutto, come sempre
        same_rows = items is self.items or any(a is b for a, b in zip(items, self.items))
        items = [dict(i) for i in items]
        if len(items) == len(self.items) and items and same_rows:
            self.items = items
            self.dataChanged.emit(self.index(0), self.index(len(items) - 1))
            return
        if len(items) == len(self.items) and items:
            # 7.18.4 (prestazioni): solo i tratti di righe cambiate (prima tutta la tabella, ogni
            # 500 ms in lettura continua: tutti i delegate e la misura delle colonne da rifare)
            old, self.items = self.items, items
            start = None
            for row in range(len(items) + 1):
                changed = row < len(items) and old[row] != items[row]
                if changed and start is None:
                    start = row
                elif not changed and start is not None:
                    self.dataChanged.emit(self.index(start), self.index(row - 1))
                    start = None
            return
        self.beginResetModel()
        self.items = items
        self.endResetModel()
        self.countChanged.emit()

    def sync(self, items, key="id"):
        """Come replace, ma per un elenco che cambia in un punto solo (l'albero
        che si apre o si chiude): tiene le righe uguali in testa e in coda,
        toglie e mette solo quelle di mezzo, aggiorna quelle cambiate. La vista
        non torna in cima e le righe rimaste non si ridisegnano."""
        items = [dict(i) for i in items]
        old = self.items
        head = 0
        limit = min(len(old), len(items))
        while head < limit and old[head].get(key) == items[head].get(key):
            head += 1
        tail = 0
        while (tail < limit - head
               and old[len(old) - 1 - tail].get(key) == items[len(items) - 1 - tail].get(key)):
            tail += 1
        removed = len(old) - head - tail
        added = len(items) - head - tail
        if removed > 0:
            self.beginRemoveRows(QModelIndex(), head, head + removed - 1)
            del self.items[head:head + removed]
            self.endRemoveRows()
        if added > 0:
            self.beginInsertRows(QModelIndex(), head, head + added - 1)
            self.items[head:head] = items[head:head + added]
            self.endInsertRows()
        # le righe rimaste: solo quelle cambiate
        for row, item in enumerate(items):
            if head <= row < head + added:
                continue
            if self.items[row] != item:
                self.items[row] = item
                index = self.index(row)
                self.dataChanged.emit(index, index)
        if removed or added:
            self.countChanged.emit()

    def update(self, row, patch):
        """Aggiorna alcuni campi di una riga sola: in monitoraggio continuo
        evita di ricostruire tutta la lista a ogni campione."""
        if not 0 <= row < len(self.items):
            return
        self.items[row].update(patch)
        index = self.index(row)
        self.dataChanged.emit(index, index)

    def append(self, item):
        row = len(self.items)
        self.beginInsertRows(QModelIndex(), row, row)
        self.items.append(dict(item))
        self.endInsertRows()
        self.countChanged.emit()

    def insert(self, row, item):
        row = max(0, min(row, len(self.items)))
        self.beginInsertRows(QModelIndex(), row, row)
        self.items.insert(row, dict(item))
        self.endInsertRows()
        self.countChanged.emit()

    def extend(self, items):
        """Piu' righe in fondo con un solo segnale (la vista del traffico ne aggiunge a blocchi)."""
        items = [dict(i) for i in items]
        if not items:
            return
        row = len(self.items)
        self.beginInsertRows(QModelIndex(), row, row + len(items) - 1)
        self.items.extend(items)
        self.endInsertRows()
        self.countChanged.emit()

    def remove(self, row):
        if not 0 <= row < len(self.items):
            return
        self.beginRemoveRows(QModelIndex(), row, row)
        del self.items[row]
        self.endRemoveRows()
        self.countChanged.emit()

    def trim_front(self, keep):
        extra = len(self.items) - keep
        if extra > 0:
            self.beginRemoveRows(QModelIndex(), 0, extra - 1)
            del self.items[:extra]
            self.endRemoveRows()
            self.countChanged.emit()

    def clear(self):
        self.replace([])


class LevelFilter(QSortFilterProxyModel):
    """Filtro del log per livello ("" = tutti) e per protocollo (7.0: "" = tutti,
    "modbus" o "bacnet"; le righe dell'app, come avvio e aggiornamenti, restano
    in tutti e due)."""

    levelChanged = Signal()
    sourceChanged = Signal()
    textChanged = Signal()
    countChanged = Signal()

    def __init__(self, source, parent=None):
        super().__init__(parent)
        self._level = ""
        self._source = ""
        self._text = ""
        self.setSourceModel(source)
        for sig in (self.rowsInserted, self.rowsRemoved, self.modelReset, self.layoutChanged):
            sig.connect(self.countChanged)

    @Property(str, notify=levelChanged)
    def level(self):
        return self._level

    @level.setter
    def level(self, value):
        if value != self._level:
            self._level = value
            self.invalidateFilter()
            self.levelChanged.emit()
            self.countChanged.emit()

    @Property(str, notify=sourceChanged)
    def source(self):
        return self._source

    @source.setter
    def source(self, value):
        if value != self._source:
            self._source = value
            self.invalidateFilter()
            self.sourceChanged.emit()
            self.countChanged.emit()

    # 7.29: testo da cercare nei messaggi (senza maiuscole/minuscole; "" = tutti); non si salva,
    # come gli altri filtri di una ricerca
    @Property(str, notify=textChanged)
    def text(self):
        return self._text

    @text.setter
    def text(self, value):
        value = str(value or "").strip().casefold()
        if value != self._text:
            self._text = value
            self.invalidateFilter()
            self.textChanged.emit()
            self.countChanged.emit()

    @Property(int, notify=countChanged)
    def count(self):
        return self.rowCount()

    def filterAcceptsRow(self, row, parent):
        item = self.sourceModel().items[row]
        if self._level and item.get("level") != self._level:
            return False
        if self._text and self._text not in str(item.get("message", "")).casefold():
            return False
        return not self._source or item.get("source", "modbus") in (self._source, "app")


# --- ordinamento delle tabelle (7.10: clic sull'intestazione di una colonna)
_NUMBER = re.compile(r"[-+]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:[eE][-+]?\d+)?")
_HEX = re.compile(r"[-+]?0[xX][0-9a-fA-F]+")
_CHUNKS = re.compile(r"(\d+)")


def _natural(text):
    """'AI 10' dopo 'AI 2', '192.168.1.10' dopo '192.168.1.9', ore e date per pezzi."""
    return tuple((0, int(t)) if t.isdigit() else (1, t.casefold()) for t in _CHUNKS.split(text) if t)


def sort_key(value):
    """Chiave per ordinare una colonna come negli altri programmi: prima i vuoti, poi i
    numeri per valore (anche con l'unita' dopo, "21,5 °C", o in esadecimale, "0x1A"),
    poi il testo in ordine naturale e senza distinguere maiuscole e minuscole."""
    if value is None:
        return (0,)
    if isinstance(value, (bool, int)):
        return (1, int(value), ())
    if isinstance(value, float):
        return (1, value, ()) if not math.isnan(value) else (2, _natural("nan"))
    text = str(value).strip()
    if not text:
        return (0,)
    if _HEX.fullmatch(text):
        return (1, int(text, 16), ())
    match = _NUMBER.match(text)
    if match:
        rest = text[match.end():]
        # "192.168.1.10" e "12:30:05" non sono numeri con l'unita': restano testo
        if not rest or not (rest[0].isdigit() or rest[0] in ".,:"):
            number = match.group().replace(",", ".")
            try:
                number = int(number)
            except ValueError:
                number = float(number)
            return (1, number, _natural(rest.strip()))
    return (2, _natural(text))


def _longest_increasing(values):
    """Le posizioni (in values) di una sottosequenza crescente piu' lunga possibile: le righe
    che restano dove sono quando la tabella si riordina."""
    tails, tails_at, previous = [], [], [-1] * len(values)
    for i, value in enumerate(values):
        k = bisect.bisect_left(tails, value)
        if k == len(tails):
            tails.append(value)
            tails_at.append(i)
        else:
            tails[k] = value
            tails_at[k] = i
        previous[i] = tails_at[k - 1] if k else -1
    out, i = set(), tails_at[-1] if tails_at else -1
    while i >= 0:
        out.add(i)
        i = previous[i]
    return out


@QmlElement
class SortedRows(QAbstractListModel):
    """Le righe di un modello (source) ordinate per un ruolo (role), crescente o decrescente;
    a parita' resta l'ordine del modello. Segue il modello mentre cambia (lettura continua,
    righe aggiunte o tolte) senza ripartire da capo: la vista non torna in cima. Il modello
    non si tocca: chi usa la tabella continua a ragionare con le sue righe (sourceRow)."""

    sourceChanged = Signal()
    roleChanged = Signal()
    descendingChanged = Signal()
    revisionChanged = Signal()       # l'ordine e' cambiato: sourceRow() e viewRow() danno altri numeri
    countChanged = Signal()

    BIG_CHANGE = 1000                # piu' righe aggiunte di cosi': si rifa' la vista da capo
    MOST_MOVES = 200                 # piu' righe da spostare di cosi': idem

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = None
        self._role = ""
        self._role_id = -1
        self._descending = False
        self._revision = 0
        self._keys = []              # la chiave di ogni riga del modello (indice = riga del modello)
        self._order = []             # le righe del modello nell'ordine della vista

    # --- proprieta'
    @Property(QObject, notify=sourceChanged)
    def source(self):
        return self._source

    @source.setter
    def source(self, model):
        if model is self._source:
            return
        self.beginResetModel()
        if self._source is not None:
            for signal, slot in self._links():
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._source = model if isinstance(model, QAbstractItemModel) else None
        if self._source is not None:
            for signal, slot in self._links():
                signal.connect(slot)
        self._find_role()
        self._rebuild()
        self.endResetModel()
        self.sourceChanged.emit()
        self._changed()

    @Property(str, notify=roleChanged)
    def role(self):
        return self._role

    @role.setter
    def role(self, value):
        if value != self._role:
            self._role = value or ""
            self._find_role()
            self.beginResetModel()
            self._rebuild()
            self.endResetModel()
            self._changed()
            self.roleChanged.emit()

    @Property(bool, notify=descendingChanged)
    def descending(self):
        return self._descending

    @descending.setter
    def descending(self, value):
        if bool(value) != self._descending:
            self._descending = bool(value)
            self.beginResetModel()
            self._order = self._sorted()
            self.endResetModel()
            self._changed()
            self.descendingChanged.emit()

    @Property(int, notify=revisionChanged)
    def revision(self):
        return self._revision

    @Property(int, notify=countChanged)
    def count(self):
        return len(self._order)

    @Slot(int, result=int)
    def sourceRow(self, row):
        return self._order[row] if 0 <= row < len(self._order) else -1

    @Slot(int, result=int)
    def viewRow(self, source_row):
        try:
            return self._order.index(source_row)
        except ValueError:
            return -1

    # --- modello Qt
    def roleNames(self):
        return self._source.roleNames() if self._source is not None else {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._order)

    def data(self, index, role=Qt.DisplayRole):
        if self._source is None or not index.isValid() or not 0 <= index.row() < len(self._order):
            return None
        return self._source.data(self._source.index(self._order[index.row()], 0), role)

    # --- interno
    def _links(self):
        m = self._source
        return [(m.modelAboutToBeReset, self.beginResetModel), (m.modelReset, self._on_reset),
                (m.rowsAboutToBeRemoved, self._on_removing), (m.rowsRemoved, self._on_removed),
                (m.rowsInserted, self._on_inserted), (m.dataChanged, self._on_data),
                (m.layoutChanged, self._on_layout), (m.rowsMoved, self._on_layout)]

    def _rows(self):
        return self._source.rowCount() if self._source is not None else 0

    def _find_role(self):
        self._role_id = -1
        if self._source is not None and self._role:
            for role_id, name in self._source.roleNames().items():
                if bytes(name).decode() == self._role:
                    self._role_id = role_id
                    break

    def _key(self, row):
        if self._role_id < 0:
            return (0,)
        items = getattr(self._source, "items", None)          # ListModel: senza passare da data()
        if isinstance(items, list) and isinstance(self._source, ListModel):
            return sort_key(items[row].get(self._role))
        return sort_key(self._source.data(self._source.index(row, 0), self._role_id))

    def _sorted(self):
        keys = self._keys
        return sorted(range(len(keys)), key=keys.__getitem__, reverse=self._descending)

    def _rebuild(self):
        self._keys = [self._key(row) for row in range(self._rows())]
        self._order = self._sorted()

    def _changed(self):
        self._revision += 1
        self.revisionChanged.emit()
        self.countChanged.emit()

    def _resort(self):
        """Il nuovo ordine dopo un cambio di valori, con lo spostamento delle sole righe che
        cambiano posto: un riordino intero (layoutChanged senza VerticalSortHint, che da
        Python non si puo' dare) o un reset riporterebbero la vista in cima."""
        order = self._sorted()
        if order == self._order:
            return
        target = {source_row: row for row, source_row in enumerate(order)}
        stay = _longest_increasing([target[source_row] for source_row in self._order])
        movers = sorted((source_row for row, source_row in enumerate(self._order) if row not in stay),
                        key=target.__getitem__)
        if len(movers) > self.MOST_MOVES:
            self.beginResetModel()
            self._order = order
            self.endResetModel()
            self._changed()
            return
        settled = {self._order[row] for row in stay}
        current = self._order
        for source_row in movers:
            old = current.index(source_row)
            del current[old]
            # davanti alla prima riga gia' a posto che nel nuovo ordine viene dopo
            new = next((row for row, other in enumerate(current)
                        if other in settled and target[other] > target[source_row]), len(current))
            current.insert(old, source_row)
            if new != old:
                self.beginMoveRows(QModelIndex(), old, old, QModelIndex(), new if new < old else new + 1)
                del current[old]
                current.insert(new, source_row)
                self.endMoveRows()
            settled.add(source_row)
        self._order = current
        self._changed()

    def _goes_before(self, a, b):
        ka, kb = self._keys[a], self._keys[b]
        if ka != kb:
            return kb < ka if self._descending else ka < kb
        return a < b

    def _on_reset(self):
        self._find_role()
        self._rebuild()
        self.endResetModel()
        self._changed()

    def _on_layout(self, *args):
        self.beginResetModel()
        self._on_reset()

    def _on_removing(self, parent, first, last):
        """Prima che il modello tolga le righe: si tolgono dalla vista, a blocchi di righe vicine."""
        if parent.isValid():
            return
        rows = sorted((row for row, source_row in enumerate(self._order) if first <= source_row <= last),
                      reverse=True)
        while rows:
            end = start = rows.pop(0)
            while rows and rows[0] == start - 1:
                start = rows.pop(0)
            self.beginRemoveRows(QModelIndex(), start, end)
            del self._order[start:end + 1]
            self.endRemoveRows()

    def _on_removed(self, parent, first, last):
        if parent.isValid():
            return
        gone = last - first + 1
        del self._keys[first:last + 1]
        self._order = [row - gone if row > last else row for row in self._order]
        self._changed()

    def _on_inserted(self, parent, first, last):
        if parent.isValid():
            return
        added = last - first + 1
        if added > self.BIG_CHANGE:
            self.beginResetModel()
            self._rebuild()
            self.endResetModel()
            self._changed()
            return
        self._order = [row + added if row >= first else row for row in self._order]
        self._keys[first:first] = [self._key(row) for row in range(first, last + 1)]
        for source_row in range(first, last + 1):
            low, high = 0, len(self._order)
            while low < high:
                middle = (low + high) // 2
                if self._goes_before(self._order[middle], source_row):
                    low = middle + 1
                else:
                    high = middle
            self.beginInsertRows(QModelIndex(), low, low)
            self._order.insert(low, source_row)
            self.endInsertRows()
        self._changed()

    def _on_data(self, top_left, bottom_right, roles=()):
        first, last = top_left.row(), bottom_right.row()
        if first < 0 or last < first:
            return
        last = min(last, len(self._keys) - 1)
        if self._role_id >= 0 and (not roles or self._role_id in roles):
            moved = False
            for row in range(first, last + 1):
                key = self._key(row)
                if key != self._keys[row]:
                    self._keys[row] = key
                    moved = True
            if moved:
                self._resort()          # poi i valori nuovi, anche delle righe spostate
        rows = [row for row, source_row in enumerate(self._order) if first <= source_row <= last]
        if rows:
            self.dataChanged.emit(self.index(min(rows), 0), self.index(max(rows), 0), list(roles or []))
