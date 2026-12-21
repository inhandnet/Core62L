# Core62L BSP

[中文](README_ZH.md) · [Downloads and changelog](https://github.com/inhandnet/Core62L/releases) · [Contributing](CONTRIBUTING.md) · [Release procedure](RELEASING.md)

Board support for the Core62L system on module and the Core62L-EVM carrier in the
Core62L-EVK kit. The development target is AM62L31 with 1 GiB DDR4 and 8 GB eMMC. Hardware
validation is pending. An experimental dual-core configuration does not establish
AM62L32 compatibility.

This repository contains the board sources, build and verification tools,
system configuration and release automation. Product guides belong in the
separate product documentation repository.

<a id="contents"></a>

## Contents

1. [Repository map and build choices](#overview)
2. [Host setup and checkout](#setup)
3. [Toolchain and complete build](#full)
4. [Step-by-step build · TF-A and OP-TEE](#firmware)
5. [U-Boot, SPL and the boot partition](#uboot)
6. [Linux RT, device tree and modules](#kernel)
7. [Verify the component set](#verify)
8. [Debian 13 development image](#image)
9. [SD layout and preflight checks](#partition)
10. [First boot and board verification](#board)
11. [Local checks, GitHub Actions and releases](#ci)

<a id="overview"></a>

## 1. Repository map and build choices

The board support package (BSP) targets the Core62L module on its InHand carrier.
Start at the repository root for every command. Select one build path, then use
the same output directory for verification and image assembly.

| Goal | Entry point | Result |
| --- | --- | --- |
| Build everything needed for the boot chain and kernel | [Full build](#full) | Loaders, Image, device tree, modules and checksums |
| Check a device-tree edit quickly | [Linux](#kernel) | Checked DTB only |
| Inspect individual stages | [Firmware](#firmware) and [U-Boot](#uboot) | Separate object trees under a new output directory |
| Assemble a development disk | [SD image](#image) | Requires the exact external Debian input |
| Check a proposed change | [CI and releases](#ci) | Tests, proposed changelogs and build checks |

The image is a development target. Check [Releases](https://github.com/inhandnet/Core62L/releases)
for a qualified version and matching checksum before using any board media.

### Where to find the scripts

The project uses `scripts/` for the functions often found under `bin/` in
a TI SDK. Start with [setup-toolchain.sh](scripts/setup-toolchain.sh) to install
the compiler and [build-bsp.sh](scripts/build-bsp.sh) to build the components.
The installed toolchain keeps its executables in its own `bin/` directory.

| Directory | Purpose |
| --- | --- |
| [board-support](board-support/) | TI source trees, Core62L changes and the two required TI firmware inputs |
| [configs](configs/) | Board and runtime kernel fragments |
| [rootfs](rootfs/) | Input lock, enrollment, network and system services |
| [scripts](scripts/) | Toolchain, cross-builds, image checks and release verification |
| [tests](tests/) | Host tests, including negative cases for the release gate |
| [.github/workflows](.github/workflows/) | CI, tag checks and publication of an approved draft |
| [.githooks](.githooks/) | Local commit-message check |

<a id="setup"></a>

## 2. Host setup and checkout

Use a full Git checkout for changelogs. Enable the commit hook and message
template after reviewing the repository.

```bash
git clone https://github.com/inhandnet/Core62L.git
cd Core62L
git config --local core.hooksPath .githooks
git config --local commit.template .github/commit-template.txt
```

Use an English conventional commit subject such as `fix(boot): check the module identity`.
The template accepts a bilingual summary in the body. CI checks both the PR
title and each new commit.

Use a disposable Ubuntu 24.04 x86-64 host, a case-sensitive filesystem and
a path without whitespace. Run the build as a normal user. Only the
dependency installer uses sudo. Review it before running. Check available
space for the compiler, kernel objects and disk images. Each uncompressed
development disk is 2 GiB and staging requires additional space.

```bash
uname -m
df -h .
git status --short --branch
cat scripts/ci-prepare-host.sh
bash scripts/ci-prepare-host.sh
```

Use Bash and the system Python, including Ubuntu's packages for the build
tools. Install Git and CA certificates before cloning. The test suite also
requires GnuPG. Exit any active Python virtual environment. Stop at the
first failed command and diagnose it before continuing.

<a id="full"></a>

## 3. Toolchain and complete build

The installer verifies the SHA-256 of Arm GNU Toolchain 15.2.Rel1 for
AArch64. On success it prints the absolute compiler path. The prefix
must retain the trailing hyphen. Run these commands in the same shell.

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
gcc=$(bash scripts/setup-toolchain.sh "$PWD/out/compiler")
export CROSS_COMPILE="${gcc%gcc}"
"${CROSS_COMPILE}gcc" -dumpmachine
"${CROSS_COMPILE}gcc" -dumpfullversion
export JOBS=4
export OUT="$PWD/out/build-1"
bash scripts/build-bsp.sh
(cd "$OUT" && sha256sum --check --quiet components.sha256)
```

Expect `aarch64-none-linux-gnu` and a 15.2.x compiler. Use fewer jobs on
a memory-constrained host. The script refuses to overwrite a build. For
the next build select a new `OUT`. Reuse an existing compiler in a new shell
with the following command.

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export CROSS_COMPILE="$PWD/out/compiler/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-"
"${CROSS_COMPILE}gcc" --version
```

For an offline compiler install, pass the original Arm archive as the second
argument to `setup-toolchain.sh`. For offline boot builds set
`CORE62L_FIXTURE_CACHE` to a directory containing the exact public development
fixtures listed in [prepare-dev-inputs.sh](scripts/prepare-dev-inputs.sh).
Online builds retrieve them from upstream. Both paths verify pinned SHA-256
digests before use. Never supply a private signing key, trust these fixtures
for production or upload the output directory.

| Under `OUT` | Purpose |
| --- | --- |
| `boot/bl1.bin` and `boot/bl31.bin` | TF-A firmware |
| `boot/bl32.bin` | OP-TEE built from source |
| `boot/tiboot3.bin`, `boot/tispl.bin`, `boot/u-boot.img` | Boot partition files |
| `linux/arch/arm64/boot/Image` | Linux RT kernel |
| `linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb` | Core62L device tree |
| `linux/modules.order` and `linux/**/*.ko` | Kernel module list and objects |
| `components.sha256` | Component and module digests relative to `OUT` |

### What needs rebuilding?

| Change | Recommended check | Before assembling an image |
| --- | --- | --- |
| Linux DTS only | Run the DTB check in section 6. | Rebuild Linux including modules, then repeat section 7. |
| Kernel source or configuration | Build the kernel and modules together. | Check the effective configuration and module set. |
| DDR or boot firmware | Start a new full build. | Recheck all loader inputs and the memory map. |
| Debian overlay or service | Recheck the existing matching components. | Assemble a new image and repeat verification and board tests. |

<a id="firmware"></a>

## 4. Step-by-step build · TF-A and OP-TEE

If the full build passed, skip to [verification](#verify). For a separate
step-by-step build, start with the compiler prefix set above and a fresh
directory. Keep `OUT`, `JOBS` and `CROSS_COMPILE` in the same shell through
the Linux step. This sequence runs the same tools as the full build.

```bash
export OUT="$PWD/out/steps-1"
export JOBS=4
mkdir -p "$OUT"
bash scripts/prepare-dev-inputs.sh "$OUT/fixtures"
bash scripts/build-atf.sh
bash scripts/build-optee.sh
ls -l "$OUT/boot"/bl{1,31,32}.bin
```

TF-A BL1 configures DDR before Linux reads the device tree. The TF-A
wrapper and DDR4 register table are tied to the 1 GiB configuration.
Changing only Linux memory size cannot adapt a different memory assembly.
OP-TEE must produce a nonempty pager image with the expected entry point.
The loader build verifies the memory configuration and compares the exact
BL1, BL31 and BL32 bytes. See [vendor baseline](VENDOR_BASELINE.md).

<a id="uboot"></a>

## 5. U-Boot, SPL and the boot partition

The build starts with `am62lx_evm_defconfig` in the TI U-Boot tree.
The `board/ti/am62lx/` code and the TI device trees carry the Core62L
adaptations. The original EVM filenames do not imply binary compatibility
with a TI evaluation board. Continue in the same shell.

```bash
u="$PWD/board-support/ti-u-boot-2026.01+git"
bash scripts/build-uboot.sh "$u" "$OUT/uboot" AM62L31
/usr/bin/python3 -I scripts/check-uboot.py "$OUT/uboot" AM62L31
bash scripts/build-boot.sh
ls -l "$OUT/boot"/{tiboot3.bin,tispl.bin,u-boot.img}
```

The checker examines the SPL and main U-Boot trees. Binman combines
the verified components with two digest-pinned TI firmware files.
An unexpected firmware digest, missing boot input or mismatched FIT entry
stops the build. Do not combine loaders from another hardware configuration.
Run the boot steps again in a fresh directory after a DDR, TF-A, OP-TEE,
U-Boot or firmware change.

The raw SPL and U-Boot binaries remain in `$OUT/uboot/spl/u-boot-spl.bin`
and `$OUT/uboot/u-boot.bin`. Use the three assembled files in `$OUT/boot` for
the FAT partition. For an early boot failure, compare the stage reached
on the console with the following inputs.

| File | Selected inputs |
| --- | --- |
| `tiboot3.bin` | BL1, TI system firmware, board configuration and certificate |
| `tispl.bin` | BL31, BL32, SPL, TI system firmware, board configuration and certificate |
| `u-boot.img` | U-Boot, U-Boot device tree and FIT hashes |

<a id="kernel"></a>

## 6. Linux RT, device tree and modules

The kernel uses TI Linux RT 6.18.38. The configuration order is
`defconfig`, `ti_arm64_prune.config`, `ti_rt.config`, then
[hardware.config](configs/hardware.config) and [runtime.config](configs/runtime.config).
The script checks the effective configuration after `olddefconfig`.
Edit the source fragment for permanent changes. An edit to `.config` alone
can be lost the next time the configuration is generated.

```bash
bash scripts/build-linux.sh
dtb="$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb"
/usr/bin/python3 -I scripts/check-linux.py "$dtb" AM62L31
cat "$OUT/linux/include/config/kernel.release"
wc -l "$OUT/linux/modules.order"
```

For a device-tree-only check, change
`board-support/ti-linux-kernel-6.18.38+git-ti-rt/arch/arm64/boot/dts/ti/k3-am62l3-evm.dts`
and run the following in a subshell. This preserves the output selection
of the full build. A DTB-only run cannot produce a disk image.

```bash
(
  set -e
  export OUT="$PWD/out/dtb-only"
  bash scripts/build-linux.sh dtb
  /usr/bin/python3 -I scripts/check-linux.py \
    "$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb" AM62L31
)
```

<a id="verify"></a>

## 7. Verify the component set

Use the directory containing the complete build. The component checker
compares `modules.order` with the actual module set, checks U-Boot, memory
and the Linux device tree and writes a relative checksum manifest.
A checksum command with `--quiet` prints nothing on success. Check the exit
status before assembling an image.

```bash
bash scripts/check-components.sh "$OUT"
(cd "$OUT" && sha256sum --check --quiet components.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT"
```

| Symptom | What to check |
| --- | --- |
| Existing output or compiler directory | Reuse the installed compiler and select a new build directory. |
| Wrong compiler target | Check the full prefix, including the final hyphen. |
| Missing or unexpected development fixture | Verify network access or the three cached files against the installer hashes. |
| Missing kernel option | Inspect the fragment and its dependencies in the generated `linux/.config`. |
| DTB or memory mismatch | Match the AM62L31 build, DDR table, loader and Linux outputs. |
| Module set mismatch | Use a clean output directory and finish the full kernel and module build. |
| Input download or digest error | Match the exact input filename, release tag, archive size and hash in the input lock. |

<a id="image"></a>

## 8. Debian 13 development image

The [input lock](rootfs/input.lock) identifies the required Debian 13 arm64
archive. The build checks its exact filename, size, compressed and expanded
digests and package inventory. The archive is a separate dependency. If it
is unavailable, stop at component verification. Do not substitute another
Debian archive or change the lock just to pass the check.

Set `OUT` to the complete component output and replace the example path.
Build as a normal user. The destination must be new.

```bash
base=/path/to/debian13-arm64-20261201T000000Z.tar.xz
img="$PWD/out/image-1"
/usr/bin/python3 -IB scripts/ci_image.py --components "$OUT" \
  --rootfs "$base" --output "$img"
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT" \
  --image "$img/core62l-development.img"
xz --test "$img/core62l-development.img.xz"
sha256sum "$img/core62l-development.img.xz"
```

Keep `verified.json`, `packages.tsv` and `core62l-development.spdx.json` with
the image for local review. Check the exact compressed digest. Independent
builds can produce different disk digests even when the installed files
match. Never transfer a hardware result between different images.

### Build a versioned candidate for board testing

For release maintainers only. Use a separate clean checkout of the exact
reviewed commit, including no ignored build files. Use the same Ubuntu
dependencies as above, the two original locked archives and a fresh path
outside the checkout. Substitute the actual paths and intended version.
The script installs the verified compiler, rebuilds every component and
assembles a fresh disk. It uses the same public boot development fixtures,
intended only for compatible hardware. Confirm the device security type
and loader suitability before requesting permission for any board work.

```bash
work="$HOME/core62l-candidate-1"
export JOBS=4
/usr/bin/python3 -IB scripts/build_candidate.py --version V1.0.0 \
  --toolchain /path/to/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu.tar.xz \
  --rootfs /path/to/debian13-arm64-20261201T000000Z.tar.xz --output "$work"
(cd "$work" && sha256sum --check candidate.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$work/components" \
  --image "$work/image/core62l-V1.0.0.img" --candidate V1.0.0 "$(git rev-parse HEAD)"
```

The candidate has `VERSION` and `SOURCE_COMMIT` in `/etc/core62l-release`.
The build checks both fields against the raw disk. Under `$work/image`,
keep `core62l-V1.0.0.img.xz`, the SPDX inventory, `packages.tsv` and
`verified.json` together. The receipt records `hardwareBootTest: false`.
No tag, draft, upload, signature or hardware operation is performed.
For an approved draft only the exact compressed disk is staged first.
Test the downloaded draft bytes and keep that same digest through signing.
Never rename a development image into a candidate or publish the build tree.
See [the release procedure](RELEASING.md).

<a id="partition"></a>

## 9. SD layout and preflight checks

The initial 2 GiB disk uses an MBR and 512-byte sectors. Inspect it
without mounting or writing a device.

```bash
sfdisk --list "$img/core62l-development.img"
```

| Region | Start | Initial size | Contents |
| --- | ---: | ---: | --- |
| Reserved | 0 | 1 MiB | MBR and alignment |
| BOOT · FAT32 | 2,048 | 64 MiB | `tiboot3.bin`, `tispl.bin`, `u-boot.img`, `sysconfig.txt` |
| rootfs · ext4 | 133,120 | 1,983 MiB | `/boot/Image`, `/boot/dtb/ti/k3-am62l3-evm.dtb`, modules and user space |

The BOOT partition mounts at `/boot/firmware`. The first boot service can
expand the root partition. Reserve the entire card for this purpose.
The development disk has not been qualified for flashing. Do not write it
to a device or use intermediate files as disk images. For a released image,
follow the version-specific instructions and verify its signed checksums
before writing any media.

### Hardware configuration in the sources

Read the [Linux board DTS](board-support/ti-linux-kernel-6.18.38+git-ti-rt/arch/arm64/boot/dts/ti/k3-am62l3-evm.dts)
and [U-Boot environment](board-support/ti-u-boot-2026.01+git/board/ti/am62lx/am62lx.env)
together. The following settings describe this build. Confirm the carrier
revision and port mapping on the board before connecting equipment.

| Item | Configuration |
| --- | --- |
| Model | `InHand Core62L on Core62L-EVM` |
| DDR4 | One 1 GiB bank at `0x80000000`, size `0x40000000` |
| Storage | `mmc0` eMMC, `mmc1` SD. U-Boot defaults to `1:2` and `/boot`. |
| Console | UART0, `ttyS0`, 115200 8N1 |
| Network | `ethernet0` and `ethernet1` map to CPSW ports 1 and 2. |
| CAN | `can0` and `can1` reference MCAN0 and MCAN2. |

<a id="board"></a>

## 10. First boot and board verification

### Console enrollment and networking

The dedicated SD image reserves the entire card. The first boot service checks
the board and SD layout before extending the second partition into all
unallocated tail space. Never use shared media. Enrollment uses the local
115200 8N1 console. The default user is `debian`. There is no default password.
A [configuration template](rootfs/sysconfig.txt) supports only `user_name`,
`user_password` and `user_ssh_key`. Prefer entering the password on the console.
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

### Checks on authorized hardware

After approval and enrollment, the following read-only commands help
correlate the running system with the build. Review output locally. Do not
post raw addresses, identifiers or logs. A running service alone does not
prove that the interface, peripheral or watchdog works.

```bash
uname -r
tr -d '\0' </proc/device-tree/model
findmnt /
findmnt /boot/firmware
systemctl --failed
systemctl is-active docker.socket
python3 --version
```

Verify the root mount and expansion on the intended card, console handoff,
DHCP and the direct link separately. Check the watchdog handoff, reconnect
after a controlled restart, and validate actual container behavior before
qualifying a board. The checks in this repository cannot certify hardware.

<a id="ci"></a>

## 11. Local checks, GitHub Actions and releases

Run the policy suite and preview the two language files before opening a PR.
The tests use temporary Git repositories and synthetic fixtures. Install the
test dependencies listed in [CI](.github/workflows/ci.yml) before running them.

```bash
/usr/bin/python3 -B -m unittest discover -s tests -v
/usr/bin/python3 -B scripts/changelog.py --preview --ref HEAD --output out/notes
cat out/notes/CHANGELOG.en.md
cat out/notes/CHANGELOG.zh.md
```

| Trigger | Jobs and limits |
| --- | --- |
| [PR or push to master](.github/workflows/ci.yml) | `commit-message` runs tests and checks submitted titles. `validate-release` generates proposed changelogs. `build-bsp` compiles components and uploads checksums. |
| Manual CI with `build_image` | Checks the pinned Debian build-input attachment when available. No disk image is uploaded. |
| [Approved annotated version tag](.github/workflows/release.yml) | Checks the source and release operator, then generates both changelogs. |
| [Approved draft](.github/workflows/publish-validated.yml) | Defaults to read-only verification. An explicit publish request repeats all checks before making the same draft public. |

The final workflow checks the tag and commit, exact draft assets, offline
signature, image SHA-256, release manifest, hardware report and release
notes. Follow [RELEASING.md](RELEASING.md) for prerequisites and inputs.
The signing key stays offline. A green CI run does not authorize a release.

See [contributing](CONTRIBUTING.md), [security reporting](SECURITY.md),
[TI source baseline](VENDOR_BASELINE.md) and [third-party notices](THIRD-PARTY-NOTICES.md).
