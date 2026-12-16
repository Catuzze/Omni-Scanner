"""7.13: come l'utente ha sistemato l'interfaccia ("Personalizza").

- le pagine di ogni sezione nella barra laterale: in che ordine e quali nascoste;
- le schede (Card con cardKey) delle pagine: nascoste, compresse, e l'ordine dentro il loro
  gruppo (le schede sorelle nello stesso contenitore);
- 7.13.1: le schede allungate in verticale (trascinando il bordo in basso): l'altezza minima
  scelta (`height`), quella che avevano prima (`base`, la pagina si allunga della differenza)
  e, per le schede affiancate, il gruppo della riga (`row`: nella riga conta la piu' alta);
- 7.13.1: l'altezza dei pannelli fuori dalle pagine (`panels`: il Log aperto);
- 7.17.1: la barra laterale a comparsa (`sidebarAuto`): a riposo solo le icone, si apre passandoci
  sopra. Senza la voce (come in origine) la barra e' fissa e aperta.

Tutto in QSettings, chiave layout/v1, in JSON. In QML: backend.layout. Le letture (cardHidden,
pageOrder, ...) vanno legate a `revision`, che cambia a ogni modifica, cosi' le binding si
ricalcolano: `(backend.layout.revision, backend.layout.cardHidden(key))`. Le altezze cambiano
anche mentre si trascina, senza salvare: quelle letture vanno legate anche a `heightRevision`.
"""
import json

from PySide6.QtCore import Property, QObject, QSettings, Signal, Slot

SETTINGS_KEY = "layout/v1"


