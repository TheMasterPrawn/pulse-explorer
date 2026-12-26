#!/bin/bash
# One-time setup: let the logged-in user access the PS Link adapter, then show battery levels.
# Run as your normal user; it asks for your sudo password.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

sudo install -m 644 70-pulse-explore.rules /etc/udev/rules.d/70-pulse-explore.rules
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

echo "Setup done. Reading battery levels:"
./pulse-battery || true   # setup worked even if no levels can be read right now
