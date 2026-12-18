#!/bin/sh
set -eu

PREFIX="${HOME}/.local"
BIN="${PREFIX}/bin/magichomectl"
SRC="$(cd "$(dirname "$0")" && pwd)/magichomectl.py"

case "${1:-install}" in
    install)
        mkdir -p "${PREFIX}/bin"
        install -m 755 "$SRC" "$BIN"
        echo "installed $BIN"
        ;;
    uninstall)
        if [ -f "$BIN" ]; then
            rm -f "$BIN"
            echo "removed $BIN"
        else
            echo "$BIN not installed"
        fi
        STATE="${XDG_STATE_HOME:-${HOME}/.local/state}/magichomectl"
        if [ -d "$STATE" ]; then
            rm -rf "$STATE"
            echo "removed $STATE"
        fi
        ;;
    *)
        echo "usage: ./make.sh [install|uninstall]" >&2
        exit 1
        ;;
esac