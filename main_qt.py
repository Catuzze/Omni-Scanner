import faulthandler
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEventLoop, QMetaObject, Qt, QTimer, QUrl, qInstallMessageHandler
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle

from core import edizione, piattaforma
from core.logfiles import DailyLog
from core.version import VERSION
from frontend.theme import Theme
from core.i18n import tr
# frontend.backend (pymodbus, seriale, rete: il grosso del caricamento) si
# importa in main(), quando il radar di caricamento e' gia' a schermo

STARTED = time.perf_counter()
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
QML_DIR = BASE_DIR / "frontend" / "qml"
# un file al giorno in %LOCALAPPDATA%\<cartella dell'edizione>\log (core/logfiles.py): lo
# stesso del log dell'app, scrivibile anche con l'app in Program Files
if edizione.PORTABLE:
    from PySide6.QtCore import QSettings
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(edizione.PORTABLE))
    os.environ["SCANNER_LOG_DIR"] = str(edizione.PORTABLE / "log")
    os.environ["SCANNER_DATI_DIR"] = str(edizione.PORTABLE)
FILE_LOG = DailyLog()
_splash = []   # schermata di caricamento aperta: [finestra, componente]


def _log(text, level="info"):
    FILE_LOG.write(text, level)


def _thread_exception(args):
    """Revisione 7.18.4: un'eccezione in un thread che non e' di un view-model (motore, cattura,
    simulatore) andava su stderr, che nell'exe non c'e': ora va nel log su file, con il percorso."""
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread else "?"
    details = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).rstrip()
    _log(tr("Errore interno nel thread {0}: {1}").format(name, details), "error")


threading.excepthook = _thread_exception


def _linux_alert(text):
    """Aperta dal menu l'app non ha un terminale: il messaggio esce con la finestra del desktop."""
    title = tr("{app} - errore").format(app=edizione.NAME)
    for command in (["zenity", "--error", "--no-markup", "--title", title, "--text", text],
                    ["kdialog", "--title", title, "--error", text],
                    ["notify-send", title, text]):
        if shutil.which(command[0]):
            subprocess.Popen(command, start_new_session=True)
            return


def _linux_platform():
    """Prima di creare l'app. X11 (anche dentro Wayland, con XWayland) per primo: li' radar e
    finestra si possono centrare; Wayland diretto se X11 non c'e'. Le finestre Apri e Salva sono
    quelle del desktop se il servizio che le apre (il portale) e' installato, se no quelle di Qt."""
    if not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "xcb;wayland" if os.environ.get("DISPLAY") else "wayland;xcb"
    if getattr(sys, "frozen", False) and not os.environ.get("QT_QPA_PLATFORMTHEME"):
        share = Path("/usr/share")
        if (share / "dbus-1/services/org.freedesktop.portal.Desktop.service").exists() \
                and any((share / "xdg-desktop-portal/portals").glob("*.portal")):
            os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"


def _alert(text):
    """Messaggio d'errore visibile anche senza console (exe windowed)."""
    _log(text, "error")
    _close_splash()   # e' sempre in primo piano: coprirebbe il messaggio
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, tr("{0}\n\nDettagli in:\n{1}").format(text, FILE_LOG.current_path),
                                         tr("{app} - errore").format(app=edizione.NAME), 0x10)
    else:
        print(text, file=sys.stderr)
        _linux_alert(text)


# 7.22: chiudendo l'app Qt smonta l'interfaccia e ogni elemento prova a leggere tema e font che
# non ci sono piu': migliaia di "Cannot read property 'c' of null" in un secondo (8244 righe e
# 1.3 MB nel log di un utente, a un aggiornamento). Durante la chiusura si contano soltanto.
_QT_CLOSING = {"on": False, "count": 0}


def _qt_message(mode, context, message):
    if _QT_CLOSING["on"]:
        _QT_CLOSING["count"] += 1
        return
    _log(f"Qt: {message}", "warning")


def _qt_closing_started():
    _QT_CLOSING["on"] = True


def _qt_closing_done():
    count = _QT_CLOSING["count"]
    if count:
        _log(tr("Chiusura: {0} avvisi Qt dell'interfaccia mentre si chiudeva, non scritti uno per uno").format(count), "info")


def _start_screen():
    """Schermo dove si aprono radar e finestra: il principale. Con SCANNER_SCHERMO=secondario
    (gli avvii di prova di tools/check_dist.py nelle build sul PC dell'utente, 7.14.1) il primo
    schermo che non e' il principale, se c'e': cosi' la build non copre il monitor dove
    l'utente sta lavorando o giocando."""
    primary = QGuiApplication.primaryScreen()
    if os.environ.get("SCANNER_SCHERMO", "").strip().lower() == "secondario" and primary is not None:
        for screen in QGuiApplication.screens():
            if screen.name() != primary.name():
                return screen
    return primary


