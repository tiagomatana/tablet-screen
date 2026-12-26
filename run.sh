#!/bin/sh
# Starts the host without installing anything: if adb is missing, a portable copy
# from Google is downloaded next to this script.
set -e
cd "$(dirname "$(readlink -f "$0")")"

if ! command -v adb >/dev/null 2>&1; then
    if [ ! -x .platform-tools/adb ]; then
        [ "$(uname -m)" = x86_64 ] || { echo "Portable adb is x86_64 only: sudo apt install adb"; exit 1; }
        echo "adb not found. Downloading Google's platform-tools into $PWD/.platform-tools"
        echo "Terms of use: https://developer.android.com/studio/terms"
        tmp=$(mktemp -d)
        trap 'rm -rf "$tmp"' EXIT
        wget -q -O "$tmp/tools.zip" https://dl.google.com/android/repository/platform-tools-latest-linux.zip
        unzip -q "$tmp/tools.zip" -d "$tmp"
        rm -rf .platform-tools
        mv "$tmp/platform-tools" .platform-tools
        rm -rf "$tmp"  # exec below skips the EXIT trap
    fi
    PATH="$PWD/.platform-tools:$PATH"
    export PATH
fi

# The system Python: it has the GNOME bindings, a virtualenv usually does not.
exec /usr/bin/python3 -u host/tablet_screen.py
