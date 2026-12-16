"""Aiuto per il QML (7.17): `backend.aiuto`.

- il manuale in PDF della versione installata, locale o dalla release pubblica (core/updates.py);
- i termini d'uso e le licenze dei componenti di terze parti (core/legale.py), letti in
  sottofondo la prima volta che si aprono;
- "Segnala un problema": uno zip con descrizione, diagnostica e log recenti
  (core/segnalazione.py), sul Desktop; l'app non lo manda a nessuno.
"""
from pathlib import Path

from PySide6.QtCore import Property, QStandardPaths, QUrl, Signal, Slot

from core import edizione, legale, segnalazione, updates
from core.i18n import N_, language, tr
from frontend.viewmodel import ViewModel


class HelpModel(ViewModel):
    legalChanged = Signal()
    reportChanged = Signal()
    ui_error_text = N_("Aiuto: errore interno: {0}: {1}")

    def __init__(self, log, diagnostics, log_folder, open_url, repo, parent=None):
        """log(messaggio, livello), diagnostics() -> testo, log_folder() -> Path,
        open_url(url) e repo() -> canale degli aggiornamenti: vengono dal Backend, che nelle
        prove li sostituisce (nessuna prova apre davvero il browser)."""
        super().__init__(parent)
        self._manuals = edizione._BASE / "manuals"
        self._sink = log
        self._diagnostics = diagnostics
        self._log_folder = log_folder
        self._open = open_url
        self._repo = repo
        self.report_folder = None           # None = il Desktop; le prove usano una cartella temporanea
        self._terms = ""
        self._third_party = ""
        self._legal_lang = None             # lingua dei testi gia' letti
        self._legal_loading = False
        self._report_state = ""             # working | done | error
        self._report_message = ""
        self._report_path = ""

    def log(self, message, level="info"):
        self._sink(message, level)

    # ------------------------------------------------------------------ manuale
    @Property(bool, constant=True)
    def manualAvailable(self):
        """L'edizione ha il manuale in PDF nelle release (voce manuale di edizione.ini)."""
        return bool(updates.manual_url(self._repo()))

    @Slot()
    def openManual(self):
        name = updates.MANUAL
        if language() == "en" and name.endswith("-IT.pdf"):
            name = name[:-7] + "-EN.pdf"
        if name and (self._manuals / name).is_file():
            self._open(QUrl.fromLocalFile(str(self._manuals / name)).toString())
            return
        url = updates.manual_url(self._repo(), name)
        if not url:
            self.log(tr("Il manuale non è disponibile per questa edizione."), "warning")
            return
        self.log(tr("Apro il manuale nel browser (serve internet): {0}").format(url))
        self._open(url)

    @Slot()
    def openKoFi(self):
        self._open("https://ko-fi.com/catalindodu")

    # ------------------------------------------------------------------ termini e licenze
    @Property(str, notify=legalChanged)
    def termsText(self):
        return self._terms

    @Property(str, notify=legalChanged)
    def thirdPartyText(self):
        return self._third_party

    @Property(bool, notify=legalChanged)
    def legalLoading(self):
        return self._legal_loading

    @Slot()
    def loadLegal(self):
        lang = language()
        if self._legal_loading or (self._legal_lang == lang and self._terms):
            return
        self._legal_loading = True
        self.legalChanged.emit()
        self._thread(self._read_legal, lang)

    def _read_legal(self, lang):
        try:
            terms, third_party = legale.terms(lang=lang), legale.third_party()
        except OSError as exc:
            self._ui(self._legal_failed, str(exc))
            return
        self._ui(self._legal_read, lang, terms, third_party)

    def _legal_read(self, lang, terms, third_party):
        self._terms, self._third_party, self._legal_lang = terms, third_party, lang
        self._legal_loading = False
        self.legalChanged.emit()

    def _legal_failed(self, reason):
        self._legal_loading = False
        self.legalChanged.emit()
        self.log(tr("Termini e licenze non leggibili: {0}").format(reason), "error")

    # ------------------------------------------------------------------ segnala un problema
    @Property(str, notify=reportChanged)
    def reportState(self):
        return self._report_state

    @Property(str, notify=reportChanged)
    def reportMessage(self):
        return self._report_message

    @Property(str, notify=reportChanged)
    def reportPath(self):
        return self._report_path

    @Slot()
    def resetReport(self):
        if self._report_state != "working":
            self._set_report("", "", "")

    def _destination(self):
        if self.report_folder is not None:
            return Path(self.report_folder)
        for kind in (QStandardPaths.DesktopLocation, QStandardPaths.DocumentsLocation):
            place = QStandardPaths.writableLocation(kind)
            if place:
                return Path(place)
        return Path.home()

    @Slot(str)
    def createReport(self, description):
        if self._report_state == "working":
            return
        # la diagnostica legge lo stato dell'app: qui, sul thread dell'interfaccia
        diagnostics = self._diagnostics()
        self._set_report("working", tr("Preparo il file…"), "")
        self._thread(self._write_report, self._destination(), description, diagnostics, self._log_folder())

    def _write_report(self, folder, description, diagnostics, log_folder):
        try:
            path = segnalazione.create(folder, description, diagnostics, log_folder)
        except OSError as exc:
            self._ui(self._report_failed, folder, str(exc))
            return
        self._ui(self._report_done, path)

    def _report_done(self, path):
        self._set_report("done", tr("Creato {0} in {1}. Mandalo a chi ti segue per l'app, "
                                    "per esempio allegato a una mail.").format(path.name, path.parent), str(path))
        self.log(tr("Segnalazione pronta: {0}").format(path), "success")
        self._open(QUrl.fromLocalFile(str(path.parent)).toString())

    def _report_failed(self, folder, reason):
        self._set_report("error", tr("Non riesco a scrivere in {0}: {1}").format(folder, reason), "")
        self.log(tr("Segnalazione non creata: {0}").format(reason), "error")

    def _set_report(self, state, message, path):
        self._report_state, self._report_message, self._report_path = state, message, path
        self.reportChanged.emit()
