"""I testi da tradurre dell'app (7.0) e cosa manca nel dizionario inglese.

    python tools/lingua.py mancanti     # testi senza traduzione, con file e riga
    python tools/lingua.py avanzati     # voci del dizionario che nessuno usa piu'

Lo usa anche tests/test_lingua.py. Le regole (vedi core/i18n.py):
- Python: tr("testo {0}").format(x); le tabelle con N_("testo"), tradotte con
  tr() dove si usano; plural(n, "parola", "parole") traduce le due parole;
- QML: qsTr("testo ") + x, oppure qsTr("testo %1").arg(x); i valori fissi
  mostrati (opzioni di Segmented e AppCombo, schede) passano da qsTr da soli;
- core/lingua_en.py: EN = {"testo italiano": "English text"}; SAME = i testi
  che in inglese restano uguali (sigle, nomi di protocollo).
"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

PY_FILES = ["main_qt.py"] + [f"{folder}/{name}" for folder in ("core", "frontend", "omni_cli")
                             for name in sorted(os.listdir(os.path.join(ROOT, folder)))
                             if name.endswith(".py") and name != "lingua_en.py"]
QML_DIR = os.path.join(ROOT, "frontend", "qml")

# qsTr("...") o qsTr('...'), con le sequenze di escape di JavaScript; con il
# secondo argomento (qsTr("Proprietà", "campo")) la voce e' "Proprietà|campo"
_QSTR = re.compile(r"""qsTr\(\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')\s*(?:,\s*"((?:[^"\\]|\\.)*)"\s*)?[,)]""")
# i valori fissi che Segmented e AppCombo mostrano con qsTr(valore): gli array
# fatti solo di testi (opzioni, schede, modelli delle tendine)
_ITEM = r"""(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')"""
_ARRAY = re.compile(r"\[(\s*" + _ITEM + r"(?:\s*,\s*" + _ITEM + r")*\s*)\]")
_STRING = re.compile(r""""((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'""")
_WORDY = re.compile(r"[a-zà-ÿ]{2}")


def _unescape_js(text):
    def repl(match):
        code = match.group(1)
        if code.startswith("u") and len(code) == 5:
            return chr(int(code[1:], 16))
        return {"n": "\n", "t": "\t", "r": "\r"}.get(code, code)
    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)", repl, text)


def _line_of(source, offset):
    return source.count("\n", 0, offset) + 1


def _call_name(call):
    func = call.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""


def _constants(node):
    """Le costanti di testo di un argomento: "a", oppure "a" if x else "b"."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return _constants(node.body) + _constants(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [text for value in node.values for text in _constants(value)]
    return []


def python_texts():
    """{testo: ["file:riga", ...]} dei tr(), N_() e plural() del codice Python."""
    out = {}
    for rel in PY_FILES:
        source = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name in ("tr", "N_") and node.args:
                texts = _constants(node.args[0])
            elif name == "plural" and len(node.args) >= 3:
                texts = _constants(node.args[1]) + _constants(node.args[2])
                if len(texts) == 2 and texts[0] == texts[1]:
                    # parola uguale al singolare e al plurale ('record'): il plurale
                    # inglese sta in "record|plurale" (core.i18n.plural)
                    texts.append(texts[0] + "|plurale")
            else:
                continue
            for text in texts:
                if text:
                    out.setdefault(text, []).append(f"{rel}:{node.lineno}")
    return out


def qml_texts():
    """{testo: ["file:riga", ...]} dei qsTr() e dei valori fissi delle opzioni."""
    out = {}
    for name in sorted(os.listdir(QML_DIR)):
        if not name.endswith(".qml"):
            continue
        source = open(os.path.join(QML_DIR, name), encoding="utf-8").read()
        for match in _QSTR.finditer(source):
            text = _unescape_js(match.group(1) if match.group(1) is not None else match.group(2))
            if match.group(3):
                text += "|" + _unescape_js(match.group(3))
            if text:
                out.setdefault(text, []).append(f"frontend/qml/{name}:{_line_of(source, match.start())}")
        for match in _ARRAY.finditer(source):
            for item in _STRING.finditer(match.group(1)):
                text = _unescape_js(item.group(1) if item.group(1) is not None else item.group(2))
                # parole (non codici come "analog-value", "N", "9600", icone)
                if (_WORDY.search(text) and not re.fullmatch(r"[a-z0-9\-]+", text)
                        and not re.match(r"(Ctrl|Alt|Shift)\+", text)
                        and not any(0xE000 <= ord(ch) <= 0xF8FF for ch in text)):
                    out.setdefault(text, []).append(f"frontend/qml/{name}:{_line_of(source, match.start())}")
    return out


def data_texts():
    """Testi che arrivano al QML da tabelle Python mostrate con qsTr(valore)."""
    from core import automap, bacnet_sim, decoding
    out = {}
    for text in bacnet_sim.sim_texts():
        out.setdefault(text, []).append("core/bacnet_sim.py (Demo)")
    for _threshold, level in automap.LEVELS:
        out.setdefault(level, []).append("core/automap.py (LEVELS)")
    for kind in decoding.SIGNAL_KINDS:
        out.setdefault(kind, []).append("core/decoding.py (SIGNAL_KINDS)")
    return out


def all_texts():
    out = {}
    for source in (python_texts(), qml_texts(), data_texts()):
        for text, where in source.items():
            out.setdefault(text, []).extend(where)
    return out


def missing():
    from core.lingua_en import EN, SAME
    return {text: where for text, where in all_texts().items() if text not in EN and text not in SAME}


def unused():
    from core.lingua_en import EN, SAME
    used = all_texts()
    return sorted(text for text in list(EN) + list(SAME) if text not in used)


def placeholders(text):
    """I segnaposto di un testo: {0}, {1:.1f} (Python) e %1, %2 (QML)."""
    python = sorted(re.findall(r"(?<!\{)\{[^{}]*\}(?!\})", text))
    qml = sorted(re.findall(r"%\d", text))
    return python, qml


def qml_keywords():
    """[(parola, "prefix"|"contains")] delle prove del QML sui messaggi del
    backend: msg.indexOf(qsTr("parola")) === 0 oppure >= 0."""
    out = set()
    for name in sorted(os.listdir(QML_DIR)):
        if name.endswith(".qml"):
            source = open(os.path.join(QML_DIR, name), encoding="utf-8").read()
            for match in re.finditer(r"""indexOf\(qsTr\("((?:[^"\\]|\\.)*)"\)\)\s*(===\s*0|>=\s*0)""", source):
                out.add((_unescape_js(match.group(1)), "prefix" if match.group(2).startswith("=") else "contains"))
    return sorted(out)


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "mancanti"
    if command == "mancanti":
        items = missing()
        for text, where in sorted(items.items(), key=lambda kv: kv[1][0]):
            print(f"{where[0]}\t{text!r}")
        print(f"{len(items)} testi senza traduzione", file=sys.stderr)
    elif command == "avanzati":
        for text in unused():
            print(repr(text))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
