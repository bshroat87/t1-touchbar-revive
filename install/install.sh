#!/bin/bash
# Permanent T1 Touch Bar driver setup (run with sudo, from this folder of the repo).
# Prerequisite: lsusb shows 05ac:8600 (the T1 boots). See README.md. Undo: see uninstall section at bottom.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }

echo "== 1. blacklist early auto-load"
install -m 644 appleibridge-blacklist.conf /etc/modprobe.d/appleibridge-blacklist.conf

echo "== 2. DKMS (rebuilds automatically on kernel updates)"
rm -rf /usr/src/appleibridge-0.1
cp -r ../driver/appleibridge-0.1 /usr/src/appleibridge-0.1
dkms remove appleibridge/0.1 --all >/dev/null 2>&1 || true
dkms install appleibridge/0.1 -k "$(uname -r)"
ls -l /lib/modules/"$(uname -r)"/updates/dkms/ | grep -i apple

echo "== 3. late-start service"
install -m 755 touchbar-enable.sh /usr/local/sbin/touchbar-enable.sh
install -m 644 touchbar.service /etc/systemd/system/touchbar.service
# Touch Bar layout: 1 = media keys, F-keys while Fn held (macOS-like). Keep an existing choice.
[ -e /etc/default/touchbar ] || echo 'FNMODE=1' > /etc/default/touchbar
systemctl daemon-reload
systemctl enable touchbar.service

echo "== 4. resume hook (wakes the T1 after suspend; needs acpi_call)"
install -m 755 touchbar-resume /usr/lib/systemd/system-sleep/touchbar-resume
if ! modinfo acpi_call >/dev/null 2>&1; then
	echo "WARNING: acpi_call module not found. Install it, or the Touch Bar stays blank after suspend:"
	echo "         sudo pacman -S --needed acpi_call-dkms"
fi

echo "done. Reboot to test; check with: journalctl -u touchbar.service -b"
echo "after a suspend/resume: journalctl -t touchbar-resume -b"

# --- uninstall ---
# systemctl disable touchbar.service; rm /etc/systemd/system/touchbar.service /usr/local/sbin/touchbar-enable.sh /etc/default/touchbar
# rm /usr/lib/systemd/system-sleep/touchbar-resume
# dkms remove appleibridge/0.1 --all; rm -rf /usr/src/appleibridge-0.1; rm /etc/modprobe.d/appleibridge-blacklist.conf
