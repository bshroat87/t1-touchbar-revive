#!/usr/bin/env python3
"""Turn Apple's T1 firmware bundle into an .ipsw that idevicerestore accepts.

usage: make-t1-ipsw.py <path/to/iBridge1_1Customer.bundle> <workdir>

Creates <workdir>/ipsw/ (extracted files, used later by build-memboot.sh) and
<workdir>/T1.ipsw. The bundle ships inside macOS at
/usr/standalone/firmware/iBridge1_1Customer.bundle on the macOS *System* volume.

Two manifest edits are needed, neither touches anything Apple signs:
  * add SupportedProductTypes = ["iBridge1,1"]  (idevicerestore refuses otherwise)
  * rename the x619ap identity's Variant "Customer Boot" -> "Customer Erase Install (IPSW)"
"""
import os, plistlib, shutil, sys, zipfile

if len(sys.argv) != 3:
    sys.exit(__doc__)
bundle, work = sys.argv[1], sys.argv[2]
res = os.path.join(bundle, 'Contents', 'Resources')
if not os.path.isfile(os.path.join(res, 'BuildManifest.plist')):
    sys.exit('no Contents/Resources/BuildManifest.plist in ' + bundle)

out = os.path.join(work, 'ipsw')
if os.path.exists(out):
    shutil.rmtree(out)
shutil.copytree(res, out)

mp = os.path.join(out, 'BuildManifest.plist')
m = plistlib.load(open(mp, 'rb'))
print('firmware: eOS %s build %s' % (m.get('ProductVersion'), m.get('ProductBuildVersion')))
m['SupportedProductTypes'] = ['iBridge1,1']
found = False
for ident in m['BuildIdentities']:
    info = ident['Info']
    print('  identity %s chip %s board %s variant %r' % (info.get('DeviceClass'), ident.get('ApChipID'), ident.get('ApBoardID'), info.get('Variant')))
    if info.get('DeviceClass') == 'x619ap':
        info['Variant'] = 'Customer Erase Install (IPSW)'
        found = True
if not found:
    sys.exit('no x619ap build identity — this is not a T1 bundle for a production MacBook Pro')
plistlib.dump(m, open(mp, 'wb'), fmt=plistlib.FMT_XML)

ipsw = os.path.join(work, 'T1.ipsw')
with zipfile.ZipFile(ipsw, 'w', zipfile.ZIP_STORED) as z:
    for root, _, files in os.walk(out):
        for f in files:
            p = os.path.join(root, f)
            z.write(p, os.path.relpath(p, out))
print('wrote', ipsw)