class LayoutPrefs(QObject):
    changed = Signal()
    editingChanged = Signal()
    heightsChanged = Signal()

    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self._settings = settings if settings is not None else QSettings()
        self._editing = False
        self._revision = 0
        self._height_revision = 0
        self._data = self._load()

    # ------------------------------------------------------------------ archivio
    def _load(self):
        try:
            data = json.loads(str(self._settings.value(SETTINGS_KEY, "") or "{}"))
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        for name in ("pages", "cards", "groups", "panels"):
            if not isinstance(data.get(name), dict):
                data[name] = {}
        if data.get("sidebarAuto") is not True:
            data.pop("sidebarAuto", None)
        return data

    def _save(self):
        self._settings.setValue(SETTINGS_KEY, json.dumps(self._data, sort_keys=True))
        self._revision += 1
        self.changed.emit()
        self._height_revision += 1
        self.heightsChanged.emit()

    def _card(self, key):
        return self._data["cards"].get(key) or {}

    def _set_card(self, key, name, value, explicit=False):
        if not key:
            return
        card = dict(self._card(key))
        if value:
            card[name] = True
        elif name == "collapsed" and explicit:
            card[name] = False          # 7.18.2: "aperta" scelta dal tecnico su una scheda che parte compressa
        else:
            card.pop(name, None)
        if card:
            self._data["cards"][key] = card
        else:
            self._data["cards"].pop(key, None)
        self._save()

    def _section(self, section):
        return self._data["pages"].get(section) or {}

    # ------------------------------------------------------------------ in QML
    @Property(int, notify=changed)
    def revision(self):
        return self._revision

    @Property(bool, notify=editingChanged)
    def editing(self):
        return self._editing

    @Slot(bool)
    def setEditing(self, on):
        if bool(on) != self._editing:
            self._editing = bool(on)
            self.editingChanged.emit()

    @Property(bool, notify=changed)
    def customized(self):
        return any(self._data[name] for name in ("pages", "cards", "groups", "panels", "sidebarAuto")
                   if name in self._data)

    # --- 7.17.1: barra laterale fissa (come in origine) o a comparsa
    @Property(bool, notify=changed)
    def sidebarAuto(self):
        return bool(self._data.get("sidebarAuto"))

    @Slot(bool)
    def setSidebarAuto(self, on):
        if bool(on) == self.sidebarAuto:
            return
        if on:
            self._data["sidebarAuto"] = True
        else:
            self._data.pop("sidebarAuto", None)
        self._save()

    # --- pagine della barra laterale
    @Slot(str, result="QVariantList")
    def pageOrder(self, section):
        return list(self._section(section).get("order") or [])

    @Slot(str, result="QVariantList")
    def hiddenPages(self, section):
        return list(self._section(section).get("hidden") or [])

    @Slot(str, "QVariantList")
    def setPageOrder(self, section, keys):
        entry = dict(self._section(section))
        entry["order"] = [str(k) for k in keys]
        self._data["pages"][section] = entry
        self._save()

    @Slot(str, str, bool)
    def setPageHidden(self, section, key, hidden):
        entry = dict(self._section(section))
        names = [k for k in entry.get("hidden") or [] if k != key]
        if hidden:
            names.append(key)
        entry["hidden"] = names
        self._data["pages"][section] = entry
        self._save()

    # --- schede
    @Slot(str, result=bool)
    def cardHidden(self, key):
        return bool(self._card(key).get("hidden"))

    @Slot(str, result=bool)
    def cardCollapsed(self, key):
        return bool(self._card(key).get("collapsed"))

    @Slot(str, result=int)
    def cardCollapsedState(self, key):
        """7.18.2: -1 se il tecnico non ha mai scelto (vale quello che decide la pagina), 0 o 1."""
        value = self._card(key).get("collapsed")
        return -1 if value is None else int(bool(value))

    @Slot(str, bool)
    def setCardHidden(self, key, hidden):
        self._set_card(key, "hidden", hidden)

    @Slot(str, bool)
    def setCardCollapsed(self, key, collapsed):
        self._set_card(key, "collapsed", collapsed)

    @Slot(str)
    def setCardOpen(self, key):
        """7.18.2: riaperta dal tecnico una scheda che parte compressa (defaultCollapsed in
        Card.qml): "aperta" si ricorda, se no al prossimo avvio tornerebbe compressa."""
        self._set_card(key, "collapsed", False, explicit=True)

    # --- 7.13.1: schede allungate
    @Property(int, notify=heightsChanged)
    def heightRevision(self):
        return self._height_revision

    @Slot(str, result=int)
    def cardHeight(self, key):
        return self._int(self._card(key).get("height"))

    @Slot(str, result=int)
    def cardBase(self, key):
        return self._int(self._card(key).get("base"))

    @Slot(str, result=str)
    def cardRow(self, key):
        return str(self._card(key).get("row") or "")

    @staticmethod
    def _int(value):
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError):
            return 0

    def _put_height(self, key, height, base, row):
        card = {k: v for k, v in self._card(key).items() if k not in ("height", "base", "row")}
        height, base = self._int(height), self._int(base)
        if height > base:                  # piu' bassa di prima: di nuovo com'era
            card.update(height=height, base=base)
            if row:
                card["row"] = str(row)
        if card:
            self._data["cards"][key] = card
        else:
            self._data["cards"].pop(key, None)

    @Slot(str, int, int, str)
    def previewCardHeight(self, key, height, base, row):
        """Mentre si trascina: l'altezza cambia subito, si salva solo al rilascio."""
        if key:
            self._put_height(key, height, base, row)
            self._height_revision += 1
            self.heightsChanged.emit()

    @Slot(str, int, int, str)
    def setCardHeight(self, key, height, base, row):
        """L'altezza minima della scheda (0: quella di partenza); base: l'altezza di prima."""
        if key:
            self._put_height(key, height, base, row)
            self._save()

    # --- 7.13.1: pannelli (il Log aperto)
    @Slot(str, result=int)
    def panelHeight(self, key):
        return self._int(self._data["panels"].get(key))

    def _put_panel(self, key, height):
        height = self._int(height)
        if height:
            self._data["panels"][key] = height
        else:
            self._data["panels"].pop(key, None)

    @Slot(str, int)
    def previewPanelHeight(self, key, height):
        if key:
            self._put_panel(key, height)
            self._height_revision += 1
            self.heightsChanged.emit()

    @Slot(str, int)
    def setPanelHeight(self, key, height):
        """L'altezza del pannello (0: quella di partenza)."""
        if key:
            self._put_panel(key, height)
            self._save()

    @Slot(str, result="QVariantList")
    def groupOrder(self, group):
        return list(self._data["groups"].get(group) or [])

    @Slot(str, "QVariantList")
    def setGroupOrder(self, group, keys):
        if group:
            self._data["groups"][group] = [str(k) for k in keys]
            self._save()

    # --- ripristino
    @Slot(str)
    def resetPage(self, prefix):
        """Le schede di una pagina (cardKey che comincia con "prefisso/") come in origine."""
        start = prefix + "/"
        self._data["cards"] = {k: v for k, v in self._data["cards"].items() if not k.startswith(start)}
        self._data["groups"] = {g: v for g, v in self._data["groups"].items()
                                if not any(part.startswith(start) for part in g.split("|"))}
        self._save()

    @Slot(str)
    def resetSection(self, section):
        """Le pagine di una sezione nella barra laterale come in origine."""
        self._data["pages"].pop(section, None)
        self._save()

    @Slot()
    def resetAll(self):
        self._data = {"pages": {}, "cards": {}, "groups": {}, "panels": {}}
        self._save()
