"""Filtro per i file Qt del pacchetto Windows."""
import re

# L'hook di PySide6 copia TUTTI i moduli QML (WebEngine, 3D, Charts, Location,
# VirtualKeyboard, stili Material/Fluent/...) e le DLL da cui dipendono: ~340 MB.
# L'interfaccia importa solo QtQuick, QtQuick.Controls.Basic, QtQuick.Layouts e
# QtQuick.Dialogs: teniamo quelli (con le loro dipendenze) e scartiamo il resto.
# Dopo una modifica agli import QML: ricompilare e lanciare tools/check_dist.py.
QML_KEEP = (
    "QtQml/qmldir", "QtQml/plugins.qmltypes", "QtQml/qmlplugin.dll",
    "QtQml/Models/", "QtQml/WorkerScript/",
    "QtQuick/qmldir", "QtQuick/plugins.qmltypes", "QtQuick/qtquick2plugin.dll",
    "QtQuick/Controls/qmldir", "QtQuick/Controls/plugins.qmltypes",
    "QtQuick/Controls/qtquickcontrols2plugin.dll",
    "QtQuick/Controls/Basic/", "QtQuick/Controls/impl/",
    "QtQuick/Templates/", "QtQuick/Layouts/", "QtQuick/Window/", "QtQuick/Shapes/",
    "QtQuick/Dialogs/",
)
PLUGIN_KEEP = (
    "platforms/qwindows.dll", "imageformats/qsvg.dll", "imageformats/qico.dll",
    "iconengines/qsvgicon.dll",
)
# DLL Qt usate solo dai moduli scartati (verificato con tools/check_dist.py).
DLL_DROP = re.compile(
    r"^PySide6/(opengl32sw\.dll|Qt6(WebEngine|WebChannel|WebView|WebSockets|Pdf|3D|Quick3D"
    r"|Charts|Graphs|DataVisualization|Location|Positioning|Multimedia|SpatialAudio"
    r"|VirtualKeyboard|Sensors|Scxml|StateMachine|RemoteObjects|TextToSpeech|Test|QuickTest"
    r"|Bluetooth|Nfc|SerialBus|SerialPort|Sql|Designer|Help|UiTools|Concurrent|Xml"
    r"|ShaderTools|QuickTimeline|QuickParticles|QuickEffects|QuickVectorImage|LabsAnimation"
    r"|LabsPlatform|LabsFolderListModel|LabsQmlModels|LabsSettings|LabsSharedImage|LabsWavefrontMesh"
    r"|QuickControls2(Fusion|Imagine|Material|Universal|FluentWinUI3|Windows)"
    r"|Widgets|PrintSupport|OpenGLWidgets|SvgWidgets|QuickWidgets|Core5Compat"
    r"|NetworkAuth|HttpServer|Protobuf|Grpc|QmlLocalStorage|QmlXmlListModel"
    r")[^/]*\.dll)$|^lib(crypto|ssl)-3-x64\.dll$",
    re.IGNORECASE,
)


def keep(dest):
    d = dest.replace("\\", "/")
    if d.startswith("PySide6/qml/"):
        return d[len("PySide6/qml/"):].startswith(QML_KEEP)
    if d.startswith("PySide6/plugins/"):
        return d[len("PySide6/plugins/"):] in PLUGIN_KEEP
    if d.startswith("PySide6/translations/"):
        return False    # nessun QTranslator: l'interfaccia e' gia' in italiano
    return not DLL_DROP.search(d)
