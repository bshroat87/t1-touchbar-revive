# t1-touchbar-revive

Bring a **dead Apple T1 chip** back to life from **Linux only**, with no macOS install and no second Mac, and then get the **Touch Bar** working.

This applies to 2016–2017 MacBook Pros with a Touch Bar and a T1 chip after a full-disk Linux install. In that state:

* `lsusb` shows **`05ac:1281 Apple Mobile Device [Recovery Mode]`** instead of `05ac:8600 iBridge`
* the Touch Bar is black, the FaceTime camera is missing and Touch ID does nothing
* macOS booted from an external drive kernel-panics (`userspace watchdog timeout: no successful checkins from opendirectoryd`)

**Tested on** a MacBookPro14,2 (13" 2017, four Thunderbolt ports) running Omarchy (Arch), kernel `7.2.15`, with T1 firmware eOS 3.0 build `14Y910` taken from macOS 13.7.x Ventura. Other T1 models (MacBookPro13,2, 13,3, 14,3) use the same chip (`x619ap`, CPID `0x8002`) and should work too, but that hasn't been tested.

> ⚠️ **This is experimental.** It flashes your T1 chip with patched community tools and loads an out-of-tree kernel driver. It worked on the machine above. A broken T1 can't get much worse, but you're doing this at your own risk.

> 🤖 **Written with AI.** The code, patches, reverse-engineering notes and this README were written by Claude Code (Anthropic's AI coding agent), working on my Mac at my direction. I tested every step on the hardware above, but I didn't write the code by hand, and parts of the analysis (disassembly, ACPI and protocol details) are the AI's reading and haven't been independently reviewed. Check the scripts before you run them, and open an issue if something is wrong.

---

## Why it breaks

The T1 doesn't store its operating system. At every power-on the Mac's firmware (a DXE driver called `iOSBoot`) reads

```
<EFI system partition>/EFI/APPLE/EMBEDDEDOS/combined.memboot
```

and pushes it into the T1 over USB with the iBoot command `memboot`. A full-disk Linux install reformats the EFI partition, so this file disappears. The firmware then records `efi-ios-boot-err = 0x800000000000000E` (EFI_NOT_FOUND), and the T1 waits forever in recovery mode.

On the machine above, the T1's own flash had also lost its valid firmware, Secure Enclave OS and factory (FDR) data. So the fix has two parts:

1. **Restore the T1** from Linux, using Apple's own T1 firmware and Apple's signing server. This rewrites LLB, iBoot, the device tree, the SEP firmware and the root ticket, and recovers the factory data from Apple.
2. **Rebuild `combined.memboot`**, signed with **the same AP ticket the restore wrote to the chip**, and put it back on the EFI partition.

`combined.memboot` is just `OSRamdisk || KernelCache || DeviceTree || SEP`: each piece is a personalized IMG4, concatenated with no header or padding. It **must** use the restore's ticket. A ticket fetched later, even one for the current nonce, makes the T1 reset straight back to recovery.

### What upstream idevicerestore is missing for the T1 (`patches/idevicerestore-t1.patch`)

| Problem | Fix |
|---|---|
| The T1 bundle's manifest has no `OS` filesystem component, only an `OSRamdisk` | Fall back to `OSRamdisk` |
| Restore fails at `fdr_recover` with `FAILURE:52` ("failed to recover FDR data"). The T1's `restored` uses its *local* FDR store, which is read-only in the restore ramdisk, and returns 52 at once | Send the restore option `FDRMemoryStorePath` so it uses the in-memory store, advertise `FDRMemoryCommit`, and handle the `FDRMemoryCommit` data request (the T1's factory data is saved to `fdr-memory-commit.plist`) |
| The AP ticket is thrown away | Save every `ApImg4Ticket` to `apticket-<unixtime>.der` in the current folder |

The `FDRMemoryStorePath` discovery came from disassembling `restored_external` in the T1 restore ramdisk (`RestoredFDRCreate` / `RestoredFDRRecover`). `tools/dis.py` (armv7k) and `tools/dis64.py` (x86-64 EFI) are the small annotated disassemblers used for that.

---

## What you need

* The broken Mac running Linux, with internet access
* A **USB drive of 64 GB or more** to install macOS on temporarily. The install only provides the firmware files, and it doesn't need to boot.
* About 2 hours, and a full power-off between some steps (shut down, not reboot)

Arch packages (names may differ on other distros):

```bash
sudo pacman -S --needed base-devel git python dkms zstd 7zip
yay -S apfs-fuse-git libplist-git libimobiledevice-glue-git libirecovery-git usbmuxd-git idevicerestore-git
python -m venv ~/t1-work/venv && ~/t1-work/venv/bin/pip install pyimg4
```

You also need your kernel's headers (for Omarchy: `linux-omarchy-headers`).

> **Library mismatch trap:** the `-git` libraries move `libplist` to `libplist-2.0.so.12`. Anything still built against `.so.4` breaks with `error while loading shared libraries: libplist-2.0.so.4`. If that happens, rebuild it (`yay -S --rebuildall --redownload libimobiledevice-glue-git`) and use **`usbmuxd-git`**, not `usbmuxd`. If `usbmuxd` is broken when the T1 reaches restore mode, `restored` times out and you have to power-cycle.

Run every `sudo` command in a real terminal. Claude Code's `!` prefix can't prompt for a password.

---

## Step 0: confirm the symptom

```bash
lsusb | grep 05ac
# 05ac:1281 Apple Mobile Device [Recovery Mode]   <- this guide is for you
# 05ac:8600 iBridge                               <- your T1 already boots; skip to step 7
```

If it already shows `8600`, you may only need the driver (step 7).

## Step 1: get Apple's T1 firmware bundle

1. Boot with **Cmd+Option+R** (Internet Recovery) and install macOS onto the **external USB drive**. Ventura is what this was tested with. It doesn't matter if that install later kernel-panics.
2. Back in Linux, mount the macOS **System** volume read-only:

   ```bash
   sudo apfsutil /dev/sdX2        # list the volumes and find the one with "Role: System"
   sudo mkdir -p /mnt/mac
   sudo apfs-fuse -o allow_other -v <System volume number> /dev/sdX2 /mnt/mac
   ls /mnt/mac/root/usr/standalone/firmware/iBridge1_1Customer.bundle
   ```

3. Build the restore image:

   ```bash
   mkdir -p ~/t1-work
   python3 tools/make-t1-ipsw.py /mnt/mac/root/usr/standalone/firmware/iBridge1_1Customer.bundle ~/t1-work
   # -> ~/t1-work/ipsw/ (extracted) and ~/t1-work/T1.ipsw
   ```

   It should list an `x619ap` identity with chip `0x8002`, board `0x12`.

## Step 2: build the patched idevicerestore

```bash
git clone https://github.com/libimobiledevice/idevicerestore ~/t1-work/idevicerestore
cd ~/t1-work/idevicerestore
git checkout ed14f0693d80947f539c2a7597999fb90ee1dcf9   # the commit the patch was made against
git apply /path/to/this/repo/patches/idevicerestore-t1.patch
./autogen.sh && make -j"$(nproc)"
# use ~/t1-work/idevicerestore/src/idevicerestore — don't install it system-wide
```

## Step 3: restore the T1

The T1 must be in **plain iBoot recovery**, and `usbmuxd` must be running:

```bash
lsusb -v -d 05ac:1281 2>/dev/null | grep iSerial   # should end in IBFL:3D (IBFL:3C = power-cycle first)
sudo systemctl restart usbmuxd && systemctl is-active usbmuxd
```

Run the restore **from `~/t1-work`**, because the AP ticket is saved to the current folder:

```bash
cd ~/t1-work
sudo stdbuf -oL -eL ./idevicerestore/src/idevicerestore -e -d ./T1.ipsw 2>&1 | tee restore.log
```

Type `YES` if it asks. A good run includes:

```
Saved AP ticket to apticket-1700000000.der
Connected to com.apple.mobile.restored, version 14
T1: requesting in-memory FDR store (FDRMemoryStorePath)
About to send NORData...
Saved FDR memory store to fdr-memory-commit.plist (...)
Flashing firmware (18)
Status: Restore Finished
DONE
```

**Back up `apticket-*.der` and `fdr-memory-commit.plist` straight away.** That ticket is now the one stored on your chip.

## Step 4: build combined.memboot

```bash
PYIMG4=~/t1-work/venv/bin/pyimg4 tools/build-memboot.sh ~/t1-work ~/t1-work/apticket-<the restore one>.der
# -> ~/t1-work/memboot/combined.memboot  (about 30.7 MB for build 14Y910)
```

If more than one ticket file exists, use the one saved **during the successful restore**, the newest one in `restore.log`.

## Step 5: test it live (optional but recommended)

After the restore the T1 sits in its restore ramdisk. **Shut down fully**, power on, and boot Linux. The T1 is back in recovery (`1281`). Then:

```bash
gcc -O2 -o ~/t1-work/t1-memboot tools/t1-memboot.c $(pkg-config --cflags --libs libirecovery-1.0)
sudo ~/t1-work/t1-memboot ~/t1-work/memboot/apticket.der ~/t1-work/memboot/combined.memboot
sleep 15; lsusb | grep 05ac      # want: 05ac:8600 iBridge
```

This does what the Mac's firmware does: upload the ticket, run `ticket`, upload the bundle, set `boot-args rd=md0`, then `memboot` (USB bRequest 1). It writes nothing to the chip. The T1's AP nonce changes between attempts, which is fine, because the bundle is checked against the ticket stored on the chip.

## Step 6: install it on the EFI partition

The EFI partition is usually mounted at `/boot` (Omarchy, systemd-boot, limine) or `/boot/efi`:

```bash
sudo mkdir -p /boot/EFI/APPLE/EMBEDDEDOS
sudo cp ~/t1-work/memboot/combined.memboot /boot/EFI/APPLE/EMBEDDEDOS/combined.memboot
sync
```

Shut down fully and power on. With no scripts run, `lsusb` should now show `05ac:8600 iBridge`, the efi variable `efi-ios-boot-err` disappears, and `uvcvideo` finds the FaceTime camera.

**Keep a copy of `combined.memboot` off the machine.** If the EFI partition is ever wiped again, copying it back is the whole fix, and you don't need another restore.

## Step 7: the Touch Bar driver

The mainline `hid-appletb-kbd` / `hid-appletb-bl` drivers and `tiny-dfr` are **T2-only**. The T1 needs the out-of-tree `apple-ibridge` driver, included here in `driver/appleibridge-0.1`. Once it's running, the T1 firmware draws the keys itself.

Live test first:

```bash
cd driver/appleibridge-0.1 && make
sudo TB_MODDIR=$PWD ../../install/touchbar-enable.sh
```

You should see `SUCCESS: fnmode=1 idle=-1 dim=-1`. The Touch Bar shows media and brightness controls, and switches to F1–F12 while you hold **Fn**, as on macOS. Then make it permanent:

```bash
make clean
cd ../../install && sudo ./install.sh     # uninstall commands are at the bottom of install.sh
reboot
journalctl -u touchbar.service -b
```

`install.sh` needs `acpi_call` for the resume fix (see below), so install it first:

```bash
sudo pacman -S --needed acpi_call-dkms
```

`install.sh` does five things:

* blacklists `apple_ibridge`, `apple_ib_tb` and `apple_ib_als` from auto-loading. `apple_ibridge` has an ACPI alias (`APP7777`), so udev would otherwise load it early in boot. If it wedges there, boot hangs.
* if `usbmuxd` is installed, writes `/etc/udev/rules.d/39-usbmuxd.rules`, a copy of its udev rule without the T1. The stock rule sets the T1 to USB configuration 0, which leaves it with no interfaces and a dark Touch Bar.
* installs the driver with **DKMS**, so it rebuilds on kernel updates
* installs `touchbar.service`, which loads the modules late (after `multi-user.target`) with `insmod`, in keyboard mode, and hands the Touch Bar HID interface (USB interface 3) from `hid-sensor-hub` to `apple-ibridge-hid`. Without that hand-over the Touch Bar stays dark with no error.
* installs `touchbar-resume` into `/usr/lib/systemd/system-sleep/`, which wakes the T1 after suspend (next section)

**Updating an existing install:** installs from before 2026-12-11 can go dark after `usbmuxd` is installed or reinstalled, or whenever the HID devices are renumbered. To pick up the fixes, rerun the installer. It's safe to run again and keeps your `/etc/default/touchbar`:

```bash
cd t1-touchbar-revive && git pull
cd install && sudo ./install.sh && sudo systemctl restart touchbar.service
```

The Touch Bar layout is set by `FNMODE` in `/etc/default/touchbar` (`install.sh` creates it with `FNMODE=1`). To change it, edit the file and run `sudo systemctl restart touchbar.service`:

| `fnmode` | Shows |
|---|---|
| 0 | Esc + F1–F12, always |
| 1 | media keys; F-keys while Fn is held, like macOS (default) |
| 2 | F-keys; media keys while Fn is held |
| 3 | media keys only |

**Driver changes in this copy:**

* `skip_acpi_power` (**default on**) skips every `ASOC.SOCW` ACPI call. Another project reports that `SOCW(1)` can hard-freeze these Macs, and the firmware already powers the T1 at boot. On a MacBookPro14,2 `SOCW(1)` turned out to be safe and is needed after suspend; the resume hook below calls it on its own. The diff is in `patches/appleibridge-skip-acpi-power.patch`.
* The DKMS `Makefile` builds against the *target* kernel (`KVERSION=${kernelver}`), not `uname -r`.
* There's no `REMAKE_INITRD`, so the modules stay out of the initramfs.

### Suspend and resume

Without the resume hook, the Touch Bar is **blank after every lid-close**, even though everything looks fine: the T1 is still `05ac:8600`, both HID interfaces are bound, the driver logs `Touchbar resumed.`, and its mode and display commands return no errors. Toggling `idle_timeout` and reloading `apple_ib_tb` don't help, and neither does `systemctl restart touchbar.service`. The T1 is asleep and ignores them.

The cause is `SOCW`, defined in an SSDT under `\_SB.PCI0.XHC1.RHUB.ASOC` (the `APP7777` device). It doesn't switch power; it sends messages to the T1 through the embedded controller's mailbox (`\_SB.MBOX`):

| Call | Mailbox messages | Meaning (inferred) |
|---|---|---|
| `SOCW(0)` | `1` | host going to sleep |
| `SOCW(1)` | `6`, then `2` | host awake |

`MBOX` polls with bounded timeouts (about 1 s for the EC, then about 4 s for the T1's GPIO handshake), so a call can stall for a few seconds but has no unbounded loop. The firmware puts the T1 to sleep along with the Mac, and it stays asleep until the host sends `SOCW(1)`, which `skip_acpi_power` suppresses.

`install/touchbar-resume` runs on every wake. It waits 2 s, calls `SOCW(1)` through `acpi_call` (expect `0x0`), then sets `idle_timeout` to `-2` and back to `-1`, so the driver resends mode and display to the now-awake T1. To do the same by hand:

```bash
sudo modprobe acpi_call
echo '\_SB.PCI0.XHC1.RHUB.ASOC.SOCW 1' | sudo tee /proc/acpi/call; sudo cat /proc/acpi/call; echo
d=$(for h in /sys/bus/hid/devices/0003:05AC:8600.*; do readlink -f $h; done | grep ":1.2/")
echo -2 | sudo tee $d/idle_timeout; sleep 1; echo -1 | sudo tee $d/idle_timeout
```

The hook doesn't send `SOCW(0)` before suspend. Waking works without it, and it hasn't been tested. Tested on a MacBookPro14,2 (T1, kernel 7.2.15) with a few lid-close cycles.

To inspect `SOCW` on your own Mac: `sudo pacman -S acpica`, copy `/sys/firmware/acpi/tables/DSDT` and each `SSDT*` to files, then decompile each SSDT separately with `iasl -e dsdt.dat -d SSDTn.dat` and `grep -l SOCW *.dsl`.

---

## Troubleshooting (all seen while developing this)

| Symptom | Cause / fix |
|---|---|
| `Could not make sure this firmware is suitable for the current device` | The bundle has no `SupportedProductTypes`. Use `make-t1-ipsw.py` |
| `Unable to find a matching build identity` | The variant is `Customer Boot`. `make-t1-ipsw.py` renames it |
| `Unable to find component node for OS` | Unpatched idevicerestore. Apply the patch |
| `Getting ApNonce in Recovery mode...` comes back empty, then `Unable to add img4 tags to TSS request` | The T1 is running a previously sent iBEC (`IBFL:3C`). Power off fully and retry |
| Stuck at `Waiting for device to enter restore mode...` | `usbmuxd` isn't running or is broken (libplist soname). Use `usbmuxd-git`, then power-cycle and retry |
| `FAILURE:52 ... fdr_recover` | Unpatched idevicerestore (`FDRMemoryStorePath`) |
| After `memboot` the T1 resets straight back to `1281` | The bundle is signed with the wrong ticket. Use the **restore's** `apticket-*.der` |
| `irecovery -s` shows `898c9b8847addcc7:252` sometimes and sometimes not | Meaningless: it alternates with every command. Don't use it to judge whether an image was accepted |
| `05ac:8600` present but the Touch Bar is dark | `hid-sensor-hub` holds the Touch Bar HID interface (USB interface 3). `touchbar-enable.sh` hands it over |
| Touch Bar dark, `touchbar.service` says `skipped, unmet condition`, and `/sys/bus/hid/devices/` has no `05AC:8600` entries | usbmuxd's udev rule (`/usr/lib/udev/rules.d/39-usbmuxd.rules`) matches `05ac:8600` and sets `bConfigurationValue=0`, leaving the T1 with no interfaces. Check with `cat /sys/bus/usb/devices/*/bConfigurationValue` next to `lsusb`. `install.sh` (step 1b) writes an override without the T1 to `/etc/udev/rules.d/39-usbmuxd.rules`. Shows up after installing or reinstalling the repo `usbmuxd` |
| HID devices are `0003:05AC:8600.0005`, `.0006` and so on instead of `.0001`/`.0002` | Normal after the T1 is re-enumerated or reconfigured. Older versions of these scripts hardcoded `.0001`/`.0002`; current ones look the devices up by USB interface (`:1.2` keyboard, `:1.3` Touch Bar) |
| Touch Bar blank after suspend/resume, no errors anywhere | The T1 never got `SOCW(1)`. Install `acpi_call-dkms` and the `touchbar-resume` hook ([Suspend and resume](#suspend-and-resume)) |
| After the restore, no battery in the bar and `upowerd` exits with status 127 | `libplist-git` ships a new soname (`libplist-2.0.so.12`) and the repo's `upower` needs `libplist-2.0.so.4`. Once the T1 boots from the ESP, the restore tools aren't needed: remove `idevicerestore-git`, `libirecovery-git` and the `-git-debug` packages, then `pacman -S libplist libimobiledevice libimobiledevice-glue libusbmuxd usbmuxd libtatsu` to go back to the repo packages, and restart the bar |

## Privacy: don't publish these

`apticket-*.der`, `combined.memboot`, `fdr-memory-commit.plist`, `restore.log`, `*.shsh` and flash dumps are **personalized to one Mac**. They contain its ECID and nonces, and the FDR file holds its factory data. Never use another Mac's files, and don't commit yours. `.gitignore` here excludes them.

## Credits

* [Claude Code](https://claude.com/claude-code): wrote the code, patches and documentation in this repo, which were tested on real hardware by the repo owner

* [nohzafk/omarchy-macbookpro-t1](https://github.com/nohzafk/omarchy-macbookpro-t1): the T1 Touch Bar driver copy with the deadlock and struct-ordering fixes, and the `touchbar-enable.sh` / `touchbar.service` recipe this repo builds on
* [F13-Kr1pt0n/macbook-pro-touchbar-driver](https://github.com/F13-Kr1pt0n/macbook-pro-touchbar-driver): upstream of the `apple-ibridge` driver
* [RagingEnby/omarchy-t1-touchbar](https://github.com/RagingEnby/omarchy-t1-touchbar): the `combined.memboot` layout and the `ticket` + `memboot` protocol notes
* [libimobiledevice](https://github.com/libimobiledevice) (idevicerestore, libirecovery, usbmuxd), [pyimg4](https://github.com/m1stadev/PyIMG4), [apfs-fuse](https://github.com/sgan81/apfs-fuse), [uefi-firmware-parser](https://github.com/theopolis/uefi-firmware-parser), [capstone](https://www.capstone-engine.org/), [LIEF](https://lief.re/)

No Apple firmware is included. You extract it from your own macOS install.

## License

GPL-2.0 (see `LICENSE`), matching the included driver. `patches/idevicerestore-t1.patch` modifies idevicerestore and is LGPL-3.0, like upstream.
