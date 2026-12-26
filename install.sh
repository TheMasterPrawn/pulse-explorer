#!/bin/bash
# Installs the PULSE Explore battery icon for the current user, or removes it again:
#   bash install.sh
#   bash install.sh --uninstall
# Run as your normal user; it asks for your password where that is needed.
set -euo pipefail

app="$HOME/.local/share/pulse-explorer"
launcher="$HOME/.local/share/applications/pulse-tray.desktop"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
autostart="$config/autostart/pulse-tray.desktop"
rule=/etc/udev/rules.d/70-pulse-explore.rules
packages="python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-xapp-1.0 gir1.2-notify-0.7"

if [ "$(id -u)" = 0 ]; then
    echo "Please run this without sudo. It asks for your password when needed." >&2
    exit 1
fi

if [ "${1:-}" = --uninstall ]; then
    pkill -u "$(id -u)" -f 'python3 .*pulse-tray$' || true
    if [ -e "$rule" ]; then
        echo "Removing the device rule (this needs your password)."
        sudo rm -f "$rule"
        sudo udevadm control --reload
    fi
    rm -rf "$app" "$config/pulse-explorer" "${XDG_CACHE_HOME:-$HOME/.cache}/pulse-explorer"
    rm -f "$launcher" "$autostart"
    echo "PULSE Explore battery has been removed."
    exit 0
elif [ $# -gt 0 ]; then
    echo "Usage: bash install.sh [--uninstall]" >&2
    exit 1
fi

cd "$(dirname "$(readlink -f "$0")")"

ready() {
    python3 - 2>/dev/null <<'PYTHON'
import sys
assert sys.version_info >= (3, 8)
import gi
for name, version in (("Gdk", "3.0"), ("Gtk", "3.0"), ("XApp", "1.0"), ("Notify", "0.7")):
    gi.require_version(name, version)
gi.require_foreign("cairo")
from gi.repository import Gtk, Notify, XApp
PYTHON
}

echo "1/3  Checking what is needed"
if ! ready; then
    if command -v apt-get >/dev/null; then
        echo "     Installing missing packages (this needs your password)."
        sudo apt-get install $packages
    fi
    if ! ready; then
        echo "Something is still missing. On Linux Mint, Ubuntu and Debian the packages are:" >&2
        echo "  $packages" >&2
        echo "On other systems, install Python 3.8+, PyGObject with cairo, GTK 3, XApp and libnotify." >&2
        exit 1
    fi
fi

echo "2/3  Allowing you to use the adapter (this needs your password)"
sudo install -m 644 70-pulse-explore.rules "$rule"
sudo udevadm control --reload
# Apply the rule to the PULSE devices plugged in now, and only those: triggering every
# device makes some unrelated ones reset. Others get the rule when they are plugged in.
for dev in /sys/class/hidraw/hidraw* /sys/class/tty/ttyACM*; do
    [ -e "$dev" ] || continue
    info=$(udevadm info --attribute-walk --path="$dev")
    if [[ $info == *'ATTRS{idVendor}=="054c"'* && $info =~ ATTRS\{idProduct\}==\"(0ecc|0ed0)\" ]]; then
        sudo udevadm trigger --action=add "$dev"
    fi
done
sudo udevadm settle

echo "3/3  Installing the app"
mkdir -p "$app/icons" "$(dirname "$launcher")"
install -m 755 pulse-tray pulse-battery adapter-test "$app/"
install -m 644 pslink.py LICENSE THIRD_PARTY_NOTICES.md "$app/"
install -m 644 icons/pulse-tray.svg "$app/icons/"
cat > "$launcher" <<EOF
[Desktop Entry]
Type=Application
Name=PULSE Explore battery
Comment=Battery levels of PULSE Explore earbuds in the panel
Exec="$app/pulse-tray"
Icon=$app/icons/pulse-tray.svg
Categories=AudioVideo;Audio;
EOF
if [ -e "$autostart" ]; then      # "Start at login" was on: point it at this copy
    cp "$launcher" "$autostart"
fi

echo
echo "Done. Open \"PULSE Explore battery\" from your applications menu."
if pgrep -u "$(id -u)" -f 'python3 .*pulse-tray$' >/dev/null; then
    echo "An older copy is running: choose Quit in its menu first."
fi
echo "You can delete this download folder."
