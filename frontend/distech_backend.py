"""Controller Distech: EC-gfxProgram da Esplora (7.22), mixin di BacnetBackend.

Dopo il Who-Is `core.distech` riconosce i dispositivi Distech; per quelli su BACnet/IP il
dettaglio del dispositivo e il menu dell'albero hanno "Apri in EC-gfxProgram". L'accesso
(utente, password, HTTPS, porta) si scrive una volta e vale per tutti i controller: ricordato
cifrato su questo PC, oppure solo fino alla chiusura dell'app. La password non va mai nel log
e non torna mai al QML (solo "c'e'" / "non c'e'").

Come SimulatorMixin: Property, Slot e Signal contano per la classe finale BacnetBackend.
"""
from PySide6.QtCore import Property, Signal, Slot

from core import distech, piattaforma
from core.edizione import CURRENT as EDITION
from core.i18n import tr


class DistechMixin:
    distechChanged = Signal()
    gfxOpened = Signal(int, bool, str)          # dispositivo, riuscita, testo per il messaggio
    distechLegacyChanged = Signal()
    distechLegacyRemoved = Signal(bool, str)    # riuscita, testo per il messaggio (mai il contenuto del file)

    def _init_distech(self):
        """BacnetBackend.__init__ lo chiama dopo i suoi campi."""
        self._gfx_handler = ""
        self._distech_access = None             # l'accesso in uso: ricordato o solo per questa sessione
        self._distech_saved = False
        self._distech_legacy = False            # c'e' un vecchio accesso `plain:` da proporre di togliere
        self._distech_legacy_busy = False

        def work():
            # 7.32: un accesso salvato in chiaro dalle versioni fino alla 7.31 si riconosce dal prefisso, su
            # ogni sistema; il contenuto non si legge ne' si scrive nel log
            legacy = distech.legacy_plain(EDITION)
            # 7.32: su Linux ne' EC-gfxProgram ne' la cifratura del PC: si salta, senza errori nel log
            handler = distech.gfx_handler() if piattaforma.supports("distech_open") else None
            access = distech.load(EDITION) if piattaforma.supports("dpapi") else None
            self._ui(self._distech_loaded, handler, access, legacy)

        self._thread(work)

    def _distech_loaded(self, handler, access, legacy=False):
        if legacy and not self._distech_legacy:
            self._distech_legacy = True
            self.log(tr("Distech: su questo PC c'è un accesso salvato da una versione precedente in forma leggibile"),
                     "warning")
            self.distechLegacyChanged.emit()
        self._gfx_handler = handler
        if access is not None and self._distech_access is None:
            self._distech_access = access
            self._distech_saved = True
        self.distechChanged.emit()

    # --- vecchio accesso in forma leggibile (7.32)
    @Property(bool, notify=distechLegacyChanged)
    def distechLegacy(self):
        """True finche' la persona non ha scelto: il dialogo si apre una volta per sessione."""
        return self._distech_legacy

    @Slot()
    def dismissDistechLegacy(self):
        """Annulla: il file resta, l'avviso ricompare alla prossima apertura dell'app (non in questa sessione)."""
        if self._distech_legacy:
            self._distech_legacy = False
            self.distechLegacyChanged.emit()

    @Slot()
    def removeDistechLegacy(self):
        """Conferma: toglie solo il vecchio file `plain:` (ricontrollato nel lavoro)."""
        if not self._distech_legacy or self._distech_legacy_busy:
            return
        self._distech_legacy_busy = True

        def work():
            try:
                done = distech.remove_legacy(EDITION)
                error = ""
            except OSError as exc:
                done, error = False, str(exc)
            except Exception as exc:    # noqa: BLE001 - chi aspetta un esito deve sempre riceverlo
                done, error = False, tr("non riesco a togliere il vecchio accesso salvato: {0}").format(exc.__class__.__name__)
            self._ui(self._distech_legacy_done, done, error)

        self._thread(work)

    def _distech_legacy_done(self, done, error):
        self._distech_legacy_busy = False
        self._distech_legacy = False
        if error:
            self.log(tr("Distech: {0}").format(error), "error")
            self.distechLegacyRemoved.emit(False, error)
        elif done:
            self.log(tr("Distech: vecchio accesso salvato in forma leggibile tolto da questo PC"))
            self.distechLegacyRemoved.emit(True, tr("Vecchio accesso tolto da questo PC"))
        else:
            self.distechLegacyRemoved.emit(True, tr("Il vecchio accesso non c'è più: non c'era niente da togliere"))
        self.distechLegacyChanged.emit()

    # --- dispositivi
    def _distech_row(self, instance):
        return next((d for d in self._devices.items if d["instance"] == int(instance)), None)

    def _gfx_host(self, item):
        if not item or not distech.is_distech(item.get("vendorId"), item.get("vendor", "")):
            return ""
        return distech.ip_host(item.get("rawAddress", ""), item.get("network"), item.get("virtual", False))

    @Slot(int, result=bool)
    def isDistech(self, instance):
        item = self._distech_row(instance)
        return bool(item) and distech.is_distech(item.get("vendorId"), item.get("vendor", ""))

    @Slot(int, result=str)
    def gfxHost(self, instance):
        """L'IP con cui aprire EC-gfxProgram, o "" (non Distech, dietro un router, virtuale)."""
        return self._gfx_host(self._distech_row(instance))

    # --- EC-gfxProgram e accesso
    @Property(bool, notify=distechChanged)
    def gfxInstalled(self):
        return bool(self._gfx_handler)

    @Property("QVariantMap", notify=distechChanged)
    def distechAccess(self):
        """Per il dialogo: mai la password, solo se c'e'."""
        access = self._distech_access or {}
        https = access.get("https", True)
        return {
            "set": bool(access), "saved": self._distech_saved,
            "username": access.get("username", distech.DEFAULT_USER), "https": https,
            "port": str(access.get("port", distech.DEFAULT_PORTS[https])),
            "hasPassword": bool(access.get("password")),
        }

    @Slot(str, str, bool, str, bool, bool, result=str)
    def setDistechAccess(self, username, password, https, port, remember, keep_password):
        """Salva l'accesso; "" se va bene, altrimenti il perche' no. Con keep_password e la password
        vuota resta quella di prima (il dialogo non la mostra mai)."""
        if keep_password and not password and self._distech_access:
            password = self._distech_access.get("password", "")
        try:
            access = distech.check_access(username, password, https, port)
        except ValueError as exc:
            return tr(str(exc))
        self._distech_access = access
        if remember and not piattaforma.supports("dpapi"):
            remember = False        # 7.32: la cifratura del PC e' solo di Windows: l'accesso resta in memoria
        if remember:
            try:
                distech.save(EDITION, access)
            except (OSError, ValueError) as exc:
                self._distech_saved = False
                self.distechChanged.emit()
                return tr("Accesso non salvato su questo PC: {0}").format(exc)
            self._distech_saved = True
            self.log(tr("Distech: accesso con l'utente {0} ricordato su questo PC (password cifrata)")
                     .format(access["username"]), "success")
        else:
            if self._distech_saved:
                distech.remove(EDITION)
            self._distech_saved = False
            self.log(tr("Distech: accesso con l'utente {0} in uso fino alla chiusura dell'app")
                     .format(access["username"]))
        self.distechChanged.emit()
        return ""

    @Slot()
    def forgetDistechAccess(self):
        removed = distech.remove(EDITION)
        had = self._distech_access is not None
        self._distech_access = None
        self._distech_saved = False
        self.distechChanged.emit()
        if removed or had:
            self.log(tr("Distech: accesso dimenticato"))

    @Slot(int, result=str)
    def openGfx(self, instance):
        """Apre EC-gfxProgram collegato al controller. "" se e' partito, "access" se manca
        l'accesso (il QML apre il dialogo), altrimenti il perche' no."""
        instance = int(instance)
        host = self.gfxHost(instance)
        if not host:
            return tr("Il dispositivo non è un controller Distech raggiungibile su BACnet/IP")
        if not self._gfx_handler:
            return tr("EC-gfxProgram non è installato su questo PC")
        if self._distech_access is None:
            return "access"
        access = dict(self._distech_access)
        url = distech.gfx_url(host, access)
        who = self._who(instance)
        if access["password"] and not distech.password_passable(access["password"]):
            note = tr(" (la password ha virgolette o spazi in testa o in coda: te la chiede EC-gfxProgram)")
        elif not access["password"]:
            note = tr(" (senza password: te la chiede EC-gfxProgram)")
        else:
            note = ""
        scheme = "https" if access["https"] else "http"
        self.log(tr("Distech: apertura di EC-gfxProgram su {0} con l'utente {1}{2}")
                 .format(who, access["username"], note) + f" [{scheme}://{host}:{access['port']}]")

        def work():
            try:
                distech.open_gfx(url)
            except OSError as exc:
                self._ui(self._gfx_done, instance, who, str(exc))
                return
            self._ui(self._gfx_done, instance, who, "")

        self._thread(work)
        return ""

    def _gfx_done(self, instance, who, error):
        if error:
            text = tr("EC-gfxProgram non si è aperto: {0}").format(tr(error))
            self.log(tr("Distech: {0}: {1}").format(who, text), "error")
            self.gfxOpened.emit(instance, False, text)
        else:
            self.gfxOpened.emit(instance, True, tr("EC-gfxProgram in apertura su {0}").format(who))
