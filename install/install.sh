#!/bin/bash
# Permanent T1 Touch Bar driver setup (run with sudo, from this folder of the repo).
# Prerequisite: lsusb shows 05ac:8600 (the T1 boots). See README.md. Undo: see uninstall section at bottom.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }

echo "== 1. blacklist early auto-load"
install -m 644 appleibridge-blacklist.conf /etc/modprobe.d/appleibridge-blacklist.conf

echo "== 1b. keep usbmuxd's udev rule away from the T1"
# usbmuxd's stock rule matches 05ac:8600 and sets bConfigurationValue=0 to "park" it for
# usbmuxd, which never configures it. The T1 is left with no interfaces, so no Touch Bar.
# A same-named file in /etc/udev/rules.d overrides the packaged one; this copy drops 8600.
STOCK=/usr/lib/udev/rules.d/39-usbmuxd.rules
if [ -f "$STOCK" ] && grep -q '5ac/8600' "$STOCK"; then
	{ echo "# Installed by t1-touchbar-revive: usbmuxd's rule minus 05ac:8600 (Apple T1 iBridge)."
	  echo "# The stock rule sets bConfigurationValue=0 on the T1 and leaves it unconfigured."
	  sed 's#|5ac/8600/\*##g' "$STOCK"; } > /etc/udev/rules.d/39-usbmuxd.rules
	udevadm control --reload
	echo "   override written to /etc/udev/rules.d/39-usbmuxd.rules"
else
	echo "   usbmuxd rule absent or doesn't match the T1: nothing to do"
fi
# If the T1 is already parked in configuration 0, reconfigure it now.
for d in /sys/bus/usb/devices/*/; do
	[ "$(cat "$d/idVendor" 2>/dev/null):$(cat "$d/idProduct" 2>/dev/null)" = "05ac:8600" ] || continue
	[ -z "$(cat "$d/bConfigurationValue" 2>/dev/null)" ] && echo 1 > "$d/bConfigurationValue" && echo "   T1 was unconfigured; set configuration 1"
done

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
# rm /usr/lib/systemd/system-sleep/touchbar-resume /etc/udev/rules.d/39-usbmuxd.rules; udevadm control --reload
# dkms remove appleibridge/0.1 --all; rm -rf /usr/src/appleibridge-0.1; rm /etc/modprobe.d/appleibridge-blacklist.conf
