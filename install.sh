#!/bin/sh
set -eu

PREFIX="${HOME}/.local"
BIN="${PREFIX}/bin"
SRC="$(cd "$(dirname "$0")" && pwd)/mh_control.py"

mkdir -p "$BIN"
install -m 755 "$SRC" "$BIN/magichomectl"
echo "installed $BIN/magichomectl"