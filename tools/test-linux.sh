#!/usr/bin/env bash
# Prova un pacchetto Linux gia' fatto: riga di comando con una lettura Modbus vera, poi l'app sotto
# Xvfb finche' compare la finestra principale (non il radar), con una schermata.
# Uso: tools/test-linux.sh <file .AppImage, oppure "installato" per il .deb> [schermata.png]
# Servono: xvfb-run (xauth), xwininfo e, per la schermata, import (ImageMagick).
set -euo pipefail
version="$(tr -d '[:space:]' < "$(dirname "${BASH_SOURCE[0]}")/../VERSION")"
schermata="${2:-}"
# un contenitore puo' non avere FUSE
export APPIMAGE_EXTRACT_AND_RUN=1
if [ "$1" = installato ]; then APP=(omniscanner); OMNI=(omni); else APP=("$(readlink -f "$1")"); OMNI=("${APP[0]}" omni); fi

echo "==> riga di comando"
uscita="$("${OMNI[@]}" --version)"
echo "$uscita"
[[ "$uscita" == *"$version"* ]]
"${OMNI[@]}" sim modbus --interface 127.0.0.1 --port 5020 --duration 30 &
sim=$!
letto=no
for _ in $(seq 20); do
    sleep 1
    uscita="$("${OMNI[@]}" modbus read --host 127.0.0.1 --port 5020 --address 3 --format json 2>/dev/null || true)"
    if [[ "$uscita" == *'"value": 3'* ]]; then echo "$uscita"; letto=si; break; fi
done
kill "$sim" 2>/dev/null || true
wait "$sim" || true
[ "$letto" = si ] || { echo "lettura Modbus non riuscita" >&2; exit 1; }
"${OMNI[@]}" capture --list

echo "==> finestra"
export HOME="$(mktemp -d)" QT_QUICK_BACKEND=software
unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME
prova='
"$0" & pid=$!
for _ in $(seq 120); do
    sleep 0.5
    kill -0 "$pid" 2>/dev/null || { echo "app chiusa da sola"; exit 1; }
    if xwininfo -root -tree | grep -F "\"Omni-Scanner $VERSIONE\""; then
        sleep 5
        kill -0 "$pid" || exit 1
        [ -z "$SCHERMATA" ] || import -window root "$SCHERMATA"
        kill "$pid"; wait "$pid" 2>/dev/null
        exit 0
    fi
done
xwininfo -root -tree; kill "$pid"; exit 1'
VERSIONE="$version" SCHERMATA="$schermata" xvfb-run -a -s "-screen 0 1500x980x24" bash -c "$prova" "${APP[0]}"
echo "==> a posto"
