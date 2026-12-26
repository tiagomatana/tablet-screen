#!/bin/sh
# Installs what the PC host needs on Ubuntu (and derivatives).
set -e

SUDO=sudo
[ "$(id -u)" -eq 0 ] && SUDO=

$SUDO apt-get update
$SUDO apt-get install -y \
    adb python3 python3-gi gir1.2-gstreamer-1.0 \
    gstreamer1.0-pipewire gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly

# Optional: hardware encoding on Intel/AMD with older GStreamer.
$SUDO apt-get install -y gstreamer1.0-vaapi || echo "gstreamer1.0-vaapi not available, skipping"

echo "Done. Run: python3 host/tablet_screen.py"
