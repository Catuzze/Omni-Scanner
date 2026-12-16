"""Termini d'uso e licenze di terze parti (7.17), senza Qt.

I testi stanno in frontend/assets/licenze/:
- termini.txt (italiano) e termini.en.txt: un modello con {nome}, {autore}, {editore} e
  {titolari}, riempito con l'edizione (il codice comune non nomina un prodotto). Le righe che
  cominciano con "[editore] " restano solo quando a distribuire l'edizione e' un altro;
- terze-parti.txt: l'elenco dei componenti con i testi completi delle loro licenze.

build.bat scrive i termini dell'edizione per la pagina della licenza dell'installer:
    python -m core.legale installer build\\termini-<edizione>.txt
"""
import re
import sys
from pathlib import Path

from .edizione import CURRENT, _BASE

FOLDER = _BASE / "frontend" / "assets" / "licenze"
THIRD_PARTY = FOLDER / "terze-parti.txt"
_EDITOR_LINE = "[editore] "
_TITLE = re.compile(r"^\d+\. \S")


def terms(edition=CURRENT, lang="it"):
    """I termini d'uso dell'edizione, nella lingua dell'interfaccia (italiano se manca)."""
    path = FOLDER / ("termini.en.txt" if lang == "en" else "termini.txt")
    if not path.is_file():
        path = FOLDER / "termini.txt"
    other = edition.publisher != edition.author
    both = (" and " if lang == "en" else " e ").join((edition.author, edition.publisher))
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(_EDITOR_LINE):
            if not other:
                continue
            line = line[len(_EDITOR_LINE):]
        lines.append(line)
    text = _paragraphs(lines)
    for key, value in (("{nome}", edition.name), ("{autore}", edition.author),
                       ("{editore}", edition.publisher), ("{titolari}", both if other else edition.author)):
        text = text.replace(key, value)
    return text


def _paragraphs(lines):
    """Nel file il testo va a capo a 95 colonne (si legge bene nel repository); la finestra
    dell'app e la pagina dell'installer vanno a capo da sole: un paragrafo per riga, il titolo
    di ogni punto ("1. Licenza d'uso") su una riga sua."""
    out, paragraph = [], []

    def close():
        if paragraph:
            out.append(" ".join(paragraph))
            paragraph.clear()

    for line in lines:
        line = line.strip()
        if not line:
            close()
            out.append("")
        elif _TITLE.match(line):
            close()
            out.append(line)
        else:
            paragraph.append(line)
    close()
    return "\n".join(out).strip() + "\n"


def third_party():
    return THIRD_PARTY.read_text(encoding="utf-8")


def write_installer_terms(target, edition=CURRENT, lang="it"):
    """I termini per Inno Setup (LicenseFile): UTF-8 con BOM e a capo di Windows, se no le
    lettere accentate escono storte."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(terms(edition, lang), encoding="utf-8-sig", newline="\r\n")
    return target


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "installer":
        raise SystemExit(__doc__)
    target = write_installer_terms(sys.argv[2])
    print(target)
    print(write_installer_terms(target.with_suffix(".en.txt"), lang="en"))


if __name__ == "__main__":
    main()
