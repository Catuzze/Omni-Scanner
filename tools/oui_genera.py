"""Rigenera core/oui.tsv.gz, i produttori delle schede di rete per prefisso del MAC.

I dati vengono dal registro pubblico della IEEE Registration Authority:
- MA-L (blocchi grandi, prefisso di 24 bit): https://standards-oui.ieee.org/oui/oui.csv
- MA-M (blocchi medi, 28 bit): https://standards-oui.ieee.org/oui28/mam.csv
- MA-S (blocchi piccoli, 36 bit): https://standards-oui.ieee.org/oui36/oui36.csv
- IAB (i blocchi piccoli di prima, 36 bit, dentro 00-50-C2 e 40-D8-55):
  https://standards-oui.ieee.org/iab/iab.csv

MA-L e' obbligatorio; MA-M, MA-S e IAB si aggiungono se si scaricano. Il file scritto ha una riga
"PREFISSO<TAB>Produttore" per prefisso (6, 7 o 9 cifre esadecimali maiuscole), in ordine, e
prima una riga di commento con fonte e conteggi. E' compresso con gzip senza data e senza nome
del file: dallo stesso registro escono sempre gli stessi byte.

Uso (dalla radice del repository):
    python tools/oui_genera.py                    scarica e scrive core/oui.tsv.gz
    python tools/oui_genera.py --da CARTELLA      usa oui.csv, mam.csv, oui36.csv, iab.csv
                                                  gia' scaricati
    python tools/oui_genera.py --uscita FILE      scrive altrove

Nomi: spazi ripuliti e forma societaria finale tolta ("Cisco Systems, Inc" -> "Cisco Systems",
"Siemens AG" -> "Siemens"), solo con l'elenco fisso SUFFIXES e solo in fondo al nome; se dopo
resterebbe meno di due lettere si tiene il nome intero. Non si tengono i blocchi "Private"
(assegnati senza nome pubblico) e i blocchi grandi intestati alla IEEE stessa: sono divisi in
blocchi medi e piccoli assegnati ad altri (vince il prefisso piu' lungo), e per un blocco piccolo
assegnato dopo questo file il nome "IEEE Registration Authority" sarebbe fuorviante: meglio
nessun nome.
"""
import argparse
import csv
import gzip
import io
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "core" / "oui.tsv.gz"
BASE_URL = "https://standards-oui.ieee.org/"
# (registro, file, cifre esadecimali del prefisso, obbligatorio)
REGISTRIES = (("MA-L", "oui/oui.csv", 6, True),
              ("MA-M", "oui28/mam.csv", 7, False),
              ("MA-S", "oui36/oui36.csv", 9, False),
              ("IAB", "iab/iab.csv", 9, False))
HEADER = ["Registry", "Assignment", "Organization Name", "Organization Address"]
# Sotto questi numeri il file scaricato non e' il registro (pagina d'errore, download a meta')
MINIMUM = {"MA-L": 20000, "MA-M": 1000, "MA-S": 1000, "IAB": 1000}
IEEE_RA = "IEEE Registration Authority"
USER_AGENT = "oui_genera/1.0 (registro pubblico IEEE)"
TIMEOUT_S = 120

# Forme societarie che si possono togliere dalla fine del nome. Ogni voce e' una parola intera
# (prima ci deve essere uno spazio o una virgola); punti e spazi interni sono facoltativi.
SUFFIXES = (
    "Inc", "Incorporated", "Corp", "Corporation", "Co", "Ltd", "Limited", "LLC", "L L C",
    "LLP", "PLC", "GmbH", "GmbH & Co KG", "GmbH & Co", "mbH", "AG", "KG", "SE", "S p A", "SpA",
    "S r l", "Srl", "S A", "SA", "S A S", "SAS", "S L", "SL", "S A U", "SAU", "B V", "BV",
    "N V", "NV", "Oy", "Oyj", "AB", "A/S", "ApS", "AS", "ASA", "Pty", "Pte", "Sdn Bhd", "Bhd",
    "K K", "KK", "Ltda", "S de R L", "S A de C V", "SA de CV", "de C V", "sro", "s r o", "a s",
    "Sp z o o", "Kft", "Zrt", "d o o", "SARL", "S a r l", "EURL", "GesmbH", "OU", "UAB",
)


def _suffix_pattern():
    words = []
    for suffix in sorted(SUFFIXES, key=len, reverse=True):
        parts = [re.escape(p) for p in suffix.split()]
        # fra le parti: niente, un punto, uno spazio o tutti e due ("S.p.A.", "S. p. A", "SpA")
        words.append(r"\.?\s*".join(parts) + r"\.?")
    return re.compile(r"[\s,]+(?:" + "|".join(words) + r")\s*[.,]*\s*$", re.IGNORECASE)


