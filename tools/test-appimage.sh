#!/usr/bin/env bash
# Eseguire sotto Xvfb. Verifica la finestra principale della build, non lo splash.
set -euo pipefail
version=$(tr -d '[:space:]' < VERSION)
export QT_QPA_PLATFORM=xcb QT_QUICK_BACKEND=software
export HOME="$(mktemp -d)"
export XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
"dist/Omni-Scanner-$version-x86_64.AppImage" --appimage-extract-and-run &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
for i in {1..60}; do
    kill -0 "$pid" || exit 1
    if xwininfo -root -tree | grep -F "\"Omni-Scanner $version\""; then
        sleep 2
        kill -0 "$pid"
        exit 0
    fi
    sleep 0.5
done
xwininfo -root -tree
exit 1
