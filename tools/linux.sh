#!/usr/bin/env bash
# Pacchetti per Linux a 64 bit (x86_64), in dist/:
#   Omni-Scanner-<versione>-x86_64.AppImage   un file solo, senza installazione
#   omni-scanner_<versione>_amd64.deb         Debian, Ubuntu e derivate (con dipendenze e menu)
# Contengono l'app e la riga di comando `omni` (Linux.spec). Girano da glibc della macchina che
# li costruisce in su: il workflow usa Ubuntu 22.04 (glibc 2.35), quindi Ubuntu 22.04+, Debian 12+,
# Fedora 36+.
#
# Uso: tools/linux.sh
# Variabili: PYTHON (3.13), VENV (ambiente da usare o creare), APPIMAGETOOL e APPIMAGE_RUNTIME
# (file gia' scaricati, se github.com non si raggiunge).
# Servono sulla macchina: dpkg-deb e le librerie di Qt per X11 e Wayland, che finiscono nel pacchetto:
#   libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-shape0
#   libxcb-xkb1 libxkbcommon-x11-0 libwayland-cursor0 libwayland-egl1 libpcap0.8 libegl1 libgl1
# e per la AppImage: curl, file, desktop-file-utils
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
ROOT="$PWD"
PYTHON="${PYTHON:-python3}"
BUILD="$ROOT/build/linux"
VENV="${VENV:-$BUILD/venv}"
VERSION="$(tr -d '[:space:]' < VERSION)"
export SCANNER_EDIZIONE="${SCANNER_EDIZIONE:-omni}"
EDIZIONE="edizioni/$SCANNER_EDIZIONE"

[ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ] || { echo "Solo su Linux x86_64." >&2; exit 1; }

# nome, exe e autore dell'edizione: il codice non nomina mai un prodotto
{ read -r NOME; read -r EXE; read -r AUTORE; read -r REPO; } < <("$PYTHON" - "$EDIZIONE/edizione.ini" <<'PY'
import configparser, sys
c = configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8")
print(*(c["prodotto"][k] for k in ("nome", "exe", "autore", "aggiornamenti")), sep="\n")
PY
)
ID="${EXE,,}"                                   # omniscanner: menu, icona, finestra
PACCHETTO="$(tr ' ' '-' <<< "${NOME,,}")"       # omni-scanner: nome del .deb
IMMAGINE="$ROOT/dist/${NOME// /_}-$VERSION-x86_64.AppImage"
# 7.33.0-beta1 -> 7.33.0~beta1: per apt una beta viene prima della versione definitiva
VERSIONE_DEB="${VERSION/-/\~}"
# nel nome del file niente "~": GitHub lo cambierebbe negli allegati della release
DEB="$ROOT/dist/${PACCHETTO}_${VERSION}_amd64.deb"

mkdir -p "$BUILD" dist
if [ ! -x "$VENV/bin/python" ]; then
    "$PYTHON" -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --quiet -r requirements-frontend.txt pyinstaller

echo "==> $NOME $VERSION: app e riga di comando"
"$VENV/bin/python" -m PyInstaller --clean --noconfirm --log-level WARN \
    --workpath "$BUILD/pyi" --distpath "$BUILD/dist" Linux.spec
APP="$BUILD/dist/$EXE"

# le licenze delle librerie di sistema finite nel pacchetto (terze-parti.txt, punto 12)
LICENZE="$APP/_internal/licenze-linux"
mkdir -p "$LICENZE"
for libreria in "$APP"/_internal/*.so*; do
    pacchetto="$(dpkg-query -S "*/$(basename "$libreria")" 2>/dev/null | sed -n '1s/[:,].*//p' || true)"
    if [ -n "$pacchetto" ] && [ -f "/usr/share/doc/$pacchetto/copyright" ]; then
        cp -L "/usr/share/doc/$pacchetto/copyright" "$LICENZE/$pacchetto.txt"
    fi
done
[ -f "$LICENZE/libpcap0.8.txt" ] || [ -f "$LICENZE/libpcap0.8t64.txt" ] || { echo "Mancano le licenze delle librerie." >&2; exit 1; }