_SUFFIX = _suffix_pattern()


def clean_name(raw):
    """Il nome con gli spazi ripuliti e le forme societarie finali tolte (anche piu' d'una:
    "Co., Ltd.", "GmbH & Co. KG"). Si tocca il nome solo dove una forma dell'elenco combacia:
    dopo si tolgono virgole e congiunzioni rimaste in fondo ("Foo & Co." -> "Foo"), mai il
    punto di un'abbreviazione. Se il risultato non avrebbe almeno due lettere resta il nome
    intero."""
    name = " ".join(raw.split())
    short = name
    while True:
        cut = _SUFFIX.sub("", short)
        if cut == short:
            break
        short = cut.rstrip(" ,;&+-")
    return short if sum(ch.isalpha() for ch in short) >= 2 else name


def parse(text, registry, digits):
    """Le righe (prefisso, nome ripulito) di un CSV del registro. Un formato inatteso ferma
    tutto con ValueError: meglio nessun file nuovo che uno sbagliato."""
    rows = csv.reader(io.StringIO(text))
    header = next(rows, None)
    if header != HEADER:
        raise ValueError(f"{registry}: intestazione inattesa {header!r}")
    out = []
    for n, row in enumerate(rows, 2):
        if not row:
            continue
        if len(row) != 4 or row[0] != registry:
            raise ValueError(f"{registry}: riga {n} inattesa {row!r}")
        prefix = row[1].strip().upper()
        if len(prefix) != digits or any(c not in "0123456789ABCDEF" for c in prefix):
            raise ValueError(f"{registry}: riga {n}, prefisso non valido {row[1]!r}")
        name = " ".join(row[2].split())
        if not name or name.lower() == "private":
            continue
        out.append((prefix, name))
    if len(out) < MINIMUM[registry]:
        raise ValueError(f"{registry}: solo {len(out)} righe, il file non sembra il registro")
    return out


def build(registries):
    """Da {registro: [(prefisso, nome)]} alle righe del file, in ordine.

    Un prefisso ripetuto (capita nei blocchi piu' vecchi) tiene tutti i nomi, in ordine
    alfabetico, separati da " / ". I blocchi grandi intestati alla IEEE non si scrivono."""
    names = {}
    for registry, _path, _digits, _required in REGISTRIES:
        for prefix, name in registries.get(registry, ()):
            if len(prefix) == 6 and name == IEEE_RA:
                continue
            names.setdefault(prefix, set()).add(clean_name(name))
    return [f"{prefix}\t{' / '.join(sorted(names[prefix], key=lambda v: (v.casefold(), v)))}"
            for prefix in sorted(names)]


def write(lines, counts, target):
    head = "# Produttori per prefisso del MAC, dal registro pubblico della IEEE Registration " \
           "Authority (" + ", ".join(f"{r} {n}" for r, n in counts.items()) + ")"
    data = ("\n".join([head] + lines) + "\n").encode("utf-8")
    buffer = io.BytesIO()
    # mtime=0 e nessun nome di file: stessi dati = stessi byte
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, compresslevel=9, mtime=0) as gz:
        gz.write(data)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(buffer.getvalue())
    tmp.replace(target)
    return len(data), len(buffer.getvalue())


def _download(path):
    request = urllib.request.Request(BASE_URL + path, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        return response.read()


def _read(name, folder):
    if folder is not None:
        file = Path(folder) / Path(name).name
        return file.read_bytes() if file.is_file() else None
    return _download(name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--da", help="cartella con oui.csv, mam.csv, oui36.csv e iab.csv")
    parser.add_argument("--uscita", default=str(OUTPUT), help="file da scrivere")
    args = parser.parse_args(argv)
    registries, counts = {}, {}
    for registry, name, digits, required in REGISTRIES:
        try:
            raw = _read(name, args.da)
            if raw is None:
                raise FileNotFoundError(name)
            rows = parse(raw.decode("utf-8-sig"), registry, digits)
        except Exception as exc:
            if required:
                print(f"{registry}: non riuscito ({exc}). Nessun file scritto.", file=sys.stderr)
                return 1
            print(f"{registry}: saltato ({exc})", file=sys.stderr)
            continue
        registries[registry], counts[registry] = rows, len(rows)
        print(f"{registry}: {len(rows)} blocchi")
    lines = build(registries)
    size, packed = write(lines, counts, args.uscita)
    print(f"Scritto {args.uscita}: {len(lines)} prefissi, {size} byte, compresso {packed} byte")
    return 0


if __name__ == "__main__":
    sys.exit(main())
