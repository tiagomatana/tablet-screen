#!/bin/sh
# Starts the host without installing anything (no root needed). What is missing is
# fetched into folders next to this script: GStreamer packages from the Ubuntu
# archive into .deps/, and a portable adb from Google into .platform-tools/.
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

PACKAGES="python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base
gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly"

use_local_deps() {
    lib="$PWD/.deps/usr/lib/$(uname -m)-linux-gnu"
    export LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export GST_PLUGIN_PATH="$lib/gstreamer-1.0"
    export GI_TYPELIB_PATH="$lib/girepository-1.0"
    export PYTHONPATH="$PWD/.deps/usr/lib/python3/dist-packages"
    export GST_REGISTRY="$PWD/.deps/registry.bin"
}

# Prints what is missing and fails if anything is.
check_gstreamer() {
    /usr/bin/python3 - <<'PY'
import sys
try:
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)
except Exception as error:
    sys.exit(f"missing: Python GStreamer bindings ({error})")
find = Gst.ElementFactory.find
missing = [e for e in "pipewiresrc videoconvert videotestsrc h264parse appsink".split() if not find(e)]
if not any(map(find, "nvh264enc vah264enc vah264lpenc vaapih264enc x264enc openh264enc".split())):
    missing.append("an H.264 encoder")
if missing:
    sys.exit("missing: " + ", ".join(missing))
PY
}

[ -d .deps ] && use_local_deps
if ! check_gstreamer; then
    echo "Downloading the missing packages into $PWD/.deps (nothing is installed)"
    # A simulated install needs no root and lists exactly what this system lacks.
    needed=$(apt-get -s install --no-install-recommends $PACKAGES | awk '$1 == "Inst" {print $2}')
    [ -n "$needed" ] || { echo "apt reports nothing to download; delete .deps and try again"; exit 1; }
    rm -rf .deps .deps.tmp
    mkdir -p .deps.tmp/debs
    (cd .deps.tmp/debs && apt-get download $needed)
    for deb in .deps.tmp/debs/*.deb; do dpkg -x "$deb" .deps.tmp; done
    rm -rf .deps.tmp/debs
    mv .deps.tmp .deps
    use_local_deps
    check_gstreamer || { echo "Still incomplete. Send this output and /etc/os-release."; exit 1; }
fi

# The system Python: it has the GNOME bindings, a virtualenv usually does not.
exec /usr/bin/python3 -u host/tablet_screen.py
