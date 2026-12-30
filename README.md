# Core62L SDK

Board support package for the InHand Core62L system on module (SOM) and the Core62L-EVM carrier, powered by the TI AM62L31.

[中文](README_ZH.md) · [Downloads and changelog](https://github.com/inhandnet/Core62L/releases) · [Contributing](CONTRIBUTING.md) · [Release procedure](RELEASING.md) · [Security](SECURITY.md)

> **Warning:** Starting the board with an accepted SDFLASH card erases the eMMC user area without a prompt. Read [Section 5](#5-building-and-flashing-firmware) first.

---

## Table of Contents

- [1. Overview](#1-overview)
  - [1.1 Components](#11-components)
  - [1.2 Directory Structure](#12-directory-structure)
  - [1.3 Version Numbers](#13-version-numbers)
- [2. Environment Setup](#2-environment-setup)
  - [2.1 Host System Requirements](#21-host-system-requirements)
  - [2.2 Clone This Repository](#22-clone-this-repository)
  - [2.3 Install Host Packages](#23-install-host-packages)
  - [2.4 Toolchain](#24-toolchain)
  - [2.5 Base Root Filesystem](#25-base-root-filesystem)
- [3. U-Boot and Boot Firmware](#3-u-boot-and-boot-firmware)
  - [3.1 Related Files](#31-related-files)
  - [3.2 Build Boot Firmware](#32-build-boot-firmware)
  - [3.3 Build Output](#33-build-output)
- [4. Linux Kernel](#4-linux-kernel)
  - [4.1 Related Files](#41-related-files)
  - [4.2 Build Kernel and Modules](#42-build-kernel-and-modules)
  - [4.3 Check a Device Tree Change](#43-check-a-device-tree-change)
  - [4.4 Verify the Components](#44-verify-the-components)
  - [4.5 Build Checklist by Change Type](#45-build-checklist-by-change-type)
- [5. Building and Flashing Firmware](#5-building-and-flashing-firmware)
  - [5.1 Build the Firmware](#51-build-the-firmware)
  - [5.2 Build Output](#52-build-output)
  - [5.3 Write the SDFLASH Card](#53-write-the-sdflash-card)
  - [5.4 Flash with the A/B Loader Installed](#54-flash-with-the-ab-loader-installed)
  - [5.5 Flash a Blank Board or Replace Other Firmware](#55-flash-a-blank-board-or-replace-other-firmware)
  - [5.6 Migrate from an Older Loader](#56-migrate-from-an-older-loader)
- [6. Partition Layout](#6-partition-layout)
- [7. First Boot and Login](#7-first-boot-and-login)
  - [7.1 First Login](#71-first-login)
  - [7.2 Network and Status Commands](#72-network-and-status-commands)
  - [7.3 Startup Messages](#73-startup-messages)
- [8. System Updates](#8-system-updates)
  - [8.1 Factory Reset](#81-factory-reset)
- [9. Security Configuration](#9-security-configuration)
  - [9.1 Policy](#91-policy)
  - [9.2 Signing Keys](#92-signing-keys)
  - [9.3 Replace Keys on Deployed Systems](#93-replace-keys-on-deployed-systems)
  - [9.4 Factory Provisioning](#94-factory-provisioning)
  - [9.5 Device Keys and Certificates in OP-TEE](#95-device-keys-and-certificates-in-op-tee)
- [10. Hardware Reference](#10-hardware-reference)
- [11. Standalone SD Development Image](#11-standalone-sd-development-image)
  - [11.1 Build the Components](#111-build-the-components)
  - [11.2 Assemble the Image](#112-assemble-the-image)
  - [11.3 Build a Versioned Candidate](#113-build-a-versioned-candidate)
- [12. Local Checks and Releases](#12-local-checks-and-releases)
- [13. Troubleshooting](#13-troubleshooting)

---

## 1. Overview

The Core62L-EVK kit combines the Core62L SOM with the Core62L-EVM carrier. This SDK targets the AM62L31 (one Arm Cortex-A53 core) with 1 GiB DDR4 and 8 GB eMMC. An experimental dual-core configuration does not establish AM62L32 compatibility.

Check [Releases](https://github.com/inhandnet/Core62L/releases) for the hardware scope, validation status and checksums of a published version. Product guides are maintained separately.

### 1.1 Components

- **Boot firmware**: TF-A 2.15, OP-TEE 4.10 and U-Boot 2026.01, all built from source
- **Linux kernel**: TI Linux RT 6.18.38 with Core62L device trees
- **Root filesystem**: Debian 13 (arm64) with Wi-Fi, Bluetooth, cellular, CAN, GPIO and Docker support
- **Firmware images**: SD installer, eMMC image and signed A/B update bundle
- **Security**: Signed boot chain, dm-verity, OP-TEE device keys, configurable login policy and audit log

### 1.2 Directory Structure

```
Core62L/
├── board-support/      # TF-A, OP-TEE, U-Boot and kernel sources, TI firmware
├── configs/            # Kernel fragments and security.toml
├── filesystem/         # Base package list, system overlay, initramfs, SD installer
├── layout/             # A/B partition layout
├── rootfs/             # Account setup and standalone SD image files
├── scripts/            # Build, image, signing and check entry points
├── tests/              # Host tests
├── .github/workflows/  # CI and release checks
└── .githooks/          # Commit message check
```

The build entry points are in `scripts/`. This SDK has no top-level Makefile.

> **Note:** InHand SOM products share the same flashing steps, updates, commands, configuration paths and build entry points. Shared names start with `som`. Product values such as the model, host name and image file names differ.

### 1.3 Version Numbers

| Item | Version | Where to check |
| --- | --- | --- |
| Firmware | `V1.0.2-dev17` | File name, `/etc/som-release` or `sudo somctl status` |
| U-Boot | `2026.01-core62l-1.0.14` | First lines on the serial console |

`VER` sets the firmware version. `LOADER_VERSION` sets the U-Boot suffix and defaults to `1.0.14`. The `-devN` suffix in the examples identifies a local development build.

---

## 2. Environment Setup

### 2.1 Host System Requirements

| Item | Requirement |
| --- | --- |
| OS | Ubuntu 24.04 LTS (x86_64) |
| Filesystem | Case-sensitive, with symbolic link support |
| Paths | No whitespace in the source, tool or output paths |
| Privileges | Build as a normal user. Package installation and root filesystem assembly use sudo. |

Use Bash and the system Python. Exit any active Python virtual environment.

### 2.2 Clone This Repository

Changelog generation requires the full Git history.

```bash
git clone https://github.com/inhandnet/Core62L.git
cd Core62L
git config --local core.hooksPath .githooks
git config --local commit.template .github/commit-template.txt
```

Run all commands below from the repository root unless noted otherwise.

### 2.3 Install Host Packages

Review the package script before running it. The second script builds the RAUC 1.13 host tool used for update bundles:

```bash
cat scripts/ci-prepare-host.sh
bash scripts/ci-prepare-host.sh
export RAUC=$(bash scripts/setup-rauc.sh "$PWD/out/rauc")
```

To reuse RAUC in a new terminal, run `export RAUC="$PWD/out/rauc/bin/rauc"`.

### 2.4 Toolchain

The installer downloads Arm GNU Toolchain 15.2.Rel1 for AArch64 and verifies its SHA-256:

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
gcc=$(bash scripts/setup-toolchain.sh "$PWD/out/compiler")
export CROSS_COMPILE="${gcc%gcc}"
"${CROSS_COMPILE}gcc" -dumpmachine
"${CROSS_COMPILE}gcc" -dumpfullversion
```

Expect `aarch64-none-linux-gnu` and a 15.2.x version. To reuse the installed compiler in a new terminal:

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export CROSS_COMPILE="$PWD/out/compiler/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-"
```

> **Note:** For an offline install, pass the original Arm archive as the second argument to `setup-toolchain.sh`. For an offline boot build, set `SOM_FIXTURE_CACHE` to a directory with the public inputs listed in [prepare-dev-inputs.sh](scripts/prepare-dev-inputs.sh). Both are checked against pinned digests.

### 2.5 Base Root Filesystem

The Debian 13 arm64 base archive `filesystem/debian/debian13-arm64-base.tar.zst` is stored with Git LFS. Download it after cloning:

```bash
git lfs install --skip-repo
git lfs pull
```

To use other packages, edit the [package list](filesystem/debian/packages.list) and run the [build script](filesystem/debian/build.sh) on an isolated host with network access, `mmdebstrap` and AArch64 QEMU binfmt. Then set `BASE` to the new archive:

```bash
sudo bash filesystem/debian/build.sh "$HOME/som-inputs/new-base.tar.zst"
```

Debian packages change over time, so a new archive has a different digest. Review its accounts, permissions, firmware and licenses before updating `base.sha256`. Do not change the digest only to pass the check.

The A/B build also verifies the [OpenSSL PKCS#11 provider](filesystem/pkcs11-provider) in the overlay. The pinned module is included in the checkout.

---

## 3. U-Boot and Boot Firmware

The full build in [Section 5.1](#51-build-the-firmware) already includes these steps. Use this section to check boot firmware changes separately.

### 3.1 Related Files

| File | Description |
| --- | --- |
| `board-support/ti-u-boot-2026.01+git/configs/am62lx_evm_defconfig` | Base U-Boot configuration |
| `board-support/ti-u-boot-2026.01+git/board/ti/am62lx/` | Core62L startup, module identity and environment |
| `board-support/ti-u-boot-2026.01+git/arch/arm/dts/k3-am62l3-evm-u-boot.dtsi` | U-Boot device tree additions |
| `board-support/trusted-firmware-a-2.15+git/` | TF-A, including DDR initialization in BL1 |
| `board-support/optee-os-4.10.0+git/` | OP-TEE source |
| `board-support/prebuilt-images/` | Two TI firmware inputs with pinned digests |

The TI EVM file names are kept for easier upstream comparison. The output is not intended for a TI evaluation board.

> **Note:** TF-A configures DDR before Linux starts. Its DDR4 register table is specific to the 1 GiB module. Changing the Linux memory node alone cannot support another memory size.

### 3.2 Build Boot Firmware

Set the toolchain prefix from Section 2.4 and choose a new output directory:

```bash
export OUT="$PWD/out/steps-1"
export JOBS=4
mkdir -p "$OUT"
bash scripts/prepare-dev-inputs.sh "$OUT/fixtures"
bash scripts/build-atf.sh
bash scripts/build-optee.sh
u="$PWD/board-support/ti-u-boot-2026.01+git"
bash scripts/build-uboot.sh "$u" "$OUT/uboot" AM62L31
/usr/bin/python3 -I scripts/check-uboot.py "$OUT/uboot" AM62L31
bash scripts/build-boot.sh
```

This builds the loader for the standalone SD image. The A/B loader uses [build-ab-uboot.sh](scripts/build-ab-uboot.sh) and is packaged by the full firmware build.

### 3.3 Build Output

| File under `$OUT/boot` | Description |
| --- | --- |
| `tiboot3.bin` | BL1, TI system firmware, board configuration and certificate |
| `tispl.bin` | BL31, BL32, SPL, TI system firmware, board configuration and certificate |
| `u-boot.img` | U-Boot, its device tree and FIT hashes |

---

## 4. Linux Kernel

### 4.1 Related Files

Device trees are in `board-support/ti-linux-kernel-6.18.38+git-ti-rt/arch/arm64/boot/dts/ti/`:

| File | Description |
| --- | --- |
| `k3-am62l3-core62l.dtsi` | SOM hardware shared by both device trees |
| `k3-am62l3-evm.dts` | Complete Core62L-EVM device tree |
| `k3-am62l3-core62l.dts` | SOM-only device tree used by the SD installer |

The build applies `defconfig`, `ti_arm64_prune.config`, `ti_rt.config`, [hardware.config](configs/hardware.config) and [runtime.config](configs/runtime.config) in that order. Put permanent configuration changes in one of the last two files.

### 4.2 Build Kernel and Modules

Continue in the terminal used for Section 3.2:

```bash
bash scripts/build-linux.sh
dtb="$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb"
/usr/bin/python3 -I scripts/check-linux.py "$dtb" AM62L31
cat "$OUT/linux/include/config/kernel.release"
```

| File under `$OUT/linux` | Description |
| --- | --- |
| `arch/arm64/boot/Image` | Kernel image |
| `arch/arm64/boot/dts/ti/k3-am62l3-*.dtb` | Core62L device trees |
| `modules.order`, `**/*.ko` | Module list and kernel modules |

### 4.3 Check a Device Tree Change

This builds only the device trees in a separate directory. It cannot be used to assemble an image.

```bash
(
  set -e
  export OUT="$PWD/out/dtb-only"
  bash scripts/build-linux.sh dtb
  /usr/bin/python3 -I scripts/check-linux.py \
    "$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb" AM62L31
)
```

### 4.4 Verify the Components

```bash
bash scripts/check-components.sh "$OUT"
(cd "$OUT" && sha256sum --check --quiet components.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT"
```

`--quiet` prints nothing on success. Check that the exit status is 0.

### 4.5 Build Checklist by Change Type

| Change type | Required steps for new firmware |
| --- | --- |
| Device tree, kernel source or configuration | Full build with a new `OUT` |
| DDR, TF-A, OP-TEE or U-Boot | Full build with a new `OUT` |
| Loader version, TA public key, provisioning or partition layout | Full build with a new `OUT` |
| System overlay, services or `security.toml` policy | `build-ab.sh images` with the existing `OUT` and a new `BUILD_DIR` |

---

## 5. Building and Flashing Firmware

### 5.1 Build the Firmware

The SDK is signed with the public TI `custMpk` development key by default. Without `KEYS`, the build uses it for the boot chain, the FIT images and RAUC. The OP-TEE build takes a separate TA public key. The boot chain verifies the embedded PKCS#11 application as part of BL32. The profile is stored in `${XDG_CACHE_HOME:-$HOME/.cache}/core62l/ti-dev`.

> **Security note:** The TI development private key is public and cannot prove who built the firmware. Use the default images for evaluation and development. Before shipping a product, set your own keys as described in [Section 9.2](#92-signing-keys). Never use the TI key for production or eFuse programming.

Use a new `OUT` for every full build:

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export CROSS_COMPILE="$PWD/out/compiler/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-"
export RAUC="$PWD/out/rauc/bin/rauc"
unset BASE KEYS BUILD_DIR FACTORY_RECORD POLICY SDFLASH_LEGACY_PREFIX LOADER_VERSION
export OUT="$HOME/som-build-01"
export VER=V1.0.2-dev17 JOBS=4
bash scripts/build-ab.sh
(cd "$OUT/build/package/images" && sha256sum -c SHA256SUMS)
```

To rebuild only the images after a policy or root filesystem change, keep `OUT`, `BASE`, `VER` and any `KEYS` setting, then use a new `BUILD_DIR`:

```bash
export BUILD_DIR="$HOME/som-images-02"
export POLICY="$PWD/configs/security.toml"
bash scripts/build-ab.sh images
(cd "$BUILD_DIR/package/images" && sha256sum -c SHA256SUMS)
```

### 5.2 Build Output

| File | Purpose |
| --- | --- |
| `Core62L-SDFLASH-*.img.xz` | SD card installer. Verifies the board, target and payload, then writes the eMMC. |
| `Core62L-BURN-*.img` | Initial eMMC user area image. The same image is embedded in SDFLASH. |
| `Core62L-*.raucb` | Signed update for a system that already uses this A/B layout |
| `SHA256SUMS` | Checksums for detecting transfer errors |

The build verifies the partition table, U-Boot environment, boot certificates, FIT signatures, dm-verity and RAUC contents. `PENDING-VALIDATION.txt` means that the build has not been tested on a board.

### 5.3 Write the SDFLASH Card

Writing erases the whole card. Compare `lsblk` before and after inserting the card, and replace `/dev/sdX` with the whole card device, not a partition:

```bash
lsblk -o NAME,SIZE,MODEL,TRAN,MOUNTPOINTS
sudo umount /dev/sdX?*
xz -dc Core62L-SDFLASH-*.img.xz | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
sync
```

`umount` reports an error if the card is not mounted. You can also write the `.img.xz` file with Armbian Imager (**Use Custom Image**) or balenaEtcher.

**Optional: change the settings first.** Open the `SDFLASH` drive on your computer after writing the card, on Windows as well, and edit [sysconfig.txt](rootfs/sysconfig.txt) with a text editor. It holds the user name, password, SSH public key, host name and time zone. Keep the file name and safely eject the card. The installer copies the file to the new system, which reads and deletes it on its first boot. The card keeps its copy, so delete your password there if you store or pass on the card.

### 5.4 Flash with the A/B Loader Installed

> **Warning:** This erases the eMMC user area. Back up your data first. SDFLASH can also reinstall the same or an older version, so store installer cards safely.

1. Connect UART0 at 115200 8N1. Disconnect power, insert the card and power on. Keep the normal eMMC boot setting.
2. Check the serial output for these lines:

   ```
   startup: boot medium eMMC (mmc0)
   startup: checking SD for flasher.itb
   SDFLASH card; starting the flasher
   ```

3. Keep the power on until `done:` and `written to the eMMC` appear.
4. Remove the card. The board restarts from eMMC automatically.

An empty slot or a data card does not affect eMMC boot. If the installer signature is rejected, U-Boot prints `SDFLASH card not used` and continues from eMMC. If the ROM started from the SD card, U-Boot stops instead.

### 5.5 Flash a Blank Board or Replace Other Firmware

Use this method when the eMMC is empty or its loader does not check the SD card. The steps apply only to Core62L-EVM V1.0 with a 2×20 J10 header and default eMMC boot. Check the carrier documentation if your board differs.

1. Disconnect power. Counting from the pins 1 and 2 end of J10, place a jumper on the 15th pair, **pins 29–30**. This sets BOOTMODE[9] high. Leave the other jumpers in place.
2. Insert the card and power on. Check for U-Boot `1.0.14` and these lines:

   ```
   Trying to boot from MMC2
   startup: boot medium SD card (mmc1)
   SDFLASH card; starting the flasher
   ```

3. Wait for `done:` and `written to the eMMC`.
4. Disconnect power **before** removing the card and the jumper, then power on again.
5. Check for `startup: boot medium eMMC (mmc0)` and the new firmware version.

The installer reports the model as `InHand Core62L (core only)` because it uses only SOM hardware. The installed system reports `InHand Core62L on Core62L-EVM`.

### 5.6 Migrate from an Older Loader

If an older loader reports `installer boot required`, check `Kernel command line` on the serial console. The installer normally accepts only `som.flasher=1`. For an approved migration, set `SDFLASH_LEGACY_PREFIX` to the part before `.flasher=1` in the older argument, rebuild, then unset it.

> **Warning:** An older loader may erase the eMMC as soon as the board starts with this card inserted.

---

## 6. Partition Layout

The eMMC layout is defined in [layout.toml](layout/layout.toml):

| Partition | Start | Size | Contents |
| --- | ---: | ---: | --- |
| `loader` | 1 MiB | 15 MiB | `tiboot3.bin`, `tispl.bin`, `u-boot.img` |
| `boot_a` | 16 MiB | 32 MiB | Signed FIT for slot A |
| `rootfs_a` | 48 MiB | 384 MiB | Read-only EROFS and dm-verity data for slot A |
| `boot_b` | 432 MiB | 32 MiB | Signed FIT for slot B |
| `rootfs_b` | 464 MiB | 384 MiB | Read-only EROFS and dm-verity data for slot B |
| `audit` | 848 MiB | 32 MiB | Audit log |
| `persist` | 880 MiB | 32 MiB | Persistent system data and encrypted OP-TEE objects |
| `userdata` | 912 MiB | Remaining space | Writable system layer and user data |

The initial image lists only `loader` in its partition table. U-Boot adds the other partitions at first boot. Slot A starts as the confirmed system and slot B starts empty.

---

## 7. First Boot and Login

### 7.1 First Login

The system sets itself up on the first boot, without a serial console or a restart. The initial login is:

| User name | Initial password |
| --- | --- |
| `debian` | `123456` |

1. Log in on UART0 (115200 8N1) or over SSH. The second Ethernet port has the fixed address `192.168.4.100`, for a direct connection to your computer: `ssh debian@192.168.4.100`.
2. Enter the initial password. The system asks for the current password again, then for a new one. Use at least 12 characters from three of these classes: lowercase, uppercase, digits and symbols.
3. Over SSH, the connection closes after the change. Log in again with the new password.

Until you change it, the initial password gives no shell, runs no command and transfers no file. A password that you set in `sysconfig.txt` ([Section 5.3](#53-write-the-sdflash-card)) and that meets the rules is used as it is, without this step. A weaker one must be changed at the first login as well.

> **Warning:** The initial password is public, and whoever logs in first sets the new one. Complete the first login on a direct connection or a trusted network, or set your own password in `sysconfig.txt` before installation.

A mistake in `sysconfig.txt` is reported on the serial console, and the default settings apply. Each board creates its own SSH host keys, and root remains locked.

### 7.2 Network and Status Commands

| Port | Default configuration |
| --- | --- |
| First Ethernet port | IPv4 DHCP |
| Second Ethernet port | Static `192.168.4.100/24`, no default route |
| Cellular modem | Dials automatically when a supported modem and SIM are present. The APN follows the SIM operator. Ethernet is preferred. |

These commands only read the system status:

```bash
sudo somctl status
sudo somctl security
sudo somctl audit
nmcli device status
mmcli -L
bluetoothctl show
```

> **Note:** Cellular data may cost money. To stop automatic dialing, run `sudo nmcli connection modify cellular connection.autoconnect no`. To set the APN yourself, run `sudo nmcli connection modify cellular gsm.auto-config no gsm.apn <apn>`.

Docker starts on first use, or after boot if containers already exist. The first user is not added to the `docker` group. It can read logs and use serial ports, GPIO, I2C and SPI devices without sudo. Diagnostic commands such as `ifconfig` also work directly, but changing network settings may need sudo.

### 7.3 Startup Messages

Kernel messages and service status remain visible on the serial console. These messages can appear on a working development board:

| Message | Meaning and action |
| --- | --- |
| `low voltage detected, date/time is not reliable until set` | The RTC lost power or was never set. Connect to the network and wait for time synchronization. If the message returns after a power cycle, check the RTC backup supply. |
| `Use random MAC address` | The board has no factory identity record. The first Ethernet port uses the address stored in the SoC. The second port gets a random address at each boot. |
| `Fixed dependency cycle(s)` | Information only. The kernel resolved references between display devices. |

To check the clock, run `date -u` and `chronyc tracking`.

U-Boot has networking disabled. It reads the serial number and Ethernet addresses from eMMC boot0 or boot1 and passes them to Linux. A board without a valid record continues to start normally.

---

## 8. System Updates

Updates use [RAUC](https://rauc.io/). `rauc install` writes the bundle to the inactive slot. The new version starts after a separate reboot:

```bash
sudo rauc install /path/to/Core62L-V1.0.2-dev17.raucb
sudo reboot
```

After the restart, check the active slot and its status:

```bash
sudo rauc status
```

> **Note:** `sudo somctl update <bundle>` is an optional shortcut. It runs `rauc install` and also adds the result to the audit log. `sudo somctl status` shows the firmware version and the RAUC status together. RAUC checks the signature, product and version with either command.

The new slot is confirmed only when setup is complete, the mounts work and dm-verity is healthy. After three unconfirmed attempts, the next boot returns to the previous slot. The shared loader and user data are not rolled back.

- The default policy rejects firmware older than the running version. SDFLASH does not apply this limit.
- An older standalone SD system cannot install the `.raucb` file directly.
- With the same signing key, the shared loader is replaced only when the bundle has a higher `LOADER_VERSION`.

To add OP-TEE key support to an older installation, use the same signing chain and a higher loader version. BL32 contains the PKCS#11 trusted application. Run a full build in a new `OUT` before using `images` again.

### 8.1 Factory Reset

The V1.0.1 release lacks this feature. Use an eMMC A/B build that includes the reset command and matching initramfs. Run `sudo somctl factory-reset --help` to check availability safely.

> **Data loss.** Back up your files off the board and remove the SDFLASH card. A reset reformats `/userdata`. It removes local accounts, network settings, SSH host keys, installed software, Docker data and all other changes in the writable layer. Both firmware slots, `/persist` and `/audit` are kept. This operation does not securely erase the device.

Wait for the current slot to be confirmed and all updates to finish. Sign in as an administrator on the board to request a reset.

```bash
sudo somctl factory-reset
```

Press Enter to cancel. Enter `y` to confirm and reboot immediately. The system checks the slot and the original filesystem UUID, consumes the request and formats the partition before mounting it. Leave power connected until setup finishes. If startup fails, verify that `/persist` is mounted and `/persist/.som-factory-reset` is absent before writing new data. A pending file could trigger a reset on the next boot.

Follow [First Login](#71-first-login) on a trusted network or the serial console. The original `sysconfig.txt` is normally gone, so the default account is `debian` and you must change the initial password. Check the new SSH fingerprint on the console before reconnecting. Run `sudo somctl audit` and look for `factory-reset result=done` for this boot. A request alone does not confirm success. A `cancelled` result means the request was withdrawn. If you see `failed`, check the partitions and audit log before retrying.

**A reset leaves the device identity active.** The new initial account joins the `tee` group and can sign with existing [OP-TEE device keys](#95-device-keys-and-certificates-in-op-tee). Before transferring or retiring a device, revoke its credentials on the server and arrange separate removal of the stored keys.

---

## 9. Security Configuration

### 9.1 Policy

Edit [security.toml](configs/security.toml), or set `POLICY` to a local copy. It is signed as part of the system initramfs.

| Section | Controls |
| --- | --- |
| `[ota]` | Downgrade policy: `current`, `minimum` or `none` |
| `[audit]` | Access event logging |
| `[ssh]` | SSH password login. Test public key and serial login before disabling it. |
| `[account]` | Password length, character classes and login lockout |
| `[provision]` | Factory provisioning, disabled by default |

Audit events are written to the journal and `/audit/som.log`. The log rotates at 1 MiB and keeps 16 files. sudo command arguments are omitted.

### 9.2 Signing Keys

For a custom build, set `KEYS` to a directory outside the repository and check it before building:

```bash
export KEYS=/path/to/som-keys
python3 -IB scripts/sdk-security.py check --keys "$KEYS"
```

| Path under `KEYS` | Purpose |
| --- | --- |
| `boot/custMpk.key`, `boot/custMpk.crt` | Boot chain and SPL. RSA-4096, exponent 65537. |
| `fit/som.key`, `fit/som.crt` | System and installer FIT. Use a separate RSA-4096 pair. |
| `optee/ta-public.pem` | OP-TEE trusted application public key. RSA-3072 or 4096, exponent 65537. |
| `ota/signer.key`, `ota/signer.crt`, `ota/keyring.pem` | RAUC signing key, certificate and trusted certificates |

Use different keys for each purpose. Set the directory mode to 0700 and private key modes to 0600 or 0400. Never upload private keys, factory records or a full output directory.

The [sdk-security.py](scripts/sdk-security.py) tool also provides:

- `init-dev`: create a separate TI development profile. It uses `fit/custMpk.key` and `fit/custMpk.crt`.
- `init-test`: create independent 30-day test credentials.

### 9.3 Replace Keys on Deployed Systems

- **RAUC**: First ship an update signed by the old key that trusts both certificates. Verify the new signature and rollback before removing the old certificate.
- **FIT**: Both slots share one loader, so a normal update rejects a different FIT public key.
- **Boot root**: A locked device always requires the key already fused into the chip.

### 9.4 Factory Provisioning

Provisioning is disabled in standard builds. It requires separate approval, a dedicated full build, non-test keys and an external `FACTORY_RECORD`.

> **Warning:** Locking the device is irreversible. Validate power, reset, device type and recovery on dedicated hardware first.

### 9.5 Device Keys and Certificates in OP-TEE

Use an eMMC A/B development build from this branch. The V1.0.1 release and the standalone SD image lack these commands. Try mutual TLS on a trusted network. Use test keys only on unlocked chips.

```text
Linux application (curl)
  ├─ ca.crt          → verify the server certificate
  ├─ certificate URI → OpenSSL reads the device certificate from OP-TEE for the server
  └─ client-01.pem   → OpenSSL → PKCS#11 → OP-TEE signs with the private key
                                            └─ tee-supplicant stores ciphertext in /persist/tee
```

`client-01.pem` contains a private key reference. Copying it cannot back up the private key. The encrypted objects in `/persist/tee` are bound to this device. **Only authorize trusted users.** Both `root` and members of `tee` can use existing device keys for signing and manage stored objects. Group membership gives access to all keys on the token.

**Before starting, check permissions on the board as `debian`.** A fresh installation adds the first account to `tee`. An OTA update can preserve an older account without that membership.

```bash
getent group tee
id -nG
```

- If `getent` prints no entry, stop. On the board, an administrator should check `sudo systemctl status tee-supplicant --no-pager`, `findmnt /persist` and `ls -l /dev/tee0`. Verify that the firmware and loader support OP-TEE. Fix the service or installation before continuing. Keep the device node permissions restricted.
- If `id -nG` lists `tee`, skip the account change. If the group exists but the current session lacks it, check `id -nG debian`. If that already lists `tee`, just sign out and sign back in.
- Only if the account lacks membership and is authorized to use all device keys, run the following command on the board as an administrator.

```bash
sudo usermod -aG tee debian
```

Sign out of the old session and log in again as `debian`. Check that `id -nG` now lists `tee` and `tee-key status` reports `tee-supplicant: active` before sending a private key.

**1. Computer, terminal 1, regular user.** Install OpenSSL 3 and the OpenSSH client. Copy the scripts from [filesystem/tee-examples](filesystem/tee-examples) into an empty directory only you can access. Run one command there. Throughout this section replace `192.0.2.1` with the computer's address and `192.0.2.2` with the board's address.

Linux terminal

```bash
bash test-server.sh 192.0.2.1
```

Windows Command Prompt (Git for Windows includes OpenSSL)

```bat
test-server.bat 192.0.2.1
```

Leave the server running when you see `Waiting for the device`. Allow TCP port 8443 from the board. The script generates test credentials in `certs`. Keep `ca.key` and `server.key` on the computer.

**2. Computer, terminal 2, regular user, same directory.** In Windows Command Prompt or a Linux terminal, verify the SSH host fingerprint and check the board before sending a private key.

```bash
ssh debian@192.0.2.2 "tee-key status && tee-key list"
```

Check that the service is `active` and `client-01` is absent from the key list. Transfer the test identity once. Run one line at a time and stop on error.

```bash
ssh debian@192.0.2.2 "mkdir -m 700 tee-demo /dev/shm/tee-demo"
scp certs/device.key debian@192.0.2.2:/dev/shm/tee-demo/
scp certs/device.crt certs/ca.crt update-cert.sh debian@192.0.2.2:tee-demo/
ssh debian@192.0.2.2
```

**3. Board, `debian` account.** Import the temporary key from `/dev/shm`, remove the board's plaintext copy, verify the key pair and store the single device certificate. The computer retains its test key. Import accepts unencrypted PEM or DER keys for EC P-256, P-384, P-521 and RSA 2048, 3072, 4096.

```bash
cd ~/tee-demo &&
tee-key import client-01 /dev/shm/tee-demo/device.key &&
shred -u /dev/shm/tee-demo/device.key &&
tee-key test client-01 device.crt &&
tee-key cert client-01 device.crt &&
tee-key list
```

The `client-01` row should end in `certificate`. If import fails, remove the temporary plaintext copy from `/dev/shm/tee-demo`. Never reimport an existing key. If only its certificate is missing, confirm the identity and run `tee-key test client-01 device.crt && tee-key cert client-01 device.crt` in `~/tee-demo`.

**4. Board, `debian` account.** Read the certificate from OP-TEE and pass it to curl for mutual TLS. This version of curl cannot use the certificate URI directly with `--cert`. If an older OpenSSL configuration is still active after an upgrade, first run `export OPENSSL_CONF=/etc/ssl/openssl-tee.cnf` in this terminal.

```bash
cd ~/tee-demo && openssl x509 -in 'pkcs11:token=device;object=client-01;type=cert' |
  curl -sS --cacert ca.crt --cert /dev/stdin --key client-01.pem \
  -o /dev/null -w '%{http_code}\n' https://192.0.2.1:8443/
```

Expect `200`. In the same board terminal, try connecting without client credentials.

```bash
curl -sS --cacert ca.crt -o /dev/null -w '%{http_code}\n' https://192.0.2.1:8443/
```

The server should reject the connection with `certificate required`. Press Ctrl+C in terminal 1 to stop the server. Next time start it in the same directory and repeat step 4. Use a separate directory and identity for each board.

**Optional C client.** Keep the test server running or restart it in the original directory. On a Debian 13 arm64 development machine with GCC, `libcurl4-openssl-dev` and `libssl-dev`, run these commands as a regular user from [filesystem/tee-examples](filesystem/tee-examples). The standard board image lacks a compiler.

```bash
gcc -Wall -O2 https-tee.c -o https-tee -lcurl -lcrypto &&
scp https-tee debian@192.0.2.2:tee-demo/
```

On the board as `debian`, pass the HTTPS URL, server CA, key name and private key reference, in that order.

```bash
cd ~/tee-demo && ./https-tee https://192.0.2.1:8443/ ca.crt client-01 client-01.pem
```

[https-tee.c](filesystem/tee-examples/https-tee.c) reads the certificate from OP-TEE by URI and passes it to libcurl in memory. It uses `client-01.pem` for signing. Expect `OP-TEE certificate: client-01` followed by `HTTP 200`.

**Renew a certificate.** On the board as `debian`, work in `~/tee-demo`. Confirm the new identity and permissions on the server. Save the single new PEM device certificate as `new.crt`. The test CA signs both server and client certificates. For deployment, pass the trusted client CA to this script.

```bash
bash update-cert.sh client-01 new.crt ca.crt device.crt
```

The script checks the trust chain, validity, purpose, key pair and previous certificate. It saves the old certificate as `device.crt.bak`, stores the new certificate, reads it back by URI and updates `device.crt` after comparison. Reload the application and retest. `tee-key cert` itself removes the previous certificate before writing and skips the key pair check. If interrupted, keep the backup and check both copies.

**Other options.** On the board, `tee-key new client-02 /CN=device-02` generates a private key and signing request. Use `tee-key csr client-02 /CN=device-02 -o renew.csr` to renew. For encrypted import, run `tee-key transport` on the board. Verify the transport public key and copy it to a Linux computer. Run `bash tee-encrypt transport.pem certs/device.key device.enc`, then transfer `device.enc` back to that board for `import`. Run `tee-key` for the full command list.

A [factory reset](#81-factory-reset) preserves the keys and certificates stored in OP-TEE. To keep using this identity, restore the references, CA and application settings. Revoke the identity on the server before transferring ownership. `tee-key reset` permanently erases the entire secure store.

---

## 10. Hardware Reference

This table describes the software configuration. Confirm the carrier revision and connectors before attaching equipment.

| Function | Configuration |
| --- | --- |
| Memory | 1 GiB DDR4 at `0x80000000` |
| Storage | `mmc0` eMMC, `mmc1` SD card, `mmc2` SDIO Wi-Fi. SD cards and USB sticks can use FAT32, exFAT or ext4. |
| Debug console | UART0, `ttyS0`, 115200 8N1 |
| Serial ports | UART1 (RS-485), UART4 |
| Ethernet | Two 10/100 Mbps RMII ports |
| CAN | `can0` (MCAN0), `can1` (MCAN2) |
| Wireless | RTL8821CS, SDIO Wi-Fi and UART Bluetooth |
| Cellular | USB modem support for EC200M, EC200S and EC200G |
| Display | 1024×600 LVDS panel through an SN65DSI83 bridge |
| Touch | Optional I2C touch panel |
| USB | Two USB host controllers |
| Audio | TLV320AIC3106 headphone and microphone |
| Analog input | Four ADC channels |
| SPI | SPI NOR flash on SPI0 |
| RTC | PCF8563 (`rtc0`), SoC RTC (`rtc1`) |
| Watchdog | External GPIO watchdog, 30-second kernel timeout setting |

A driver or running service does not prove that an interface works. Test each required interface on the target carrier.

---

## 11. Standalone SD Development Image

This older development path runs Debian directly from the SD card. It does not install the eMMC and is separate from the A/B firmware in Section 5.

### 11.1 Build the Components

```bash
export JOBS=4
export OUT="$PWD/out/build-1"
bash scripts/build-bsp.sh
(cd "$OUT" && sha256sum --check --quiet components.sha256)
```

### 11.2 Assemble the Image

Use the archive named in the [input lock](rootfs/input.lock). The build checks its size, digest and package list. This archive is different from `BASE` in Section 5.

```bash
base=/path/to/debian13-arm64-20261201T000000Z.tar.xz
img="$PWD/out/image-1"
/usr/bin/python3 -IB scripts/ci_image.py --components "$OUT" \
  --rootfs "$base" --output "$img"
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT" \
  --image "$img/core62l-development.img"
xz --test "$img/core62l-development.img.xz"
sha256sum "$img/core62l-development.img.xz"
sfdisk --list "$img/core62l-development.img"
```

| Region | Start sector | Initial size | Contents |
| --- | ---: | ---: | --- |
| Reserved | 0 | 1 MiB | MBR and alignment |
| BOOT, FAT32 | 2,048 | 64 MiB | Loaders and `sysconfig.txt` |
| rootfs, ext4 | 133,120 | 1,983 MiB | Kernel, device tree, modules and Debian |

The first boot expands the root partition to use the whole card, then uses [sysconfig.txt](rootfs/sysconfig.txt) as described in Section 7.1.

> **Note:** This image has not been qualified on hardware. Keep `verified.json`, `packages.tsv` and the SPDX file with the image they describe.

### 11.3 Build a Versioned Candidate

For release maintainers. Use a separate clean checkout of the reviewed commit and an output path outside the repository:

```bash
work="$HOME/som-candidate-1"
export JOBS=4
/usr/bin/python3 -IB scripts/build_candidate.py --version V1.0.0 \
  --toolchain /path/to/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu.tar.xz \
  --rootfs /path/to/debian13-arm64-20261201T000000Z.tar.xz --output "$work"
(cd "$work" && sha256sum --check candidate.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$work/components" \
  --image "$work/image/core62l-V1.0.0.img" --candidate V1.0.0 "$(git rev-parse HEAD)"
```

The image records its version and source commit in `/etc/som-release`. The script does not create a tag, upload files or test hardware. Test and publish the same compressed file. Follow the [release procedure](RELEASING.md).

---

## 12. Local Checks and Releases

Run the tests and preview both changelogs before opening a PR:

```bash
/usr/bin/python3 -B -m unittest discover -s tests -v
/usr/bin/python3 -B scripts/changelog.py --preview --ref HEAD --output out/notes
cat out/notes/CHANGELOG.en.md
cat out/notes/CHANGELOG.zh.md
```

| Workflow | Purpose |
| --- | --- |
| [CI](.github/workflows/ci.yml) | Checks commits, runs tests, previews changelogs and builds the components. The optional image job does not upload an image. |
| [Release image](.github/workflows/release.yml) | Builds a version tag from source, generates both changelogs and publishes the release. A manual run only builds a candidate. |
| [Record board test](.github/workflows/record-board-test.yml) | Adds the board test result of a published image. |

Use an English conventional commit title, such as `fix(boot): check the module identity`. A passing CI run does not authorize a release.

See also the [TI source baseline](VENDOR_BASELINE.md) and [third-party notices](THIRD-PARTY-NOTICES.md).

---

## 13. Troubleshooting

| Symptom | What to check |
| --- | --- |
| Output or compiler directory already exists | Reuse the compiler. Choose a new `OUT` or `BUILD_DIR` for the build. |
| Wrong compiler target | Check the full `CROSS_COMPILE` path, including the final hyphen. |
| Development input is missing or rejected | Check network access or compare the cached files with the pinned digests. |
| Kernel option is missing | Check the fragment and the option's dependencies in the generated `linux/.config`. |
| Device tree, memory or module mismatch | Run a full build with a new `OUT`. |
| Base archive is rejected | Compare the file name, size and digest with the matching lock file. |
| Enabled unit list differs | Review the service change, then update `filesystem/debian/enabled-units.list`. |
| SDFLASH card is ignored | Check the loader version and boot medium on the serial console, then see Section 5.5. |