def _fit_to_screen(window):
    """La finestra nasce 1440x900: su un portatile 1366x768, o su un 1920x1080
    con lo zoom di Windows al 125% (1536x864 utili), usciva dallo schermo e il
    log finiva sotto la barra delle applicazioni. Si riduce allo spazio libero
    dello schermo e si centra, prima che il ciclo degli eventi la disegni."""
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        return
    area = screen.availableGeometry()
    title_bar = 40   # la barra del titolo non fa parte della finestra Qt
    width = max(window.minimumWidth(), min(window.width(), area.width()))
    height = max(window.minimumHeight(), min(window.height(), area.height() - title_bar))
    window.resize(width, height)
    window.setPosition(area.x() + max(0, (area.width() - width) // 2),
                       area.y() + title_bar + max(0, (area.height() - title_bar - height) // 2))


def _seconds_since_launch():
    """Secondi dal doppio clic. Su Windows dall'ora di creazione del processo,
    quindi compreso l'avvio di Python che precede main_qt; altrove da quando
    main_qt e' stato importato."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            created, exited, kernel, user, now = (wintypes.FILETIME() for _ in range(5))
            if kernel32.GetProcessTimes(kernel32.GetCurrentProcess(), ctypes.byref(created), ctypes.byref(exited),
                                        ctypes.byref(kernel), ctypes.byref(user)):
                kernel32.GetSystemTimeAsFileTime(ctypes.byref(now))
                ticks = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime   # noqa: E731
                return (ticks(now) - ticks(created)) / 1e7
        except (OSError, AttributeError):
            pass
    return time.perf_counter() - STARTED


def _watch_startup(seconds=30):
    """Se l'avvio si blocca, dopo `seconds` scrive nel log su file dove sono
    fermi i thread Python (faulthandler). started() in main() lo disarma."""
    try:
        FILE_LOG.folder.mkdir(parents=True, exist_ok=True)
        stream = open(FILE_LOG.current_path, "a", encoding="utf-8")
        faulthandler.dump_traceback_later(seconds, exit=False, file=stream)
        return stream
    except (OSError, ValueError, RuntimeError):
        return None


def _on_first_frame(window, callback, timeout_ms=3000):
    """callback(drawn) una volta sola: drawn=True quando la finestra ha
    disegnato il primo fotogramma, False se dopo timeout_ms non e' arrivato."""
    called = []

    def once(drawn=True):
        if called:
            return
        called.append(True)
        try:
            window.frameSwapped.disconnect(once)
        except (RuntimeError, TypeError):
            pass
        callback(drawn)
    # frameSwapped arriva dal thread di disegno: si risponde nel thread principale
    window.frameSwapped.connect(once, Qt.QueuedConnection)
    QTimer.singleShot(timeout_ms, lambda: once(False))


def _round_corners(window):
    """Windows 11: angoli arrotondati come le altre finestre (Windows 10 ignora)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        round_ = ctypes.c_int(2)   # DWMWA_WINDOW_CORNER_PREFERENCE = DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(window.winId())), 33,
                                                   ctypes.byref(round_), ctypes.sizeof(round_))
    except (OSError, AttributeError):
        pass


def _show_splash(app, engine):
    """Apre il radar di caricamento (Splash.qml) e aspetta che sia a schermo.
    Da li' gira nel thread di disegno, anche mentre questo thread importa il
    backend e carica Main.qml. None se non si puo' aprire: si va avanti senza."""
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(QML_DIR / "Splash.qml")))
    splash = component.create()
    if splash is None:
        _log(tr("Schermata di caricamento non disponibile: ") + component.errorString().strip(), "warning")
        return None
    _splash[:] = [splash, component]
    splash.setProperty("version", VERSION)
    screen = _start_screen()
    if screen is not None:
        splash.setScreen(screen)
        center = screen.availableGeometry().center()
        splash.setPosition(center.x() - splash.width() // 2, center.y() - splash.height() // 2)
    drawn = []
    _on_first_frame(splash, drawn.append, timeout_ms=1500)
    splash.show()
    _round_corners(splash)
    while not drawn:
        app.processEvents(QEventLoop.AllEvents, 20)
    return splash


def _close_splash():
    if _splash:
        splash = _splash[0]
        splash.close()
        splash.deleteLater()
        _splash.clear()


def _open_after_splash(window, splash, shown):
    """Mostra la finestra solo a radar nascosto, poi sfuma il primo fotogramma."""
    window.setProperty("curtain", 1.0)
    ready_at = _seconds_since_launch()

    def reveal(drawn):
        if window.metaObject().indexOfMethod("reveal()") >= 0:
            QMetaObject.invokeMethod(window, "reveal")
        shown(ready_at, drawn)

    def open_window():
        # Non creare la finestra nativa prima della fine del radar.
        splash.hide()
        _on_first_frame(window, reveal, timeout_ms=2000)
        window.show()
        window.requestActivate()
        QTimer.singleShot(0, _close_splash)

    splash.done.connect(open_window)
    QMetaObject.invokeMethod(splash, "finish")


def _load_fonts():
    fonts_dir = BASE_DIR / "frontend" / "assets" / "fonts"
    for font in sorted([*fonts_dir.glob("*.ttf"), *fonts_dir.glob("*.otf")]):
        if QFontDatabase.addApplicationFont(str(font)) < 0:
            _log(tr("Font non caricato: {0}").format(font.name), "warning")


def main():
    piattaforma.restore_environment()
    watchdog = _watch_startup()
    qInstallMessageHandler(_qt_message)
    # l'edizione (core/edizione.py) decide nome, impostazioni, icona e colori
    QCoreApplication.setOrganizationName(edizione.ORGANIZATION)
    QCoreApplication.setApplicationName(edizione.NAME)
    if piattaforma.LINUX:
        _linux_platform()
        QGuiApplication.setDesktopFileName(edizione.EXE.lower())     # icona e nome nella barra del desktop
    QQuickStyle.setStyle("Basic")   # stile personalizzabile: la grafica è tutta nostra
    app = QGuiApplication(sys.argv)
    app.setApplicationVersion(VERSION)
    from frontend.i18n import install as install_language
    install_language()                   # 7.0: la lingua scelta, gia' per il radar di avvio
    app.setWindowIcon(QIcon(str(edizione.CURRENT.path("app.ico"))))
    _load_fonts()
    font = QFont("Poppins")
    font.setPixelSize(13)
    # Poppins con l'hinting di Windows ha spaziature irregolari ("regis tri"):
    # senza hinting le lettere restano nelle posizioni disegnate dal font
    font.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(font)

    theme = Theme()
    engine = QQmlApplicationEngine()
    qml_errors = []
    engine.warnings.connect(lambda ws: qml_errors.extend(w.toString() for w in ws))
    engine.rootContext().setContextProperty("theme", theme)
    # il radar a schermo il prima possibile; si spegne dalla palette comandi
    splash = _show_splash(app, engine) if theme.intro else None
    splash_at = _seconds_since_launch()

    from frontend.backend import Backend
    backend = Backend(file_log=FILE_LOG)
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("bacnet", backend.bacnet)
    backend.i18n.attach(engine)          # 7.0: cambiando lingua il QML si ritraduce

    qml_file = QML_DIR / "Main.qml"
    if not qml_file.exists():
        _alert(tr("File interfaccia non trovato:\n{0}").format(qml_file))
        return 2
    if splash is not None:
        engine.setInitialProperties({"visible": False})   # compare alla fine del radar
    engine.load(QUrl.fromLocalFile(str(qml_file)))
    if not engine.rootObjects():
        for err in qml_errors:
            _log(f"QML: {err}", "error")
        _alert(tr("Impossibile caricare l'interfaccia QML.\n\n") + "\n".join(qml_errors[:8]))
        return 2
    window = engine.rootObjects()[0]
    screen = _start_screen()
    if screen is not None:
        window.setScreen(screen)
    _fit_to_screen(window)

    def started(ready_at, drawn):
        faulthandler.cancel_dump_traceback_later()
        now = _seconds_since_launch()
        if splash is None:
            text = tr("finestra pronta dopo {0:.1f} s").format(now)
        else:
            ready = f"{ready_at:.1f} s" if ready_at is not None else "?"
            text = tr("radar a schermo dopo {0:.1f} s, finestra pronta dopo {1}, app a schermo dopo {2:.1f} s").format(splash_at, ready, now)
        _log(tr("Avvio: {0}").format(text) + ("" if drawn else tr(" (senza aspettare il primo fotogramma)")))
    if splash is not None:
        _open_after_splash(window, splash, started)
    else:
        _on_first_frame(window, lambda drawn: started(None, drawn))
    backend.startUpdateCheck()   # qualche secondo dopo, in sottofondo
    code = app.exec()
    _qt_closing_started()
    if watchdog is not None:
        watchdog.close()
    backend.shutdown()
    del engine
    _qt_closing_done()
    FILE_LOG.close()
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        _alert(tr("Errore imprevisto all'avvio:\n\n") + traceback.format_exc(limit=5))
        raise SystemExit(1)
