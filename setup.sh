#!/bin/bash
# One-time setup: let the logged-in user access the PS Link adapter, then show battery levels.
# Run as your normal user; it asks for your sudo password.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

sudo install -m 644 70-pulse-explore.rules /etc/udev/rules.d/70-pulse-explore.rules
sudo udevadm control --reload
sudo udevadm trigger --action=add --subsystem-match=hidraw
sudo udevadm trigger --action=add --subsystem-match=tty --sysname-match='ttyACM*'
sudo udevadm settle

echo "Setup done. Reading battery levels:"
./pulse-battery || true   # setup worked even if no levels can be read right now
