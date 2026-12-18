#!/bin/sh
set -eu

BIN="${HOME}/.local/bin/magichomectl"

if [ -f "$BIN" ]; then
    rm -f "$BIN"
    echo "removed $BIN"
else
    echo "$BIN not installed"
fi