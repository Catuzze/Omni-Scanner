import configparser
import sys
from dataclasses import dataclass, field
from pathlib import Path


def portable_folder(executable):
    folder = Path(executable).parent
    return folder / "Data" if (folder / "portable.flag").is_file() else None


PORTABLE = portable_folder(sys.executable) if getattr(sys, "frozen", False) else None
_BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
FOLDER = _BASE / "edizioni"
DEFAULT = "omni"
_TRUE = {"si", "sì", "yes", "true", "1"}


@dataclass(frozen=True)
class Edition:
    id: str
    folder: Path
    name: str               # nome mostrato
    exe: str                # nome dell'exe, di dist, dell'installer e dei file di log
    publisher: str
    author: str             # 7.15.1: chi ha scritto il software (copyright); l'editore lo distribuisce
    signature: str          # sotto il nome nella barra laterale
    organization: str       # impostazioni (QSettings)
    data_dir: str           # %LOCALAPPDATA%\<data_dir>
    format: str             # prefisso dei file salvati: "<format>-monitor"
    formats: tuple          # prefissi che l'app apre: il suo e quelli delle altre edizioni
    demo_brand: str
    app_id: str
    releases_repo: str      # "" = aggiornamenti spenti
    manual: str             # 7.17: nome del PDF del manuale nelle release ("" = nessun manuale)
    symbol: str
    splash_logo: bool
    splash_signature: bool
    look: dict = field(repr=False)      # la sezione [aspetto] intera (tools/icons.mjs)
    dark: dict = field(repr=False)
    light: dict = field(repr=False)

    def path(self, name):
        return self.folder / name

    def file_format(self, kind):
        """'monitor' -> '<formato>-monitor': il formato dei file che salva."""
        return f"{self.format}-{kind}"

    def reads_format(self, value, kind):
        """True se l'app sa aprire un file con questo formato (anche delle altre edizioni)."""
        return value in {f"{prefix}-{kind}" for prefix in self.formats}


def available():
    """Le edizioni presenti: nell'exe una sola, nei sorgenti tutte."""
    if not FOLDER.is_dir():
        return []
    return sorted(p.name for p in FOLDER.iterdir() if (p / "edizione.ini").is_file())


def load(ident):
    folder = FOLDER / ident
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str                  # textMuted resta textMuted
    if not parser.read(folder / "edizione.ini", encoding="utf-8-sig"):
        raise RuntimeError(f"edizione sconosciuta: {ident!r} (manca {folder / 'edizione.ini'})")
    product, look = parser["prodotto"], parser["aspetto"]
    prefix = product["formato"]
    others = [p.strip() for p in product.get("formati_letti", "").split(",") if p.strip()]
    return Edition(
        id=ident, folder=folder,
        name=product["nome"], exe=product["exe"], publisher=product["editore"],
        author=product.get("autore", "").strip() or product["editore"],
        signature=product["firma"], organization=product["organizzazione"],
        data_dir=product["cartella_dati"], format=prefix, formats=(prefix, *others),
        demo_brand=product["marca_demo"], app_id=product["app_id"],
        releases_repo=product.get("aggiornamenti", "").strip(),
        manual=product.get("manuale", "").strip(),
        symbol=look["simbolo"],
        splash_logo=look.get("logo_avvio", "no").strip().lower() in _TRUE,
        splash_signature=look.get("firma_avvio", "no").strip().lower() in _TRUE,
        look=dict(look), dark=dict(parser["scuro"]), light=dict(parser["chiaro"]),
    )


def _chosen():
    found = available()
    if getattr(sys, "frozen", False) and len(found) == 1:
        return found[0]
    return DEFAULT


CURRENT = load(_chosen())
ID = CURRENT.id
NAME = CURRENT.name
EXE = CURRENT.exe
PUBLISHER = CURRENT.publisher
ORGANIZATION = CURRENT.organization
DATA_DIR = CURRENT.data_dir
DEMO_BRAND = CURRENT.demo_brand
RELEASES_REPO = CURRENT.releases_repo


def main():
    """python -m core.edizione <voce> [edizione]: stampa una voce di [prodotto]
    (o id, cartella), per build.bat e il workflow."""
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    edition = load(sys.argv[2]) if len(sys.argv) > 2 else CURRENT
    key = sys.argv[1]
    if key == "id":
        print(edition.id)
    elif key == "elenco":
        print(" ".join(available()))
    else:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(edition.path("edizione.ini"), encoding="utf-8-sig")
        print(parser["prodotto"][key])


if __name__ == "__main__":
    main()
