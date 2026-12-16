"""Base dei view-model (7.13.1): il lavoro in sottofondo e il ritorno sull'interfaccia.

Backend (Modbus e app) e BacnetBackend avevano ognuno la sua copia di queste quattro
cose; ora stanno qui:
- `_thread(target, *args)`: il lavoro lungo (rete, file, PowerShell) in un thread daemon,
  cosi' la finestra non si ferma e l'app si chiude anche con un lavoro in corso;
- `_ui(fn, *args)`: dal thread, fn(*args) sul thread dell'interfaccia (un segnale Qt in
  coda); se il view-model non c'e' piu' (app in chiusura) non succede niente;
- `_run_on_ui`: esegue fn; un errore non chiude l'app, finisce nel log con `ui_error_text`.
"""
import threading

from PySide6.QtCore import QObject, Signal, Slot

from core.i18n import N_, tr


class ViewModel(QObject):
    _invoke = Signal(object)
    # il testo dell'errore nel log (le sottoclassi lo cambiano, per esempio con "BACnet: ")
    ui_error_text = N_("Errore interno UI: {0}: {1}")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._invoke.connect(self._run_on_ui)

    def _ui(self, fn, *args):
        try:
            self._invoke.emit(lambda: fn(*args))
        except RuntimeError:
            pass        # app in chiusura: il view-model non c'e' piu', il worker finisce da solo

    @Slot(object)
    def _run_on_ui(self, fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - un errore dell'interfaccia non deve chiudere l'app
            self.log(tr(self.ui_error_text).format(type(exc).__name__, exc), "error")

    # il testo dell'errore di un lavoro in sottofondo finito con un'eccezione imprevista
    thread_error_text = N_("Errore interno nel lavoro in sottofondo: {0}: {1}")

    def _thread(self, target, *args):
        # Revisione 7.18.4: un'eccezione imprevista faceva morire il thread in silenzio (nell'exe
        # non c'e' la console) e chi aspettava l'esito, per esempio un dialogo di scrittura,
        # restava occupato per sempre. Ora finisce nel log; chi aspetta un esito ha comunque il
        # suo `except Exception` nel lavoro
        def run():
            try:
                target(*args)
            except Exception as exc:  # noqa: BLE001 - l'ultima rete: il motivo va nel log
                self._ui(self.log, tr(self.thread_error_text).format(type(exc).__name__, exc), "error")

        threading.Thread(target=run, daemon=True).start()

    def log(self, message, level="info"):
        raise NotImplementedError
