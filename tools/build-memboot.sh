#!/bin/bash
# Build EFI/APPLE/EMBEDDEDOS/combined.memboot for a T1 MacBook Pro.
#
# combined.memboot = OSRamdisk || KernelCache || DeviceTree || SEP, each a personalized IMG4,
# concatenated with no header or padding. They MUST be personalized with the same AP ticket
# the restore wrote to the T1 (the apticket-*.der the patched idevicerestore saved during the
# restore). A ticket fetched later does not work.
#
# usage: build-memboot.sh <workdir> <apticket.der>
#   <workdir> is the folder make-t1-ipsw.py wrote (contains ipsw/)
# needs: pyimg4 (pip install pyimg4)
set -euo pipefail
W=${1:?workdir}; TICKET=${2:?apticket.der}
PY=${PYIMG4:-pyimg4}
I=$W/ipsw; P=$I/Firmware/all_flash/all_flash.x619ap.production; O=$W/memboot
[ -f "$I/BuildManifest.plist" ] || { echo "no $I/BuildManifest.plist (run make-t1-ipsw.py first)"; exit 1; }

# component file names come from the manifest, so this works for other builds too
read -r OSRD KRNL DTRE SEPI < <(python3 -I - "$I/BuildManifest.plist" <<'EOF'
import plistlib, sys
m = plistlib.load(open(sys.argv[1], 'rb'))
idt = next(i for i in m['BuildIdentities'] if i['Info']['DeviceClass'] == 'x619ap')['Manifest']
print(*(idt[k]['Info']['Path'] for k in ('OSRamdisk', 'KernelCache', 'DeviceTree', 'SEP')))
EOF
)
mkdir -p "$O"
echo "ticket:"; $PY im4m info -i "$TICKET" | grep -E 'ApNonce|ECID' || true
for pair in "osrd:$OSRD" "krnl:$KRNL" "dtre:$DTRE" "sepi:$SEPI"; do
	n=${pair%%:*}; f=${pair#*:}
	$PY img4 create -p "$I/$f" -m "$TICKET" -o "$O/$n.img4" >/dev/null
done
cat "$O/osrd.img4" "$O/krnl.img4" "$O/dtre.img4" "$O/sepi.img4" > "$O/combined.memboot"
cp "$TICKET" "$O/apticket.der"
ls -l "$O/combined.memboot"
echo "Keep $O private: it is personalized for this one Mac."