# menu, icona e scheda per i negozi di applicazioni: uguali nei due pacchetti
menu() {   # $1 = cartella usr, $2 = comando
    local icone="$1/share/icons/hicolor/256x256/apps"
    mkdir -p "$1/share/applications" "$1/share/metainfo" "$icone"
    cp "$EDIZIONE/anteprima-256.png" "$icone/$ID.png"
    cat > "$1/share/applications/$ID.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$NOME
GenericName=Modbus and BACnet field tool
GenericName[it]=Strumento Modbus e BACnet
Comment=Modbus, BACnet and network tools for technicians
Comment[it]=Modbus, BACnet e strumenti di rete per tecnici
Exec=$2
Icon=$ID
Terminal=false
Categories=Network;
Keywords=modbus;bacnet;rs485;bms;scanner;
StartupWMClass=$NOME
DESKTOP
    cat > "$1/share/metainfo/$ID.metainfo.xml" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>io.github.${REPO/\//.}</id>
  <name>$NOME</name>
  <summary>Modbus, BACnet and network tools for technicians</summary>
  <summary xml:lang="it">Modbus, BACnet e strumenti di rete per tecnici</summary>
  <metadata_license>CC0-1.0</metadata_license>
  <project_license>GPL-3.0-only</project_license>
  <developer id="$(tr 'A-Z' 'a-z' <<< "io.github.${REPO%%/*}")"><name>$AUTORE</name></developer>
  <description>
    <p>Read, write, monitor and simulate Modbus and BACnet devices, scan the network and capture packets.</p>
    <p xml:lang="it">Leggi, scrivi, controlla e simula dispositivi Modbus e BACnet, cerca nella rete e cattura i pacchetti.</p>
  </description>
  <launchable type="desktop-id">$ID.desktop</launchable>
  <url type="homepage">https://github.com/$REPO</url>
  <url type="bugtracker">https://github.com/$REPO/issues</url>
  <content_rating type="oars-1.1"/>
  <releases><release version="$VERSIONE_DEB" date="$(date -u +%F)"/></releases>
</component>
XML
}

echo "==> AppImage"
APPDIR="$BUILD/AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib"
cp -a "$APP" "$APPDIR/usr/lib/$EXE"
menu "$APPDIR/usr" "$EXE"
cp "$APPDIR/usr/share/applications/$ID.desktop" "$APPDIR/"
cp "$EDIZIONE/anteprima-256.png" "$APPDIR/$ID.png"
ln -s "$ID.png" "$APPDIR/.DirIcon"
cat > "$APPDIR/AppRun" <<APPRUN
#!/bin/sh
# "omni" come primo argomento, o un collegamento al file con quel nome: la riga di comando
here="\$(dirname "\$(readlink -f "\$0")")/usr/lib/$EXE"
if [ "\$1" = omni ]; then shift; exec "\$here/omni" "\$@"; fi
if [ "\$(basename "\${ARGV0:-}")" = omni ]; then exec "\$here/omni" "\$@"; fi
exec "\$here/$EXE" "\$@"
APPRUN
chmod +x "$APPDIR/AppRun"
strumento() {   # $1 = file gia' scaricato o "", $2 = indirizzo, $3 = dove metterlo
    if [ -n "$1" ]; then cp "$1" "$3"; elif [ ! -s "$3" ]; then curl -fsSL --retry 3 -o "$3" "$2"; fi
}
strumento "${APPIMAGETOOL:-}" "https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage" "$BUILD/appimagetool"
strumento "${APPIMAGE_RUNTIME:-}" "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64" "$BUILD/runtime"
chmod +x "$BUILD/appimagetool"
rm -f "$IMMAGINE"
ARCH=x86_64 "$BUILD/appimagetool" --appimage-extract-and-run --no-appstream \
    --runtime-file "$BUILD/runtime" "$APPDIR" "$IMMAGINE" > "$BUILD/appimagetool.log" 2>&1 \
    || { cat "$BUILD/appimagetool.log"; exit 1; }
chmod +x "$IMMAGINE"

echo "==> .deb"
RADICE="$BUILD/deb"
rm -rf "$RADICE"
mkdir -p "$RADICE/opt/$PACCHETTO" "$RADICE/usr/bin" "$RADICE/usr/share/doc/$PACCHETTO" "$RADICE/DEBIAN"
cp -a "$APP/." "$RADICE/opt/$PACCHETTO/"
menu "$RADICE/usr" "$ID"
ln -s "/opt/$PACCHETTO/$EXE" "$RADICE/usr/bin/$ID"
ln -s "/opt/$PACCHETTO/omni" "$RADICE/usr/bin/omni"
cat > "$RADICE/usr/share/doc/$PACCHETTO/copyright" <<TESTO
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: $NOME
Source: https://github.com/$REPO

Files: *
Copyright: $AUTORE
License: GPL-3
 On Debian systems the full text is in /usr/share/common-licenses/GPL-3.
 Third-party components and their licenses are listed in
 /opt/$PACCHETTO/_internal/frontend/assets/licenze/terze-parti.txt
TESTO
chmod -R u=rwX,go=rX "$RADICE"
GLIBC="$(ldd --version | sed -n '1s/.* //p')"
cat > "$RADICE/DEBIAN/control" <<CONTROL
Package: $PACCHETTO
Version: $VERSIONE_DEB
Architecture: amd64
Maintainer: $AUTORE <noreply@github.com>
Installed-Size: $(du -sk --exclude=DEBIAN "$RADICE" | cut -f1)
Depends: libc6 (>= $GLIBC), libstdc++6, libgcc-s1, zlib1g, libegl1, libgl1, libx11-6, libx11-xcb1, libxcb1, libfontconfig1, libfreetype6, libexpat1, libdrm2, libgbm1, libwayland-client0, iproute2, iputils-ping
Recommends: pkexec | policykit-1, xdg-desktop-portal, xdg-utils
Section: net
Priority: optional
Homepage: https://github.com/$REPO
Description: Modbus, BACnet and network tools for technicians
 Read, write, monitor and simulate Modbus TCP/RTU and BACnet IP/MSTP
 devices, scan the network and capture packets. Includes the omni command.
CONTROL
dpkg-deb --build --root-owner-group -Zxz "$RADICE" "$DEB" > /dev/null

echo "==> fatto"
du -h "$IMMAGINE" "$DEB"
