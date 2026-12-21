# Core62L BSP

[中文](README_ZH.md) · [Downloads and changelog](https://github.com/inhandnet/Core62L/releases) · [Contributing](CONTRIBUTING.md) · [Release procedure](RELEASING.md)

Board support for the Core62L system on module and the Core62L-EVM carrier in the
Core62L-EVK kit. The development target is AM62L31 with 1 GiB DDR4 and 8 GB eMMC. Hardware
validation is pending. An experimental dual-core configuration does not establish
AM62L32 compatibility.

This repository contains the board sources, build and verification tools,
system configuration and release automation. Product guides belong in the
separate product documentation repository.

## Get the source

Use a full Git checkout for changelogs. Enable the commit hook and message
template after reviewing the repository.

```sh
git clone https://github.com/inhandnet/Core62L.git
cd Core62L
git config --local core.hooksPath .githooks
git config --local commit.template .github/commit-template.txt
```

Pull requests and updates to master run commit policy checks, unit tests,
a bilingual changelog preview and a component build. A version tag initiates
source and changelog validation. Publishing an approved draft requires
a matching board test, offline signature and a separate explicit approval.

## Build the components

Use a fresh checkout on a case-sensitive Linux filesystem with symlinks.
Keep whitespace out of the source, output and compiler paths for TI Make.
On a disposable Ubuntu 24.04 x86-64 host, review the package list in
`scripts/ci-prepare-host.sh` before installing dependencies. The compiler script
checks the Arm GNU 15.2.Rel1 archive against a pinned SHA-256. It also accepts
an existing archive as its second argument. Development builds download
three public upstream test fixtures into the output directory. Their digests
are pinned in [the preparation script](scripts/prepare-dev-inputs.sh). For
offline use set CORE62L_FIXTURE_CACHE to a directory with those same files.
These fixtures cannot establish production trust.

```sh
bash scripts/ci-prepare-host.sh
gcc=$(bash scripts/setup-toolchain.sh "$PWD/out/compiler")
export CROSS_COMPILE="${gcc%gcc}"
OUT="$PWD/out/build-1" JOBS=4 bash scripts/build-bsp.sh
(cd out/build-1 && sha256sum --check --quiet components.sha256)
```

Choose a new output directory for each run. The build verifies TF-A BL1 and BL31,
OP-TEE BL32, the three boot files, U-Boot and SPL, the Linux RT Image, modules and the base device tree. See
`components.sha256` in the output directory. These are intermediate files.
Do not flash them as a disk image. The original TI EVM device-tree filename and
U-Boot defconfig now describe this target. Do not install on a TI EVM or reuse
unverified TI overlays.

Review the [component licenses](THIRD-PARTY-NOTICES.md), [contribution
guide](CONTRIBUTING.md) and [release procedure](RELEASING.md).

## Verify a local development image

The input is a sealed Debian 13 arm64 archive identified by [input.lock](rootfs/input.lock).
Check its source, snapshot, size and digests before use. With the component build
above, run as an unprivileged user in a trusted checkout.

~~~sh
/usr/bin/python3 -IB scripts/ci_image.py --components out/build-1 \
  --rootfs /path/to/debian13-arm64-20261201T000000Z.tar.xz --output out/image-1
~~~

Use a new output directory. The module list, kernel settings, installed files,
partition layout and XZ round trip are checked locally. The output includes
a 2 GiB raw file, compressed image, package inventory, SPDX document and
verified.json. This receipt records structure only. Keep these untested files
local and do not flash or distribute them. Two builds can have the same file
contents with different disk digests. Never transfer a hardware result to a
different image.

The CI workflow normally builds components. Its optional manual image check
uses --download for the exact build-input release in the lock. It will fail
until that separate dependency is available. It does not upload the disk,
Debian archive, or a release candidate.

## First boot design

The dedicated SD image reserves the entire card. The first boot service checks
the board and SD layout before extending the second partition into all
unallocated tail space. Never use shared media. Enrollment uses the local
115200 8N1 console. The default user is debian. There is no default password.
A [configuration template](rootfs/sysconfig.txt) supports only user_name,
user_password and user_ssh_key. Prefer entering the password on the console.
The FAT volume stores plain text and deleting a file cannot guarantee erasure.
Check the displayed SSH host key fingerprint before relying on a remote login.

Normal networking requires completed enrollment. The first wired interface
requests IPv4 DHCP. The second uses 192.168.4.100/24 without a default route.
The image includes Avahi. Confirm physical port mapping, hardware identity,
expansion and recovery on the intended revision before relying on these settings.

### Development tools

The development image includes Python 3, pip, venv, bindings for serial,
CAN and GPIO, and the Docker client and engine. The system enables the
local Docker socket after enrollment. A client request starts the daemon
and pulls in containerd. The first administrator does not join the docker
group. Running containers and using network bridges still require validation
on the board.

### Watchdog during enrollment

The system manager requests a 30-second runtime watchdog even while the
console waits for a password. The second phase of reboot does not request
a watchdog timeout. These settings use systemd's default watchdog device.
On the target board, verify which driver owns that device and confirm the
handoff from the bootloader. The timeout request does not establish the
external reset interval or guarantee operation during suspend.

### Module identity

Main U-Boot reads the serial number and two Ethernet addresses from eMMC.
It uses the first complete, valid record in boot0 or boot1 and returns to the
previous hardware partition. An error restoring the partition stops startup.
If neither record is usable, U-Boot warns and skips the identity update.
Linux receives the serial number and addresses through the device tree.
The board code does not provision devices or save identity data to the
environment. Keep serial numbers, addresses and raw records out of reports.

After an authorized hardware test, confirm the serial number and both port
assignments against the production record locally. Record only pass or fail.
