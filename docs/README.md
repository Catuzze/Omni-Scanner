# Generare le guide

Modifica insieme [italiano](manuale-it.md) e [inglese](manuale-en.md). Ogni titolo di primo livello apre una pagina. Usa una riga per paragrafo, titoli di secondo livello, immagini e note con `>`. Il generatore sostituisce `{version}` con il numero in VERSION.

Su Linux con Python 3.12 o successivo, LibreOffice Writer, Liberation Sans e Poppler, dalla radice del progetto esegui

```sh
python -m pip install python-docx
python tools/manuali.py
soffice --headless --convert-to pdf --outdir build/manuali build/manuali/*.docx
```

Per aggiornare le immagini installa anche le dipendenze in requirements-frontend.txt e pytest, poi esegui

```sh
export PYTHONPATH=.:tests QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
SCANNER_LANG=it python tools/schermate.py
SCANNER_LANG=en python tools/schermate.py
```

Verifica schermate, indice e interruzioni di pagina. Il workflow Windows verifica le otto pagine per lingua e pubblica i quattro file con la release. Se aggiungi capitoli aggiorna anche il controllo in CI.
